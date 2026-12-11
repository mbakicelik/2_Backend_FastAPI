"""FastAPI uygulama fabrikası (lifespan, güvenlik, korelasyon ID, /health, /metrics)."""
from __future__ import annotations

import inspect
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse

from app.core.config import get_settings
from app.core.logging_config import configure_logging, request_id_ctx
from app.core.metrics import metrics
from app.db.database import SQLALCHEMY_AVAILABLE, check_db_connection, get_db_dialect
from app.routers import labels, vision

logger = configure_logging()


def create_app() -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if SQLALCHEMY_AVAILABLE and settings.auto_seed_on_startup:
            try:
                from tools.seed_db import ensure_schema_and_seed

                ensure_schema_and_seed()
                logger.info("Veritabanı şeması ve başlangıç verileri hazırlandı (dialect=%s).", get_db_dialect())
            except Exception:
                logger.exception("Uygulama başlangıcında veritabanı hazırlığı başarısız oldu.")
                raise
        try:
            from app.services.depth_service import DepthAnythingEstimator
            from app.services.mobilesam_service import MobileSamSegmenter

            sam_ready = MobileSamSegmenter.get_instance().is_available()
            depth_ready = DepthAnythingEstimator.get_instance().is_available()
            logger.info(
                "Segmentasyon motoru: %s | Derinlik motoru: %s",
                "MobileSAM-ONNX (lokal)" if sam_ready else "EKSIK",
                "DepthAnythingV2-Small (lokal)" if depth_ready else "EKSIK",
            )
            if settings.require_ai_models and not (sam_ready and depth_ready):
                missing = []
                if not sam_ready:
                    missing.append("MobileSAM-ONNX (mobile_sam.encoder.onnx + mobile_sam.decoder.onnx)")
                if not depth_ready:
                    missing.append("DepthAnythingV2-Small (depth_anything_v2_small.onnx)")
                raise RuntimeError(
                    "Zorunlu yapay zeka modelleri eksik veya yüklenemedi: "
                    + ", ".join(missing)
                    + ". İndirmek için `python -m tools.download_mobilesam` çalıştırın."
                )
        except RuntimeError:
            raise
        except Exception as exc:
            logger.exception("AI model başlangıç kontrolü başarısız: %s", exc)
            if settings.require_ai_models:
                raise
        yield

    fastapi_kwargs = {
        "title": "Akıllı Ürün Hacim Ölçüm (5x5 cm ArUco), Adresleme ve Koli Yönetim API",
        "version": "3.0.0",
        "description": (
            "5x5 cm ArUco Marker (DICT_5X5_50) Homografi Rektifikasyonlu Çift Açılı Boyut Motoru, "
            "Kamera Barkod/QR Tarayıcı, Etiket Üretici, 3D Bin Packing ve Depo Yönetim Sistemi"
        ),
    }
    if "lifespan" in inspect.signature(FastAPI.__init__).parameters:
        fastapi_kwargs["lifespan"] = lifespan

    application = FastAPI(**fastapi_kwargs)

    # P2-1: allow_origins=["*"] + allow_credentials=True güvensiz kombinasyonu kaldırıldı
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-API-Key", "X-Request-ID"],
    )

    @application.middleware("http")
    async def request_context_middleware(request: Request, call_next):
        req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        token = request_id_ctx.set(req_id)
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = req_id
            metrics.record_http(request.method, request.url.path, response.status_code)
            return response
        finally:
            request_id_ctx.reset(token)

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        req_id = request_id_ctx.get("-")
        logger.exception("Yakalanmamış sunucu hatası [%s] - %s %s", req_id, request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={
                "detail": "Sunucuda beklenmeyen bir hata oluştu. Destek için korelasyon kodunu paylaşınız.",
                "correlation_id": req_id,
            },
        )

    @application.get("/health", tags=["System"])
    def health_check():
        from app.services.depth_service import DepthAnythingEstimator
        from app.services.mobilesam_service import MobileSamSegmenter

        db_ok = check_db_connection() if SQLALCHEMY_AVAILABLE else False
        sam_ok = MobileSamSegmenter.get_instance().is_available()
        depth_ok = DepthAnythingEstimator.get_instance().is_available()
        ai_models_ready = sam_ok and depth_ok
        status_label = "ok" if (db_ok is True and ai_models_ready) else "degraded"
        return {
            "status": status_label,
            "calibration_mode": f"ARUCO_DICT_5X5_50_{int(settings.aruco_marker_size_mm)}MM",
            "marker_size_mm": settings.aruco_marker_size_mm,
            "database_connected": db_ok,
            "database_dialect": get_db_dialect(),
            "ai_models_ready": ai_models_ready,
            "ai_segmentation": "MobileSAM-ONNX" if sam_ok else "missing",
            "ai_depth": "DepthAnythingV2-Small" if depth_ok else "missing",
        }

    @application.get("/metrics", tags=["System"], response_class=PlainTextResponse)
    def prometheus_metrics():
        return PlainTextResponse(content=metrics.render_prometheus(), media_type="text/plain; version=0.0.4")

    application.include_router(vision.router)
    application.include_router(labels.router)

    if SQLALCHEMY_AVAILABLE:
        from app.routers import box_types, boxes, products

        application.include_router(products.router)
        application.include_router(box_types.router)
        application.include_router(boxes.router)

    return application


app = create_app()
