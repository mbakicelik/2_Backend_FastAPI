"""Merkezi uygulama yapılandırması (ortam değişkenleri ve isteğe bağlı .env ile yönetilir)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional
from urllib.parse import quote_plus, urlencode

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DOTENV_LOADED = False


def load_dotenv_if_present(env_path: Optional[Path] = None, *, force: bool = False) -> None:
    """Proje kökündeki .env dosyasını harici paket gerektirmeden yükler (mevcut ENV'i ezmez)."""
    global _DOTENV_LOADED
    if os.getenv("SKIP_DOTENV", "").strip().lower() in ("1", "true", "yes"):
        return
    if _DOTENV_LOADED and not force and env_path is None:
        return
    target = env_path or (_PROJECT_ROOT / ".env")
    if env_path is None:
        _DOTENV_LOADED = True
    if not target.is_file():
        return
    try:
        for raw_line in target.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            if key.startswith("export "):
                key = key[7:].strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            if key and key not in os.environ:
                os.environ[key] = val
    except OSError:
        return


def _parse_bool(val: Optional[str], default: bool = False) -> bool:
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on", "evet")


def _parse_origins(raw: str) -> List[str]:
    if not raw or not raw.strip():
        return [
            "http://localhost",
            "http://localhost:3000",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
            "http://10.0.2.2:8000",
        ]
    return [o.strip() for o in raw.split(",") if o.strip()]


def build_mssql_url_from_env(*, use_defaults: bool = False) -> Optional[str]:
    """Yapısal MSSQL_* ortam değişkenlerinden güvenli SQLAlchemy+pyodbc URL'si üretir."""
    server = os.getenv("MSSQL_SERVER", "localhost" if use_defaults else "").strip()
    database = os.getenv("MSSQL_DATABASE", "SmartWarehouseDB" if use_defaults else "").strip()
    if not server or not database:
        return None

    port = os.getenv("MSSQL_PORT", "").strip()
    username = os.getenv("MSSQL_USERNAME", "").strip()
    password = os.getenv("MSSQL_PASSWORD", "")
    trusted = _parse_bool(os.getenv("MSSQL_TRUSTED_CONNECTION"), default=(not bool(username)))
    driver = os.getenv("MSSQL_DRIVER", "ODBC Driver 18 for SQL Server").strip()
    encrypt = os.getenv("MSSQL_ENCRYPT", "yes").strip()
    trust_cert = os.getenv("MSSQL_TRUST_SERVER_CERTIFICATE", "yes").strip()

    # Named instance (örn. localhost\SQLEXPRESS) varsa port yalnızca açıkça verildiyse eklenir
    host_part = f"{server}:{port}" if (port and "\\" not in server) else server

    query_params = [
        ("driver", driver),
        ("Encrypt", encrypt),
        ("TrustServerCertificate", trust_cert),
    ]
    if trusted:
        query_params.append(("Trusted_Connection", "yes"))
        auth_part = ""
    else:
        auth_part = f"{quote_plus(username)}:{quote_plus(password)}@"

    db_part = quote_plus(database)
    query_str = urlencode(query_params)
    return f"mssql+pyodbc://{auth_part}{host_part}/{db_part}?{query_str}"


def validate_mssql_url(url: str) -> str:
    """Bağlantı dizesinin yalnızca Microsoft SQL Server (MSSQL) olduğunu doğrular."""
    cleaned = url.strip()
    if not cleaned.lower().startswith("mssql"):
        raise ValueError(
            "Bu proje yalnızca Microsoft SQL Server (MSSQL) veritabanını destekler; "
            f"geçersiz veya desteklenmeyen bağlantı dizesi reddedildi: {cleaned.split('://', 1)[0]}"
        )
    return cleaned


def resolve_database_url() -> str:
    """Öncelik sırası: MSSQL_CONNECTION_STRING -> MSSQL_SERVER+MSSQL_DATABASE -> yerel MSSQL varsayılanı."""
    load_dotenv_if_present()
    direct = os.getenv("MSSQL_CONNECTION_STRING", "").strip()
    if direct:
        return validate_mssql_url(direct)
    structured = build_mssql_url_from_env(use_defaults=True)
    assert structured is not None
    return validate_mssql_url(structured)


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=resolve_database_url)
    auto_seed_on_startup: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("AUTO_SEED_ON_STARTUP", "true"), True)
    )
    require_ai_models: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("REQUIRE_AI_MODELS", "true"), True)
    )
    aruco_marker_size_mm: float = field(
        default_factory=lambda: float(os.getenv("ARUCO_MARKER_SIZE_MM", "50.0"))
    )
    expected_aruco_id: int = field(
        default_factory=lambda: int(os.getenv("ARUCO_EXPECTED_ID", "0"))
    )
    allow_unverified_fallback: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("ALLOW_UNVERIFIED_FALLBACK", "false"), False)
    )
    max_upload_size_bytes: int = field(
        default_factory=lambda: int(os.getenv("MAX_UPLOAD_SIZE_BYTES", str(12 * 1024 * 1024)))
    )
    max_image_edge_px: int = field(
        default_factory=lambda: int(os.getenv("MAX_IMAGE_EDGE_PX", "2000"))
    )
    practical_fill_factor: float = field(
        default_factory=lambda: float(os.getenv("PRACTICAL_FILL_FACTOR", "0.90"))
    )
    enforce_weight_constraint: bool = field(
        default_factory=lambda: _parse_bool(os.getenv("ENFORCE_WEIGHT_CONSTRAINT", "true"), True)
    )
    internal_ean_prefix: str = field(
        default_factory=lambda: os.getenv("INTERNAL_EAN_PREFIX", "200")
    )
    api_key: str = field(
        default_factory=lambda: os.getenv("SMARTWAREHOUSE_API_KEY", "").strip()
    )
    cors_allowed_origins: List[str] = field(
        default_factory=lambda: _parse_origins(os.getenv("CORS_ALLOWED_ORIGINS", ""))
    )
    backend_host: str = field(
        default_factory=lambda: os.getenv("BACKEND_HOST", "127.0.0.1")
    )
    backend_port: int = field(
        default_factory=lambda: int(os.getenv("BACKEND_PORT", "8000"))
    )


def get_settings() -> Settings:
    load_dotenv_if_present()
    return Settings()
