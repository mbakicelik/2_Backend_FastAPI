"""Pydantic DTO Şemaları (v1 ve v2 ConfigDict uyumlu, geriye dönük uyumlu sözleşme)."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

try:
    from pydantic import ConfigDict  # Pydantic v2

    class AppBaseModel(BaseModel):
        model_config = ConfigDict(from_attributes=True)
except ImportError:  # Pydantic v1

    class AppBaseModel(BaseModel):
        class Config:
            orm_mode = True


class DualAngleMeasureResponse(AppBaseModel):
    # Mevcut alanlar (geriye dönük uyumlu)
    width: float = Field(..., description="Ürün/Koli Genişliği (cm)")
    length: float = Field(..., description="Ürün/Koli Uzunluğu (cm)")
    height: float = Field(..., description="Ürün/Koli Yüksekliği (cm)")
    volume_cm3: float = Field(..., description="Hesaplanan Hacim (cm3)")
    detected_barcode: Optional[str] = Field(None, description="Üst/yan açıdan okunan EAN-13 barkodu")
    detected_label_code: Optional[str] = Field(None, description="Ürün etiketinden okunan barkod/QR/SKU ürün kodu")
    detected_product_name: Optional[str] = Field(None, description="Yapılandırılmış etiket QR'ından okunan ürün adı (varsa)")
    # P0-2 & P0-3 yeni güvenilirlik ve kalibrasyon alanları
    marker_detected: bool = Field(True, description="ArUco marker doğrulandı mı?")
    marker_id: int = Field(0, description="Tespit edilen ArUco marker ID")
    aruco_marker_id: int = Field(0, description="Geriye dönük uyumlu ArUco marker ID")
    marker_size_mm: float = Field(50.0, description="Hesaplamada kullanılan fiziksel marker boyutu (mm)")
    ppm_top: float = Field(..., description="Üst görsel piksel/mm katsayısı")
    ppm_side: float = Field(..., description="Yan görsel piksel/mm katsayısı")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Ölçüm güven skoru (0-1)")
    warnings: List[str] = Field(default_factory=list, description="Ölçüm kalite uyarıları")
    calibration_metrics: Dict[str, Any] = Field(default_factory=dict, description="Ayrıntılı kalibrasyon metrikleri")
    top_preview_base64: Optional[str] = Field(None, description="Üst görsel ölçüm doğrulama önizlemesi (JPEG base64)")
    side_preview_base64: Optional[str] = Field(None, description="Yan görsel ölçüm doğrulama önizlemesi (JPEG base64)")
    top_rectified_base64: Optional[str] = Field(None, description="Temiz rektifiye üst görsel (etkileşimli kutu düzeltme için)")
    side_rectified_base64: Optional[str] = Field(None, description="Temiz rektifiye yan görsel (etkileşimli kutu düzeltme için)")
    top_rectified_width_px: Optional[int] = Field(None, description="Rektifiye üst görsel genişliği (px)")
    top_rectified_height_px: Optional[int] = Field(None, description="Rektifiye üst görsel yüksekliği (px)")
    side_rectified_width_px: Optional[int] = Field(None, description="Rektifiye yan görsel genişliği (px)")
    side_rectified_height_px: Optional[int] = Field(None, description="Rektifiye yan görsel yüksekliği (px)")
    top_box_norm: Optional[List[float]] = Field(None, description="Üst görseldeki ürün kutusu [x0, y0, x1, y1] (0..1)")
    side_box_norm: Optional[List[float]] = Field(None, description="Yan görseldeki ürün kutusu [x0, y0, x1, y1] (0..1)")
    top_quad_norm: Optional[List[float]] = Field(None, description="Üst görseldeki 4 bağımsız köşe [x0,y0,x1,y1,x2,y2,x3,y3] (0..1)")
    side_quad_norm: Optional[List[float]] = Field(None, description="Yan görseldeki 4 bağımsız köşe [x0,y0,x1,y1,x2,y2,x3,y3] (0..1)")
    top_alt_quads_norm: List[List[float]] = Field(default_factory=list, description="Üst görsel için alternatif tespit adayları (en fazla 4)")
    side_alt_quads_norm: List[List[float]] = Field(default_factory=list, description="Yan görsel için alternatif tespit adayları (en fazla 4)")


class ScanCodeResponse(AppBaseModel):
    detected_code: Optional[str] = Field(None, description="Okunan EAN-13 Barkodu veya Koli QR Kodu")
    code_type: Optional[str] = Field(None, description="EAN13, BOX_QR veya QR")
    decoder_used: Optional[str] = Field(None, description="Kodu çözen motor (pyzbar, opencv_qr, opencv_barcode, internal_scanline)")


class LiveDetectResponse(AppBaseModel):
    marker_detected: bool = Field(False, description="Canlı karede ArUco marker bulundu mu?")
    marker_id: Optional[int] = Field(None, description="Tespit edilen ArUco ID")
    marker_quad_norm: Optional[List[float]] = Field(None, description="Önizleme karesinde mavi ArUco 4 köşe [x0,y0..x3,y3] (0..1)")
    product_detected: bool = Field(False, description="Canlı karede ürün bulundu mu?")
    product_quad_norm: Optional[List[float]] = Field(None, description="Önizleme karesinde yeşil ürün 4 köşe [x0,y0..x3,y3] (0..1)")
    product_polygon_norm: Optional[List[float]] = Field(None, description="Önizleme karesinde sadeleştirilmiş ürün kontur poligonu (0..1)")
    estimated_primary_cm: Optional[float] = Field(None, description="Üstte Genişlik (cm), Yanda Yükseklik (cm)")
    estimated_secondary_cm: Optional[float] = Field(None, description="Üstte Uzunluk (cm), Yanda Yatay (cm)")
    ppm: Optional[float] = Field(None, description="Piksel/mm ölçeği")
    confidence: float = Field(0.0, ge=0.0, le=1.0, description="Canlı tespit güveni")
    method: Optional[str] = Field(None, description="Kullanılan segmentasyon yöntemi")
    status_hint: str = Field("", description="Kamerada gösterilecek kısa rehber mesajı")


class ProductCreateRequest(AppBaseModel):
    product_code: Optional[str] = Field(None, max_length=50, description="Boş bırakılırsa etiketteki barkoddan veya ürün adından otomatik üretilir")
    product_name: str = Field(..., min_length=1, max_length=150)
    ean13: Optional[str] = Field(None, description="Boş bırakılırsa sistem 200-299 dahili önekli EAN-13 üretir")
    width: float = Field(..., gt=0, le=300)
    length: float = Field(..., gt=0, le=300)
    height: float = Field(..., gt=0, le=300)
    weight: Optional[float] = Field(None, ge=0)
    is_weight_constraint_active: bool = Field(True)


class ProductUpdateRequest(AppBaseModel):
    product_name: Optional[str] = Field(None, min_length=1, max_length=150)
    width: Optional[float] = Field(None, gt=0, le=300)
    length: Optional[float] = Field(None, gt=0, le=300)
    height: Optional[float] = Field(None, gt=0, le=300)
    weight: Optional[float] = Field(None, ge=0)
    is_active: Optional[bool] = Field(None)


class BoxTypeCreateRequest(AppBaseModel):
    type_code: str = Field(..., min_length=1, max_length=50)
    type_name: str = Field(..., min_length=1, max_length=100)
    width: float = Field(..., gt=0, le=500)
    length: float = Field(..., gt=0, le=500)
    height: float = Field(..., gt=0, le=500)
    max_weight_capacity: Optional[float] = Field(None, gt=0)
    is_active: bool = Field(True)


class BoxTypeUpdateRequest(AppBaseModel):
    type_name: Optional[str] = Field(None, min_length=1, max_length=100)
    width: Optional[float] = Field(None, gt=0, le=500)
    length: Optional[float] = Field(None, gt=0, le=500)
    height: Optional[float] = Field(None, gt=0, le=500)
    max_weight_capacity: Optional[float] = Field(None, gt=0)
    is_active: Optional[bool] = Field(None)


class StartBoxRequest(AppBaseModel):
    box_type_id: int = Field(..., gt=0)


class AddBoxItemRequest(AppBaseModel):
    ean13: str = Field(..., min_length=13, max_length=13)
    quantity: int = Field(..., gt=0)
    is_weight_constraint_active: bool = Field(
        True,
        description="Geriye dönük uyumluluk için tutulur; sunucu politikası (ENFORCE_WEIGHT_CONSTRAINT=true) ağırlık sınırını zorunlu kılar.",
    )


class RemoveBoxItemRequest(AppBaseModel):
    ean13: str = Field(..., min_length=13, max_length=13)
    quantity_to_remove: Optional[int] = Field(
        None, gt=0, description="None verilirse ürün koliden tamamen kaldırılır"
    )
