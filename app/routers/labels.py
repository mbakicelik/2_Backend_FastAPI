"""Koli QR ve Ürün EAN-13 etiket basma/indirme uç noktaları (P1-4)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from app.core.security import verify_api_key
from app.services.barcode_service import BarcodeAndQRService

router = APIRouter(prefix="/api/v1/labels", tags=["Labels"], dependencies=[Depends(verify_api_key)])


@router.get("/box/{box_qr}.png")
def get_box_qr_label_png(
    box_qr: str,
    box_type_code: str = Query("", description="Opsiyonel koli tipi kodu"),
):
    png = BarcodeAndQRService.generate_box_qr_label_png(box_qr=box_qr, box_type_code=box_type_code)
    return Response(content=png, media_type="image/png")


@router.get("/box/{box_qr}.pdf")
def get_box_qr_label_pdf(
    box_qr: str,
    box_type_code: str = Query("", description="Opsiyonel koli tipi kodu"),
):
    png = BarcodeAndQRService.generate_box_qr_label_png(box_qr=box_qr, box_type_code=box_type_code)
    pdf = BarcodeAndQRService.generate_label_pdf(png, title=f"Koli QR {box_qr}", width_mm=70.0, height_mm=80.0)
    return Response(content=pdf, media_type="application/pdf")


@router.get("/product/{ean13}.png")
def get_product_ean13_label_png(
    ean13: str,
    product_name: str = Query("", description="Opsiyonel ürün adı"),
):
    if not BarcodeAndQRService.validate_ean13(ean13):
        raise HTTPException(status_code=400, detail=f"Geçersiz EAN-13 barkodu: {ean13}")
    png = BarcodeAndQRService.generate_ean13_label_png(ean13=ean13, product_name=product_name)
    return Response(content=png, media_type="image/png")


@router.get("/product/{ean13}.pdf")
def get_product_ean13_label_pdf(
    ean13: str,
    product_name: str = Query("", description="Opsiyonel ürün adı"),
):
    if not BarcodeAndQRService.validate_ean13(ean13):
        raise HTTPException(status_code=400, detail=f"Geçersiz EAN-13 barkodu: {ean13}")
    png = BarcodeAndQRService.generate_ean13_label_png(ean13=ean13, product_name=product_name)
    pdf = BarcodeAndQRService.generate_label_pdf(png, title=f"EAN-13 {ean13}", width_mm=80.0, height_mm=45.0)
    return Response(content=pdf, media_type="application/pdf")
