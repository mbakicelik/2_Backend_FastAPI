"""
Geriye dönük uyumlu giriş noktası (facade).

Tüm iş mantığı, modeller, şemalar ve REST uçları `app/` modüler paketine taşınmıştır (P2-2).
Mevcut `uvicorn backend_service:app`, `python backend_service.py` ve
`from backend_service import ...` çağrıları kesintisiz çalışmaya devam eder.
"""
from __future__ import annotations

from app.core.config import get_settings
from app.db.database import SQLALCHEMY_AVAILABLE
from app.main import app, create_app
from app.schemas.dtos import (
    AddBoxItemRequest,
    BoxTypeCreateRequest,
    DualAngleMeasureResponse,
    ProductCreateRequest,
    RemoveBoxItemRequest,
    ScanCodeResponse,
    StartBoxRequest,
)
from app.services.barcode_service import BarcodeAndQRService
from app.services.packing_service import BinPacking3DEngine
from app.services.vision_service import (
    ARUCO_MARKER_SIZE_CM,
    ARUCO_MARKER_SIZE_MM,
    DualAngleDimensionEngine,
)

__all__ = [
    "app",
    "create_app",
    "ARUCO_MARKER_SIZE_MM",
    "ARUCO_MARKER_SIZE_CM",
    "BarcodeAndQRService",
    "DualAngleDimensionEngine",
    "BinPacking3DEngine",
    "DualAngleMeasureResponse",
    "ScanCodeResponse",
    "ProductCreateRequest",
    "BoxTypeCreateRequest",
    "StartBoxRequest",
    "AddBoxItemRequest",
    "RemoveBoxItemRequest",
]

if __name__ == "__main__":
    if not SQLALCHEMY_AVAILABLE:
        raise SystemExit(
            "SQLAlchemy kurulu değil. Lütfen `pip install -r requirements.txt` çalıştırın."
        )

    import uvicorn

    cfg = get_settings()
    uvicorn.run("backend_service:app", host=cfg.backend_host, port=cfg.backend_port, reload=False)
