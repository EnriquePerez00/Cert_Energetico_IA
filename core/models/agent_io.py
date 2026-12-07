"""Contratos de entrada/salida de los 6 agentes del Swarm."""

from __future__ import annotations

from typing import Any, Optional
from pydantic import BaseModel, Field

from core.models.expediente import (
    ActuacionModuloStatus,
    BloqueoSecuencialStatus,
    ChecklistItem,
    Documento,
    EstadoExpediente,
    FamiliaEdificacion,
    HallazgoAuditoria,
    ReglaTerritorial,
    TechnicalDraft,
    TipologiaEdificatoria,
)


class JurisdictionPolicyOutput(BaseModel):
    familia_detectada: FamiliaEdificacion
    tipologia_detectada: TipologiaEdificatoria = TipologiaEdificatoria.NO_CLASIFICADA
    disparador_detectado: Optional[str] = None
    ccaa: str
    municipio: str
    obligatorio: bool = True
    plazo_referencia: str = ""
    tasa_estimada_eur: float = 0.0
    tasa_descripcion: str = ""
    reglas_aplicables: list[ReglaTerritorial] = Field(default_factory=list)
    alertas_municipales: list[str] = Field(default_factory=list)
    checklist_documental: list[ChecklistItem] = Field(default_factory=list)
    modulos_actuacion: list[ActuacionModuloStatus] = Field(default_factory=list)
    bloqueos_secuenciales: list[BloqueoSecuencialStatus] = Field(default_factory=list)
    summary: str = ""


class DocumentIntakeOutput(BaseModel):
    documento: Documento
    extracted_fields: dict[str, Any] = Field(default_factory=dict)
    conflicts_detected: list[dict[str, Any]] = Field(default_factory=list)
    summary: str = ""


class ConsistencyAuditOutput(BaseModel):
    hallazgos: list[HallazgoAuditoria] = Field(default_factory=list)
    critical_count: int = 0
    warning_count: int = 0
    missing_mandatory_fields: list[str] = Field(default_factory=list)
    summary: str = ""


class TechnicalCalcOutput(BaseModel):
    borrador_tecnico: TechnicalDraft
    summary: str = ""


class FilingCasuistryOutput(BaseModel):
    ready_to_file: bool
    blocking_reasons: list[str] = Field(default_factory=list)
    checklist: list[ChecklistItem] = Field(default_factory=list)
    fee_amount_eur: float = 0.0
    fee_description: str = ""
    object_type: str = "unidad"
    summary: str = ""


class OrchestratorTurnOutput(BaseModel):
    expediente_id: str
    estado_actual: EstadoExpediente
    reply_markdown: str
    next_action: str
    quick_actions: list[dict[str, str]] = Field(default_factory=list)
    agents_invoked: list[str] = Field(default_factory=list)
    intent: Optional[str] = None
    intent_rationale: Optional[str] = None
    case_context: dict[str, Any] = Field(default_factory=dict)
