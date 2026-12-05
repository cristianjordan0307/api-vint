"""
main.py — Punto de entrada de la API de VINT.

Configura FastAPI, CORS, archivos estáticos /media/ y registra todos los routers.
Ejecutar con: uvicorn main:app --reload --port 8000
"""

from contextlib import asynccontextmanager
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from config import get_settings
from routers import (
    admin,
    auth,
    catalogo,
    checkout,
    media,
    pedidos,
    perfil,
    products,
    recomendaciones,
    reportes,
    social,
    track,
    vendedor,
)
from schemas.pedidos import PedidoError

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.DB_BACKEND == "postgres":
        from db_postgres import get_pg_pool, close_pg_pool
        get_pg_pool()
        yield
        close_pg_pool()
    else:
        yield


app = FastAPI(
    title="VINT API",
    description=(
        "API de la plataforma VINT — Moda de segunda mano en Colombia. "
        "Gestión de productos, usuarios, roles, permisos, recomendaciones, media y analíticas."
    ),
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)


# ── Manejo centralizado de excepciones de pedidos ────────────────────────────
@app.exception_handler(PedidoError)
async def pedido_error_handler(request: Request, exc: PedidoError):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "success": False,
            "error": exc.error,
            "code": exc.code,
            "detail": exc.error,
        },
    )


# ── Cabeceras de seguridad HTTP (OWASP A05) ──────────────────────────────────
@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("Strict-Transport-Security", "max-age=63072000; includeSubDomains; preload")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if not request.url.path.startswith(("/docs", "/redoc", "/openapi.json", "/media")):
        response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
    return response


# ── CORS ─────────────────────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^(https?://(localhost|127\.0\.0\.1)(:\d+)?|https://vint-project.*\.vercel\.app)$",
    allow_origins=[settings.FRONTEND_URL] if settings.FRONTEND_URL else [],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Registrar routers ────────────────────────────────────────────────────────
app.include_router(products.router)
app.include_router(catalogo.router)
app.include_router(media.router)
app.include_router(social.router)
app.include_router(admin.router)
app.include_router(auth.router)
app.include_router(recomendaciones.router)
app.include_router(track.router)
app.include_router(checkout.router)
app.include_router(vendedor.router)
app.include_router(pedidos.router)
app.include_router(perfil.router)
app.include_router(reportes.router)

# ── Servir /media/ local (reemplaza Supabase Storage) ────────────────────────
media_root = Path(settings.MEDIA_DIR)
try:
    os.makedirs(media_root / "prendas", exist_ok=True)
    os.makedirs(media_root / "avatars", exist_ok=True)
    app.mount(settings.MEDIA_BASE_URL, StaticFiles(directory=str(media_root)), name="media")
except OSError:
    # En entornos sin permisos sobre /media durante tests unitarios, se omite el mount
    pass


# ── Health check ─────────────────────────────────────────────────────────────
@app.get("/", tags=["Health"])
async def health():
    db_ok = True
    if settings.DB_BACKEND == "postgres":
        try:
            from db_postgres import execute_sql
            execute_sql("SELECT 1", fetch="one")
        except Exception:
            db_ok = False
    return {
        "status": "ok" if db_ok else "degraded",
        "service": "VINT API",
        "version": "1.0.0",
        "db_backend": settings.DB_BACKEND,
    }


@app.get("/health", tags=["Health"])
def health_check():
    """
    Healthcheck para Docker y monitoreo (TR-01).
    200 si la base de datos responde; 503 si no, para que Docker marque el
    contenedor como 'unhealthy'. Es síncrono: FastAPI lo ejecuta en un hilo
    aparte y no bloquea el resto de peticiones.
    """
    try:
        if settings.DB_BACKEND == "postgres":
            from db_postgres import execute_sql
            execute_sql("SELECT 1", fetch="one")
        else:
            from supabase_client import get_admin_client
            (
                get_admin_client()
                .schema("catalogo")
                .from_("categorias")
                .select("id_categoria")
                .limit(1)
                .execute()
            )
        db_ok = True
    except Exception:
        db_ok = False

    body = {"status": "ok" if db_ok else "error", "database": "ok" if db_ok else "unreachable", "db_backend": settings.DB_BACKEND}
    return JSONResponse(status_code=200 if db_ok else 503, content=body)
