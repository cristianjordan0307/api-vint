"""
main.py — Punto de entrada de la API de VINT.

Configura FastAPI, CORS y registra todos los routers.
Ejecutar con: uvicorn main:app --reload --port 8000
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from config import get_settings

from routers import products, admin, auth, recomendaciones, track, checkout, vendedor, pedidos, perfil, reportes
from schemas.pedidos import PedidoError

settings = get_settings()

app = FastAPI(
    title="VINT API",
    description=(
        "API de la plataforma VINT — Moda de segunda mano en Colombia. "
        "Gestión de productos, usuarios, roles, permisos, recomendaciones y analíticas."
    ),
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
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
    if not request.url.path.startswith(("/docs", "/redoc", "/openapi.json")):
        response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
    return response


# ── CORS ─────────────────────────────────────────────────────────────────────
# Permitir peticiones desde el frontend (Next.js + Flutter Web en cualquier puerto local, y producción)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^(https?://(localhost|127\.0\.0\.1)(:\d+)?|https://vint-project.*\.vercel\.app)$",
    allow_origins=[
        settings.FRONTEND_URL,
    ] if settings.FRONTEND_URL else [],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Registrar routers ────────────────────────────────────────────────────────
app.include_router(products.router)
app.include_router(admin.router)
app.include_router(auth.router)
app.include_router(recomendaciones.router)
app.include_router(track.router)
app.include_router(checkout.router)
app.include_router(vendedor.router)
app.include_router(pedidos.router)
app.include_router(perfil.router)
app.include_router(reportes.router)



# ── Health check ─────────────────────────────────────────────────────────────
@app.get("/", tags=["Health"])
async def health():
    return {"status": "ok", "service": "VINT API", "version": "1.0.0"}
