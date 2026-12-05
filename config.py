"""
config.py — Configuración centralizada con pydantic-settings.
Soporta modo dual:
  - DB_BACKEND=supabase (arquitectura original / rollback)
  - DB_BACKEND=postgres (PostgreSQL 17 en Docker + JWT + /media/)
"""

from functools import lru_cache
from typing import Literal
from pydantic import model_validator
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Selector de backend de base de datos y autenticación
    DB_BACKEND: Literal["supabase", "postgres"] = "supabase"

    # Conexión directa a PostgreSQL 17 (requerida cuando DB_BACKEND=postgres)
    DATABASE_URL: str | None = None

    # Autenticación JWT propia (usada en DB_BACKEND=postgres)
    JWT_SECRET: str = "dev-secret-change-in-production"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 1440

    # Almacenamiento local de imágenes (/media/)
    MEDIA_DIR: str = "/media"
    MEDIA_BASE_URL: str = "/media"

    # Credenciales Supabase (requeridas cuando DB_BACKEND=supabase)
    SUPABASE_URL: str | None = None
    SUPABASE_ANON_KEY: str | None = None
    SUPABASE_SERVICE_ROLE_KEY: str | None = None

    FRONTEND_URL: str = "https://vint-project-git-develop-elbrayanf022-6820s-projects.vercel.app/"
    ANTHROPIC_API_KEY: str | None = None
    MERCADOPAGO_ACCESS_TOKEN: str | None = None

    # Tasa de comisión que VINT retiene sobre las ventas válidas de un vendedor.
    VINT_COMISION_PORCENTAJE: float = 0.15

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}

    @model_validator(mode="after")
    def validate_backend_credentials(self) -> "Settings":
        if self.DB_BACKEND == "postgres":
            if not self.DATABASE_URL:
                raise ValueError("DATABASE_URL es obligatorio cuando DB_BACKEND=postgres")
            # En modo postgres la API firma sus propios JWT: un secreto conocido
            # permitiría falsificar sesiones de cualquier usuario.
            secreto = self.JWT_SECRET.strip()
            if (
                secreto == "dev-secret-change-in-production"
                or secreto.upper().startswith("CAMBIAR")
                or len(secreto) < 32
            ):
                raise ValueError(
                    "JWT_SECRET debe definirse (mínimo 32 caracteres) cuando DB_BACKEND=postgres"
                )
        else:
            if not (self.SUPABASE_URL and self.SUPABASE_ANON_KEY and self.SUPABASE_SERVICE_ROLE_KEY):
                raise ValueError(
                    "SUPABASE_URL, SUPABASE_ANON_KEY y SUPABASE_SERVICE_ROLE_KEY son obligatorios "
                    "cuando DB_BACKEND=supabase"
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
