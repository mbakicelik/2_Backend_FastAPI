"""
SQLAlchemy 2.0 ORM Modelleri (MSSQL / SQLite uyumlu).

P1-1 Kararı (BoxPlacements):
- `BoxPlacements` tablosu ORM'e resmi olarak dahil edilmiştir; koliye ürün eklendiğinde
  3D katmanlı yerleşim koordinatları (`X, Y, Z, W, L, H`) bu tabloya kaydedilir ve
  ürün çıkarıldığında yeniden hesaplanır.
- `Boxes.CurrentVolumeUsed` ve `Boxes.CurrentWeight` alanları geriye dönük uyumluluk
  için şemada korunur ancak API yanıtları ve kapasite kontrolleri her zaman `BoxItems`
  üzerinden **Decimal** ile canlı hesaplanır ve `Boxes` satırı atomik olarak senkronize
  edilir (hayalet hacim hatası ortadan kaldırılır).
- `AuditLogs` tablosu tüm koli/ürün/durum değişikliklerini denetim izi olarak kaydeder (P1-2).
"""
from __future__ import annotations

import datetime
from decimal import Decimal

from app.db.database import Base, SQLALCHEMY_AVAILABLE


def utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


if SQLALCHEMY_AVAILABLE:
    from sqlalchemy import (
        BigInteger,
        Boolean,
        CheckConstraint,
        Column,
        DateTime,
        ForeignKey,
        Integer,
        Numeric,
        SmallInteger,
        String,
        Text,
        Unicode,
        UniqueConstraint,
    )
    from sqlalchemy.orm import relationship

    _BIG_ID = BigInteger().with_variant(Integer(), "sqlite")
    _UNICODE_TEXT = Text().with_variant(Unicode(None), "mssql")

    class ProductModel(Base):
        __tablename__ = "Products"
        __table_args__ = (
            CheckConstraint("Width > 0 AND Height > 0 AND Length > 0 AND Volume > 0", name="ck_products_positive_dims"),
            CheckConstraint("Weight IS NULL OR Weight >= 0", name="ck_products_nonneg_weight"),
        )

        ProductID = Column(Integer, primary_key=True, autoincrement=True)
        ProductCode = Column(Unicode(50), unique=True, nullable=False)
        ProductName = Column(Unicode(150), nullable=False)
        EAN13 = Column(String(13), unique=True, nullable=False, index=True)
        Width = Column(Numeric(10, 2), nullable=False)
        Height = Column(Numeric(10, 2), nullable=False)
        Length = Column(Numeric(10, 2), nullable=False)
        Volume = Column(Numeric(12, 2), nullable=False)
        Weight = Column(Numeric(10, 2), nullable=True)
        IsActive = Column(Boolean, default=True, nullable=False)
        CreatedAt = Column(DateTime(timezone=True), default=utcnow, nullable=False)

        box_items = relationship("BoxItemModel", back_populates="product")

    class BoxTypeModel(Base):
        __tablename__ = "BoxTypes"
        __table_args__ = (
            CheckConstraint("Width > 0 AND Height > 0 AND Length > 0 AND MaxVolume > 0", name="ck_boxtypes_positive_dims"),
            CheckConstraint("MaxWeightCapacity IS NULL OR MaxWeightCapacity > 0", name="ck_boxtypes_positive_weight"),
        )

        BoxTypeID = Column(Integer, primary_key=True, autoincrement=True)
        TypeCode = Column(Unicode(50), unique=True, nullable=False)
        TypeName = Column(Unicode(100), nullable=False)
        Width = Column(Numeric(10, 2), nullable=False)
        Height = Column(Numeric(10, 2), nullable=False)
        Length = Column(Numeric(10, 2), nullable=False)
        MaxVolume = Column(Numeric(12, 2), nullable=False)
        MaxWeightCapacity = Column(Numeric(10, 2), nullable=True)
        IsActive = Column(Boolean, default=True, nullable=False)
        CreatedAt = Column(DateTime(timezone=True), default=utcnow, nullable=False)

        boxes = relationship("BoxModel", back_populates="box_type")

    class BoxModel(Base):
        __tablename__ = "Boxes"
        __table_args__ = (
            CheckConstraint("CurrentVolumeUsed >= 0 AND CurrentWeight >= 0", name="ck_boxes_nonneg_occupancy"),
            CheckConstraint("Status IN (0, 1, 2)", name="ck_boxes_status_enum"),
        )

        BoxID = Column(Integer, primary_key=True, autoincrement=True)
        BoxQRCode = Column(String(60), unique=True, nullable=False, index=True)
        BoxTypeID = Column(Integer, ForeignKey("BoxTypes.BoxTypeID"), nullable=False)
        CurrentVolumeUsed = Column(Numeric(12, 2), default=Decimal("0.00"), nullable=False)
        CurrentWeight = Column(Numeric(10, 2), default=Decimal("0.00"), nullable=False)
        Status = Column(SmallInteger, default=0, nullable=False)  # 0: Açık, 1: Mühürlendi, 2: Sevk Edildi
        Version = Column(Integer, default=1, nullable=False)  # Optimistic concurrency
        CreatedAt = Column(DateTime(timezone=True), default=utcnow, nullable=False)

        box_type = relationship("BoxTypeModel", back_populates="boxes")
        items = relationship("BoxItemModel", back_populates="box", cascade="all, delete-orphan")
        placements = relationship("BoxPlacementModel", back_populates="box", cascade="all, delete-orphan")

    class BoxItemModel(Base):
        __tablename__ = "BoxItems"
        __table_args__ = (
            CheckConstraint("Quantity > 0", name="ck_boxitems_positive_qty"),
            UniqueConstraint("BoxID", "ProductID", name="uq_boxitems_box_product"),
        )

        BoxItemID = Column(_BIG_ID, primary_key=True, autoincrement=True)
        BoxID = Column(Integer, ForeignKey("Boxes.BoxID", ondelete="CASCADE"), nullable=False, index=True)
        ProductID = Column(Integer, ForeignKey("Products.ProductID"), nullable=False, index=True)
        Quantity = Column(Integer, nullable=False)
        AddedAt = Column(DateTime(timezone=True), default=utcnow, nullable=False)

        box = relationship("BoxModel", back_populates="items")
        product = relationship("ProductModel", back_populates="box_items")

    class BoxPlacementModel(Base):
        __tablename__ = "BoxPlacements"

        PlacementID = Column(Integer, primary_key=True, autoincrement=True)
        BoxID = Column(Integer, ForeignKey("Boxes.BoxID", ondelete="CASCADE"), nullable=False, index=True)
        ProductID = Column(Integer, ForeignKey("Products.ProductID"), nullable=False, index=True)
        X = Column(Numeric(10, 2), nullable=False)
        Y = Column(Numeric(10, 2), nullable=False)
        Z = Column(Numeric(10, 2), nullable=False)
        W = Column(Numeric(10, 2), nullable=False)
        L = Column(Numeric(10, 2), nullable=False)
        H = Column(Numeric(10, 2), nullable=False)

        box = relationship("BoxModel", back_populates="placements")

    class AuditLogModel(Base):
        __tablename__ = "AuditLogs"

        AuditID = Column(_BIG_ID, primary_key=True, autoincrement=True)
        EntityType = Column(String(50), nullable=False, index=True)
        EntityKey = Column(String(100), nullable=False, index=True)
        Action = Column(String(50), nullable=False)
        DetailsJson = Column(_UNICODE_TEXT, nullable=True)
        CreatedAt = Column(DateTime(timezone=True), default=utcnow, nullable=False)
