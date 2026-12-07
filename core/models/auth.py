"""Modelos de autenticación y sesiones para multiusuario."""

from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field

from core.models.expediente import utc_now_iso


class User(BaseModel):
    """Identidad del usuario (sin password_hash — se guarda solo en DB)."""

    id: str
    email: str
    display_name: str = ""
    role: str = Field(default="tecnico", description="admin | tecnico")
    is_active: bool = True
    created_at: str = Field(default_factory=utc_now_iso)
    last_login_at: Optional[str] = None


class Session(BaseModel):
    """Sesión de login (server-side, almacenada en DB)."""

    id: str
    user_id: str
    created_at: str = Field(default_factory=utc_now_iso)
    expires_at: str  # ISO format datetime
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None

