"""
routers/auth.py — Autenticación JWT propia (PostgreSQL 17) y cambio de contraseña.
"""

import re
import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from auth_jwt import create_access_token, hash_password, verify_password
from config import get_settings
from dependencies import get_current_user, get_token
from schemas.auth import ChangePasswordPayload, LoginPayload, RegisterPayload
from supabase_client import get_admin_client, get_anon_client

router = APIRouter(prefix="/api/auth", tags=["Autenticación"])


def _split_nombre(nombre: str) -> tuple[str, str | None, str, str | None]:
    parts = [p for p in nombre.strip().split() if p]
    primer_nombre = parts[0] if parts else "Usuario"
    segundo_nombre = parts[1] if len(parts) >= 3 else None
    primer_apellido = parts[2] if len(parts) >= 3 else (parts[1] if len(parts) == 2 else "VINT")
    segundo_apellido = " ".join(parts[3:]) if len(parts) >= 4 else None
    return primer_nombre[:60], (segundo_nombre[:60] if segundo_nombre else None), primer_apellido[:60], (segundo_apellido[:60] if segundo_apellido else None)


def _validate_password_strength(pw: str) -> None:
    if len(pw) < 8:
        raise HTTPException(status_code=400, detail="La contraseña debe tener al menos 8 caracteres.")
    if not re.search(r"[A-Z]", pw):
        raise HTTPException(status_code=400, detail="La contraseña debe incluir al menos una letra mayúscula.")
    if not re.search(r"[0-9]", pw):
        raise HTTPException(status_code=400, detail="La contraseña debe incluir al menos un número.")


@router.post("/login")
async def login(body: LoginPayload):
    """Inicia sesión verificando el hash bcrypt en seguridad.usuarios y retorna JWT."""
    settings = get_settings()
    email_norm = body.email.strip().lower()

    if settings.DB_BACKEND == "supabase":
        anon = get_anon_client()
        try:
            res = anon.auth.sign_in_with_password({"email": email_norm, "password": body.password})
            if not res or not res.session or not res.user:
                raise ValueError("Sin sesión")
            return {
                "success": True,
                "access_token": res.session.access_token,
                "token_type": "bearer",
                "user": {
                    "id": str(res.user.id),
                    "email": res.user.email,
                    "role": (res.user.user_metadata or {}).get("role", "comprador"),
                },
            }
        except Exception:
            raise HTTPException(status_code=401, detail="Correo o contraseña incorrectos.")

    from db_postgres import execute_sql

    row = execute_sql(
        """
        SELECT u.id_usuario, u.id_auth_supabase, u.correo, u.password_hash, u.contrasena,
               u.primer_nombre, u.primer_apellido, u.username, u.avatar_url, u.activo,
               r.nombre AS rol_nombre
        FROM seguridad.usuarios u
        JOIN seguridad.roles r ON r.id_rol = u.id_rol
        WHERE LOWER(u.correo) = %s
        LIMIT 1
        """,
        [email_norm],
        fetch="one",
    )
    if not row:
        raise HTTPException(status_code=401, detail="Correo o contraseña incorrectos.")
    if not row.get("activo", True):
        raise HTTPException(status_code=403, detail="Tu cuenta se encuentra desactivada.")

    stored_hash = row.get("password_hash") or row.get("contrasena")
    if not verify_password(body.password, stored_hash):
        raise HTTPException(status_code=401, detail="Correo o contraseña incorrectos.")

    role_lower = str(row["rol_nombre"]).lower()
    uid = str(row["id_auth_supabase"])
    token = create_access_token(uid, row["correo"], role_lower, int(row["id_usuario"]))
    nombre = f"{row.get('primer_nombre') or ''} {row.get('primer_apellido') or ''}".strip()

    return {
        "success": True,
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": uid,
            "id_usuario": int(row["id_usuario"]),
            "email": row["correo"],
            "role": role_lower,
            "nombre": nombre,
            "username": row.get("username"),
            "avatar_url": row.get("avatar_url"),
        },
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(body: RegisterPayload):
    """Registra un nuevo usuario en PostgreSQL 17 con hash bcrypt y emite JWT."""
    settings = get_settings()
    if settings.DB_BACKEND != "postgres":
        raise HTTPException(
            status_code=501,
            detail="El registro directo en API está habilitado cuando DB_BACKEND=postgres.",
        )

    _validate_password_strength(body.password)
    email_norm = body.email.strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email_norm):
        raise HTTPException(status_code=400, detail="Formato de correo inválido.")

    from db_postgres import execute_sql

    existing = execute_sql(
        "SELECT 1 FROM seguridad.usuarios WHERE LOWER(correo) = %s LIMIT 1",
        [email_norm],
        fetch="one",
    )
    if existing:
        raise HTTPException(status_code=409, detail="Ya existe una cuenta registrada con este correo.")

    rol_solicitado = (body.rol or "comprador").strip().lower()
    if rol_solicitado not in ("comprador", "vendedor"):
        rol_solicitado = "comprador"
    rol_db = "VENDEDOR" if rol_solicitado == "vendedor" else "COMPRADOR"

    rol_row = execute_sql(
        "SELECT id_rol FROM seguridad.roles WHERE nombre = %s LIMIT 1",
        [rol_db],
        fetch="one",
    )
    if not rol_row:
        raise HTTPException(status_code=500, detail="Rol base no configurado en seguridad.roles.")

    p_nom, s_nom, p_ape, s_ape = _split_nombre(body.nombre)
    new_uuid = str(uuid.uuid4())
    pw_hash = hash_password(body.password)

    created = execute_sql(
        """
        INSERT INTO seguridad.usuarios (
            id_auth_supabase, id_rol, primer_nombre, segundo_nombre,
            primer_apellido, segundo_apellido, correo, telefono,
            contrasena, password_hash, ciudad, activo
        )
        VALUES (%s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, TRUE)
        RETURNING id_usuario, id_auth_supabase, correo, primer_nombre, primer_apellido
        """,
        [
            new_uuid,
            rol_row["id_rol"],
            p_nom,
            s_nom,
            p_ape,
            s_ape,
            email_norm,
            body.telefono,
            pw_hash,
            pw_hash,
            body.ciudad,
        ],
        fetch="one",
    )

    token = create_access_token(new_uuid, email_norm, rol_solicitado, int(created["id_usuario"]))
    return {
        "success": True,
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": new_uuid,
            "id_usuario": int(created["id_usuario"]),
            "email": email_norm,
            "role": rol_solicitado,
            "nombre": f"{created['primer_nombre']} {created['primer_apellido']}".strip(),
        },
    }


@router.get("/me")
async def me(user=Depends(get_current_user)):
    """Retorna la identidad del usuario autenticado."""
    client = get_admin_client()
    resp = (
        client.schema("seguridad")
        .from_("usuarios")
        .select("id_usuario, id_auth_supabase, correo, primer_nombre, primer_apellido, username, avatar_url, ciudad, roles!inner(nombre)")
        .eq("id_auth_supabase", str(user.id))
        .single()
        .execute()
    )
    data = resp.data or {}
    rol_obj = data.get("roles") or {}
    role_lower = (rol_obj.get("nombre") if isinstance(rol_obj, dict) else None) or getattr(user, "role", "comprador")
    return {
        "success": True,
        "user": {
            "id": str(user.id),
            "id_usuario": data.get("id_usuario"),
            "email": data.get("correo") or user.email,
            "role": str(role_lower).lower(),
            "nombre": f"{data.get('primer_nombre') or ''} {data.get('primer_apellido') or ''}".strip(),
            "username": data.get("username"),
            "avatar_url": data.get("avatar_url"),
            "ciudad": data.get("ciudad"),
        },
    }


@router.post("/change-password")
async def change_password(
    body: ChangePasswordPayload,
    user=Depends(get_current_user),
    token: str = Depends(get_token),
):
    """
    Cambia la contraseña del usuario autenticado.
    Valida la contraseña actual y la fortaleza de la nueva.
    """
    _validate_password_strength(body.newPassword)

    anon = get_anon_client()
    try:
        anon.auth.sign_in_with_password({
            "email": user.email,
            "password": body.currentPassword,
        })
    except Exception:
        raise HTTPException(
            status_code=403,
            detail="La contraseña actual es incorrecta.",
        )

    admin = get_admin_client()
    try:
        admin.auth.admin.update_user_by_id(user.id, {"password": body.newPassword})
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error al actualizar la contraseña: {e}",
        )

    return {"success": True, "message": "Contraseña actualizada correctamente."}
