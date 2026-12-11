"""
MSSQL Veritabanı Tutarlılık Denetim Betiği (P1-1, Yalnızca MSSQL).

Kullanım:
    python -m tools.check_db [--fix]
    python -m tools.check_db --url "mssql+pyodbc://..." [--fix]

Denetimler:
1. Boxes.CurrentVolumeUsed / CurrentWeight ile BoxItems toplamları arasındaki sapmaları
   (hayalet hacim/ağırlık) bulur.
2. Makul sınır (< 1 cm veya > 300 cm) dışındaki ürünleri raporlar.
3. Aynı ProductName ile mükerrer kayıtları raporlar.
4. Geçersiz EAN-13 sağlama basamağına sahip ürünleri raporlar.
"""
from __future__ import annotations

import argparse
import sys
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

from app.core.config import get_settings, validate_mssql_url
from app.services.barcode_service import BarcodeAndQRService


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def check_mssql_db(database_url: Optional[str] = None, fix: bool = False) -> Dict[str, Any]:
    """MSSQL veritabanı için hacim/ağırlık, boyut ve EAN-13 tutarlılık denetimi."""
    from sqlalchemy import func, select
    from sqlalchemy.orm import sessionmaker

    from app.db.database import create_db_engine
    from app.db.models import BoxItemModel, BoxModel, ProductModel

    url = validate_mssql_url(database_url or get_settings().database_url)
    eng = create_db_engine(url)
    session_factory = sessionmaker(bind=eng, autoflush=False, autocommit=False, future=True)

    safe_label = eng.url.render_as_string(hide_password=True)
    report: Dict[str, Any] = {
        "db_path": safe_label,
        "dialect": eng.dialect.name,
        "box_mismatches": [],
        "invalid_dimension_products": [],
        "invalid_ean_products": [],
        "duplicate_product_names": [],
        "fixed_boxes": 0,
    }

    try:
        with session_factory() as db:
            # 1. Koli hacim/ağırlık tutarlılığı
            boxes = db.execute(select(BoxModel)).scalars().all()
            for b in boxes:
                row: Any = db.execute(
                    select(
                        func.coalesce(func.sum(ProductModel.Volume * BoxItemModel.Quantity), 0).label("calc_vol"),
                        func.coalesce(
                            func.sum(func.coalesce(ProductModel.Weight, 0) * BoxItemModel.Quantity), 0
                        ).label("calc_wt"),
                        func.coalesce(func.sum(BoxItemModel.Quantity), 0).label("total_qty"),
                    )
                    .select_from(BoxItemModel)
                    .join(ProductModel, ProductModel.ProductID == BoxItemModel.ProductID)
                    .where(BoxItemModel.BoxID == b.BoxID)
                ).one()

                stored_vol = _q2(Decimal(str(b.CurrentVolumeUsed)))
                stored_wt = _q2(Decimal(str(b.CurrentWeight)))
                calc_vol = _q2(Decimal(str(row.calc_vol)))
                calc_wt = _q2(Decimal(str(row.calc_wt)))

                if abs(stored_vol - calc_vol) > Decimal("0.01") or abs(stored_wt - calc_wt) > Decimal("0.01"):
                    report["box_mismatches"].append(
                        {
                            "box_qr_code": b.BoxQRCode,
                            "stored_volume": float(stored_vol),
                            "calculated_volume": float(calc_vol),
                            "stored_weight": float(stored_wt),
                            "calculated_weight": float(calc_wt),
                            "item_count": int(row.total_qty),
                        }
                    )
                    if fix:
                        b.CurrentVolumeUsed = calc_vol  # type: ignore[assignment]
                        b.CurrentWeight = calc_wt  # type: ignore[assignment]
                        report["fixed_boxes"] += 1

            # 2. Ürün boyut ve EAN-13 kontrolleri
            products = db.execute(select(ProductModel)).scalars().all()
            name_counts: Dict[str, List[str]] = {}
            for p in products:
                w, length, h = float(p.Width), float(p.Length), float(p.Height)
                if min(w, length, h) < 1.0 or max(w, length, h) > 300.0:
                    report["invalid_dimension_products"].append(
                        {
                            "product_code": p.ProductCode,
                            "product_name": p.ProductName,
                            "dims_cm": (w, length, h),
                        }
                    )
                if not BarcodeAndQRService.validate_ean13(str(p.EAN13)):
                    report["invalid_ean_products"].append(
                        {"product_code": p.ProductCode, "ean13": p.EAN13}
                    )
                name_counts.setdefault(str(p.ProductName), []).append(str(p.ProductCode))

            for pname, codes in name_counts.items():
                if len(codes) > 1:
                    report["duplicate_product_names"].append({"product_name": pname, "product_codes": codes})

            if fix:
                db.commit()
    finally:
        eng.dispose()

    return report


# Geriye dönük isim uyumluluğu
check_sqlalchemy_db = check_mssql_db


def main() -> int:
    parser = argparse.ArgumentParser(description="Akıllı Depo MSSQL Veritabanı Tutarlılık Kontrolü")
    parser.add_argument("--url", default=None, help="MSSQL SQLAlchemy bağlantı dizesi (örn. mssql+pyodbc://...)")
    parser.add_argument("--fix", action="store_true", help="Koli hacim/ağırlık bakiyelerini BoxItems toplamına eşitle")
    args = parser.parse_args()

    rep = check_mssql_db(args.url, fix=args.fix)

    print(f"=== MSSQL DB TUTARLILIK RAPORU: {rep['db_path']} ===")
    print(f"Veritabanı motoru (dialect)     : {rep['dialect']}")
    print(f"Koli bakiye sapması sayısı      : {len(rep['box_mismatches'])}")
    for m in rep["box_mismatches"]:
        print(
            f"  - {m['box_qr_code']}: kayıtlı={m['stored_volume']} cm3 / {m['stored_weight']} kg, "
            f"gerçek={m['calculated_volume']} cm3 / {m['calculated_weight']} kg ({m['item_count']} adet)"
        )
    print(f"Sınır dışı (<1cm veya >300cm)   : {len(rep['invalid_dimension_products'])}")
    for p in rep["invalid_dimension_products"]:
        print(f"  - {p['product_code']} ({p['product_name']}): {p['dims_cm']} cm")
    print(f"Geçersiz EAN-13                 : {len(rep['invalid_ean_products'])}")
    print(f"Mükerrer ürün adı grupları      : {len(rep['duplicate_product_names'])}")
    for d in rep["duplicate_product_names"]:
        print(f"  - '{d['product_name']}': {d['product_codes']}")
    if args.fix:
        print(f"Onarılan koli bakiye sayısı     : {rep['fixed_boxes']}")

    has_issues = bool(
        rep["box_mismatches"] or rep["invalid_dimension_products"] or rep["invalid_ean_products"]
    )
    return 1 if (has_issues and not args.fix) else 0


if __name__ == "__main__":
    sys.exit(main())
