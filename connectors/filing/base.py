"""Interfaz base FilingConnector para sedes autonómicas de registro CEE."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional

from core.models.expediente import ChecklistItem, Expediente


@dataclass
class FilingValidationResult:
    ready_to_file: bool
    blocking_reasons: list[str] = field(default_factory=list)
    checklist: list[ChecklistItem] = field(default_factory=list)
    object_type: str = "unidad"
    xml_present: bool = False
    pdf_present: bool = False
    xml_pdf_consistent: bool = False
    representation_verified: bool = False
    acta_visita_firmada: bool = False
    attachments_valid: bool = True


@dataclass
class SubmissionReceipt:
    submitted: bool
    reference_code: Optional[str] = None
    label_code: Optional[str] = None
    message: str = ""
    subsanacion_required: bool = False
    subsanacion_reason: Optional[str] = None


class FilingConnector(ABC):
    connector_id: str
    portal_name: str

    @abstractmethod
    def validate_package(self, expediente: Expediente, mandatory_fields: list[str]) -> FilingValidationResult:
        """Verifica casuística previa al envío (guardarraíl legal y de integridad)."""

    @abstractmethod
    def submit(self, expediente: Expediente) -> SubmissionReceipt:
        """Prepara/simula el registro en la sede autonómica (requiere HITL previo)."""

    @abstractmethod
    def register_subsanacion(self, expediente: Expediente, reason: str) -> SubmissionReceipt:
        """Registra una incidencia/requerimiento de subsanación post-envío."""
