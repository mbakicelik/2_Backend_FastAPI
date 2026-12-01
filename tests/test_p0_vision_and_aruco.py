"""P0-1, P0-2, P0-3, P0-4 ve P1-3 Görüntü İşleme & ArUco Test Paketi."""
from __future__ import annotations

import io
import os
import tempfile
import unittest
import zipfile
import xml.etree.ElementTree as ET
from unittest.mock import patch

import cv2
import numpy as np
from PIL import Image

from app.services.barcode_service import BarcodeAndQRService
from app.services.vision_service import DualAngleDimensionEngine
from tools.generate_labels import generate_aruco_docx


def _make_synthetic_pair(
    w_cm: float = 20.5,
    l_cm: float = 30.0,
    h_cm: float = 15.2,
    ppm: float = 3.0,
    bg: tuple[int, int, int] = (30, 30, 30),
    top_wh: tuple[int, int] = (1400, 1000),
    side_wh: tuple[int, int] = (1400, 900),
    ean: str | None = "2001234560023",
    marker_mm: float = 50.0,
    side_l_override_cm: float | None = None,
):
    marker_px = int(round(marker_mm * ppm))
    aruco = BarcodeAndQRService.render_aruco_marker_bgr(0, marker_px)
    q = max(12, int(round(marker_px * 0.14)))
    aruco_pad = cv2.copyMakeBorder(aruco, q, q, q, q, cv2.BORDER_CONSTANT, value=(255, 255, 255))
    ah, aw = aruco_pad.shape[:2]

    top = np.full((top_wh[1], top_wh[0], 3), bg, dtype=np.uint8)
    mx, my = int(top_wh[0] * 0.06), int(top_wh[1] * 0.10)
    top[my : my + ah, mx : mx + aw] = aruco_pad

    pw = int(round(w_cm * 10.0 * ppm))
    pl = int(round(l_cm * 10.0 * ppm))
    px0, py0 = int(top_wh[0] * 0.30), int(top_wh[1] * 0.15)
    top[py0 : py0 + pw, px0 : px0 + pl] = (210, 220, 230)

    if ean:
        mod_px = max(2, int(round(ppm)))
        bc = BarcodeAndQRService.render_ean13_barcode_patch(ean, module_px=mod_px, height_px=int(round(32 * ppm)))
        bh, bw = bc.shape[:2]
        if bw < pl - 10 and bh < pw - 10:
            bx0 = px0 + (pl - bw) // 2
            by0 = py0 + (pw - bh) // 2
            top[by0 : by0 + bh, bx0 : bx0 + bw] = bc

    side = np.full((side_wh[1], side_wh[0], 3), bg, dtype=np.uint8)
    gy = int(side_wh[1] * 0.85)
    side[gy - ah : gy, mx : mx + aw] = aruco_pad
    ph = int(round(h_cm * 10.0 * ppm))
    side_pl = int(round((side_l_override_cm or l_cm) * 10.0 * ppm))
    side[gy - ph : gy, px0 : px0 + side_pl] = (210, 220, 230)
    return top, side


class TestP0VisionAndAruco(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = DualAngleDimensionEngine(marker_size_mm=50.0)

    def test_p0_1_opencv5_ids_1d_and_corners_shape(self):
        """OpenCV 4.x (N,1) ve OpenCV 5.x (N,) ids şekillerinin ikisi de çökmeden çalışmalı."""
        pts42 = np.array([[10, 10], [60, 10], [60, 60], [10, 60]], dtype=np.float32)
        res_cv5 = DualAngleDimensionEngine._extract_ids_and_corners([pts42], np.array([0], dtype=np.int32))
        self.assertEqual(len(res_cv5), 1)
        self.assertEqual(res_cv5[0][0], 0)
        self.assertEqual(res_cv5[0][1].shape, (4, 2))

        res_cv4 = DualAngleDimensionEngine._extract_ids_and_corners([pts42.reshape(1, 4, 2)], np.array([[0]], dtype=np.int32))
        self.assertEqual(res_cv4[0][0], 0)

        # Canlı detectMarkers çıktısını OpenCV 5.x formatına (1D ids) sarıp tüm ölçüm akışını doğrula
        top, side = _make_synthetic_pair()
        orig_cls = cv2.aruco.ArucoDetector

        class MockCv5Detector:
            def __init__(self, d, p):
                self._inner = orig_cls(d, p)

            def detectMarkers(self, img):
                corners, ids, rej = self._inner.detectMarkers(img)
                if ids is not None:
                    ids = np.asarray(ids).reshape(-1)  # OpenCV 5.x (N,)
                return corners, ids, rej

        with patch.object(cv2.aruco, "ArucoDetector", MockCv5Detector):
            out = self.engine.measure_dual_angle(top, side)
            self.assertEqual(out["marker_id"], 0)
            self.assertTrue(out["marker_detected"])
            self.assertLessEqual(abs(out["width"] - 20.5) / 20.5, 0.02)

    def test_p0_2_aruco_png_pdf_docx_physical_50mm(self):
        """Üretilen PNG, PDF ve aruco.docx siyah karesi tam 50.0 +/- 0.2 mm olmalıdır."""
        png_bytes, meta = BarcodeAndQRService.generate_printable_aruco_png(0, physical_mm=50.0, quiet_zone_mm=10.0, dpi=300)
        im = Image.open(io.BytesIO(png_bytes))
        dpi_x, dpi_y = im.info["dpi"]
        arr = np.array(im.convert("L"))
        ys, xs = np.where(arr < 128)
        bw_mm = (xs.max() - xs.min() + 1) / dpi_x * 25.4
        bh_mm = (ys.max() - ys.min() + 1) / dpi_y * 25.4
        self.assertAlmostEqual(bw_mm, 50.0, delta=0.2)
        self.assertAlmostEqual(bh_mm, 50.0, delta=0.2)
        self.assertEqual(meta["requested_physical_mm"], 50.0)

        pdf_bytes = BarcodeAndQRService.generate_printable_aruco_pdf(0, 50.0)
        self.assertTrue(pdf_bytes.startswith(b"%PDF"))

        with tempfile.TemporaryDirectory() as td:
            docx_path = os.path.join(td, "test_aruco.docx")
            generate_aruco_docx(docx_path, 0, 50.0, 10.0, 300)
            with zipfile.ZipFile(docx_path) as z:
                root = ET.fromstring(z.read("word/document.xml").decode("utf-8"))
                extents = [
                    (int(e.attrib["cx"]) / 36000.0, int(e.attrib["cy"]) / 36000.0)
                    for e in root.iter()
                    if e.tag.endswith("extent")
                ]
                media = sorted(m for m in z.namelist() if m.startswith("word/media/"))
                emb = Image.open(io.BytesIO(z.read(media[0])))
                earr = np.array(emb.convert("L"))
                eys, exs = np.where(earr < 128)
                black_w_mm = extents[0][0] * ((exs.max() - exs.min() + 1) / emb.size[0])
                black_h_mm = extents[0][1] * ((eys.max() - eys.min() + 1) / emb.size[1])
                self.assertAlmostEqual(black_w_mm, 50.0, delta=0.2)
                self.assertAlmostEqual(black_h_mm, 50.0, delta=0.2)

    def test_p0_2_configurable_marker_size_mm(self):
        top, side = _make_synthetic_pair(w_cm=16.0, l_cm=24.0, h_cm=12.0, marker_mm=40.0)
        eng40 = DualAngleDimensionEngine(marker_size_mm=40.0)
        res = eng40.measure_dual_angle(top, side)
        self.assertEqual(res["marker_size_mm"], 40.0)
        self.assertLessEqual(abs(res["width"] - 16.0) / 16.0, 0.02)
        self.assertLessEqual(abs(res["length"] - 24.0) / 24.0, 0.02)

    def test_p0_3_missing_marker_raises_value_error(self):
        _, side = _make_synthetic_pair()
        no_marker = np.full((1000, 1400, 3), 30, dtype=np.uint8)
        no_marker[200:500, 400:900] = (210, 220, 230)
        with self.assertRaises(ValueError):
            self.engine.measure_dual_angle(no_marker, side)

    def test_p0_3_white_background_accurate_not_barcode_only(self):
        top_w, side_w = _make_synthetic_pair(bg=(245, 245, 245))
        res = self.engine.measure_dual_angle(top_w, side_w)
        self.assertLessEqual(abs(res["width"] - 20.5) / 20.5, 0.02)
        self.assertLessEqual(abs(res["length"] - 30.0) / 30.0, 0.02)
        self.assertLessEqual(abs(res["height"] - 15.2) / 15.2, 0.02)

    def test_p0_3_out_of_bounds_dimension_rejected(self):
        top_tiny, side_tiny = _make_synthetic_pair(w_cm=0.5, l_cm=2.0, h_cm=1.5, ean=None)
        with self.assertRaises(ValueError):
            self.engine.measure_dual_angle(top_tiny, side_tiny)

    def test_p0_3_top_side_length_mismatch_adds_warning(self):
        top, side = _make_synthetic_pair(w_cm=20.0, l_cm=30.0, h_cm=15.0, side_l_override_cm=25.0)
        res = self.engine.measure_dual_angle(top, side)
        self.assertTrue(any("farkı" in w for w in res["warnings"]))
        self.assertLess(res["confidence"], 0.95)

    def test_p0_4_rotation_15_deg_and_perspective_20_deg_within_2_pct(self):
        top, side = _make_synthetic_pair()
        h, w = top.shape[:2]

        for angle in (-15, 15):
            M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 0.92)
            top_rot = cv2.warpAffine(top, M, (w, h), borderValue=(30, 30, 30))
            res = self.engine.measure_dual_angle(top_rot, side)
            self.assertLessEqual(abs(res["width"] - 20.5) / 20.5, 0.02)
            self.assertLessEqual(abs(res["length"] - 30.0) / 30.0, 0.02)

        src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
        dst = np.float32([[120, 60], [w - 100, 90], [w - 20, h - 30], [30, h - 50]])
        H = cv2.getPerspectiveTransform(src, dst)
        top_persp = cv2.warpPerspective(top, H, (w, h), borderValue=(30, 30, 30))
        res_p = self.engine.measure_dual_angle(top_persp, side)
        self.assertLessEqual(abs(res_p["width"] - 20.5) / 20.5, 0.02)
        self.assertLessEqual(abs(res_p["length"] - 30.0) / 30.0, 0.02)

    def test_p1_3_12mp_phone_photos_regression_5_samples(self):
        """P1-3: 12 MP (4000x3000) yüksek çözünürlüklü 5 farklı senaryo regresyon testi."""
        cases = [
            (18.0, 25.0, 12.0, (30, 30, 30), 0),
            (12.5, 22.0, 9.5, (240, 240, 240), 0),
            (20.0, 28.0, 14.0, (45, 50, 55), 10),
            (15.0, 20.0, 10.0, (25, 25, 25), -10),
            (22.0, 30.0, 16.0, (245, 242, 238), 0),
        ]
        for w_cm, l_cm, h_cm, bg, angle in cases:
            top, side = _make_synthetic_pair(
                w_cm=w_cm, l_cm=l_cm, h_cm=h_cm, ppm=8.0, bg=bg,
                top_wh=(4000, 3000), side_wh=(4000, 3000),
            )
            if angle != 0:
                M = cv2.getRotationMatrix2D((2000, 1500), angle, 0.90)
                top = cv2.warpAffine(top, M, (4000, 3000), borderValue=bg)
            res = self.engine.measure_dual_angle(top, side)
            self.assertLessEqual(abs(res["width"] - w_cm) / w_cm, 0.02)
            self.assertLessEqual(abs(res["length"] - l_cm) / l_cm, 0.02)
            self.assertLessEqual(abs(res["height"] - h_cm) / h_cm, 0.02)


if __name__ == "__main__":
    unittest.main()
