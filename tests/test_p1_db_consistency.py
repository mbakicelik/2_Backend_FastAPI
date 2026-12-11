"""P1-1 MSSQL Veritabanı Tutarlılık Denetimi ve Temiz Seed Testleri (Yalnızca MSSQL)."""
from __future__ import annotations

import unittest
import uuid
from decimal import Decimal

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.db.database import check_db_connection, create_db_engine
from app.db.models import BoxModel, BoxTypeModel, ProductModel
from tools.check_db import check_mssql_db
from tools.seed_db import ensure_mssql_database_exists, ensure_schema_and_seed


def _is_mssql_reachable() -> bool:
    try:
        ensure_mssql_database_exists()
        return check_db_connection()
    except Exception:
        return False


def _drop_temp_mssql_db(database_url: str) -> None:
    parsed = make_url(database_url)
    db_name = parsed.database
    if not db_name:
        return
    master_url = parsed.set(database="master")
    master_eng = create_engine(master_url, isolation_level="AUTOCOMMIT", future=True)
    try:
        quoted = db_name.replace("]", "]]")
        with master_eng.connect() as conn:
            conn.execute(
                text(
                    f"IF DB_ID(:name) IS NOT NULL BEGIN "
                    f"ALTER DATABASE [{quoted}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; "
                    f"DROP DATABASE [{quoted}]; END"
                ),
                {"name": db_name},
            )
    finally:
        master_eng.dispose()


@unittest.skipUnless(_is_mssql_reachable(), "Test ortamında çalışan bir MSSQL sunucusu bulunamadı.")
class TestP1MssqlDbConsistency(unittest.TestCase):
    def _make_temp_mssql_url(self) -> str:
        base_url = make_url(get_settings().database_url)
        tmp_db = f"SmartWarehouse_Test_{uuid.uuid4().hex[:8]}"
        return base_url.set(database=tmp_db).render_as_string(hide_password=False)

    def test_check_mssql_db_detects_and_fixes_phantom_volume(self):
        """
        Geçici izole bir MSSQL veritabanında hayalet hacimli koli, sınır dışı (<1 cm)
        ve mükerrer isimli ürün kayıtlarını oluşturup check_mssql_db'nin bunları
        yakaladığını ve --fix ile onardığını doğrular.
        """
        tmp_url = self._make_temp_mssql_url()
        try:
            ensure_schema_and_seed(tmp_url)
            eng = create_db_engine(tmp_url)
            sf = sessionmaker(bind=eng, autoflush=False, autocommit=False, future=True)
            try:
                with sf() as db:
                    bt = db.query(BoxTypeModel).first()
                    assert bt is not None
                    # 1. Hayalet hacimli koli: BoxItems boş ama CurrentVolumeUsed = 6956.95 cm3
                    db.add(
                        BoxModel(
                            BoxQRCode="BOX-20261104-H51QC",
                            BoxTypeID=bt.BoxTypeID,
                            CurrentVolumeUsed=Decimal("6956.95"),
                            CurrentWeight=Decimal("0.00"),
                            Status=0,
                            Version=1,
                        )
                    )
                    # 2. Sınır dışı (< 1 cm) ve mükerrer isimli ürün kayıtları
                    for code, ean in [
                        ("PRD-OTO-005", "8691496861606"),
                        ("PRD-OTO-005-602", "8696417172748"),
                        ("PRD-OTO-005-119", "8697677757140"),
                    ]:
                        db.add(
                            ProductModel(
                                ProductCode=code,
                                ProductName="Endüstriyel Rulman Takımı",
                                EAN13=ean,
                                Width=Decimal("0.50"),
                                Height=Decimal("33.85"),
                                Length=Decimal("1.15"),
                                Volume=Decimal("19.46"),
                                Weight=Decimal("0.10"),
                                IsActive=True,
                            )
                        )
                    db.commit()
            finally:
                eng.dispose()

            rep_before = check_mssql_db(tmp_url, fix=False)
            self.assertEqual(rep_before["dialect"], "mssql")
            qr_list = [m["box_qr_code"] for m in rep_before["box_mismatches"]]
            self.assertIn("BOX-20261104-H51QC", qr_list)
            self.assertGreaterEqual(len(rep_before["invalid_dimension_products"]), 3)
            self.assertGreaterEqual(len(rep_before["duplicate_product_names"]), 1)

            rep_fix = check_mssql_db(tmp_url, fix=True)
            self.assertGreaterEqual(rep_fix["fixed_boxes"], 1)

            rep_after = check_mssql_db(tmp_url, fix=False)
            self.assertEqual(len(rep_after["box_mismatches"]), 0)
        finally:
            _drop_temp_mssql_db(tmp_url)

    def test_clean_seeded_mssql_db_has_zero_issues(self):
        tmp_url = self._make_temp_mssql_url()
        try:
            ensure_schema_and_seed(tmp_url)
            rep = check_mssql_db(tmp_url, fix=False)
            self.assertEqual(rep["dialect"], "mssql")
            self.assertEqual(rep["box_mismatches"], [])
            self.assertEqual(rep["invalid_dimension_products"], [])
            self.assertEqual(rep["invalid_ean_products"], [])
            self.assertEqual(rep["duplicate_product_names"], [])
        finally:
            _drop_temp_mssql_db(tmp_url)


if __name__ == "__main__":
    unittest.main()
