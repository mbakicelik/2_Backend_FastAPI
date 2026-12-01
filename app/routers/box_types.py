"""Koli Tipleri (BoxTypes) REST uç noktaları (SQLAlchemy 2.0 + Decimal + PATCH/PUT + Sayfalama)."""
from __future__ import annotations

import json
from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import verify_api_key
from app.db.database import get_db
from app.db.models import AuditLogModel, BoxTypeModel
from app.schemas.dtos import BoxTypeCreateRequest, BoxTypeUpdateRequest

router = APIRouter(prefix="/api/v1/box-types", tags=["BoxTypes"], dependencies=[Depends(verify_api_key)])


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _serialize_box_type(bt: BoxTypeModel) -> dict:
    return {
        "box_type_id": bt.BoxTypeID,
        "type_code": bt.TypeCode,
        "type_name": bt.TypeName,
        "width": float(bt.Width),
        "length": float(bt.Length),
        "height": float(bt.Height),
        "max_volume_cm3": float(bt.MaxVolume),
        "max_weight_capacity_kg": float(bt.MaxWeightCapacity) if bt.MaxWeightCapacity is not None else None,
        "is_active": bool(bt.IsActive),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_box_type(payload: BoxTypeCreateRequest, db: Session = Depends(get_db)):
    if db.execute(select(BoxTypeModel).where(BoxTypeModel.TypeCode == payload.type_code)).scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Bu Koli Tipi Kodu (TypeCode) zaten mevcut.")

    w = _q2(Decimal(str(payload.width)))
    l = _q2(Decimal(str(payload.length)))
    h = _q2(Decimal(str(payload.height)))
    max_volume = _q2(w * l * h)
    max_weight = _q2(Decimal(str(payload.max_weight_capacity))) if payload.max_weight_capacity is not None else None

    bt = BoxTypeModel(
        TypeCode=payload.type_code,
        TypeName=payload.type_name,
        Width=w,
        Length=l,
        Height=h,
        MaxVolume=max_volume,
        MaxWeightCapacity=max_weight,
        IsActive=payload.is_active,
    )
    db.add(bt)
    db.add(
        AuditLogModel(
            EntityType="BoxType",
            EntityKey=payload.type_code,
            Action="CREATE",
            DetailsJson=json.dumps({"max_volume_cm3": str(max_volume)}),
        )
    )
    db.commit()
    db.refresh(bt)
    return _serialize_box_type(bt)


@router.get("")
def list_box_types(
    only_active: bool = Query(True),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = select(BoxTypeModel)
    if only_active:
        stmt = stmt.where(BoxTypeModel.IsActive == True)  # noqa: E712
    stmt = stmt.order_by(BoxTypeModel.MaxVolume.asc()).offset(offset).limit(limit)
    items = db.execute(stmt).scalars().all()
    return [_serialize_box_type(b) for b in items]


@router.patch("/{box_type_id}")
@router.put("/{box_type_id}")
def update_box_type(box_type_id: int, payload: BoxTypeUpdateRequest, db: Session = Depends(get_db)):
    bt = db.execute(select(BoxTypeModel).where(BoxTypeModel.BoxTypeID == box_type_id)).scalar_one_or_none()
    if not bt:
        raise HTTPException(status_code=404, detail="Güncellenecek koli tipi bulunamadı.")

    changes = {}
    if payload.type_name is not None:
        bt.TypeName = payload.type_name
        changes["type_name"] = payload.type_name
    if payload.width is not None:
        bt.Width = _q2(Decimal(str(payload.width)))
        changes["width"] = str(bt.Width)
    if payload.length is not None:
        bt.Length = _q2(Decimal(str(payload.length)))
        changes["length"] = str(bt.Length)
    if payload.height is not None:
        bt.Height = _q2(Decimal(str(payload.height)))
        changes["height"] = str(bt.Height)
    if payload.max_weight_capacity is not None:
        bt.MaxWeightCapacity = _q2(Decimal(str(payload.max_weight_capacity)))
        changes["max_weight_capacity"] = str(bt.MaxWeightCapacity)
    if payload.is_active is not None:
        bt.IsActive = payload.is_active
        changes["is_active"] = payload.is_active

    bt.MaxVolume = _q2(Decimal(str(bt.Width)) * Decimal(str(bt.Length)) * Decimal(str(bt.Height)))
    db.add(
        AuditLogModel(
            EntityType="BoxType",
            EntityKey=bt.TypeCode,
            Action="UPDATE",
            DetailsJson=json.dumps(changes, ensure_ascii=False),
        )
    )
    db.commit()
    db.refresh(bt)
    return _serialize_box_type(bt)
