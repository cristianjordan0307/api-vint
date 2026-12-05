"""
schemas/auth.py — Modelos Pydantic para autenticación.
"""

from pydantic import BaseModel, Field


class LoginPayload(BaseModel):
    email: str
    password: str


class RegisterPayload(BaseModel):
    email: str
    password: str = Field(min_length=8)
    nombre: str = Field(min_length=2, max_length=120)
    rol: str = "comprador"
    telefono: str | None = None
    ciudad: str | None = None


class ChangePasswordPayload(BaseModel):
    currentPassword: str
    newPassword: str
