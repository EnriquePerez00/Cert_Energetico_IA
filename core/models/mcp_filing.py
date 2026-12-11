"""Contratos de hand-off hacia el servidor MCP externo de Jano.IA (Fase 4 pendiente)."""

from __future__ import annotations

import os
from typing import Any, Optional

from pydantic import BaseModel, Field

from core.models.expediente import utc_now_iso


DEFAULT_JANO_MCP_USER = "cert-energetico-ia-swarm"
DEFAULT_JANO_MCP_URL = "http://127.0.0.1:8000/mcp/"
DEFAULT_JANO_STDIO_PYTHON = "/Users/I764690/Code_personal/Jano.IA/.venv/bin/python"


class JanoMcpServerConfig(BaseModel):
    """Configuración de conexión y credenciales dedicadas para el servidor MCP de Jano.IA."""

    server_name: str = "jano-public-admin-gateway"
    transport: str = Field(default="streamable_http", description="streamable_http | stdio")
    mcp_url: str = DEFAULT_JANO_MCP_URL
    stdio_python: str = DEFAULT_JANO_STDIO_PYTHON
    stdio_module: str = "jano_server.cli"
    stdio_args: list[str] = Field(default_factory=lambda: ["-m", "jano_server.cli", "mcp-stdio"])
    client_user: str = DEFAULT_JANO_MCP_USER
    client_secret: str = Field(default="", repr=False)
    phase4_execution_enabled: bool = Field(
        default=False,
        description="False mientras la Fase 4 de presentación permanezca pendiente de activación externa.",
    )

    @classmethod
    def from_env(cls) -> "JanoMcpServerConfig":
        secret = (os.getenv("JANO_MCP_SECRET") or os.getenv("JANO_API_KEY") or "").strip()
        user = (os.getenv("JANO_MCP_USER") or DEFAULT_JANO_MCP_USER).strip()
        transport = (os.getenv("JANO_MCP_TRANSPORT") or "streamable_http").strip().lower()
        if transport not in ("streamable_http", "stdio"):
            transport = "streamable_http"
        return cls(
            transport=transport,
            mcp_url=(os.getenv("JANO_MCP_URL") or DEFAULT_JANO_MCP_URL).strip(),
            stdio_python=(os.getenv("JANO_MCP_STDIO_PYTHON") or DEFAULT_JANO_STDIO_PYTHON).strip(),
            client_user=user,
            client_secret=secret,
            phase4_execution_enabled=False,
        )

    @property
    def has_credentials(self) -> bool:
        return bool(self.client_user and self.client_secret)

    def build_auth_headers(self) -> dict[str, str]:
        headers = {"X-Jano-Client-User": self.client_user}
        if self.client_secret:
            headers["Authorization"] = f"Bearer {self.client_secret}"
        return headers

    def build_stdio_descriptor(self) -> dict[str, Any]:
        return {
            "command": self.stdio_python,
            "args": list(self.stdio_args),
            "env": {
                "JANO_MCP_USER": self.client_user,
                "JANO_API_KEY": "***" if self.client_secret else "",
            },
        }

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "server_name": self.server_name,
            "transport": self.transport,
            "mcp_url": self.mcp_url,
            "client_user": self.client_user,
            "credentials_configured": self.has_credentials,
            "phase4_execution_enabled": self.phase4_execution_enabled,
        }


class McpFilingArtifact(BaseModel):
    """Artefacto verificado con huella criptográfica listo para entrega al servidor MCP."""

    doc_id: str
    doc_type: str
    filename: str
    file_path: Optional[str] = None
    mime_type: str = "application/octet-stream"
    size_bytes: int = 0
    sha256: Optional[str] = None
    verified: bool = True


class McpFilingBundle(BaseModel):
    """Paquete inmutable de hand-off (Fase 3 -> Fase 4 MCP externa) para presentación de CEE."""

    schema_version: str = "1.0.0"
    generated_at: str = Field(default_factory=utc_now_iso)
    expediente_id: str
    ccaa_code: str
    municipio: str
    portal_name: str
    portal_url: Optional[str] = None
    cee_phase: str
    tipo_tramite_cee: str = "nuevo"
    codigo_registro_previo: Optional[str] = None
    regimen_tasa: str = "tasa_autonomica"
    fee_amount_eur: float = 0.0
    fee_status: str = "pendiente"
    nrc_code: Optional[str] = None
    inmueble_summary: dict[str, Any] = Field(default_factory=dict)
    technician_summary: dict[str, Any] = Field(default_factory=dict)
    artifacts: list[McpFilingArtifact] = Field(default_factory=list)
    ready_for_mcp: bool = False
    blocking_reasons: list[str] = Field(default_factory=list)
    mcp_server: dict[str, Any] = Field(default_factory=dict)
    jano_tool_plan: list[dict[str, Any]] = Field(default_factory=list)
    execution_status: str = Field(
        default="pending_external_mcp",
        description="pending_external_mcp | ready_for_mcp | completed",
    )


class JanoMcpSimulationResult(BaseModel):
    """Resultado auditable de una ejecución simulada (sin pago real) contra el servidor MCP Jano.IA."""

    expediente_id: str
    procedure_id: str
    sia_code: Optional[str] = None
    session_id: Optional[str] = None
    preflight_ready: bool = False
    preflight_issues: list[dict[str, Any]] = Field(default_factory=list)
    payment_gate_reached: bool = False
    stopped_before_payment: bool = False
    payment_simulated: bool = False
    calculated_fee_eur: float = 0.0
    nrc_code: Optional[str] = None
    commit_challenge_token: Optional[str] = None
    final_status: str = "pending"
    submission_reference: Optional[str] = None
    expediente_number: Optional[str] = None
    csv_code: Optional[str] = None
    csv_verified: bool = False
    verification_url: Optional[str] = None
    label_code: Optional[str] = None
    fecha_caducidad_cee: Optional[str] = None
    steps_executed: list[dict[str, Any]] = Field(default_factory=list)
