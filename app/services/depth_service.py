"""
Lokal (Çevrimdışı) Depth Anything V2 Small (ONNX) Derinlik Tahmin Motoru.

Hiçbir harici API, üyelik veya internet bağlantısı gerektirmez.
Yan profil çekimlerinde ArUco marker'ın bulunduğu derinlik düzlemini (kutu ön yüzü)
hesaplayarak:
1. Marker'dan belirgin şekilde daha UZAKTA kalan duvar/monitör/raf piksellerini ve
   daha YAKINDA kalan ön masa kenarını MobileSAM için kesin NEGATİF (arka plan)
   noktalarına dönüştürür.
2. Ön plan derinlik bandı maskesi (fg_plane_mask) üreterek arka plan sızmalarını eler.
"""
from __future__ import annotations

import logging
import os
import threading
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger("smart_warehouse_backend.depth")

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_DEFAULT_MODELS_DIR = os.path.join(_PROJECT_ROOT, "models")

_IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
# 14'ün katı (22 * 14 = 308): CPU'da ~0.6 sn, keskin kutu/arka plan ayrımı
_DEPTH_INPUT_SIZE = 308


class DepthAnythingEstimator:
    """Thread-safe, çevrimdışı Depth Anything V2 Small ONNX sarmalayıcısı."""

    _instance: Optional["DepthAnythingEstimator"] = None
    _init_lock = threading.Lock()

    def __init__(self, models_dir: Optional[str] = None) -> None:
        env_dir = os.getenv("MOBILESAM_MODELS_DIR", "").strip()
        self.models_dir = models_dir or env_dir or _DEFAULT_MODELS_DIR
        self.model_path = os.path.join(self.models_dir, "depth_anything_v2_small.onnx")
        self._session = None
        self._input_name = "pixel_values"
        self._infer_lock = threading.Lock()
        self._load_attempted = False
        self._available = False

    @classmethod
    def get_instance(cls) -> "DepthAnythingEstimator":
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

            if os.getenv("DISABLE_DEPTH_MODEL", "").strip().lower() in ("1", "true", "yes"):
                logger.info("Depth Anything V2 ortam değişkeniyle devre dışı bırakıldı.")
                self._available = False
                return False

            if not os.path.isfile(self.model_path):
                logger.info(
                    "Depth Anything V2 ONNX modeli bulunamadı (%s); derinlik filtresi devre dışı.",
                    self.model_path,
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

                self._session = ort.InferenceSession(
                    self.model_path,
                    sess_options=opts,
                    providers=["CPUExecutionProvider"],
                )
                inputs = self._session.get_inputs()
                if inputs:
                    self._input_name = inputs[0].name
                self._available = True
                logger.info("Depth Anything V2 Small ONNX yüklendi (CPU, threads=%d).", opts.intra_op_num_threads)
            except Exception as exc:
                logger.warning("Depth Anything V2 ONNX yüklenemedi: %s", exc)
                self._available = False
        return self._available

    def is_available(self) -> bool:
        return self._ensure_loaded()

    def predict_depth_map(self, image_bgr: np.ndarray) -> Optional[np.ndarray]:
        """
        Görüntü için [0..1] aralığında normalize göreli yakınlık (disparity) haritası döner.
        Yüksek değer = kameraya YAKIN, düşük değer = kameradan UZAK (duvar/arka plan).
        """
        if not self._ensure_loaded() or self._session is None:
            return None
        h, w = image_bgr.shape[:2]
        if h < 40 or w < 40:
            return None

        resized = cv2.resize(image_bgr, (_DEPTH_INPUT_SIZE, _DEPTH_INPUT_SIZE), interpolation=cv2.INTER_LINEAR)
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        norm = (rgb - _IMAGENET_MEAN) / _IMAGENET_STD
        tensor = np.ascontiguousarray(norm.transpose(2, 0, 1)[None, :, :, :].astype(np.float32))

        with self._infer_lock:
            out = self._session.run(None, {self._input_name: tensor})[0]

        depth_raw = out[0].astype(np.float32)
        d_min = float(np.min(depth_raw))
        d_max = float(np.max(depth_raw))
        if (d_max - d_min) < 1e-5:
            return None

        depth_norm = (depth_raw - d_min) / (d_max - d_min)
        depth_full = cv2.resize(depth_norm, (w, h), interpolation=cv2.INTER_LINEAR)
        return np.clip(depth_full, 0.0, 1.0)

    def analyze_marker_depth_plane(
        self,
        natural_bgr: np.ndarray,
        raw_marker_bbox: Tuple[int, int, int, int],
        tap_nat_xy: Optional[Tuple[float, float]] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        ArUco marker'ın bulunduğu derinlik düzlemini referans alarak:
        - `bg_points`: ArUco'dan belirgin uzaktaki arka plan (duvar/monitör/raf) ve
          çok yakındaki ön masa kenarından seçilen kesin negatif noktalar.
        - `far_bg_mask`: ArUco düzleminden uzakta kalan arka plan maskesi (0/255).
        - `fg_plane_mask`: ArUco derinlik bandındaki ön plan maskesi (0/255).
        """
        depth_map = self.predict_depth_map(natural_bgr)
        if depth_map is None:
            return None

        h, w = natural_bgr.shape[:2]
        mx, my, mw, mh = raw_marker_bbox
        x0 = max(0, min(w - 1, mx))
        y0 = max(0, min(h - 1, my))
        x1 = max(x0 + 1, min(w, mx + mw))
        y1 = max(y0 + 1, min(h, my + mh))

        marker_patch = depth_map[y0:y1, x0:x1]
        if marker_patch.size == 0:
            return None

        d_marker = float(np.median(marker_patch))
        d_p05 = float(np.percentile(depth_map, 5))
        d_p95 = float(np.percentile(depth_map, 95))
        d_span = d_p95 - d_p05
        if d_span < 0.12:
            return None

        # ArUco'dan belirgin şekilde daha uzak (duvar/monitör) ve çok daha yakın (ön masa kenarı)
        far_tol = max(0.065, 0.15 * d_span)
        near_tol = max(0.11, 0.24 * d_span)

        far_bg = (depth_map < (d_marker - far_tol))
        near_bg = (depth_map > (d_marker + near_tol))
        fg_plane = (~far_bg) & (~near_bg)

        mcx = mx + mw * 0.5
        mcy = my + mh * 0.5
        side = max(16.0, float(max(mw, mh)))
        min_marker_dist = side * 1.45

        def _pick_spaced_points(mask_bool: np.ndarray, max_pts: int, prefer_farther: bool) -> List[Tuple[float, float]]:
            ys, xs = np.where(mask_bool)
            if len(xs) < 60:
                return []
            # 3 dikey şeritte (sol/orta/sağ) en temsilci pikseli seç
            picked: List[Tuple[float, float]] = []
            bands = [(0.0, w / 3.0), (w / 3.0, 2.0 * w / 3.0), (2.0 * w / 3.0, float(w))]
            for bx0, bx1 in bands:
                sel = (xs >= bx0) & (xs < bx1)
                if int(np.count_nonzero(sel)) < 25:
                    continue
                bxs = xs[sel]
                bys = ys[sel]
                bvals = depth_map[bys, bxs]
                # En uzak (en düşük depth) veya en yakın (en yüksek depth) piksellerin medyan konumu
                q_idx = np.argsort(bvals)[: max(15, len(bvals) // 5)] if prefer_farther else np.argsort(bvals)[-max(15, len(bvals) // 5) :]
                px = float(np.median(bxs[q_idx]))
                py = float(np.median(bys[q_idx]))
                if np.hypot(px - mcx, py - mcy) < min_marker_dist:
                    continue
                if tap_nat_xy is not None and np.hypot(px - tap_nat_xy[0], py - tap_nat_xy[1]) < side * 1.2:
                    continue
                picked.append((px, py))
                if len(picked) >= max_pts:
                    break
            return picked

        bg_points: List[Tuple[float, float]] = []
        bg_points.extend(_pick_spaced_points(far_bg, max_pts=3, prefer_farther=True))
        bg_points.extend(_pick_spaced_points(near_bg, max_pts=2, prefer_farther=False))

        return {
            "depth_map": depth_map,
            "marker_depth": d_marker,
            "bg_points": bg_points,
            "far_bg_mask": (far_bg.astype(np.uint8) * 255),
            "near_bg_mask": (near_bg.astype(np.uint8) * 255),
            "fg_plane_mask": (fg_plane.astype(np.uint8) * 255),
        }
