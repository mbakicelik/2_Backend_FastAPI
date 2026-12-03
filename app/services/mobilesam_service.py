"""
Lokal (Çevrimdışı) MobileSAM ONNX Segmentasyon Motoru.

Hiçbir harici API, üyelik veya internet bağlantısı gerektirmez.
Önemli tasarım ilkeleri:
1. MobileSAM her zaman DOĞAL (homografi ile yamultulmamış) kamera görüntüsü üzerinde
   çalıştırılır; elde edilen temiz ikili maskeler sonradan H_shifted ile ölçüm düzlemine aktarılır.
2. 'Marker Kutu Üstünde' modunda markerın 4 yönüne aynı anda pozitif nokta vermek yerine
   (alçak yan kutularda üst/alt nokta duvara/masaya düşüp maskeyi bozar), sol/sağ/üst/alt
   yönleri AYRI tekil nokta sorgularıyla (her biri ~55 ms) denenir; duvara/masaya düşen
   adaylar doğal olarak elenir, kutu yüzeyine düşen aday kutuyu net biçimde ayırır.
"""
from __future__ import annotations

import logging
import os
import threading
from typing import List, Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger("smart_warehouse_backend.mobilesam")

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_DEFAULT_MODELS_DIR = os.path.join(_PROJECT_ROOT, "models")

_SAM_PIXEL_MEAN = np.array([123.675, 116.28, 103.53], dtype=np.float32)
_SAM_PIXEL_STD = np.array([58.395, 57.12, 57.375], dtype=np.float32)
_SAM_INPUT_SIZE = 1024


class MobileSamSegmenter:
    """Thread-safe, çevrimdışı MobileSAM ONNX encoder/decoder sarmalayıcısı."""

    _instance: Optional["MobileSamSegmenter"] = None
    _init_lock = threading.Lock()

    def __init__(self, models_dir: Optional[str] = None) -> None:
        env_dir = os.getenv("MOBILESAM_MODELS_DIR", "").strip()
        self.models_dir = models_dir or env_dir or _DEFAULT_MODELS_DIR
        self.encoder_path = os.path.join(self.models_dir, "mobile_sam.encoder.onnx")
        self.decoder_path = os.path.join(self.models_dir, "mobile_sam.decoder.onnx")
        self._encoder = None
        self._decoder = None
        self._infer_lock = threading.Lock()
        self._load_attempted = False
        self._available = False

    @classmethod
    def get_instance(cls) -> "MobileSamSegmenter":
        if cls._instance is None:
            with cls._init_lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    def _ensure_loaded(self) -> bool:
        if self._load_attempted:
            return self._available
        with self._init_lock:
            if self._load_attempted:
                return self._available
            self._load_attempted = True

            if os.getenv("DISABLE_MOBILESAM", "").strip().lower() in ("1", "true", "yes"):
                logger.info("MobileSAM ortam değişkeniyle devre dışı bırakıldı.")
                self._available = False
                return False

            if not (os.path.isfile(self.encoder_path) and os.path.isfile(self.decoder_path)):
                logger.info(
                    "MobileSAM ONNX modelleri bulunamadı (%s); klasik OpenCV segmentasyonu kullanılacak.",
                    self.models_dir,
                )
                self._available = False
                return False

            try:
                import onnxruntime as ort  # type: ignore

                opts = ort.SessionOptions()
                opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
                cpu_cnt = os.cpu_count() or 4
                opts.intra_op_num_threads = min(4, max(1, cpu_cnt))
                opts.inter_op_num_threads = 1

                providers = ["CPUExecutionProvider"]
                self._encoder = ort.InferenceSession(self.encoder_path, sess_options=opts, providers=providers)
                self._decoder = ort.InferenceSession(self.decoder_path, sess_options=opts, providers=providers)
                self._available = True
                logger.info("MobileSAM ONNX modelleri yüklendi (CPU, threads=%d).", opts.intra_op_num_threads)
            except Exception as exc:
                logger.warning("MobileSAM ONNX yüklenemedi, klasik OpenCV'ye geçiliyor: %s", exc)
                self._available = False
        return self._available

    def is_available(self) -> bool:
        return self._ensure_loaded()

    @staticmethod
    def _preprocess_image(image_bgr: np.ndarray) -> Tuple[np.ndarray, float, Tuple[int, int]]:
        """Görüntüyü uzun kenarı 1024 px olacak şekilde ölçekleyip SAM formatına (1,3,1024,1024) hazırlar."""
        h, w = image_bgr.shape[:2]
        scale = _SAM_INPUT_SIZE / float(max(h, w))
        nw = max(1, int(round(w * scale)))
        nh = max(1, int(round(h * scale)))

        resized = cv2.resize(image_bgr, (nw, nh), interpolation=cv2.INTER_LINEAR)
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB).astype(np.float32)
        norm = (rgb - _SAM_PIXEL_MEAN) / _SAM_PIXEL_STD

        padded = np.zeros((_SAM_INPUT_SIZE, _SAM_INPUT_SIZE, 3), dtype=np.float32)
        padded[:nh, :nw, :] = norm
        tensor = padded.transpose(2, 0, 1)[None, :, :, :]
        return np.ascontiguousarray(tensor), scale, (nh, nw)

    def encode_image(
        self, image_bgr: np.ndarray
    ) -> Optional[Tuple[np.ndarray, float, Tuple[int, int], Tuple[int, int]]]:
        """Görüntü için MobileSAM embedding çıkarır: (embeddings, scale, (orig_h, orig_w), (nh, nw))."""
        if not self._ensure_loaded() or self._encoder is None:
            return None
        h, w = image_bgr.shape[:2]
        inp, scale, (nh, nw) = self._preprocess_image(image_bgr)
        with self._infer_lock:
            embeddings = self._encoder.run(None, {"images": inp})[0]
        return embeddings, scale, (h, w), (nh, nw)

    def decode_points(
        self,
        encoded: Tuple[np.ndarray, float, Tuple[int, int], Tuple[int, int]],
        pos_points: List[Tuple[float, float]],
        neg_points: Optional[List[Tuple[float, float]]] = None,
    ) -> Optional[Tuple[np.ndarray, float]]:
        """
        Önceden çıkarılmış embedding üzerinde pozitif (ürün) ve negatif (arka plan)
        noktalarla ~55 ms'de ikili maske (0/255 uint8) ve IoU güven skoru üretir.

        NOT: Quantized ONNX decoder'ın `masks` çıkışındaki en-boy oranı kaymasını önlemek için
        ham `low_res_masks` (256x256) logit haritası doğrudan yumuşatılıp [:nh, :nw] kırpılarak
        orijinal görüntü koordinatına birebir hizalanır.
        """
        if not self._ensure_loaded() or self._decoder is None or not pos_points:
            return None

        embeddings, scale, (orig_h, orig_w), (nh, nw) = encoded
        coords: List[List[float]] = []
        labels: List[float] = []

        for px, py in pos_points:
            coords.append([float(px) * scale, float(py) * scale])
            labels.append(1.0)

        for nx, ny in (neg_points or []):
            coords.append([float(nx) * scale, float(ny) * scale])
            labels.append(0.0)

        # SAM ONNX decoder standardı: sonuna 1 adet padding noktası (label=-1) ekle
        coords.append([0.0, 0.0])
        labels.append(-1.0)

        point_coords = np.array([coords], dtype=np.float32)
        point_labels = np.array([labels], dtype=np.float32)
        mask_input = np.zeros((1, 1, 256, 256), dtype=np.float32)
        has_mask_input = np.array([0.0], dtype=np.float32)
        orig_im_size = np.array([float(orig_h), float(orig_w)], dtype=np.float32)

        with self._infer_lock:
            _, iou_preds, low_res_masks = self._decoder.run(
                None,
                {
                    "image_embeddings": embeddings,
                    "point_coords": point_coords,
                    "point_labels": point_labels,
                    "mask_input": mask_input,
                    "has_mask_input": has_mask_input,
                    "orig_im_size": orig_im_size,
                },
            )

        iou_score = float(iou_preds[0, 0]) if iou_preds.size > 0 else 0.5
        lr_256 = low_res_masks[0, 0].astype(np.float32)
        # Quantized ConvTranspose2d dama desenini temizle
        lr_smooth = cv2.GaussianBlur(lr_256, (5, 5), 0)
        lr_1024 = cv2.resize(lr_smooth, (_SAM_INPUT_SIZE, _SAM_INPUT_SIZE), interpolation=cv2.INTER_LINEAR)
        lr_unpadded = lr_1024[:nh, :nw]
        lr_orig = cv2.resize(lr_unpadded, (orig_w, orig_h), interpolation=cv2.INTER_LINEAR)

        bin_mask = (lr_orig > 0.0).astype(np.uint8) * 255
        bin_mask = cv2.morphologyEx(
            bin_mask,
            cv2.MORPH_CLOSE,
            cv2.getStructuringElement(cv2.MORPH_RECT, (5, 5)),
            iterations=1,
        )
        return bin_mask, iou_score

    @staticmethod
    def _estimate_natural_card_bbox(
        natural_bgr: np.ndarray,
        raw_marker_bbox: Tuple[int, int, int, int],
    ) -> Tuple[int, int, int, int]:
        """
        Doğal görüntüde ArUco siyah karesi + etrafındaki beyaz quiet-zone kağıt kartının
        gerçek sınır kutusunu (x0, y0, x1, y1) tahmin eder.
        Böylece MobileSAM pozitif yoklama noktaları ASLA beyaz ArUco kartının üstüne düşmez.
        """
        h, w = natural_bgr.shape[:2]
        mx, my, mw, mh = raw_marker_bbox
        side = max(16.0, float(max(mw, mh)))
        min_pad = max(6, int(round(side * 0.30)))
        max_pad = max(min_pad + 4, int(round(side * 0.62)))

        bx0 = max(0, mx - min_pad)
        by0 = max(0, my - min_pad)
        bx1 = min(w, mx + mw + min_pad)
        by1 = min(h, my + mh + min_pad)

        rx0 = max(0, mx - max_pad)
        ry0 = max(0, my - max_pad)
        rx1 = min(w, mx + mw + max_pad)
        ry1 = min(h, my + mh + max_pad)

        roi = natural_bgr[ry0:ry1, rx0:rx1]
        if roi.size == 0:
            return bx0, by0, bx1, by1

        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        # Beyaz/açık gri düşük doygunluklu kağıt pikselleri
        paper = ((hsv[:, :, 2] >= 150) & (hsv[:, :, 1] <= 55)).astype(np.uint8) * 255
        # Siyah ArUco iç bölgesini kağıt bileşenine bağla
        lmx0 = max(0, mx - rx0)
        lmy0 = max(0, my - ry0)
        lmx1 = min(roi.shape[1], mx + mw - rx0)
        lmy1 = min(roi.shape[0], my + mh - ry0)
        paper[lmy0:lmy1, lmx0:lmx1] = 255

        n_cc, lbls = cv2.connectedComponents(paper, connectivity=4)
        scx = min(roi.shape[1] - 1, max(0, (lmx0 + lmx1) // 2))
        scy = min(roi.shape[0] - 1, max(0, (lmy0 + lmy1) // 2))
        ml = int(lbls[scy, scx])
        if ml > 0:
            ys, xs = np.where(lbls == ml)
            if len(xs) >= mw * mh:
                fx0 = rx0 + int(xs.min())
                fy0 = ry0 + int(ys.min())
                fx1 = rx0 + int(xs.max()) + 1
                fy1 = ry0 + int(ys.max()) + 1
                # Beyaz kutuya taşmayı engelle: kart genişliği en fazla ~2.1*side olabilir
                if (fx1 - fx0) <= side * 2.15 and (fy1 - fy0) <= side * 2.15:
                    bx0 = min(bx0, fx0)
                    by0 = min(by0, fy0)
                    bx1 = max(bx1, fx1)
                    by1 = max(by1, fy1)

        return bx0, by0, bx1, by1

    @staticmethod
    def _sample_patch_lab(image_lab: np.ndarray, px: float, py: float, radius: int = 3) -> np.ndarray:
        h, w = image_lab.shape[:2]
        ix = int(round(max(0, min(w - 1, px))))
        iy = int(round(max(0, min(h - 1, py))))
        x0 = max(0, ix - radius)
        y0 = max(0, iy - radius)
        x1 = min(w, ix + radius + 1)
        y1 = min(h, iy + radius + 1)
        patch = image_lab[y0:y1, x0:x1].reshape(-1, 3)
        return np.median(patch, axis=0).astype(np.float32)

    @staticmethod
    def _lab_dist(c1: np.ndarray, c2: np.ndarray) -> float:
        dl = float(c1[0] - c2[0])
        da = float(c1[1] - c2[1])
        db = float(c1[2] - c2[2])
        return float(np.sqrt(0.65 * dl * dl + 1.35 * da * da + 1.35 * db * db))

    def segment_on_natural_image(
        self,
        natural_bgr: np.ndarray,
        raw_marker_bbox: Tuple[int, int, int, int],
        marker_on_product: bool = True,
        is_side_view: bool = False,
        tap_nat_xy: Optional[Tuple[float, float]] = None,
        fallback_pos_xy: Optional[Tuple[float, float]] = None,
        raw_marker_corners: Optional[np.ndarray] = None,
        extra_neg_points: Optional[List[Tuple[float, float]]] = None,
        fast_mode: bool = False,
    ) -> List[Tuple[str, np.ndarray]]:
        """
        DOĞAL (yamultulmamış) kamera görüntüsünde tek encoder geçişi + kart-dışı eksene
        duyarlı akıllı yoklama sorguları (+ isteğe bağlı derinlik negatif noktaları) ile
        MobileSAM ürün maskesi adayları üretir.
        """
        if not self._ensure_loaded():
            return []

        h, w = natural_bgr.shape[:2]
        if w < 60 or h < 60:
            return []

        mx, my, mw, mh = raw_marker_bbox
        mcx = mx + mw * 0.5
        mcy = my + mh * 0.5
        side = max(16.0, float(max(mw, mh)))
        img_area = float(w * h)
        marker_area = float(max(1, mw * mh))

        cx0, cy0, cx1, cy1 = self._estimate_natural_card_bbox(natural_bgr, raw_marker_bbox)
        card_box_area = float(max(1, (cx1 - cx0) * (cy1 - cy0)))
        card_half_x = max(mw * 0.72, (cx1 - cx0) * 0.5)
        card_half_y = max(mh * 0.72, (cy1 - cy0) * 0.5)

        # Yoklama eksen vektörleri:
        # - Yan çekimde (is_side_view) telefon dikey kilitli ve kutu masada yatay durduğu için
        #   DAİMA kameranın gerçek yatay/dikey eksenini (1,0)/(0,1) kullan!
        #   Böylece ArUco etiketi kutuya yanlışlıkla 25-45° yamuk yapıştırılsa bile yoklama
        #   noktaları duvara/masaya kaçmaz, kutunun gerçek yatay yüzeyi üstünde kalır.
        # - Üst çekimde ise marker köşe ekseni (veya kamera ekseni) kullanılabilir.
        ux, uy = 1.0, 0.0
        vx, vy = 0.0, 1.0
        if (not is_side_view) and raw_marker_corners is not None and len(raw_marker_corners) == 4:
            pts = np.asarray(raw_marker_corners, dtype=np.float32).reshape(4, 2)
            du = pts[1] - pts[0]
            dv = pts[3] - pts[0]
            nu = float(np.linalg.norm(du))
            nv = float(np.linalg.norm(dv))
            if nu > 4.0 and nv > 4.0:
                ux, uy = float(du[0] / nu), float(du[1] / nu)
                vx, vy = float(dv[0] / nv), float(dv[1] / nv)

        # Kart bölgesi maskesi (sadece beyaz ArUco kartını döndüren sahte maskeleri elemek için)
        card_mask_nat = np.zeros((h, w), dtype=np.uint8)
        cm_pad = max(4, int(round(side * 0.08)))
        card_mask_nat[
            max(0, cy0 - cm_pad) : min(h, cy1 + cm_pad),
            max(0, cx0 - cm_pad) : min(w, cx1 + cm_pad),
        ] = 255
        outside_card_bool = card_mask_nat == 0

        def _in_bounds(px: float, py: float, margin: float = 8.0) -> bool:
            return margin <= px <= (w - margin) and margin <= py <= (h - margin)

        # Dış kenar negatif (arka plan) noktaları + derinlik modelinden gelen arka plan noktaları
        pad_x = max(10.0, w * 0.04)
        pad_y = max(10.0, h * 0.04)
        raw_bg_pts: List[Tuple[float, float]] = [
            (pad_x, pad_y),
            (w - pad_x, pad_y),
            (pad_x, h - pad_y),
            (w - pad_x, h - pad_y),
            (w * 0.5, pad_y),
            (w * 0.5, h - pad_y),
        ]
        if is_side_view:
            raw_bg_pts.extend([(mcx, pad_y), (mcx, h - pad_y)])
        if extra_neg_points:
            raw_bg_pts.extend(extra_neg_points)

        bg_pts: List[Tuple[float, float]] = []
        for bx, by in raw_bg_pts:
            if not _in_bounds(bx, by, margin=2.0):
                continue
            if abs(bx - mcx) < side * 1.45 and abs(by - mcy) < side * 1.45:
                continue
            if tap_nat_xy is not None and abs(bx - tap_nat_xy[0]) < side * 1.1 and abs(by - tap_nat_xy[1]) < side * 1.1:
                continue
            bg_pts.append((bx, by))

        encoded = self.encode_image(natural_bgr)
        if encoded is None:
            return []

        results: List[Tuple[str, np.ndarray]] = []

        def _keep_if_sensible(
            name: str,
            out: Optional[Tuple[np.ndarray, float]],
            min_iou: float = 0.50,
            reject_card_only: bool = False,
        ) -> None:
            if out is None:
                return
            mask, iou = out
            if iou < min_iou:
                return
            fg_area = float(np.count_nonzero(mask))
            if fg_area < marker_area * 0.6 or fg_area > img_area * 0.68:
                return
            if reject_card_only:
                # Yalnızca beyaz ArUco kağıdını seçen (kart dışına taşmayan) maskeyi kesin reddet!
                outside_px = float(np.count_nonzero((mask > 0) & outside_card_bool))
                if fg_area <= card_box_area * 1.38 or outside_px < card_box_area * 0.40:
                    return
            results.append((name, mask))

        if marker_on_product:
            nat_lab = cv2.cvtColor(natural_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
            # Beyaz kartın hemen DIŞINDAKİ ürün yüzey noktalarını marker eksenleri boyunca seç
            step_near = max(10.0, side * 0.34)
            step_mid = max(20.0, side * 0.90)
            card_r = max(card_half_x, card_half_y)

            def _step_outside_white(dx_u: float, dy_u: float) -> Optional[Tuple[float, float]]:
                px = mcx + dx_u * (card_r + step_near)
                py = mcy + dy_u * (card_r + step_near)
                for _ in range(3):
                    if not _in_bounds(px, py):
                        return None
                    c_lab = self._sample_patch_lab(nat_lab, px, py, radius=2)
                    chroma = float(np.hypot(c_lab[1] - 128.0, c_lab[2] - 128.0))
                    if c_lab[0] > 215.0 and chroma < 7.5:
                        nx = px + dx_u * (side * 0.30)
                        ny = py + dy_u * (side * 0.30)
                        if _in_bounds(nx, ny):
                            px, py = nx, ny
                            continue
                    return (px, py)
                return (px, py) if _in_bounds(px, py) else None

            pt_l = _step_outside_white(-ux, -uy)
            pt_r = _step_outside_white(ux, uy)
            pt_u = _step_outside_white(-vx, -vy)
            pt_d = _step_outside_white(vx, vy)

            lab_l = self._sample_patch_lab(nat_lab, *pt_l) if pt_l is not None else None
            lab_r = self._sample_patch_lab(nat_lab, *pt_r) if pt_r is not None else None
            lab_u = self._sample_patch_lab(nat_lab, *pt_u) if pt_u is not None else None
            lab_d = self._sample_patch_lab(nat_lab, *pt_d) if pt_d is not None else None

            lr_match = (lab_l is not None and lab_r is not None and self._lab_dist(lab_l, lab_r) < 34.0)
            ud_match = (lab_u is not None and lab_d is not None and self._lab_dist(lab_u, lab_d) < 34.0)

            # 0) CANLI ÖNİZLEME HIZLI YOLU (fast_mode):
            # Kullanıcı ekranda hedef seçtiyse önce onu dene; aksi halde en yüksek başarımlı
            # 1-2 eksen çiftini çalıştır ve geçerli maske çıkarsa gereksiz 4-5 ekstra decoder'ı atla!
            if fast_mode and tap_nat_xy is not None and _in_bounds(*tap_nat_xy):
                _keep_if_sensible(
                    "mobilesam_tap",
                    self.decode_points(encoded, [tap_nat_xy], bg_pts),
                    min_iou=0.45,
                    reject_card_only=True,
                )

            # 1) EKSENE DUYARLI ÇİFT-TARAF SORGULARI (renk şartına takılmadan HER ZAMAN dene!):
            # Kutu üstünde etiket/bant varsa bile [pt_l, pt_r] tüm kutuyu birleştirir;
            # telefon 90° yatay tutulursa [pt_u, pt_d] devreye girer!
            if pt_l is not None and pt_r is not None:
                wide_pts = [pt_l, pt_r]
                if lr_match and lab_l is not None and lab_r is not None:
                    pt_l2 = (mcx - ux * (card_r + step_mid), mcy - uy * (card_r + step_mid))
                    pt_r2 = (mcx + ux * (card_r + step_mid), mcy + uy * (card_r + step_mid))
                    if _in_bounds(*pt_l2) and self._lab_dist(self._sample_patch_lab(nat_lab, *pt_l2), lab_l) < 22.0:
                        wide_pts.append(pt_l2)
                    if _in_bounds(*pt_r2) and self._lab_dist(self._sample_patch_lab(nat_lab, *pt_r2), lab_r) < 22.0:
                        wide_pts.append(pt_r2)

                _keep_if_sensible(
                    "mobilesam_lr_pair",
                    self.decode_points(encoded, wide_pts, bg_pts),
                    min_iou=0.50,
                    reject_card_only=True,
                )

            if pt_u is not None and pt_d is not None:
                if (not is_side_view) and lr_match and ud_match and pt_l and pt_r and lab_l is not None and lab_u is not None and self._lab_dist(lab_l, lab_u) < 36.0:
                    _keep_if_sensible(
                        "mobilesam_ring",
                        self.decode_points(encoded, [pt_l, pt_r, pt_u, pt_d], bg_pts),
                        min_iou=0.50,
                        reject_card_only=True,
                    )
                # Canlı yan çekimde lr_pair zaten sağlıklı çıktıysa ve dikey renk uyumu yoksa ekstra ud_pair decoder'ını atla
                run_ud_pair = (not fast_mode) or (not results) or (not is_side_view) or ud_match
                if run_ud_pair:
                    # Yan görünümde telefon yatay/90° tutulduğunda dikey eksen kutunun uzun kenarıdır!
                    ud_pts = [pt_u, pt_d]
                    if ud_match and lab_u is not None and lab_d is not None:
                        pt_u2 = (mcx - vx * (card_r + step_mid), mcy - vy * (card_r + step_mid))
                        pt_d2 = (mcx + vx * (card_r + step_mid), mcy + vy * (card_r + step_mid))
                        if _in_bounds(*pt_u2) and self._lab_dist(self._sample_patch_lab(nat_lab, *pt_u2), lab_u) < 22.0:
                            ud_pts.append(pt_u2)
                        if _in_bounds(*pt_d2) and self._lab_dist(self._sample_patch_lab(nat_lab, *pt_d2), lab_d) < 22.0:
                            ud_pts.append(pt_d2)
                    _keep_if_sensible(
                        "mobilesam_ud_pair",
                        self.decode_points(encoded, ud_pts, bg_pts),
                        min_iou=0.50,
                        reject_card_only=True,
                    )

            # 2) TEKİL YÖN SORGULARI:
            # Yan görünümde ArUco kartı kutuyu ortadan ikiye bölebildiği için sol+sağ (~90 ms)
            # her zaman çalıştırılır (mobilesam_lr_union için); üst çekimde fast_mode'da yalnızca
            # çift-taraf sorgusu boş dönerse yedek olarak çalışır.
            if (not fast_mode) or is_side_view or (not results):
                single_probes: List[Tuple[str, Optional[Tuple[float, float]]]] = [
                    ("mobilesam_left", pt_l),
                    ("mobilesam_right", pt_r),
                ]
                if not is_side_view:
                    single_probes.extend([
                        ("mobilesam_up", pt_u),
                        ("mobilesam_down", pt_d),
                    ])

                for pname, pt in single_probes:
                    if pt is not None and _in_bounds(pt[0], pt[1]):
                        _keep_if_sensible(
                            pname,
                            self.decode_points(encoded, [pt], bg_pts),
                            min_iou=0.52,
                            reject_card_only=True,
                        )

            # 3) KULLANICI DOKUN-SEÇ SORGUSU (nihai modda)
            if (not fast_mode) and tap_nat_xy is not None and _in_bounds(*tap_nat_xy):
                _keep_if_sensible(
                    "mobilesam_tap",
                    self.decode_points(encoded, [tap_nat_xy], bg_pts),
                    min_iou=0.45,
                    reject_card_only=True,
                )
        else:
            # Marker Yanda modu: ArUco kartının merkezi NEGATİF nokta olarak verilir!
            neg_with_marker = list(bg_pts) + [(mcx, mcy)]
            if tap_nat_xy is not None and _in_bounds(*tap_nat_xy):
                _keep_if_sensible("mobilesam_tap", self.decode_points(encoded, [tap_nat_xy], neg_with_marker), min_iou=0.45)
            elif fallback_pos_xy is not None and _in_bounds(*fallback_pos_xy):
                _keep_if_sensible("mobilesam_box", self.decode_points(encoded, [fallback_pos_xy], neg_with_marker), min_iou=0.50)

        return results
