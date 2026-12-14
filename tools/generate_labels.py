"""
ArUco Kalibrasyon Belgesi (aruco.docx + aruco_marker_50mm.pdf + aruco_marker_50mm.png)
ve Örnek Barkod/QR Etiketleri Üretim Betiği (P0-2, P1-4).

Garanti:
- PNG görüntüsünün siyah ArUco karesi tam 50.0 ± 0.2 mm (300 DPI gömülü, 10 mm quiet-zone DIŞARI ekli).
- `aruco.docx` içine bu görsel `total_physical_mm` genişliğinde yerleştirilir; böylece Word'den
  %100 / Gerçek Boyut ile basıldığında siyah kare tam 50.0 mm çıkar.
- Sayfada 100 mm ölçek doğrulama cetveli ve "cetvelle siyah kareyi ölç: 50 mm" uyarısı yer alır.
"""
from __future__ import annotations

import io
import os
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Mm, Pt, RGBColor
from PIL import Image, ImageDraw, ImageFont

from app.services.barcode_service import BarcodeAndQRService


def _build_ruler_png(length_mm: float = 100.0, dpi: int = 300) -> bytes:
    """Tam 100.0 mm uzunluğunda (300 DPI) ölçek doğrulama cetveli PNG'si üretir."""
    pad_mm = 6.0
    total_w_mm = length_mm + 2 * pad_mm
    total_h_mm = 16.0
    w_px = int(round(total_w_mm / 25.4 * dpi))
    h_px = int(round(total_h_mm / 25.4 * dpi))
    pad_px = int(round(pad_mm / 25.4 * dpi))
    bar_px = int(round(length_mm / 25.4 * dpi))

    img = Image.new("RGB", (w_px, h_px), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    y_base = int(h_px * 0.52)
    draw.line([(pad_px, y_base), (pad_px + bar_px, y_base)], fill=(0, 0, 0), width=4)

    font = ImageFont.load_default()
    for tick_mm in range(0, int(length_mm) + 1, 5):
        x = pad_px + int(round((tick_mm / length_mm) * bar_px))
        if tick_mm % 50 == 0:
            th = int(h_px * 0.36)
            lw = 4
        elif tick_mm % 10 == 0:
            th = int(h_px * 0.24)
            lw = 3
        else:
            th = int(h_px * 0.14)
            lw = 2
        draw.line([(x, y_base - th), (x, y_base)], fill=(0, 0, 0), width=lw)
        if tick_mm in (0, 50, 100):
            draw.text((max(2, x - 14), y_base + 8), f"{tick_mm}mm", fill=(0, 0, 0), font=font)

    buf = io.BytesIO()
    img.save(buf, format="PNG", dpi=(dpi, dpi))
    return buf.getvalue()


def generate_aruco_docx(
    output_docx_path: str,
    marker_id: int = 0,
    physical_mm: float = 50.0,
    quiet_zone_mm: float = 10.0,
    dpi: int = 300,
) -> dict:
    png_bytes, meta = BarcodeAndQRService.generate_printable_aruco_png(
        marker_id=marker_id,
        physical_mm=physical_mm,
        quiet_zone_mm=quiet_zone_mm,
        dpi=dpi,
    )
    ruler_bytes = _build_ruler_png(length_mm=100.0, dpi=dpi)

    doc = Document()
    for section in doc.sections:
        section.page_width = Mm(210)
        section.page_height = Mm(297)
        section.top_margin = Inches(0.85)
        section.bottom_margin = Inches(0.85)
        section.left_margin = Inches(0.9)
        section.right_margin = Inches(0.9)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(11)
    normal_style.font.color.rgb = RGBColor(0x1F, 0x29, 0x33)

    # Başlık
    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_title.paragraph_format.space_after = Pt(4)
    r_title = p_title.add_run(f"ArUco Kalibrasyon Referans Kartı ({physical_mm:.1f} × {physical_mm:.1f} mm)")
    r_title.bold = True
    r_title.font.size = Pt(18)
    r_title.font.color.rgb = RGBColor(0x1E, 0x3A, 0x5F)

    p_sub = doc.add_paragraph()
    p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_sub.paragraph_format.space_after = Pt(12)
    r_sub = p_sub.add_run(f"Sözlük: DICT_5X5_50  |  Marker ID: {marker_id}  |  Baskı Çözünürlüğü: {dpi} DPI")
    r_sub.font.size = Pt(11)
    r_sub.font.color.rgb = RGBColor(0x47, 0x55, 0x69)

    # Uyarı kutusu (1x1 tablo, >= 10.5pt)
    tbl = doc.add_table(rows=1, cols=1)
    tbl.autofit = False
    cell = tbl.cell(0, 0)
    cell.width = Inches(6.4)
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="FEF3C7"/>')
    cell._tc.get_or_add_tcPr().append(shd)
    p_warn = cell.paragraphs[0]
    p_warn.paragraph_format.space_before = Pt(4)
    p_warn.paragraph_format.space_after = Pt(4)
    rw1 = p_warn.add_run("KRİTİK BASKI VE ÖLÇÜM TALİMATI: ")
    rw1.bold = True
    rw1.font.size = Pt(11)
    rw1.font.color.rgb = RGBColor(0x92, 0x40, 0x0E)
    rw2 = p_warn.add_run(
        f"Yazıcı ayarında ölçeği mutlaka '%100 / Gerçek Boyut (Actual Size)' seçiniz ('Sayfaya Sığdır' KAPALI). "
        f"Çıktıyı aldıktan sonra cetvelle YALNIZCA SİYAH KAREYİ ölçünüz: tam {physical_mm:.1f} mm olmalıdır. "
        "Etrafındaki beyaz boşluk (quiet zone) siyah kare ölçüsüne dahil değildir."
    )
    rw2.font.size = Pt(10.5)
    rw2.font.color.rgb = RGBColor(0x1F, 0x29, 0x33)

    # Ayırıcı paragraf
    p_sp = doc.add_paragraph()
    p_sp.paragraph_format.space_before = Pt(6)
    p_sp.paragraph_format.space_after = Pt(8)

    # Fiziksel olarak tam (physical_mm + 2*quiet_zone_mm) boyutlu marker görseli
    # Örn: 50.0 mm siyah kare + 2x10 mm beyaz boşluk = 70.038 mm toplam -> siyah kare = 50.038 mm!
    p_img = doc.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.paragraph_format.space_after = Pt(6)
    p_img.add_run().add_picture(io.BytesIO(png_bytes), width=Mm(meta["total_physical_mm"]))

    p_cap = doc.add_paragraph()
    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_cap.paragraph_format.space_after = Pt(14)
    r_cap = p_cap.add_run(
        f"Siyah kare dış kenarı: {meta['actual_black_mm']:.2f} mm × {meta['actual_black_mm']:.2f} mm  "
        f"(Toplam görsel: {meta['total_physical_mm']:.2f} mm, Quiet Zone: {quiet_zone_mm:.1f} mm)"
    )
    r_cap.bold = True
    r_cap.font.size = Pt(10)
    r_cap.font.color.rgb = RGBColor(0x1E, 0x3A, 0x5F)

    # 100 mm Ölçek Doğrulama Cetveli
    p_rtitle = doc.add_paragraph()
    p_rtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_rtitle.paragraph_format.space_after = Pt(4)
    rr = p_rtitle.add_run("Ölçek Doğrulama Cetveli (0 – 100 mm = Tam 10.0 cm)")
    rr.bold = True
    rr.font.size = Pt(11)

    p_ruler = doc.add_paragraph()
    p_ruler.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_ruler.paragraph_format.space_after = Pt(12)
    p_ruler.add_run().add_picture(io.BytesIO(ruler_bytes), width=Mm(112.0))

    # Çekim Koplanarite Kuralı (P0-4)
    p_rule_h = doc.add_paragraph()
    p_rule_h.paragraph_format.space_before = Pt(6)
    p_rule_h.paragraph_format.space_after = Pt(4)
    rrh = p_rule_h.add_run("Çekim Kuralları (Doğru Ölçüm İçin)")
    rrh.bold = True
    rrh.font.size = Pt(12)
    rrh.font.color.rgb = RGBColor(0x1E, 0x3A, 0x5F)

    rules = [
        "Üst (kuşbakışı) çekimde kartı ürünün ÜST yüzeyiyle aynı yükseklik düzlemine yerleştiriniz (paralaks hatasını önler).",
        "Yan (profil) çekimde kartı ürünün ön yüzüyle aynı derinlikte ve zemin hizasında dik tutunuz.",
        "Kart ile ürün arasında yeterli kontrast için tercihen mat ve düz bir zemin kullanınız.",
        "Baskı sonrası siyah kare 50.0 ± 0.5 mm dışında çıkarsa yazıcı ölçeğini düzeltip yeniden basınız veya ARUCO_MARKER_SIZE_MM değerini güncelleyiniz.",
    ]
    for item in rules:
        pb = doc.add_paragraph(style="List Bullet")
        pb.paragraph_format.space_before = Pt(1)
        pb.paragraph_format.space_after = Pt(3)
        rb = pb.add_run(item)
        rb.font.size = Pt(11)

    doc.save(output_docx_path)
    return meta


def main() -> None:
    base = Path(__file__).resolve().parent.parent
    aruco_dir = base / "assets" / "aruco"
    aruco_dir.mkdir(parents=True, exist_ok=True)

    png_bytes, meta = BarcodeAndQRService.generate_printable_aruco_png(0, 50.0, 10.0, 300)
    (aruco_dir / "aruco_marker_5x5cm.png").write_bytes(png_bytes)

    pdf_bytes = BarcodeAndQRService.generate_printable_aruco_pdf(0, 50.0, 10.0, 300)
    (aruco_dir / "aruco_marker_50mm.pdf").write_bytes(pdf_bytes)

    docx_meta = generate_aruco_docx(str(aruco_dir / "aruco.docx"), 0, 50.0, 10.0, 300)
    print(f"[OK] {aruco_dir} içine aruco.docx, aruco_marker_50mm.pdf ve aruco_marker_5x5cm.png üretildi: {docx_meta}")

    out_dir = base / "uretilen_kodlar"
    out_dir.mkdir(exist_ok=True)
    (out_dir / "ARUCO_5X5_CM_MARKER_ID0.png").write_bytes(png_bytes)
    for ean, name in [
        ("2001234560016", "Endustriyel Sensor Modulu"),
        ("2001234560023", "Agir Hizmet Fren Balata"),
        ("2001234560030", "Koruyucu Yuzey Spreyi"),
    ]:
        (out_dir / f"URUN_BARKOD_{ean}.png").write_bytes(
            BarcodeAndQRService.generate_ean13_label_png(ean, name)
        )
    for qr, btype in [("BOX-20261124-M0001", "KOLI-M-01"), ("BOX-20261124-L0002", "KOLI-L-01")]:
        (out_dir / f"KOLI_QR_{qr}.png").write_bytes(
            BarcodeAndQRService.generate_box_qr_label_png(qr, btype)
        )
    print(f"[OK] Örnek etiketler {out_dir} içine üretildi.")


if __name__ == "__main__":
    main()
