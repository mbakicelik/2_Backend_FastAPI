"""Lokal yapay zeka ONNX ağırlıklarını (MobileSAM + Depth Anything V2 Small) `models/` klasörüne indirir."""
from __future__ import annotations

import os
import urllib.request

MODELS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models")

FILES = {
    "mobile_sam.encoder.onnx": "https://huggingface.co/aletrn/sam-quantized/resolve/main/machine_learning_models/mobile_sam.encoder.onnx",
    "mobile_sam.decoder.onnx": "https://huggingface.co/aletrn/sam-quantized/resolve/main/machine_learning_models/mobile_sam.decoder.onnx",
    "depth_anything_v2_small.onnx": "https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model_int8.onnx",
}


def download_mobilesam_models(force: bool = False) -> None:
    os.makedirs(MODELS_DIR, exist_ok=True)
    for filename, url in FILES.items():
        target = os.path.join(MODELS_DIR, filename)
        if os.path.exists(target) and not force and os.path.getsize(target) > 1_000_000:
            print(f"[OK] Zaten mevcut: {target} ({os.path.getsize(target) / 1e6:.1f} MB)")
            continue
        print(f"[INDIRILIYOR] {filename} <- {url}")
        urllib.request.urlretrieve(url, target)
        print(f"[OK] Kaydedildi: {target} ({os.path.getsize(target) / 1e6:.1f} MB)")


if __name__ == "__main__":
    download_mobilesam_models()
