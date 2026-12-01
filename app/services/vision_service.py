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

logger = logging.getLogger("smart_warehouse_backend.vision")

ARUCO_MARKER_SIZE_MM: float = float(os.getenv("ARUCO_MARKER_SIZE_MM", "50.0"))
ARUCO_MARKER_SIZE_CM: float = ARUCO_MARKER_SIZE_MM / 10.0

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
    ):
        env_mm = float(os.getenv("ARUCO_MARKER_SIZE_MM", str(ARUCO_MARKER_SIZE_MM)))
        self.marker_size_mm = float(marker_size_mm if marker_size_mm is not None else env_mm)
        self.expected_marker_id = expected_marker_id
        self.allow_unverified_fallback = allow_unverified_fallback
        self.max_edge_px = max_edge_px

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

        if hasattr(cv2.aruco, "ArucoDetector"):
            detector = cv2.aruco.ArucoDetector(aruco_dict, params)
            corners, ids, _ = detector.detectMarkers(image_bgr)
        else:
            corners, ids, _ = cv2.aruco.detectMarkers(image_bgr, aruco_dict, parameters=params)

        detections = self._extract_ids_and_corners(corners, ids)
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

        return {
            "marker_id": chosen_id,
            "corners": pts,
            "bbox": (x_min, y_min, x_max - x_min + 1, y_max - y_min + 1),
            "mean_side_px": mean_side_px,
            "vert_side_px": vert_px,
            "ppm_mean": mean_side_px / self.marker_size_mm,
            "ppm_vertical": vert_px / self.marker_size_mm,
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

        ppm_rect = target_side / self.marker_size_mm
        rect_marker_info = {
            **marker_info,
            "corners": rect_pts,
            "bbox": (rx0, ry0, rx1 - rx0 + 1, ry1 - ry0 + 1),
            "mean_side_px": target_side,
            "vert_side_px": target_side,
            "ppm_mean": ppm_rect,
            "ppm_vertical": ppm_rect,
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
        # Kağıt makul boyutta olmalı (kadrajın %45'inden büyükse sızma riski -> iptal)
        if paper_area <= marker_box_area * 1.35 or paper_area > valid_area * 0.45:
            return excluded, False

        # Biraz genişleterek kağıt kenar halelerini temizle
        dil_k = max(5, int(round(min(img_h, img_w) * 0.006)) | 1)
        filled_paper = cv2.dilate(
            filled_paper, cv2.getStructuringElement(cv2.MORPH_RECT, (dil_k, dil_k)), iterations=1
        )
        excluded = cv2.bitwise_or(excluded, filled_paper)
        return excluded, True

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

    @classmethod
    def _extract_product_contour(
        cls,
        image_bgr: np.ndarray,
        valid_mask: np.ndarray,
        marker_info: Dict[str, Any],
        is_side_view: bool = False,
    ) -> Tuple[Dict[str, Any], List[str]]:
        """
        Rektifiye görüntüde marker (+ varsa A4 kağıdı) bölgesini maskeler, ortamın
        düz/sentetik mi yoksa gerçek kamera çekimi mi olduğunu kenar MAD/p90 değeriyle belirler
        ve çok yöntemli segmentasyon (renk mesafesi + Otsu + Canny + GrabCut) ile en
        güvenilir ürün konturunu seçer.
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
        max_area = valid_area * (0.82 if is_real_world else 0.92)
        close_k = max(5, int(round(min(img_h, img_w) * 0.008)) | 1)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (close_k, close_k))

        masks: List[Tuple[str, np.ndarray]] = []

        # Yöntem 1: Uyarlamalı renk mesafesi (sentetik beyaz zeminde 18, gerçek zeminde MAD ölçekli)
        color_thresh = max(18.0, 2.8 * bgr_mad)
        diff = np.linalg.norm(work_bgr.astype(np.float32) - bg_bgr.astype(np.float32), axis=2)
        color_mask = (diff > color_thresh).astype(np.uint8) * 255
        color_mask[valid_mask == 0] = 0
        color_mask[excluded_mask > 0] = 0
        color_mask = cv2.morphologyEx(color_mask, cv2.MORPH_CLOSE, kernel, iterations=2)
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
        masks.append(("otsu", otsu_mask))

        # Yöntem 3: Kenar tabanlı (Canny + morfolojik kapama)
        edges = cv2.Canny(filtered, 35 if is_real_world else 30, 115 if is_real_world else 110)
        edges[valid_mask == 0] = 0
        edges[excluded_mask > 0] = 0
        edge_mask = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel, iterations=3)
        masks.append(("canny", edge_mask))

        # Yöntem 4 & 5: Gerçek dünya fotoğrafıysa GrabCut (dış kenar + marker arka plan ön bilgisiyle)
        if is_real_world:
            gc_wide = cls._run_grabcut_mask(work_bgr, valid_mask, excluded_mask, border_margin_ratio=0.04)
            if gc_wide is not None:
                masks.append(("grabcut", gc_wide))
            gc_tight = cls._run_grabcut_mask(work_bgr, valid_mask, excluded_mask, border_margin_ratio=0.09)
            if gc_tight is not None:
                masks.append(("grabcut_tight", gc_tight))

        # Kenar gradyan haritası (gerçek fotoğraflarda keskin kutu kenarlarını gölgelerden ayırmak için)
        grad_norm: Optional[np.ndarray] = None
        if is_real_world:
            gx = cv2.Sobel(filtered, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(filtered, cv2.CV_32F, 0, 1, ksize=3)
            gmag = cv2.magnitude(gx, gy)
            p95 = float(np.percentile(gmag[valid_mask > 0], 95)) if np.any(valid_mask > 0) else 1.0
            grad_norm = np.clip(gmag / max(10.0, p95), 0.0, 1.0)

        border_tol = max(6, int(round(min(valid_w, valid_h) * 0.015)))
        center_x = valid_bbox[0] + valid_w / 2.0
        center_y = valid_bbox[1] + valid_h / 2.0
        max_center_dist = max(1.0, math.hypot(valid_w / 2.0, valid_h / 2.0))

        best_candidate: Optional[Dict[str, Any]] = None
        best_score = -1.0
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
                if fill_ratio < (0.40 if is_real_world else 0.35):
                    continue

                hull = cv2.convexHull(cnt)
                hull_area = float(cv2.contourArea(hull))
                solidity = area / max(1.0, hull_area)
                if is_real_world and solidity < 0.52:
                    continue

                long_side = float(max(rw, rh))
                short_side = float(min(rw, rh))
                xb, yb, wb, hb = cv2.boundingRect(cnt)
                border_touches = cls._count_border_touches(cnt, valid_bbox, border_tol)

                if not is_real_world:
                    # Düz/sentetik zemin: kesin ve geriye dönük tam uyumlu puanlama
                    border_factor = 1.0 if border_touches == 0 else (0.55 if border_touches == 1 else 0.15)
                    score = rect_area * (0.7 + 0.3 * min(1.0, fill_ratio)) * border_factor
                    if method_name == "color_diff":
                        score *= 1.05
                else:
                    # Gerçek kamera fotoğrafı: masa/duvar/gölge yerine merkezdeki keskin dikdörtgen kutuyu seç
                    if border_touches == 0:
                        border_factor = 1.0
                    elif border_touches == 1:
                        border_factor = 0.35
                    else:
                        border_factor = 0.05

                    # Kadrajın neredeyse tamamını boydan boya kaplayan şerit/masa konturlarını cezalandır
                    if wb > valid_w * 0.85 or hb > valid_h * 0.85:
                        border_factor *= 0.20

                    area_ratio = rect_area / valid_area
                    size_factor = math.sqrt(max(1e-5, area_ratio))
                    if area_ratio > 0.65:
                        size_factor *= 0.35

                    shape_factor = (min(1.0, fill_ratio) ** 1.25) * (min(1.0, solidity) ** 1.25)
                    dist_norm = math.hypot(rcx - center_x, rcy - center_y) / max_center_dist
                    centrality = max(0.0, 1.0 - dist_norm)
                    edge_str = cls._contour_edge_strength(cnt, grad_norm) if grad_norm is not None else 0.5

                    method_bonus = {
                        "grabcut": 1.40,
                        "grabcut_tight": 1.30,
                        "canny": 1.05,
                        "color_diff": 0.95,
                        "otsu": 0.90,
                    }.get(method_name, 1.0)

                    score = (
                        size_factor
                        * shape_factor
                        * (0.50 + 0.50 * edge_str)
                        * (0.70 + 0.30 * centrality)
                        * border_factor
                        * method_bonus
                    )

                if score > best_score:
                    best_score = score
                    best_candidate = {
                        "contour": cnt,
                        "rect": rect,
                        "box_points": cv2.boxPoints(rect).astype(np.float32),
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
                    }

        if oversized_seen and best_candidate is None:
            raise ValueError(
                "Ürün konturu kadrajın %92'sinden büyük görünüyor veya arka plan ile ayrışamıyor. "
                "Lütfen ürünü kadraja sığdırın ve mat/zıt renkli bir zemin kullanın."
            )

        if best_candidate is None:
            raise ValueError(
                "5x5 cm ArUco Marker bulundu ancak ölçülecek ürün/koli konturu tespit edilemedi. "
                "Arka plan ile ürün arasındaki kontrast düşükse koyu/mat bir zemin kullanın."
            )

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
    def _split_rect_vertical_horizontal(target: Dict[str, Any]) -> Tuple[float, float]:
        """
        Yan profil çekiminde döndürülmüş dikdörtgenin 2 komşu kenar vektöründen
        dikey eksene en yakın olanı (yükseklik) ve yatay eksene en yakın olanı ayırır.
        Küp (30x30) veya hafif eğik kutularda dahi yükseklik/genişlik karışmasını önler.
        """
        box = target.get("box_points")
        if box is not None and len(box) == 4:
            v1 = box[1] - box[0]
            v2 = box[2] - box[1]
            l1 = float(np.linalg.norm(v1))
            l2 = float(np.linalg.norm(v2))
            if l1 > 1.0 and l2 > 1.0:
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

    def _analyze_single_view(
        self, image_bgr: np.ndarray, view_label: str, is_side_view: bool = False
    ) -> Dict[str, Any]:
        warnings: List[str] = []
        scaled_bgr, _ = self._resize_for_processing(image_bgr, self.max_edge_px)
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
        target_obj, contour_warnings = self._extract_product_contour(
            rect_bgr, valid_mask, rect_marker, is_side_view=is_side_view
        )
        warnings.extend(f"{view_label}: {w}" for w in contour_warnings)

        return {
            "marker_info": rect_marker,
            "target_obj": target_obj,
            "ppm": ppm,
            "warnings": warnings,
            "rectified_bgr": rect_bgr,
        }

    def analyze_top_view(self, top_image_bgr: np.ndarray) -> Dict[str, Any]:
        """
        Aşama 1 (Kuşbakışı / Üst Görsel):
        - ArUco DICT_5X5_50 marker tespiti + homografi rektifikasyonu.
        - Genişlik (Width) ve Uzunluk (Length) hesabı (cm).
        - 1D EAN-13 barkod okuma.
        """
        detected_barcode = BarcodeAndQRService.decode_ean13_from_image(top_image_bgr)
        view = self._analyze_single_view(top_image_bgr, "Üst görsel")

        if not detected_barcode:
            detected_barcode = BarcodeAndQRService.decode_ean13_from_image(view["rectified_bgr"])

        ppm = view["ppm"]
        target = view["target_obj"]
        width_cm = round((target["short_px"] / ppm) / 10.0, 2)
        length_cm = round((target["long_px"] / ppm) / 10.0, 2)

        preview_b64 = self._render_debug_preview_base64(
            view["rectified_bgr"],
            view["marker_info"],
            target,
            f"UST: {width_cm:.1f} x {length_cm:.1f} cm [{target['method']}]",
        )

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
            "preview_base64": preview_b64,
        }

    def analyze_side_view(self, side_image_bgr: np.ndarray) -> Dict[str, Any]:
        """
        Aşama 2 (Profil / Yan Görsel):
        - ArUco DICT_5X5_50 marker tespiti + homografi rektifikasyonu.
        - Dikey yükseklik (Height) ve yatay çapraz-doğrulama uzunluğu hesabı (cm).
        """
        view = self._analyze_single_view(side_image_bgr, "Yan görsel", is_side_view=True)
        ppm = view["ppm"]
        target = view["target_obj"]
        vert_px, horiz_px = self._split_rect_vertical_horizontal(target)

        height_cm = round((vert_px / ppm) / 10.0, 2)
        side_horiz_cm = round((horiz_px / ppm) / 10.0, 2)

        preview_b64 = self._render_debug_preview_base64(
            view["rectified_bgr"],
            view["marker_info"],
            target,
            f"YAN: H={height_cm:.1f} cm, Yatay={side_horiz_cm:.1f} cm [{target['method']}]",
        )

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
            "preview_base64": preview_b64,
        }

    def measure_dual_angle(
        self, top_image_bgr: np.ndarray, side_image_bgr: np.ndarray
    ) -> Dict[str, Any]:
        """
        Üst (Kuşbakışı) ve Yan (Profil) görselleri homografi + ArUco referansıyla
        birleştirir, makul sınırları ve üst-yan tutarlılığını doğrular.
        """
        top_res = self.analyze_top_view(top_image_bgr)
        side_res = self.analyze_side_view(side_image_bgr)

        width = top_res["width_cm"]
        length = top_res["length_cm"]
        height = side_res["height_cm"]

        for dim_name, dim_val in (("Genişlik", width), ("Uzunluk", length), ("Yükseklik", height)):
            if dim_val < MIN_VALID_DIM_CM or dim_val > MAX_VALID_DIM_CM:
                logger.warning(
                    "Ölçüm sınır dışı reddedildi: %s=%.2f cm (W=%.2f, L=%.2f, H=%.2f, top=%s, side=%s)",
                    dim_name, dim_val, width, length, height, top_res["method"], side_res["method"],
                )
                raise ValueError(
                    f"Ölçülen {dim_name} ({dim_val} cm) makul sınırlar ({MIN_VALID_DIM_CM}-{MAX_VALID_DIM_CM} cm) "
                    "dışında! Lütfen zemin kontrastını, marker boyutunu ve kadrajı kontrol ediniz."
                )

        warnings: List[str] = []
        warnings.extend(top_res["warnings"])
        warnings.extend(side_res["warnings"])

        side_horiz = side_res["side_horizontal_cm"]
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
            top_res["method"],
            top_res["ppm_horizontal"],
            top_res["bgr_mad"],
            top_res["fill_ratio"],
            side_res["method"],
            side_res["ppm_vertical"],
            side_res["bgr_mad"],
            side_res["fill_ratio"],
            side_horiz,
            len(warnings),
        )

        return {
            "width": width,
            "length": length,
            "height": height,
            "volume_cm3": volume_cm3,
            "detected_barcode": top_res["detected_barcode"],
            "marker_detected": True,
            "marker_id": top_res["aruco_marker_id"],
            "aruco_marker_id": top_res["aruco_marker_id"],
            "marker_size_mm": self.marker_size_mm,
            "ppm_top": top_res["ppm_horizontal"],
            "ppm_side": side_res["ppm_vertical"],
            "confidence": confidence,
            "warnings": warnings,
            "top_preview_base64": top_res["preview_base64"],
            "side_preview_base64": side_res["preview_base64"],
            "calibration_metrics": {
                "reference_type": f"ARUCO_DICT_5X5_50 ({self.marker_size_mm:.1f} x {self.marker_size_mm:.1f} mm)",
                "marker_size_mm": self.marker_size_mm,
                "ppm_top_mm": top_res["ppm_horizontal"],
                "ppm_side_mm": side_res["ppm_vertical"],
                "side_horizontal_cm": side_horiz,
                "cross_check_diff_pct": round(min_rel_diff * 100.0, 2),
                "top_segmentation_method": top_res["method"],
                "side_segmentation_method": side_res["method"],
                "coplanarity_rule": "Ust cekimde marker urunun ust yuzeyiyle ayni duzlemde olmalidir.",
            },
        }
