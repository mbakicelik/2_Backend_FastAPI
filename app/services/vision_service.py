"""
Çift Açılı Görüntü İşleme ve Boyut Ölçüm Motoru (5x5 cm ArUco Marker).

Düzeltmeler:
- P0-1: OpenCV 4.x ve 5.x uyumlu `ids` (reshape(-1)) ve `corners` (reshape(-1, 2)) okuma.
- P0-2: Konfigüre edilebilir `marker_size_mm` (ENV: ARUCO_MARKER_SIZE_MM) ve yanıtta bildirimi.
- P0-3: Marker bulunamazsa sessiz yedek akış yerine açıklayıcı ValueError (HTTP 422);
        yalnızca DICT_5X5_50 sözlüğü ve beklenen marker ID seçimi; güven skoru (confidence),
        uyarı listesi (warnings), makul boyut sınırı (1..300 cm), beyaz/düşük kontrastlı
        zeminler için çok yöntemli kontur çıkarımı (Lab renk mesafesi + Otsu + Canny),
        üst ve yan görüntü yatay uzunluk çapraz doğrulaması.
- P0-4: Marker köşelerinden homografi (getPerspectiveTransform + warpPerspective) ile
        görüntüyü marker düzlemine rektifiye etme; koplanarite (üst yüzey düzlemi) kuralı.
- P1-3: Uzun kenarı 2000 px'e ölçekleme ve görüntü alanına göre göreli eşikler.
"""
from __future__ import annotations

import logging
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

        # Beklenen marker ID varsa onu seç; yoksa en büyük alanlı olanı seç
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

        top_px = float(np.linalg.norm(pts[1] - pts[0])) + 1.0
        right_px = float(np.linalg.norm(pts[2] - pts[1])) + 1.0
        bottom_px = float(np.linalg.norm(pts[3] - pts[2])) + 1.0
        left_px = float(np.linalg.norm(pts[0] - pts[3])) + 1.0

        horiz_px = (top_px + bottom_px) / 2.0
        vert_px = (left_px + right_px) / 2.0
        mean_side_px = (horiz_px + vert_px) / 2.0

        # Perspektif eğim / bozulma göstergesi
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
    def _estimate_border_background_bgr(image_bgr: np.ndarray) -> np.ndarray:
        """
        P0-3: Yalnızca 8 köşe pikseline değil, görüntünün 4 kenar şeridine
        (%2 genişlik) bakarak medyan arka plan rengini (BGR) tahmin eder.
        """
        h, w = image_bgr.shape[:2]
        strip_y = max(4, int(h * 0.02))
        strip_x = max(4, int(w * 0.02))
        samples = np.concatenate(
            [
                image_bgr[:strip_y, :, :].reshape(-1, 3),
                image_bgr[-strip_y:, :, :].reshape(-1, 3),
                image_bgr[:, :strip_x, :].reshape(-1, 3),
                image_bgr[:, -strip_x:, :].reshape(-1, 3),
            ],
            axis=0,
        )
        return np.median(samples, axis=0).astype(np.uint8)

    def _rectify_image_by_marker(
        self, image_bgr: np.ndarray, marker_info: Dict[str, Any]
    ) -> Tuple[np.ndarray, Dict[str, Any], float]:
        """
        P0-4: Marker'ın 4 köşesinden homografi hesaplayarak görüntüyü marker
        düzlemine rektifiye eder (perspektif eğimi ve düzlem içi döndürmeyi düzeltir).
        Rektifiye görüntüde hem X hem Y ekseninde PPM tam olarak eşittir.
        """
        pts = marker_info["corners"].astype(np.float32)  # TL, TR, BR, BL
        h, w = image_bgr.shape[:2]

        # OpenCV ArUco köşe mesafesi kenar merkezleri arasıdır; +1 piksel tam siyah dış kenar
        raw_side = float(marker_info["mean_side_px"])
        target_side = max(80.0, raw_side)

        # İlk homografi: marker köşelerini [0, target_side-1] karesine haritala
        # (köşe-köşe mesafesi target_side - 1.0 olduğu için +1.0 ile tam target_side px olur)
        s = target_side - 1.0
        dst_marker = np.array([[0.0, 0.0], [s, 0.0], [s, s], [0.0, s]], dtype=np.float32)
        H = cv2.getPerspectiveTransform(pts, dst_marker)

        # Görüntü köşelerini dönüştürüp çıktı kanvasını hesapla
        img_corners = np.array(
            [[[0.0, 0.0]], [[w - 1.0, 0.0]], [[w - 1.0, h - 1.0]], [[0.0, h - 1.0]]],
            dtype=np.float32,
        )
        warped_corners = cv2.perspectiveTransform(img_corners, H).reshape(-1, 2)
        min_xy = np.floor(warped_corners.min(axis=0))
        max_xy = np.ceil(warped_corners.max(axis=0))
        out_w = int(max_xy[0] - min_xy[0]) + 1
        out_h = int(max_xy[1] - min_xy[1]) + 1

        # Aşırı eğimde devasa kanvas patlamasını önle
        max_canvas = 2600
        scale_down = 1.0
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

        bg_bgr = self._estimate_border_background_bgr(image_bgr)
        rectified = cv2.warpPerspective(
            image_bgr,
            H_shifted,
            (out_w, out_h),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=tuple(int(v) for v in bg_bgr),
        )

        # Rektifiye görüntüde marker koordinatları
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
        return rectified, rect_marker_info, ppm_rect

    @classmethod
    def _extract_product_contour(
        cls,
        image_bgr: np.ndarray,
        marker_info: Dict[str, Any],
    ) -> Tuple[Dict[str, Any], List[str]]:
        """
        Rektifiye görüntüde marker bölgesini arka plan rengiyle maskeler ve
        çok yöntemli segmentasyonla (Lab renk mesafesi + Otsu + Canny) ürün
        konturunu çıkarır. Açık renkli / beyaz zemin senaryolarında yalnızca
        barkod etiketini seçme hatasını önler (P0-3).
        """
        warnings: List[str] = []
        work_bgr = image_bgr.copy()
        img_h, img_w = work_bgr.shape[:2]
        img_area = float(img_h * img_w)

        bg_bgr = cls._estimate_border_background_bgr(work_bgr)
        bg_gray = int(round(0.114 * bg_bgr[0] + 0.587 * bg_bgr[1] + 0.299 * bg_bgr[2]))

        # Marker + quiet-zone bölgesini maskele
        mx, my, mw, mh = marker_info["bbox"]
        pad = int(max(mw, mh) * 0.30)
        x0 = max(0, mx - pad)
        y0 = max(0, my - pad)
        x1 = min(img_w, mx + mw + pad)
        y1 = min(img_h, my + mh + pad)
        work_bgr[y0:y1, x0:x1] = bg_bgr

        min_area = max(300.0, img_area * 0.0004)
        max_area = img_area * 0.92
        close_k = max(5, int(round(min(img_h, img_w) * 0.008)) | 1)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (close_k, close_k))

        masks: List[Tuple[str, np.ndarray]] = []

        # Yöntem 1: Arka plan renginden Öklidyen renk mesafesi (beyaz zeminde açık renkli ürün için kritik)
        diff = np.linalg.norm(work_bgr.astype(np.float32) - bg_bgr.astype(np.float32), axis=2)
        color_mask = (diff > 18.0).astype(np.uint8) * 255
        color_mask = cv2.morphologyEx(color_mask, cv2.MORPH_CLOSE, kernel, iterations=2)
        masks.append(("color_diff", color_mask))

        # Yöntem 2: Gri tonlama + Otsu
        gray = cv2.cvtColor(work_bgr, cv2.COLOR_BGR2GRAY)
        filtered = cv2.GaussianBlur(gray, (3, 3), 0)
        _, otsu_inv = cv2.threshold(filtered, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        _, otsu_norm = cv2.threshold(filtered, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        otsu_mask = otsu_inv if bg_gray > 127 else otsu_norm
        otsu_mask = cv2.morphologyEx(otsu_mask, cv2.MORPH_CLOSE, kernel, iterations=1)
        masks.append(("otsu", otsu_mask))

        # Yöntem 3: Kenar tabanlı (Canny + morfolojik kapama)
        edges = cv2.Canny(filtered, 30, 110)
        edge_mask = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel, iterations=3)
        masks.append(("canny", edge_mask))

        best_candidate: Optional[Dict[str, Any]] = None
        best_score = -1.0
        oversized_seen = False

        for method_name, mask in masks:
            contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for cnt in contours:
                area = float(cv2.contourArea(cnt))
                if area > max_area:
                    oversized_seen = True
                    continue
                if area < min_area:
                    continue

                rect = cv2.minAreaRect(cnt)
                (_, _), (rw, rh), _ = rect
                if rw <= 1 or rh <= 1:
                    continue

                rect_area = float(rw * rh)
                fill_ratio = area / max(1.0, rect_area)
                if fill_ratio < 0.35:
                    continue

                long_side = float(max(rw, rh))
                short_side = float(min(rw, rh))
                xb, yb, wb, hb = cv2.boundingRect(cnt)

                # Daha büyük ve düzgün dikdörtgen konturları tercih et
                score = rect_area * (0.7 + 0.3 * min(1.0, fill_ratio))
                if method_name == "color_diff":
                    score *= 1.05

                if score > best_score:
                    best_score = score
                    best_candidate = {
                        "contour": cnt,
                        "area": area,
                        "rect_area": rect_area,
                        "fill_ratio": fill_ratio,
                        "long_px": long_side,
                        "short_px": short_side,
                        "bbox": (xb, yb, wb, hb),
                        "aspect_ratio": long_side / short_side,
                        "method": method_name,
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

        if best_candidate["area"] > img_area * 0.85:
            warnings.append("Ürün konturu kadrajın %85'inden büyük; kenar kesilmesi riski var.")

        if best_candidate["aspect_ratio"] > MAX_ASPECT_RATIO_WARN:
            warnings.append(
                f"Ürün en-boy oranı çok uç ({best_candidate['aspect_ratio']:.1f}:1); ölçümü doğrulayın."
            )

        return best_candidate, warnings

    def _analyze_single_view(self, image_bgr: np.ndarray, view_label: str) -> Dict[str, Any]:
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

        rect_bgr, rect_marker, ppm = self._rectify_image_by_marker(scaled_bgr, marker_info)
        target_obj, contour_warnings = self._extract_product_contour(rect_bgr, rect_marker)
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

        # Rektifiye görüntüde de barkod dene (eğik çekilmişse)
        if not detected_barcode:
            detected_barcode = BarcodeAndQRService.decode_ean13_from_image(view["rectified_bgr"])

        ppm = view["ppm"]
        target = view["target_obj"]
        width_cm = round((target["short_px"] / ppm) / 10.0, 2)
        length_cm = round((target["long_px"] / ppm) / 10.0, 2)

        return {
            "width_cm": width_cm,
            "length_cm": length_cm,
            "ppm_horizontal": round(ppm, 4),
            "aruco_marker_id": view["marker_info"]["marker_id"],
            "marker_detected": True,
            "detected_barcode": detected_barcode,
            "warnings": view["warnings"],
            "perspective_ratio": view["marker_info"]["perspective_ratio"],
        }

    def analyze_side_view(self, side_image_bgr: np.ndarray) -> Dict[str, Any]:
        """
        Aşama 2 (Profil / Yan Görsel):
        - ArUco DICT_5X5_50 marker tespiti + homografi rektifikasyonu.
        - Dikey yükseklik (Height) ve yatay çapraz-doğrulama uzunluğu hesabı (cm).
        """
        view = self._analyze_single_view(side_image_bgr, "Yan görsel")
        ppm = view["ppm"]
        target = view["target_obj"]
        _, _, obj_w, obj_h = target["bbox"]

        # Rektifiye görüntüde nesne dikey eksene hizalıdır; boundingRect yükseklik/genişlik ayrımı yapar
        if obj_h <= obj_w:
            vert_px = target["short_px"]
            horiz_px = target["long_px"]
        else:
            vert_px = target["long_px"]
            horiz_px = target["short_px"]

        height_cm = round((vert_px / ppm) / 10.0, 2)
        side_horiz_cm = round((horiz_px / ppm) / 10.0, 2)

        return {
            "height_cm": height_cm,
            "side_horizontal_cm": side_horiz_cm,
            "ppm_vertical": round(ppm, 4),
            "aruco_marker_id": view["marker_info"]["marker_id"],
            "marker_detected": True,
            "warnings": view["warnings"],
            "perspective_ratio": view["marker_info"]["perspective_ratio"],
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

        # P0-3: Makul sınır doğrulaması (< 1 cm veya > 300 cm reddet)
        for dim_name, dim_val in (("Genişlik", width), ("Uzunluk", length), ("Yükseklik", height)):
            if dim_val < MIN_VALID_DIM_CM or dim_val > MAX_VALID_DIM_CM:
                raise ValueError(
                    f"Ölçülen {dim_name} ({dim_val} cm) makul sınırlar ({MIN_VALID_DIM_CM}-{MAX_VALID_DIM_CM} cm) "
                    "dışında! Lütfen zemin kontrastını, marker boyutunu ve kadrajı kontrol ediniz."
                )

        warnings: List[str] = []
        warnings.extend(top_res["warnings"])
        warnings.extend(side_res["warnings"])

        # P0-3: Üst görüntü boyutları ile yan görüntü yatay uzunluğu çapraz doğrulaması
        side_horiz = side_res["side_horizontal_cm"]
        diff_len = abs(side_horiz - length) / max(length, 1e-6)
        diff_wid = abs(side_horiz - width) / max(width, 1e-6)
        min_rel_diff = min(diff_len, diff_wid)
        if min_rel_diff > LENGTH_CROSS_CHECK_WARN_RATIO:
            warnings.append(
                f"Üst ve yan görüntüdeki yatay uzunluk farkı %{min_rel_diff * 100:.1f} (> %3). "
                "Marker ile ürünün aynı düzlemde/derinlikte olduğundan emin olunuz."
            )

        # Güven skoru (0.0 - 1.0)
        confidence = 1.0
        if min_rel_diff > LENGTH_CROSS_CHECK_WARN_RATIO:
            confidence -= min(0.35, min_rel_diff)
        max_persp = max(top_res["perspective_ratio"], side_res["perspective_ratio"])
        if max_persp > 1.25:
            confidence -= min(0.20, (max_persp - 1.25) * 0.4)
        confidence -= 0.05 * len(warnings)
        confidence = round(max(0.1, min(1.0, confidence)), 2)

        volume_cm3 = round(width * length * height, 2)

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
            "calibration_metrics": {
                "reference_type": f"ARUCO_DICT_5X5_50 ({self.marker_size_mm:.1f} x {self.marker_size_mm:.1f} mm)",
                "marker_size_mm": self.marker_size_mm,
                "ppm_top_mm": top_res["ppm_horizontal"],
                "ppm_side_mm": side_res["ppm_vertical"],
                "side_horizontal_cm": side_horiz,
                "cross_check_diff_pct": round(min_rel_diff * 100.0, 2),
                "coplanarity_rule": "Ust cekimde marker urunun ust yuzeyiyle ayni duzlemde olmalidir.",
            },
        }
