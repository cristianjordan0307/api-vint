"""
db_postgres.py — Pool de conexiones PostgreSQL 17 (psycopg3) y adaptador
compatible con las consultas existentes de api-vint.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from auth_jwt import AuthUser, decode_access_token, hash_password, verify_password
from config import get_settings

_IDENT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_POOL: ConnectionPool | None = None


def _safe_ident(name: str) -> str:
    clean = name.strip()
    if not _IDENT_RE.match(clean):
        raise ValueError(f"Identificador SQL inválido: {name!r}")
    return f'"{clean}"'


def get_pg_pool() -> ConnectionPool:
    """Obtiene o inicializa el ConnectionPool singleton hacia PostgreSQL 17."""
    global _POOL
    if _POOL is None:
        settings = get_settings()
        if not settings.DATABASE_URL:
            raise RuntimeError("DATABASE_URL no está configurada.")
        _POOL = ConnectionPool(
            conninfo=settings.DATABASE_URL,
            min_size=1,
            max_size=10,
            kwargs={"row_factory": dict_row},
            open=True,
        )
    return _POOL


def close_pg_pool() -> None:
    """Cierra limpiamente el pool de conexiones."""
    global _POOL
    if _POOL is not None:
        _POOL.close()
        _POOL = None


def execute_sql(
    sql: str,
    params: tuple[Any, ...] | list[Any] | dict[str, Any] | None = None,
    fetch: str = "all",
) -> Any:
    """Ejecuta una consulta SQL parametrizada contra PostgreSQL 17."""
    pool = get_pg_pool()
    with pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            if fetch == "one":
                res = cur.fetchone()
            elif fetch == "all":
                res = cur.fetchall()
            else:
                res = None
        conn.commit()
    return res


@dataclass
class PostgresResponse:
    data: Any
    count: int | None = None


def _serialize_value(val: Any) -> Any:
    if isinstance(val, (dict, list)):
        return Jsonb(val)
    return val


def _normalize_row(row: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in row.items():
        if hasattr(v, "isoformat"):
            out[k] = v.isoformat()
        elif isinstance(v, Decimal):
            out[k] = float(v)
        elif v.__class__.__name__ == "UUID":
            out[k] = str(v)
        else:
            out[k] = v
    return out


# Relaciones embebidas conocidas (estilo PostgREST usado en routers actuales)
_EMBED_SPECS: dict[tuple[str, str], dict[str, Any]] = {
    ("usuarios", "roles"): {
        "schema": "seguridad",
        "table": "roles",
        "fk": "id_rol",
        "pk": "id_rol",
        "many": False,
    },
    ("rol_permisos", "permisos"): {
        "schema": "seguridad",
        "table": "permisos",
        "fk": "id_permiso",
        "pk": "id_permiso",
        "many": False,
    },
    ("prendas", "categorias"): {
        "schema": "catalogo",
        "table": "categorias",
        "fk": "id_categoria",
        "pk": "id_categoria",
        "many": False,
    },
    ("prendas", "marcas"): {
        "schema": "catalogo",
        "table": "marcas",
        "fk": "id_marca",
        "pk": "id_marca",
        "many": False,
    },
    ("prendas", "estados_prenda"): {
        "schema": "catalogo",
        "table": "estados_prenda",
        "fk": "id_estado_prenda",
        "pk": "id_estado_prenda",
        "many": False,
    },
    ("prendas", "imagenes_prendas"): {
        "schema": "catalogo",
        "table": "imagenes_prendas",
        "fk": "id_prenda",
        "pk": "id_prenda",
        "many": True,
    },
}


def _split_top_level_commas(expr: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    buf: list[str] = []
    for ch in expr:
        if ch == "(":
            depth += 1
        elif ch == ")" and depth > 0:
            depth -= 1
        if ch == "," and depth == 0:
            token = "".join(buf).strip()
            if token:
                parts.append(token)
            buf = []
        else:
            buf.append(ch)
    last = "".join(buf).strip()
    if last:
        parts.append(last)
    return parts


class PostgresQueryBuilder:
    """Constructor fluido compatible con llamadas .from_().select()...execute()."""

    def __init__(self, schema: str, table: str):
        self.schema = schema
        self.table = table
        self._op = "select"
        self._select_cols = "*"
        self._count_mode: str | None = None
        self._filters: list[tuple[str, list[Any]]] = []
        self._orders: list[str] = []
        self._limit: int | None = None
        self._offset: int | None = None
        self._single = False
        self._payload: Any = None

    def select(self, columns: str = "*", count: str | None = None) -> "PostgresQueryBuilder":
        self._op = "select"
        self._select_cols = columns
        self._count_mode = count
        return self

    def insert(self, payload: dict[str, Any] | list[dict[str, Any]]) -> "PostgresQueryBuilder":
        self._op = "insert"
        self._payload = payload
        return self

    def update(self, payload: dict[str, Any]) -> "PostgresQueryBuilder":
        self._op = "update"
        self._payload = payload
        return self

    def delete(self) -> "PostgresQueryBuilder":
        self._op = "delete"
        return self

    def eq(self, col: str, val: Any) -> "PostgresQueryBuilder":
        self._filters.append((f"{_safe_ident(col)} = %s", [val]))
        return self

    def neq(self, col: str, val: Any) -> "PostgresQueryBuilder":
        self._filters.append((f"{_safe_ident(col)} <> %s", [val]))
        return self

    def gt(self, col: str, val: Any) -> "PostgresQueryBuilder":
        self._filters.append((f"{_safe_ident(col)} > %s", [val]))
        return self

    def gte(self, col: str, val: Any) -> "PostgresQueryBuilder":
        self._filters.append((f"{_safe_ident(col)} >= %s", [val]))
        return self

    def lt(self, col: str, val: Any) -> "PostgresQueryBuilder":
        self._filters.append((f"{_safe_ident(col)} < %s", [val]))
        return self

    def lte(self, col: str, val: Any) -> "PostgresQueryBuilder":
        self._filters.append((f"{_safe_ident(col)} <= %s", [val]))
        return self

    def ilike(self, col: str, pattern: str) -> "PostgresQueryBuilder":
        self._filters.append((f"CAST({_safe_ident(col)} AS TEXT) ILIKE %s", [pattern]))
        return self

    def in_(self, col: str, values: list[Any]) -> "PostgresQueryBuilder":
        if not values:
            self._filters.append(("FALSE", []))
        else:
            self._filters.append((f"{_safe_ident(col)} = ANY(%s)", [list(values)]))
        return self

    def or_(self, expr: str) -> "PostgresQueryBuilder":
        clauses: list[str] = []
        params: list[Any] = []
        for item in _split_top_level_commas(expr):
            parts = item.split(".", 2)
            if len(parts) != 3:
                continue
            col, op, val = parts
            col_sql = _safe_ident(col)
            if op == "eq":
                clauses.append(f"CAST({col_sql} AS TEXT) = %s")
                params.append(val)
            elif op == "ilike":
                clauses.append(f"CAST({col_sql} AS TEXT) ILIKE %s")
                params.append(val.replace("*", "%"))
            elif op == "neq":
                clauses.append(f"CAST({col_sql} AS TEXT) <> %s")
                params.append(val)
        if clauses:
            self._filters.append((f"({' OR '.join(clauses)})", params))
        return self

    def order(self, col: str, desc: bool = False) -> "PostgresQueryBuilder":
        direction = "DESC" if desc else "ASC"
        self._orders.append(f"{_safe_ident(col)} {direction}")
        return self

    def limit(self, n: int) -> "PostgresQueryBuilder":
        self._limit = int(n)
        return self

    def range(self, start: int, end: int) -> "PostgresQueryBuilder":
        self._offset = int(start)
        self._limit = max(0, int(end) - int(start) + 1)
        return self

    def single(self) -> "PostgresQueryBuilder":
        self._single = True
        self._limit = 1
        return self

    def _build_where(self) -> tuple[str, list[Any]]:
        if not self._filters:
            return "", []
        sql_parts = [f[0] for f in self._filters]
        params: list[Any] = []
        for _, p in self._filters:
            params.extend(p)
        return " WHERE " + " AND ".join(sql_parts), params

    def _parse_select(self) -> tuple[list[str], list[dict[str, Any]]]:
        tokens = _split_top_level_commas(self._select_cols)
        plain_cols: list[str] = []
        embeds: list[dict[str, Any]] = []
        embed_re = re.compile(r"^([a-zA-Z_][a-zA-Z0-9_]*)(?:!(inner|left))?\((.*)\)$")

        for tok in tokens:
            if tok == "*":
                plain_cols.append("*")
                continue
            m = embed_re.match(tok)
            if m:
                rel_name, join_type, inner_cols = m.group(1), m.group(2) or "left", m.group(3)
                spec = _EMBED_SPECS.get((self.table, rel_name))
                if spec:
                    cols = [c.strip() for c in inner_cols.split(",") if c.strip()]
                    embeds.append({
                        "name": rel_name,
                        "inner": join_type == "inner",
                        "cols": cols,
                        **spec,
                    })
                    if spec["fk"] not in plain_cols and "*" not in plain_cols:
                        plain_cols.append(spec["fk"])
                    if spec["many"] and spec["pk"] not in plain_cols and "*" not in plain_cols:
                        plain_cols.append(spec["pk"])
            else:
                plain_cols.append(tok)

        if not plain_cols:
            plain_cols = ["*"]
        return plain_cols, embeds

    def execute(self) -> PostgresResponse:
        fq_table = f"{_safe_ident(self.schema)}.{_safe_ident(self.table)}"
        where_sql, where_params = self._build_where()

        if self._op == "select":
            plain_cols, embeds = self._parse_select()
            cols_sql = "*" if "*" in plain_cols else ", ".join(_safe_ident(c) for c in plain_cols)

            total_count: int | None = None
            if self._count_mode == "exact":
                cnt_row = execute_sql(f"SELECT COUNT(*) AS c FROM {fq_table}{where_sql}", where_params, fetch="one")
                total_count = int(cnt_row["c"]) if cnt_row else 0

            sql = f"SELECT {cols_sql} FROM {fq_table}{where_sql}"
            if self._orders:
                sql += " ORDER BY " + ", ".join(self._orders)
            if self._limit is not None:
                sql += f" LIMIT {self._limit}"
            if self._offset is not None:
                sql += f" OFFSET {self._offset}"

            rows = [_normalize_row(r) for r in execute_sql(sql, where_params, fetch="all")]

            # Resolver relaciones embebidas
            for emb in embeds:
                rel_fq = f"{_safe_ident(emb['schema'])}.{_safe_ident(emb['table'])}"
                rel_cols = ", ".join(_safe_ident(c) for c in ({emb["pk"], *emb["cols"]}))
                if not rows:
                    continue
                if emb["many"]:
                    parent_ids = list({r.get(emb["pk"]) for r in rows if r.get(emb["pk"]) is not None})
                    if not parent_ids:
                        for r in rows:
                            r[emb["name"]] = []
                        continue
                    rel_rows = execute_sql(
                        f"SELECT {rel_cols} FROM {rel_fq} WHERE {_safe_ident(emb['fk'])} = ANY(%s)",
                        [parent_ids],
                        fetch="all",
                    )
                    grouped: dict[Any, list[dict[str, Any]]] = {}
                    for rr in rel_rows:
                        nr = _normalize_row(rr)
                        grouped.setdefault(nr.get(emb["fk"]), []).append(nr)
                    for r in rows:
                        r[emb["name"]] = grouped.get(r.get(emb["pk"]), [])
                else:
                    fk_vals = list({r.get(emb["fk"]) for r in rows if r.get(emb["fk"]) is not None})
                    lookup: dict[Any, dict[str, Any]] = {}
                    if fk_vals:
                        rel_rows = execute_sql(
                            f"SELECT {rel_cols} FROM {rel_fq} WHERE {_safe_ident(emb['pk'])} = ANY(%s)",
                            [fk_vals],
                            fetch="all",
                        )
                        for rr in rel_rows:
                            nr = _normalize_row(rr)
                            lookup[nr.get(emb["pk"])] = nr
                    filtered_rows = []
                    for r in rows:
                        matched = lookup.get(r.get(emb["fk"]))
                        if emb["inner"] and matched is None:
                            continue
                        r[emb["name"]] = matched
                        filtered_rows.append(r)
                    rows = filtered_rows

            if self._single:
                return PostgresResponse(data=rows[0] if rows else None, count=total_count)
            return PostgresResponse(data=rows, count=total_count)

        if self._op == "insert":
            items = self._payload if isinstance(self._payload, list) else [self._payload]
            if not items:
                return PostgresResponse(data=[])
            cols = list(items[0].keys())
            cols_sql = ", ".join(_safe_ident(c) for c in cols)
            placeholders = ", ".join(["%s"] * len(cols))
            sql = f"INSERT INTO {fq_table} ({cols_sql}) VALUES ({placeholders}) RETURNING *"
            inserted: list[dict[str, Any]] = []
            pool = get_pg_pool()
            with pool.connection() as conn:
                with conn.cursor() as cur:
                    for item in items:
                        vals = [_serialize_value(item.get(c)) for c in cols]
                        cur.execute(sql, vals)
                        row = cur.fetchone()
                        if row:
                            inserted.append(_normalize_row(row))
                conn.commit()
            return PostgresResponse(data=inserted)

        if self._op == "update":
            if not self._payload:
                return PostgresResponse(data=[])
            set_clauses = [f"{_safe_ident(k)} = %s" for k in self._payload.keys()]
            set_params = [_serialize_value(v) for v in self._payload.values()]
            sql = f"UPDATE {fq_table} SET {', '.join(set_clauses)}{where_sql} RETURNING *"
            rows = [_normalize_row(r) for r in execute_sql(sql, set_params + where_params, fetch="all")]
            return PostgresResponse(data=rows)

        if self._op == "delete":
            sql = f"DELETE FROM {fq_table}{where_sql} RETURNING *"
            rows = [_normalize_row(r) for r in execute_sql(sql, where_params, fetch="all")]
            return PostgresResponse(data=rows)

        raise ValueError(f"Operación no soportada: {self._op}")


@dataclass
class _AuthResponse:
    user: AuthUser | None


class _PostgresAdminAuth:
    """Equivalente local a client.auth.admin sobre seguridad.usuarios."""

    def update_user_by_id(self, user_id: str, attributes: dict[str, Any]) -> None:
        if "password" in attributes and attributes["password"]:
            hashed = hash_password(attributes["password"])
            execute_sql(
                "UPDATE seguridad.usuarios SET password_hash = %s, contrasena = %s WHERE id_auth_supabase = %s::uuid",
                [hashed, hashed, str(user_id)],
                fetch="none",
            )
        meta = attributes.get("user_metadata") or {}
        if "id_rol" in meta:
            execute_sql(
                "UPDATE seguridad.usuarios SET id_rol = %s WHERE id_auth_supabase = %s::uuid",
                [int(meta["id_rol"]), str(user_id)],
                fetch="none",
            )

    def delete_user(self, user_id: str) -> None:
        execute_sql(
            "DELETE FROM seguridad.usuarios WHERE id_auth_supabase = %s::uuid",
            [str(user_id)],
            fetch="none",
        )


class _PostgresAuth:
    """Equivalente local a client.auth."""

    def __init__(self) -> None:
        self.admin = _PostgresAdminAuth()

    def get_user(self, token: str) -> _AuthResponse:
        payload = decode_access_token(token)
        uid = payload.get("sub")
        email = payload.get("email")
        if not uid or not email:
            raise ValueError("Token inválido")
        row = execute_sql(
            """
            SELECT u.id_usuario, u.id_auth_supabase, u.correo, u.activo, r.nombre AS rol_nombre
            FROM seguridad.usuarios u
            JOIN seguridad.roles r ON r.id_rol = u.id_rol
            WHERE u.id_auth_supabase = %s::uuid
            LIMIT 1
            """,
            [str(uid)],
            fetch="one",
        )
        if not row or not row.get("activo", True):
            raise ValueError("Usuario inactivo o inexistente")
        role_lower = str(row["rol_nombre"]).lower()
        return _AuthResponse(
            user=AuthUser(
                id=str(row["id_auth_supabase"]),
                email=row["correo"],
                role=role_lower,
                id_usuario=int(row["id_usuario"]),
                user_metadata={"role": role_lower},
            )
        )

    def sign_in_with_password(self, credentials: dict[str, str]) -> _AuthResponse:
        email = (credentials.get("email") or "").strip().lower()
        password = credentials.get("password") or ""
        row = execute_sql(
            """
            SELECT u.id_usuario, u.id_auth_supabase, u.correo, u.password_hash, u.contrasena,
                   u.activo, r.nombre AS rol_nombre
            FROM seguridad.usuarios u
            JOIN seguridad.roles r ON r.id_rol = u.id_rol
            WHERE LOWER(u.correo) = %s
            LIMIT 1
            """,
            [email],
            fetch="one",
        )
        if not row or not row.get("activo", True):
            raise ValueError("Credenciales inválidas")
        stored_hash = row.get("password_hash") or row.get("contrasena")
        if not verify_password(password, stored_hash):
            raise ValueError("Credenciales inválidas")
        role_lower = str(row["rol_nombre"]).lower()
        return _AuthResponse(
            user=AuthUser(
                id=str(row["id_auth_supabase"]),
                email=row["correo"],
                role=role_lower,
                id_usuario=int(row["id_usuario"]),
                user_metadata={"role": role_lower},
            )
        )


class PostgresCompatClient:
    """Cliente de base de datos PostgreSQL 17 con la misma interfaz que Supabase Client."""

    def __init__(self, default_schema: str = "public") -> None:
        self._default_schema = default_schema
        self.auth = _PostgresAuth()

    def schema(self, schema_name: str) -> "_SchemaScope":
        return _SchemaScope(schema_name)

    def from_(self, table: str) -> PostgresQueryBuilder:
        return PostgresQueryBuilder(self._default_schema, table)

    def rpc(self, fn_name: str, params: dict[str, Any] | None = None) -> "_RpcCall":
        return _RpcCall(fn_name, params or {})


class _SchemaScope:
    def __init__(self, schema_name: str) -> None:
        self._schema = schema_name

    def from_(self, table: str) -> PostgresQueryBuilder:
        return PostgresQueryBuilder(self._schema, table)


class _RpcCall:
    def __init__(self, fn_name: str, params: dict[str, Any]) -> None:
        self._fn_name = fn_name
        self._params = params

    def execute(self) -> PostgresResponse:
        if self._fn_name == "get_id_usuario_por_correo":
            row = execute_sql(
                "SELECT public.get_id_usuario_por_correo(%s) AS id_usuario",
                [self._params.get("p_correo", "")],
                fetch="one",
            )
            return PostgresResponse(data=row["id_usuario"] if row else None)
        if self._fn_name == "get_catalogo_publico":
            rows = [_normalize_row(r) for r in execute_sql("SELECT * FROM public.get_catalogo_publico()", fetch="all")]
            return PostgresResponse(data=rows)
        raise ValueError(f"RPC no soportada en PostgresCompatClient: {self._fn_name}")
