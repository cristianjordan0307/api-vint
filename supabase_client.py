"""
supabase_client.py — Fábrica unificada de cliente de base de datos para la API.

- Cuando DB_BACKEND=supabase: retorna el cliente oficial de Supabase.
- Cuando DB_BACKEND=postgres: retorna PostgresCompatClient conectado al pool
  de PostgreSQL 17 (DATABASE_URL).
"""

from typing import Any
from config import get_settings


def get_admin_client() -> Any:
    """Cliente administrativo (service_role en Supabase o pool directo en PostgreSQL 17)."""
    s = get_settings()
    if s.DB_BACKEND == "postgres":
        from db_postgres import PostgresCompatClient
        return PostgresCompatClient()

    from supabase import create_client
    return create_client(s.SUPABASE_URL, s.SUPABASE_SERVICE_ROLE_KEY)


def get_anon_client() -> Any:
    """Cliente público/anónimo (anon key en Supabase o pool local en PostgreSQL 17)."""
    s = get_settings()
    if s.DB_BACKEND == "postgres":
        from db_postgres import PostgresCompatClient
        return PostgresCompatClient()

    from supabase import create_client
    return create_client(s.SUPABASE_URL, s.SUPABASE_ANON_KEY)


def get_admin_client_for_schema(schema: str) -> Any:
    """Crea cliente apuntando al schema indicado."""
    s = get_settings()
    if s.DB_BACKEND == "postgres":
        from db_postgres import PostgresCompatClient
        return PostgresCompatClient(default_schema=schema)

    from supabase import create_client
    try:
        from supabase.lib.client_options import ClientOptions
        opts = ClientOptions(schema=schema)
        return create_client(s.SUPABASE_URL, s.SUPABASE_SERVICE_ROLE_KEY, options=opts)
    except Exception:
        return create_client(s.SUPABASE_URL, s.SUPABASE_SERVICE_ROLE_KEY)
