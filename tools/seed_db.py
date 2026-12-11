"""
MSSQL Başlangıç Verisi (Seed) ve Veritabanı Hazırlama Betiği (Yalnızca MSSQL).
"""
from __future__ import annotations

import re
from decimal import Decimal
from typing import Optional

from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings, validate_mssql_url
from app.db.database import Base, SQLALCHEMY_AVAILABLE, SessionLocal, create_db_engine, engine

_SAFE_DB_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")

DEFAULT_BOX_TYPES = [
    ("KOLI-S-01", "Küçük Boy Standart Koli (30x20x20 cm)", Decimal("20.00"), Decimal("20.00"), Decimal("30.00"), Decimal("12000.00"), Decimal("8.00")),
    ("KOLI-M-01", "Orta Boy Lojistik Koli (40x30x30 cm)", Decimal("30.00"), Decimal("30.00"), Decimal("40.00"), Decimal("36000.00"), Decimal("18.00")),
    ("KOLI-L-01", "Büyük Boy Sevkiyat Kolisi (60x40x40 cm)", Decimal("40.00"), Decimal("40.00"), Decimal("60.00"), Decimal("96000.00"), Decimal("30.00")),
]

DEFAULT_PRODUCTS = [
    ("PRD-ELK-001", "Endüstriyel Sensör Modülü Kutusu", "2001234560016", Decimal("10.00"), Decimal("8.00"), Decimal("15.00"), Decimal("1200.00"), Decimal("0.45")),
    ("PRD-OTO-002", "Ağır Hizmet Fren Balata Seti", "2001234560023", Decimal("20.50"), Decimal("15.20"), Decimal("30.00"), Decimal("9348.00"), Decimal("3.20")),
    ("PRD-KMY-003", "Koruyucu Yüzey Kaplama Spreyi 500ml", "2001234560030", Decimal("6.50"), Decimal("22.00"), Decimal("6.50"), Decimal("929.50"), Decimal("0.58")),
]


def ensure_mssql_database_exists(database_url: Optional[str] = None) -> str:
    """Hedef MSSQL veritabanı sunucuda yoksa `Turkish_CI_AS` sıralamasıyla otomatik oluşturur."""
    raw_url = validate_mssql_url(database_url or get_settings().database_url)
    parsed = make_url(raw_url)
    db_name = (parsed.database or "").strip()
    if not db_name:
        raise ValueError("MSSQL bağlantı dizesinde veritabanı adı (database) belirtilmemiş.")
    if not _SAFE_DB_NAME_RE.match(db_name):
        raise ValueError(f"Geçersiz MSSQL veritabanı adı: {db_name!r}")

    master_url = parsed.set(database="master")
    master_engine = create_engine(master_url, isolation_level="AUTOCOMMIT", future=True)
    try:
        with master_engine.connect() as conn:
            exists = conn.execute(text("SELECT DB_ID(:name)"), {"name": db_name}).scalar()
            if exists is None:
                quoted = db_name.replace("]", "]]")
                conn.execute(text(f"CREATE DATABASE [{quoted}] COLLATE Turkish_CI_AS"))
    finally:
        master_engine.dispose()
    return db_name


def ensure_schema_and_seed(database_url: Optional[str] = None) -> None:
    if not SQLALCHEMY_AVAILABLE:
        raise RuntimeError("SQLAlchemy kurulu değil.")

    ensure_mssql_database_exists(database_url)

    from app.db.models import BoxItemModel, BoxModel, BoxTypeModel, ProductModel

    own_engine = database_url is not None
    target_engine = create_db_engine(database_url) if own_engine else engine
    if target_engine is None:
        raise RuntimeError("MSSQL veritabanı motoru başlatılamadı.")
    target_session_factory = (
        sessionmaker(bind=target_engine, autoflush=False, autocommit=False, future=True)
        if own_engine
        else SessionLocal
    )
    assert target_session_factory is not None

    try:
        Base.metadata.create_all(bind=target_engine)
        with target_session_factory() as db:
            if db.execute(select(BoxTypeModel)).first() is None:
                for code, name, w, h, l, vol, wt in DEFAULT_BOX_TYPES:
                    db.add(
                        BoxTypeModel(
                            TypeCode=code, TypeName=name, Width=w, Height=h, Length=l,
                            MaxVolume=vol, MaxWeightCapacity=wt, IsActive=True,
                        )
                    )
                db.commit()

            if db.execute(select(ProductModel)).first() is None:
                for code, name, ean, w, h, l, vol, wt in DEFAULT_PRODUCTS:
                    db.add(
                        ProductModel(
                            ProductCode=code, ProductName=name, EAN13=ean,
                            Width=w, Height=h, Length=l, Volume=vol, Weight=wt, IsActive=True,
                        )
                    )
                db.commit()

            if db.execute(select(BoxModel)).first() is None:
                m_type = db.execute(select(BoxTypeModel).where(BoxTypeModel.TypeCode == "KOLI-M-01")).scalar_one_or_none()
                l_type = db.execute(select(BoxTypeModel).where(BoxTypeModel.TypeCode == "KOLI-L-01")).scalar_one_or_none()
                p1 = db.execute(select(ProductModel).where(ProductModel.ProductCode == "PRD-ELK-001")).scalar_one_or_none()

                if m_type:
                    b1 = BoxModel(
                        BoxQRCode="BOX-20261124-M0001",
                        BoxTypeID=m_type.BoxTypeID,
                        CurrentVolumeUsed=Decimal("2400.00") if p1 else Decimal("0.00"),
                        CurrentWeight=Decimal("0.90") if p1 else Decimal("0.00"),
                        Status=0,
                        Version=1,
                    )
                    db.add(b1)
                    db.flush()
                    if p1:
                        db.add(BoxItemModel(BoxID=b1.BoxID, ProductID=p1.ProductID, Quantity=2))
                if l_type:
                    db.add(
                        BoxModel(
                            BoxQRCode="BOX-20261124-L0002",
                            BoxTypeID=l_type.BoxTypeID,
                            CurrentVolumeUsed=Decimal("0.00"),
                            CurrentWeight=Decimal("0.00"),
                            Status=0,
                            Version=1,
                        )
                    )
                db.commit()
    finally:
        if own_engine:
            target_engine.dispose()


if __name__ == "__main__":
    ensure_schema_and_seed()
    print("[OK] MSSQL veritabanı şeması ve başlangıç verileri (seed) hazırlandı.")
