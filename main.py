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



# ── Documentación OpenAPI: 401/403 en endpoints protegidos ───────────────────
def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    from fastapi.openapi.utils import get_openapi

    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description
        + "\n\n**Autenticación:** los endpoints con candado requieren el `access_token` (JWT, "
        "empieza con `eyJ...`) del usuario, enviado como `Authorization: Bearer <token>`. "
        "Cada endpoint indica el rol necesario (ADMIN, VENDEDOR o COMPRADOR); "
        "con un token de otro rol responde `403`.",
        routes=app.routes,
    )
    # Etiqueta de rol requerido en la descripción de cada endpoint
    from fastapi.routing import APIRoute

    def _roles_de(dependant):
        found = set()
        for d in dependant.dependencies:
            found |= set(getattr(d.call, "_roles", ()))
            found |= _roles_de(d)
        return found

    for route in app.routes:
        if isinstance(route, APIRoute):
            roles = _roles_de(route.dependant)
            if roles:
                op = schema["paths"][route.path][next(iter(route.methods)).lower()]
                tag = "🔒 **Rol requerido:** " + " / ".join(sorted(roles))
                op["description"] = tag + "\n\n" + (op.get("description") or "")
    err = {"application/json": {"schema": {"type": "object", "properties": {"detail": {"type": "string"}}}}}
    for path_item in schema.get("paths", {}).values():
        for op in path_item.values():
            if isinstance(op, dict) and op.get("security"):
                op["responses"].setdefault("401", {"description": "Token ausente, inválido o expirado.", "content": err})
                op["responses"].setdefault("403", {"description": "El rol del token no tiene acceso a este endpoint.", "content": err})
    app.openapi_schema = schema
    return schema


app.openapi = custom_openapi


# ── Health check ─────────────────────────────────────────────────────────────
@app.get("/", tags=["Health"])
async def health():
    return {"status": "ok", "service": "VINT API", "version": "1.0.0"}
