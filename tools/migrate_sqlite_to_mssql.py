"""
SQLite -> MSSQL Şema Hazırlama ve Veri Taşıma Aracı.

Kullanım:
    # 1) Önce bağlantıyı ve aktarılacak satır sayılarını test et (yazma yapmaz)
    python -m tools.migrate_sqlite_to_mssql --dry-run

    # 2) Şemayı oluştur (tablo + T-SQL View/SP/Index) ve verileri taşı
    python -m tools.migrate_sqlite_to_mssql --apply-schema-sql

    # 3) Hedef MSSQL'de mevcut kayıtları temizleyip sıfırdan taşı
    python -m tools.migrate_sqlite_to_mssql --apply-schema-sql --truncate-target

    # Özel kaynak veya hedef belirtme:
    python -m tools.migrate_sqlite_to_mssql --source smart_warehouse_local.db --target "mssql+pyodbc://..."
"""
from __future__ import annotations

import argparse
import datetime
import re
import sqlite3
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import text

from app.core.config import get_settings
from app.db.database import Base, create_db_engine
from app.db.models import (
    AuditLogModel,
    BoxItemModel,
    BoxModel,
    BoxPlacementModel,
    BoxTypeModel,
    ProductModel,
)
from tools.check_db import check_sqlalchemy_db

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_SCHEMA_SQL_PATH = _PROJECT_ROOT / "database_schema.sql"
_ALEMBIC_HEAD_REVISION = "0002_mssql_alignment"

# Yabancı anahtar bağımlılık sırasına göre taşıma planı
TABLE_MIGRATION_ORDER: List[Tuple[str, Any, Sequence[str]]] = [
    (
        "BoxTypes",
        BoxTypeModel.__table__,
        ("BoxTypeID", "TypeCode", "TypeName", "Width", "Height", "Length", "MaxVolume", "MaxWeightCapacity", "IsActive", "CreatedAt"),
    ),
    (
        "Products",
        ProductModel.__table__,
        ("ProductID", "ProductCode", "ProductName", "EAN13", "Width", "Height", "Length", "Volume", "Weight", "IsActive", "CreatedAt"),
    ),
    (
        "Boxes",
        BoxModel.__table__,
        ("BoxID", "BoxQRCode", "BoxTypeID", "CurrentVolumeUsed", "CurrentWeight", "Status", "Version", "CreatedAt"),
    ),
    (
        "BoxItems",
        BoxItemModel.__table__,
        ("BoxItemID", "BoxID", "ProductID", "Quantity", "AddedAt"),
    ),
    (
        "BoxPlacements",
        BoxPlacementModel.__table__,
        ("PlacementID", "BoxID", "ProductID", "X", "Y", "Z", "W", "L", "H"),
    ),
    (
        "AuditLogs",
        AuditLogModel.__table__,
        ("AuditID", "EntityType", "EntityKey", "Action", "DetailsJson", "CreatedAt"),
    ),
]

_DECIMAL_COLS = {
    "Width",
    "Height",
    "Length",
    "Volume",
    "Weight",
    "MaxVolume",
    "MaxWeightCapacity",
    "CurrentVolumeUsed",
    "CurrentWeight",
    "X",
    "Y",
    "Z",
    "W",
    "L",
    "H",
}
_DATETIME_COLS = {"CreatedAt", "AddedAt"}
_BOOL_COLS = {"IsActive"}


def _parse_datetime(raw: Any) -> datetime.datetime:
    if isinstance(raw, datetime.datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=datetime.timezone.utc)
    if raw is None or str(raw).strip() == "":
        return datetime.datetime.now(datetime.timezone.utc)
    txt = str(raw).strip()
    if txt.endswith("Z"):
        txt = txt[:-1] + "+00:00"
    try:
        dt = datetime.datetime.fromisoformat(txt)
    except ValueError:
        dt = datetime.datetime.strptime(txt[:19], "%Y-%m-%d %H:%M:%S")
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=datetime.timezone.utc)


def _coerce_row(raw_row: sqlite3.Row, columns: Sequence[str]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for col in columns:
        val = raw_row[col]
        if val is None:
            out[col] = None
        elif col in _DECIMAL_COLS:
            out[col] = Decimal(str(val))
        elif col in _DATETIME_COLS:
            out[col] = _parse_datetime(val)
        elif col in _BOOL_COLS:
            out[col] = bool(val)
        else:
            out[col] = val
    return out


def _read_sqlite_tables(source_path: str) -> Dict[str, List[Dict[str, Any]]]:
    conn = sqlite3.connect(source_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    existing_tables = {
        r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    data: Dict[str, List[Dict[str, Any]]] = {}
    for table_name, _tbl, cols in TABLE_MIGRATION_ORDER:
        if table_name not in existing_tables:
            data[table_name] = []
            continue
        col_sql = ", ".join(f"[{c}]" for c in cols)
        rows = cur.execute(f"SELECT {col_sql} FROM [{table_name}]").fetchall()
        data[table_name] = [_coerce_row(r, cols) for r in rows]
    conn.close()
    return data


def _split_tsql_batches(sql_text: str) -> List[str]:
    """T-SQL betiğini bağımsız GO ayırıcılarına göre çalıştırılabilir bloklara böler."""
    batches: List[str] = []
    current: List[str] = []
    for line in sql_text.splitlines():
        if re.match(r"^\s*GO\s*(?:--.*)?$", line, flags=re.IGNORECASE):
            chunk = "\n".join(current).strip()
            if chunk:
                batches.append(chunk)
            current = []
        else:
            current.append(line)
    tail = "\n".join(current).strip()
    if tail:
        batches.append(tail)
    return batches


def apply_tsql_schema(engine: Any, schema_sql_path: Path = _SCHEMA_SQL_PATH) -> int:
    """database_schema.sql içindeki tablo, indeks, view ve SP bloklarını MSSQL'e uygular."""
    sql_text = schema_sql_path.read_text(encoding="utf-8")
    batches = _split_tsql_batches(sql_text)
    applied = 0
    with engine.begin() as conn:
        for batch in batches:
            # Mevcut indeks zaten varsa tekrar oluşturma hatasını engelle
            idx_match = re.match(r"^\s*CREATE\s+INDEX\s+([A-Za-z0-9_]+)\s+ON\s+([A-Za-z0-9_\.]+)", batch, flags=re.IGNORECASE)
            if idx_match:
                idx_name, tbl_name = idx_match.group(1), idx_match.group(2)
                exists = conn.execute(
                    text(
                        "SELECT 1 FROM sys.indexes WHERE name = :idx_name AND object_id = OBJECT_ID(:tbl_name)"
                    ),
                    {"idx_name": idx_name, "tbl_name": tbl_name},
                ).first()
                if exists:
                    continue
            conn.exec_driver_sql(batch)
            applied += 1
    return applied


def _stamp_alembic_head(engine: Any) -> None:
    """Hedef veritabanında alembic_version tablosunu güncel başlığa eşitler."""
    with engine.begin() as conn:
        if engine.dialect.name == "mssql":
            conn.exec_driver_sql(
                """
                IF OBJECT_ID('dbo.alembic_version', 'U') IS NULL
                CREATE TABLE dbo.alembic_version (
                    version_num VARCHAR(32) NOT NULL PRIMARY KEY
                );
                """
            )
            conn.exec_driver_sql("DELETE FROM dbo.alembic_version;")
            conn.execute(
                text("INSERT INTO dbo.alembic_version (version_num) VALUES (:rev)"),
                {"rev": _ALEMBIC_HEAD_REVISION},
            )
        else:
            conn.exec_driver_sql(
                "CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
            )
            conn.exec_driver_sql("DELETE FROM alembic_version")
            conn.execute(
                text("INSERT INTO alembic_version (version_num) VALUES (:rev)"),
                {"rev": _ALEMBIC_HEAD_REVISION},
            )


def migrate_sqlite_to_target(
    source_sqlite_path: str,
    target_url: Optional[str] = None,
    *,
    apply_schema_sql: bool = False,
    truncate_target: bool = False,
    dry_run: bool = False,
    stamp_alembic: bool = True,
    allow_non_mssql: bool = False,
) -> Dict[str, Any]:
    src = Path(source_sqlite_path)
    if not src.is_file():
        raise FileNotFoundError(f"Kaynak SQLite dosyası bulunamadı: {src}")

    resolved_url = target_url or get_settings().database_url
    engine = create_db_engine(resolved_url)
    dialect = engine.dialect.name
    safe_target = engine.url.render_as_string(hide_password=True)

    if dialect != "mssql" and not allow_non_mssql:
        engine.dispose()
        raise ValueError(
            f"Hedef bağlantı MSSQL değil (algılanan dialect='{dialect}', url='{safe_target}'). "
            "Lütfen .env dosyasında veya ortam değişkenlerinde MSSQL_CONNECTION_STRING / MSSQL_SERVER tanımlayın."
        )

    source_data = _read_sqlite_tables(str(src))
    source_counts = {name: len(rows) for name, rows in source_data.items()}

    report: Dict[str, Any] = {
        "source": str(src),
        "target": safe_target,
        "dialect": dialect,
        "dry_run": dry_run,
        "source_counts": source_counts,
        "target_counts": {},
        "tsql_batches_applied": 0,
    }

    try:
        # Bağlantı doğrulaması
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))

        if dry_run:
            return report

        # Şema kurulumu
        if apply_schema_sql and dialect == "mssql":
            report["tsql_batches_applied"] = apply_tsql_schema(engine)
        else:
            Base.metadata.create_all(bind=engine)

        with engine.begin() as conn:
            # Hedef tablo doluluk kontrolü
            existing_counts: Dict[str, int] = {}
            for table_name, _tbl, _cols in TABLE_MIGRATION_ORDER:
                cnt = conn.execute(text(f"SELECT COUNT(*) FROM [{table_name}]")).scalar_one()
                existing_counts[table_name] = int(cnt)

            if any(c > 0 for c in existing_counts.values()):
                if not truncate_target:
                    raise RuntimeError(
                        f"Hedef veritabanı boş değil ({existing_counts}). "
                        "Üzerine yazmak için --truncate-target parametresini ekleyin."
                    )
                for table_name, _tbl, _cols in reversed(TABLE_MIGRATION_ORDER):
                    conn.execute(text(f"DELETE FROM [{table_name}]"))

            # Verileri FK sırasıyla ve kimlik (IDENTITY) değerlerini koruyarak aktar
            for table_name, tbl_obj, _cols in TABLE_MIGRATION_ORDER:
                rows = source_data[table_name]
                if not rows:
                    continue
                if dialect == "mssql":
                    conn.exec_driver_sql(f"SET IDENTITY_INSERT dbo.[{table_name}] ON")
                try:
                    conn.execute(tbl_obj.insert(), rows)
                finally:
                    if dialect == "mssql":
                        conn.exec_driver_sql(f"SET IDENTITY_INSERT dbo.[{table_name}] OFF")

            # Aktarım sonrası satır sayısı doğrulaması
            for table_name, _tbl, _cols in TABLE_MIGRATION_ORDER:
                cnt = conn.execute(text(f"SELECT COUNT(*) FROM [{table_name}]")).scalar_one()
                report["target_counts"][table_name] = int(cnt)

        if stamp_alembic:
            _stamp_alembic_head(engine)

        report["consistency_check"] = check_sqlalchemy_db(resolved_url, fix=False)
    finally:
        engine.dispose()

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="SmartWarehouse SQLite -> MSSQL Veri Taşıma Aracı")
    parser.add_argument("--source", default="smart_warehouse_local.db", help="Kaynak SQLite dosya yolu")
    parser.add_argument("--target", default=None, help="Hedef MSSQL SQLAlchemy URL (boşsa .env/ortamdan okunur)")
    parser.add_argument(
        "--apply-schema-sql",
        action="store_true",
        help="Hedef MSSQL'de database_schema.sql (tablolar, indeksler, view ve SP'ler) betiğini uygula",
    )
    parser.add_argument(
        "--truncate-target",
        action="store_true",
        help="Hedef tablolarda mevcut veri varsa temizleyip yeniden aktar",
    )
    parser.add_argument("--dry-run", action="store_true", help="Yazma yapmadan bağlantıyı ve satır sayılarını test et")
    parser.add_argument("--no-stamp", action="store_true", help="alembic_version tablosunu güncelleme")
    args = parser.parse_args()

    try:
        rep = migrate_sqlite_to_target(
            source_sqlite_path=args.source,
            target_url=args.target,
            apply_schema_sql=args.apply_schema_sql,
            truncate_target=args.truncate_target,
            dry_run=args.dry_run,
            stamp_alembic=not args.no_stamp,
        )
    except Exception as exc:
        print(f"[HATA] Taşıma başarısız: {exc}", file=sys.stderr)
        return 1

    print(f"=== SQLite -> MSSQL TAŞIMA RAPORU ({'DRY-RUN' if rep['dry_run'] else 'TAMAMLANDI'}) ===")
    print(f"Kaynak  : {rep['source']}")
    print(f"Hedef   : {rep['target']} (dialect={rep['dialect']})")
    if rep["tsql_batches_applied"]:
        print(f"T-SQL   : {rep['tsql_batches_applied']} batch uygulandı (database_schema.sql)")
    print("Tablo Satır Sayıları:")
    for tbl, src_cnt in rep["source_counts"].items():
        if rep["dry_run"]:
            print(f"  - {tbl:15s}: kaynak={src_cnt}")
        else:
            tgt_cnt = rep["target_counts"].get(tbl, 0)
            ok = "OK" if src_cnt == tgt_cnt else "FARKLI!"
            print(f"  - {tbl:15s}: kaynak={src_cnt} -> hedef={tgt_cnt} [{ok}]")

    if not rep["dry_run"] and "consistency_check" in rep:
        cc = rep["consistency_check"]
        print(
            f"Tutarlılık Kontrolü: sapma={len(cc['box_mismatches'])}, "
            f"sınır_dışı_ürün={len(cc['invalid_dimension_products'])}, "
            f"geçersiz_ean={len(cc['invalid_ean_products'])}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
