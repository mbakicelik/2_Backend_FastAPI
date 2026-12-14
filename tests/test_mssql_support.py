"""MSSQL yapılandırma, zorunlu MSSQL doğrulaması, DDL derleme ve T-SQL şema birim testleri."""
from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sqlalchemy as sa
from sqlalchemy.dialects import mssql
from sqlalchemy.schema import CreateTable

from app.core.config import (
    build_mssql_url_from_env,
    load_dotenv_if_present,
    resolve_database_url,
    validate_mssql_url,
)
from app.db.database import create_db_engine
from app.db.models import AuditLogModel, BoxItemModel, BoxModel, BoxPlacementModel, BoxTypeModel, ProductModel

_SCHEMA_SQL_PATH = Path(__file__).resolve().parents[1] / "database" / "database_schema.sql"


def _split_tsql_batches(sql_text: str) -> list[str]:
    return [b.strip() for b in re.split(r"^\s*GO\s*$", sql_text, flags=re.IGNORECASE | re.MULTILINE) if b.strip()]


class TestMssqlConfigurationAndSchema(unittest.TestCase):
    def test_build_mssql_url_sql_auth_escapes_special_chars(self):
        env = {
            "MSSQL_SERVER": "192.168.1.50",
            "MSSQL_PORT": "1433",
            "MSSQL_DATABASE": "SmartWarehouseDB",
            "MSSQL_TRUSTED_CONNECTION": "false",
            "MSSQL_USERNAME": "wh_user",
            "MSSQL_PASSWORD": "P@ss!100%#word",
            "MSSQL_DRIVER": "ODBC Driver 18 for SQL Server",
            "MSSQL_ENCRYPT": "yes",
            "MSSQL_TRUST_SERVER_CERTIFICATE": "yes",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            url = build_mssql_url_from_env()
        self.assertIsNotNone(url)
        assert url is not None
        self.assertTrue(url.startswith("mssql+pyodbc://wh_user:P%40ss%21100%25%23word@192.168.1.50:1433/SmartWarehouseDB?"))
        self.assertIn("ODBC+Driver+18+for+SQL+Server", url)
        self.assertIn("TrustServerCertificate=yes", url)
        self.assertNotIn("Trusted_Connection", url)

    def test_build_mssql_url_windows_auth_named_instance(self):
        env = {
            "MSSQL_SERVER": r"localhost\SQLEXPRESS",
            "MSSQL_PORT": "1433",
            "MSSQL_DATABASE": "SmartWarehouseDB",
            "MSSQL_TRUSTED_CONNECTION": "true",
        }
        with mock.patch.dict(os.environ, env, clear=True):
            url = build_mssql_url_from_env()
        self.assertIsNotNone(url)
        assert url is not None
        self.assertIn(r"mssql+pyodbc://localhost\SQLEXPRESS/SmartWarehouseDB?", url)
        self.assertIn("Trusted_Connection=yes", url)

    def test_non_mssql_database_urls_are_strictly_rejected(self):
        for bad_url in (
            "sqlite:///./local.db",
            "sqlite:///:memory:",
            "postgresql://user:pass@localhost/db",
            "mysql://user:pass@localhost/db",
        ):
            with self.assertRaises(ValueError):
                validate_mssql_url(bad_url)
            with self.assertRaises(ValueError):
                create_db_engine(bad_url)

        with mock.patch.dict(os.environ, {"SKIP_DOTENV": "1", "MSSQL_CONNECTION_STRING": "sqlite:///./bad.db"}, clear=True):
            with self.assertRaises(ValueError):
                resolve_database_url()

        with mock.patch.dict(os.environ, {"SKIP_DOTENV": "1"}, clear=True):
            default_url = resolve_database_url()
            self.assertTrue(default_url.startswith("mssql+pyodbc://"))

    def test_dotenv_loader_does_not_override_existing_env(self):
        with tempfile.TemporaryDirectory() as td:
            env_file = Path(td) / ".env"
            env_file.write_text(
                '# yorum\nMSSQL_SERVER="from_file"\nMSSQL_DATABASE=SmartWarehouseDB\n',
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"MSSQL_SERVER": "from_os"}, clear=True):
                load_dotenv_if_present(env_file, force=True)
                self.assertEqual(os.environ["MSSQL_SERVER"], "from_os")
                self.assertEqual(os.environ["MSSQL_DATABASE"], "SmartWarehouseDB")

    def test_models_compile_cleanly_for_mssql_dialect(self):
        d = mssql.dialect()
        audit_ddl = str(CreateTable(AuditLogModel.__table__).compile(dialect=d))
        self.assertIn("NVARCHAR(max)", audit_ddl)
        self.assertIn("BIGINT", audit_ddl)
        self.assertIn("DATETIMEOFFSET", audit_ddl)

        item_ddl = str(CreateTable(BoxItemModel.__table__).compile(dialect=d))
        self.assertIn("BIGINT", item_ddl)
        self.assertIn("uq_boxitems_box_product", item_ddl)
        self.assertIn("ON DELETE CASCADE", item_ddl)

        for model in (ProductModel, BoxTypeModel, BoxModel, BoxPlacementModel):
            ddl = str(CreateTable(model.__table__).compile(dialect=d))
            self.assertIn("CREATE TABLE", ddl)

        lock_sql = str(
            sa.select(BoxModel)
            .where(BoxModel.BoxQRCode == "BOX-1")
            .with_hint(BoxModel, "WITH (UPDLOCK, ROWLOCK)")
            .compile(dialect=d)
        )
        self.assertIn("WITH (UPDLOCK, ROWLOCK)", lock_sql)

    def test_tsql_schema_splits_into_valid_batches(self):
        batches = _split_tsql_batches(_SCHEMA_SQL_PATH.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(batches), 10)
        self.assertTrue(any("dbo.Products" in b for b in batches))
        self.assertTrue(any("dbo.vw_BoxOccupancyDetails" in b for b in batches))
        self.assertTrue(any("dbo.sp_AddProductToBox" in b for b in batches))


if __name__ == "__main__":
    unittest.main()
