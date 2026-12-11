"""P2-8 FastAPI + httpx TestClient API Uç Nokta Testleri."""
from __future__ import annotations

import concurrent.futures
import os
import unittest

import cv2
import numpy as np
from fastapi.testclient import TestClient

from app.db.database import SQLALCHEMY_AVAILABLE
from app.main import create_app
from app.services.barcode_service import BarcodeAndQRService
from tests.test_p0_vision_and_aruco import _make_synthetic_pair


class TestVisionLabelsAndSystemApi(unittest.TestCase):
    def setUp(self) -> None:
        os.environ.pop("SMARTWAREHOUSE_API_KEY", None)
        self.app = create_app()
        self.client = TestClient(self.app)

    def test_health_and_metrics_and_request_id(self):
        r = self.client.get("/health")
        self.assertEqual(r.status_code, 200)
        self.assertIn("X-Request-ID", r.headers)
        body = r.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["marker_size_mm"], 50.0)
        self.assertEqual(body["database_dialect"], "mssql")
        self.assertTrue(body["ai_models_ready"])
        self.assertEqual(body["ai_segmentation"], "MobileSAM-ONNX")
        self.assertEqual(body["ai_depth"], "DepthAnythingV2-Small")

        m = self.client.get("/metrics")
        self.assertEqual(m.status_code, 200)
        self.assertIn("smart_warehouse_http_requests_total", m.text)

    def test_aruco_marker_endpoint_png_and_pdf(self):
        r_png = self.client.get("/api/v1/vision/aruco-marker?physical_mm=50&dpi=300&format=png")
        self.assertEqual(r_png.status_code, 200)
        self.assertEqual(r_png.headers["content-type"], "image/png")
        self.assertAlmostEqual(float(r_png.headers["X-ArUco-Physical-MM"]), 50.0, delta=0.2)

        r_pdf = self.client.get("/api/v1/vision/aruco-marker?physical_mm=50&format=pdf")
        self.assertEqual(r_pdf.status_code, 200)
        self.assertEqual(r_pdf.headers["content-type"], "application/pdf")
        self.assertTrue(r_pdf.content.startswith(b"%PDF"))

    def test_measure_dual_angle_endpoint_success_and_422_and_415(self):
        top, side = _make_synthetic_pair()
        _, top_buf = cv2.imencode(".png", top)
        _, side_buf = cv2.imencode(".png", side)

        r = self.client.post(
            "/api/v1/vision/measure-dual-angle",
            files={
                "top_image": ("top.png", top_buf.tobytes(), "image/png"),
                "side_image": ("side.png", side_buf.tobytes(), "image/png"),
            },
        )
        self.assertEqual(r.status_code, 200)
        data = r.json()
        # P0-3: güvenilirlik ve kalibrasyon alanları yanıtta dönmeli
        for key in ("width", "length", "height", "volume_cm3", "marker_detected", "marker_id", "ppm_top", "ppm_side", "confidence", "warnings"):
            self.assertIn(key, data)
        self.assertTrue(data["marker_detected"])
        self.assertEqual(data["marker_id"], 0)

        # Marker olmayan görsel -> 422
        blank = np.full((600, 800, 3), 30, dtype=np.uint8)
        _, blank_buf = cv2.imencode(".png", blank)
        r422 = self.client.post(
            "/api/v1/vision/measure-dual-angle",
            files={
                "top_image": ("blank.png", blank_buf.tobytes(), "image/png"),
                "side_image": ("side.png", side_buf.tobytes(), "image/png"),
            },
        )
        self.assertEqual(r422.status_code, 422)

        # Geçersiz MIME -> 415
        r415 = self.client.post(
            "/api/v1/vision/measure-dual-angle",
            files={
                "top_image": ("a.txt", b"not an image", "text/plain"),
                "side_image": ("side.png", side_buf.tobytes(), "image/png"),
            },
        )
        self.assertEqual(r415.status_code, 415)

    def test_scan_code_and_labels_endpoints(self):
        ean = BarcodeAndQRService.generate_ean13()
        r_lbl = self.client.get(f"/api/v1/labels/product/{ean}.png?product_name=Deneme")
        self.assertEqual(r_lbl.status_code, 200)
        self.assertEqual(r_lbl.headers["content-type"], "image/png")

        r_scan = self.client.post(
            "/api/v1/vision/scan-code",
            files={"image": ("barcode.png", r_lbl.content, "image/png")},
        )
        self.assertEqual(r_scan.status_code, 200)
        self.assertEqual(r_scan.json()["detected_code"], ean)
        self.assertIsNotNone(r_scan.json()["decoder_used"])

        r_qr = self.client.get("/api/v1/labels/box/BOX-20261124-ABC12.png")
        self.assertEqual(r_qr.status_code, 200)
        r_qr_pdf = self.client.get("/api/v1/labels/box/BOX-20261124-ABC12.pdf")
        self.assertEqual(r_qr_pdf.status_code, 200)
        self.assertTrue(r_qr_pdf.content.startswith(b"%PDF"))

    def test_api_key_protection_when_configured(self):
        os.environ["SMARTWAREHOUSE_API_KEY"] = "gizli-anahtar-123"
        try:
            r_unauth = self.client.get("/api/v1/vision/aruco-marker")
            self.assertEqual(r_unauth.status_code, 401)
            r_auth = self.client.get("/api/v1/vision/aruco-marker", headers={"X-API-Key": "gizli-anahtar-123"})
            self.assertEqual(r_auth.status_code, 200)
        finally:
            os.environ.pop("SMARTWAREHOUSE_API_KEY", None)


@unittest.skipUnless(SQLALCHEMY_AVAILABLE, "SQLAlchemy bu ortamda kurulu değil (CI/lokal ortamda pytest ile çalışır).")
class TestDatabaseEndpoints(unittest.TestCase):
    def setUp(self) -> None:
        from tools.seed_db import ensure_schema_and_seed

        ensure_schema_and_seed()
        self.client = TestClient(create_app())

    def test_product_box_lifecycle_and_concurrency(self):
        # 1. Geçersiz EAN-13 -> 400
        r_bad = self.client.post(
            "/api/v1/products",
            json={"product_code": "BAD-1", "product_name": "Bozuk", "ean13": "1234567890123", "width": 10, "length": 10, "height": 10, "weight": 1.0},
        )
        self.assertEqual(r_bad.status_code, 400)

        # 2. Yeni ürün oluştur (otomatik 200-xxx EAN)
        ean = BarcodeAndQRService.generate_ean13()
        r_prod = self.client.post(
            "/api/v1/products",
            json={"product_code": f"TST-{ean[-5:]}", "product_name": "Test Parça", "ean13": ean, "width": 10, "length": 10, "height": 10, "weight": 2.0},
        )
        self.assertEqual(r_prod.status_code, 201)

        # 3. Mükerrer EAN -> 409
        r_dup = self.client.post(
            "/api/v1/products",
            json={"product_code": f"TST-DUP-{ean[-5:]}", "product_name": "Kopya", "ean13": ean, "width": 10, "length": 10, "height": 10, "weight": 2.0},
        )
        self.assertEqual(r_dup.status_code, 409)

        # 4. Küçük koli aç (KOLI-S-01: MaxWeight=8.0 kg)
        bts = self.client.get("/api/v1/box-types").json()
        small_bt = next(b for b in bts if b["type_code"] == "KOLI-S-01")
        box_qr = self.client.post("/api/v1/boxes/start", json={"box_type_id": small_bt["box_type_id"]}).json()["box_qr_code"]

        # 5. İstemci ağırlık kısıtını false gönderse bile sunucu engellemeli (5 * 2kg = 10kg > 8kg)
        r_over = self.client.post(
            f"/api/v1/boxes/{box_qr}/items",
            json={"ean13": ean, "quantity": 5, "is_weight_constraint_active": False},
        )
        self.assertEqual(r_over.status_code, 400)

        # 6. İki paralel ekleme (her biri 2 adet = 4kg; toplam 8kg sığar, yarış durumu olmamalı)
        def add_two():
            return self.client.post(f"/api/v1/boxes/{box_qr}/items", json={"ean13": ean, "quantity": 2})

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f1, f2 = pool.submit(add_two), pool.submit(add_two)
            self.assertEqual(f1.result().status_code, 200)
            self.assertEqual(f2.result().status_code, 200)

        details = self.client.get(f"/api/v1/boxes/{box_qr}").json()
        self.assertEqual(details["items"][0]["quantity"], 4)

        # 7. Mühürle -> ürün çıkarma engellenmeli -> sevk et
        self.assertEqual(self.client.post(f"/api/v1/boxes/{box_qr}/seal").status_code, 200)
        self.assertEqual(
            self.client.post(f"/api/v1/boxes/{box_qr}/items/remove", json={"ean13": ean, "quantity_to_remove": 1}).status_code,
            400,
        )
        self.assertEqual(self.client.post(f"/api/v1/boxes/{box_qr}/ship").status_code, 200)


if __name__ == "__main__":
    unittest.main()
