"""
Görüntü işleme ve ArUco üretim uç noktaları (P0-1..P0-4, P1-3).
CPU-yoğun OpenCV işlemleri olay döngüsünü bloklamamak için senkron `def` (FastAPI threadpool) olarak tanımlanmıştır.
"""
from __future__ import annotations

from typing import Optional

import cv2
import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response

from app.core.config import get_settings
from app.core.metrics import metrics
from app.core.security import verify_api_key
from app.schemas.dtos import DualAngleMeasureResponse, LiveDetectResponse, ScanCodeResponse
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


@router.post("/live-detect", response_model=LiveDetectResponse)
def live_detect_endpoint(
    frame: UploadFile = File(..., description="Canlı kamera önizleme karesi (düşük çözünürlüklü JPEG)"),
    is_side_view: bool = Form(False),
    tap_x: Optional[float] = Form(None),
    tap_y: Optional[float] = Form(None),
    marker_on_product: bool = Form(True),
    expected_horiz_cm_1: Optional[float] = Form(None),
    expected_horiz_cm_2: Optional[float] = Form(None),
):
    """Canlı kamera ekranında ArUco (mavi) + ürün (yeşil) tespiti ve anlık cm tahmini."""
    settings = get_settings()
    frame_bgr = _read_and_decode_upload(frame)
    engine = DualAngleDimensionEngine(
        marker_size_mm=settings.aruco_marker_size_mm,
        expected_marker_id=settings.expected_aruco_id,
        allow_unverified_fallback=settings.allow_unverified_fallback,
        max_edge_px=720,
    )
    tap_norm = (tap_x, tap_y) if (tap_x is not None and tap_y is not None) else None
    exp_horiz = (
        (float(expected_horiz_cm_1), float(expected_horiz_cm_2))
        if (expected_horiz_cm_1 is not None and expected_horiz_cm_2 is not None and expected_horiz_cm_1 >= 1.5 and expected_horiz_cm_2 >= 1.5)
        else None
    )
    return engine.live_detect_frame(
        frame_bgr,
        is_side_view=is_side_view,
        tap_norm=tap_norm,
        marker_on_product=marker_on_product,
        expected_horiz_cm=exp_horiz,
    )


@router.post("/measure-dual-angle", response_model=DualAngleMeasureResponse)
def measure_dual_angle_endpoint(
    top_image: UploadFile = File(..., description="Aşama 1: 5x5 cm ArUco Marker ile Kuşbakışı / Üst Görsel"),
    side_image: UploadFile = File(..., description="Aşama 2: 5x5 cm ArUco Marker ile Profil / Yan Görsel"),
    top_tap_x: Optional[float] = Form(None),
    top_tap_y: Optional[float] = Form(None),
    top_preview_aspect: Optional[float] = Form(None),
    side_tap_x: Optional[float] = Form(None),
    side_tap_y: Optional[float] = Form(None),
    side_preview_aspect: Optional[float] = Form(None),
    top_marker_on_product: bool = Form(False),
    side_marker_on_product: bool = Form(False),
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
    top_tap = (top_tap_x, top_tap_y) if (top_tap_x is not None and top_tap_y is not None) else None
    side_tap = (side_tap_x, side_tap_y) if (side_tap_x is not None and side_tap_y is not None) else None
    try:
        measurement = engine.measure_dual_angle(
            top_bgr,
            side_bgr,
            top_tap_norm=top_tap,
            top_preview_aspect=top_preview_aspect,
            side_tap_norm=side_tap,
            side_preview_aspect=side_preview_aspect,
            top_marker_on_product=top_marker_on_product,
            side_marker_on_product=side_marker_on_product,
        )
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


@router.get("/aruco-kit")
def get_multi_size_aruco_kit_pdf(
    dpi: int = Query(300, ge=72, le=1200, description="Baskı DPI değeri"),
):
    """
    Tek A4 sayfada otomatik tanınan 3 boy ArUco kiti PDF'i döner:
    ID #0 = 50 mm (5×5 cm), ID #1 = 30 mm (3×3 cm), ID #2 = 20 mm (2×2 cm).
    """
    pdf_bytes = BarcodeAndQRService.generate_multi_size_aruco_kit_pdf(dpi=dpi)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="aruco_kit_50_30_20mm.pdf"'},
    )
