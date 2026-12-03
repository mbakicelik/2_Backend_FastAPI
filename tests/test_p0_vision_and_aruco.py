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

    def test_v2_real_world_a4_paper_gradient_table_and_30x20x30_box(self):
        """Gerçek dünya simülasyonu: A4 kağıda basılı 50mm ArUco + ışık gradyanlı ahşap masa + 30x20x30 cm koli."""
        import base64

        ppm = 2.0  # 10 cm = 200 px, 30 cm = 600 px, 50 mm = 100 px
        w_cm, l_cm, h_cm = 20.0, 30.0, 30.0

        # Işık gradyanlı ve hafif dokulu ahşap masa arka planı (üst çekim)
        th, tw = 1100, 1500
        yy, xx = np.mgrid[0:th, 0:tw].astype(np.float32)
        vignette = 1.0 - 0.25 * (((xx - tw / 2) / (tw / 2)) ** 2 + ((yy - th / 2) / (th / 2)) ** 2)
        rng = np.random.default_rng(42)
        noise = rng.normal(0, 6.0, (th, tw, 3)).astype(np.float32)
        top = np.clip(np.stack([70 * vignette, 100 * vignette, 135 * vignette], axis=-1) + noise, 0, 255).astype(np.uint8)

        # Sol tarafa büyük A4 benzeri beyaz kağıt + ortasında 50mm ArUco + altında metin çizgisi
        a4_w, a4_h = int(21.0 * 10 * ppm), int(29.7 * 10 * ppm)
        ax0, ay0 = 60, 120
        top[ay0 : ay0 + a4_h, ax0 : ax0 + a4_w] = (238, 240, 242)
        marker_px = int(round(50.0 * ppm))
        aruco = BarcodeAndQRService.render_aruco_marker_bgr(0, marker_px)
        mx, my = ax0 + 100, ay0 + 120
        top[my : my + marker_px, mx : mx + marker_px] = aruco
        # A4 kağıttaki 100mm cetvel / metin çizgisi simülasyonu
        cv2.line(top, (ax0 + 60, ay0 + 360), (ax0 + 260, ay0 + 360), (20, 20, 20), 3)

        # Sağ tarafa 30x20 cm karton koli (hafif gölgeyle)
        bw, bl = int(round(w_cm * 10 * ppm)), int(round(l_cm * 10 * ppm))
        bx0, by0 = 620, 220
        # Yumuşak gölge
        top[by0 + 15 : by0 + bw + 25, bx0 + 15 : bx0 + bl + 25] = (
            top[by0 + 15 : by0 + bw + 25, bx0 + 15 : bx0 + bl + 25] * 0.72
        ).astype(np.uint8)
        top[by0 : by0 + bw, bx0 : bx0 + bl] = (145, 175, 205)

        # Yan profil çekimi: üstte açık duvar + altta koyu masa + 90 derece döndürülmüş ArUco + 30x30 profil
        sh, sw = 1100, 1500
        side = np.zeros((sh, sw, 3), dtype=np.uint8)
        gy = 860
        side[:gy, :] = (210, 215, 220)  # duvar
        side[gy:, :] = (75, 95, 120)    # masa
        side = np.clip(side.astype(np.float32) + rng.normal(0, 5.0, (sh, sw, 3)), 0, 255).astype(np.uint8)

        # 90 derece döndürülmüş ArUco (dik kart üzerinde)
        aruco_rot90 = cv2.rotate(aruco, cv2.ROTATE_90_CLOCKWISE)
        q = 22
        aruco_card = cv2.copyMakeBorder(aruco_rot90, q, q, q, q, cv2.BORDER_CONSTANT, value=(245, 245, 245))
        ch, cw = aruco_card.shape[:2]
        side[gy - ch : gy, 140 : 140 + cw] = aruco_card

        # 30 cm genişlik x 30 cm yükseklik kutu (duvarla kontrastlı koyu karton)
        ph = int(round(h_cm * 10 * ppm))
        side[gy - ph : gy, 580 : 580 + bl] = (90, 118, 152)

        res = self.engine.measure_dual_angle(top, side)
        self.assertLessEqual(abs(res["width"] - w_cm) / w_cm, 0.08, f"width={res['width']} expected={w_cm}")
        self.assertLessEqual(abs(res["length"] - l_cm) / l_cm, 0.08, f"length={res['length']} expected={l_cm}")
        self.assertLessEqual(abs(res["height"] - h_cm) / h_cm, 0.08, f"height={res['height']} expected={h_cm}")
        self.assertIsNotNone(res.get("top_preview_base64"))
        self.assertIsNotNone(res.get("side_preview_base64"))
        # Önizleme geçerli JPEG olmalı
        top_jpg = base64.b64decode(res["top_preview_base64"])
        self.assertTrue(top_jpg.startswith(b"\xff\xd8"))

    def test_v3_cluttered_desk_high_mad_small_product(self):
        """Gerçek dünya regresyonu: yüksek kenar MAD (>60) karmaşık masa + 8.5x12x7.5 cm küçük ürün."""
        ppm = 3.2  # 50 mm = 160 px
        w_cm, l_cm, h_cm = 8.5, 12.0, 7.5
        rng = np.random.default_rng(123)

        # Üst çekim: dış çerçevede koyu zemin + ortada açık ahşap masa (yüksek border MAD)
        th, tw = 1200, 1600
        top = np.full((th, tw, 3), (35, 40, 45), dtype=np.uint8)
        # Masa alanı (kadrajın %80'i)
        top[90:1110, 120:1480] = (155, 175, 195)
        noise = rng.normal(0, 8.0, (th, tw, 3)).astype(np.float32)
        top = np.clip(top.astype(np.float32) + noise, 0, 255).astype(np.uint8)

        # Sol üstte 50mm ArUco kartı
        marker_px = int(round(50.0 * ppm))
        aruco = BarcodeAndQRService.render_aruco_marker_bgr(0, marker_px)
        q = 24
        card = cv2.copyMakeBorder(aruco, q, q, q, q, cv2.BORDER_CONSTANT, value=(245, 245, 245))
        ch, cw = card.shape[:2]
        top[340 : 340 + ch, 240 : 240 + cw] = card

        # Masa üzerinde 8.5 x 12.0 cm koyu mavi/turuncu ürün kutusu
        pw = int(round(w_cm * 10 * ppm))
        pl = int(round(l_cm * 10 * ppm))
        px0, py0 = 700, 360
        top[py0 : py0 + pw, px0 : px0 + pl] = (165, 95, 45)
        # Ürün üzerinde beyaz etiket detayı
        top[py0 + 40 : py0 + 130, px0 + 60 : px0 + 260] = (235, 235, 235)

        # Yan çekim: üstte açık duvar, altta masa + 7.5 x 8.5 cm ürün
        sh, sw = 1100, 1500
        side = np.zeros((sh, sw, 3), dtype=np.uint8)
        gy = 780
        side[:gy, :] = (210, 212, 216)
        side[gy:, :] = (85, 100, 115)
        side = np.clip(side.astype(np.float32) + rng.normal(0, 6.0, (sh, sw, 3)), 0, 255).astype(np.uint8)
        side[gy - ch : gy, 220 : 220 + cw] = card
        ph = int(round(h_cm * 10 * ppm))
        side[gy - ph : gy, 680 : 680 + pw] = (165, 95, 45)

        res = self.engine.measure_dual_angle(top, side)
        self.assertLessEqual(abs(res["width"] - w_cm) / w_cm, 0.12, f"width={res['width']} expected={w_cm}")
        self.assertLessEqual(abs(res["length"] - l_cm) / l_cm, 0.12, f"length={res['length']} expected={l_cm}")
        self.assertLessEqual(abs(res["height"] - h_cm) / h_cm, 0.12, f"height={res['height']} expected={h_cm}")
        self.assertEqual(len(res["top_quad_norm"]), 8)
        self.assertEqual(len(res["side_quad_norm"]), 8)

        # Deterministiklik: aynı görsel çifti ikinci kez aynı sonucu üretmeli
        res2 = self.engine.measure_dual_angle(top, side)
        self.assertEqual(res["width"], res2["width"])
        self.assertEqual(res["length"], res2["length"])
        self.assertEqual(res["height"], res2["height"])

    def test_v3_auto_product_code_from_name_and_label(self):
        """Ürün adından ve etiket metninden otomatik ürün kodu üretimi."""
        c1 = BarcodeAndQRService.generate_product_code_from_name("Sensör Kutusu")
        self.assertTrue(c1.startswith("SEN-KUT-"), f"Beklenmeyen kod: {c1}")
        c2 = BarcodeAndQRService.generate_product_code_from_name("Bosch Matkap 500W")
        self.assertEqual(c2, "BOS-MAT-500W")
        c2_dup = BarcodeAndQRService.generate_product_code_from_name("Bosch Matkap 500W", existing_set={c2})
        self.assertEqual(c2_dup, "BOS-MAT-500W-2")

        code, name = BarcodeAndQRService.extract_label_info("SKU:ABC-99;NAME:Optik Sensör")
        self.assertEqual(code, "ABC-99")
        self.assertEqual(name, "Optik Sensör")
        plain_code, plain_name = BarcodeAndQRService.extract_label_info("PRD-7788")
        self.assertEqual(plain_code, "PRD-7788")
        self.assertIsNone(plain_name)

    def test_v4_live_detect_and_tap_to_select_product(self):
        """Canlı kamera karesi (live_detect_frame) ve ekrana dokun-seç (tap_norm) doğrulaması."""
        ppm = 3.0
        th, tw = 900, 1200
        rng = np.random.default_rng(7)
        frame = np.clip(
            np.full((th, tw, 3), (150, 170, 185), dtype=np.float32) + rng.normal(0, 6.0, (th, tw, 3)),
            0, 255,
        ).astype(np.uint8)

        # Sol tarafta 50mm ArUco kartı
        marker_px = int(round(50.0 * ppm))
        aruco = BarcodeAndQRService.render_aruco_marker_bgr(0, marker_px)
        card = cv2.copyMakeBorder(aruco, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=(245, 245, 245))
        ch, cw = card.shape[:2]
        frame[150 : 150 + ch, 80 : 80 + cw] = card

        # Masada iki farklı nesne: solda büyük yeşil defter (18x22 cm), sağda küçük mavi kutu (8x10 cm)
        frame[140:680, 360:760] = (75, 145, 85)   # büyük nesne
        frame[420:660, 860:1100] = (175, 80, 45)  # hedef küçük nesne (8x8 cm)

        # ArUco + otomatik canlı tespit (Marker Yanda modu)
        live_auto = self.engine.live_detect_frame(frame, is_side_view=False, marker_on_product=False)
        self.assertTrue(live_auto["marker_detected"])
        self.assertEqual(len(live_auto["marker_quad_norm"]), 8)
        self.assertTrue(live_auto["product_detected"])
        self.assertEqual(len(live_auto["product_quad_norm"]), 8)

        # Kullanıcı küçük mavi kutunun ortasına dokunduğunda (x=980/1200, y=540/900) tam o nesneyi seçmeli
        tap_x, tap_y = 980.0 / tw, 540.0 / th
        live_tap = self.engine.live_detect_frame(
            frame, is_side_view=False, tap_norm=(tap_x, tap_y), marker_on_product=False
        )
        self.assertTrue(live_tap["product_detected"])
        self.assertAlmostEqual(live_tap["estimated_primary_cm"], 8.0, delta=1.5)
        self.assertAlmostEqual(live_tap["estimated_secondary_cm"], 8.0, delta=1.5)

    def test_v5_marker_on_top_of_box_full_coverage(self):
        """Marker Kutu Üstünde modu: ArUco kutunun tam üstündeyken yeşil alan marker altını da deliksiz kaplamalı."""
        ppm = 3.0
        w_cm, l_cm, h_cm = 14.0, 20.0, 10.0
        rng = np.random.default_rng(99)

        # Üst çekim: ahşap masa üzerinde 14x20 cm kutu + ArUco kartı kutunun TAM ÜSTÜNDE (köşeye yakın)
        th, tw = 1000, 1400
        top = np.clip(
            np.full((th, tw, 3), (150, 170, 190), dtype=np.float32) + rng.normal(0, 7.0, (th, tw, 3)),
            0, 255,
        ).astype(np.uint8)
        pw = int(round(w_cm * 10 * ppm))
        pl = int(round(l_cm * 10 * ppm))
        bx0, by0 = 400, 290
        top[by0 : by0 + pw, bx0 : bx0 + pl] = (165, 85, 45)

        marker_px = int(round(50.0 * ppm))
        aruco = BarcodeAndQRService.render_aruco_marker_bgr(0, marker_px)
        card = cv2.copyMakeBorder(aruco, 22, 22, 22, 22, cv2.BORDER_CONSTANT, value=(245, 245, 245))
        ch, cw = card.shape[:2]
        # Kartı kutunun sol-üst bölgesinin içine koy (delik açılırsa uzunluk ~13 cm'ye düşer!)
        top[by0 + 40 : by0 + 40 + ch, bx0 + 35 : bx0 + 35 + cw] = card

        # Yan çekim: duvar + masa üzerinde 20x10 cm kutu + ArUco kartı kutunun ön yüzünde
        sh, sw = 900, 1400
        side = np.zeros((sh, sw, 3), dtype=np.uint8)
        gy = 700
        side[:gy, :] = (210, 215, 220)
        side[gy:, :] = (80, 95, 115)
        side = np.clip(side.astype(np.float32) + rng.normal(0, 6.0, (sh, sw, 3)), 0, 255).astype(np.uint8)
        ph = int(round(h_cm * 10 * ppm))
        side[gy - ph : gy, bx0 : bx0 + pl] = (165, 85, 45)
        side[gy - ph + 45 : gy - ph + 45 + ch, bx0 + 80 : bx0 + 80 + cw] = card

        live_top = self.engine.live_detect_frame(top, is_side_view=False, marker_on_product=True)
        self.assertTrue(live_top["marker_detected"])
        self.assertTrue(live_top["product_detected"])
        self.assertAlmostEqual(live_top["estimated_primary_cm"], w_cm, delta=1.2)
        self.assertAlmostEqual(live_top["estimated_secondary_cm"], l_cm, delta=1.5)

        res = self.engine.measure_dual_angle(
            top, side, top_marker_on_product=True, side_marker_on_product=True
        )
        self.assertLessEqual(abs(res["width"] - w_cm) / w_cm, 0.08, f"width={res['width']} expected={w_cm}")
        self.assertLessEqual(abs(res["length"] - l_cm) / l_cm, 0.08, f"length={res['length']} expected={l_cm}")
        self.assertLessEqual(abs(res["height"] - h_cm) / h_cm, 0.08, f"height={res['height']} expected={h_cm}")

    def test_v6_mobilesam_messy_side_view_background(self):
        """Lokal MobileSAM ONNX: karmaşık oda+monitör+masa arka planlı yan profilde kutuyu doğru seçmeli."""
        from app.services.mobilesam_service import MobileSamSegmenter

        sam = MobileSamSegmenter.get_instance()
        if not sam.is_available():
            self.skipTest("MobileSAM ONNX dosyaları bu ortamda kurulu değil.")

        ppm = 3.0
        l_cm, h_cm = 18.0, 9.0
        sh, sw = 900, 1400
        rng = np.random.default_rng(2026)

        # Karmaşık oda/monitör/raf arka planı + alt yarı masa
        side = np.zeros((sh, sw, 3), dtype=np.uint8)
        gy = 700
        side[:gy, :] = (205, 200, 195)
        # Arkada koyu monitör, pencere parlaması, raf çizgileri
        side[80:460, 120:620] = (45, 50, 58)
        side[120:420, 160:580] = (140, 155, 175)
        side[60:500, 950:1350] = (115, 105, 95)
        side[gy:, :] = (95, 115, 135)
        side = np.clip(side.astype(np.float32) + rng.normal(0, 7.0, (sh, sw, 3)), 0, 255).astype(np.uint8)

        # Ön planda 18x9 cm iki renkli (altı turuncu, üstü açık gri) kutu + ön yüzünde 5x5 cm ArUco
        pl = int(round(l_cm * 10 * ppm))
        ph = int(round(h_cm * 10 * ppm))
        bx0 = 430
        side[gy - ph : gy - ph // 2, bx0 : bx0 + pl] = (210, 205, 200)
        side[gy - ph // 2 : gy, bx0 : bx0 + pl] = (40, 110, 210)
        cv2.rectangle(side, (bx0, gy - ph), (bx0 + pl, gy), (50, 50, 50), 2)

        marker_px = int(round(50.0 * ppm))
        aruco = BarcodeAndQRService.render_aruco_marker_bgr(0, marker_px)
        card = cv2.copyMakeBorder(aruco, 18, 18, 18, 18, cv2.BORDER_CONSTANT, value=(248, 248, 248))
        ch, cw = card.shape[:2]
        side[gy - ph + 40 : gy - ph + 40 + ch, bx0 + 180 : bx0 + 180 + cw] = card

        live_side = self.engine.live_detect_frame(side, is_side_view=True, marker_on_product=True)
        self.assertTrue(live_side["marker_detected"])
        self.assertTrue(live_side["product_detected"])
        self.assertIn(
            live_side["method"],
            (
                "mobilesam_lr_pair",
                "mobilesam_lr_union",
                "mobilesam_ring",
                "mobilesam_ud_pair",
                "mobilesam_left",
                "mobilesam_right",
                "mobilesam_up",
                "mobilesam_down",
                "mobilesam_box",
                "marker_anchored_gc",
                "box_lab_diff",
            ),
        )
        self.assertAlmostEqual(live_side["estimated_primary_cm"], h_cm, delta=1.5)
        self.assertAlmostEqual(live_side["estimated_secondary_cm"], l_cm, delta=2.0)

    def test_v7_multi_size_aruco_id_and_card_only_rejection(self):
        """
        Çoklu ArUco ID otomatik tanıma (Üst: ID #0=50mm, Yan: ID #2=20mm) ve
        yalnızca beyaz ArUco kartını (~7.4x7.4 cm) ürün sanma hatasının regresyon testi.
        """
        # 1) Kit PDF üretimi geçerli PDF dönmeli
        kit_pdf = BarcodeAndQRService.generate_multi_size_aruco_kit_pdf(dpi=150)
        self.assertTrue(kit_pdf.startswith(b"%PDF-"))
        self.assertGreater(len(kit_pdf), 3000)

        # 2) İnce karton kutu: 15.0 x 21.5 x 4.2 cm
        #    Üst çekimde ID #0 (50 mm), yan çekimde ID #2 (20 mm) kutunun tam ortasında!
        w_cm, l_cm, h_cm = 15.0, 21.5, 4.2

        # Üst sahne (ppm = 2.6 px/mm -> 50 mm = 130 px)
        ppm_top = 2.6
        top_img = np.full((900, 1100, 3), (205, 208, 212), dtype=np.uint8)
        bw_top = int(round(l_cm * 10 * ppm_top))
        bh_top = int(round(w_cm * 10 * ppm_top))
        bx0, by0 = 260, 240
        cv2.rectangle(top_img, (bx0, by0), (bx0 + bw_top, by0 + bh_top), (112, 148, 186), -1)
        cv2.rectangle(top_img, (bx0, by0), (bx0 + bw_top, by0 + bh_top), (70, 98, 130), 3)
        # Beyaz kargo etiketi solda
        cv2.rectangle(top_img, (bx0 + 35, by0 + 80), (bx0 + 185, by0 + 185), (242, 242, 242), -1)
        m_top_px = int(round(50.0 * ppm_top))
        qz_top = int(round(10.0 * ppm_top))
        m_top_bgr = BarcodeAndQRService.render_aruco_marker_bgr(marker_id=0, side_px=m_top_px)
        mx_t = bx0 + bw_top // 2 - m_top_px // 2 + 25
        my_t = by0 + bh_top // 2 - m_top_px // 2
        cv2.rectangle(top_img, (mx_t - qz_top, my_t - qz_top), (mx_t + m_top_px + qz_top, my_t + m_top_px + qz_top), (248, 248, 248), -1)
        top_img[my_t : my_t + m_top_px, mx_t : mx_t + m_top_px] = m_top_bgr

        # Yan sahne (karmaşık ofis arka planı, ppm = 3.2 px/mm -> 20 mm = 64 px)
        ppm_side = 3.2
        side_img = np.full((800, 1100, 3), (95, 102, 110), dtype=np.uint8)
        cv2.rectangle(side_img, (0, 520), (1100, 800), (205, 210, 212), -1)  # açık masa
        cv2.rectangle(side_img, (60, 80), (960, 360), (215, 220, 218), -1)  # arka pano
        cv2.rectangle(side_img, (120, 330), (980, 460), (45, 55, 52), -1)   # koyu eşya
        bw_side = int(round(l_cm * 10 * ppm_side))
        bh_side = int(round(h_cm * 10 * ppm_side))
        sx0, sy0 = 200, 525 - bh_side
        cv2.rectangle(side_img, (sx0, sy0), (sx0 + bw_side, sy0 + bh_side), (110, 150, 192), -1)
        cv2.rectangle(side_img, (sx0, sy0), (sx0 + bw_side, sy0 + bh_side), (68, 96, 128), 3)
        m_side_px = int(round(20.0 * ppm_side))
        qz_side = int(round(4.0 * ppm_side))
        m_side_bgr = BarcodeAndQRService.render_aruco_marker_bgr(marker_id=2, side_px=m_side_px)
        mx_s = sx0 + bw_side // 2 - m_side_px // 2
        my_s = sy0 + bh_side // 2 - m_side_px // 2
        cv2.rectangle(side_img, (mx_s - qz_side, my_s - qz_side), (mx_s + m_side_px + qz_side, my_s + m_side_px + qz_side), (248, 248, 248), -1)
        side_img[my_s : my_s + m_side_px, mx_s : mx_s + m_side_px] = m_side_bgr

        engine = DualAngleDimensionEngine(marker_size_mm=50.0, expected_marker_id=0)
        res = engine.measure_dual_angle(
            top_img,
            side_img,
            top_marker_on_product=True,
            side_marker_on_product=True,
        )
        # Yan görselde ID #2 otomatik 20 mm olarak tanınmalı!
        self.assertEqual(res["calibration_metrics"]["top_marker_size_mm"], 50.0)
        self.assertEqual(res["calibration_metrics"]["side_marker_size_mm"], 20.0)
        # Beyaz kart (7.4x7.4 cm) değil gerçek kutu (15.0x21.5x4.2 cm) dönmeli!
        self.assertAlmostEqual(res["width"], w_cm, delta=1.5)
        self.assertAlmostEqual(res["length"], l_cm, delta=1.5)
        self.assertAlmostEqual(res["height"], h_cm, delta=1.2)

    def test_v8_depth_and_top_prior_and_edge_clamp(self):
        """
        Fikir 1+2+4 regresyonu:
        1) DepthAnythingEstimator lokal ONNX modeli yüklenip derinlik haritası üretmeli.
        2) Marker sağ kenarda (w-1, h-1) iken _run_marker_anchored_grabcut_mask IndexError vermemeli.
        3) Yan canlı tespitte üst çekim (W, L) kılavuzu (expected_horiz_cm) ve küçük kart uyarısı çalışmalı.
        """
        from app.services.depth_service import DepthAnythingEstimator

        depth_est = DepthAnythingEstimator.get_instance()
        self.assertTrue(depth_est.is_available(), "Depth Anything V2 Small ONNX yüklü olmalıdır.")

        # 1) Sağ kenarda IndexError regresyonu (bugünkü task-736.log satır 21)
        dummy_bgr = np.full((600, 800, 3), (120, 150, 180), dtype=np.uint8)
        dummy_valid = np.full((600, 800), 255, dtype=np.uint8)
        dummy_card = np.zeros((600, 800), dtype=np.uint8)
        dummy_card[540:600, 740:800] = 255
        # Hata fırlatmadan çalışmalı
        DualAngleDimensionEngine._run_marker_anchored_grabcut_mask(
            dummy_bgr, dummy_valid, dummy_card, np.array([200.0, 128.0, 128.0], dtype=np.float32),
            marker_center=(799, 599), is_side_view=False,
        )

        # 2) Derinlik haritası üretimi
        dmap = depth_est.predict_depth_map(dummy_bgr)
        self.assertIsNotNone(dmap)
        self.assertEqual(dmap.shape, (600, 800))

        # 3) Yan canlı tespitte expected_horiz_cm kılavuzu
        ppm = 2.5
        side_img = np.full((700, 1000, 3), (85, 92, 98), dtype=np.uint8)
        cv2.rectangle(side_img, (0, 470), (1000, 700), (200, 205, 208), -1)
        bw, bh = int(round(21.5 * 10 * ppm)), int(round(5.0 * 10 * ppm))
        sx0, sy0 = 220, 475 - bh
        cv2.rectangle(side_img, (sx0, sy0), (sx0 + bw, sy0 + bh), (112, 148, 186), -1)
        m_px = int(round(20.0 * ppm))
        qz = int(round(4.0 * ppm))
        m_bgr = BarcodeAndQRService.render_aruco_marker_bgr(marker_id=2, side_px=m_px)
        mx_s = sx0 + bw // 2 - m_px // 2
        my_s = sy0 + bh // 2 - m_px // 2
        cv2.rectangle(side_img, (mx_s - qz, my_s - qz), (mx_s + m_px + qz, my_s + m_px + qz), (248, 248, 248), -1)
        side_img[my_s : my_s + m_px, mx_s : mx_s + m_px] = m_bgr

        eng = DualAngleDimensionEngine(marker_size_mm=50.0, expected_marker_id=0)
        live = eng.live_detect_frame(
            side_img,
            is_side_view=True,
            marker_on_product=True,
            expected_horiz_cm=(14.5, 21.5),
        )
        self.assertTrue(live["marker_detected"])
        self.assertEqual(live["marker_id"], 2)
        self.assertTrue(live["product_detected"])
        self.assertAlmostEqual(live["estimated_primary_cm"], 5.0, delta=1.5)
        self.assertAlmostEqual(live["estimated_secondary_cm"], 21.5, delta=2.0)

    def test_v9_crooked_aruco_35deg_on_side_view(self):
        """
        Yan çekimde ArUco etiketi kutuya 35° yamuk yapıştırılsa bile:
        - Yeşil kutu ArUco açısına göre şişmemeli, kutunun kendi yatay/dikey kenarına oturmalı
        - Yükseklik (H) ve yatay genişlik doğru ayrılmalı.
        """
        ppm = 2.6
        side_img = np.full((720, 1080, 3), (82, 88, 96), dtype=np.uint8)
        cv2.rectangle(side_img, (0, 500), (1080, 720), (195, 202, 208), -1)
        bw, bh = int(round(22.0 * 10 * ppm)), int(round(8.0 * 10 * ppm))
        sx0, sy0 = 240, 504 - bh
        cv2.rectangle(side_img, (sx0, sy0), (sx0 + bw, sy0 + bh), (118, 152, 188), -1)

        # 30mm ArUco kartını (ID #1) 35° döndürerek kutunun ortasına yamuk yapıştır
        m_px = int(round(30.0 * ppm))
        qz = int(round(6.0 * ppm))
        card_side = m_px + 2 * qz
        card = np.full((card_side, card_side, 3), 248, dtype=np.uint8)
        card[qz : qz + m_px, qz : qz + m_px] = BarcodeAndQRService.render_aruco_marker_bgr(marker_id=1, side_px=m_px)
        pad = card_side
        canvas = np.zeros((card_side + 2 * pad, card_side + 2 * pad, 3), dtype=np.uint8)
        mask_c = np.zeros((card_side + 2 * pad, card_side + 2 * pad), dtype=np.uint8)
        canvas[pad : pad + card_side, pad : pad + card_side] = card
        mask_c[pad : pad + card_side, pad : pad + card_side] = 255
        ctr = (canvas.shape[1] / 2.0, canvas.shape[0] / 2.0)
        rot_m = cv2.getRotationMatrix2D(ctr, 35.0, 1.0)
        rot_card = cv2.warpAffine(canvas, rot_m, (canvas.shape[1], canvas.shape[0]), flags=cv2.INTER_LINEAR)
        rot_mask = cv2.warpAffine(mask_c, rot_m, (canvas.shape[1], canvas.shape[0]), flags=cv2.INTER_NEAREST)

        box_cx = sx0 + bw // 2
        box_cy = sy0 + bh // 2
        rh, rw = rot_card.shape[:2]
        x0 = box_cx - rw // 2
        y0 = box_cy - rh // 2
        roi = side_img[y0 : y0 + rh, x0 : x0 + rw]
        roi[rot_mask > 0] = rot_card[rot_mask > 0]

        eng = DualAngleDimensionEngine(marker_size_mm=50.0, expected_marker_id=0)
        live = eng.live_detect_frame(
            side_img,
            is_side_view=True,
            marker_on_product=True,
            expected_horiz_cm=(15.0, 22.0),
        )
        self.assertTrue(live["marker_detected"])
        self.assertEqual(live["marker_id"], 1)
        self.assertTrue(live["product_detected"])
        self.assertAlmostEqual(live["estimated_primary_cm"], 8.0, delta=1.5)
        self.assertAlmostEqual(live["estimated_secondary_cm"], 22.0, delta=2.0)

        side_res = eng.analyze_side_view(
            side_img,
            marker_on_product=True,
            expected_horiz_cm=(15.0, 22.0),
        )
        self.assertAlmostEqual(side_res["height_cm"], 8.0, delta=1.2)
        self.assertAlmostEqual(side_res["side_horizontal_cm"], 22.0, delta=1.8)


if __name__ == "__main__":
    unittest.main()
