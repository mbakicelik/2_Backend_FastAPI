"""
Çift Açılı Görüntü İşleme ve Boyut Ölçüm Motoru (5x5 cm ArUco Marker).

İyileştirmeler:
- P0-1: OpenCV 4.x ve 5.x uyumlu `ids` (reshape(-1)) ve `corners` (reshape(-1, 2)) okuma.
- P0-2: Konfigüre edilebilir `marker_size_mm` (ENV: ARUCO_MARKER_SIZE_MM) ve yanıtta bildirimi.
- P0-3: Marker bulunamazsa sessiz yedek akış yerine açıklayıcı ValueError (HTTP 422);
        yalnızca DICT_5X5_50 sözlüğü ve beklenen marker ID seçimi; güven skoru (confidence),
        uyarı listesi (warnings), makul boyut sınırı (1..300 cm), üst ve yan görüntü yatay
        uzunluk çapraz doğrulaması.
- P0-4: Marker köşelerinden kameranın dikey/yatay yönüne hizalı homografi rektifikasyonu.
- P1-3: Uzun kenarı 2000 px'e ölçekleme ve görüntü alanına göre göreli eşikler.
- V2 Gerçek Dünya İyileştirmeleri:
        * A4 kağıt / beyaz marker kartı kenar-sınırlı flood-fill maskeleme.
        * Kenar varyansı (MAD) tabanlı ortam tespiti: gerçek fotoğraflarda GrabCut +
          kenar gradyan puanlaması + kadraj kenarına yapışık masa/duvar konturu cezası.
        * Yan profilde döndürülmüş dikdörtgen eksenlerinden kesin dikey (yükseklik) ayrımı.
        * Doğrulama için yeşil ürün kutusu & mavi ArUco çizili base64 JPEG önizlemeler ve
          yapılandırılmış sunucu ölçüm logları.
"""
from __future__ import annotations

import base64
import logging
import math
import os
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from app.services.barcode_service import BarcodeAndQRService
from app.services.depth_service import DepthAnythingEstimator
from app.services.mobilesam_service import MobileSamSegmenter

logger = logging.getLogger("smart_warehouse_backend.vision")

ARUCO_MARKER_SIZE_MM: float = float(os.getenv("ARUCO_MARKER_SIZE_MM", "50.0"))
ARUCO_MARKER_SIZE_CM: float = ARUCO_MARKER_SIZE_MM / 10.0

# Çoklu ArUco boyutu otomatik tanıma tablosu (varsayılan 50 mm modunda ID'ye göre):
#   ID #0 -> 50 mm (5×5 cm, büyük koliler)
#   ID #1 -> 30 mm (3×3 cm, standart / ince kutular)
#   ID #2 -> 20 mm (2×2 cm, çok küçük / ince ürünler)
ARUCO_ID_SIZE_MAP_MM: Dict[int, float] = {
    0: 50.0,
    1: 30.0,
    2: 20.0,
}

MIN_VALID_DIM_CM = 1.0
MAX_VALID_DIM_CM = 300.0
MAX_ASPECT_RATIO_WARN = 15.0
LENGTH_CROSS_CHECK_WARN_RATIO = 0.03


class DualAngleDimensionEngine:
    """
    Çift açılı (Kuşbakışı Üst Görsel + Yan Profil Görsel) görüntü işleme motoru.

    Koplanarite Kuralı (P0-4):
    - Üst (kuşbakışı) çekimde 5x5 cm ArUco marker ürünün ÜST yüzeyiyle aynı düzleme
      yerleştirilmelidir (kamera mesafesi kaynaklı paralaks hatasını önlemek için).
    - Yan (profil) çekimde marker ürünün ön yüzüyle aynı derinlik düzleminde ve zemin
      hizasında dik konumlandırılmalıdır.
    """

    def __init__(
        self,
        marker_size_mm: Optional[float] = None,
        expected_marker_id: int = 0,
        allow_unverified_fallback: bool = False,
        max_edge_px: int = 2000,
        auto_id_sizes: bool = True,
    ):
        env_mm = float(os.getenv("ARUCO_MARKER_SIZE_MM", str(ARUCO_MARKER_SIZE_MM)))
        self.marker_size_mm = float(marker_size_mm if marker_size_mm is not None else env_mm)
        self.expected_marker_id = expected_marker_id
        self.allow_unverified_fallback = allow_unverified_fallback
        self.max_edge_px = max_edge_px
        self.auto_id_sizes = auto_id_sizes

    def _resolve_marker_size_mm(self, marker_id: int) -> float:
        """
        Varsayılan 50 mm yapılandırmasında ID #0=50mm, ID #1=30mm, ID #2=20mm olarak
        otomatik ölçek belirler; kullanıcı özel bir marker_size_mm (örn. 75mm) verdiyse onu korur.
        """
        if self.auto_id_sizes and abs(self.marker_size_mm - 50.0) < 1e-3 and marker_id in ARUCO_ID_SIZE_MAP_MM:
            return float(ARUCO_ID_SIZE_MAP_MM[marker_id])
        return float(self.marker_size_mm)

    @staticmethod
    def _resize_for_processing(image_bgr: np.ndarray, max_edge_px: int) -> Tuple[np.ndarray, float]:
        """P1-3: Yüksek çözünürlüklü (12-50 MP) telefon fotoğraflarını sabit uzun kenara ölçekler."""
        h, w = image_bgr.shape[:2]
        long_edge = max(h, w)
        if long_edge <= max_edge_px:
            return image_bgr, 1.0
        scale = max_edge_px / float(long_edge)
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        resized = cv2.resize(image_bgr, (new_w, new_h), interpolation=cv2.INTER_AREA)
        return resized, scale

    @staticmethod
    def _extract_ids_and_corners(corners: Any, ids: Any) -> List[Tuple[int, np.ndarray]]:
        """
        P0-1: OpenCV 4.x (`ids` shape (N,1), `corners` tuple of (1,4,2)) ve
        OpenCV 5.x (`ids` shape (N,), `corners` tuple/list of (1,4,2) veya (4,2))
        çıktılarını sürüm bağımsız güvenli şekilde ayrıştırır.
        """
        if corners is None or len(corners) == 0:
            return []
        ids_flat: Optional[np.ndarray] = None
        if ids is not None:
            ids_arr = np.asarray(ids)
            if ids_arr.size > 0:
                ids_flat = ids_arr.reshape(-1)

        parsed: List[Tuple[int, np.ndarray]] = []
        for idx, c in enumerate(corners):
            pts = np.asarray(c, dtype=np.float32).reshape(-1, 2)
            if pts.shape != (4, 2):
                continue
            m_id = int(ids_flat[idx]) if (ids_flat is not None and idx < len(ids_flat)) else 0
            parsed.append((m_id, pts))
        return parsed

    @staticmethod
    def _order_corners_upright(pts: np.ndarray) -> np.ndarray:
        """
        Marker'ın 4 köşesini görüntü koordinatlarında saat yönünde
        [Sol-Üst, Sağ-Üst, Sağ-Alt, Sol-Alt] sırasına dizer.
        Böylece fiziksel ArUco kartı 90°/180° döndürülmüş yerleştirilse bile
        rektifiye görüntü dikey/yatay eksenini (yerçekimi yönünü) korur.
        """
        center = pts.mean(axis=0)
        angles = np.arctan2(pts[:, 1] - center[1], pts[:, 0] - center[0])
        order = np.argsort(angles)
        return pts[order].astype(np.float32)

    def _detect_aruco_marker(self, image_bgr: np.ndarray) -> Optional[Dict[str, Any]]:
        """
        Yalnızca DICT_5X5_50 sözlüğünde ArUco marker arar (P0-3: yanlış pozitifleri önler).
        Çoklu marker varsa beklenen ID'yi (varsayılan 0) seçer.
        """
        if not hasattr(cv2, "aruco"):
            return None

        aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_5X5_50)
        params = cv2.aruco.DetectorParameters()
        if hasattr(cv2.aruco, "CORNER_REFINE_SUBPIX"):
            params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
        # Yan açı, uzak mesafe ve düşük ışık/parlama altında daha hassas ArUco tespiti
        params.minMarkerPerimeterRate = 0.012
        params.maxMarkerPerimeterRate = 4.0
        params.adaptiveThreshWinSizeMin = 3
        params.adaptiveThreshWinSizeMax = 35
        params.adaptiveThreshWinSizeStep = 4
        params.polygonalApproxAccuracyRate = 0.05
        params.minCornerDistanceRate = 0.03

        def _run_detect(img_in: np.ndarray) -> List[Tuple[int, np.ndarray]]:
            if hasattr(cv2.aruco, "ArucoDetector"):
                det = cv2.aruco.ArucoDetector(aruco_dict, params)
                c, i, _ = det.detectMarkers(img_in)
            else:
                c, i, _ = cv2.aruco.detectMarkers(img_in, aruco_dict, parameters=params)
            return self._extract_ids_and_corners(c, i)

        detections = _run_detect(image_bgr)
        if not detections:
            # Düşük kontrast / yan ışık gölgesi için CLAHE kontrast güçlendirmeli ikinci geçiş
            gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY) if len(image_bgr.shape) == 3 else image_bgr
            clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
            enhanced = clahe.apply(gray)
            detections = _run_detect(enhanced)

        if not detections:
            return None

        chosen_id, pts = detections[0]
        if self.expected_marker_id is not None:
            matching = [d for d in detections if d[0] == self.expected_marker_id]
            if matching:
                matching.sort(key=lambda d: cv2.contourArea(d[1]), reverse=True)
                chosen_id, pts = matching[0]
            else:
                detections.sort(key=lambda d: cv2.contourArea(d[1]), reverse=True)
                chosen_id, pts = detections[0]
        else:
            detections.sort(key=lambda d: cv2.contourArea(d[1]), reverse=True)
            chosen_id, pts = detections[0]

        pts = self._order_corners_upright(pts)

        top_px = float(np.linalg.norm(pts[1] - pts[0])) + 1.0
        right_px = float(np.linalg.norm(pts[2] - pts[1])) + 1.0
        bottom_px = float(np.linalg.norm(pts[3] - pts[2])) + 1.0
        left_px = float(np.linalg.norm(pts[0] - pts[3])) + 1.0

        horiz_px = (top_px + bottom_px) / 2.0
        vert_px = (left_px + right_px) / 2.0
        mean_side_px = (horiz_px + vert_px) / 2.0

        edge_lengths = [top_px, right_px, bottom_px, left_px]
        perspective_ratio = max(edge_lengths) / max(1e-6, min(edge_lengths))

        h_img, w_img = image_bgr.shape[:2]
        x_min = int(max(0, np.floor(np.min(pts[:, 0]))))
        y_min = int(max(0, np.floor(np.min(pts[:, 1]))))
        x_max = int(min(w_img - 1, np.ceil(np.max(pts[:, 0]))))
        y_max = int(min(h_img - 1, np.ceil(np.max(pts[:, 1]))))

        margin_x = max(8, int(w_img * 0.015))
        margin_y = max(8, int(h_img * 0.015))
        near_border = (
            x_min <= margin_x
            or y_min <= margin_y
            or x_max >= (w_img - 1 - margin_x)
            or y_max >= (h_img - 1 - margin_y)
        )

        eff_marker_mm = self._resolve_marker_size_mm(chosen_id)

        return {
            "marker_id": chosen_id,
            "marker_size_mm": eff_marker_mm,
            "corners": pts,
            "bbox": (x_min, y_min, x_max - x_min + 1, y_max - y_min + 1),
            "mean_side_px": mean_side_px,
            "vert_side_px": vert_px,
            "ppm_mean": mean_side_px / eff_marker_mm,
            "ppm_vertical": vert_px / eff_marker_mm,
            "perspective_ratio": perspective_ratio,
            "near_border": near_border,
            "multiple_markers": len(detections) > 1,
        }

    @staticmethod
    def _estimate_border_stats(
        image_bgr: np.ndarray, valid_mask: Optional[np.ndarray] = None
    ) -> Tuple[np.ndarray, float, float]:
        """
        Görüntünün geçerli bölgesinin dış %2.5 kenar şeridinden medyan arka plan rengini (BGR),
        medyan sapmayı (MAD) ve 90. yüzdelik sapmayı (p90) hesaplar.
        Sentetik/düz stüdyo zeminlerde MAD ≈ 0 ve p90 ≈ 0; gerçek fotoğraflarda veya
        yan çekimdeki duvar+masa geçişlerinde p90 yüksek olur.
        """
        h, w = image_bgr.shape[:2]
        if valid_mask is None:
            strip_y = max(4, int(h * 0.025))
            strip_x = max(4, int(w * 0.025))
            samples = np.concatenate(
                [
                    image_bgr[:strip_y, :, :].reshape(-1, 3),
                    image_bgr[-strip_y:, :, :].reshape(-1, 3),
                    image_bgr[:, :strip_x, :].reshape(-1, 3),
                    image_bgr[:, -strip_x:, :].reshape(-1, 3),
                ],
                axis=0,
            )
        else:
            erode_px = max(6, int(round(min(h, w) * 0.03)))
            k = cv2.getStructuringElement(cv2.MORPH_RECT, (erode_px * 2 + 1, erode_px * 2 + 1))
            inner = cv2.erode(valid_mask, k)
            border_band = (valid_mask > 0) & (inner == 0)
            samples = image_bgr[border_band]
            if len(samples) < 50:
                samples = image_bgr[valid_mask > 0]
            if len(samples) == 0:
                samples = image_bgr.reshape(-1, 3)

        med_bgr = np.median(samples, axis=0).astype(np.float32)
        dists = np.linalg.norm(samples.astype(np.float32) - med_bgr, axis=1)
        bgr_mad = float(np.median(dists))
        bgr_p90 = float(np.percentile(dists, 90))
        return med_bgr.astype(np.uint8), bgr_mad, bgr_p90

    def _rectify_image_by_marker(
        self, image_bgr: np.ndarray, marker_info: Dict[str, Any]
    ) -> Tuple[np.ndarray, np.ndarray, Dict[str, Any], float]:
        """
        P0-4: Marker'ın 4 köşesinden homografi hesaplayarak görüntüyü marker düzlemine
        rektifiye eder ve geçerli kamera piksellerini gösteren `valid_mask` döner.
        """
        pts = self._order_corners_upright(marker_info["corners"])
        h, w = image_bgr.shape[:2]

        raw_side = float(marker_info["mean_side_px"])
        target_side = max(80.0, raw_side)

        s = target_side - 1.0
        dst_marker = np.array([[0.0, 0.0], [s, 0.0], [s, s], [0.0, s]], dtype=np.float32)
        H = cv2.getPerspectiveTransform(pts, dst_marker)

        img_corners = np.array(
            [[[0.0, 0.0]], [[w - 1.0, 0.0]], [[w - 1.0, h - 1.0]], [[0.0, h - 1.0]]],
            dtype=np.float32,
        )
        warped_corners = cv2.perspectiveTransform(img_corners, H).reshape(-1, 2)
        min_xy = np.floor(warped_corners.min(axis=0))
        max_xy = np.ceil(warped_corners.max(axis=0))
        out_w = int(max_xy[0] - min_xy[0]) + 1
        out_h = int(max_xy[1] - min_xy[1]) + 1

        max_canvas = 2400
        if max(out_w, out_h) > max_canvas:
            scale_down = max_canvas / float(max(out_w, out_h))
            target_side *= scale_down
            s = target_side - 1.0
            dst_marker = np.array([[0.0, 0.0], [s, 0.0], [s, s], [0.0, s]], dtype=np.float32)
            H = cv2.getPerspectiveTransform(pts, dst_marker)
            warped_corners = cv2.perspectiveTransform(img_corners, H).reshape(-1, 2)
            min_xy = np.floor(warped_corners.min(axis=0))
            max_xy = np.ceil(warped_corners.max(axis=0))
            out_w = int(max_xy[0] - min_xy[0]) + 1
            out_h = int(max_xy[1] - min_xy[1]) + 1

        tx, ty = -float(min_xy[0]), -float(min_xy[1])
        T = np.array([[1.0, 0.0, tx], [0.0, 1.0, ty], [0.0, 0.0, 1.0]], dtype=np.float64)
        H_shifted = T @ H

        bg_bgr, _, _ = self._estimate_border_stats(image_bgr)
        rectified = cv2.warpPerspective(
            image_bgr,
            H_shifted,
            (out_w, out_h),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=tuple(int(v) for v in bg_bgr),
        )

        # Geçerli (warp boşluğu olmayan) kamera pikselleri maskesi
        src_valid = np.full((h, w), 255, dtype=np.uint8)
        valid_mask = cv2.warpPerspective(
            src_valid,
            H_shifted,
            (out_w, out_h),
            flags=cv2.INTER_NEAREST,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=0,
        )

        rect_pts = cv2.perspectiveTransform(pts.reshape(-1, 1, 2), H_shifted).reshape(-1, 2)
        rx0 = int(max(0, np.floor(rect_pts[:, 0].min())))
        ry0 = int(max(0, np.floor(rect_pts[:, 1].min())))
        rx1 = int(min(out_w - 1, np.ceil(rect_pts[:, 0].max())))
        ry1 = int(min(out_h - 1, np.ceil(rect_pts[:, 1].max())))

        eff_marker_mm = float(marker_info.get("marker_size_mm", self.marker_size_mm))
        ppm_rect = target_side / eff_marker_mm
        try:
            H_inv = np.linalg.inv(H_shifted)
        except np.linalg.LinAlgError:
            H_inv = None
        rect_marker_info = {
            **marker_info,
            "corners": rect_pts,
            "bbox": (rx0, ry0, rx1 - rx0 + 1, ry1 - ry0 + 1),
            "mean_side_px": target_side,
            "vert_side_px": target_side,
            "ppm_mean": ppm_rect,
            "ppm_vertical": ppm_rect,
            "H_shifted": H_shifted,
            "H_inv": H_inv,
        }
        return rectified, valid_mask, rect_marker_info, ppm_rect

    @staticmethod
    def _build_marker_exclusion_mask(
        image_bgr: np.ndarray,
        valid_mask: np.ndarray,
        marker_info: Dict[str, Any],
        bg_bgr: np.ndarray,
    ) -> Tuple[np.ndarray, bool]:
        """
        ArUco marker karesini + quiet-zone bölgesini ve eğer marker bir A4/beyaz kağıt
        üzerindeyse (zemin beyaz değilken) marker'a bağlı beyaz kağıt parçasını maskeler.
        Dönen bool: geniş kağıt/kart alanı tespit edildi mi?
        """
        img_h, img_w = image_bgr.shape[:2]
        valid_area = max(1.0, float(np.count_nonzero(valid_mask)))
        excluded = np.zeros((img_h, img_w), dtype=np.uint8)

        mx, my, mw, mh = marker_info["bbox"]
        side = max(mw, mh)
        pad = max(6, int(round(side * 0.28)))
        x0 = max(0, mx - pad)
        y0 = max(0, my - pad)
        x1 = min(img_w, mx + mw + pad)
        y1 = min(img_h, my + mh + pad)
        excluded[y0:y1, x0:x1] = 255

        # Quiet-zone halkasından kağıt rengini örnekle
        inner_pad = max(2, int(round(side * 0.06)))
        outer_pad = max(inner_pad + 3, int(round(side * 0.18)))
        ring_mask = np.zeros((img_h, img_w), dtype=np.uint8)
        rx0 = max(0, mx - outer_pad)
        ry0 = max(0, my - outer_pad)
        rx1 = min(img_w, mx + mw + outer_pad)
        ry1 = min(img_h, my + mh + outer_pad)
        ring_mask[ry0:ry1, rx0:rx1] = 255
        ix0 = max(0, mx - inner_pad)
        iy0 = max(0, my - inner_pad)
        ix1 = min(img_w, mx + mw + inner_pad)
        iy1 = min(img_h, my + mh + inner_pad)
        ring_mask[iy0:iy1, ix0:ix1] = 0
        ring_mask &= valid_mask

        ring_pixels = image_bgr[ring_mask > 0]
        if len(ring_pixels) < 20:
            return excluded, False

        lab_img = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
        ring_lab = lab_img[ring_mask > 0]
        paper_lab = np.median(ring_lab, axis=0)
        bg_lab = cv2.cvtColor(bg_bgr.reshape(1, 1, 3), cv2.COLOR_BGR2LAB).astype(np.float32).reshape(3)

        # Kağıt parlak ve nötr beyaz olmalı, arka plan ise kağıttan belirgin farklı olmalı
        paper_chroma = abs(float(paper_lab[1]) - 128.0) + abs(float(paper_lab[2]) - 128.0)
        bg_to_paper_dist = float(np.linalg.norm(paper_lab - bg_lab))
        if paper_lab[0] < 165.0 or paper_chroma > 28.0 or bg_to_paper_dist < 14.0:
            return excluded, False

        # Kağıt benzeri pikselleri bul (parlaklık + renk yakınlığı)
        # L kanalına biraz daha esnek, a/b krominansa sıkı yaklaşarak gölgeli A4 kağıdını da yakala
        dl = np.abs(lab_img[:, :, 0] - paper_lab[0])
        da = np.abs(lab_img[:, :, 1] - paper_lab[1])
        db = np.abs(lab_img[:, :, 2] - paper_lab[2])
        chroma_map = np.abs(lab_img[:, :, 1] - 128.0) + np.abs(lab_img[:, :, 2] - 128.0)

        paper_like = (
            (dl < 32.0)
            & (da < 12.0)
            & (db < 12.0)
            & (chroma_map < 32.0)
            & (lab_img[:, :, 0] > 145.0)
            & (valid_mask > 0)
        ).astype(np.uint8) * 255

        # Güçlü kenarları bariyer yap ki bitişik açık renkli ürünlere sızmasın
        gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
        strong_edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 50, 140)
        strong_edges[y0:y1, x0:x1] = 0  # Marker içi kenarları bariyer yapma
        paper_like[strong_edges > 0] = 0

        # Marker quiet-zone'unu paper_like içine bağla
        paper_like[y0:y1, x0:x1] = 255

        num_labels, labels = cv2.connectedComponents(paper_like, connectivity=4)
        seed_cy = min(img_h - 1, max(0, my + mh // 2))
        seed_cx = min(img_w - 1, max(0, mx + mw // 2))
        marker_label = int(labels[seed_cy, seed_cx])
        if marker_label <= 0:
            return excluded, False

        paper_comp = (labels == marker_label).astype(np.uint8) * 255
        # A4 üzerindeki küçük baskı yazıları/cetvel deliklerini kapat
        fill_k = max(9, int(round(side * 0.14)) | 1)
        paper_closed = cv2.morphologyEx(
            paper_comp,
            cv2.MORPH_CLOSE,
            cv2.getStructuringElement(cv2.MORPH_RECT, (fill_k, fill_k)),
            iterations=2,
        )

        # Dış konturun içini doldur (A4 üzerindeki yazı/çizgiler de maskelensin)
        cnts, _ = cv2.findContours(paper_closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        filled_paper = np.zeros_like(paper_closed)
        for c in cnts:
            if cv2.pointPolygonTest(c, (float(seed_cx), float(seed_cy)), False) >= 0:
                cv2.drawContours(filled_paper, [c], -1, 255, thickness=cv2.FILLED)
                break

        paper_area = float(np.count_nonzero(filled_paper))
        marker_box_area = float(max(1, (x1 - x0) * (y1 - y0)))
        # Yakın çekimde A4 kağıdı kadrajın %72'sine kadar çıkabilir; %72 üstünde sızma riskine karşı iptal et
        if paper_area <= marker_box_area * 1.35 or paper_area > valid_area * 0.72:
            return excluded, False

        # Biraz genişleterek kağıt kenar halelerini temizle
        dil_k = max(5, int(round(min(img_h, img_w) * 0.006)) | 1)
        filled_paper = cv2.dilate(
            filled_paper, cv2.getStructuringElement(cv2.MORPH_RECT, (dil_k, dil_k)), iterations=1
        )
        excluded = cv2.bitwise_or(excluded, filled_paper)
        return excluded, True

    @staticmethod
    def _build_marker_card_mask(
        image_bgr: np.ndarray,
        valid_mask: np.ndarray,
        marker_info: Dict[str, Any],
    ) -> np.ndarray:
        """
        'Marker Kutu Üstünde' modu için ArUco siyah karesi + beyaz quiet-zone çerçevesini
        (yaklaşık %24 dış pay) temsil eden ikili maskeyi döner. Beyaz kutuya taşma yapmamak
        için A4 flood-fill uygulamaz.
        """
        img_h, img_w = image_bgr.shape[:2]
        card = np.zeros((img_h, img_w), dtype=np.uint8)
        mx, my, mw, mh = marker_info["bbox"]
        side = max(mw, mh)
        pad = max(6, int(round(side * 0.24)))
        x0 = max(0, mx - pad)
        y0 = max(0, my - pad)
        x1 = min(img_w, mx + mw + pad)
        y1 = min(img_h, my + mh + pad)
        card[y0:y1, x0:x1] = 255
        card[valid_mask == 0] = 0
        return card

    @staticmethod
    def _keep_marker_connected_filled(
        mask: np.ndarray,
        card_mask: np.ndarray,
        marker_center: Tuple[int, int],
        close_kernel: np.ndarray,
    ) -> np.ndarray:
        """
        'Marker Kutu Üstünde' modunda ArUco kartını ürün maskesiyle birleştirir,
        küçük boşlukları kapatır, yalnızca ArUco merkezini içeren bağlı bileşeni tutar
        ve içindeki delikleri doldurur.
        """
        combined = cv2.bitwise_or(mask, card_mask)
        combined = cv2.morphologyEx(combined, cv2.MORPH_CLOSE, close_kernel, iterations=2)
        h, w = combined.shape[:2]
        cx = max(0, min(w - 1, marker_center[0]))
        cy = max(0, min(h - 1, marker_center[1]))

        n_cc, labels = cv2.connectedComponents(combined, connectivity=8)
        m_lbl = int(labels[cy, cx])
        if m_lbl <= 0:
            return combined

        comp = (labels == m_lbl).astype(np.uint8) * 255
        cnts, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        filled = np.zeros_like(comp)
        if cnts:
            largest = max(cnts, key=cv2.contourArea)
            cv2.drawContours(filled, [largest], -1, 255, thickness=cv2.FILLED)
        return filled

    @staticmethod
    def _run_marker_anchored_grabcut_mask(
        work_bgr: np.ndarray,
        valid_mask: np.ndarray,
        card_mask: np.ndarray,
        border_dom_lab: np.ndarray,
        marker_center: Tuple[int, int],
        is_side_view: bool = False,
    ) -> Optional[np.ndarray]:
        """
        'Marker Kutu Üstünde' modu için ArUco kartını ve hemen etrafındaki kutu yüzeyini
        kesin ön plan (GC_FGD) tohumu alarak tüm kutuyu (markerın altı dahil, deliksiz)
        masa/arka plandan ayıran deterministik GrabCut.
        Yan görünümde arka plan birden çok renkten oluştuğu için (tavan/duvar/masa) yalnızca
        markerın sol-sağ hizasındaki kutu yüzey rengine benzer bağlı bileşen tohumlanır.
        """
        h, w = work_bgr.shape[:2]
        target_long = 400
        scale = min(1.0, target_long / float(max(h, w)))
        sw = max(60, int(round(w * scale)))
        sh = max(60, int(round(h * scale)))

        small_bgr = cv2.resize(work_bgr, (sw, sh), interpolation=cv2.INTER_AREA)
        small_valid = cv2.resize(valid_mask, (sw, sh), interpolation=cv2.INTER_NEAREST)
        small_card = cv2.resize(card_mask, (sw, sh), interpolation=cv2.INTER_NEAREST)

        gc_mask = np.full((sh, sw), cv2.GC_PR_BGD, dtype=np.uint8)
        gc_mask[small_valid == 0] = cv2.GC_BGD

        # Dış %5 çerçeve kesin arka plan (masa/zemin/duvar)
        erode_px = max(5, int(round(min(sh, sw) * 0.05)))
        k = cv2.getStructuringElement(cv2.MORPH_RECT, (erode_px * 2 + 1, erode_px * 2 + 1))
        inner_valid = cv2.erode(small_valid, k)
        gc_mask[(small_valid > 0) & (inner_valid == 0)] = cv2.GC_BGD

        # ArUco kartının hemen dışındaki halka = kutunun gerçek yüzey rengi
        ring_k = max(9, int(round(min(sh, sw) * 0.035)) | 1)
        if is_side_view:
            # Yan çekimde yalnızca SOL/SAĞ yatay halka kullan (üstte duvar, altta masa olabilir)
            horiz_k = cv2.getStructuringElement(cv2.MORPH_RECT, (ring_k * 2 + 1, 3))
            dil_card = cv2.dilate(small_card, horiz_k, iterations=1)
        else:
            dil_card = cv2.dilate(small_card, cv2.getStructuringElement(cv2.MORPH_RECT, (ring_k, ring_k)), iterations=1)
        box_ring = (dil_card > 0) & (small_card == 0) & (inner_valid > 0)

        small_lab = cv2.cvtColor(small_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
        mcx = max(0, min(sw - 1, int(round(max(0, min(w - 1, marker_center[0])) * scale))))
        mcy = max(0, min(sh - 1, int(round(max(0, min(h - 1, marker_center[1])) * scale))))

        # Kutu yüzeyi halkasındaki renge yakın bağlı pikselleri PR_FGD yap
        box_ring_pts = small_lab[box_ring]
        if len(box_ring_pts) >= 20:
            box_lab = np.median(box_ring_pts, axis=0)
            de_box = np.linalg.norm(small_lab - box_lab, axis=2)
            box_thresh = 20.0 if is_side_view else 26.0
            box_like = ((de_box < box_thresh) | (small_card > 0)) & (inner_valid > 0)
            n_b, b_lbls = cv2.connectedComponents(box_like.astype(np.uint8) * 255, connectivity=4)
            bl = int(b_lbls[mcy, mcx])
            if bl > 0:
                comp_box = (b_lbls == bl)
                if np.count_nonzero(comp_box) <= (sw * sh) * (0.48 if is_side_view else 0.62):
                    gc_mask[comp_box] = cv2.GC_PR_FGD

        if not is_side_view:
            # Üst çekimde zemin tek renkli olduğu için dış arka plandan belirgin farklı bölgeyi de destekle
            dl_bg = small_lab[:, :, 0] - border_dom_lab[0]
            da_bg = small_lab[:, :, 1] - border_dom_lab[1]
            db_bg = small_lab[:, :, 2] - border_dom_lab[2]
            de_bg = np.sqrt(0.65 * dl_bg * dl_bg + 1.35 * da_bg * da_bg + 1.35 * db_bg * db_bg)
            non_bg = ((de_bg > 20.0) | (small_card > 0)) & (inner_valid > 0)
            n_nb, nb_lbls = cv2.connectedComponents(non_bg.astype(np.uint8) * 255, connectivity=4)
            nl = int(nb_lbls[mcy, mcx])
            if nl > 0:
                comp_nb = (nb_lbls == nl)
                if np.count_nonzero(comp_nb) <= (sw * sh) * 0.62:
                    gc_mask[comp_nb] = cv2.GC_PR_FGD

        # ArUco kartı ve yakın kutu halkası KESİN ÖN PLAN (GC_FGD)
        gc_mask[small_card > 0] = cv2.GC_FGD
        gc_mask[box_ring] = cv2.GC_PR_FGD

        fg_count = int(np.count_nonzero((gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD)))
        bg_count = int(np.count_nonzero((gc_mask == cv2.GC_BGD) | (gc_mask == cv2.GC_PR_BGD)))
        if fg_count < 60 or bg_count < 80:
            return None

        bgd_model = np.zeros((1, 65), np.float64)
        fgd_model = np.zeros((1, 65), np.float64)
        try:
            cv2.setRNGSeed(42)
            cv2.grabCut(small_bgr, gc_mask, None, bgd_model, fgd_model, 4, cv2.GC_INIT_WITH_MASK)
        except cv2.error:
            return None

        fg_small = np.where((gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
        fg_small = cv2.bitwise_or(fg_small, small_card)
        fg_small[small_valid == 0] = 0

        open_k = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
        close_sz = max(7, int(round(min(sh, sw) * 0.025)) | 1)
        close_k = cv2.getStructuringElement(cv2.MORPH_RECT, (close_sz, close_sz))
        fg_small = cv2.morphologyEx(fg_small, cv2.MORPH_OPEN, open_k, iterations=1)
        fg_small = cv2.morphologyEx(fg_small, cv2.MORPH_CLOSE, close_k, iterations=2)

        # Yalnızca ArUco merkezini içeren bağlı bileşeni tutup içini doldur
        n_cc, cc_lbls = cv2.connectedComponents(fg_small, connectivity=8)
        ml = int(cc_lbls[mcy, mcx])
        if ml > 0:
            fg_small = (cc_lbls == ml).astype(np.uint8) * 255
        cnts, _ = cv2.findContours(fg_small, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        filled = np.zeros_like(fg_small)
        if cnts:
            cv2.drawContours(filled, [max(cnts, key=cv2.contourArea)], -1, 255, thickness=cv2.FILLED)

        return cv2.resize(filled, (w, h), interpolation=cv2.INTER_NEAREST)

    @staticmethod
    def _estimate_marker_ring_surface_lab(
        image_bgr: np.ndarray,
        valid_mask: np.ndarray,
        excluded_mask: np.ndarray,
    ) -> Optional[Tuple[np.ndarray, float]]:
        """
        ArUco kartının hemen dışındaki halka (masa/zemin yüzeyi) piksellerinden yerel
        destek yüzeyi rengini (CIELAB) çıkarır. Fotoğrafın dış kenarlarında yer/sandalye
        gibi farklı arka planlar varken masayı ürün sanmayı önler.
        """
        h, w = image_bgr.shape[:2]
        ring_k = max(15, int(round(min(h, w) * 0.055)) | 1)
        dil_excl = cv2.dilate(
            excluded_mask,
            cv2.getStructuringElement(cv2.MORPH_RECT, (ring_k, ring_k)),
            iterations=1,
        )
        ring_mask = (dil_excl > 0) & (excluded_mask == 0) & (valid_mask > 0)
        samples_bgr = image_bgr[ring_mask]
        if len(samples_bgr) < 60:
            return None

        step = max(1, len(samples_bgr) // 1200)
        sub_lab = cv2.cvtColor(samples_bgr[::step].reshape(-1, 1, 3), cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)

        if len(sub_lab) >= 40:
            cv2.setRNGSeed(42)
            criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 15, 1.0)
            _, labels, centers = cv2.kmeans(sub_lab, 2, None, criteria, 3, cv2.KMEANS_PP_CENTERS)
            counts = np.bincount(labels.reshape(-1), minlength=2)
            dom_idx = int(np.argmax(counts))
            dom_lab = centers[dom_idx].astype(np.float32)
            dom_pts = sub_lab[labels.reshape(-1) == dom_idx]
        else:
            dom_lab = np.median(sub_lab, axis=0).astype(np.float32)
            dom_pts = sub_lab

        diff = dom_pts - dom_lab
        dists = np.sqrt(0.65 * diff[:, 0] ** 2 + 1.35 * diff[:, 1] ** 2 + 1.35 * diff[:, 2] ** 2)
        dom_mad = float(np.median(dists)) if len(dists) > 0 else 10.0
        return dom_lab, dom_mad

    @staticmethod
    def _estimate_dominant_surface_lab(
        image_bgr: np.ndarray,
        valid_mask: np.ndarray,
        excluded_mask: np.ndarray,
    ) -> Tuple[np.ndarray, float]:
        """
        Karmaşık gerçek fotoğraflarda (örn. mad=127 olan masa+zemin kenarları) tek bir
        medyan BGR yerine geçerli çerçevenin kenar şeridinden ve ArUco kartı dışındaki
        yakın yüzey halkasından baskın CIELAB zemin kümesini (k-means) çıkarır.
        """
        h, w = image_bgr.shape[:2]
        erode_px = max(6, int(round(min(h, w) * 0.045)))
        k = cv2.getStructuringElement(cv2.MORPH_RECT, (erode_px * 2 + 1, erode_px * 2 + 1))
        inner = cv2.erode(valid_mask, k)
        border_band = (valid_mask > 0) & (inner == 0) & (excluded_mask == 0)

        # Marker dışındaki yakın masa yüzeyi halkasını da örnekle (gölge/kenar karmaşasını azaltır)
        ring_k = max(11, int(round(min(h, w) * 0.035)) | 1)
        dil_excl = cv2.dilate(
            excluded_mask,
            cv2.getStructuringElement(cv2.MORPH_RECT, (ring_k, ring_k)),
            iterations=1,
        )
        marker_outer_ring = (dil_excl > 0) & (excluded_mask == 0) & (valid_mask > 0)

        sample_mask = border_band | marker_outer_ring
        samples_bgr = image_bgr[sample_mask]
        if len(samples_bgr) < 80:
            samples_bgr = image_bgr[(valid_mask > 0) & (excluded_mask == 0)]
        if len(samples_bgr) == 0:
            samples_bgr = image_bgr.reshape(-1, 3)

        step = max(1, len(samples_bgr) // 1800)
        sub_bgr = samples_bgr[::step].reshape(-1, 1, 3)
        sub_lab = cv2.cvtColor(sub_bgr, cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)

        if len(sub_lab) >= 30:
            cv2.setRNGSeed(42)
            criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 15, 1.0)
            k_clusters = 3 if len(sub_lab) >= 90 else 2
            _, labels, centers = cv2.kmeans(
                sub_lab, k_clusters, None, criteria, 3, cv2.KMEANS_PP_CENTERS
            )
            counts = np.bincount(labels.reshape(-1), minlength=k_clusters)
            dom_idx = int(np.argmax(counts))
            dom_lab = centers[dom_idx].astype(np.float32)
            dom_pts = sub_lab[labels.reshape(-1) == dom_idx]
        else:
            dom_lab = np.median(sub_lab, axis=0).astype(np.float32)
            dom_pts = sub_lab

        # Gölgeye dayanıklı ağırlıklı CIELAB sapması (L: 0.65, a/b: 1.35)
        diff = dom_pts - dom_lab
        dists = np.sqrt(0.65 * diff[:, 0] ** 2 + 1.35 * diff[:, 1] ** 2 + 1.35 * diff[:, 2] ** 2)
        dom_mad = float(np.median(dists)) if len(dists) > 0 else 10.0
        return dom_lab, dom_mad

    @staticmethod
    def _build_lab_color_mask(
        work_bgr: np.ndarray,
        valid_mask: np.ndarray,
        excluded_mask: np.ndarray,
        dom_lab: np.ndarray,
        dom_mad: float,
        close_kernel: np.ndarray,
    ) -> Tuple[np.ndarray, np.ndarray]:
        """
        Gölgeye dayanıklı ağırlıklı CIELAB ΔE mesafe haritası ve ikili ürün maskesi üretir.
        BGR MAD çok yüksek olsa bile eşik [16..38] aralığında güvenli kalır.
        """
        lab = cv2.cvtColor(work_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
        dl = lab[:, :, 0] - dom_lab[0]
        da = lab[:, :, 1] - dom_lab[1]
        db = lab[:, :, 2] - dom_lab[2]
        chroma_dist = np.sqrt(da * da + db * db)
        delta_e = np.sqrt(0.60 * dl * dl + 1.40 * da * da + 1.40 * db * db)

        thresh = float(np.clip(2.3 * dom_mad, 16.0, 36.0))
        # Saf gölge bastırma: yüzeyden sadece biraz koyu olup renk (a,b) farkı çok düşük pikselleri ele
        is_soft_shadow = (dl < -6.0) & (dl > -38.0) & (chroma_dist < 8.5)
        mask = ((delta_e > thresh) & (~is_soft_shadow)).astype(np.uint8) * 255
        mask[valid_mask == 0] = 0
        mask[excluded_mask > 0] = 0

        open_k = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, open_k, iterations=1)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, close_kernel, iterations=2)
        return mask, delta_e

    @staticmethod
    def _build_lab_edge_filled_mask(
        work_bgr: np.ndarray,
        valid_mask: np.ndarray,
        excluded_mask: np.ndarray,
        close_kernel: np.ndarray,
    ) -> np.ndarray:
        """
        Bilateral yumuşatma + çok kanallı (L, A, B) Canny kenar birleşimi ile
        masa dokusunu bastırıp benzer parlaklıktaki renkli/karton ürün sınırlarını
        doldurulmuş dış kontur maskesi olarak çıkarır.
        """
        h, w = work_bgr.shape[:2]
        target_long = 700
        scale = min(1.0, target_long / float(max(h, w)))
        sw = max(80, int(round(w * scale)))
        sh = max(80, int(round(h * scale)))

        small_bgr = cv2.resize(work_bgr, (sw, sh), interpolation=cv2.INTER_AREA)
        small_valid = cv2.resize(valid_mask, (sw, sh), interpolation=cv2.INTER_NEAREST)
        small_excl = cv2.resize(excluded_mask, (sw, sh), interpolation=cv2.INTER_NEAREST)

        smooth = cv2.bilateralFilter(small_bgr, d=7, sigmaColor=55, sigmaSpace=55)
        lab = cv2.cvtColor(smooth, cv2.COLOR_BGR2LAB)
        l_ch, a_ch, b_ch = cv2.split(lab)

        e_l = cv2.Canny(l_ch, 35, 110)
        e_a = cv2.Canny(a_ch, 20, 65)
        e_b = cv2.Canny(b_ch, 20, 65)
        edges = cv2.bitwise_or(e_l, cv2.bitwise_or(e_a, e_b))

        # Warp kenarı yapay kenarlarını temizle
        inner_valid = cv2.erode(small_valid, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7)))
        edges[inner_valid == 0] = 0
        dil_excl = cv2.dilate(small_excl, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7)))
        edges[dil_excl > 0] = 0

        k_sz = max(5, int(round(min(sh, sw) * 0.014)) | 1)
        k_close = cv2.getStructuringElement(cv2.MORPH_RECT, (k_sz, k_sz))
        bridged = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, k_close, iterations=2)
        bridged = cv2.dilate(bridged, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)

        # Kapalı kenar konturlarını (masa içindeki ürün dahil) RETR_TREE ile çıkarıp doldur
        cnts, _ = cv2.findContours(bridged, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
        filled = np.zeros_like(bridged)
        min_c_area = max(120.0, (sw * sh) * 0.002)
        max_c_area = (sw * sh) * 0.55
        for c in cnts:
            ca = cv2.contourArea(c)
            if min_c_area <= ca <= max_c_area:
                xb, yb, wb, hb = cv2.boundingRect(c)
                if wb <= sw * 0.75 and hb <= sh * 0.75:
                    cv2.drawContours(filled, [c], -1, 255, thickness=cv2.FILLED)

        # Dilate şişmesini geri al ki boyut ölçümü piksel hassasiyetini korusun
        filled = cv2.erode(filled, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
        filled[small_excl > 0] = 0
        filled[small_valid == 0] = 0
        return cv2.resize(filled, (w, h), interpolation=cv2.INTER_NEAREST)

    @staticmethod
    def _run_guided_grabcut_mask(
        work_bgr: np.ndarray,
        valid_mask: np.ndarray,
        excluded_mask: np.ndarray,
        delta_e_map: np.ndarray,
    ) -> Optional[np.ndarray]:
        """
        Belirginlik (CIELAB kontrast + çok kanallı kenar yoğunluğu) güdümlü GrabCut.
        Tüm iç bölgeyi körü körüne GC_PR_FGD yapmak yerine düşük belirginlikli masa/zemin
        alanlarını GC_PR_BGD işaretleyerek GrabCut'ın tüm masayı ürün sanmasını engeller.
        """
        h, w = work_bgr.shape[:2]
        target_long = 420
        scale = min(1.0, target_long / float(max(h, w)))
        sw = max(60, int(round(w * scale)))
        sh = max(60, int(round(h * scale)))

        small_bgr = cv2.resize(work_bgr, (sw, sh), interpolation=cv2.INTER_AREA)
        small_valid = cv2.resize(valid_mask, (sw, sh), interpolation=cv2.INTER_NEAREST)
        small_excl = cv2.resize(excluded_mask, (sw, sh), interpolation=cv2.INTER_NEAREST)
        small_de = cv2.resize(delta_e_map.astype(np.float32), (sw, sh), interpolation=cv2.INTER_AREA)

        # Çok kanallı kenar enerjisi
        small_lab = cv2.cvtColor(small_bgr, cv2.COLOR_BGR2LAB)
        grad_sum = np.zeros((sh, sw), dtype=np.float32)
        for ch_idx, wt in ((0, 0.5), (1, 1.0), (2, 1.0)):
            ch = small_lab[:, :, ch_idx]
            gx = cv2.Sobel(ch, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(ch, cv2.CV_32F, 0, 1, ksize=3)
            grad_sum += wt * cv2.magnitude(gx, gy)
        edge_energy = cv2.GaussianBlur(grad_sum, (15, 15), 0)

        active = (small_valid > 0) & (small_excl == 0)
        if int(np.count_nonzero(active)) < 200:
            return None

        de_p95 = float(np.percentile(small_de[active], 95))
        ed_p95 = float(np.percentile(edge_energy[active], 95))
        sal = 0.58 * np.clip(small_de / max(15.0, de_p95), 0.0, 1.0) + 0.42 * np.clip(
            edge_energy / max(10.0, ed_p95), 0.0, 1.0
        )
        sal[~active] = 0.0

        # Varsayılan olarak tüm iç alan olasılıksal arka plan (GC_PR_BGD)
        gc_mask = np.full((sh, sw), cv2.GC_PR_BGD, dtype=np.uint8)
        gc_mask[small_valid == 0] = cv2.GC_BGD

        erode_px = max(5, int(round(min(sh, sw) * 0.05)))
        k = cv2.getStructuringElement(cv2.MORPH_RECT, (erode_px * 2 + 1, erode_px * 2 + 1))
        inner_valid = cv2.erode(small_valid, k)
        gc_mask[(small_valid > 0) & (inner_valid == 0)] = cv2.GC_BGD
        gc_mask[small_excl > 0] = cv2.GC_BGD

        # Yalnızca yüksek belirginlikli iç bölgeyi GC_PR_FGD olarak tohumla
        inner_active = (inner_valid > 0) & (small_excl == 0)
        if int(np.count_nonzero(inner_active)) < 150:
            return None
        sal_thresh = max(0.32, float(np.percentile(sal[inner_active], 74)))
        fg_seed = inner_active & (sal >= sal_thresh)
        gc_mask[fg_seed] = cv2.GC_PR_FGD

        fg_count = int(np.count_nonzero((gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD)))
        bg_count = int(np.count_nonzero((gc_mask == cv2.GC_BGD) | (gc_mask == cv2.GC_PR_BGD)))
        if fg_count < 80 or bg_count < 100:
            return None

        bgd_model = np.zeros((1, 65), np.float64)
        fgd_model = np.zeros((1, 65), np.float64)
        try:
            cv2.setRNGSeed(42)
            cv2.grabCut(small_bgr, gc_mask, None, bgd_model, fgd_model, 4, cv2.GC_INIT_WITH_MASK)
        except cv2.error:
            return None

        fg_small = np.where((gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
        fg_small[small_excl > 0] = 0
        fg_small[small_valid == 0] = 0

        open_k = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
        close_sz = max(7, int(round(min(sh, sw) * 0.025)) | 1)
        close_k = cv2.getStructuringElement(cv2.MORPH_RECT, (close_sz, close_sz))
        fg_small = cv2.morphologyEx(fg_small, cv2.MORPH_OPEN, open_k, iterations=1)
        fg_small = cv2.morphologyEx(fg_small, cv2.MORPH_CLOSE, close_k, iterations=2)
        return cv2.resize(fg_small, (w, h), interpolation=cv2.INTER_NEAREST)

    @staticmethod
    def _run_saliency_roi_grabcut_mask(
        work_bgr: np.ndarray,
        valid_mask: np.ndarray,
        excluded_mask: np.ndarray,
        marker_info: Dict[str, Any],
    ) -> Optional[np.ndarray]:
        """
        OpenCV StaticSaliencyFineGrained + ArUco karşı-yön ROI ile çok renkli/etiketli
        ürünleri tek parça yakalayan deterministik GrabCut segmentasyonu.
        """
        h, w = work_bgr.shape[:2]
        target_long = 420
        scale = min(1.0, target_long / float(max(h, w)))
        sw = max(60, int(round(w * scale)))
        sh = max(60, int(round(h * scale)))

        small_bgr = cv2.resize(work_bgr, (sw, sh), interpolation=cv2.INTER_AREA)
        small_valid = cv2.resize(valid_mask, (sw, sh), interpolation=cv2.INTER_NEAREST)
        small_excl = cv2.resize(excluded_mask, (sw, sh), interpolation=cv2.INTER_NEAREST)

        # OpenCV FineGrained Saliency haritası (iki renkli kutuları ve baskılı etiketleri birlikte yakalar)
        sal_map: Optional[np.ndarray] = None
        if hasattr(cv2, "saliency") and hasattr(cv2.saliency, "StaticSaliencyFineGrained_create"):
            try:
                sal_det = cv2.saliency.StaticSaliencyFineGrained_create()
                ok, raw_sal = sal_det.computeSaliency(small_bgr)
                if ok and raw_sal is not None:
                    sal_u8 = np.clip(raw_sal * 255.0, 0, 255).astype(np.uint8)
                    sal_u8[small_valid == 0] = 0
                    sal_u8[small_excl > 0] = 0
                    sal_u8 = cv2.GaussianBlur(sal_u8, (9, 9), 0)
                    sal_map = sal_u8
            except cv2.error:
                sal_map = None

        gc_mask = np.full((sh, sw), cv2.GC_PR_BGD, dtype=np.uint8)
        gc_mask[small_valid == 0] = cv2.GC_BGD

        erode_px = max(5, int(round(min(sh, sw) * 0.045)))
        k = cv2.getStructuringElement(cv2.MORPH_RECT, (erode_px * 2 + 1, erode_px * 2 + 1))
        inner_valid = cv2.erode(small_valid, k)
        gc_mask[(small_valid > 0) & (inner_valid == 0)] = cv2.GC_BGD
        gc_mask[small_excl > 0] = cv2.GC_BGD

        # Marker'ın karşı tarafındaki arama bölgesini (ürün alanı) belirle
        mx, my, mw, mh = marker_info["bbox"]
        mcx_norm = (mx + mw / 2.0) / max(1.0, float(w))
        roi_mask = (inner_valid > 0) & (small_excl == 0)
        if mcx_norm < 0.42:
            # Marker solda -> ürün sağda (marker sol kenarından öncesi arka plan)
            cut_x = max(0, int(round(mx * scale)))
            roi_mask[:, :cut_x] = False
        elif mcx_norm > 0.58:
            # Marker sağda -> ürün solda
            cut_x = min(sw, int(round((mx + mw) * scale)))
            roi_mask[:, cut_x:] = False

        if sal_map is not None and int(np.count_nonzero(roi_mask)) > 150:
            roi_vals = sal_map[roi_mask]
            otsu_t, _ = cv2.threshold(roi_vals.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            fg_seed = roi_mask & (sal_map >= max(24.0, float(otsu_t) * 0.85))
            # İki renkli ürün parçalarını tek kütlede birleştir
            bridge_sz = max(9, int(round(min(sh, sw) * 0.035)) | 1)
            bridge_k = cv2.getStructuringElement(cv2.MORPH_RECT, (bridge_sz, bridge_sz))
            fg_seed_u8 = cv2.morphologyEx(fg_seed.astype(np.uint8) * 255, cv2.MORPH_CLOSE, bridge_k, iterations=2)
            gc_mask[(fg_seed_u8 > 0) & (small_excl == 0) & (inner_valid > 0)] = cv2.GC_PR_FGD
        else:
            gc_mask[roi_mask] = cv2.GC_PR_FGD

        fg_count = int(np.count_nonzero((gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD)))
        bg_count = int(np.count_nonzero((gc_mask == cv2.GC_BGD) | (gc_mask == cv2.GC_PR_BGD)))
        if fg_count < 80 or bg_count < 100:
            return None

        bgd_model = np.zeros((1, 65), np.float64)
        fgd_model = np.zeros((1, 65), np.float64)
        try:
            cv2.setRNGSeed(42)
            cv2.grabCut(small_bgr, gc_mask, None, bgd_model, fgd_model, 4, cv2.GC_INIT_WITH_MASK)
        except cv2.error:
            return None

        fg_small = np.where((gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
        fg_small[small_excl > 0] = 0
        fg_small[small_valid == 0] = 0

        open_k = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
        close_sz = max(7, int(round(min(sh, sw) * 0.025)) | 1)
        close_k = cv2.getStructuringElement(cv2.MORPH_RECT, (close_sz, close_sz))
        fg_small = cv2.morphologyEx(fg_small, cv2.MORPH_OPEN, open_k, iterations=1)
        fg_small = cv2.morphologyEx(fg_small, cv2.MORPH_CLOSE, close_k, iterations=2)
        return cv2.resize(fg_small, (w, h), interpolation=cv2.INTER_NEAREST)

    @staticmethod
    def _map_tap_norm_to_image_px(
        tap_norm: Tuple[float, float],
        img_w: int,
        img_h: int,
        preview_aspect: Optional[float] = None,
    ) -> Tuple[float, float]:
        """
        Önizleme (FILL_CENTER) koordinatındaki [0..1] dokunma noktasını tam sensör
        görüntüsünün piksel koordinatına dönüştürür.
        """
        tx = max(0.0, min(1.0, float(tap_norm[0])))
        ty = max(0.0, min(1.0, float(tap_norm[1])))
        if preview_aspect is not None and preview_aspect > 0.1 and img_w > 0 and img_h > 0:
            img_aspect = float(img_w) / float(img_h)
            if img_aspect > preview_aspect:
                vis_w = preview_aspect / img_aspect
                tx = (1.0 - vis_w) * 0.5 + tx * vis_w
            elif preview_aspect > img_aspect:
                vis_h = img_aspect / preview_aspect
                ty = (1.0 - vis_h) * 0.5 + ty * vis_h
        return tx * float(img_w), ty * float(img_h)

    @staticmethod
    def _run_tap_seeded_grabcut_mask(
        work_bgr: np.ndarray,
        valid_mask: np.ndarray,
        excluded_mask: np.ndarray,
        tap_rect_xy: Tuple[float, float],
        marker_card_mask: Optional[np.ndarray] = None,
    ) -> Optional[np.ndarray]:
        """
        Kullanıcının ekranda ürüne dokunduğu noktayı kesin ön plan (GC_FGD) tohumu alarak
        karmaşık masada tam o ürünü izole eden hızlı ve deterministik GrabCut (~35 ms).
        marker_card_mask verilirse (Marker Kutu Üstünde modu) ArUco kartını arka plana atmaz,
        ürünle birleştirir.
        """
        h, w = work_bgr.shape[:2]
        target_long = 380
        scale = min(1.0, target_long / float(max(h, w)))
        sw = max(60, int(round(w * scale)))
        sh = max(60, int(round(h * scale)))

        tx = int(round(max(0.0, min(w - 1.0, tap_rect_xy[0])) * scale))
        ty = int(round(max(0.0, min(h - 1.0, tap_rect_xy[1])) * scale))

        small_bgr = cv2.resize(work_bgr, (sw, sh), interpolation=cv2.INTER_AREA)
        small_valid = cv2.resize(valid_mask, (sw, sh), interpolation=cv2.INTER_NEAREST)
        small_excl = (
            np.zeros((sh, sw), dtype=np.uint8)
            if marker_card_mask is not None
            else cv2.resize(excluded_mask, (sw, sh), interpolation=cv2.INTER_NEAREST)
        )
        small_card = (
            cv2.resize(marker_card_mask, (sw, sh), interpolation=cv2.INTER_NEAREST)
            if marker_card_mask is not None
            else None
        )

        if small_valid[ty, tx] == 0 or small_excl[ty, tx] > 0:
            return None

        gc_mask = np.full((sh, sw), cv2.GC_PR_BGD, dtype=np.uint8)
        gc_mask[small_valid == 0] = cv2.GC_BGD

        erode_px = max(4, int(round(min(sh, sw) * 0.04)))
        k = cv2.getStructuringElement(cv2.MORPH_RECT, (erode_px * 2 + 1, erode_px * 2 + 1))
        inner_valid = cv2.erode(small_valid, k)
        gc_mask[(small_valid > 0) & (inner_valid == 0)] = cv2.GC_BGD
        gc_mask[small_excl > 0] = cv2.GC_BGD

        # Dokunulan nokta etrafındaki küçük diski kesin ön plan yap ve renk benzeri bağlı bileşeni PR_FGD işaretle
        seed_r = max(6, int(round(min(sh, sw) * 0.038)))
        disk = np.zeros((sh, sw), dtype=np.uint8)
        cv2.circle(disk, (tx, ty), seed_r, 255, thickness=-1)
        disk[(small_valid == 0) | (small_excl > 0)] = 0

        small_lab = cv2.cvtColor(small_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
        disk_pts = small_lab[disk > 0]
        if len(disk_pts) < 10:
            return None
        seed_lab = np.median(disk_pts, axis=0)
        de = np.linalg.norm(small_lab - seed_lab, axis=2)
        similar = ((de < 24.0) & (small_valid > 0) & (small_excl == 0)).astype(np.uint8) * 255
        similar[disk > 0] = 255

        num_l, labels = cv2.connectedComponents(similar, connectivity=4)
        tap_lbl = int(labels[ty, tx])
        if tap_lbl > 0:
            comp = (labels == tap_lbl)
            if np.count_nonzero(comp) <= (sw * sh) * 0.48:
                gc_mask[comp & (inner_valid > 0)] = cv2.GC_PR_FGD

        halo_r = max(seed_r * 2, int(round(min(sh, sw) * 0.11)))
        halo = np.zeros((sh, sw), dtype=np.uint8)
        cv2.circle(halo, (tx, ty), halo_r, 255, thickness=-1)
        gc_mask[(halo > 0) & (inner_valid > 0) & (small_excl == 0)] = cv2.GC_PR_FGD
        gc_mask[disk > 0] = cv2.GC_FGD
        if small_card is not None:
            gc_mask[small_card > 0] = cv2.GC_FGD

        fg_count = int(np.count_nonzero((gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD)))
        bg_count = int(np.count_nonzero((gc_mask == cv2.GC_BGD) | (gc_mask == cv2.GC_PR_BGD)))
        if fg_count < 30 or bg_count < 80:
            return None

        bgd_model = np.zeros((1, 65), np.float64)
        fgd_model = np.zeros((1, 65), np.float64)
        try:
            cv2.setRNGSeed(42)
            cv2.grabCut(small_bgr, gc_mask, None, bgd_model, fgd_model, 3, cv2.GC_INIT_WITH_MASK)
        except cv2.error:
            return None

        fg_small = np.where((gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
        if small_card is not None:
            fg_small = cv2.bitwise_or(fg_small, small_card)
        fg_small[small_excl > 0] = 0
        fg_small[small_valid == 0] = 0

        open_k = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
        close_sz = max(7, int(round(min(sh, sw) * 0.024)) | 1)
        close_k = cv2.getStructuringElement(cv2.MORPH_RECT, (close_sz, close_sz))
        fg_small = cv2.morphologyEx(fg_small, cv2.MORPH_OPEN, open_k, iterations=1)
        fg_small = cv2.morphologyEx(fg_small, cv2.MORPH_CLOSE, close_k, iterations=2)

        n_cc, cc_labels = cv2.connectedComponents(fg_small, connectivity=8)
        chosen_lbl = int(cc_labels[ty, tx])
        if chosen_lbl > 0:
            fg_small = (cc_labels == chosen_lbl).astype(np.uint8) * 255
        elif n_cc > 1:
            best_lbl = 0
            best_d2 = float("inf")
            for lbl_id in range(1, n_cc):
                ys, xs = np.where(cc_labels == lbl_id)
                if len(xs) < 25:
                    continue
                d2 = float(np.min((xs - tx) ** 2 + (ys - ty) ** 2))
                if d2 < best_d2:
                    best_d2 = d2
                    best_lbl = lbl_id
            if best_lbl > 0 and best_d2 <= (max(20, int(min(sh, sw) * 0.12)) ** 2):
                fg_small = (cc_labels == best_lbl).astype(np.uint8) * 255

        if small_card is not None:
            cnts, _ = cv2.findContours(fg_small, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if cnts:
                filled = np.zeros_like(fg_small)
                cv2.drawContours(filled, [max(cnts, key=cv2.contourArea)], -1, 255, thickness=cv2.FILLED)
                fg_small = filled

        return cv2.resize(fg_small, (w, h), interpolation=cv2.INTER_NEAREST)

    @staticmethod
    def _run_grabcut_mask(
        work_bgr: np.ndarray,
        valid_mask: np.ndarray,
        excluded_mask: np.ndarray,
        border_margin_ratio: float = 0.04,
    ) -> Optional[np.ndarray]:
        """
        Gerçek dünya fotoğraflarında masa/gölge/duvar arka planını ürün ön planından
        ayırmak için küçültülmüş görüntü üzerinde hızlı GrabCut çalıştırır (~40-80 ms).
        """
        h, w = work_bgr.shape[:2]
        target_long = 420
        scale = min(1.0, target_long / float(max(h, w)))
        sw = max(60, int(round(w * scale)))
        sh = max(60, int(round(h * scale)))

        small_bgr = cv2.resize(work_bgr, (sw, sh), interpolation=cv2.INTER_AREA)
        small_valid = cv2.resize(valid_mask, (sw, sh), interpolation=cv2.INTER_NEAREST)
        small_excl = cv2.resize(excluded_mask, (sw, sh), interpolation=cv2.INTER_NEAREST)

        gc_mask = np.full((sh, sw), cv2.GC_PR_FGD, dtype=np.uint8)
        gc_mask[small_valid == 0] = cv2.GC_BGD

        # Geçerli bölgenin dış şeridini kesin arka plan (GC_BGD) olarak işaretle
        erode_px = max(4, int(round(min(sh, sw) * border_margin_ratio)))
        k = cv2.getStructuringElement(cv2.MORPH_RECT, (erode_px * 2 + 1, erode_px * 2 + 1))
        inner_valid = cv2.erode(small_valid, k)
        gc_mask[(small_valid > 0) & (inner_valid == 0)] = cv2.GC_BGD

        # Marker ve A4 kağıdını kesin arka plan olarak işaretle
        gc_mask[small_excl > 0] = cv2.GC_BGD

        fg_count = int(np.count_nonzero((gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD)))
        bg_count = int(np.count_nonzero((gc_mask == cv2.GC_BGD) | (gc_mask == cv2.GC_PR_BGD)))
        if fg_count < 100 or bg_count < 100:
            return None

        bgd_model = np.zeros((1, 65), np.float64)
        fgd_model = np.zeros((1, 65), np.float64)
        try:
            cv2.setRNGSeed(42)
            cv2.grabCut(small_bgr, gc_mask, None, bgd_model, fgd_model, 4, cv2.GC_INIT_WITH_MASK)
        except cv2.error:
            return None

        fg_small = np.where((gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
        fg_small[small_excl > 0] = 0
        fg_small[small_valid == 0] = 0

        open_k = cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5))
        fg_small = cv2.morphologyEx(fg_small, cv2.MORPH_OPEN, open_k, iterations=1)
        fg_small = cv2.morphologyEx(fg_small, cv2.MORPH_CLOSE, open_k, iterations=2)

        return cv2.resize(fg_small, (w, h), interpolation=cv2.INTER_NEAREST)

    @staticmethod
    def _count_border_touches(
        cnt: np.ndarray, valid_bbox: Tuple[int, int, int, int], tol_px: int
    ) -> int:
        vx0, vy0, vw, vh = valid_bbox
        vx1 = vx0 + vw - 1
        vy1 = vy0 + vh - 1
        xb, yb, wb, hb = cv2.boundingRect(cnt)
        touches = 0
        if xb <= vx0 + tol_px:
            touches += 1
        if yb <= vy0 + tol_px:
            touches += 1
        if (xb + wb - 1) >= vx1 - tol_px:
            touches += 1
        if (yb + hb - 1) >= vy1 - tol_px:
            touches += 1
        return touches

    @staticmethod
    def _contour_edge_strength(cnt: np.ndarray, grad_norm: np.ndarray) -> float:
        """Kontur çevresindeki ortalama kenar gradyanını (0..1) hesaplar; gerçek kutular gölgelerden keskindir."""
        pts = cnt.reshape(-1, 2)
        if len(pts) == 0:
            return 0.0
        step = max(1, len(pts) // 200)
        sample = pts[::step]
        h, w = grad_norm.shape[:2]
        xs = np.clip(sample[:, 0], 0, w - 1)
        ys = np.clip(sample[:, 1], 0, h - 1)
        return float(np.mean(grad_norm[ys, xs]))

    @staticmethod
    def _strip_full_width_surface_bands(mask: np.ndarray, valid_mask: np.ndarray) -> np.ndarray:
        """
        Yan profil çekimlerinde kadrajı boydan boya kaplayan masa/zemin şeritlerini (> %78 satır doluluğu)
        temizleyerek ürün kutusunu masadan ayırır.
        """
        cleaned = mask.copy()
        valid_counts = np.count_nonzero(valid_mask, axis=1)
        fg_counts = np.count_nonzero(cleaned, axis=1)
        ratios = fg_counts / np.maximum(1, valid_counts)
        band_rows = (valid_counts > 40) & (ratios > 0.78)
        if np.any(band_rows):
            cleaned[band_rows, :] = 0
        return cleaned

    @staticmethod
    def _compute_trimmed_side_box(
        cnt: np.ndarray,
        rect: Any,
    ) -> Tuple[np.ndarray, Tuple[int, int, int, int], float, float]:
        """
        Yan çekim kutu düzeltmesi (ArUco yapıştırma açısından TAMAMEN bağımsız!):
        ArUco etiketi kutuya 15-45° yamuk yapıştırılsa bile rect_bgr içindeki ArUco eksenine
        değil, KUTUNUN KENDİ minAreaRect eksenine hizalanır; bu eksende satır/sütun doluluk
        kırpmasıyla ince gölge/köşe çıkıntılarını traşlar.
        Döner: (box_points[4,2], bounding_bbox(x0,y0,w,h), short_px, long_px)
        """
        raw_box = cv2.boxPoints(rect).astype(np.float32)
        (rcx, rcy), (rw, rh), angle = rect
        xb, yb, wb, hb = cv2.boundingRect(cnt)
        if rw < 8.0 or rh < 8.0 or wb < 8 or hb < 8:
            return raw_box, (xb, yb, wb, hb), float(min(rw, rh)), float(max(rw, rh))

        # Konturu yalnızca kendi minAreaRect ekseninde düzleştirip (ArUco açısından bağımsız)
        # gölge/köşe kuyruklarını %18 doluluk eşiğiyle traşla
        v1 = raw_box[1] - raw_box[0]
        v2 = raw_box[2] - raw_box[1]
        l1 = float(np.linalg.norm(v1))
        l2 = float(np.linalg.norm(v2))
        if l1 < 4.0 or l2 < 4.0:
            return raw_box, (xb, yb, wb, hb), float(min(rw, rh)), float(max(rw, rh))

        e1 = v1 / l1  # kutunun kendi 1. kenar birim vektörü
        e2 = v2 / l2  # kutunun kendi 2. kenar birim vektörü

        # Konturun dolu iç piksellerini kutu eksenine (u, v) projekte et
        local = np.zeros((hb, wb), dtype=np.uint8)
        shifted = cnt - np.array([[[xb, yb]]], dtype=cnt.dtype)
        cv2.drawContours(local, [shifted], -1, 255, thickness=cv2.FILLED)
        ys, xs = np.where(local > 0)
        if len(xs) < 40:
            return raw_box, (xb, yb, wb, hb), float(min(l1, l2)), float(max(l1, l2))

        dx = (xs.astype(np.float32) + float(xb)) - float(rcx)
        dy = (ys.astype(np.float32) + float(yb)) - float(rcy)
        u = dx * e1[0] + dy * e1[1]
        v = dx * e2[0] + dy * e2[1]

        u_min, u_max = float(u.min()), float(u.max())
        v_min, v_max = float(v.min()), float(v.max())
        u_span = max(4.0, u_max - u_min)
        v_span = max(4.0, v_max - v_min)

        # 1 px çözünürlüklü kutu-ekseni histogramı ile ince kuyrukları temizle
        n_u = max(8, min(600, int(round(u_span))))
        n_v = max(8, min(600, int(round(v_span))))
        u_bins = np.clip(((u - u_min) / u_span * (n_u - 1)).astype(np.int32), 0, n_u - 1)
        v_bins = np.clip(((v - v_min) / v_span * (n_v - 1)).astype(np.int32), 0, n_v - 1)
        u_hist = np.bincount(u_bins, minlength=n_u)
        v_hist = np.bincount(v_bins, minlength=n_v)

        u_thr = max(3, int(round(float(u_hist.max()) * 0.18)))
        v_thr = max(3, int(round(float(v_hist.max()) * 0.18)))
        good_u = np.where(u_hist >= u_thr)[0]
        good_v = np.where(v_hist >= v_thr)[0]

        if len(good_u) >= max(4, int(n_u * 0.45)):
            tu0 = u_min + (float(good_u[0]) / float(n_u - 1)) * u_span
            tu1 = u_min + (float(good_u[-1]) / float(n_u - 1)) * u_span
        else:
            tu0, tu1 = u_min, u_max

        if len(good_v) >= max(4, int(n_v * 0.45)):
            tv0 = v_min + (float(good_v[0]) / float(n_v - 1)) * v_span
            tv1 = v_min + (float(good_v[-1]) / float(n_v - 1)) * v_span
        else:
            tv0, tv1 = v_min, v_max

        # Kırpılmış 4 köşeyi tekrar rect_bgr koordinatlarına dönüştür
        center = np.array([float(rcx), float(rcy)], dtype=np.float32)
        box_pts = np.array(
            [
                center + tu0 * e1 + tv0 * e2,
                center + tu1 * e1 + tv0 * e2,
                center + tu1 * e1 + tv1 * e2,
                center + tu0 * e1 + tv1 * e2,
            ],
            dtype=np.float32,
        )
        tl1 = max(4.0, float(tu1 - tu0))
        tl2 = max(4.0, float(tv1 - tv0))
        bx0 = int(math.floor(float(box_pts[:, 0].min())))
        by0 = int(math.floor(float(box_pts[:, 1].min())))
        bx1 = int(math.ceil(float(box_pts[:, 0].max())))
        by1 = int(math.ceil(float(box_pts[:, 1].max())))
        return box_pts, (bx0, by0, max(4, bx1 - bx0), max(4, by1 - by0)), float(min(tl1, tl2)), float(max(tl1, tl2))

    @classmethod
    def _extract_product_contour(
        cls,
        image_bgr: np.ndarray,
        valid_mask: np.ndarray,
        marker_info: Dict[str, Any],
        is_side_view: bool = False,
        ppm: Optional[float] = None,
        tap_rect_xy: Optional[Tuple[float, float]] = None,
        fast_mode: bool = False,
        marker_on_product: bool = False,
        natural_bgr: Optional[np.ndarray] = None,
        raw_marker_bbox: Optional[Tuple[int, int, int, int]] = None,
        tap_nat_xy: Optional[Tuple[float, float]] = None,
        raw_marker_corners: Optional[np.ndarray] = None,
        expected_horiz_cm: Optional[Tuple[float, float]] = None,
    ) -> Tuple[Dict[str, Any], List[str]]:
        """
        Rektifiye görüntüde ürünü tespit eder.
        - marker_on_product=True ('Marker Kutu Üstünde'): ArUco kartını (beyaz kenarlık dahil)
          ürünün kesin parçası ve ön plan çapası (GC_FGD) kabul eder; yeşil alan marker altını
          da deliksiz kaplar (sıfır derinlik/paralaks hatası).
        - marker_on_product=False ('Marker Yanda'): Marker ve varsa A4 kağıdını arka plan
          olarak maskeler ve masadaki ürünü ayırır.
        """
        warnings: List[str] = []
        work_bgr = image_bgr.copy()
        img_h, img_w = work_bgr.shape[:2]
        valid_area = max(1.0, float(np.count_nonzero(valid_mask)))
        valid_bbox = cv2.boundingRect(valid_mask)
        _, _, valid_w, valid_h = valid_bbox

        bg_bgr, bgr_mad, bgr_p90 = cls._estimate_border_stats(work_bgr, valid_mask)
        bg_gray = int(round(0.114 * bg_bgr[0] + 0.587 * bg_bgr[1] + 0.299 * bg_bgr[2]))
        is_real_world = (bgr_mad >= 5.0) or (bgr_p90 >= 18.0)

        mx, my, mw, mh = marker_info["bbox"]
        marker_center = (mx + mw // 2, my + mh // 2)
        card_mask: Optional[np.ndarray] = None
        card_area = 0.0

        if marker_on_product:
            card_mask = cls._build_marker_card_mask(image_bgr, valid_mask, marker_info)
            card_area = float(np.count_nonzero(card_mask))
            excluded_mask = np.zeros((img_h, img_w), dtype=np.uint8)
        else:
            excluded_mask, paper_masked = cls._build_marker_exclusion_mask(
                work_bgr, valid_mask, marker_info, bg_bgr
            )
            if paper_masked:
                warnings.append(
                    "ArUco çevresinde geniş beyaz kağıt (A4) tespit edilip maskelendi; "
                    "en yüksek doğruluk için kartı 7×7 cm keserek kullanmanız önerilir."
                )
            work_bgr[excluded_mask > 0] = bg_bgr

        min_area = max(300.0, valid_area * 0.0004)
        max_area = valid_area * (0.76 if is_real_world else 0.92)
        close_k = max(5, int(round(min(img_h, img_w) * 0.008)) | 1)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (close_k, close_k))

        masks: List[Tuple[str, np.ndarray]] = []
        delta_e_map: Optional[np.ndarray] = None
        local_delta_e_map: Optional[np.ndarray] = None
        fast_sam_handled = False

        # Seçenek 1 — Hızlı Canlı Mod (fast_mode):
        # Canlı önizlemede MobileSAM hazırsa ve doğrudan sorgulanabiliyorsa (marker_on_product veya tap),
        # önce hafifletilmiş MobileSAM'i çalıştır; geçerli maske çıkarsa 6 yavaş klasik/GrabCut
        # yöntemini tamamen atla (~2.2 sn -> ~0.85 sn!).
        if (
            fast_mode
            and (is_real_world or marker_on_product or tap_rect_xy is not None)
            and (marker_on_product or tap_nat_xy is not None)
        ):
            sam = MobileSamSegmenter.get_instance()
            H_shifted = marker_info.get("H_shifted")
            if sam.is_available() and natural_bgr is not None and raw_marker_bbox is not None and H_shifted is not None:
                sam_nat_masks = sam.segment_on_natural_image(
                    natural_bgr=natural_bgr,
                    raw_marker_bbox=raw_marker_bbox,
                    marker_on_product=marker_on_product,
                    is_side_view=is_side_view,
                    tap_nat_xy=tap_nat_xy,
                    fallback_pos_xy=None,
                    raw_marker_corners=raw_marker_corners,
                    extra_neg_points=None,
                    fast_mode=True,
                )
                sam_rect_by_name: Dict[str, np.ndarray] = {}
                for sam_name, sam_nat_mask in sam_nat_masks:
                    sam_rect = cv2.warpPerspective(
                        sam_nat_mask,
                        H_shifted,
                        (img_w, img_h),
                        flags=cv2.INTER_NEAREST,
                        borderMode=cv2.BORDER_CONSTANT,
                        borderValue=0,
                    )
                    sam_rect[valid_mask == 0] = 0
                    if marker_on_product and card_mask is not None:
                        if float(np.count_nonzero(sam_rect)) > valid_area * 0.62:
                            continue
                        sam_rect_by_name[sam_name] = sam_rect
                        sam_rect = cls._keep_marker_connected_filled(sam_rect, card_mask, marker_center, kernel)
                    else:
                        sam_rect[excluded_mask > 0] = 0
                    if int(np.count_nonzero(sam_rect)) >= int(min_area):
                        masks.append((sam_name, sam_rect))

                if (
                    marker_on_product
                    and card_mask is not None
                    and "mobilesam_left" in sam_rect_by_name
                    and "mobilesam_right" in sam_rect_by_name
                ):
                    m_l = sam_rect_by_name["mobilesam_left"]
                    m_r = sam_rect_by_name["mobilesam_right"]
                    if float(np.count_nonzero(m_l)) < valid_area * 0.42 and float(np.count_nonzero(m_r)) < valid_area * 0.42:
                        lr_u = cv2.bitwise_or(m_l, m_r)
                        if float(np.count_nonzero(lr_u)) < valid_area * 0.62:
                            lr_u = cls._keep_marker_connected_filled(lr_u, card_mask, marker_center, kernel)
                            masks.append(("mobilesam_lr_union", lr_u))

                if masks:
                    fast_sam_handled = True
                    # ~12 ms hızlı LAB renk-farkı maskesini de ekle (GrabCut/Canny/Otsu/Edge atlanır);
                    # tek renkli veya keskin kenarlı kutularda MobileSAM'i anında doğrular/tamamlar.
                    if marker_on_product and card_mask is not None:
                        erode_px = max(6, int(round(min(img_h, img_w) * 0.045)))
                        bk = cv2.getStructuringElement(cv2.MORPH_RECT, (erode_px * 2 + 1, erode_px * 2 + 1))
                        b_inner = cv2.erode(valid_mask, bk)
                        b_samples = image_bgr[(valid_mask > 0) & (b_inner == 0) & (card_mask == 0)]
                        if len(b_samples) < 60:
                            b_samples = image_bgr[(valid_mask > 0) & (card_mask == 0)]
                        if len(b_samples) >= 20:
                            b_step = max(1, len(b_samples) // 800)
                            b_lab_pts = cv2.cvtColor(b_samples[::b_step].reshape(-1, 1, 3), cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)
                            if len(b_lab_pts) >= 40:
                                cv2.setRNGSeed(42)
                                criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 12, 1.0)
                                _, b_lbls, b_ctrs = cv2.kmeans(b_lab_pts, 2, None, criteria, 2, cv2.KMEANS_PP_CENTERS)
                                dom_i = int(np.argmax(np.bincount(b_lbls.reshape(-1), minlength=2)))
                                border_dom_lab = b_ctrs[dom_i].astype(np.float32)
                                dom_pts = b_lab_pts[b_lbls.reshape(-1) == dom_i]
                            else:
                                border_dom_lab = np.median(b_lab_pts, axis=0).astype(np.float32)
                                dom_pts = b_lab_pts
                            b_diff = dom_pts - border_dom_lab
                            border_dom_mad = float(np.median(np.sqrt(0.65 * b_diff[:, 0] ** 2 + 1.35 * b_diff[:, 1] ** 2 + 1.35 * b_diff[:, 2] ** 2)))
                            lab_box_mask, delta_e_map = cls._build_lab_color_mask(
                                image_bgr, valid_mask, excluded_mask, border_dom_lab, border_dom_mad, kernel
                            )
                            lab_box_mask = cls._keep_marker_connected_filled(lab_box_mask, card_mask, marker_center, kernel)
                            masks.append(("box_lab_diff", lab_box_mask))

        if not fast_sam_handled:
            # Yöntem 1: Uyarlamalı renk mesafesi (sentetik beyaz/koyu zeminde tam piksel doğruluğu)
            color_thresh = min(65.0, max(18.0, 2.5 * bgr_mad))
            diff = np.linalg.norm(work_bgr.astype(np.float32) - bg_bgr.astype(np.float32), axis=2)
            color_mask = (diff > color_thresh).astype(np.uint8) * 255
            color_mask[valid_mask == 0] = 0
            color_mask[excluded_mask > 0] = 0
            color_mask = cv2.morphologyEx(color_mask, cv2.MORPH_CLOSE, kernel, iterations=2)
            if marker_on_product and card_mask is not None:
                color_mask = cls._keep_marker_connected_filled(color_mask, card_mask, marker_center, kernel)
            masks.append(("color_diff", color_mask))

            # Yöntem 2: Gri tonlama + Otsu
            gray = cv2.cvtColor(work_bgr, cv2.COLOR_BGR2GRAY)
            filtered = cv2.GaussianBlur(gray, (5 if is_real_world else 3, 5 if is_real_world else 3), 0)
            _, otsu_inv = cv2.threshold(filtered, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
            _, otsu_norm = cv2.threshold(filtered, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            otsu_mask = otsu_inv if bg_gray > 127 else otsu_norm
            otsu_mask[valid_mask == 0] = 0
            otsu_mask[excluded_mask > 0] = 0
            otsu_mask = cv2.morphologyEx(otsu_mask, cv2.MORPH_CLOSE, kernel, iterations=1)
            if marker_on_product and card_mask is not None:
                otsu_mask = cls._keep_marker_connected_filled(otsu_mask, card_mask, marker_center, kernel)
            masks.append(("otsu", otsu_mask))

            # Yöntem 3: Kenar tabanlı (Canny + morfolojik kapama)
            edges = cv2.Canny(filtered, 35 if is_real_world else 30, 115 if is_real_world else 110)
            edges[valid_mask == 0] = 0
            edges[excluded_mask > 0] = 0
            edge_mask = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel, iterations=3)
            if marker_on_product and card_mask is not None:
                edge_mask = cls._keep_marker_connected_filled(edge_mask, card_mask, marker_center, kernel)
            masks.append(("canny", edge_mask))

            # Gerçek dünya fotoğraflarında gelişmiş çoklu segmentasyon havuzu
            if tap_rect_xy is not None:
                gc_tap = cls._run_tap_seeded_grabcut_mask(
                    image_bgr, valid_mask, excluded_mask, tap_rect_xy,
                    marker_card_mask=card_mask if marker_on_product else None,
                )
                if gc_tap is not None:
                    masks.append(("grabcut_tap", gc_tap))

            if marker_on_product and card_mask is not None:
                # Dış çerçeveden (masa/duvar) baskın arka plan LAB rengini çıkar (marker halkasını KARIŞTIRMA!)
                erode_px = max(6, int(round(min(img_h, img_w) * 0.045)))
                bk = cv2.getStructuringElement(cv2.MORPH_RECT, (erode_px * 2 + 1, erode_px * 2 + 1))
                b_inner = cv2.erode(valid_mask, bk)
                b_samples = image_bgr[(valid_mask > 0) & (b_inner == 0) & (card_mask == 0)]
                if len(b_samples) < 60:
                    b_samples = image_bgr[(valid_mask > 0) & (card_mask == 0)]
                b_step = max(1, len(b_samples) // 1600)
                b_lab_pts = cv2.cvtColor(b_samples[::b_step].reshape(-1, 1, 3), cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)
                if len(b_lab_pts) >= 40:
                    cv2.setRNGSeed(42)
                    criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 15, 1.0)
                    _, b_lbls, b_ctrs = cv2.kmeans(b_lab_pts, 2, None, criteria, 3, cv2.KMEANS_PP_CENTERS)
                    dom_i = int(np.argmax(np.bincount(b_lbls.reshape(-1), minlength=2)))
                    border_dom_lab = b_ctrs[dom_i].astype(np.float32)
                    dom_pts = b_lab_pts[b_lbls.reshape(-1) == dom_i]
                else:
                    border_dom_lab = np.median(b_lab_pts, axis=0).astype(np.float32)
                    dom_pts = b_lab_pts
                b_diff = dom_pts - border_dom_lab
                border_dom_mad = float(np.median(np.sqrt(0.65 * b_diff[:, 0] ** 2 + 1.35 * b_diff[:, 1] ** 2 + 1.35 * b_diff[:, 2] ** 2)))

                lab_box_mask, delta_e_map = cls._build_lab_color_mask(
                    image_bgr, valid_mask, excluded_mask, border_dom_lab, border_dom_mad, kernel
                )
                lab_box_mask = cls._keep_marker_connected_filled(lab_box_mask, card_mask, marker_center, kernel)
                masks.append(("box_lab_diff", lab_box_mask))

                gc_anchor = cls._run_marker_anchored_grabcut_mask(
                    image_bgr, valid_mask, card_mask, border_dom_lab, marker_center, is_side_view=is_side_view
                )
                if gc_anchor is not None:
                    masks.append(("marker_anchored_gc", gc_anchor))

                lab_edge_mask = cls._build_lab_edge_filled_mask(image_bgr, valid_mask, excluded_mask, kernel)
                lab_edge_mask = cls._keep_marker_connected_filled(lab_edge_mask, card_mask, marker_center, kernel)
                masks.append(("lab_edges", lab_edge_mask))
            elif is_real_world:
                dom_lab, dom_mad = cls._estimate_dominant_surface_lab(image_bgr, valid_mask, excluded_mask)
                lab_mask, delta_e_map = cls._build_lab_color_mask(
                    image_bgr, valid_mask, excluded_mask, dom_lab, dom_mad, kernel
                )
                masks.append(("lab_color", lab_mask))

                # ArUco kartının hemen çevresindeki yerel masa yüzeyi rengine göre segmentasyon
                marker_surf = cls._estimate_marker_ring_surface_lab(image_bgr, valid_mask, excluded_mask)
                if marker_surf is not None:
                    m_lab, m_mad = marker_surf
                    local_mask, local_delta_e_map = cls._build_lab_color_mask(
                        image_bgr, valid_mask, excluded_mask, m_lab, m_mad, kernel
                    )
                    masks.append(("local_surface", local_mask))
                    if not fast_mode:
                        gc_local = cls._run_guided_grabcut_mask(image_bgr, valid_mask, excluded_mask, local_delta_e_map)
                        if gc_local is not None:
                            masks.append(("grabcut_local", gc_local))

                lab_edge_mask = cls._build_lab_edge_filled_mask(image_bgr, valid_mask, excluded_mask, kernel)
                masks.append(("lab_edges", lab_edge_mask))

                if not fast_mode:
                    gc_guided = cls._run_guided_grabcut_mask(image_bgr, valid_mask, excluded_mask, delta_e_map)
                    if gc_guided is not None:
                        masks.append(("grabcut_guided", gc_guided))

                if not fast_mode or tap_rect_xy is None:
                    gc_sal = cls._run_saliency_roi_grabcut_mask(image_bgr, valid_mask, excluded_mask, marker_info)
                    if gc_sal is not None:
                        masks.append(("saliency_roi", gc_sal))

                if not fast_mode:
                    gc_wide = cls._run_grabcut_mask(work_bgr, valid_mask, excluded_mask, border_margin_ratio=0.05)
                    if gc_wide is not None:
                        masks.append(("grabcut", gc_wide))

                    gc_tight = cls._run_grabcut_mask(work_bgr, valid_mask, excluded_mask, border_margin_ratio=0.10)
                    if gc_tight is not None:
                        masks.append(("grabcut_tight", gc_tight))

        # Lokal Depth Anything V2 Small (ONNX) — yalnızca yan profil nihai çekiminde (~0.6 sn)
        # ArUco düzleminden uzaktaki duvar/monitör ve yakındaki ön masa piksellerini ayırır
        depth_bg_points: List[Tuple[float, float]] = []
        depth_far_bg_rect: Optional[np.ndarray] = None
        if (
            is_side_view
            and (not fast_mode)
            and is_real_world
            and natural_bgr is not None
            and raw_marker_bbox is not None
        ):
            H_shifted_d = marker_info.get("H_shifted")
            depth_est = DepthAnythingEstimator.get_instance()
            if depth_est.is_available() and H_shifted_d is not None:
                d_info = depth_est.analyze_marker_depth_plane(
                    natural_bgr=natural_bgr,
                    raw_marker_bbox=raw_marker_bbox,
                    tap_nat_xy=tap_nat_xy,
                )
                if d_info is not None:
                    depth_bg_points = d_info.get("bg_points", [])
                    far_nat = d_info.get("far_bg_mask")
                    if far_nat is not None:
                        depth_far_bg_rect = cv2.warpPerspective(
                            far_nat,
                            H_shifted_d,
                            (img_w, img_h),
                            flags=cv2.INTER_NEAREST,
                            borderMode=cv2.BORDER_CONSTANT,
                            borderValue=0,
                        )
                        depth_far_bg_rect[valid_mask == 0] = 0

        # Lokal MobileSAM ONNX yapay zeka segmentasyonu:
        # DOĞAL (yamultulmamış) kamera görüntüsü üzerinde eksene duyarlı sorgular + derinlik
        # negatif noktalarıyla çalışır, ardından temiz maskeleri H_shifted ile ölçüm düzlemine aktarır.
        if (not fast_sam_handled) and (is_real_world or marker_on_product or tap_rect_xy is not None):
            sam = MobileSamSegmenter.get_instance()
            H_shifted = marker_info.get("H_shifted")
            H_inv = marker_info.get("H_inv")
            if sam.is_available() and natural_bgr is not None and raw_marker_bbox is not None and H_shifted is not None:
                fallback_nat_pos: Optional[Tuple[float, float]] = None
                if not marker_on_product and tap_nat_xy is None and H_inv is not None:
                    for m_name, m_arr in masks:
                        if m_name in ("local_surface", "saliency_roi", "lab_color"):
                            ys, xs = np.where((m_arr > 0) & (excluded_mask == 0) & (valid_mask > 0))
                            if len(xs) >= 150:
                                r_pt = np.array([[[float(np.median(xs)), float(np.median(ys))]]], dtype=np.float32)
                                mapped_nat = cv2.perspectiveTransform(r_pt, H_inv).reshape(2)
                                fallback_nat_pos = (float(mapped_nat[0]), float(mapped_nat[1]))
                                break

                sam_nat_masks = sam.segment_on_natural_image(
                    natural_bgr=natural_bgr,
                    raw_marker_bbox=raw_marker_bbox,
                    marker_on_product=marker_on_product,
                    is_side_view=is_side_view,
                    tap_nat_xy=tap_nat_xy,
                    fallback_pos_xy=fallback_nat_pos,
                    raw_marker_corners=raw_marker_corners,
                    extra_neg_points=depth_bg_points if depth_bg_points else None,
                    fast_mode=fast_mode,
                )
                sam_rect_by_name: Dict[str, np.ndarray] = {}
                for sam_name, sam_nat_mask in sam_nat_masks:
                    sam_rect = cv2.warpPerspective(
                        sam_nat_mask,
                        H_shifted,
                        (img_w, img_h),
                        flags=cv2.INTER_NEAREST,
                        borderMode=cv2.BORDER_CONSTANT,
                        borderValue=0,
                    )
                    sam_rect[valid_mask == 0] = 0
                    if marker_on_product and card_mask is not None:
                        # Duvar/masaya düşüp kadrajın çoğunu kaplayan sorguyu marker ile birleştirmeden ele
                        if float(np.count_nonzero(sam_rect)) > valid_area * 0.62:
                            continue
                        sam_rect_by_name[sam_name] = sam_rect
                        sam_rect = cls._keep_marker_connected_filled(sam_rect, card_mask, marker_center, kernel)
                    else:
                        sam_rect[excluded_mask > 0] = 0
                    masks.append((sam_name, sam_rect))

                # Yan/üst çekimde marker kutuyu ortadan ikiye böldüyse ve sol+sağ ayrı maskeler çıktıysa birleştir
                if (
                    marker_on_product
                    and card_mask is not None
                    and "mobilesam_left" in sam_rect_by_name
                    and "mobilesam_right" in sam_rect_by_name
                ):
                    m_l = sam_rect_by_name["mobilesam_left"]
                    m_r = sam_rect_by_name["mobilesam_right"]
                    if (
                        float(np.count_nonzero(m_l)) < valid_area * 0.42
                        and float(np.count_nonzero(m_r)) < valid_area * 0.42
                    ):
                        lr_u = cv2.bitwise_or(m_l, m_r)
                        if float(np.count_nonzero(lr_u)) < valid_area * 0.62:
                            lr_u = cls._keep_marker_connected_filled(lr_u, card_mask, marker_center, kernel)
                            masks.append(("mobilesam_lr_union", lr_u))

        # Kenar gradyan haritası (gerçek fotoğraflarda keskin kutu kenarlarını gölgelerden ayırmak için)
        grad_norm: Optional[np.ndarray] = None
        if is_real_world:
            if fast_mode and img_w > 320 and img_h > 320:
                gw, gh = img_w // 2, img_h // 2
                small_g = cv2.resize(image_bgr, (gw, gh), interpolation=cv2.INTER_AREA)
                small_v = cv2.resize(valid_mask, (gw, gh), interpolation=cv2.INTER_NEAREST)
                lab_for_grad = cv2.cvtColor(small_g, cv2.COLOR_BGR2LAB)
                gmag = np.zeros((gh, gw), dtype=np.float32)
                for ch_idx, wt in ((0, 0.6), (1, 1.0), (2, 1.0)):
                    ch_blur = cv2.GaussianBlur(lab_for_grad[:, :, ch_idx], (3, 3), 0)
                    gx = cv2.Sobel(ch_blur, cv2.CV_32F, 1, 0, ksize=3)
                    gy = cv2.Sobel(ch_blur, cv2.CV_32F, 0, 1, ksize=3)
                    gmag += wt * cv2.magnitude(gx, gy)
                p95 = float(np.percentile(gmag[small_v > 0], 95)) if np.any(small_v > 0) else 1.0
                grad_small = np.clip(gmag / max(10.0, p95), 0.0, 1.0)
                grad_norm = cv2.resize(grad_small, (img_w, img_h), interpolation=cv2.INTER_LINEAR)
            else:
                lab_for_grad = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2LAB)
                gmag = np.zeros((img_h, img_w), dtype=np.float32)
                for ch_idx, wt in ((0, 0.6), (1, 1.0), (2, 1.0)):
                    ch_blur = cv2.GaussianBlur(lab_for_grad[:, :, ch_idx], (5, 5), 0)
                    gx = cv2.Sobel(ch_blur, cv2.CV_32F, 1, 0, ksize=3)
                    gy = cv2.Sobel(ch_blur, cv2.CV_32F, 0, 1, ksize=3)
                    gmag += wt * cv2.magnitude(gx, gy)
                p95 = float(np.percentile(gmag[valid_mask > 0], 95)) if np.any(valid_mask > 0) else 1.0
                grad_norm = np.clip(gmag / max(10.0, p95), 0.0, 1.0)

        border_tol = max(6, int(round(min(valid_w, valid_h) * 0.015)))
        center_x = valid_bbox[0] + valid_w / 2.0
        center_y = valid_bbox[1] + valid_h / 2.0
        max_center_dist = max(1.0, math.hypot(valid_w / 2.0, valid_h / 2.0))
        mx, my, mw, mh = marker_info["bbox"]
        marker_bottom_y = my + mh + max(6, int(round(mh * 0.22)))
        eff_ppm = float(ppm) if (ppm is not None and ppm > 0) else float(marker_info.get("ppm_mean", 0.0))

        raw_candidates: List[Dict[str, Any]] = []
        oversized_seen = False

        for method_name, raw_mask in masks:
            mask = raw_mask.copy()
            mask[valid_mask == 0] = 0
            mask[excluded_mask > 0] = 0
            if is_real_world and is_side_view:
                mask = cls._strip_full_width_surface_bands(mask, valid_mask)
            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for cnt in contours:
                area = float(cv2.contourArea(cnt))
                if area > max_area:
                    oversized_seen = True
                    continue
                if area < min_area:
                    continue

                rect = cv2.minAreaRect(cnt)
                (rcx, rcy), (rw, rh), _ = rect
                if rw <= 1 or rh <= 1:
                    continue

                rect_area = float(rw * rh)
                fill_ratio = area / max(1.0, rect_area)
                if fill_ratio < (0.42 if is_real_world else 0.35):
                    continue

                hull = cv2.convexHull(cnt)
                hull_area = float(cv2.contourArea(hull))
                solidity = area / max(1.0, hull_area)
                if is_real_world and solidity < 0.55:
                    continue

                long_side = float(max(rw, rh))
                short_side = float(min(rw, rh))
                xb, yb, wb, hb = cv2.boundingRect(cnt)
                cand_box_pts = cv2.boxPoints(rect).astype(np.float32)

                # Yan çekimde gölge/köşe çıkıntılarını ArUco açısına DEĞİL, kutunun kendi
                # minAreaRect eksenine göre kırp (ArUco 25-45° yamuk yapıştırılsa bile tam oturur!).
                if is_real_world and is_side_view:
                    trimmed_pts, trimmed_bbox, t_short, t_long = cls._compute_trimmed_side_box(cnt, rect)
                    cand_box_pts = trimmed_pts
                    xb, yb, wb, hb = trimmed_bbox
                    short_side = t_short
                    long_side = t_long
                    rect_area = float(max(1.0, t_short * t_long))
                    fill_ratio = min(1.0, area / rect_area)
                    vx0, vy0, vw_v, vh_v = valid_bbox
                    border_touches = (
                        int(xb <= vx0 + border_tol)
                        + int(yb <= vy0 + border_tol)
                        + int((xb + wb - 1) >= (vx0 + vw_v - 1) - border_tol)
                        + int((yb + hb - 1) >= (vy0 + vh_v - 1) - border_tol)
                    )
                else:
                    border_touches = cls._count_border_touches(cnt, valid_bbox, border_tol)
                is_card_only = False

                if not is_real_world:
                    border_factor = 1.0 if border_touches == 0 else (0.55 if border_touches == 1 else 0.15)
                    score = rect_area * (0.7 + 0.3 * min(1.0, fill_ratio)) * border_factor
                    if method_name == "color_diff":
                        score *= 1.05
                    if tap_rect_xy is not None:
                        dist_to_cnt = float(cv2.pointPolygonTest(cnt, tap_rect_xy, True))
                        if dist_to_cnt >= 0.0:
                            score *= 8.0
                        else:
                            score *= 0.05
                else:
                    # Fiziksel boyut (cm) filtresi: ArUco ppm'i zaten doğru!
                    phys_factor = 1.0
                    if eff_ppm > 0.05:
                        short_cm = (short_side / eff_ppm) / 10.0
                        long_cm = (long_side / eff_ppm) / 10.0
                        if short_cm < 1.2 or long_cm > 250.0:
                            continue
                        if short_cm < 2.2:
                            phys_factor = 0.45

                    if border_touches == 0:
                        border_factor = 1.0
                    elif border_touches == 1:
                        border_factor = 0.32
                    else:
                        border_factor = 0.04

                    if wb > valid_w * 0.78 or hb > valid_h * 0.78:
                        border_factor *= 0.15
                    if is_side_view and hb > valid_h * 0.58 and fill_ratio < 0.85:
                        border_factor *= 0.22

                    # Masa/arka plan dev bloklarını değil gerçek ürün boyut aralığını (2.5%..45%) ödüllendir
                    area_ratio = rect_area / valid_area
                    if area_ratio < 0.015:
                        size_factor = 0.35 * math.sqrt(area_ratio / 0.015)
                    elif area_ratio <= 0.45:
                        size_factor = 0.75 + 0.25 * math.sqrt(area_ratio / 0.45)
                    elif area_ratio <= 0.60:
                        size_factor = 0.65
                    else:
                        size_factor = 0.20

                    shape_factor = (min(1.0, fill_ratio) ** 1.25) * (min(1.0, solidity) ** 1.25)
                    dist_norm = math.hypot(rcx - center_x, rcy - center_y) / max_center_dist
                    centrality = max(0.0, 1.0 - dist_norm)
                    edge_str = cls._contour_edge_strength(cnt, grad_norm) if grad_norm is not None else 0.5

                    # İç renk kontrastı: yerel masa yüzeyinden ayrışan ürünler yüksek puan alır
                    contrast_factor = 1.0
                    de_ref = local_delta_e_map if local_delta_e_map is not None else delta_e_map
                    if de_ref is not None:
                        roi_de = de_ref[yb : yb + hb, xb : xb + wb]
                        if roi_de.size > 0:
                            med_de = float(np.median(roi_de))
                            contrast_factor = 0.55 + 0.65 * min(1.0, med_de / 28.0)

                    # Aday kontur hem ArUco'yu içine alıyor hem de kadrajın >%32'sini kaplıyorsa:
                    # - Marker Yanda modunda muhtemelen masadır -> cezalandır
                    # - Marker Kutu Üstünde modunda tam tersi: ürün markerı İÇERMELİDİR!
                    marker_cx = mx + mw / 2.0
                    marker_cy = my + mh / 2.0
                    marker_anchor_factor = 1.0
                    is_card_only = False
                    if marker_on_product:
                        contains_marker = cv2.pointPolygonTest(cnt, (float(marker_cx), float(marker_cy)), False) >= 0
                        if contains_marker and area_ratio <= 0.68:
                            marker_anchor_factor = 3.00
                            # Sadece ArUco kartının kendisi (~7.4x7.4 cm) ASLA gerçek ürün kutusunu geçmemeli!
                            if card_area > 0 and area <= card_area * 1.32:
                                is_card_only = True
                                marker_anchor_factor *= 0.03
                            elif card_area > 0 and area <= card_area * 1.55:
                                marker_anchor_factor *= 0.30
                        else:
                            marker_anchor_factor = 0.10
                    else:
                        encloses_marker = (
                            xb <= mx and yb <= my and (xb + wb) >= (mx + mw) and (yb + hb) >= (my + mh)
                        )
                        if encloses_marker and area_ratio > 0.32:
                            border_factor *= 0.18

                    # ArUco kartına yakınlık ödülü: ürün fiziksel olarak referans kartının yakınında olur
                    gap_x = max(0.0, max(xb - (mx + mw), mx - (xb + wb)))
                    gap_y = max(0.0, max(yb - (my + mh), my - (yb + hb)))
                    marker_gap = math.hypot(gap_x, gap_y)
                    marker_side = max(20.0, float(max(mw, mh)))
                    if marker_gap <= marker_side * 3.8:
                        proximity_factor = 1.12
                    elif marker_gap <= marker_side * 6.5:
                        proximity_factor = 1.00
                    else:
                        proximity_factor = 0.80

                    # Yan profilde ürün tabanı ArUco kartı taban hizasına yakın olmalı (marker yanda iken)
                    ground_factor = 1.0
                    if is_side_view and not marker_on_product:
                        obj_bottom_y = yb + hb
                        ground_err = abs(obj_bottom_y - marker_bottom_y) / max(1.0, float(valid_h))
                        if ground_err <= 0.16:
                            ground_factor = 1.18
                        elif ground_err > 0.30:
                            ground_factor = 0.65

                    method_bonus = {
                        "mobilesam_tap": 1.90,
                        "mobilesam_ring": 1.85,
                        "mobilesam_lr_pair": 1.82,
                        "mobilesam_ud_pair": 1.75,
                        "mobilesam_lr_union": 1.74,
                        "mobilesam_left": 1.62,
                        "mobilesam_right": 1.62,
                        "mobilesam_up": 1.58,
                        "mobilesam_down": 1.58,
                        "mobilesam_box": 1.60,
                        "grabcut_tap": 1.65,
                        "marker_anchored_gc": 1.42,
                        "box_lab_diff": 1.32,
                        "saliency_roi": 1.26,
                        "local_surface": 1.24,
                        "grabcut_local": 1.22,
                        "grabcut_guided": 1.16,
                        "lab_edges": 1.22,
                        "lab_color": 1.10,
                        "grabcut": 0.98,
                        "grabcut_tight": 0.98,
                        "canny": 1.00,
                        "color_diff": 0.96,
                        "otsu": 0.94,
                    }.get(method_name, 1.0)

                    # Kullanıcı ekranda ürüne dokunduysa o noktayı içeren kontura güçlü öncelik ver
                    tap_factor = 1.0
                    if tap_rect_xy is not None:
                        dist_to_cnt = float(cv2.pointPolygonTest(cnt, tap_rect_xy, True))
                        if dist_to_cnt >= 0.0 and area_ratio <= 0.58:
                            tap_factor = 3.20
                        elif dist_to_cnt >= -max(15.0, min(valid_w, valid_h) * 0.05) and area_ratio <= 0.58:
                            tap_factor = 1.45
                        else:
                            tap_factor = 0.20

                    # Fikir 1 + Seçenek 2 — Üst çekim (W, L) kılavuzu: yan profilde yatay uzunluğu üst çekimle
                    # uyuşan adayları güçlü biçimde ödüllendir, çok alakasız (örn. 5 cm veya 71 cm) blokları ele!
                    prior_factor = 1.0
                    if is_side_view and expected_horiz_cm is not None and eff_ppm > 0.05:
                        exp_a, exp_b = expected_horiz_cm
                        if exp_a >= 1.5 and exp_b >= 1.5:
                            sv_px_p, sh_px_p = cls._split_rect_vertical_horizontal(
                                {
                                    "box_points": cand_box_pts,
                                    "bbox": (xb, yb, wb, hb),
                                    "short_px": short_side,
                                    "long_px": long_side,
                                    "H_inv": marker_info.get("H_inv"),
                                }
                            )
                            sh_cm_p = (sh_px_p / eff_ppm) / 10.0
                            sv_cm_p = (sv_px_p / eff_ppm) / 10.0
                            diff_h = min(abs(sh_cm_p - exp_a) / exp_a, abs(sh_cm_p - exp_b) / exp_b)
                            diff_v = min(abs(sv_cm_p - exp_a) / exp_a, abs(sv_cm_p - exp_b) / exp_b)
                            best_pdiff = min(diff_h, diff_v) if fast_mode else min(diff_h, diff_v + 0.08)
                            if best_pdiff <= 0.16:
                                prior_factor = 2.15
                            elif best_pdiff <= 0.28:
                                prior_factor = 1.35
                            elif best_pdiff <= 0.42:
                                prior_factor = 0.65
                            else:
                                prior_factor = 0.18

                    # Fikir 4 — Derinlik düzlemi cezası: ArUco'dan çok uzaktaki (duvar/monitör) piksellere
                    # taşan yan adayları derinlik haritasıyla cezalandır
                    depth_factor = 1.0
                    if depth_far_bg_rect is not None and wb > 2 and hb > 2:
                        roi_far = depth_far_bg_rect[yb : yb + hb, xb : xb + wb]
                        if roi_far.size > 0:
                            far_ratio = float(np.count_nonzero(roi_far)) / float(roi_far.size)
                            if far_ratio > 0.45:
                                depth_factor = 0.28
                            elif far_ratio > 0.28:
                                depth_factor = 0.65

                    score = (
                        size_factor
                        * phys_factor
                        * shape_factor
                        * contrast_factor
                        * proximity_factor
                        * marker_anchor_factor
                        * ground_factor
                        * tap_factor
                        * prior_factor
                        * depth_factor
                        * (0.45 + 0.55 * edge_str)
                        * (0.72 + 0.28 * centrality)
                        * border_factor
                        * method_bonus
                    )

                raw_candidates.append(
                    {
                        "contour": cnt,
                        "rect": rect,
                        "box_points": cand_box_pts,
                        "area": area,
                        "rect_area": rect_area,
                        "fill_ratio": fill_ratio,
                        "solidity": solidity,
                        "border_touches": border_touches,
                        "long_px": long_side,
                        "short_px": short_side,
                        "bbox": (xb, yb, wb, hb),
                        "aspect_ratio": long_side / short_side,
                        "method": method_name,
                        "bgr_mad": round(bgr_mad, 2),
                        "is_real_world": is_real_world,
                        "is_card_only": is_card_only,
                        "score": float(score),
                        "valid_area": valid_area,
                        "H_inv": marker_info.get("H_inv"),
                    }
                )

        if oversized_seen and not raw_candidates:
            raise ValueError(
                "Ürün konturu kadrajın %92'sinden büyük görünüyor veya arka plan ile ayrışamıyor. "
                "Lütfen ürünü kadraja sığdırın ve mat/zıt renkli bir zemin kullanın."
            )

        if not raw_candidates:
            raise ValueError(
                "5x5 cm ArUco Marker bulundu ancak ölçülecek ürün/koli konturu tespit edilemedi. "
                "Arka plan ile ürün arasındaki kontrast düşükse koyu/mat bir zemin kullanın."
            )

        # En iyi 12 farklı konumdaki adayı (IoU < 0.75) ve her yöntemin liderini sakla
        raw_candidates.sort(key=lambda c: c["score"], reverse=True)
        top_candidates: List[Dict[str, Any]] = []
        seen_methods: set[str] = set()

        def _is_dup(cand: Dict[str, Any], pool: List[Dict[str, Any]]) -> bool:
            x1, y1, w1, h1 = cand["bbox"]
            for kept in pool:
                x2, y2, w2, h2 = kept["bbox"]
                ix0, iy0 = max(x1, x2), max(y1, y2)
                ix1, iy1 = min(x1 + w1, x2 + w2), min(y1 + h1, y2 + h2)
                inter = max(0, ix1 - ix0) * max(0, iy1 - iy0)
                union = max(1, w1 * h1 + w2 * h2 - inter)
                if inter / union > 0.75:
                    return True
            return False

        for cand in raw_candidates:
            if not _is_dup(cand, top_candidates):
                top_candidates.append(cand)
                seen_methods.add(cand["method"])
            if len(top_candidates) >= 8:
                break

        # Eksik kalan segmentasyon yöntemlerinin en iyi adayını da çapraz eşleştirme havuzuna ekle
        for cand in raw_candidates:
            if len(top_candidates) >= 12:
                break
            if cand["method"] not in seen_methods and not _is_dup(cand, top_candidates):
                top_candidates.append(cand)
                seen_methods.add(cand["method"])

        best_candidate = top_candidates[0]
        best_candidate["top_candidates"] = top_candidates

        if best_candidate["area"] > valid_area * 0.85:
            warnings.append("Ürün konturu kadrajın %85'inden büyük; kenar kesilmesi riski var.")

        if is_real_world and best_candidate["border_touches"] >= 2:
            warnings.append(
                "Tespit edilen nesne kadraj kenarlarına taşıyor; arka plan/masa karışmış olabilir. "
                "Biraz daha uzaktan ve tek renkli zemin üzerinde çekim yapınız."
            )

        if best_candidate["aspect_ratio"] > MAX_ASPECT_RATIO_WARN:
            warnings.append(
                f"Ürün en-boy oranı çok uç ({best_candidate['aspect_ratio']:.1f}:1); ölçümü doğrulayın."
            )

        return best_candidate, warnings

    @staticmethod
    def _split_rect_vertical_horizontal(
        target: Dict[str, Any],
        H_inv: Optional[np.ndarray] = None,
    ) -> Tuple[float, float]:
        """
        Yan profil çekiminde döndürülmüş dikdörtgenin 2 komşu kenar vektöründen
        dikey eksene en yakın olanı (yükseklik) ve yatay eksene en yakın olanı ayırır.
        H_inv mevcutsa dikeylik kararını DOĞAL kamera görüntüsü ekseninde verir; böylece
        ArUco etiketi kutuya 30-90° yamuk yapıştırılsa bile Yükseklik (H) ile Yatay karışmaz!
        """
        box = target.get("box_points")
        if box is not None and len(box) == 4:
            box_f = np.asarray(box, dtype=np.float32).reshape(4, 2)
            v1 = box_f[1] - box_f[0]
            v2 = box_f[2] - box_f[1]
            l1 = float(np.linalg.norm(v1))
            l2 = float(np.linalg.norm(v2))
            if l1 > 1.0 and l2 > 1.0:
                h_inv = H_inv if H_inv is not None else target.get("H_inv")
                if h_inv is not None:
                    nat_box = cv2.perspectiveTransform(box_f.reshape(-1, 1, 2), h_inv).reshape(4, 2)
                    nv1 = nat_box[1] - nat_box[0]
                    nv2 = nat_box[2] - nat_box[1]
                    nl1 = float(np.linalg.norm(nv1))
                    nl2 = float(np.linalg.norm(nv2))
                    if nl1 > 1.0 and nl2 > 1.0:
                        vert1 = abs(float(nv1[1])) / nl1
                        vert2 = abs(float(nv2[1])) / nl2
                        return (l1, l2) if vert1 >= vert2 else (l2, l1)

                vert1 = abs(float(v1[1])) / l1
                vert2 = abs(float(v2[1])) / l2
                if vert1 >= vert2:
                    return l1, l2
                return l2, l1

        _, _, obj_w, obj_h = target["bbox"]
        if obj_h <= obj_w:
            return target["short_px"], target["long_px"]
        return target["long_px"], target["short_px"]

    @staticmethod
    def _render_debug_preview_base64(
        rect_bgr: np.ndarray,
        marker_info: Dict[str, Any],
        target_obj: Dict[str, Any],
        label_text: str,
        max_dim: int = 640,
    ) -> Optional[str]:
        """
        Rektifiye görüntü üzerine mavi ArUco çerçevesi + parlak yeşil ürün kutusu
        çizerek kullanıcıya doğrulama önizlemesi (base64 JPEG) üretir.
        """
        try:
            vis = rect_bgr.copy()
            h, w = vis.shape[:2]
            thickness = max(2, int(round(max(h, w) * 0.004)))

            # Mavi: ArUco marker
            m_pts = np.round(marker_info["corners"]).astype(np.int32).reshape((-1, 1, 2))
            cv2.polylines(vis, [m_pts], True, (255, 130, 30), thickness)

            # Yeşil: Tespit edilen ürün kutusu
            box_pts = np.round(target_obj["box_points"]).astype(np.int32).reshape((-1, 1, 2))
            cv2.polylines(vis, [box_pts], True, (34, 211, 70), thickness + 1)

            # Yarı saydam üst etiket şeridi
            scale = min(1.0, max_dim / float(max(h, w)))
            if scale < 1.0:
                vis = cv2.resize(
                    vis,
                    (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
                    interpolation=cv2.INTER_AREA,
                )

            vh, vw = vis.shape[:2]
            bar_h = min(34, max(24, vh // 12))
            overlay = vis.copy()
            cv2.rectangle(overlay, (0, 0), (vw, bar_h), (15, 23, 42), -1)
            cv2.addWeighted(overlay, 0.78, vis, 0.22, 0, vis)
            cv2.putText(
                vis,
                label_text,
                (10, bar_h - 9),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (255, 255, 255),
                1,
                cv2.LINE_AA,
            )

            ok, enc = cv2.imencode(".jpg", vis, [int(cv2.IMWRITE_JPEG_QUALITY), 78])
            if not ok:
                return None
            return base64.b64encode(enc.tobytes()).decode("ascii")
        except Exception:
            return None

    @staticmethod
    def _render_clean_rectified_base64(
        rect_bgr: np.ndarray,
        marker_info: Dict[str, Any],
        max_dim: int = 800,
    ) -> Optional[str]:
        """
        Etkileşimli kutu düzeltme ekranı için yalnızca mavi ArUco çerçevesi işaretli
        temiz rektifiye JPEG (base64) üretir.
        """
        try:
            vis = rect_bgr.copy()
            h, w = vis.shape[:2]
            thickness = max(2, int(round(max(h, w) * 0.004)))
            m_pts = np.round(marker_info["corners"]).astype(np.int32).reshape((-1, 1, 2))
            cv2.polylines(vis, [m_pts], True, (255, 130, 30), thickness)

            scale = min(1.0, max_dim / float(max(h, w)))
            if scale < 1.0:
                vis = cv2.resize(
                    vis,
                    (max(1, int(round(w * scale))), max(1, int(round(h * scale)))),
                    interpolation=cv2.INTER_AREA,
                )

            ok, enc = cv2.imencode(".jpg", vis, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
            if not ok:
                return None
            return base64.b64encode(enc.tobytes()).decode("ascii")
        except Exception:
            return None

    @staticmethod
    def _bbox_to_norm(target_obj: Dict[str, Any], rect_bgr: np.ndarray) -> List[float]:
        rh, rw = rect_bgr.shape[:2]
        xb, yb, wb, hb = target_obj["bbox"]
        x0 = max(0.0, min(1.0, xb / float(max(1, rw))))
        y0 = max(0.0, min(1.0, yb / float(max(1, rh))))
        x1 = max(x0 + 0.02, min(1.0, (xb + wb) / float(max(1, rw))))
        y1 = max(y0 + 0.02, min(1.0, (yb + hb) / float(max(1, rh))))
        return [round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4)]

    @classmethod
    def _quad_to_norm(cls, target_obj: Dict[str, Any], rect_bgr: np.ndarray) -> List[float]:
        """Döndürülmüş 4 köşeyi [Sol-Üst, Sağ-Üst, Sağ-Alt, Sol-Alt] sırasıyla 8 normalize float olarak döner."""
        rh, rw = rect_bgr.shape[:2]
        pts = target_obj.get("box_points")
        if pts is None or len(pts) != 4:
            x0, y0, x1, y1 = cls._bbox_to_norm(target_obj, rect_bgr)
            return [x0, y0, x1, y0, x1, y1, x0, y1]

        ordered = cls._order_corners_upright(np.asarray(pts, dtype=np.float32).reshape(4, 2))
        out: List[float] = []
        for px, py in ordered:
            nx = round(max(0.01, min(0.99, float(px) / float(max(1, rw)))), 4)
            ny = round(max(0.01, min(0.99, float(py) / float(max(1, rh)))), 4)
            out.extend([nx, ny])
        return out

    def _analyze_single_view(
        self,
        image_bgr: np.ndarray,
        view_label: str,
        is_side_view: bool = False,
        tap_norm: Optional[Tuple[float, float]] = None,
        preview_aspect: Optional[float] = None,
        fast_mode: bool = False,
        marker_on_product: bool = False,
        expected_horiz_cm: Optional[Tuple[float, float]] = None,
    ) -> Dict[str, Any]:
        warnings: List[str] = []
        max_edge = 840 if fast_mode else self.max_edge_px
        scaled_bgr, _ = self._resize_for_processing(image_bgr, max_edge)
        marker_info = self._detect_aruco_marker(scaled_bgr)

        if marker_info is None:
            raise ValueError(
                f"{view_label} içinde DICT_5X5_50 ArUco Marker tespit edilemedi. "
                "Lütfen 5x5 cm ArUco Marker'ın net, düz ve beyaz çerçevesiyle (quiet-zone) "
                "tam görünür olduğundan emin olunuz."
            )

        if marker_info["near_border"]:
            warnings.append(f"{view_label}: ArUco marker köşeleri kadraj sınırına çok yakın.")
        if marker_info["perspective_ratio"] > 1.35:
            warnings.append(
                f"{view_label}: Yüksek perspektif eğimi tespit edildi (oran {marker_info['perspective_ratio']:.2f}); "
                "homografi düzeltmesi uygulandı ancak kamerayı daha dik tutmanız önerilir."
            )
        if marker_info["mean_side_px"] < 55.0:
            warnings.append(
                f"{view_label}: ArUco marker görüntüde çok küçük ({marker_info['mean_side_px']:.0f} px); "
                "daha yakından çekim önerilir."
            )

        rect_bgr, valid_mask, rect_marker, ppm = self._rectify_image_by_marker(scaled_bgr, marker_info)

        tap_rect_xy: Optional[Tuple[float, float]] = None
        tap_nat_xy: Optional[Tuple[float, float]] = None
        if tap_norm is not None and rect_marker.get("H_shifted") is not None:
            sh, sw = scaled_bgr.shape[:2]
            tpx, tpy = self._map_tap_norm_to_image_px(tap_norm, sw, sh, preview_aspect=preview_aspect)
            tap_nat_xy = (tpx, tpy)
            pt_arr = np.array([[[tpx, tpy]]], dtype=np.float32)
            mapped = cv2.perspectiveTransform(pt_arr, rect_marker["H_shifted"]).reshape(2)
            rh, rw = rect_bgr.shape[:2]
            if 0.0 <= mapped[0] < rw and 0.0 <= mapped[1] < rh:
                tap_rect_xy = (float(mapped[0]), float(mapped[1]))

        target_obj, contour_warnings = self._extract_product_contour(
            rect_bgr,
            valid_mask,
            rect_marker,
            is_side_view=is_side_view,
            ppm=ppm,
            tap_rect_xy=tap_rect_xy,
            fast_mode=fast_mode,
            marker_on_product=marker_on_product,
            natural_bgr=scaled_bgr,
            raw_marker_bbox=marker_info["bbox"],
            tap_nat_xy=tap_nat_xy,
            raw_marker_corners=marker_info["corners"],
            expected_horiz_cm=expected_horiz_cm,
        )
        warnings.extend(f"{view_label}: {w}" for w in contour_warnings)

        return {
            "marker_info": rect_marker,
            "raw_marker_info": marker_info,
            "scaled_shape": scaled_bgr.shape[:2],
            "target_obj": target_obj,
            "candidates": target_obj.get("top_candidates", [target_obj]),
            "ppm": ppm,
            "warnings": warnings,
            "rectified_bgr": rect_bgr,
            "tap_used": tap_rect_xy is not None,
        }

    def live_detect_frame(
        self,
        image_bgr: np.ndarray,
        is_side_view: bool = False,
        tap_norm: Optional[Tuple[float, float]] = None,
        marker_on_product: bool = True,
        expected_horiz_cm: Optional[Tuple[float, float]] = None,
    ) -> Dict[str, Any]:
        """
        Canlı kamera önizlemesi için tek karede hızlı (~70-130 ms) ArUco (mavi) + ürün (yeşil)
        tespiti yapar ve koordinatları doğrudan kamera önizleme görüntüsü üzerine [0..1]
        normalize edilmiş olarak geri yansıtır (H_inv ile). Asla 422 hatası fırlatmaz.
        """
        scaled_bgr, _ = self._resize_for_processing(image_bgr, 720)
        sh, sw = scaled_bgr.shape[:2]
        marker_info = self._detect_aruco_marker(scaled_bgr)

        if marker_info is None:
            return {
                "marker_detected": False,
                "marker_id": None,
                "marker_quad_norm": None,
                "product_detected": False,
                "product_quad_norm": None,
                "product_polygon_norm": None,
                "estimated_primary_cm": None,
                "estimated_secondary_cm": None,
                "ppm": None,
                "confidence": 0.0,
                "method": None,
                "status_hint": "5×5 cm ArUco kartı aranıyor...",
            }

        # Mavi ArUco 4 köşesini doğrudan önizleme karesine normalize et
        m_pts = self._order_corners_upright(marker_info["corners"])
        marker_quad_norm: List[float] = []
        for px, py in m_pts:
            marker_quad_norm.extend([
                round(max(0.0, min(1.0, float(px) / float(max(1, sw)))), 4),
                round(max(0.0, min(1.0, float(py) / float(max(1, sh)))), 4),
            ])

        # Seçenek 1 — Aşırı eğik veya çok uzak tek-kare homografi sıçramalarını canlıda ele
        if float(marker_info.get("perspective_ratio", 1.0)) > 1.78:
            return {
                "marker_detected": True,
                "marker_id": int(marker_info["marker_id"]),
                "marker_quad_norm": marker_quad_norm,
                "product_detected": False,
                "product_quad_norm": None,
                "product_polygon_norm": None,
                "estimated_primary_cm": None,
                "estimated_secondary_cm": None,
                "ppm": None,
                "confidence": 0.3,
                "method": None,
                "status_hint": "Kart çok eğik — kamerayı kutuya daha dik tutun.",
            }

        rect_bgr, valid_mask, rect_marker, ppm = self._rectify_image_by_marker(scaled_bgr, marker_info)
        if ppm < 0.35:
            return {
                "marker_detected": True,
                "marker_id": int(marker_info["marker_id"]),
                "marker_quad_norm": marker_quad_norm,
                "product_detected": False,
                "product_quad_norm": None,
                "product_polygon_norm": None,
                "estimated_primary_cm": None,
                "estimated_secondary_cm": None,
                "ppm": round(ppm, 3),
                "confidence": 0.3,
                "method": None,
                "status_hint": "Kart çok uzak/küçük — biraz yaklaşın veya büyük ArUco (ID #0) kullanın.",
            }
        H_shifted = rect_marker.get("H_shifted")
        H_inv = rect_marker.get("H_inv")

        tap_rect_xy: Optional[Tuple[float, float]] = None
        tap_nat_xy: Optional[Tuple[float, float]] = None
        if tap_norm is not None and H_shifted is not None:
            tpx, tpy = self._map_tap_norm_to_image_px(tap_norm, sw, sh, preview_aspect=None)
            tap_nat_xy = (tpx, tpy)
            mapped = cv2.perspectiveTransform(np.array([[[tpx, tpy]]], dtype=np.float32), H_shifted).reshape(2)
            rh, rw = rect_bgr.shape[:2]
            if 0.0 <= mapped[0] < rw and 0.0 <= mapped[1] < rh:
                tap_rect_xy = (float(mapped[0]), float(mapped[1]))

        try:
            target_obj, _ = self._extract_product_contour(
                rect_bgr,
                valid_mask,
                rect_marker,
                is_side_view=is_side_view,
                ppm=ppm,
                tap_rect_xy=tap_rect_xy,
                fast_mode=True,
                marker_on_product=marker_on_product,
                natural_bgr=scaled_bgr,
                raw_marker_bbox=marker_info["bbox"],
                tap_nat_xy=tap_nat_xy,
                raw_marker_corners=marker_info["corners"],
                expected_horiz_cm=expected_horiz_cm,
            )
        except ValueError:
            return {
                "marker_detected": True,
                "marker_id": int(marker_info["marker_id"]),
                "marker_quad_norm": marker_quad_norm,
                "product_detected": False,
                "product_quad_norm": None,
                "product_polygon_norm": None,
                "estimated_primary_cm": None,
                "estimated_secondary_cm": None,
                "ppm": round(ppm, 3),
                "confidence": 0.4,
                "method": None,
                "status_hint": "ArUco bulundu ✓ — Ürünü kadraja alın veya üzerine dokunun.",
            }

        # Rektifiye görüntüdeki yeşil ürün kutusunu önizleme karesine geri yansıt ve
        # köşeleri DOĞAL kamera koordinatında [Sol-Üst, Sağ-Üst, Sağ-Alt, Sol-Alt] sırala
        # (ArUco yamuk veya ters yapıştırılsa bile ekrandaki üst/alt çizgiler kutunun gerçek üst/altına oturur).
        box_rect = np.asarray(target_obj["box_points"], dtype=np.float32).reshape(4, 2)
        if H_inv is not None:
            box_orig = cv2.perspectiveTransform(box_rect.reshape(-1, 1, 2), H_inv).reshape(-1, 2)
        else:
            box_orig = box_rect
        box_orig = self._order_corners_upright(box_orig)

        product_quad_norm: List[float] = []
        for px, py in box_orig:
            product_quad_norm.extend([
                round(max(0.0, min(1.0, float(px) / float(max(1, sw)))), 4),
                round(max(0.0, min(1.0, float(py) / float(max(1, sh)))), 4),
            ])

        product_polygon_norm: Optional[List[float]] = None
        if is_side_view:
            # Seçenek 2: Yan çekimde titreyen çokgen yerine ArUco-kilitli net dikdörtgeni çiz
            product_polygon_norm = list(product_quad_norm)
        else:
            cnt = target_obj.get("contour")
            if cnt is not None and len(cnt) >= 4:
                peri = cv2.arcLength(cnt, True)
                approx = cv2.approxPolyDP(cnt, max(2.0, 0.015 * peri), True).reshape(-1, 2).astype(np.float32)
                if 3 <= len(approx) <= 28:
                    poly_orig = (
                        cv2.perspectiveTransform(approx.reshape(-1, 1, 2), H_inv).reshape(-1, 2)
                        if H_inv is not None
                        else approx
                    )
                    product_polygon_norm = []
                    for px, py in poly_orig:
                        product_polygon_norm.extend([
                            round(max(0.0, min(1.0, float(px) / float(max(1, sw)))), 4),
                            round(max(0.0, min(1.0, float(py) / float(max(1, sh)))), 4),
                        ])

        small_marker = float(marker_info["mean_side_px"]) < 26.0
        if is_side_view:
            vert_px, horiz_px = self._split_rect_vertical_horizontal(target_obj)
            primary_cm = round((vert_px / ppm) / 10.0, 1)
            secondary_cm = round((horiz_px / ppm) / 10.0, 1)
            # Telefon canlı önizlemede 90° yatay tutulduysa ve üst çekim (W, L) kılavuzu varsa ekseni otomatik düzelt
            if expected_horiz_cm is not None:
                exp_a, exp_b = expected_horiz_cm
                if exp_a >= 1.5 and exp_b >= 1.5:
                    d_sec = min(abs(secondary_cm - exp_a) / exp_a, abs(secondary_cm - exp_b) / exp_b)
                    d_pri = min(abs(primary_cm - exp_a) / exp_a, abs(primary_cm - exp_b) / exp_b)
                    if d_pri < 0.18 and d_sec > 0.30:
                        primary_cm, secondary_cm = secondary_cm, primary_cm
            if small_marker:
                hint = f"Kart küçük ({marker_info['mean_side_px']:.0f} px) — yaklaşın veya büyük ArUco (ID #0) kullanın"
            else:
                hint = f"Hazır ✓ Yükseklik ≈ {primary_cm:.1f} cm (Yatay {secondary_cm:.1f} cm)"
        else:
            primary_cm = round((target_obj["short_px"] / ppm) / 10.0, 1)
            secondary_cm = round((target_obj["long_px"] / ppm) / 10.0, 1)
            if small_marker:
                hint = f"Kart küçük ({marker_info['mean_side_px']:.0f} px) — yaklaşın veya büyük ArUco (ID #0) kullanın"
            else:
                hint = f"Hazır ✓ {primary_cm:.1f} × {secondary_cm:.1f} cm"

        conf = min(0.98, max(0.35, float(target_obj.get("fill_ratio", 0.6)) * 0.95))
        if small_marker:
            conf = min(conf, 0.45)
        top_cands_dbg = ", ".join(
            f"{c['method']}:{c['score']:.2f}" for c in target_obj.get("top_candidates", [])[:4]
        )
        logger.info(
            "Canlı tespit [%s | ID=#%d (%.0fmm) | on_prod=%s]: %.1fx%.1f cm | secilen=%s (fill=%.2f, ppm=%.2f) | adaylar=[%s]",
            "YAN" if is_side_view else "UST",
            int(marker_info["marker_id"]),
            float(marker_info.get("marker_size_mm", self.marker_size_mm)),
            marker_on_product,
            primary_cm,
            secondary_cm,
            target_obj["method"],
            target_obj["fill_ratio"],
            ppm,
            top_cands_dbg,
        )
        return {
            "marker_detected": True,
            "marker_id": int(marker_info["marker_id"]),
            "marker_quad_norm": marker_quad_norm,
            "product_detected": True,
            "product_quad_norm": product_quad_norm,
            "product_polygon_norm": product_polygon_norm,
            "estimated_primary_cm": primary_cm,
            "estimated_secondary_cm": secondary_cm,
            "ppm": round(ppm, 3),
            "confidence": round(conf, 2),
            "method": target_obj["method"],
            "status_hint": hint,
        }

    def analyze_top_view(
        self,
        top_image_bgr: np.ndarray,
        tap_norm: Optional[Tuple[float, float]] = None,
        preview_aspect: Optional[float] = None,
        marker_on_product: bool = False,
    ) -> Dict[str, Any]:
        """
        Aşama 1 (Kuşbakışı / Üst Görsel):
        - ArUco DICT_5X5_50 marker tespiti + homografi rektifikasyonu.
        - Genişlik (Width) ve Uzunluk (Length) hesabı (cm).
        - 1D EAN-13 barkod okuma.
        """
        detected_barcode = BarcodeAndQRService.decode_ean13_from_image(top_image_bgr)
        view = self._analyze_single_view(
            top_image_bgr,
            "Üst görsel",
            tap_norm=tap_norm,
            preview_aspect=preview_aspect,
            marker_on_product=marker_on_product,
        )

        if not detected_barcode:
            detected_barcode = BarcodeAndQRService.decode_ean13_from_image(view["rectified_bgr"])

        ppm = view["ppm"]
        target = view["target_obj"]
        width_cm = round((target["short_px"] / ppm) / 10.0, 2)
        length_cm = round((target["long_px"] / ppm) / 10.0, 2)
        rh, rw = view["rectified_bgr"].shape[:2]

        preview_b64 = self._render_debug_preview_base64(
            view["rectified_bgr"],
            view["marker_info"],
            target,
            f"UST: {width_cm:.1f} x {length_cm:.1f} cm [{target['method']}]",
        )
        clean_b64 = self._render_clean_rectified_base64(view["rectified_bgr"], view["marker_info"])

        return {
            "width_cm": width_cm,
            "length_cm": length_cm,
            "ppm_horizontal": round(ppm, 4),
            "aruco_marker_id": view["marker_info"]["marker_id"],
            "marker_detected": True,
            "detected_barcode": detected_barcode,
            "warnings": view["warnings"],
            "perspective_ratio": view["marker_info"]["perspective_ratio"],
            "method": target["method"],
            "fill_ratio": round(target["fill_ratio"], 3),
            "bgr_mad": target["bgr_mad"],
            "is_real_world": target.get("is_real_world", False),
            "preview_base64": preview_b64,
            "rectified_base64": clean_b64,
            "rectified_width_px": rw,
            "rectified_height_px": rh,
            "box_norm": self._bbox_to_norm(target, view["rectified_bgr"]),
            "_view": view,
        }

    def analyze_side_view(
        self,
        side_image_bgr: np.ndarray,
        tap_norm: Optional[Tuple[float, float]] = None,
        preview_aspect: Optional[float] = None,
        marker_on_product: bool = False,
        expected_horiz_cm: Optional[Tuple[float, float]] = None,
    ) -> Dict[str, Any]:
        """
        Aşama 2 (Profil / Yan Görsel):
        - ArUco DICT_5X5_50 marker tespiti + homografi rektifikasyonu.
        - Dikey yükseklik (Height) ve yatay çapraz-doğrulama uzunluğu hesabı (cm).
        """
        view = self._analyze_single_view(
            side_image_bgr,
            "Yan görsel",
            is_side_view=True,
            tap_norm=tap_norm,
            preview_aspect=preview_aspect,
            marker_on_product=marker_on_product,
            expected_horiz_cm=expected_horiz_cm,
        )
        ppm = view["ppm"]
        target = view["target_obj"]
        vert_px, horiz_px = self._split_rect_vertical_horizontal(target)

        height_cm = round((vert_px / ppm) / 10.0, 2)
        side_horiz_cm = round((horiz_px / ppm) / 10.0, 2)
        rh, rw = view["rectified_bgr"].shape[:2]

        preview_b64 = self._render_debug_preview_base64(
            view["rectified_bgr"],
            view["marker_info"],
            target,
            f"YAN: H={height_cm:.1f} cm, Yatay={side_horiz_cm:.1f} cm [{target['method']}]",
        )
        clean_b64 = self._render_clean_rectified_base64(view["rectified_bgr"], view["marker_info"])

        return {
            "height_cm": height_cm,
            "side_horizontal_cm": side_horiz_cm,
            "ppm_vertical": round(ppm, 4),
            "aruco_marker_id": view["marker_info"]["marker_id"],
            "marker_detected": True,
            "warnings": view["warnings"],
            "perspective_ratio": view["marker_info"]["perspective_ratio"],
            "method": target["method"],
            "fill_ratio": round(target["fill_ratio"], 3),
            "bgr_mad": target["bgr_mad"],
            "is_real_world": target.get("is_real_world", False),
            "preview_base64": preview_b64,
            "rectified_base64": clean_b64,
            "rectified_width_px": rw,
            "rectified_height_px": rh,
            "box_norm": self._bbox_to_norm(target, view["rectified_bgr"]),
            "_view": view,
        }

    def measure_dual_angle(
        self,
        top_image_bgr: np.ndarray,
        side_image_bgr: np.ndarray,
        top_tap_norm: Optional[Tuple[float, float]] = None,
        top_preview_aspect: Optional[float] = None,
        side_tap_norm: Optional[Tuple[float, float]] = None,
        side_preview_aspect: Optional[float] = None,
        top_marker_on_product: bool = False,
        side_marker_on_product: bool = False,
    ) -> Dict[str, Any]:
        """
        Üst (Kuşbakışı) ve Yan (Profil) görselleri homografi + ArUco referansıyla
        birleştirir; gerçek fotoğraflarda üst-yan çoklu aday çapraz doğrulamasıyla
        tutarlı ürün çiftini seçer. Ekranda dokunulan ürün noktası veya 'Marker Kutu Üstünde'
        modu varsa buna göre deliksiz segmentasyon yapar.
        """
        top_res = self.analyze_top_view(
            top_image_bgr,
            tap_norm=top_tap_norm,
            preview_aspect=top_preview_aspect,
            marker_on_product=top_marker_on_product,
        )
        # Üst çekimden çıkan (W, L) değerlerini yan çekim segmentasyonuna kılavuz (prior) olarak aktar
        top_prior = (
            (float(top_res["width_cm"]), float(top_res["length_cm"]))
            if top_res.get("width_cm", 0) >= 1.5 and top_res.get("length_cm", 0) >= 1.5
            else None
        )
        side_res = self.analyze_side_view(
            side_image_bgr,
            tap_norm=side_tap_norm,
            preview_aspect=side_preview_aspect,
            marker_on_product=side_marker_on_product,
            expected_horiz_cm=top_prior,
        )

        top_view = top_res["_view"]
        side_view = side_res["_view"]
        ppm_top = float(top_view["ppm"])
        ppm_side = float(side_view["ppm"])

        chosen_top = top_view["target_obj"]
        chosen_side = side_view["target_obj"]

        # Gerçek dünya çekimlerinde üst-yan adaylarını fiziksel yatay uzunluk tutarlılığıyla çapraz eşleştir
        if top_res["is_real_world"] or side_res["is_real_world"]:
            top_cands = top_view.get("candidates", [chosen_top])
            side_cands = side_view.get("candidates", [chosen_side])
            best_pair_score = -1.0
            for tc in top_cands:
                tw_cm = (tc["short_px"] / ppm_top) / 10.0
                tl_cm = (tc["long_px"] / ppm_top) / 10.0
                if tw_cm < MIN_VALID_DIM_CM or tl_cm > MAX_VALID_DIM_CM:
                    continue
                for sc in side_cands:
                    sv_px, sh_px = self._split_rect_vertical_horizontal(sc)
                    sh_cm = (sv_px / ppm_side) / 10.0
                    s_horiz_cm = (sh_px / ppm_side) / 10.0
                    if sh_cm < MIN_VALID_DIM_CM or sh_cm > MAX_VALID_DIM_CM:
                        continue
                    rel_diff = min(
                        abs(s_horiz_cm - tl_cm) / max(tl_cm, 1e-6),
                        abs(s_horiz_cm - tw_cm) / max(tw_cm, 1e-6),
                    )
                    consistency_bonus = 1.0 / (1.0 + 6.0 * rel_diff)
                    pair_score = (tc["score"] * sc["score"]) * (0.10 + 0.90 * consistency_bonus)
                    # İki beyaz ArUco kartının kendi arasında %100 eşleşip kutuyu ezmesini engelle
                    if tc.get("is_card_only") or sc.get("is_card_only"):
                        pair_score *= 0.02
                    if pair_score > best_pair_score:
                        best_pair_score = pair_score
                        chosen_top = tc
                        chosen_side = sc

        # Etiket barkodu/QR bilgisini hem üst hem yan görselden (ham + rektifiye) tara
        detected_barcode = top_res.get("detected_barcode")
        detected_label_code: Optional[str] = None
        detected_product_name: Optional[str] = None

        if not detected_barcode:
            detected_barcode = (
                BarcodeAndQRService.decode_ean13_from_image(side_image_bgr)
                or BarcodeAndQRService.decode_ean13_from_image(side_view["rectified_bgr"])
            )

        for probe_img in (top_image_bgr, top_view["rectified_bgr"], side_image_bgr, side_view["rectified_bgr"]):
            qr_raw = BarcodeAndQRService.decode_qr_from_image(probe_img)
            if qr_raw and not qr_raw.upper().startswith("BOX-"):
                l_code, l_name = BarcodeAndQRService.extract_label_info(qr_raw)
                if l_code and not detected_label_code:
                    detected_label_code = l_code
                if l_name and not detected_product_name:
                    detected_product_name = l_name
                if detected_label_code:
                    break

        if not detected_label_code and detected_barcode:
            detected_label_code = detected_barcode

        width = round((chosen_top["short_px"] / ppm_top) / 10.0, 2)
        length = round((chosen_top["long_px"] / ppm_top) / 10.0, 2)
        sv_px, sh_px = self._split_rect_vertical_horizontal(chosen_side)
        height = round((sv_px / ppm_side) / 10.0, 2)
        side_horiz = round((sh_px / ppm_side) / 10.0, 2)

        top_preview = self._render_debug_preview_base64(
            top_view["rectified_bgr"],
            top_view["marker_info"],
            chosen_top,
            f"UST: {width:.1f} x {length:.1f} cm [{chosen_top['method']}]",
        )
        side_preview = self._render_debug_preview_base64(
            side_view["rectified_bgr"],
            side_view["marker_info"],
            chosen_side,
            f"YAN: H={height:.1f} cm, Yatay={side_horiz:.1f} cm [{chosen_side['method']}]",
        )
        top_box_norm = self._bbox_to_norm(chosen_top, top_view["rectified_bgr"])
        side_box_norm = self._bbox_to_norm(chosen_side, side_view["rectified_bgr"])
        top_quad_norm = self._quad_to_norm(chosen_top, top_view["rectified_bgr"])
        side_quad_norm = self._quad_to_norm(chosen_side, side_view["rectified_bgr"])

        top_alt_quads_norm = [top_quad_norm]
        for cand in top_view.get("candidates", []):
            if cand is chosen_top:
                continue
            q = self._quad_to_norm(cand, top_view["rectified_bgr"])
            if q not in top_alt_quads_norm:
                top_alt_quads_norm.append(q)
            if len(top_alt_quads_norm) >= 4:
                break

        side_alt_quads_norm = [side_quad_norm]
        for cand in side_view.get("candidates", []):
            if cand is chosen_side:
                continue
            q = self._quad_to_norm(cand, side_view["rectified_bgr"])
            if q not in side_alt_quads_norm:
                side_alt_quads_norm.append(q)
            if len(side_alt_quads_norm) >= 4:
                break

        for dim_name, dim_val in (("Genişlik", width), ("Uzunluk", length), ("Yükseklik", height)):
            if dim_val < MIN_VALID_DIM_CM or dim_val > MAX_VALID_DIM_CM:
                logger.warning(
                    "Ölçüm sınır dışı reddedildi: %s=%.2f cm (W=%.2f, L=%.2f, H=%.2f, top=%s, side=%s)",
                    dim_name, dim_val, width, length, height, chosen_top["method"], chosen_side["method"],
                )
                raise ValueError(
                    f"Ölçülen {dim_name} ({dim_val} cm) makul sınırlar ({MIN_VALID_DIM_CM}-{MAX_VALID_DIM_CM} cm) "
                    "dışında! Lütfen zemin kontrastını, marker boyutunu ve kadrajı kontrol ediniz."
                )

        warnings: List[str] = []
        warnings.extend(top_res["warnings"])
        warnings.extend(side_res["warnings"])

        diff_len = abs(side_horiz - length) / max(length, 1e-6)
        diff_wid = abs(side_horiz - width) / max(width, 1e-6)
        min_rel_diff = min(diff_len, diff_wid)
        if min_rel_diff > LENGTH_CROSS_CHECK_WARN_RATIO:
            warnings.append(
                f"Üst ve yan görüntüdeki yatay uzunluk farkı %{min_rel_diff * 100:.1f} (> %3). "
                "Marker ile ürünün aynı düzlemde/derinlikte olduğundan emin olunuz."
            )

        confidence = 1.0
        if min_rel_diff > LENGTH_CROSS_CHECK_WARN_RATIO:
            confidence -= min(0.35, min_rel_diff)
        max_persp = max(top_res["perspective_ratio"], side_res["perspective_ratio"])
        if max_persp > 1.25:
            confidence -= min(0.20, (max_persp - 1.25) * 0.4)
        confidence -= 0.05 * len(warnings)
        confidence = round(max(0.1, min(1.0, confidence)), 2)

        volume_cm3 = round(width * length * height, 2)

        logger.info(
            "Ölçüm tamamlandı: W=%.2f L=%.2f H=%.2f cm (V=%.1f cm3) | conf=%.2f | "
            "top=%s(ppm=%.2f,mad=%.1f,fill=%.2f) | side=%s(ppm=%.2f,mad=%.1f,fill=%.2f,horiz=%.2f) | warnings=%d",
            width,
            length,
            height,
            volume_cm3,
            confidence,
            chosen_top["method"],
            top_res["ppm_horizontal"],
            chosen_top["bgr_mad"],
            chosen_top["fill_ratio"],
            chosen_side["method"],
            side_res["ppm_vertical"],
            chosen_side["bgr_mad"],
            chosen_side["fill_ratio"],
            side_horiz,
            len(warnings),
        )

        top_marker_mm = float(top_view["marker_info"].get("marker_size_mm", self.marker_size_mm))
        side_marker_mm = float(side_view["marker_info"].get("marker_size_mm", self.marker_size_mm))

        return {
            "width": width,
            "length": length,
            "height": height,
            "volume_cm3": volume_cm3,
            "detected_barcode": detected_barcode,
            "detected_label_code": detected_label_code,
            "detected_product_name": detected_product_name,
            "marker_detected": True,
            "marker_id": top_res["aruco_marker_id"],
            "aruco_marker_id": top_res["aruco_marker_id"],
            "marker_size_mm": top_marker_mm,
            "ppm_top": top_res["ppm_horizontal"],
            "ppm_side": side_res["ppm_vertical"],
            "confidence": confidence,
            "warnings": warnings,
            "top_preview_base64": top_preview,
            "side_preview_base64": side_preview,
            "top_rectified_base64": top_res["rectified_base64"],
            "side_rectified_base64": side_res["rectified_base64"],
            "top_rectified_width_px": top_res["rectified_width_px"],
            "top_rectified_height_px": top_res["rectified_height_px"],
            "side_rectified_width_px": side_res["rectified_width_px"],
            "side_rectified_height_px": side_res["rectified_height_px"],
            "top_box_norm": top_box_norm,
            "side_box_norm": side_box_norm,
            "top_quad_norm": top_quad_norm,
            "side_quad_norm": side_quad_norm,
            "top_alt_quads_norm": top_alt_quads_norm,
            "side_alt_quads_norm": side_alt_quads_norm,
            "calibration_metrics": {
                "reference_type": f"ARUCO_DICT_5X5_50 (Ust:{top_marker_mm:.0f}mm / Yan:{side_marker_mm:.0f}mm)",
                "marker_size_mm": top_marker_mm,
                "top_marker_size_mm": top_marker_mm,
                "side_marker_size_mm": side_marker_mm,
                "top_marker_id": int(top_view["marker_info"]["marker_id"]),
                "side_marker_id": int(side_view["marker_info"]["marker_id"]),
                "ppm_top_mm": top_res["ppm_horizontal"],
                "ppm_side_mm": side_res["ppm_vertical"],
                "side_horizontal_cm": side_horiz,
                "cross_check_diff_pct": round(min_rel_diff * 100.0, 2),
                "top_segmentation_method": chosen_top["method"],
                "side_segmentation_method": chosen_side["method"],
                "coplanarity_rule": "Ust cekimde marker urunun ust yuzeyiyle ayni duzlemde olmalidir.",
            },
        }
