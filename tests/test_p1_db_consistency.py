"""P1-1 Veritabanı Tutarlılık Denetimi ve Temiz Seed Testleri."""
from __future__ import annotations

import datetime
import os
import sqlite3
import tempfile
import unittest

from tools.check_db import check_sqlite_db
from tools.seed_db import create_clean_sqlite_db


class TestP1DbConsistency(unittest.TestCase):
    def test_check_db_detects_and_fixes_phantom_volume(self):
        """
        Test kendi izole geçici veritabanında hayalet hacimli koli, sınır dışı (<1 cm)
        ve mükerrer isimli ürün kayıtlarını oluşturup check_sqlite_db'nin bunları
        yakaladığını ve --fix ile onardığını doğrular (harici .db dosyasına bağımlı değildir).
        """
        with tempfile.TemporaryDirectory() as td:
            corrupt_db = os.path.join(td, "corrupt_fixture.db")
            create_clean_sqlite_db(corrupt_db)

            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            conn = sqlite3.connect(corrupt_db)
            cur = conn.cursor()
            # 1. Hayalet hacimli koli: BoxItems boş ama CurrentVolumeUsed = 6956.95 cm3
            cur.execute(
                """
                INSERT INTO Boxes (BoxQRCode, BoxTypeID, CurrentVolumeUsed, CurrentWeight, Status, Version, CreatedAt)
                VALUES ('BOX-20261104-H51QC', 1, 6956.95, 0.0, 0, 1, ?)
                """,
                (now,),
            )
            # 2. Sınır dışı (< 1 cm) ve mükerrer isimli çöp ürün kayıtları
            for code, ean in [
                ("PRD-OTO-005", "8691496861606"),
                ("PRD-OTO-005-602", "8696417172748"),
                ("PRD-OTO-005-119", "8697677757140"),
            ]:
                cur.execute(
                    """
                    INSERT INTO Products (ProductCode, ProductName, EAN13, Width, Height, Length, Volume, Weight, IsActive, CreatedAt)
                    VALUES (?, 'Endüstriyel Rulman Takımı', ?, 0.5, 33.85, 1.15, 19.46, 0.1, 1, ?)
                    """,
                    (code, ean, now),
                )
            conn.commit()
            conn.close()

            rep_before = check_sqlite_db(corrupt_db, fix=False)
            qr_list = [m["box_qr_code"] for m in rep_before["box_mismatches"]]
            self.assertIn("BOX-20261104-H51QC", qr_list)
            self.assertGreaterEqual(len(rep_before["invalid_dimension_products"]), 3)
            self.assertGreaterEqual(len(rep_before["duplicate_product_names"]), 1)

            rep_fix = check_sqlite_db(corrupt_db, fix=True)
            self.assertGreaterEqual(rep_fix["fixed_boxes"], 1)

            rep_after = check_sqlite_db(corrupt_db, fix=False)
            self.assertEqual(len(rep_after["box_mismatches"]), 0)

    def test_clean_seeded_db_has_zero_issues(self):
        with tempfile.TemporaryDirectory() as td:
            clean_db = os.path.join(td, "clean.db")
            create_clean_sqlite_db(clean_db)
            rep = check_sqlite_db(clean_db, fix=False)
            self.assertEqual(rep["box_mismatches"], [])
            self.assertEqual(rep["invalid_dimension_products"], [])
            self.assertEqual(rep["invalid_ean_products"], [])
            self.assertEqual(rep["duplicate_product_names"], [])


if __name__ == "__main__":
    unittest.main()
