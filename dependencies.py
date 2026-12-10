"""
dependencies.py — Dependencias inyectables de FastAPI.

Provee autenticación JWT y verificación de rol ADMIN
para proteger los endpoints de la API.
"""

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from supabase_client import get_admin_client

security = HTTPBearer(auto_error=False)
security_pedidos = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
):
    """
    Extrae el JWT del header Authorization, lo verifica con Supabase Auth.
    Retorna el objeto user si es válido, sino lanza 401.
    """
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token requerido. Envía Authorization: Bearer <token>.",
        )
    token = credentials.credentials
    try:
        client = get_admin_client()
        response = client.auth.get_user(token)
        if not response or not response.user:
            raise ValueError("No user")
        return response.user
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token inválido o expirado. Inicia sesión nuevamente.",
        )


async def get_current_user_pedidos(
    credentials: HTTPAuthorizationCredentials | None = Depends(security_pedidos),
):
    """
    Autenticación específica para el flujo de compras y pedidos.
    Retorna error estructurado conforme a la especificación en caso de token ausente o inválido.
    """
    from schemas.pedidos import PedidoError

    if not credentials or not credentials.credentials:
        raise PedidoError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            error="Token inválido o expirado",
            code="AUTH_ERROR",
        )

    token = credentials.credentials
    try:
        client = get_admin_client()
        response = client.auth.get_user(token)
        if not response or not response.user:
            raise ValueError("No user")
        return response.user
    except Exception:
        raise PedidoError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            error="Token inválido o expirado",
            code="AUTH_ERROR",
        )


async def get_token(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> str:
    """Extrae el token raw del header Authorization."""
    if not credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token requerido.")
    return credentials.credentials


async def verify_admin(user=Depends(get_current_user)):
    """
    Verifica que el usuario autenticado tenga rol ADMIN.
    Consulta seguridad.usuarios → seguridad.roles.
    """
    client = get_admin_client()

    # Buscar el id_rol del usuario
    user_resp = (
        client.schema("seguridad")
        .from_("usuarios")
        .select("id_rol")
        .eq("id_auth_supabase", user.id)
        .single()
        .execute()
    )

    if not user_resp.data:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tienes permisos de administrador.",
        )

    # Buscar el nombre del rol
    rol_resp = (
        client.schema("seguridad")
        .from_("roles")
        .select("nombre")
        .eq("id_rol", user_resp.data["id_rol"])
        .single()
        .execute()
    )

    if not rol_resp.data or rol_resp.data.get("nombre") != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tienes permisos de administrador.",
        )

    return user


# ── Control de acceso por rol ────────────────────────────────────────────────
# Roles existentes en seguridad.roles: ADMIN, VENDEDOR, COMPRADOR

ROL_ADMIN = "ADMIN"
ROL_VENDEDOR = "VENDEDOR"
ROL_COMPRADOR = "COMPRADOR"


def _get_nombre_rol(user) -> str | None:
    """Devuelve el nombre del rol (en mayúsculas) del usuario autenticado, o None."""
    client = get_admin_client()
    try:
        u = (
            client.schema("seguridad")
            .from_("usuarios")
            .select("id_rol")
            .eq("id_auth_supabase", user.id)
            .limit(1)
            .execute()
        )
        if u.data:
            r = (
                client.schema("seguridad")
                .from_("roles")
                .select("nombre")
                .eq("id_rol", u.data[0]["id_rol"])
                .limit(1)
                .execute()
            )
            if r.data:
                return str(r.data[0]["nombre"]).upper()
    except Exception:
        pass
    # Fallback: rol guardado en el metadata del token de Supabase
    meta = getattr(user, "user_metadata", None) or {}
    rol = meta.get("role")
    return str(rol).upper() if rol else None


def require_roles(*roles: str):
    """
    Dependencia que exige un token válido Y que el usuario tenga uno de los roles dados.
    401 si el token es inválido/ausente, 403 si el rol no tiene acceso.
    """
    permitidos = {r.upper() for r in roles}

    async def _checker(user=Depends(get_current_user)):
        if _get_nombre_rol(user) not in permitidos:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Acceso denegado. Rol requerido: {' o '.join(sorted(permitidos))}.",
            )
        return user

    _checker._roles = permitidos
    return _checker


def require_roles_pedidos(*roles: str):
    """Igual que require_roles, pero con el formato de error estructurado de pedidos."""
    from schemas.pedidos import PedidoError

    permitidos = {r.upper() for r in roles}

    async def _checker(user=Depends(get_current_user_pedidos)):
        if _get_nombre_rol(user) not in permitidos:
            raise PedidoError(
                status_code=status.HTTP_403_FORBIDDEN,
                error=f"Acceso denegado. Rol requerido: {' o '.join(sorted(permitidos))}.",
                code="ROL_NO_AUTORIZADO",
            )
        return user

    _checker._roles = permitidos
    return _checker


# Atajos listos para usar en los routers
require_vendedor = require_roles(ROL_VENDEDOR)
require_comprador_pedidos = require_roles_pedidos(ROL_COMPRADOR)
require_vendedor_pedidos = require_roles_pedidos(ROL_VENDEDOR)


async def resolve_id_usuario(email: str) -> int | None:
    """Resuelve el id_usuario (integer) a partir del correo, usando la función RPC."""
    client = get_admin_client()
    try:
        resp = client.rpc("get_id_usuario_por_correo", {"p_correo": email}).execute()
        if resp.data is not None:
            return int(resp.data)
    except Exception:
        pass
    return None


verify_admin._roles = {ROL_ADMIN}  # para documentar el rol en Swagger

