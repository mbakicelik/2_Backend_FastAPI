"""Lokal yapay zeka ONNX ağırlıklarını (MobileSAM + Depth Anything V2 Small) `models/` klasörüne indirir."""
from __future__ import annotations

import os
import urllib.request
from typing import List

MODELS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models")

MIN_VALID_MODEL_BYTES = 1_000_000

FILES = {
    "mobile_sam.encoder.onnx": "https://huggingface.co/aletrn/sam-quantized/resolve/main/machine_learning_models/mobile_sam.encoder.onnx",
    "mobile_sam.decoder.onnx": "https://huggingface.co/aletrn/sam-quantized/resolve/main/machine_learning_models/mobile_sam.decoder.onnx",
    "depth_anything_v2_small.onnx": "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model_int8.onnx",
}


def missing_model_files(models_dir: str = MODELS_DIR) -> List[str]:
    """Eksik veya bozuk (boyutu < 1 MB) ONNX model dosyalarının adlarını döndürür."""
    missing: List[str] = []
    for filename in FILES:
        target = os.path.join(models_dir, filename)
        if not (os.path.isfile(target) and os.path.getsize(target) > MIN_VALID_MODEL_BYTES):
            missing.append(filename)
    return missing


def are_all_models_present(models_dir: str = MODELS_DIR) -> bool:
    return len(missing_model_files(models_dir)) == 0


def download_mobilesam_models(force: bool = False, models_dir: str = MODELS_DIR) -> None:
    os.makedirs(models_dir, exist_ok=True)
    for filename, url in FILES.items():
        target = os.path.join(models_dir, filename)
        if os.path.isfile(target) and not force and os.path.getsize(target) > MIN_VALID_MODEL_BYTES:
            print(f"[OK] Zaten mevcut: {target} ({os.path.getsize(target) / 1e6:.1f} MB)")
            continue
        tmp_target = f"{target}.tmp"
        print(f"[İNDİRİLİYOR] {filename} <- {url}", flush=True)
        try:
            urllib.request.urlretrieve(url, tmp_target)
            if os.path.getsize(tmp_target) <= MIN_VALID_MODEL_BYTES:
                raise RuntimeError(f"İndirilen model dosyası beklenenden küçük: {filename}")
            os.replace(tmp_target, target)
            print(f"[OK] Kaydedildi: {target} ({os.path.getsize(target) / 1e6:.1f} MB)", flush=True)
        except Exception:
            if os.path.exists(tmp_target):
                os.remove(tmp_target)
            raise


if __name__ == "__main__":
    download_mobilesam_models()
