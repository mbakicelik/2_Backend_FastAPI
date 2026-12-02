"""Ürün (Products) REST uç noktaları (SQLAlchemy 2.0 + Decimal + Sayfalama + AuditLog)."""
from __future__ import annotations

import json
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import verify_api_key
from app.db.database import get_db
from app.db.models import AuditLogModel, BoxTypeModel, ProductModel
from app.schemas.dtos import ProductCreateRequest, ProductUpdateRequest
from app.services.barcode_service import BarcodeAndQRService
from app.services.packing_service import BinPacking3DEngine

router = APIRouter(prefix="/api/v1/products", tags=["Products"], dependencies=[Depends(verify_api_key)])


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _serialize_product(p: ProductModel) -> dict:
    return {
        "product_id": p.ProductID,
        "product_code": p.ProductCode,
        "product_name": p.ProductName,
        "ean13": p.EAN13,
        "width": float(p.Width),
        "length": float(p.Length),
        "height": float(p.Height),
        "volume_cm3": float(p.Volume),
        "weight_kg": float(p.Weight) if p.Weight is not None else None,
        "is_active": bool(getattr(p, "IsActive", True)),
    }


@router.get("")
def list_products(
    only_active: bool = Query(True),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = select(ProductModel)
    if only_active:
        stmt = stmt.where(ProductModel.IsActive == True)  # noqa: E712
    stmt = stmt.order_by(ProductModel.ProductID.asc()).offset(offset).limit(limit)
    products = db.execute(stmt).scalars().all()
    return [_serialize_product(p) for p in products]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_product(payload: ProductCreateRequest, db: Session = Depends(get_db)):
    settings = get_settings()
    ean13 = (payload.ean13 or "").strip()
    if not ean13:
        existing_eans = set(db.execute(select(ProductModel.EAN13)).scalars().all())
        ean13 = BarcodeAndQRService.generate_ean13(
            country_prefix=settings.internal_ean_prefix,
            existing_set=existing_eans,
        )
    elif not BarcodeAndQRService.validate_ean13(ean13):
        raise HTTPException(
            status_code=400,
            detail=f"Girilen EAN-13 ({ean13}) Modulo-10 sağlama basamağı doğrulamasından geçemedi.",
        )

    if db.execute(select(ProductModel).where(ProductModel.EAN13 == ean13)).scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Bu EAN-13 barkodu zaten başka bir üründe kayıtlı.")

    product_code = (payload.product_code or "").strip()
    if not product_code:
        existing_codes = set(db.execute(select(ProductModel.ProductCode)).scalars().all())
        raw_ean = (payload.ean13 or "").strip()
        if raw_ean and not raw_ean.startswith(settings.internal_ean_prefix) and raw_ean not in existing_codes:
            product_code = raw_ean
        else:
            product_code = BarcodeAndQRService.generate_product_code_from_name(
                payload.product_name, existing_set=existing_codes
            )

    if db.execute(select(ProductModel).where(ProductModel.ProductCode == product_code)).scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Bu Ürün Kodu (ProductCode) zaten kayıtlı.")

    w = _q2(Decimal(str(payload.width)))
    l = _q2(Decimal(str(payload.length)))
    h = _q2(Decimal(str(payload.height)))
    vol = _q2(w * l * h)
    wt = _q2(Decimal(str(payload.weight))) if payload.weight is not None else None

    new_product = ProductModel(
        ProductCode=product_code,
        ProductName=payload.product_name,
        EAN13=ean13,
        Width=w,
        Length=l,
        Height=h,
        Volume=vol,
        Weight=wt,
        IsActive=True,
    )
    db.add(new_product)
    db.add(
        AuditLogModel(
            EntityType="Product",
            EntityKey=ean13,
            Action="CREATE",
            DetailsJson=json.dumps({"product_code": product_code, "volume_cm3": str(vol)}),
        )
    )
    db.commit()
    db.refresh(new_product)

    active_boxes = db.execute(
        select(BoxTypeModel).where(BoxTypeModel.IsActive == True)  # noqa: E712
    ).scalars().all()
    box_dicts = [
        {
            "BoxTypeID": b.BoxTypeID,
            "TypeCode": b.TypeCode,
            "TypeName": b.TypeName,
            "Width": float(b.Width),
            "Height": float(b.Height),
            "Length": float(b.Length),
            "MaxVolume": float(b.MaxVolume),
            "MaxWeightCapacity": float(b.MaxWeightCapacity) if b.MaxWeightCapacity is not None else None,
            "IsActive": bool(b.IsActive),
        }
        for b in active_boxes
    ]

    packing_result = BinPacking3DEngine.simulate_for_all_box_types(
        product_width=float(w),
        product_length=float(l),
        product_height=float(h),
        product_weight=float(wt) if wt is not None else None,
        box_types=box_dicts,
        is_weight_constraint_active=payload.is_weight_constraint_active,
    )

    return {
        "product": _serialize_product(new_product),
        "bin_packing_simulation": packing_result,
    }


@router.get("/{ean13}")
def get_product_by_ean13(ean13: str, db: Session = Depends(get_db)):
    product = db.execute(select(ProductModel).where(ProductModel.EAN13 == ean13)).scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="Belirtilen EAN-13 ile kayıtlı ürün bulunamadı.")

    box_distributions = []
    total_quantity = 0
    for bi in product.box_items:
        total_quantity += bi.Quantity
        box_distributions.append(
            {
                "box_id": bi.box.BoxID,
                "box_qr_code": bi.box.BoxQRCode,
                "box_type_code": bi.box.box_type.TypeCode,
                "quantity_in_box": bi.Quantity,
                "box_status": bi.box.Status,
                "added_at": bi.AddedAt.isoformat(),
            }
        )

    return {
        "product_id": product.ProductID,
        "product_code": product.ProductCode,
        "product_name": product.ProductName,
        "ean13": product.EAN13,
        "is_active": bool(getattr(product, "IsActive", True)),
        "dimensions_cm": {
            "width": float(product.Width),
            "length": float(product.Length),
            "height": float(product.Height),
            "volume_cm3": float(product.Volume),
        },
        "unit_weight_kg": float(product.Weight) if product.Weight is not None else None,
        "total_packaged_quantity": total_quantity,
        "located_in_boxes": box_distributions,
    }


@router.patch("/{ean13}")
@router.put("/{ean13}")
def update_product(ean13: str, payload: ProductUpdateRequest, db: Session = Depends(get_db)):
    product = db.execute(select(ProductModel).where(ProductModel.EAN13 == ean13)).scalar_one_or_none()
    if not product:
        raise HTTPException(status_code=404, detail="Güncellenecek ürün bulunamadı.")

    changes = {}
    if payload.product_name is not None:
        product.ProductName = payload.product_name
        changes["product_name"] = payload.product_name
    if payload.width is not None:
        product.Width = _q2(Decimal(str(payload.width)))
        changes["width"] = str(product.Width)
    if payload.length is not None:
        product.Length = _q2(Decimal(str(payload.length)))
        changes["length"] = str(product.Length)
    if payload.height is not None:
        product.Height = _q2(Decimal(str(payload.height)))
        changes["height"] = str(product.Height)
    if payload.weight is not None:
        product.Weight = _q2(Decimal(str(payload.weight)))
        changes["weight"] = str(product.Weight)
    if payload.is_active is not None:
        product.IsActive = payload.is_active
        changes["is_active"] = payload.is_active

    product.Volume = _q2(Decimal(str(product.Width)) * Decimal(str(product.Length)) * Decimal(str(product.Height)))
    db.add(
        AuditLogModel(
            EntityType="Product",
            EntityKey=ean13,
            Action="UPDATE",
            DetailsJson=json.dumps(changes, ensure_ascii=False),
        )
    )
    db.commit()
    db.refresh(product)
    return _serialize_product(product)
