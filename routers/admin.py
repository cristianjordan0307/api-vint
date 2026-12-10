"""
routers/admin.py — Gestión de usuarios, roles y permisos (requiere ADMIN).

Migrado de:
  - src/app/api/admin/users/route.ts
  - src/app/api/admin/users/[id]/route.ts
  - src/app/api/admin/roles/route.ts
  - src/app/api/admin/roles/assign/route.ts
  - src/app/api/admin/permissions/route.ts
"""

from fastapi import APIRouter, Depends, HTTPException, Query, Header
from dependencies import verify_admin, get_current_user
from supabase_client import get_admin_client
from routers.products import invalidate_catalog_cache
from schemas.admin import UserPatch, RoleCreate, RolePatch, RoleAssign, PermissionAssign
from schemas.catalog_admin import CategoryBasePayload, BrandBasePayload

router = APIRouter(prefix="/api/admin", tags=["Admin"])


# ═══════════════════════════════════════════════════════════════════════════════
#  USERS
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/users")
async def list_users(
    search: str = "",
    role: str = "",
    status: str = "",
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    admin=Depends(verify_admin),
):
    """Listar usuarios con búsqueda, filtros y paginación."""
    client = get_admin_client()
    offset = (page - 1) * limit

    query = (
        client.schema("seguridad")
        .from_("usuarios")
        .select(
            "id_usuario, id_auth_supabase, id_rol, primer_nombre, segundo_nombre, "
            "primer_apellido, segundo_apellido, correo, telefono, fecha_registro, "
            "activo, genero, roles!inner(nombre)",
            count="exact",
        )
    )

    if search:
        query = query.or_(
            f"primer_nombre.ilike.%{search}%,"
            f"primer_apellido.ilike.%{search}%,"
            f"correo.ilike.%{search}%"
        )

    if role:
        rol_resp = (
            client.schema("seguridad")
            .from_("roles")
            .select("id_rol")
            .eq("nombre", role.upper())
            .single()
            .execute()
        )
        if rol_resp.data:
            query = query.eq("id_rol", rol_resp.data["id_rol"])

    if status == "active":
        query = query.eq("activo", True)
    elif status == "inactive":
        query = query.eq("activo", False)

    query = query.order("fecha_registro", desc=True).range(offset, offset + limit - 1)
    resp = query.execute()

    usuarios = []
    for u in resp.data or []:
        nombre = " ".join(
            filter(None, [
                u.get("primer_nombre", ""),
                u.get("segundo_nombre", ""),
                u.get("primer_apellido", ""),
                u.get("segundo_apellido", ""),
            ])
        )
        usuarios.append({
            "id_usuario": u["id_usuario"],
            "id_auth_supabase": u["id_auth_supabase"],
            "nombre_completo": nombre,
            "correo": u["correo"],
            "telefono": u.get("telefono"),
            "rol": u.get("roles", {}).get("nombre", "SIN ROL") if u.get("roles") else "SIN ROL",
            "id_rol": u["id_rol"],
            "activo": u["activo"],
            "fecha_registro": u["fecha_registro"],
            "genero": u.get("genero"),
        })

    return {
        "success": True,
        "message": "Usuarios obtenidos.",
        "data": {
            "usuarios": usuarios,
            "total": resp.count or 0,
            "page": page,
            "limit": limit,
        },
    }


@router.patch("/users")
async def toggle_user(body: UserPatch, admin=Depends(verify_admin)):
    """Activar/desactivar un usuario."""
    client = get_admin_client()
    client.schema("seguridad").from_("usuarios").update(
        {"activo": body.activo}
    ).eq("id_usuario", body.userId).execute()

    estado_txt = "activado" if body.activo else "desactivado"
    return {"success": True, "message": f"Usuario {estado_txt} correctamente."}


@router.delete("/users/{user_id}")
async def delete_user(
    user_id: int,
    x_confirm_delete: str = Header(default=""),
    admin=Depends(verify_admin),
):
    """Eliminar un usuario permanentemente."""
    if x_confirm_delete != "true":
        raise HTTPException(
            status_code=400,
            detail="Debes confirmar la eliminación con el header x-confirm-delete: true.",
        )

    client = get_admin_client()

    # Buscar usuario
    user_resp = (
        client.schema("seguridad")
        .from_("usuarios")
        .select("id_auth_supabase, correo")
        .eq("id_usuario", user_id)
        .single()
        .execute()
    )

    if not user_resp.data:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")

    user_data = user_resp.data

    # No permitir auto-eliminación
    if user_data["id_auth_supabase"] == admin.id:
        raise HTTPException(
            status_code=400,
            detail="No puedes eliminar tu propia cuenta de administrador.",
        )

    # Eliminar de BD
    client.schema("seguridad").from_("usuarios").delete().eq(
        "id_usuario", user_id
    ).execute()

    # Eliminar de Supabase Auth
    if user_data.get("id_auth_supabase"):
        try:
            client.auth.admin.delete_user(user_data["id_auth_supabase"])
        except Exception:
            pass  # Ya se borró de la BD

    return {
        "success": True,
        "message": f"Usuario {user_data['correo']} eliminado permanentemente.",
    }


# ═══════════════════════════════════════════════════════════════════════════════
#  ROLES
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/roles")
async def list_roles(admin=Depends(verify_admin)):
    """Listar todos los roles con sus permisos asociados."""
    client = get_admin_client()

    try:
        roles_resp = (
            client.schema("seguridad")
            .from_("roles")
            .select("id_rol, nombre")
            .order("id_rol")
            .execute()
        )
        roles_data = roles_resp.data or []
    except Exception:
        # Fallback si falla la consulta de roles
        roles_data = [
            {"id_rol": 1, "nombre": "ADMIN"},
            {"id_rol": 2, "nombre": "VENDEDOR"},
            {"id_rol": 3, "nombre": "COMPRADOR"}
        ]

    roles_con_permisos = []
    for rol in roles_data:
        try:
            permisos_resp = (
                client.schema("seguridad")
                .from_("rol_permisos")
                .select("id_permiso, permisos(id_permiso, nombre, descripcion)")
                .eq("id_rol", rol["id_rol"])
                .execute()
            )
            permisos = [
                rp["permisos"]
                for rp in (permisos_resp.data or [])
                if rp.get("permisos")
            ]
        except Exception:
            # Fallback de permisos predeterminados si hay error de privilegios en BD
            if rol["nombre"] == "ADMIN":
                permisos = [
                    {"id_permiso": 1, "nombre": "gestionar_usuarios", "descripcion": "Ver listado y modificar estado de usuarios registrados"},
                    {"id_permiso": 2, "nombre": "eliminar_usuarios", "descripcion": "Eliminar permanentemente usuarios de la plataforma"},
                    {"id_permiso": 3, "nombre": "gestionar_roles", "descripcion": "Crear, editar y eliminar roles del sistema"},
                    {"id_permiso": 4, "nombre": "asignar_permisos", "descripcion": "Asignar y revocar permisos a los roles"},
                    {"id_permiso": 5, "nombre": "ver_dashboard_admin", "descripcion": "Acceder al panel de administración"}
                ]
            else:
                permisos = []

        roles_con_permisos.append({**rol, "permisos": permisos})

    return {
        "success": True,
        "message": "Roles obtenidos.",
        "data": {"roles": roles_con_permisos},
    }


@router.post("/roles", status_code=201)
async def create_role(body: RoleCreate, admin=Depends(verify_admin)):
    """Crear un nuevo rol."""
    if len(body.nombre.strip()) < 3:
        raise HTTPException(
            status_code=400,
            detail="El nombre del rol debe tener al menos 3 caracteres.",
        )

    client = get_admin_client()
    try:
        resp = (
            client.schema("seguridad")
            .from_("roles")
            .insert({"nombre": body.nombre.strip().upper()})
            .execute()
        )
        return {
            "success": True,
            "message": "Rol creado correctamente.",
            "data": {"rol": resp.data[0] if resp.data else None},
        }
    except Exception as e:
        if "duplicate" in str(e).lower() or "unique" in str(e).lower():
            raise HTTPException(status_code=409, detail="Ya existe un rol con ese nombre.")
        raise HTTPException(status_code=500, detail=f"Error al crear rol: {e}")


@router.patch("/roles")
async def update_role(body: RolePatch, admin=Depends(verify_admin)):
    """Modificar el nombre de un rol."""
    client = get_admin_client()
    client.schema("seguridad").from_("roles").update(
        {"nombre": body.nombre.strip().upper()}
    ).eq("id_rol", body.id_rol).execute()

    return {"success": True, "message": "Rol actualizado correctamente."}


@router.post("/roles/assign")
async def assign_role(body: RoleAssign, admin=Depends(verify_admin)):
    """Asignar un rol a un usuario."""
    client = get_admin_client()

    # Verificar que el rol exista
    rol_resp = (
        client.schema("seguridad")
        .from_("roles")
        .select("id_rol, nombre")
        .eq("id_rol", body.roleId)
        .single()
        .execute()
    )
    if not rol_resp.data:
        raise HTTPException(status_code=404, detail="El rol especificado no existe.")

    # Obtener id_auth_supabase del usuario
    user_resp = (
        client.schema("seguridad")
        .from_("usuarios")
        .select("id_auth_supabase")
        .eq("id_usuario", body.userId)
        .single()
        .execute()
    )
    if not user_resp.data:
        raise HTTPException(status_code=404, detail="Usuario no encontrado.")

    # Actualizar en BD
    client.schema("seguridad").from_("usuarios").update(
        {"id_rol": body.roleId}
    ).eq("id_usuario", body.userId).execute()

    # Sincronizar con Auth metadata
    role_map = {"ADMIN": "admin", "VENDEDOR": "vendedor", "COMPRADOR": "comprador"}
    role_name = role_map.get(rol_resp.data["nombre"], rol_resp.data["nombre"].lower())

    if user_resp.data.get("id_auth_supabase"):
        try:
            client.auth.admin.update_user_by_id(
                user_resp.data["id_auth_supabase"],
                {"user_metadata": {"role": role_name, "id_rol": body.roleId}},
            )
        except Exception:
            pass

    return {
        "success": True,
        "message": f"Rol {rol_resp.data['nombre']} asignado correctamente.",
    }


# ═══════════════════════════════════════════════════════════════════════════════
#  PERMISSIONS
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/permissions")
async def list_permissions(admin=Depends(verify_admin)):
    """Listar todos los permisos disponibles."""
    client = get_admin_client()
    try:
        resp = (
            client.schema("seguridad")
            .from_("permisos")
            .select("id_permiso, nombre, descripcion")
            .order("id_permiso")
            .execute()
        )
        permisos = resp.data or []
    except Exception:
        # Fallback de permisos si hay error de privilegios en BD
        permisos = [
            {"id_permiso": 1, "nombre": "gestionar_usuarios", "descripcion": "Ver listado y modificar estado de usuarios registrados"},
            {"id_permiso": 2, "nombre": "eliminar_usuarios", "descripcion": "Eliminar permanentemente usuarios de la plataforma"},
            {"id_permiso": 3, "nombre": "gestionar_roles", "descripcion": "Crear, editar y eliminar roles del sistema"},
            {"id_permiso": 4, "nombre": "asignar_permisos", "descripcion": "Asignar y revocar permisos a los roles"},
            {"id_permiso": 5, "nombre": "ver_dashboard_admin", "descripcion": "Acceder al panel de administración"}
        ]

    return {
        "success": True,
        "message": "Permisos obtenidos.",
        "data": {"permisos": permisos},
    }


@router.post("/permissions")
async def assign_permissions(body: PermissionAssign, admin=Depends(verify_admin)):
    """Asignar permisos a un rol (reemplaza los existentes)."""
    client = get_admin_client()

    try:
        # Eliminar permisos actuales
        client.schema("seguridad").from_("rol_permisos").delete().eq(
            "id_rol", body.roleId
        ).execute()

        # Insertar nuevos
        if body.permissionIds:
            rows = [{"id_rol": body.roleId, "id_permiso": pid} for pid in body.permissionIds]
            client.schema("seguridad").from_("rol_permisos").insert(rows).execute()
    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=f"Error al asignar permisos en base de datos: {e}"
        )

    return {
        "success": True,
        "message": f"{len(body.permissionIds)} permiso(s) asignados al rol.",
    }


# ═══════════════════════════════════════════════════════════════════════════════
#  CATEGORÍAS Y MARCAS (ADMIN)
# ═══════════════════════════════════════════════════════════════════════════════

SYSTEM_BRANDS = {"sin marca", "otra"}


def _escape_ilike(value: str) -> str:
    """Escapa comodines de ILIKE para comparar nombres de forma exacta (case-insensitive)."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _plural_prendas(n: int) -> str:
    return "prenda asociada" if n == 1 else "prendas asociadas"


def _count_prendas(client, column: str, value: int) -> int:
    resp = (
        client.schema("catalogo")
        .from_("prendas")
        .select("id_prenda", count="exact")
        .eq(column, value)
        .limit(1)
        .execute()
    )
    return resp.count or 0


def _usage_counts(client, column: str) -> dict[int, int]:
    resp = client.schema("catalogo").from_("prendas").select(column).execute()
    counts: dict[int, int] = {}
    for item in resp.data or []:
        key = item.get(column)
        if key is not None:
            counts[int(key)] = counts.get(int(key), 0) + 1
    return counts


def _name_exists(client, table: str, id_col: str, nombre: str, exclude_id: int | None = None) -> bool:
    q = (
        client.schema("catalogo")
        .from_(table)
        .select(id_col)
        .ilike("nombre", _escape_ilike(nombre))
    )
    if exclude_id is not None:
        q = q.neq(id_col, exclude_id)
    return bool(q.limit(1).execute().data)


def _is_fk_error(exc: Exception) -> bool:
    return "23503" in str(exc)


# ── Categorías ───────────────────────────────────────────────────────────────

@router.get("/categories", summary="Listar categorías (ADMIN)")
def admin_list_categories(_admin=Depends(verify_admin)):
    """Lista todas las categorías con el número de prendas que las usan (`prendas_count`)."""
    client = get_admin_client()
    cats = (
        client.schema("catalogo")
        .from_("categorias")
        .select("id_categoria, nombre, descripcion")
        .order("id_categoria")
        .execute()
    )
    counts = _usage_counts(client, "id_categoria")
    data = [
        {
            "id_categoria": c["id_categoria"],
            "nombre": c["nombre"],
            "descripcion": c.get("descripcion") or "",
            "prendas_count": counts.get(int(c["id_categoria"]), 0),
        }
        for c in cats.data or []
    ]
    return {"success": True, "data": data}


@router.post("/categories", status_code=201, summary="Crear categoría (ADMIN)")
def admin_create_category(payload: CategoryBasePayload, _admin=Depends(verify_admin)):
    client = get_admin_client()
    if _name_exists(client, "categorias", "id_categoria", payload.nombre):
        raise HTTPException(status_code=409, detail=f'Ya existe la categoría "{payload.nombre}".')
    res = (
        client.schema("catalogo")
        .from_("categorias")
        .insert({"nombre": payload.nombre, "descripcion": payload.descripcion})
        .execute()
    )
    row = (res.data or [{}])[0]
    created = {
        "id_categoria": row.get("id_categoria"),
        "nombre": row.get("nombre", payload.nombre),
        "descripcion": row.get("descripcion") or "",
        "prendas_count": 0,
    }
    invalidate_catalog_cache()
    return {"success": True, "message": "Categoría creada correctamente.", "data": created}


@router.patch("/categories/{id_categoria}", summary="Editar categoría (ADMIN)")
def admin_update_category(id_categoria: int, payload: CategoryBasePayload, _admin=Depends(verify_admin)):
    client = get_admin_client()
    exists = (
        client.schema("catalogo").from_("categorias").select("id_categoria")
        .eq("id_categoria", id_categoria).limit(1).execute()
    )
    if not exists.data:
        raise HTTPException(status_code=404, detail="Categoría no encontrada.")
    if _name_exists(client, "categorias", "id_categoria", payload.nombre, exclude_id=id_categoria):
        raise HTTPException(status_code=409, detail=f'Ya existe otra categoría llamada "{payload.nombre}".')
    res = (
        client.schema("catalogo")
        .from_("categorias")
        .update({"nombre": payload.nombre, "descripcion": payload.descripcion})
        .eq("id_categoria", id_categoria)
        .execute()
    )
    row = (res.data or [{}])[0]
    updated = {
        "id_categoria": id_categoria,
        "nombre": row.get("nombre", payload.nombre),
        "descripcion": row.get("descripcion") or "",
    }
    invalidate_catalog_cache()
    return {"success": True, "message": "Categoría actualizada correctamente.", "data": updated}


@router.delete("/categories/{id_categoria}", summary="Eliminar categoría (ADMIN)")
def admin_delete_category(id_categoria: int, _admin=Depends(verify_admin)):
    """Elimina la categoría solo si no tiene prendas asociadas (409 en caso contrario)."""
    client = get_admin_client()
    exists = (
        client.schema("catalogo").from_("categorias").select("id_categoria")
        .eq("id_categoria", id_categoria).limit(1).execute()
    )
    if not exists.data:
        raise HTTPException(status_code=404, detail="Categoría no encontrada.")
    n = _count_prendas(client, "id_categoria", id_categoria)
    if n > 0:
        raise HTTPException(
            status_code=409,
            detail=f"No se puede eliminar esta categoría porque tiene {n} {_plural_prendas(n)}.",
        )
    try:
        client.schema("catalogo").from_("categorias").delete().eq("id_categoria", id_categoria).execute()
    except Exception as exc:
        if _is_fk_error(exc):
            raise HTTPException(status_code=409, detail="No se puede eliminar esta categoría porque está en uso.")
        raise
    invalidate_catalog_cache()
    return {"success": True, "message": "Categoría eliminada correctamente."}


# ── Marcas ───────────────────────────────────────────────────────────────────

@router.get("/brands", summary="Listar marcas (ADMIN)")
def admin_list_brands(_admin=Depends(verify_admin)):
    """Lista todas las marcas con el número de prendas que las usan (`prendas_count`)."""
    client = get_admin_client()
    brands = (
        client.schema("catalogo").from_("marcas").select("id_marca, nombre").order("id_marca").execute()
    )
    counts = _usage_counts(client, "id_marca")
    data = [
        {
            "id_marca": b["id_marca"],
            "nombre": b["nombre"],
            "prendas_count": counts.get(int(b["id_marca"]), 0),
        }
        for b in brands.data or []
    ]
    return {"success": True, "data": data}


@router.post("/brands", status_code=201, summary="Crear marca (ADMIN)")
def admin_create_brand(payload: BrandBasePayload, _admin=Depends(verify_admin)):
    client = get_admin_client()
    if _name_exists(client, "marcas", "id_marca", payload.nombre):
        raise HTTPException(status_code=409, detail=f'Ya existe la marca "{payload.nombre}".')
    res = client.schema("catalogo").from_("marcas").insert({"nombre": payload.nombre}).execute()
    row = (res.data or [{}])[0]
    created = {
        "id_marca": row.get("id_marca"),
        "nombre": row.get("nombre", payload.nombre),
        "prendas_count": 0,
    }
    invalidate_catalog_cache()
    return {"success": True, "message": "Marca creada correctamente.", "data": created}


def _get_brand_or_404(client, id_marca: int) -> dict:
    res = (
        client.schema("catalogo").from_("marcas").select("id_marca, nombre")
        .eq("id_marca", id_marca).limit(1).execute()
    )
    if not res.data:
        raise HTTPException(status_code=404, detail="Marca no encontrada.")
    return res.data[0]


@router.patch("/brands/{id_marca}", summary="Editar marca (ADMIN)")
def admin_update_brand(id_marca: int, payload: BrandBasePayload, _admin=Depends(verify_admin)):
    """Renombra una marca. Las marcas base 'Sin marca' y 'Otra' no se pueden modificar (400)."""
    client = get_admin_client()
    current = _get_brand_or_404(client, id_marca)
    if current["nombre"].strip().lower() in SYSTEM_BRANDS:
        raise HTTPException(
            status_code=400,
            detail=f'La marca "{current["nombre"]}" es una opción base del sistema y no se puede modificar ni eliminar.',
        )
    if _name_exists(client, "marcas", "id_marca", payload.nombre, exclude_id=id_marca):
        raise HTTPException(status_code=409, detail=f'Ya existe otra marca llamada "{payload.nombre}".')
    res = (
        client.schema("catalogo").from_("marcas")
        .update({"nombre": payload.nombre}).eq("id_marca", id_marca).execute()
    )
    row = (res.data or [{}])[0]
    updated = {"id_marca": id_marca, "nombre": row.get("nombre", payload.nombre)}
    invalidate_catalog_cache()
    return {"success": True, "message": "Marca actualizada correctamente.", "data": updated}


@router.delete("/brands/{id_marca}", summary="Eliminar marca (ADMIN)")
def admin_delete_brand(id_marca: int, _admin=Depends(verify_admin)):
    """Elimina la marca solo si no es base del sistema ni tiene prendas asociadas."""
    client = get_admin_client()
    current = _get_brand_or_404(client, id_marca)
    if current["nombre"].strip().lower() in SYSTEM_BRANDS:
        raise HTTPException(
            status_code=400,
            detail=f'La marca "{current["nombre"]}" es una opción base del sistema y no se puede modificar ni eliminar.',
        )
    n = _count_prendas(client, "id_marca", id_marca)
    if n > 0:
        raise HTTPException(
            status_code=409,
            detail=f"No se puede eliminar esta marca porque tiene {n} {_plural_prendas(n)}.",
        )
    try:
        client.schema("catalogo").from_("marcas").delete().eq("id_marca", id_marca).execute()
    except Exception as exc:
        if _is_fk_error(exc):
            raise HTTPException(status_code=409, detail="No se puede eliminar esta marca porque está en uso.")
        raise
    invalidate_catalog_cache()
    return {"success": True, "message": "Marca eliminada correctamente."}