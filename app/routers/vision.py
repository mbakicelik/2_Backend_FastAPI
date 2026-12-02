"""
Görüntü işleme ve ArUco üretim uç noktaları (P0-1..P0-4, P1-3).
CPU-yoğun OpenCV işlemleri olay döngüsünü bloklamamak için senkron `def` (FastAPI threadpool) olarak tanımlanmıştır.
"""
from __future__ import annotations

import cv2
import numpy as np
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response

from app.core.config import get_settings
from app.core.metrics import metrics
from app.core.security import verify_api_key
from app.schemas.dtos import DualAngleMeasureResponse, ScanCodeResponse
from app.services.barcode_service import BarcodeAndQRService
from app.services.vision_service import DualAngleDimensionEngine

router = APIRouter(prefix="/api/v1/vision", tags=["Vision"], dependencies=[Depends(verify_api_key)])

ALLOWED_IMAGE_MIMES = {
    "image/png",
    "image/jpeg",
    "image/jpg",
    "image/webp",
    "image/bmp",
    "application/octet-stream",  # bazı eski istemciler için fallback; yine imdecode ile doğrulanır
}


def _read_and_decode_upload(upload: UploadFile) -> np.ndarray:
    settings = get_settings()
    content_type = (upload.content_type or "").lower().split(";")[0].strip()
    if content_type and content_type not in ALLOWED_IMAGE_MIMES:
        raise HTTPException(
            status_code=415,
            detail=f"Desteklenmeyen dosya türü ({content_type}). Yalnızca PNG, JPEG, WEBP veya BMP yükleyiniz.",
        )

    raw = upload.file.read(settings.max_upload_size_bytes + 1)
    if len(raw) == 0:
        raise HTTPException(status_code=400, detail="Boş görüntü dosyası gönderildi.")
    if len(raw) > settings.max_upload_size_bytes:
        max_mb = settings.max_upload_size_bytes // (1024 * 1024)
        raise HTTPException(
            status_code=413,
            detail=f"Görüntü boyutu sınırı ({max_mb} MB) aşıldı. Lütfen fotoğrafı sıkıştırıp tekrar gönderin.",
        )

    arr = np.frombuffer(raw, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise HTTPException(status_code=400, detail="Geçersiz veya bozuk görüntü dosyası formatı.")
    if img.shape[0] * img.shape[1] > 60_000_000:
        raise HTTPException(status_code=413, detail="Görüntü çözünürlüğü çok yüksek (max 60 MP).")
    return img


@router.post("/measure-dual-angle", response_model=DualAngleMeasureResponse)
def measure_dual_angle_endpoint(
    top_image: UploadFile = File(..., description="Aşama 1: 5x5 cm ArUco Marker ile Kuşbakışı / Üst Görsel"),
    side_image: UploadFile = File(..., description="Aşama 2: 5x5 cm ArUco Marker ile Profil / Yan Görsel"),
):
    """Senkron `def` -> FastAPI threadpool üzerinde çalışır, event loop'u bloklamaz (P1-3)."""
    settings = get_settings()
    top_bgr = _read_and_decode_upload(top_image)
    side_bgr = _read_and_decode_upload(side_image)
    engine = DualAngleDimensionEngine(
        marker_size_mm=settings.aruco_marker_size_mm,
        expected_marker_id=settings.expected_aruco_id,
        allow_unverified_fallback=settings.allow_unverified_fallback,
        max_edge_px=settings.max_image_edge_px,
    )
    try:
        measurement = engine.measure_dual_angle(top_bgr, side_bgr)
    except ValueError as exc:
        metrics.record_vision_failure()
        raise HTTPException(status_code=422, detail=str(exc))

    metrics.record_vision_success(measurement["confidence"], len(measurement["warnings"]))
    return measurement


@router.post("/scan-code", response_model=ScanCodeResponse)
def scan_barcode_or_qr_endpoint(
    image: UploadFile = File(..., description="Kamera ile çekilen Barkod (EAN-13) veya Koli QR görüntüsü"),
):
    img_bgr = _read_and_decode_upload(image)
    res = BarcodeAndQRService.decode_any_code_from_image(img_bgr)
    if not res["detected_code"]:
        raise HTTPException(
            status_code=422,
            detail="Görselde geçerli bir EAN-13 barkodu veya Koli QR kodu tespit edilemedi. Lütfen net odaklayarak tekrar çekin.",
        )
    return res


@router.get("/aruco-marker")
def get_printable_aruco_marker(
    marker_id: int = Query(0, ge=0, le=49),
    physical_mm: float = Query(50.0, ge=10.0, le=200.0, description="Siyah marker karesinin fiziksel kenar uzunluğu (mm)"),
    quiet_zone_mm: float = Query(10.0, ge=2.0, le=30.0, description="Dış beyaz çerçeve (mm)"),
    dpi: int = Query(300, ge=72, le=1200, description="Gömülecek baskı DPI değeri"),
    output_format: str = Query("png", alias="format", description="Çıktı formatı: png veya pdf"),
    size_px: int = Query(0, ge=0, le=2400, description="Geriye dönük uyumluluk parametresi (0 ise physical_mm+dpi kullanılır)"),
):
    """
    P0-2: Siyah dış kenarı tam `physical_mm` (varsayılan 50.0 mm) olan,
    beyaz quiet-zone'u dışarıya eklenmiş, DPI bilgisi gömülü PNG veya A4 PDF döner.
    """
    fmt = output_format.strip().lower()
    if fmt == "pdf":
        pdf_bytes = BarcodeAndQRService.generate_printable_aruco_pdf(
            marker_id=marker_id,
            physical_mm=physical_mm,
            quiet_zone_mm=quiet_zone_mm,
            dpi=dpi,
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="aruco_id{marker_id}_{int(physical_mm)}mm.pdf"'},
        )

    effective_dpi = dpi
    if size_px > 0:
        # Geriye dönük uyumluluk: size_px verildiyse physical_mm'e karşılık gelen DPI'ı hesapla
        effective_dpi = max(72, min(1200, int(round(size_px * 25.4 / physical_mm))))

    png_bytes, meta = BarcodeAndQRService.generate_printable_aruco_png(
        marker_id=marker_id,
        physical_mm=physical_mm,
        quiet_zone_mm=quiet_zone_mm,
        dpi=effective_dpi,
    )
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={
            "X-ArUco-Physical-MM": str(meta["actual_black_mm"]),
            "X-ArUco-DPI": str(meta["dpi"]),
            "X-ArUco-Black-PX": str(meta["black_side_px"]),
        },
    )
