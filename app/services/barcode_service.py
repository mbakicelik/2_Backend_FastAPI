"""
Barkod (EAN-13), Koli QR (BOX-YYYYMMDD-XXXXX) ve Fiziksel Boyutlu ArUco Marker
Üretim / Çözümleme Servisi.

Notlar:
- P0-2: ArUco marker siyah dış kenarı tam olarak istenen fiziksel mm değerindedir
  (varsayılan 50.0 mm). Beyaz quiet-zone çerçevesi dışarıya eklenir, marker
  boyutundan eksiltilmez; PNG'ye gerçek DPI metadata gömülür.
- P1-4: Dahili ürün barkodları için GS1 iç kullanım aralığı (200-299, varsayılan 200)
  kullanılır. Çözücü zinciri loglanır ve hangi çözücünün bulduğu döndürülür.
"""
from __future__ import annotations

import datetime
import hashlib
import io
import logging
import random
import re
import string
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger("smart_warehouse_backend.barcode")

MM_PER_INCH = 25.4
_PYZBAR_AVAILABLE: Optional[bool] = None
_TR_ASCII_MAP = str.maketrans({
    "ç": "C", "Ç": "C",
    "ğ": "G", "Ğ": "G",
    "ı": "I", "İ": "I",
    "ö": "O", "Ö": "O",
    "ş": "S", "Ş": "S",
    "ü": "U", "Ü": "U",
})


class BarcodeAndQRService:
    """
    EAN-13 sağlama basamağı (Modulo-10 checksum) hesaplama, doğrulama,
    dahili tekil EAN-13 üretimi (200-299 GS1 iç kullanım öneki), Koli QR kodu
    üretimi/okuması ve fiziksel ölçüsü doğrulanmış ArUco / etiket üretimi.
    """

    L_CODES = {
        "0": "0001101", "1": "0011001", "2": "0010011", "3": "0111101", "4": "0100011",
        "5": "0110001", "6": "0101111", "7": "0111011", "8": "0110111", "9": "0001011",
    }
    G_CODES = {
        "0": "0100111", "1": "0110011", "2": "0011011", "3": "0100001", "4": "0011101",
        "5": "0111001", "6": "0000101", "7": "0010001", "8": "0001001", "9": "0010111",
    }
    R_CODES = {
        "0": "1110010", "1": "1100110", "2": "1101100", "3": "1000010", "4": "1011100",
        "5": "1001110", "6": "1010000", "7": "1000100", "8": "1001000", "9": "1110100",
    }
    FIRST_DIGIT_PARITY = {
        "0": "LLLLLL", "1": "LLGLGG", "2": "LLGGLG", "3": "LLGGGL", "4": "LGLLGG",
        "5": "LGGLLG", "6": "LGGGLL", "7": "LGLGLG", "8": "LGLGGL", "9": "LGGLGL",
    }

    @staticmethod
    def calculate_ean13_checksum(first_12_digits: str) -> int:
        if len(first_12_digits) != 12 or not first_12_digits.isdigit():
            raise ValueError("EAN-13 sağlama basamağı hesabı için tam 12 rakam gereklidir.")
        total = 0
        for idx, ch in enumerate(first_12_digits):
            digit = int(ch)
            weight = 1 if (idx % 2 == 0) else 3
            total += digit * weight
        remainder = total % 10
        return (10 - remainder) % 10

    @classmethod
    def validate_ean13(cls, ean13: str) -> bool:
        if not ean13 or len(ean13) != 13 or not ean13.isdigit():
            return False
        expected_check = cls.calculate_ean13_checksum(ean13[:12])
        return int(ean13[12]) == expected_check

    @classmethod
    def generate_ean13(
        cls,
        country_prefix: str = "200",
        existing_set: Optional[set] = None,
    ) -> str:
        """
        Tekil EAN-13 üretir.
        Varsayılan önek GS1 iç kullanım (in-store / restricted circulation) aralığı olan
        '200' (200-299) olarak seçilmiştir; gerçek ticari GS1 869 kodlarıyla çakışmaz.
        """
        if not country_prefix or not country_prefix.isdigit() or len(country_prefix) > 11:
            country_prefix = "200"
        remaining_len = 12 - len(country_prefix)
        for _ in range(1000):
            random_body = "".join(random.choices(string.digits, k=remaining_len))
            first_12 = f"{country_prefix}{random_body}"
            check_digit = cls.calculate_ean13_checksum(first_12)
            candidate = f"{first_12}{check_digit}"
            if existing_set is None or candidate not in existing_set:
                return candidate
        raise RuntimeError("Tekil EAN-13 üretilemedi.")

    @staticmethod
    def generate_box_qr_code(
        target_date: Optional[datetime.date] = None,
        sequence_or_token: Optional[str] = None,
    ) -> str:
        dt = target_date or datetime.date.today()
        date_part = dt.strftime("%Y%m%d")
        if sequence_or_token and len(sequence_or_token) == 5:
            suffix = sequence_or_token.upper()
        else:
            suffix = "".join(random.choices(string.ascii_uppercase + string.digits, k=5))
        return f"BOX-{date_part}-{suffix}"

    @staticmethod
    def _normalize_tr_ascii(text: str) -> str:
        translated = (text or "").translate(_TR_ASCII_MAP)
        nfkd = unicodedata.normalize("NFKD", translated)
        ascii_only = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
        return ascii_only.upper()

    @classmethod
    def extract_label_info(cls, raw_text: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
        """
        Etiketteki QR/barkod metninden ürün kodu ve (varsa) ürün adını ayrıştırır.
        Desteklenen biçimler:
        - Anahtar-değer (CODE:ABC-12;NAME:Sensör, KOD=..., SKU:...)
        - Düz alfanümerik ürün kodu / SKU / barkod
        """
        text = (raw_text or "").strip()
        if not text:
            return None, None

        extracted_code: Optional[str] = None
        extracted_name: Optional[str] = None

        code_match = re.search(
            r"(?:SKU|KOD|CODE|PRD|REF|MODEL|URUN_KODU|PRODUCT_CODE)\s*[:=]\s*([A-Za-z0-9._/-]{2,40})",
            text,
            flags=re.IGNORECASE,
        )
        if code_match:
            extracted_code = code_match.group(1).strip().upper()

        name_match = re.search(
            r"(?:NAME|AD|URUN|PRODUCT|PRODUCT_NAME|TITLE)\s*[:=]\s*([^;|\n\r]{2,120})",
            text,
            flags=re.IGNORECASE,
        )
        if name_match:
            extracted_name = name_match.group(1).strip()

        if extracted_code:
            return extracted_code[:50], extracted_name

        # Düz barkod veya tek satırlık SKU kodu (URL değilse)
        if len(text) <= 50 and not re.match(r"^https?://", text, flags=re.IGNORECASE):
            cleaned = re.sub(r"\s+", "-", text).strip("-")
            if cleaned and re.match(r"^[A-Za-z0-9._/-]{2,50}$", cleaned):
                return cleaned.upper(), extracted_name

        return None, extracted_name

    @classmethod
    def generate_product_code_from_name(
        cls,
        product_name: str,
        existing_set: Optional[set] = None,
    ) -> str:
        """
        Etikette ürün kodu yoksa ürün adından anlamlı, okunabilir ve tutarlı bir ürün kodu üretir.
        Örnekler:
        - 'Sensör Kutusu' -> 'SEN-KUT-482'
        - 'Bosch Matkap 500W' -> 'BOS-MAT-500W'
        - 'Su Şişesi 500ml' -> 'SU-SIS-500ML'
        """
        norm = cls._normalize_tr_ascii(product_name)
        tokens = re.findall(r"[A-Z0-9]+", norm)
        if not tokens:
            base = "PRD"
            digest = hashlib.sha1(b"PRD").hexdigest()
            num = int(digest[:4], 16) % 900 + 100
            candidate = f"{base}-{num}"
        else:
            word_parts: List[str] = []
            spec_part: Optional[str] = None
            for tok in tokens:
                has_digit = any(c.isdigit() for c in tok)
                if has_digit and spec_part is None and len(tok) <= 8:
                    spec_part = tok
                elif not has_digit and len(word_parts) < 2:
                    stem = tok[:4] if len(tokens) == 1 else tok[:3]
                    word_parts.append(stem)
                elif len(word_parts) < 2 and len(tok) <= 6:
                    word_parts.append(tok)

            if not word_parts:
                word_parts = [tokens[0][:6]]

            digest = hashlib.sha1(norm.encode("utf-8")).hexdigest()
            num3 = int(digest[:4], 16) % 900 + 100
            if spec_part:
                candidate = f"{'-'.join(word_parts)}-{spec_part}"
            else:
                candidate = f"{'-'.join(word_parts)}-{num3}"

        candidate = candidate[:45]
        if existing_set is None or candidate not in existing_set:
            return candidate

        for idx in range(2, 1000):
            alt = f"{candidate[:40]}-{idx}"
            if alt not in existing_set:
                return alt
        return f"{candidate[:36]}-{random.randint(1000, 9999)}"

    # ------------------------------------------------------------------
    # P0-2: TEK KAYNAK FİZİKSEL BOYUTLU ARUCO MARKER ÜRETİCİ (PNG & PDF)
    # ------------------------------------------------------------------
    @staticmethod
    def render_aruco_marker_bgr(marker_id: int = 0, side_px: int = 150) -> np.ndarray:
        """
        OpenCV DICT_5X5_50 sözlüğünden yalnızca SİYAH marker karesini (quiet-zone'suz)
        `side_px x side_px` piksel olarak üretir.
        """
        if not (0 <= marker_id <= 49):
            raise ValueError("DICT_5X5_50 için marker_id 0 ile 49 arasında olmalıdır.")
        if side_px < 21:
            raise ValueError("side_px en az 21 piksel olmalıdır.")

        if hasattr(cv2, "aruco"):
            aruco_dict = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_5X5_50)
            if hasattr(cv2.aruco, "generateImageMarker"):
                gray_marker = cv2.aruco.generateImageMarker(aruco_dict, marker_id, side_px)
            else:
                gray_marker = cv2.aruco.drawMarker(aruco_dict, marker_id, side_px)
            return cv2.cvtColor(gray_marker, cv2.COLOR_GRAY2BGR)

        grid = np.zeros((7, 7), dtype=np.uint8)
        pattern_5x5 = np.array([
            [1, 0, 1, 1, 0],
            [0, 1, 0, 0, 1],
            [1, 1, 0, 1, 0],
            [0, 0, 1, 0, 1],
            [1, 0, 1, 1, 1],
        ], dtype=np.uint8) * 255
        grid[1:6, 1:6] = pattern_5x5
        resized = cv2.resize(grid, (side_px, side_px), interpolation=cv2.INTER_NEAREST)
        return cv2.cvtColor(resized, cv2.COLOR_GRAY2BGR)

    @classmethod
    def generate_printable_aruco_png(
        cls,
        marker_id: int = 0,
        physical_mm: float = 50.0,
        quiet_zone_mm: float = 10.0,
        dpi: int = 300,
    ) -> Tuple[bytes, Dict[str, Any]]:
        """
        SİYAH dış kenarı tam `physical_mm x physical_mm` olacak şekilde
        (beyaz quiet-zone DIŞARI eklenmiş, DPI bilgisi gömülü) PNG üretir.
        """
        if physical_mm < 10.0 or physical_mm > 200.0:
            raise ValueError("physical_mm 10.0 ile 200.0 mm arasında olmalıdır.")
        if dpi < 72 or dpi > 1200:
            raise ValueError("dpi 72 ile 1200 arasında olmalıdır.")

        marker_px = int(round((physical_mm / MM_PER_INCH) * dpi))
        quiet_px = int(round((quiet_zone_mm / MM_PER_INCH) * dpi))

        marker_bgr = cls.render_aruco_marker_bgr(marker_id=marker_id, side_px=marker_px)
        padded_bgr = cv2.copyMakeBorder(
            marker_bgr, quiet_px, quiet_px, quiet_px, quiet_px,
            cv2.BORDER_CONSTANT, value=(255, 255, 255),
        )
        rgb = cv2.cvtColor(padded_bgr, cv2.COLOR_BGR2RGB)
        pil_img = Image.fromarray(rgb)

        buf = io.BytesIO()
        pil_img.save(buf, format="PNG", dpi=(dpi, dpi))
        total_px = marker_px + 2 * quiet_px
        actual_black_mm = (marker_px / dpi) * MM_PER_INCH
        actual_total_mm = (total_px / dpi) * MM_PER_INCH

        meta = {
            "marker_id": marker_id,
            "dictionary": "DICT_5X5_50",
            "requested_physical_mm": physical_mm,
            "actual_black_mm": round(actual_black_mm, 3),
            "quiet_zone_mm": quiet_zone_mm,
            "total_physical_mm": round(actual_total_mm, 3),
            "dpi": dpi,
            "black_side_px": marker_px,
            "quiet_zone_px": quiet_px,
            "total_side_px": total_px,
        }
        return buf.getvalue(), meta

    @classmethod
    def generate_printable_aruco_pdf(
        cls,
        marker_id: int = 0,
        physical_mm: float = 50.0,
        quiet_zone_mm: float = 10.0,
        dpi: int = 300,
    ) -> bytes:
        """
        Yazıcıdan '%100 / Gerçek Boyut' ile basıldığında siyah karesi tam `physical_mm`
        olan, ölçek doğrulama cetveli içeren A4 PDF belgesi üretir.
        """
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import mm as rl_mm
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas

        png_bytes, meta = cls.generate_printable_aruco_png(
            marker_id=marker_id,
            physical_mm=physical_mm,
            quiet_zone_mm=quiet_zone_mm,
            dpi=dpi,
        )
        total_mm = meta["total_physical_mm"]

        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=A4)
        page_w, page_h = A4

        c.setTitle(f"ArUco Marker ID={marker_id} ({physical_mm:.1f}x{physical_mm:.1f} mm)")
        c.setFont("Helvetica-Bold", 15)
        c.drawCentredString(
            page_w / 2.0,
            page_h - 25 * rl_mm,
            f"ArUco Kalibrasyon Referans Karti (DICT_5X5_50, ID={marker_id})",
        )

        c.setFont("Helvetica", 10.5)
        instructions = [
            f"1. Yazici olcek ayarini mutlaka '%100 / Gercek Boyut (Actual Size)' seciniz (Sigdir/Fit KAPALI).",
            f"2. Baski sonrasinda cetvelle YALNIZCA SIYAH KARENIN dis kenarini olcunuz: tam {physical_mm:.1f} mm olmalidir.",
            "3. Beyaz cerceve (quiet zone) olcume dahil degildir; etrafindan en az 10 mm beyaz bosluk birakarak kesiniz.",
            "4. Ust cekimde marker'i urunun UST yuzeyiyle ayni duzleme (koplanar) yerlestiriniz.",
        ]
        y_cursor = page_h - 36 * rl_mm
        for line in instructions:
            c.drawString(20 * rl_mm, y_cursor, line)
            y_cursor -= 6.5 * rl_mm

        # Marker görselini gerçek fiziksel boyutunda (total_mm x total_mm) çiz
        img_x = (page_w - total_mm * rl_mm) / 2.0
        img_y = page_h - 145 * rl_mm
        c.drawImage(
            ImageReader(io.BytesIO(png_bytes)),
            img_x,
            img_y,
            width=total_mm * rl_mm,
            height=total_mm * rl_mm,
            preserveAspectRatio=True,
            mask=None,
        )

        # Kesim çerçevesi (kesikli çizgi)
        c.saveState()
        c.setDash(3, 3)
        c.setLineWidth(0.5)
        c.rect(img_x, img_y, total_mm * rl_mm, total_mm * rl_mm)
        c.restoreState()

        # Ölçek doğrulama cetveli (100 mm ve physical_mm işareti)
        bar_y = img_y - 28 * rl_mm
        bar_x = (page_w - 100 * rl_mm) / 2.0
        c.setLineWidth(1.2)
        c.line(bar_x, bar_y, bar_x + 100 * rl_mm, bar_y)
        for tick_mm in range(0, 101, 10):
            tx = bar_x + tick_mm * rl_mm
            tick_h = 5 * rl_mm if tick_mm % 50 == 0 else 3 * rl_mm
            c.line(tx, bar_y, tx, bar_y + tick_h)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(bar_x, bar_y - 5 * rl_mm, "0 mm")
        c.drawCentredString(bar_x + 50 * rl_mm, bar_y - 5 * rl_mm, "50 mm")
        c.drawRightString(bar_x + 100 * rl_mm, bar_y - 5 * rl_mm, "100 mm")
        c.setFont("Helvetica", 9)
        c.drawCentredString(
            page_w / 2.0,
            bar_y - 12 * rl_mm,
            "Olcek Dogrulama Cetveli: 0-100 mm cizgisi cetvelde tam 10.0 cm olmalidir.",
        )

        c.showPage()
        c.save()
        return buf.getvalue()

    @classmethod
    def generate_multi_size_aruco_kit_pdf(cls, dpi: int = 300) -> bytes:
        """
        Tek A4 sayfada 3 otomatik tanınan ArUco kalibrasyon kartı (ID #0=50mm, ID #1=30mm, ID #2=20mm)
        + 100 mm doğrulama cetveli içeren baskı kiti PDF'i üretir.
        """
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import mm as rl_mm
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas

        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=A4)
        page_w, page_h = A4

        c.setTitle("ArUco Coklu Boyut Kalibrasyon Kiti (50mm / 30mm / 20mm)")
        c.setFont("Helvetica-Bold", 15)
        c.drawCentredString(
            page_w / 2.0,
            page_h - 22 * rl_mm,
            "Akilli Depo - Otomatik Taninan ArUco Kalibrasyon Kiti",
        )
        c.setFont("Helvetica", 10)
        notes = [
            "1. Yazicida '%100 / Gercek Boyut (Actual Size)' seciniz (Sayfaya Sigdir KAPALI).",
            "2. Her kartin ID numarasi farklidir; uygulama kutudaki kartin boyutunu OTOMATIK tanir:",
            "   - ID #0 = 5x5 cm (50 mm, buyuk koliler)  |  ID #1 = 3x3 cm (30 mm, standart)  |  ID #2 = 2x2 cm (20 mm, ince/kucuk kutular)",
            "3. Kesikli cizgiden kesip siyah kareyi cetvelle kontrol ediniz (beyaz cerceve olcume dahil degildir).",
        ]
        y_cur = page_h - 32 * rl_mm
        for line in notes:
            c.drawString(16 * rl_mm, y_cur, line)
            y_cur -= 5.8 * rl_mm

        specs = [
            (0, 50.0, 8.0, "ID #0 - 5x5 cm (50 mm)", "Buyuk koliler / Ust cekim"),
            (1, 30.0, 5.0, "ID #1 - 3x3 cm (30 mm)", "Orta & ince kutular (onerilen)"),
            (2, 20.0, 4.0, "ID #2 - 2x2 cm (20 mm)", "Cok ince yan profiller"),
        ]

        # Kart 0 (50 mm) üstte ortada; Kart 1 (30 mm) ve Kart 2 (20 mm) altta yan yana
        placements = [
            (specs[0], page_w / 2.0, page_h - 102 * rl_mm),
            (specs[1], page_w * 0.31, page_h - 188 * rl_mm),
            (specs[2], page_w * 0.70, page_h - 188 * rl_mm),
        ]

        for (m_id, phys_mm, qz_mm, title, sub), cx, cy in placements:
            png_bytes, meta = cls.generate_printable_aruco_png(
                marker_id=m_id,
                physical_mm=phys_mm,
                quiet_zone_mm=qz_mm,
                dpi=dpi,
            )
            tot_mm = meta["total_physical_mm"]
            ix = cx - (tot_mm * rl_mm) / 2.0
            iy = cy - (tot_mm * rl_mm) / 2.0
            c.drawImage(
                ImageReader(io.BytesIO(png_bytes)),
                ix,
                iy,
                width=tot_mm * rl_mm,
                height=tot_mm * rl_mm,
                preserveAspectRatio=True,
                mask=None,
            )
            c.saveState()
            c.setDash(3, 3)
            c.setLineWidth(0.5)
            c.rect(ix, iy, tot_mm * rl_mm, tot_mm * rl_mm)
            c.restoreState()

            c.setFont("Helvetica-Bold", 10.5)
            c.drawCentredString(cx, iy - 6.5 * rl_mm, title)
            c.setFont("Helvetica", 9)
            c.drawCentredString(cx, iy - 11.5 * rl_mm, sub)

        # 100 mm ölçek doğrulama cetveli
        bar_y = 32 * rl_mm
        bar_x = (page_w - 100 * rl_mm) / 2.0
        c.setLineWidth(1.2)
        c.line(bar_x, bar_y, bar_x + 100 * rl_mm, bar_y)
        for tick_mm in range(0, 101, 10):
            tx = bar_x + tick_mm * rl_mm
            tick_h = 5 * rl_mm if tick_mm % 50 == 0 else 3 * rl_mm
            c.line(tx, bar_y, tx, bar_y + tick_h)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(bar_x, bar_y - 5 * rl_mm, "0 mm")
        c.drawCentredString(bar_x + 50 * rl_mm, bar_y - 5 * rl_mm, "50 mm")
        c.drawRightString(bar_x + 100 * rl_mm, bar_y - 5 * rl_mm, "100 mm")
        c.setFont("Helvetica", 9)
        c.drawCentredString(
            page_w / 2.0,
            bar_y - 12 * rl_mm,
            "Olcek Dogrulama Cetveli: 0-100 mm cizgisi cetvelde tam 10.0 cm olmalidir.",
        )

        c.showPage()
        c.save()
        return buf.getvalue()

    # ------------------------------------------------------------------
    # P1-4: BARKOD (EAN-13) VE KOLİ QR ETİKET ÜRETİCİLERİ (PNG & PDF)
    # ------------------------------------------------------------------
    @classmethod
    def encode_ean13_bits(cls, ean13: str) -> str:
        if not cls.validate_ean13(ean13):
            raise ValueError(f"Geçersiz EAN-13: {ean13}")
        first = ean13[0]
        left_digits = ean13[1:7]
        right_digits = ean13[7:13]
        parity_pattern = cls.FIRST_DIGIT_PARITY[first]

        bits = ["101"]
        for digit, parity in zip(left_digits, parity_pattern):
            bits.append(cls.L_CODES[digit] if parity == "L" else cls.G_CODES[digit])
        bits.append("01010")
        for digit in right_digits:
            bits.append(cls.R_CODES[digit])
        bits.append("101")
        return "".join(bits)

    @classmethod
    def render_ean13_barcode_patch(
        cls, ean13: str, module_px: int = 3, height_px: int = 90, quiet_zone_modules: int = 9
    ) -> np.ndarray:
        bit_string = cls.encode_ean13_bits(ean13)
        total_modules = len(bit_string) + 2 * quiet_zone_modules
        width_px = total_modules * module_px
        patch = np.full((height_px, width_px, 3), 255, dtype=np.uint8)

        margin_y = max(6, height_px // 10)
        for i, bit in enumerate(bit_string):
            if bit == "1":
                x0 = (quiet_zone_modules + i) * module_px
                x1 = x0 + module_px
                patch[margin_y : height_px - margin_y, x0:x1] = (0, 0, 0)
        return patch

    @classmethod
    def generate_ean13_label_png(
        cls,
        ean13: str,
        product_name: str = "",
        module_px: int = 4,
        dpi: int = 300,
    ) -> bytes:
        """Basılabilir EAN-13 ürün barkod etiketi PNG olarak üretir."""
        patch_bgr = cls.render_ean13_barcode_patch(ean13, module_px=module_px, height_px=140, quiet_zone_modules=10)
        patch_rgb = cv2.cvtColor(patch_bgr, cv2.COLOR_BGR2RGB)
        ph, pw = patch_rgb.shape[:2]

        header_h = 36 if product_name else 16
        footer_h = 36
        canvas_img = Image.new("RGB", (pw, ph + header_h + footer_h), (255, 255, 255))
        canvas_img.paste(Image.fromarray(patch_rgb), (0, header_h))

        draw = ImageDraw.Draw(canvas_img)
        font = ImageFont.load_default()
        if product_name:
            title = product_name[:42]
            draw.text((12, 10), title, fill=(0, 0, 0), font=font)
        human_ean = f"{ean13[0]}  {ean13[1:7]}  {ean13[7:13]}"
        draw.text((pw // 2 - 60, header_h + ph + 8), human_ean, fill=(0, 0, 0), font=font)

        buf = io.BytesIO()
        canvas_img.save(buf, format="PNG", dpi=(dpi, dpi))
        return buf.getvalue()

    @classmethod
    def generate_box_qr_label_png(
        cls,
        box_qr: str,
        box_type_code: str = "",
        size_px: int = 420,
        dpi: int = 300,
    ) -> bytes:
        """
        Basılabilir Koli QR etiketi PNG üretir.
        Önce `qrcode` kütüphanesini, yoksa `reportlab.graphics.barcode.qr.QrCodeWidget`
        ile vektör matrisi okuyup yüksek kontrastlı PNG çizer.
        """
        qr_img: Optional[Image.Image] = None
        try:
            import qrcode  # type: ignore

            qr = qrcode.QRCode(border=4, box_size=10)
            qr.add_data(box_qr)
            qr.make(fit=True)
            qr_img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
            qr_img = qr_img.resize((size_px, size_px), Image.NEAREST)
        except Exception:
            qr_img = cls._render_qr_via_reportlab(box_qr, size_px=size_px)

        footer_h = 56
        label = Image.new("RGB", (size_px, size_px + footer_h), (255, 255, 255))
        label.paste(qr_img, (0, 0))
        draw = ImageDraw.Draw(label)
        font = ImageFont.load_default()
        draw.text((16, size_px + 10), f"KOLI QR: {box_qr}", fill=(0, 0, 0), font=font)
        if box_type_code:
            draw.text((16, size_px + 30), f"Tip: {box_type_code}", fill=(40, 40, 40), font=font)

        buf = io.BytesIO()
        label.save(buf, format="PNG", dpi=(dpi, dpi))
        return buf.getvalue()

    @staticmethod
    def _render_qr_via_reportlab(data: str, size_px: int = 420) -> Image.Image:
        """reportlab QrCodeWidget matrisinden harici bağımlılıksız net QR PNG üretir."""
        from reportlab.graphics.barcode.qr import QrCodeWidget

        widget = QrCodeWidget(data)
        qr_obj = widget.qr
        if qr_obj.getModuleCount() == 0:
            qr_obj.make()
        n = qr_obj.getModuleCount()
        quiet = 4
        total_modules = n + 2 * quiet
        scale = max(2, size_px // total_modules)
        grid = np.full((total_modules, total_modules), 255, dtype=np.uint8)
        for r in range(n):
            for c in range(n):
                if qr_obj.isDark(r, c):
                    grid[r + quiet, c + quiet] = 0
        resized = cv2.resize(
            grid,
            (total_modules * scale, total_modules * scale),
            interpolation=cv2.INTER_NEAREST,
        )
        img = Image.fromarray(resized).convert("RGB")
        if img.size != (size_px, size_px):
            img = img.resize((size_px, size_px), Image.NEAREST)
        return img

    @classmethod
    def generate_label_pdf(cls, png_bytes: bytes, title: str, width_mm: float = 80.0, height_mm: float = 50.0) -> bytes:
        """Etiket PNG'sini belirtilen fiziksel mm ölçülerinde PDF'e gömer."""
        from reportlab.lib.units import mm as rl_mm
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen import canvas

        buf = io.BytesIO()
        w_pt, h_pt = width_mm * rl_mm, height_mm * rl_mm
        c = canvas.Canvas(buf, pagesize=(w_pt, h_pt))
        c.setTitle(title)
        c.drawImage(
            ImageReader(io.BytesIO(png_bytes)),
            2 * rl_mm,
            2 * rl_mm,
            width=(width_mm - 4) * rl_mm,
            height=(height_mm - 4) * rl_mm,
            preserveAspectRatio=True,
            anchor="c",
        )
        c.showPage()
        c.save()
        return buf.getvalue()

    # ------------------------------------------------------------------
    # P1-4: LOGLU ÇÖZÜCÜ ZİNCİRİ (EAN-13 VE QR)
    # ------------------------------------------------------------------
    @classmethod
    def _try_pyzbar_decode(cls, image_bgr: np.ndarray) -> List[Any]:
        """pyzbar varsa çalıştırır; libzbar DLL eksikse yalnızca 1 kez uyarı loglayıp önbelleğe alır."""
        global _PYZBAR_AVAILABLE
        if _PYZBAR_AVAILABLE is False:
            return []
        try:
            from pyzbar.pyzbar import decode as pyzbar_decode  # type: ignore

            res = pyzbar_decode(image_bgr)
            _PYZBAR_AVAILABLE = True
            return res
        except ImportError:
            _PYZBAR_AVAILABLE = False
            logger.debug("Barkod çözücü: pyzbar kurulu değil, OpenCV çözücüleri kullanılacak.")
            return []
        except Exception as exc:
            _PYZBAR_AVAILABLE = False
            logger.info("Barkod çözücü: pyzbar yerel kütüphanesi (libzbar) yüklenemedi; OpenCV çözücülerine geçildi (%s).", exc)
            return []

    @classmethod
    def decode_qr_with_meta(cls, image_bgr: np.ndarray) -> Tuple[Optional[str], Optional[str]]:
        """Görüntüdeki 2D QR kodu çözümler ve (kod, çözücü_adı) döner."""
        if image_bgr is None or image_bgr.size == 0:
            return None, None

        # 1. pyzbar
        for obj in cls._try_pyzbar_decode(image_bgr):
            text = obj.data.decode("utf-8", errors="ignore").strip()
            if text and not cls.validate_ean13(text):
                logger.info("QR/Kod pyzbar ile çözümlendi: %s", text)
                return text, "pyzbar"

        # 2. OpenCV QRCodeDetector
        try:
            if hasattr(cv2, "QRCodeDetector"):
                qr_det = cv2.QRCodeDetector()
                gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY) if len(image_bgr.shape) == 3 else image_bgr
                for img_variant in (image_bgr, gray):
                    data, _, _ = qr_det.detectAndDecode(img_variant)
                    if data and data.strip():
                        logger.info("QR OpenCV QRCodeDetector ile çözümlendi: %s", data.strip())
                        return data.strip(), "opencv_qr"
        except Exception as exc:
            logger.warning("QR çözücü zinciri: OpenCV QRCodeDetector hata verdi: %s", exc)

        return None, None

    @classmethod
    def decode_qr_from_image(cls, image_bgr: np.ndarray) -> Optional[str]:
        code, _ = cls.decode_qr_with_meta(image_bgr)
        return code

    @classmethod
    def decode_ean13_with_meta(cls, image_bgr: np.ndarray) -> Tuple[Optional[str], Optional[str]]:
        """Görüntüdeki 1D EAN-13 barkodu çözümler ve (kod, çözücü_adı) döner."""
        if image_bgr is None or image_bgr.size == 0:
            return None, None

        # 1. pyzbar
        for obj in cls._try_pyzbar_decode(image_bgr):
            text = obj.data.decode("utf-8", errors="ignore").strip()
            if cls.validate_ean13(text):
                logger.info("EAN-13 pyzbar ile çözümlendi: %s", text)
                return text, "pyzbar"

        # 2. OpenCV BarcodeDetector
        try:
            if hasattr(cv2, "barcode") and hasattr(cv2.barcode, "BarcodeDetector"):
                detector = cv2.barcode.BarcodeDetector()
                res = detector.detectAndDecode(image_bgr)
                candidates = []
                if isinstance(res, tuple):
                    for part in res:
                        if isinstance(part, str) and part.strip():
                            candidates.append(part.strip())
                        elif isinstance(part, (list, tuple)):
                            for sub in part:
                                if isinstance(sub, str) and sub.strip():
                                    candidates.append(sub.strip())
                elif isinstance(res, str) and res.strip():
                    candidates.append(res.strip())
                for info in candidates:
                    if cls.validate_ean13(info):
                        logger.info("EAN-13 OpenCV BarcodeDetector ile çözümlendi: %s", info)
                        return info, "opencv_barcode"
        except Exception as exc:
            logger.warning("EAN-13 çözücü zinciri: OpenCV BarcodeDetector hata verdi: %s", exc)

        # 3. Dahili ölçekten bağımsız 95-modül Scanline çözücü
        code = cls._decode_ean13_scanline(image_bgr)
        if code:
            logger.info("EAN-13 dahili scanline çözücü ile çözümlendi: %s", code)
            return code, "internal_scanline"

        return None, None

    @classmethod
    def decode_ean13_from_image(cls, image_bgr: np.ndarray) -> Optional[str]:
        code, _ = cls.decode_ean13_with_meta(image_bgr)
        return code

    @classmethod
    def decode_any_code_from_image(cls, image_bgr: np.ndarray) -> Dict[str, Optional[str]]:
        """
        Kamera karesinden hem 1D EAN-13 barkodu hem de 2D Koli QR kodunu tarar.
        Hangi çözücünün başarılı olduğunu `decoder_used` alanında döner.
        """
        ean, ean_decoder = cls.decode_ean13_with_meta(image_bgr)
        if ean:
            return {"detected_code": ean, "code_type": "EAN13", "decoder_used": ean_decoder}

        qr, qr_decoder = cls.decode_qr_with_meta(image_bgr)
        if qr:
            code_type = "BOX_QR" if qr.upper().startswith("BOX-") else "QR"
            return {"detected_code": qr, "code_type": code_type, "decoder_used": qr_decoder}

        return {"detected_code": None, "code_type": None, "decoder_used": None}

    @classmethod
    def _decode_ean13_scanline(cls, image_bgr: np.ndarray) -> Optional[str]:
        gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY) if len(image_bgr.shape) == 3 else image_bgr
        h_img, w_img = gray.shape[:2]

        # P1-3: Çok büyük telefon görsellerini ölçekle (uzun kenar max 2000 px)
        max_dim = max(h_img, w_img)
        if max_dim > 2000:
            scale = 2000.0 / max_dim
            gray = cv2.resize(gray, (int(w_img * scale), int(h_img * scale)), interpolation=cv2.INTER_AREA)
            h_img, w_img = gray.shape[:2]

        inv_L = {v: k for k, v in cls.L_CODES.items()}
        inv_G = {v: k for k, v in cls.G_CODES.items()}
        inv_R = {v: k for k, v in cls.R_CODES.items()}
        inv_parity = {v: k for k, v in cls.FIRST_DIGIT_PARITY.items()}

        grad_x = cv2.Sobel(gray, ddepth=cv2.CV_32F, dx=1, dy=0, ksize=-1)
        grad_y = cv2.Sobel(gray, ddepth=cv2.CV_32F, dx=0, dy=1, ksize=-1)
        gradient = cv2.subtract(cv2.convertScaleAbs(grad_x), cv2.convertScaleAbs(grad_y))
        blurred = cv2.GaussianBlur(gradient, (9, 9), 0)
        _, thresh = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

        # P1-3: Göreli morfolojik çekirdek boyutları
        kw = max(15, int(round(w_img * 0.015)) | 1)
        kh = max(5, int(round(h_img * 0.007)) | 1)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (kw, kh))
        closed = cv2.morphologyEx(thresh, cv2.MORPH_CLOSE, kernel)
        closed = cv2.erode(closed, None, iterations=2)
        closed = cv2.dilate(closed, None, iterations=2)

        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        candidate_rois: List[np.ndarray] = []

        min_w = max(50, int(w_img * 0.04))
        min_h = max(12, int(h_img * 0.015))
        for cnt in sorted(contours, key=cv2.contourArea, reverse=True)[:8]:
            x, y, w, h = cv2.boundingRect(cnt)
            if w > min_w and h > min_h:
                pad_x = min(int(w * 0.15) + 10, x)
                roi = gray[y : y + h, x - pad_x : min(w_img, x + w + pad_x)]
                candidate_rois.append(roi)

        candidate_rois.append(gray)

        for roi in candidate_rois:
            h_roi, w_roi = roi.shape[:2]
            if w_roi < 95 or h_roi < 5:
                continue
            for frac in (0.5, 0.4, 0.6, 0.3, 0.7):
                row_idx = int(h_roi * frac)
                row = roi[row_idx, :]
                min_v, max_v = int(np.min(row)), int(np.max(row))
                if (max_v - min_v) < 40:
                    continue
                threshold_val = (min_v + max_v) / 2.0
                binary_line = (row < threshold_val).astype(np.uint8)
                ones_indices = np.where(binary_line == 1)[0]
                if len(ones_indices) < 30:
                    continue

                first_bar = int(ones_indices[0])
                last_bar = int(ones_indices[-1])
                span = last_bar - first_bar + 1
                if span < 90:
                    continue

                module_width = span / 95.0
                bits_list = []
                for m in range(95):
                    sample_x = int(round(first_bar + (m + 0.5) * module_width))
                    sample_x = max(0, min(w_roi - 1, sample_x))
                    bits_list.append("1" if binary_line[sample_x] == 1 else "0")
                bits = "".join(bits_list)

                if bits[:3] != "101" or bits[45:50] != "01010" or bits[92:95] != "101":
                    continue

                left_digits = []
                parity_seq = []
                valid = True
                for i in range(6):
                    seg = bits[3 + i * 7 : 3 + (i + 1) * 7]
                    if seg in inv_L:
                        left_digits.append(inv_L[seg])
                        parity_seq.append("L")
                    elif seg in inv_G:
                        left_digits.append(inv_G[seg])
                        parity_seq.append("G")
                    else:
                        valid = False
                        break
                if not valid:
                    continue

                parity_str = "".join(parity_seq)
                if parity_str not in inv_parity:
                    continue
                first_digit = inv_parity[parity_str]

                right_digits = []
                for i in range(6):
                    seg = bits[50 + i * 7 : 50 + (i + 1) * 7]
                    if seg in inv_R:
                        right_digits.append(inv_R[seg])
                    else:
                        valid = False
                        break
                if not valid:
                    continue

                ean_candidate = first_digit + "".join(left_digits) + "".join(right_digits)
                if cls.validate_ean13(ean_candidate):
                    return ean_candidate

        return None
