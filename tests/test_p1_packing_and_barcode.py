"""P1-2, P1-4 ve P2-3 Barkod/QR Etiket ve 3D Bin Packing Test Paketi."""
from __future__ import annotations

import itertools
import unittest

import cv2
import numpy as np

from app.services.barcode_service import BarcodeAndQRService
from app.services.packing_service import BinPacking3DEngine
from tools.seed_db import DEFAULT_BOX_TYPES


class TestP1PackingAndBarcode(unittest.TestCase):
    def test_p1_4_internal_ean13_prefix_200_and_checksum(self):
        ean = BarcodeAndQRService.generate_ean13()
        self.assertTrue(ean.startswith("200"))
        self.assertEqual(len(ean), 13)
        self.assertTrue(BarcodeAndQRService.validate_ean13(ean))
        bad = ean[:-1] + str((int(ean[-1]) + 1) % 10)
        self.assertFalse(BarcodeAndQRService.validate_ean13(bad))

    def test_p1_4_qr_and_ean13_label_roundtrip(self):
        qr_png = BarcodeAndQRService.generate_box_qr_label_png("BOX-20261124-TEST9", "KOLI-M-01")
        qr_pdf = BarcodeAndQRService.generate_label_pdf(qr_png, "QR")
        self.assertTrue(qr_pdf.startswith(b"%PDF"))
        qr_bgr = cv2.imdecode(np.frombuffer(qr_png, np.uint8), cv2.IMREAD_COLOR)
        scan_qr = BarcodeAndQRService.decode_any_code_from_image(qr_bgr)
        self.assertEqual(scan_qr["detected_code"], "BOX-20261124-TEST9")
        self.assertEqual(scan_qr["code_type"], "BOX_QR")
        self.assertIsNotNone(scan_qr["decoder_used"])

        ean = BarcodeAndQRService.generate_ean13()
        ean_png = BarcodeAndQRService.generate_ean13_label_png(ean, "Test Urun")
        ean_bgr = cv2.imdecode(np.frombuffer(ean_png, np.uint8), cv2.IMREAD_COLOR)
        scan_ean = BarcodeAndQRService.decode_any_code_from_image(ean_bgr)
        self.assertEqual(scan_ean["detected_code"], ean)
        self.assertEqual(scan_ean["code_type"], "EAN13")
        self.assertIsNotNone(scan_ean["decoder_used"])

    def test_p2_3_bin_packing_extreme_dims_and_zero_weight(self):
        # Çok küçük boyutlar (0.0001)
        cnt_small, _ = BinPacking3DEngine._max_items_in_space(0.001, 0.001, 0.001, (0.0005, 0.0005, 0.0005))
        self.assertEqual(cnt_small, 8)
        # Çok büyük boyutlar (1e6)
        cnt_large, _ = BinPacking3DEngine._max_items_in_space(2e6, 2e6, 2e6, (1e6, 1e6, 1e6))
        self.assertEqual(cnt_large, 8)
        # Geçersiz boyutlar
        cnt_zero, _ = BinPacking3DEngine._max_items_in_space(10, 10, 10, (0, 5, 5))
        self.assertEqual(cnt_zero, 0)

        # Ürün ağırlığı 0 iken ağırlık kısıtı sıfıra bölme hatası vermemeli
        sim = BinPacking3DEngine.simulate_for_all_box_types(
            10.0, 10.0, 10.0, product_weight=0.0,
            box_types=[{"BoxTypeID": 1, "TypeCode": "B1", "TypeName": "Test", "Width": 20, "Length": 20, "Height": 20, "MaxVolume": 8000, "MaxWeightCapacity": 5.0, "IsActive": True}],
            is_weight_constraint_active=True,
        )
        self.assertEqual(sim["recommendations"][0]["recommended_count"], 8)
        self.assertEqual(sim["recommendations"][0]["limiting_factor"], "GEOMETRIC_3D")

    def test_p2_3_bin_packing_small_grid_consistency(self):
        """Küçük tamsayı ızgaralarda sezgisel sonuç >= en iyi tek-yönlü ızgara ve <= hacim üst sınırı olmalı."""
        for bw, bl, bh in [(6, 6, 6), (7, 5, 4), (10, 8, 6)]:
            for pw, pl, ph in [(2, 3, 2), (3, 3, 2), (2, 2, 2)]:
                cnt, _ = BinPacking3DEngine._max_items_in_space(bw, bl, bh, (pw, pl, ph))
                pure_grid_max = max(
                    (bw // ow) * (bl // ol) * (bh // oh)
                    for ow, ol, oh in set(itertools.permutations([pw, pl, ph], 3))
                )
                vol_upper = (bw * bl * bh) // (pw * pl * ph)
                self.assertGreaterEqual(cnt, pure_grid_max)
                self.assertLessEqual(cnt, vol_upper)

    def test_p2_3_seed_koli_l_30kg_consistency(self):
        koli_l = [b for b in DEFAULT_BOX_TYPES if b[0] == "KOLI-L-01"][0]
        self.assertEqual(float(koli_l[6]), 30.0)

    def test_p1_2_multi_item_3d_pack_and_practical_fill_factor(self):
        # %100 hacim doluluğu pratik %90 sınırı nedeniyle reddedilmeli
        ok_over, msg, _ = BinPacking3DEngine.can_pack_items_in_box(
            (20.0, 20.0, 20.0),
            [{"product_id": 1, "width": 10.0, "length": 10.0, "height": 10.0, "quantity": 8}],
            practical_fill_factor=0.90,
        )
        self.assertFalse(ok_over)
        self.assertIn("Pratik koli doluluk sınırı", msg)

        # Geçerli çoklu yerleşim koordinat üretmeli
        ok_valid, _, placements = BinPacking3DEngine.can_pack_items_in_box(
            (30.0, 40.0, 30.0),
            [
                {"product_id": 1, "width": 10.0, "length": 15.0, "height": 8.0, "quantity": 2},
                {"product_id": 2, "width": 6.5, "length": 6.5, "height": 22.0, "quantity": 2},
            ],
            practical_fill_factor=0.90,
        )
        self.assertTrue(ok_valid)
        self.assertEqual(len(placements), 4)


if __name__ == "__main__":
    unittest.main()
