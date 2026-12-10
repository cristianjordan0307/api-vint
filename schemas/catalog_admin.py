"""
schemas/catalog_admin.py — Payloads para la gestión de categorías y marcas (ADMIN).
"""

from typing import Optional
from pydantic import BaseModel, Field, field_validator


class CategoryBasePayload(BaseModel):
    nombre: str = Field(..., min_length=2, max_length=50, examples=["Camisetas"])
    descripcion: Optional[str] = Field(default=None, max_length=200, examples=["Camisetas y tops"])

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
    nombre: str = Field(..., min_length=2, max_length=50, examples=["Nike"])

    @field_validator("nombre")
    @classmethod
    def clean_nombre(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("El nombre de la marca debe tener al menos 2 caracteres.")
        if len(cleaned) > 50:
            raise ValueError("El nombre de la marca no puede superar los 50 caracteres.")
        return cleaned