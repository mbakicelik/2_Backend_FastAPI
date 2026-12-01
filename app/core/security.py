"""API anahtarı doğrulama ve güvenlik yardımcıları (P2-1)."""
from __future__ import annotations

import hmac
from typing import Optional

from fastapi import Header, HTTPException, status

from app.core.config import get_settings


def verify_api_key(
    x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
) -> Optional[str]:
    """
    SMARTWAREHOUSE_API_KEY ortam değişkeni tanımlıysa tüm korumalı uçlarda
    `X-API-Key` başlığını sabit zamanlı (hmac.compare_digest) doğrular.
    Tanımlı değilse yerel geliştirme modunda geçişe izin verir.
    """
    expected = get_settings().api_key
    if not expected:
        return None
    if not x_api_key or not hmac.compare_digest(x_api_key, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Geçersiz veya eksik API anahtarı (X-API-Key).",
        )
    return x_api_key
