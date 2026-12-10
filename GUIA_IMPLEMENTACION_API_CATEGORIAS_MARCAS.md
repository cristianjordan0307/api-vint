# Guía de Implementación: Endpoints de Categorías y Marcas en `api-vint` (FastAPI)

Este documento especifica exactamente qué endpoints, validaciones, esquemas Pydantic y consultas a base de datos deben implementarse en el backend **`api-vint` (FastAPI)** para que la gestión de **Categorías y Marcas** del panel de administrador y los selectores de usuarios en el frontend Next.js funcionen de extremo a extremo.

> **Importante para el agente de `api-vint`:**
> El frontend Next.js **no** mantiene endpoints propios para administrar categorías ni marcas: todas las operaciones administrativas se envían directamente a `${API_BASE_URL}` (`AdminDashboard.tsx`), y los selectores de usuario leen las categorías y marcas reales desde la base de datos / API pública (`services/products.ts`).
> Adapta los imports de autenticación (`verify_admin`), configuración (`DB_BACKEND`) y clientes de BD (`supabase_client`, `db_postgres`) a los nombres exactos que ya existan en `api-vint`.

---

## 1. Esquema de Base de Datos (`catalogo`)

Tablas involucradas en PostgreSQL / Supabase:

```sql
CREATE TABLE IF NOT EXISTS catalogo.categorias (
    id_categoria SERIAL       PRIMARY KEY,
    nombre       VARCHAR(50)  NOT NULL UNIQUE,
    descripcion  VARCHAR(200)
);

CREATE TABLE IF NOT EXISTS catalogo.marcas (
    id_marca SERIAL      PRIMARY KEY,
    nombre   VARCHAR(50) NOT NULL UNIQUE
);

-- Referenciadas por:
-- catalogo.prendas (
--   id_categoria INT REFERENCES catalogo.categorias(id_categoria),
--   id_marca     INT REFERENCES catalogo.marcas(id_marca)
-- )
```

### Notas de integridad en BD
1. Si la base de datos fue restaurada/migrada manualmente, verificar que las secuencias de `id_categoria` e `id_marca` estén sincronizadas para evitar errores `23505` al hacer `INSERT`:
   ```sql
   SELECT setval(pg_get_serial_sequence('catalogo.categorias', 'id_categoria'), COALESCE((SELECT MAX(id_categoria) FROM catalogo.categorias), 1));
   SELECT setval(pg_get_serial_sequence('catalogo.marcas', 'id_marca'), COALESCE((SELECT MAX(id_marca) FROM catalogo.marcas), 1));
   ```
2. Las marcas base **`Sin marca`** y **`Otra`** son usadas por el selector de publicación de prendas (`ProductModal.tsx`) y por el backend de prendas. **No deben renombrarse ni eliminarse**.

---

## 2. Contrato de Endpoints Esperado por el Frontend

### 2.1. Endpoints de Administración (requieren rol `ADMIN` vía `Authorization: Bearer <token>`)

| Método | Ruta | Uso en `AdminDashboard.tsx` | Respuesta exitosa |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/admin/categories` | Listar categorías actuales + conteo de uso | `200 OK` `{ "success": true, "data": [...] }` |
| `POST` | `/api/admin/categories` | Crear nueva categoría | `201 Created` `{ "success": true, "message": "...", "data": {...} }` |
| `PATCH` | `/api/admin/categories/{id_categoria}` | Editar nombre/descripción | `200 OK` `{ "success": true, "message": "...", "data": {...} }` |
| `DELETE` | `/api/admin/categories/{id_categoria}` | Eliminar categoría si no tiene prendas | `200 OK` `{ "success": true, "message": "..." }` |
| `GET` | `/api/admin/brands` | Listar marcas actuales + conteo de uso | `200 OK` `{ "success": true, "data": [...] }` |
| `POST` | `/api/admin/brands` | Crear nueva marca | `201 Created` `{ "success": true, "message": "...", "data": {...} }` |
| `PATCH` | `/api/admin/brands/{id_marca}` | Editar nombre de marca | `200 OK` `{ "success": true, "message": "...", "data": {...} }` |
| `DELETE` | `/api/admin/brands/{id_marca}` | Eliminar marca si no es base ni tiene prendas | `200 OK` `{ "success": true, "message": "..." }` |

### 2.2. Endpoints Públicos de Catálogo (consumidos por vendedores y compradores)

| Método | Ruta | Consumidores en Frontend | Formato esperado |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/products/categories` | `services/products.ts` (`getCategories`), `AdminDashboard.tsx` fallback | `{ "success": true, "data": [{ "id_categoria": 1, "nombre": "...", "descripcion": "..." }] }` (o array directo) |
| `GET` | `/api/products/marcas` | `services/products.ts` (`getMarcas`), `ProductModal.tsx` | `{ "success": true, "data": [{ "id_marca": 1, "nombre": "..." }] }` (o array directo) |
| `GET` | `/api/products/brands` | Alias compatible con `AdminDashboard.tsx` y `getMarcas()` | Mismo payload que `/api/products/marcas` |

> **Nota:** En `AdminDashboard.tsx` el panel intenta primero `GET /api/admin/categories` y `GET /api/admin/brands` (para recibir también `prendas_count`). En las tablas se muestran todas las categorías y marcas ordenadas, con acciones de **Editar** y **Eliminar**. El frontend lee errores usando `json.detail || json.message`.

---

## 3. Reglas de Validación y Negocio

1. **Autenticación y Autorización (`/api/admin/*`):**
   - Validar el token JWT (Supabase JWT en modo `supabase` o JWT propio en modo `postgres`).
   - Verificar en `seguridad.usuarios` + `seguridad.roles` que el usuario tenga rol `ADMIN` y `activo = TRUE`.
   - Devolver `401` si no hay token o es inválido, y `403` si el usuario no es `ADMIN`.
2. **Validación de campos:**
   - `nombre`: obligatorio, aplicar `.strip()`, mínimo `2` caracteres, máximo `50` caracteres (`400` / `422` si falla).
   - `descripcion` (solo categorías): opcional, aplicar `.strip()`, máximo `200` caracteres (`None` si viene vacía).
3. **Unicidad sin distinción de mayúsculas/minúsculas (`409 Conflict`):**
   - Antes de insertar o actualizar, comprobar si ya existe otro registro con el mismo nombre usando comparación case-insensitive (`ILIKE` / `LOWER(nombre) = LOWER(...)`).
   - Si existe, responder `HTTP 409` con `detail`: `"Ya existe la categoría \"...\"."` o `"Ya existe la marca \"...\"."`.
4. **Conteo de uso (`prendas_count`):**
   - En `GET /api/admin/categories` y `GET /api/admin/brands`, calcular cuántas filas en `catalogo.prendas` referencian cada `id_categoria` / `id_marca` y devolver `prendas_count: int`.
5. **Protección al eliminar (`409 Conflict`):**
   - Antes de eliminar en `DELETE`, contar cuántas prendas en `catalogo.prendas` usan ese `id_categoria` / `id_marca`.
   - Si `count > 0`, **no eliminar** y responder `HTTP 409` con mensaje claro:
     `"No se puede eliminar esta categoría porque tiene N prenda(s) asociada(s)."` (o marca).
   - Capturar también cualquier error FK `23503` por seguridad.
6. **Protección de marcas base del sistema (`400 Bad Request`):**
   - Si el nombre actual (en minúsculas) de la marca es `"sin marca"` u `"otra"`, bloquear `PATCH` y `DELETE` devolviendo `HTTP 400`:
     `"La marca \"...\" es una opción base del sistema y no se puede modificar ni eliminar."`
7. **Visibilidad inmediata para usuarios:**
   - Los endpoints públicos `/api/products/categories`, `/api/products/marcas` y `/api/products/brands` deben consultar la base de datos en vivo (sin caché en memoria ni `Cache-Control` largo; incluir `Cache-Control: no-store` si aplica) y devolver orden alfabético por `nombre`.
   - Al publicar una prenda (`POST /api/products` o `POST /api/prendas`), aceptar dinámicamente cualquier `id_categoria` e `id_marca` existente en `catalogo.categorias` y `catalogo.marcas` (sin listas hardcodeadas de IDs permitidos).

---

## 4. Schemas Pydantic (`schemas/catalog_admin.py` o agregar en `schemas/`)

```python
from typing import Optional
from pydantic import BaseModel, Field, field_validator


class CategoryBasePayload(BaseModel):
    nombre: str = Field(..., min_length=2, max_length=50)
    descripcion: Optional[str] = Field(default=None, max_length=200)

    @field_validator("nombre")
    @classmethod
    def clean_nombre(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("El nombre de la categoría debe tener al menos 2 caracteres.")
        if len(cleaned) > 50:
            raise ValueError("El nombre de la categoría no puede superar los 50 caracteres.")
        return cleaned

    @field_validator("descripcion")
    @classmethod
    def clean_descripcion(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        cleaned = v.strip()
        if not cleaned:
            return None
        if len(cleaned) > 200:
            raise ValueError("La descripción no puede superar los 200 caracteres.")
        return cleaned


class BrandBasePayload(BaseModel):
    nombre: str = Field(..., min_length=2, max_length=50)

    @field_validator("nombre")
    @classmethod
    def clean_nombre(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("El nombre de la marca debe tener al menos 2 caracteres.")
        if len(cleaned) > 50:
            raise ValueError("El nombre de la marca no puede superar los 50 caracteres.")
        return cleaned
```

---

## 5. Implementación de Referencia (Modo Dual: `supabase` | `postgres`)

> **Instrucción para el agente:** Revisa cómo están implementados actualmente `routers/admin.py`, `routers/products.py`, `dependencies.py` y `db_postgres.py` / `supabase_client.py` en `api-vint`, y adapta las llamadas de acceso a datos al patrón exacto del proyecto (síncrono o asíncrono según el driver usado en `api-vint`, p. ej. `psycopg` / `asyncpg` / `supabase-py`).

### 5.1. Endpoints Administrativos en `routers/admin.py`

```python
from fastapi import APIRouter, Depends, HTTPException, status
# Ajustar imports según estructura real de api-vint:
# from dependencies import verify_admin
# from config import DB_BACKEND
# from supabase_client import get_supabase_admin
# from db_postgres import get_db_connection
# from schemas.catalog_admin import CategoryBasePayload, BrandBasePayload

SYSTEM_BRANDS = {"sin marca", "otra"}

# ==============================================================================
# CATEGORÍAS (ADMIN)
# ==============================================================================

@router.get("/categories")
def admin_list_categories(_admin=Depends(verify_admin)):
    if DB_BACKEND == "postgres":
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute("""
                SELECT
                    c.id_categoria,
                    c.nombre,
                    COALESCE(c.descripcion, '') AS descripcion,
                    COUNT(p.id_prenda)::INT AS prendas_count
                FROM catalogo.categorias c
                LEFT JOIN catalogo.prendas p ON p.id_categoria = c.id_categoria
                GROUP BY c.id_categoria, c.nombre, c.descripcion
                ORDER BY c.id_categoria ASC
            """)
            rows = cur.fetchall()
            # Si cursor no devuelve dicts, mapear columnas explícitamente:
            data = [
                {
                    "id_categoria": r[0] if not isinstance(r, dict) else r["id_categoria"],
                    "nombre": r[1] if not isinstance(r, dict) else r["nombre"],
                    "descripcion": r[2] if not isinstance(r, dict) else r["descripcion"],
                    "prendas_count": r[3] if not isinstance(r, dict) else r["prendas_count"],
                }
                for r in rows
            ]
            return {"success": True, "data": data}

    supabase = get_supabase_admin()
    cats_res = (
        supabase.schema("catalogo")
        .from_("categorias")
        .select("id_categoria, nombre, descripcion")
        .order("id_categoria", desc=False)
        .execute()
    )
    prendas_res = (
        supabase.schema("catalogo")
        .from_("prendas")
        .select("id_categoria")
        .execute()
    )
    counts: dict[int, int] = {}
    for item in (prendas_res.data or []):
        cid = item.get("id_categoria")
        if cid is not None:
            counts[int(cid)] = counts.get(int(cid), 0) + 1

    data = [
        {
            "id_categoria": c["id_categoria"],
            "nombre": c["nombre"],
            "descripcion": c.get("descripcion") or "",
            "prendas_count": counts.get(int(c["id_categoria"]), 0),
        }
        for c in (cats_res.data or [])
    ]
    return {"success": True, "data": data}


@router.post("/categories", status_code=status.HTTP_201_CREATED)
def admin_create_category(payload: CategoryBasePayload, _admin=Depends(verify_admin)):
    if DB_BACKEND == "postgres":
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id_categoria FROM catalogo.categorias WHERE LOWER(nombre) = LOWER(%s) LIMIT 1",
                (payload.nombre,),
            )
            if cur.fetchone():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f'Ya existe la categoría "{payload.nombre}".',
                )
            cur.execute(
                """
                INSERT INTO catalogo.categorias (nombre, descripcion)
                VALUES (%s, %s)
                RETURNING id_categoria, nombre, COALESCE(descripcion, '')
                """,
                (payload.nombre, payload.descripcion),
            )
            row = cur.fetchone()
            conn.commit()
            created = {
                "id_categoria": row[0] if not isinstance(row, dict) else row["id_categoria"],
                "nombre": row[1] if not isinstance(row, dict) else row["nombre"],
                "descripcion": row[2] if not isinstance(row, dict) else row["descripcion"],
                "prendas_count": 0,
            }
            return {"success": True, "message": "Categoría creada correctamente.", "data": created}

    supabase = get_supabase_admin()
    dup = (
        supabase.schema("catalogo")
        .from_("categorias")
        .select("id_categoria")
        .ilike("nombre", payload.nombre)
        .limit(1)
        .execute()
    )
    if dup.data:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f'Ya existe la categoría "{payload.nombre}".',
        )

    res = (
        supabase.schema("catalogo")
        .from_("categorias")
        .insert({"nombre": payload.nombre, "descripcion": payload.descripcion})
        .select("id_categoria, nombre, descripcion")
        .single()
        .execute()
    )
    created = {**(res.data or {}), "prendas_count": 0}
    return {"success": True, "message": "Categoría creada correctamente.", "data": created}


@router.patch("/categories/{id_categoria}")
def admin_update_category(id_categoria: int, payload: CategoryBasePayload, _admin=Depends(verify_admin)):
    if DB_BACKEND == "postgres":
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id_categoria FROM catalogo.categorias WHERE id_categoria = %s",
                (id_categoria,),
            )
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail="Categoría no encontrada.")

            cur.execute(
                "SELECT id_categoria FROM catalogo.categorias WHERE LOWER(nombre) = LOWER(%s) AND id_categoria <> %s LIMIT 1",
                (payload.nombre, id_categoria),
            )
            if cur.fetchone():
                raise HTTPException(
                    status_code=409,
                    detail=f'Ya existe otra categoría llamada "{payload.nombre}".',
                )

            cur.execute(
                """
                UPDATE catalogo.categorias
                SET nombre = %s, descripcion = %s
                WHERE id_categoria = %s
                RETURNING id_categoria, nombre, COALESCE(descripcion, '')
                """,
                (payload.nombre, payload.descripcion, id_categoria),
            )
            row = cur.fetchone()
            conn.commit()
            updated = {
                "id_categoria": row[0] if not isinstance(row, dict) else row["id_categoria"],
                "nombre": row[1] if not isinstance(row, dict) else row["nombre"],
                "descripcion": row[2] if not isinstance(row, dict) else row["descripcion"],
            }
            return {"success": True, "message": "Categoría actualizada correctamente.", "data": updated}

    supabase = get_supabase_admin()
    dup = (
        supabase.schema("catalogo")
        .from_("categorias")
        .select("id_categoria")
        .ilike("nombre", payload.nombre)
        .neq("id_categoria", id_categoria)
        .limit(1)
        .execute()
    )
    if dup.data:
        raise HTTPException(
            status_code=409,
            detail=f'Ya existe otra categoría llamada "{payload.nombre}".',
        )

    res = (
        supabase.schema("catalogo")
        .from_("categorias")
        .update({"nombre": payload.nombre, "descripcion": payload.descripcion})
        .eq("id_categoria", id_categoria)
        .select("id_categoria, nombre, descripcion")
        .execute()
    )
    if not res.data:
        raise HTTPException(status_code=404, detail="Categoría no encontrada.")
    return {"success": True, "message": "Categoría actualizada correctamente.", "data": res.data[0]}


@router.delete("/categories/{id_categoria}")
def admin_delete_category(id_categoria: int, _admin=Depends(verify_admin)):
    if DB_BACKEND == "postgres":
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id_categoria FROM catalogo.categorias WHERE id_categoria = %s",
                (id_categoria,),
            )
            if not cur.fetchone():
                raise HTTPException(status_code=404, detail="Categoría no encontrada.")

            cur.execute(
                "SELECT COUNT(*)::INT FROM catalogo.prendas WHERE id_categoria = %s",
                (id_categoria,),
            )
            count_row = cur.fetchone()
            prendas_count = count_row[0] if not isinstance(count_row, dict) else list(count_row.values())[0]
            if prendas_count > 0:
                raise HTTPException(
                    status_code=409,
                    detail=f"No se puede eliminar esta categoría porque tiene {prendas_count} {'prenda asociada' if prendas_count == 1 else 'prendas asociadas'}.",
                )

            cur.execute("DELETE FROM catalogo.categorias WHERE id_categoria = %s", (id_categoria,))
            conn.commit()
            return {"success": True, "message": "Categoría eliminada correctamente."}

    supabase = get_supabase_admin()
    exists = (
        supabase.schema("catalogo")
        .from_("categorias")
        .select("id_categoria")
        .eq("id_categoria", id_categoria)
        .limit(1)
        .execute()
    )
    if not exists.data:
        raise HTTPException(status_code=404, detail="Categoría no encontrada.")

    uso = (
        supabase.schema("catalogo")
        .from_("prendas")
        .select("id_prenda", count="exact")
        .eq("id_categoria", id_categoria)
        .limit(1)
        .execute()
    )
    prendas_count = uso.count or 0
    if prendas_count > 0:
        raise HTTPException(
            status_code=409,
            detail=f"No se puede eliminar esta categoría porque tiene {prendas_count} {'prenda asociada' if prendas_count == 1 else 'prendas asociadas'}.",
        )

    supabase.schema("catalogo").from_("categorias").delete().eq("id_categoria", id_categoria).execute()
    return {"success": True, "message": "Categoría eliminada correctamente."}


# ==============================================================================
# MARCAS (ADMIN)
# ==============================================================================

@router.get("/brands")
def admin_list_brands(_admin=Depends(verify_admin)):
    if DB_BACKEND == "postgres":
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute("""
                SELECT
                    m.id_marca,
                    m.nombre,
                    COUNT(p.id_prenda)::INT AS prendas_count
                FROM catalogo.marcas m
                LEFT JOIN catalogo.prendas p ON p.id_marca = m.id_marca
                GROUP BY m.id_marca, m.nombre
                ORDER BY m.id_marca ASC
            """)
            rows = cur.fetchall()
            data = [
                {
                    "id_marca": r[0] if not isinstance(r, dict) else r["id_marca"],
                    "nombre": r[1] if not isinstance(r, dict) else r["nombre"],
                    "prendas_count": r[2] if not isinstance(r, dict) else r["prendas_count"],
                }
                for r in rows
            ]
            return {"success": True, "data": data}

    supabase = get_supabase_admin()
    brands_res = (
        supabase.schema("catalogo")
        .from_("marcas")
        .select("id_marca, nombre")
        .order("id_marca", desc=False)
        .execute()
    )
    prendas_res = (
        supabase.schema("catalogo")
        .from_("prendas")
        .select("id_marca")
        .execute()
    )
    counts: dict[int, int] = {}
    for item in (prendas_res.data or []):
        mid = item.get("id_marca")
        if mid is not None:
            counts[int(mid)] = counts.get(int(mid), 0) + 1

    data = [
        {
            "id_marca": b["id_marca"],
            "nombre": b["nombre"],
            "prendas_count": counts.get(int(b["id_marca"]), 0),
        }
        for b in (brands_res.data or [])
    ]
    return {"success": True, "data": data}


@router.post("/brands", status_code=status.HTTP_201_CREATED)
def admin_create_brand(payload: BrandBasePayload, _admin=Depends(verify_admin)):
    if DB_BACKEND == "postgres":
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT id_marca FROM catalogo.marcas WHERE LOWER(nombre) = LOWER(%s) LIMIT 1",
                (payload.nombre,),
            )
            if cur.fetchone():
                raise HTTPException(
                    status_code=409,
                    detail=f'Ya existe la marca "{payload.nombre}".',
                )
            cur.execute(
                "INSERT INTO catalogo.marcas (nombre) VALUES (%s) RETURNING id_marca, nombre",
                (payload.nombre,),
            )
            row = cur.fetchone()
            conn.commit()
            created = {
                "id_marca": row[0] if not isinstance(row, dict) else row["id_marca"],
                "nombre": row[1] if not isinstance(row, dict) else row["nombre"],
                "prendas_count": 0,
            }
            return {"success": True, "message": "Marca creada correctamente.", "data": created}

    supabase = get_supabase_admin()
    dup = (
        supabase.schema("catalogo")
        .from_("marcas")
        .select("id_marca")
        .ilike("nombre", payload.nombre)
        .limit(1)
        .execute()
    )
    if dup.data:
        raise HTTPException(status_code=409, detail=f'Ya existe la marca "{payload.nombre}".')

    res = (
        supabase.schema("catalogo")
        .from_("marcas")
        .insert({"nombre": payload.nombre})
        .select("id_marca, nombre")
        .single()
        .execute()
    )
    created = {**(res.data or {}), "prendas_count": 0}
    return {"success": True, "message": "Marca creada correctamente.", "data": created}


@router.patch("/brands/{id_marca}")
def admin_update_brand(id_marca: int, payload: BrandBasePayload, _admin=Depends(verify_admin)):
    if DB_BACKEND == "postgres":
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT id_marca, nombre FROM catalogo.marcas WHERE id_marca = %s", (id_marca,))
            current = cur.fetchone()
            if not current:
                raise HTTPException(status_code=404, detail="Marca no encontrada.")
            current_name = current[1] if not isinstance(current, dict) else current["nombre"]
            if current_name.strip().lower() in SYSTEM_BRANDS:
                raise HTTPException(
                    status_code=400,
                    detail=f'La marca "{current_name}" es una opción base del sistema y no se puede renombrar.',
                )

            cur.execute(
                "SELECT id_marca FROM catalogo.marcas WHERE LOWER(nombre) = LOWER(%s) AND id_marca <> %s LIMIT 1",
                (payload.nombre, id_marca),
            )
            if cur.fetchone():
                raise HTTPException(status_code=409, detail=f'Ya existe otra marca llamada "{payload.nombre}".')

            cur.execute(
                "UPDATE catalogo.marcas SET nombre = %s WHERE id_marca = %s RETURNING id_marca, nombre",
                (payload.nombre, id_marca),
            )
            row = cur.fetchone()
            conn.commit()
            updated = {
                "id_marca": row[0] if not isinstance(row, dict) else row["id_marca"],
                "nombre": row[1] if not isinstance(row, dict) else row["nombre"],
            }
            return {"success": True, "message": "Marca actualizada correctamente.", "data": updated}

    supabase = get_supabase_admin()
    current_res = (
        supabase.schema("catalogo")
        .from_("marcas")
        .select("id_marca, nombre")
        .eq("id_marca", id_marca)
        .limit(1)
        .execute()
    )
    if not current_res.data:
        raise HTTPException(status_code=404, detail="Marca no encontrada.")

    current_name = current_res.data[0]["nombre"]
    if current_name.strip().lower() in SYSTEM_BRANDS:
        raise HTTPException(
            status_code=400,
            detail=f'La marca "{current_name}" es una opción base del sistema y no se puede renombrar.',
        )

    dup = (
        supabase.schema("catalogo")
        .from_("marcas")
        .select("id_marca")
        .ilike("nombre", payload.nombre)
        .neq("id_marca", id_marca)
        .limit(1)
        .execute()
    )
    if dup.data:
        raise HTTPException(status_code=409, detail=f'Ya existe otra marca llamada "{payload.nombre}".')

    res = (
        supabase.schema("catalogo")
        .from_("marcas")
        .update({"nombre": payload.nombre})
        .eq("id_marca", id_marca)
        .select("id_marca, nombre")
        .execute()
    )
    return {"success": True, "message": "Marca actualizada correctamente.", "data": res.data[0]}


@router.delete("/brands/{id_marca}")
def admin_delete_brand(id_marca: int, _admin=Depends(verify_admin)):
    if DB_BACKEND == "postgres":
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT id_marca, nombre FROM catalogo.marcas WHERE id_marca = %s", (id_marca,))
            current = cur.fetchone()
            if not current:
                raise HTTPException(status_code=404, detail="Marca no encontrada.")
            current_name = current[1] if not isinstance(current, dict) else current["nombre"]
            if current_name.strip().lower() in SYSTEM_BRANDS:
                raise HTTPException(
                    status_code=400,
                    detail=f'La marca "{current_name}" es una opción base del sistema y no se puede eliminar.',
                )

            cur.execute("SELECT COUNT(*)::INT FROM catalogo.prendas WHERE id_marca = %s", (id_marca,))
            count_row = cur.fetchone()
            prendas_count = count_row[0] if not isinstance(count_row, dict) else list(count_row.values())[0]
            if prendas_count > 0:
                raise HTTPException(
                    status_code=409,
                    detail=f"No se puede eliminar esta marca porque tiene {prendas_count} {'prenda asociada' if prendas_count == 1 else 'prendas asociadas'}.",
                )

            cur.execute("DELETE FROM catalogo.marcas WHERE id_marca = %s", (id_marca,))
            conn.commit()
            return {"success": True, "message": "Marca eliminada correctamente."}

    supabase = get_supabase_admin()
    current_res = (
        supabase.schema("catalogo")
        .from_("marcas")
        .select("id_marca, nombre")
        .eq("id_marca", id_marca)
        .limit(1)
        .execute()
    )
    if not current_res.data:
        raise HTTPException(status_code=404, detail="Marca no encontrada.")

    current_name = current_res.data[0]["nombre"]
    if current_name.strip().lower() in SYSTEM_BRANDS:
        raise HTTPException(
            status_code=400,
            detail=f'La marca "{current_name}" es una opción base del sistema y no se puede eliminar.',
        )

    uso = (
        supabase.schema("catalogo")
        .from_("prendas")
        .select("id_prenda", count="exact")
        .eq("id_marca", id_marca)
        .limit(1)
        .execute()
    )
    prendas_count = uso.count or 0
    if prendas_count > 0:
        raise HTTPException(
            status_code=409,
            detail=f"No se puede eliminar esta marca porque tiene {prendas_count} {'prenda asociada' if prendas_count == 1 else 'prendas asociadas'}.",
        )

    supabase.schema("catalogo").from_("marcas").delete().eq("id_marca", id_marca).execute()
    return {"success": True, "message": "Marca eliminada correctamente."}
```

### 5.2. Endpoints Públicos en `routers/products.py`

Asegurar que en `routers/products.py` existan los tres endpoints públicos leyendo directamente desde `catalogo.categorias` y `catalogo.marcas` ordenados por `nombre` (incluyendo alias `/brands` además de `/marcas` para compatibilidad total):

```python
@router.get("/categories")
def list_public_categories(response: Response):
    response.headers["Cache-Control"] = "no-store"
    if DB_BACKEND == "postgres":
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute("""
                SELECT id_categoria, nombre, COALESCE(descripcion, '')
                FROM catalogo.categorias
                ORDER BY nombre ASC
            """)
            rows = cur.fetchall()
            data = [
                {
                    "id_categoria": r[0] if not isinstance(r, dict) else r["id_categoria"],
                    "nombre": r[1] if not isinstance(r, dict) else r["nombre"],
                    "descripcion": r[2] if not isinstance(r, dict) else r["descripcion"],
                }
                for r in rows
            ]
            return {"success": True, "data": data}

    supabase = get_supabase_admin()
    res = (
        supabase.schema("catalogo")
        .from_("categorias")
        .select("id_categoria, nombre, descripcion")
        .order("nombre", desc=False)
        .execute()
    )
    return {"success": True, "data": res.data or []}


@router.get("/marcas")
@router.get("/brands")
def list_public_brands(response: Response):
    response.headers["Cache-Control"] = "no-store"
    if DB_BACKEND == "postgres":
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute("SELECT id_marca, nombre FROM catalogo.marcas ORDER BY nombre ASC")
            rows = cur.fetchall()
            data = [
                {
                    "id_marca": r[0] if not isinstance(r, dict) else r["id_marca"],
                    "nombre": r[1] if not isinstance(r, dict) else r["nombre"],
                }
                for r in rows
            ]
            return {"success": True, "data": data}

    supabase = get_supabase_admin()
    res = (
        supabase.schema("catalogo")
        .from_("marcas")
        .select("id_marca, nombre")
        .order("nombre", desc=False)
        .execute()
    )
    return {"success": True, "data": res.data or []}
```

---

## 6. Checklist para el Agente de `api-vint`

1. Verificar en `main.py` que los prefijos registrados sean `/api/admin` para el router administrativo y `/api/products` para el router de productos.
2. Verificar en `CORSMiddleware` (`main.py`) que `allow_methods` permita `["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]` y `allow_headers` permita `["Authorization", "Content-Type"]` con los orígenes de producción (Vercel) y `http://localhost:3000`.
3. Verificar en `routers/products.py` (`POST /api/products`, `PATCH /api/products`) que `id_categoria` e `id_marca` se validen consultando la BD en lugar de usar listas fijas.
4. Verificar que en Supabase `catalogo.categorias` y `catalogo.marcas` permitan `SELECT` público (`anon` / `authenticated`) si algún cliente lee directo, o que `getCategories()` / `getMarcas()` tengan respaldo inmediato en `/api/products/categories` y `/api/products/marcas`.
5. Probar con `TestClient` / `curl` los siguientes casos antes de desplegar:
   - `GET /api/admin/categories` sin token → `401`; con token no-admin → `403`; con token admin → `200` con lista y `prendas_count`.
   - `POST /api/admin/categories` y `POST /api/admin/brands` → `201`; repetir mismo nombre con distinta capitalización → `409`.
   - `PATCH` de categoría y marca → `200`; `PATCH` de `Sin marca` o `Otra` → `400`.
   - `DELETE` de categoría/marca con prendas asociadas → `409`; sin prendas asociadas → `200`.
   - `GET /api/products/categories`, `GET /api/products/marcas` y `GET /api/products/brands` → incluyen inmediatamente los nuevos registros ordenados alfabéticamente.
