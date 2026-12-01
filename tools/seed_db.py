"""
Temiz Başlangıç Verisi (Seed) Betiği (P1-1, P2-3).
Hem SQLAlchemy (MSSQL/SQLite) hem doğrudan SQLite ile çalışabilir.
"""
from __future__ import annotations

import datetime
import sqlite3
from decimal import Decimal

from app.db.database import Base, SQLALCHEMY_AVAILABLE, SessionLocal, engine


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


def ensure_schema_and_seed() -> None:
    if not SQLALCHEMY_AVAILABLE or engine is None or SessionLocal is None:
        return
    from sqlalchemy import select
    from app.db.models import BoxItemModel, BoxModel, BoxTypeModel, ProductModel

    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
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


def create_clean_sqlite_db(db_path: str) -> None:
    """SQLAlchemy olmayan ortamlarda bile tutarlı test SQLite DB'si oluşturur."""
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS Products (
            ProductID INTEGER PRIMARY KEY AUTOINCREMENT,
            ProductCode VARCHAR(50) NOT NULL UNIQUE,
            ProductName VARCHAR(150) NOT NULL,
            EAN13 VARCHAR(13) NOT NULL UNIQUE,
            Width NUMERIC(10, 2) NOT NULL,
            Height NUMERIC(10, 2) NOT NULL,
            Length NUMERIC(10, 2) NOT NULL,
            Volume NUMERIC(12, 2) NOT NULL,
            Weight NUMERIC(10, 2),
            IsActive BOOLEAN NOT NULL DEFAULT 1,
            CreatedAt DATETIME NOT NULL
        );
        CREATE TABLE IF NOT EXISTS BoxTypes (
            BoxTypeID INTEGER PRIMARY KEY AUTOINCREMENT,
            TypeCode VARCHAR(50) NOT NULL UNIQUE,
            TypeName VARCHAR(100) NOT NULL,
            Width NUMERIC(10, 2) NOT NULL,
            Height NUMERIC(10, 2) NOT NULL,
            Length NUMERIC(10, 2) NOT NULL,
            MaxVolume NUMERIC(12, 2) NOT NULL,
            MaxWeightCapacity NUMERIC(10, 2),
            IsActive BOOLEAN NOT NULL DEFAULT 1,
            CreatedAt DATETIME NOT NULL
        );
        CREATE TABLE IF NOT EXISTS Boxes (
            BoxID INTEGER PRIMARY KEY AUTOINCREMENT,
            BoxQRCode VARCHAR(60) NOT NULL UNIQUE,
            BoxTypeID INTEGER NOT NULL REFERENCES BoxTypes(BoxTypeID),
            CurrentVolumeUsed NUMERIC(12, 2) NOT NULL DEFAULT 0,
            CurrentWeight NUMERIC(10, 2) NOT NULL DEFAULT 0,
            Status SMALLINT NOT NULL DEFAULT 0,
            Version INTEGER NOT NULL DEFAULT 1,
            CreatedAt DATETIME NOT NULL
        );
        CREATE TABLE IF NOT EXISTS BoxItems (
            BoxItemID INTEGER PRIMARY KEY AUTOINCREMENT,
            BoxID INTEGER NOT NULL REFERENCES Boxes(BoxID),
            ProductID INTEGER NOT NULL REFERENCES Products(ProductID),
            Quantity INTEGER NOT NULL,
            AddedAt DATETIME NOT NULL
        );
        CREATE TABLE IF NOT EXISTS BoxPlacements (
            PlacementID INTEGER PRIMARY KEY AUTOINCREMENT,
            BoxID INTEGER NOT NULL REFERENCES Boxes(BoxID),
            ProductID INTEGER NOT NULL REFERENCES Products(ProductID),
            X NUMERIC(10, 2) NOT NULL,
            Y NUMERIC(10, 2) NOT NULL,
            Z NUMERIC(10, 2) NOT NULL,
            W NUMERIC(10, 2) NOT NULL,
            L NUMERIC(10, 2) NOT NULL,
            H NUMERIC(10, 2) NOT NULL
        );
        CREATE TABLE IF NOT EXISTS AuditLogs (
            AuditID INTEGER PRIMARY KEY AUTOINCREMENT,
            EntityType VARCHAR(50) NOT NULL,
            EntityKey VARCHAR(100) NOT NULL,
            Action VARCHAR(50) NOT NULL,
            DetailsJson TEXT,
            CreatedAt DATETIME NOT NULL
        );
        """
    )
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    for code, name, w, h, l, vol, wt in DEFAULT_BOX_TYPES:
        cur.execute(
            "INSERT OR IGNORE INTO BoxTypes (TypeCode, TypeName, Width, Height, Length, MaxVolume, MaxWeightCapacity, IsActive, CreatedAt) VALUES (?,?,?,?,?,?,?,1,?)",
            (code, name, float(w), float(h), float(l), float(vol), float(wt), now),
        )
    for code, name, ean, w, h, l, vol, wt in DEFAULT_PRODUCTS:
        cur.execute(
            "INSERT OR IGNORE INTO Products (ProductCode, ProductName, EAN13, Width, Height, Length, Volume, Weight, IsActive, CreatedAt) VALUES (?,?,?,?,?,?,?,?,1,?)",
            (code, name, ean, float(w), float(h), float(l), float(vol), float(wt), now),
        )
    cur.execute(
        "INSERT OR IGNORE INTO Boxes (BoxQRCode, BoxTypeID, CurrentVolumeUsed, CurrentWeight, Status, Version, CreatedAt) VALUES ('BOX-20261124-M0001', 2, 2400.0, 0.9, 0, 1, ?)",
        (now,),
    )
    box_id = cur.execute("SELECT BoxID FROM Boxes WHERE BoxQRCode='BOX-20261124-M0001'").fetchone()[0]
    prod_id = cur.execute("SELECT ProductID FROM Products WHERE ProductCode='PRD-ELK-001'").fetchone()[0]
    if cur.execute("SELECT COUNT(*) FROM BoxItems WHERE BoxID=?", (box_id,)).fetchone()[0] == 0:
        cur.execute(
            "INSERT INTO BoxItems (BoxID, ProductID, Quantity, AddedAt) VALUES (?, ?, 2, ?)",
            (box_id, prod_id, now),
        )
    conn.commit()
    conn.close()


if __name__ == "__main__":
    if SQLALCHEMY_AVAILABLE:
        ensure_schema_and_seed()
        print("[OK] SQLAlchemy seed tamamlandı.")
    else:
        create_clean_sqlite_db("smart_warehouse_clean.db")
        print("[OK] Temiz SQLite seed (smart_warehouse_clean.db) tamamlandı.")
