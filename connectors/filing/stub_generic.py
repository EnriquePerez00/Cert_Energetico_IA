"""Stub genérico de conector de tramitación para futuras Comunidades Autónomas."""

from __future__ import annotations

from uuid import uuid4

from connectors.filing.base import FilingConnector, FilingValidationResult, SubmissionReceipt
from core.models.expediente import ChecklistItem, Expediente, TipoDocumento


class GenericStubFilingConnector(FilingConnector):
    connector_id = "stub-generic"
    portal_name = "Registro Autonómico Genérico (Stub MVP v0.1)"

    def validate_package(self, expediente: Expediente, mandatory_fields: list[str]) -> FilingValidationResult:
        blockers: list[str] = []
        missing = [f for f in mandatory_fields if not getattr(expediente.inmueble, f, None)]
        if missing:
            blockers.append(f"Faltan campos obligatorios: {', '.join(missing)}")
        if expediente.hallazgos_criticos_abiertos:
            blockers.append("Existen hallazgos críticos de auditoría sin resolver.")
        if not expediente.borrador_tecnico.technician_validated:
            blockers.append("Falta validación del técnico competente (HITL).")
        acta_visita_firmada = bool(
            expediente.paquete_registro.acta_visita_firmada
            or any(d.doc_type == TipoDocumento.ACTA_VISITA for d in expediente.documentos)
        )
        if not acta_visita_firmada:
            blockers.append(
                "Falta Acta de Visita Presencial firmada por el cliente/representante y el técnico (art. 6.5 RD 390/2021)."
            )
        if not expediente.paquete_registro.technician_signed:
            blockers.append("Falta firma electrónica del técnico competente (HITL).")

        checklist = [
            ChecklistItem(
                id="stub_datos",
                category="casuistica",
                label="Datos básicos estatales completos",
                required=True,
                completed=len(missing) == 0,
            ),
            ChecklistItem(
                id="stub_acta_visita",
                category="hitl",
                label="Acta de visita presencial firmada por cliente y técnico (RD 390/2021, art. 6.5)",
                required=True,
                completed=acta_visita_firmada,
            ),
            ChecklistItem(
                id="stub_hitl",
                category="hitl",
                label="Validación y firma del técnico competente",
                required=True,
                completed=expediente.borrador_tecnico.technician_validated
                and expediente.paquete_registro.technician_signed,
            ),
        ]
        return FilingValidationResult(
            ready_to_file=len(blockers) == 0,
            blocking_reasons=blockers,
            checklist=checklist,
            object_type=expediente.inmueble.objeto_registral or "unidad",
            acta_visita_firmada=acta_visita_firmada,
        )

    def submit(self, expediente: Expediente) -> SubmissionReceipt:
        ref = f"REG-STUB-{uuid4().hex[:8].upper()}"
        return SubmissionReceipt(
            submitted=True,
            reference_code=ref,
            label_code=f"ETQ-STUB-{uuid4().hex[:6].upper()}",
            message=f"Paquete listo/simulado en conector stub ({self.portal_name}). Referencia: {ref}.",
        )

    def register_subsanacion(self, expediente: Expediente, reason: str) -> SubmissionReceipt:
        return SubmissionReceipt(
            submitted=False,
            reference_code=expediente.paquete_registro.submission_reference,
            message=f"Incidencia de subsanación registrada: {reason}",
            subsanacion_required=True,
            subsanacion_reason=reason,
        )
