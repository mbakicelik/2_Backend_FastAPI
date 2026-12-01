"""
Fiziksel Koliler (Boxes) REST uç noktaları (P1-1, P1-2, P2-1, P2-2).

Önemli düzeltmeler:
- Canlı doluluk hesabı: `CurrentVolumeUsed` ve `CurrentWeight` her zaman `BoxItems`
  üzerinden `Decimal` ile hesaplanır ve `Boxes` tablosu atomik olarak senkronize edilir.
- Yarış durumu koruması: `SELECT ... FOR UPDATE` (MSSQL: `WITH (UPDLOCK, ROWLOCK)`,
  SQLite: süreç içi yazma kilidi) + `Version` iyimser eşzamanlılık sayacı.
- Sunucu ağırlık politikası: `ENFORCE_WEIGHT_CONSTRAINT=true` iken istemci ağırlık
  sınırını `is_weight_constraint_active=false` ile devre dışı bırakamaz.
- 3D yerleşim + pratik doluluk katsayısı (%90) kontrolü + `BoxPlacements` kaydı.
- Mühürleme (`POST /boxes/{qr}/seal`) ve Sevk (`POST /boxes/{qr}/ship`) uçları;
  mühürlü (`Status==1`) ve sevk edilmiş (`Status==2`) kolilerde ürün ekleme/çıkarma engelli.
- Proxy-uyumlu ürün çıkarma alternatifi: `POST /boxes/{qr}/items/remove` + `DELETE` sorgu parametresi desteği.
"""
from __future__ import annotations

import json
from contextlib import nullcontext
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional, Tuple

from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import verify_api_key
from app.db.database import get_db, get_sqlite_write_lock
from app.db.models import (
    AuditLogModel,
    BoxItemModel,
    BoxModel,
    BoxPlacementModel,
    BoxTypeModel,
    ProductModel,
    utcnow,
)
from app.schemas.dtos import AddBoxItemRequest, RemoveBoxItemRequest, StartBoxRequest
from app.services.barcode_service import BarcodeAndQRService
from app.services.packing_service import BinPacking3DEngine

router = APIRouter(prefix="/api/v1/boxes", tags=["Boxes"], dependencies=[Depends(verify_api_key)])

STATUS_MAP = {0: "Açık / Doluyor", 1: "Mühürlendi / Kapandı", 2: "Sevk Edildi"}


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _compute_live_occupancy(box: BoxModel) -> Tuple[Decimal, Decimal, int]:
    """P1-1 & P1-2: BoxItems'tan Decimal hassasiyetle gerçek hacim, ağırlık ve adet hesaplar."""
    total_vol = Decimal("0.00")
    total_weight = Decimal("0.00")
    total_qty = 0
    for bi in box.items:
        p = bi.product
        qty = Decimal(bi.Quantity)
        total_vol += Decimal(str(p.Volume)) * qty
        total_weight += Decimal(str(p.Weight or Decimal("0.00"))) * qty
        total_qty += bi.Quantity
    return _q2(total_vol), _q2(total_weight), total_qty


def _lock_box_by_qr(db: Session, box_qr: str) -> Optional[BoxModel]:
    stmt = select(BoxModel).where(BoxModel.BoxQRCode == box_qr)
    dialect = db.bind.dialect.name if db.bind is not None else ""
    if dialect == "mssql":
        stmt = stmt.with_hint(BoxModel, "WITH (UPDLOCK, ROWLOCK)")
    elif dialect != "sqlite":
        stmt = stmt.with_for_update()
    return db.execute(stmt).scalar_one_or_none()


def _serialize_box_details(box: BoxModel) -> dict:
    bt = box.box_type
    max_vol = Decimal(str(bt.MaxVolume))
    curr_vol, curr_w, _ = _compute_live_occupancy(box)
    vol_pct = float(_q2((curr_vol / max_vol) * Decimal("100"))) if max_vol > 0 else 0.0

    max_w = Decimal(str(bt.MaxWeightCapacity)) if bt.MaxWeightCapacity is not None else None
    weight_pct = float(_q2((curr_w / max_w) * Decimal("100"))) if (max_w and max_w > 0) else None

    items_list = []
    for bi in box.items:
        p = bi.product
        qty = Decimal(bi.Quantity)
        items_list.append(
            {
                "box_item_id": bi.BoxItemID,
                "product_id": p.ProductID,
                "product_code": p.ProductCode,
                "product_name": p.ProductName,
                "ean13": p.EAN13,
                "quantity": bi.Quantity,
                "total_item_volume_cm3": float(_q2(Decimal(str(p.Volume)) * qty)),
                "total_item_weight_kg": float(_q2(Decimal(str(p.Weight or Decimal("0.00"))) * qty)),
                "added_at": bi.AddedAt.isoformat(),
            }
        )

    placements_list = [
        {
            "placement_id": pl.PlacementID,
            "product_id": pl.ProductID,
            "x": float(pl.X),
            "y": float(pl.Y),
            "z": float(pl.Z),
            "w": float(pl.W),
            "l": float(pl.L),
            "h": float(pl.H),
        }
        for pl in getattr(box, "placements", [])
    ]

    return {
        "box_id": box.BoxID,
        "box_qr_code": box.BoxQRCode,
        "status": box.Status,
        "status_description": STATUS_MAP.get(box.Status, "Bilinmiyor"),
        "version": getattr(box, "Version", 1),
        "box_type": {
            "box_type_id": bt.BoxTypeID,
            "type_code": bt.TypeCode,
            "type_name": bt.TypeName,
            "width": float(bt.Width),
            "length": float(bt.Length),
            "height": float(bt.Height),
            "max_volume_cm3": float(max_vol),
            "max_weight_capacity_kg": float(max_w) if max_w is not None else None,
        },
        "occupancy": {
            "current_volume_cm3": float(curr_vol),
            "volume_fill_percentage": vol_pct,
            "current_weight_kg": float(curr_w),
            "weight_fill_percentage": weight_pct,
        },
        "items": items_list,
        "placements": placements_list,
    }


@router.get("")
def list_boxes(
    only_open: bool = Query(False),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = select(BoxModel)
    if only_open:
        stmt = stmt.where(BoxModel.Status == 0)
    stmt = stmt.order_by(BoxModel.BoxID.desc()).offset(offset).limit(limit)
    boxes = db.execute(stmt).scalars().all()

    result = []
    for b in boxes:
        bt = b.box_type
        max_vol = Decimal(str(bt.MaxVolume)) if bt else Decimal("0")
        curr_vol, curr_w, total_items = _compute_live_occupancy(b)
        vol_pct = float(_q2((curr_vol / max_vol) * Decimal("100"))) if max_vol > 0 else 0.0
        result.append(
            {
                "box_id": b.BoxID,
                "box_qr_code": b.BoxQRCode,
                "box_type_id": b.BoxTypeID,
                "box_type_code": bt.TypeCode if bt else "",
                "box_type_name": bt.TypeName if bt else "",
                "status": b.Status,
                "status_text": STATUS_MAP.get(b.Status, "Bilinmiyor"),
                "current_volume_cm3": float(curr_vol),
                "max_volume_cm3": float(max_vol),
                "volume_fill_percentage": vol_pct,
                "current_weight_kg": float(curr_w),
                "max_weight_capacity_kg": float(bt.MaxWeightCapacity) if (bt and bt.MaxWeightCapacity is not None) else None,
                "total_item_count": total_items,
            }
        )
    return result


@router.post("/start", status_code=status.HTTP_201_CREATED)
def start_new_box(payload: StartBoxRequest, db: Session = Depends(get_db)):
    bt = db.execute(
        select(BoxTypeModel).where(
            BoxTypeModel.BoxTypeID == payload.box_type_id,
            BoxTypeModel.IsActive == True,  # noqa: E712
        )
    ).scalar_one_or_none()
    if not bt:
        raise HTTPException(status_code=404, detail="Aktif koli tipi bulunamadı.")

    existing_qrs = set(db.execute(select(BoxModel.BoxQRCode)).scalars().all())
    qr_code = BarcodeAndQRService.generate_box_qr_code()
    while qr_code in existing_qrs:
        qr_code = BarcodeAndQRService.generate_box_qr_code()

    new_box = BoxModel(
        BoxQRCode=qr_code,
        BoxTypeID=bt.BoxTypeID,
        CurrentVolumeUsed=Decimal("0.00"),
        CurrentWeight=Decimal("0.00"),
        Status=0,
        Version=1,
    )
    db.add(new_box)
    db.add(
        AuditLogModel(
            EntityType="Box",
            EntityKey=qr_code,
            Action="CREATE",
            DetailsJson=json.dumps({"box_type_code": bt.TypeCode}),
        )
    )
    db.commit()
    db.refresh(new_box)

    return {
        "box_id": new_box.BoxID,
        "box_qr_code": new_box.BoxQRCode,
        "box_type_code": bt.TypeCode,
        "box_type_name": bt.TypeName,
        "max_volume_cm3": float(bt.MaxVolume),
        "max_weight_capacity_kg": float(bt.MaxWeightCapacity) if bt.MaxWeightCapacity is not None else None,
        "status": new_box.Status,
        "status_text": STATUS_MAP[0],
    }


@router.get("/{box_qr}")
def get_box_details(box_qr: str, db: Session = Depends(get_db)):
    box = db.execute(select(BoxModel).where(BoxModel.BoxQRCode == box_qr)).scalar_one_or_none()
    if not box:
        raise HTTPException(status_code=404, detail="Belirtilen QR koduna ait koli bulunamadı.")
    return _serialize_box_details(box)


@router.post("/{box_qr}/items")
def add_item_to_box(box_qr: str, payload: AddBoxItemRequest, db: Session = Depends(get_db)):
    settings = get_settings()
    is_sqlite = (db.bind.dialect.name == "sqlite") if db.bind is not None else False
    lock_ctx = get_sqlite_write_lock() if is_sqlite else nullcontext()

    with lock_ctx:
        box = _lock_box_by_qr(db, box_qr)
        if not box:
            raise HTTPException(status_code=404, detail="Belirtilen QR koduna ait fiziksel koli bulunamadı.")
        if box.Status != 0:
            raise HTTPException(status_code=400, detail="Bu koli açık durumda değil; ürün eklenemez.")

        bt = box.box_type
        product = db.execute(select(ProductModel).where(ProductModel.EAN13 == payload.ean13)).scalar_one_or_none()
        if not product:
            raise HTTPException(status_code=404, detail="Okutulan EAN-13 barkoduna ait ürün bulunamadı.")

        # Mevcut + yeni kalem listesini oluştur ve 3D yerleşimi doğrula
        combined_items = {}
        for bi in box.items:
            p = bi.product
            combined_items[p.ProductID] = {
                "product_id": p.ProductID,
                "width": float(p.Width),
                "length": float(p.Length),
                "height": float(p.Height),
                "quantity": bi.Quantity,
            }
        if product.ProductID in combined_items:
            combined_items[product.ProductID]["quantity"] += payload.quantity
        else:
            combined_items[product.ProductID] = {
                "product_id": product.ProductID,
                "width": float(product.Width),
                "length": float(product.Length),
                "height": float(product.Height),
                "quantity": payload.quantity,
            }

        can_fit, fit_msg, placements = BinPacking3DEngine.can_pack_items_in_box(
            box_dims=(float(bt.Width), float(bt.Length), float(bt.Height)),
            items=list(combined_items.values()),
            practical_fill_factor=settings.practical_fill_factor,
        )
        if not can_fit:
            raise HTTPException(status_code=400, detail=fit_msg)

        curr_vol, curr_weight, _ = _compute_live_occupancy(box)
        qty_dec = Decimal(payload.quantity)
        added_vol = _q2(Decimal(str(product.Volume)) * qty_dec)
        added_weight = _q2(Decimal(str(product.Weight or Decimal("0.00"))) * qty_dec)
        new_vol = _q2(curr_vol + added_vol)
        new_weight = _q2(curr_weight + added_weight)

        max_vol = Decimal(str(bt.MaxVolume))
        if new_vol > max_vol:
            remaining_vol = _q2(max_vol - curr_vol)
            raise HTTPException(
                status_code=400,
                detail=f"Koli hacim sınırı aşılıyor! Kalan boş hacim: {remaining_vol} cm3, Eklenmek istenen: {added_vol} cm3.",
            )

        # P1-2: Ağırlık sınırı sunucu politikası ile zorunlu
        enforce_weight = settings.enforce_weight_constraint or payload.is_weight_constraint_active
        if enforce_weight and bt.MaxWeightCapacity is not None:
            max_w = Decimal(str(bt.MaxWeightCapacity))
            if new_weight > max_w:
                remaining_w = _q2(max_w - curr_weight)
                raise HTTPException(
                    status_code=400,
                    detail=f"Koli taşıma kapasitesi aşılıyor! Kalan ağırlık limiti: {remaining_w} kg, Eklenmek istenen: {added_weight} kg.",
                )

        existing_item = db.execute(
            select(BoxItemModel).where(
                BoxItemModel.BoxID == box.BoxID,
                BoxItemModel.ProductID == product.ProductID,
            )
        ).scalar_one_or_none()
        if existing_item:
            existing_item.Quantity += payload.quantity
            existing_item.AddedAt = utcnow()
        else:
            db.add(
                BoxItemModel(
                    BoxID=box.BoxID,
                    ProductID=product.ProductID,
                    Quantity=payload.quantity,
                )
            )

        # BoxPlacements güncelle
        db.execute(delete(BoxPlacementModel).where(BoxPlacementModel.BoxID == box.BoxID))
        for pl in placements:
            db.add(
                BoxPlacementModel(
                    BoxID=box.BoxID,
                    ProductID=pl["product_id"],
                    X=_q2(Decimal(str(pl["x"]))),
                    Y=_q2(Decimal(str(pl["y"]))),
                    Z=_q2(Decimal(str(pl["z"]))),
                    W=_q2(Decimal(str(pl["w"]))),
                    L=_q2(Decimal(str(pl["l"]))),
                    H=_q2(Decimal(str(pl["h"]))),
                )
            )

        box.CurrentVolumeUsed = new_vol
        box.CurrentWeight = new_weight
        box.Version = (box.Version or 1) + 1
        db.add(
            AuditLogModel(
                EntityType="Box",
                EntityKey=box.BoxQRCode,
                Action="ADD_ITEM",
                DetailsJson=json.dumps({"ean13": payload.ean13, "quantity": payload.quantity}),
            )
        )
        db.commit()
        db.refresh(box)
        return _serialize_box_details(box)


def _execute_remove_item(
    box_qr: str,
    ean13: str,
    quantity_to_remove: Optional[int],
    db: Session,
) -> dict:
    is_sqlite = (db.bind.dialect.name == "sqlite") if db.bind is not None else False
    lock_ctx = get_sqlite_write_lock() if is_sqlite else nullcontext()

    with lock_ctx:
        box = _lock_box_by_qr(db, box_qr)
        if not box:
            raise HTTPException(status_code=404, detail="Belirtilen QR koduna ait koli bulunamadı.")
        # P1-2: Hem mühürlü (1) hem sevk edilmiş (2) kolilerde çıkarma engelli
        if box.Status != 0:
            raise HTTPException(
                status_code=400,
                detail="Yalnızca açık durumdaki kolilerden ürün çıkarılabilir (mühürlü veya sevk edilmiş kolide değişiklik yapılamaz).",
            )

        product = db.execute(select(ProductModel).where(ProductModel.EAN13 == ean13)).scalar_one_or_none()
        if not product:
            raise HTTPException(status_code=404, detail="Belirtilen EAN-13 barkoduna ait ürün bulunamadı.")

        bi = db.execute(
            select(BoxItemModel).where(
                BoxItemModel.BoxID == box.BoxID,
                BoxItemModel.ProductID == product.ProductID,
            )
        ).scalar_one_or_none()
        if not bi:
            raise HTTPException(status_code=404, detail="Bu ürün belirtilen kolide mevcut değil.")

        effective_remove = quantity_to_remove if quantity_to_remove is not None else bi.Quantity
        if effective_remove <= 0 or effective_remove > bi.Quantity:
            raise HTTPException(
                status_code=400,
                detail=f"Eksiltilecek adet ({effective_remove}) kolideki mevcut adetten ({bi.Quantity}) fazla olamaz.",
            )

        if effective_remove == bi.Quantity:
            db.delete(bi)
        else:
            bi.Quantity -= effective_remove

        db.flush()
        db.refresh(box)

        # Kalan kalemlerden canlı hacim/ağırlık ve yerleşim yeniden hesapla
        new_vol, new_weight, _ = _compute_live_occupancy(box)
        box.CurrentVolumeUsed = new_vol
        box.CurrentWeight = new_weight
        box.Version = (box.Version or 1) + 1

        db.execute(delete(BoxPlacementModel).where(BoxPlacementModel.BoxID == box.BoxID))
        remaining_items = [
            {
                "product_id": item.ProductID,
                "width": float(item.product.Width),
                "length": float(item.product.Length),
                "height": float(item.product.Height),
                "quantity": item.Quantity,
            }
            for item in box.items
        ]
        if remaining_items:
            bt = box.box_type
            _, _, placements = BinPacking3DEngine.can_pack_items_in_box(
                (float(bt.Width), float(bt.Length), float(bt.Height)),
                remaining_items,
                practical_fill_factor=get_settings().practical_fill_factor,
            )
            for pl in placements:
                db.add(
                    BoxPlacementModel(
                        BoxID=box.BoxID,
                        ProductID=pl["product_id"],
                        X=_q2(Decimal(str(pl["x"]))),
                        Y=_q2(Decimal(str(pl["y"]))),
                        Z=_q2(Decimal(str(pl["z"]))),
                        W=_q2(Decimal(str(pl["w"]))),
                        L=_q2(Decimal(str(pl["l"]))),
                        H=_q2(Decimal(str(pl["h"]))),
                    )
                )

        db.add(
            AuditLogModel(
                EntityType="Box",
                EntityKey=box.BoxQRCode,
                Action="REMOVE_ITEM",
                DetailsJson=json.dumps({"ean13": ean13, "removed_quantity": effective_remove}),
            )
        )
        db.commit()
        db.refresh(box)
        return _serialize_box_details(box)


@router.delete("/{box_qr}/items")
def remove_or_decrement_item_from_box(
    box_qr: str,
    payload: Optional[RemoveBoxItemRequest] = Body(default=None),
    ean13: Optional[str] = Query(default=None, min_length=13, max_length=13),
    quantity_to_remove: Optional[int] = Query(default=None, gt=0),
    db: Session = Depends(get_db),
):
    """Geriye dönük uyumlu DELETE gövdesi + proxy uyumlu sorgu parametresi desteği (P2-1)."""
    target_ean = payload.ean13 if payload is not None else ean13
    target_qty = payload.quantity_to_remove if payload is not None else quantity_to_remove
    if not target_ean:
        raise HTTPException(status_code=422, detail="ean13 gövdede veya sorgu parametresinde belirtilmelidir.")
    return _execute_remove_item(box_qr, target_ean, target_qty, db)


@router.post("/{box_qr}/items/remove")
def remove_item_proxy_safe(
    box_qr: str,
    payload: RemoveBoxItemRequest,
    db: Session = Depends(get_db),
):
    """DELETE gövdesini atan proxy'ler için güvenli POST alternatifi (P2-1)."""
    return _execute_remove_item(box_qr, payload.ean13, payload.quantity_to_remove, db)


@router.post("/{box_qr}/seal")
def seal_box(box_qr: str, db: Session = Depends(get_db)):
    """P1-2: Açık koliyi mühürler (Status 0 -> 1)."""
    box = _lock_box_by_qr(db, box_qr)
    if not box:
        raise HTTPException(status_code=404, detail="Belirtilen QR koduna ait koli bulunamadı.")
    if box.Status != 0:
        raise HTTPException(status_code=400, detail="Yalnızca açık durumdaki koliler mühürlenebilir.")
    if not box.items:
        raise HTTPException(status_code=400, detail="İçinde ürün bulunmayan boş koli mühürlenemez.")

    box.Status = 1
    box.Version = (box.Version or 1) + 1
    db.add(AuditLogModel(EntityType="Box", EntityKey=box.BoxQRCode, Action="SEAL", DetailsJson="{}"))
    db.commit()
    db.refresh(box)
    return _serialize_box_details(box)


@router.post("/{box_qr}/ship")
def ship_box(box_qr: str, db: Session = Depends(get_db)):
    """P1-2: Mühürlü koliyi sevk edildi durumuna geçirir (Status 1 -> 2)."""
    box = _lock_box_by_qr(db, box_qr)
    if not box:
        raise HTTPException(status_code=404, detail="Belirtilen QR koduna ait koli bulunamadı.")
    if box.Status != 1:
        raise HTTPException(
            status_code=400,
            detail="Yalnızca mühürlenmiş (Status=1) koliler sevk edilebilir. Önce koliyi mühürleyiniz.",
        )

    box.Status = 2
    box.Version = (box.Version or 1) + 1
    db.add(AuditLogModel(EntityType="Box", EntityKey=box.BoxQRCode, Action="SHIP", DetailsJson="{}"))
    db.commit()
    db.refresh(box)
    return _serialize_box_details(box)
