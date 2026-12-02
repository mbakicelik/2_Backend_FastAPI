"""Merkezi uygulama yapılandırması (ortam değişkenleri ile yönetilir)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import List


def _parse_bool(val: str, default: bool = False) -> bool:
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


@dataclass(frozen=True)
class Settings:
    database_url: str = field(
        default_factory=lambda: os.getenv(
            "MSSQL_CONNECTION_STRING",
            "sqlite:///./smart_warehouse_local.db",
        )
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
    return Settings()
