"""6. Agente de Tramitación y Casuística (FilingCasuistryAgent)."""

from __future__ import annotations

from typing import Optional

from connectors.filing import get_filing_connector
from core.llm.model_router import ModelRouter
from core.models.agent_io import FilingCasuistryOutput
from core.models.expediente import EstadoExpediente, Expediente
from core.policy.loader import PolicyPackLoader
from core.swarm.base import BaseAgent


class FilingCasuistryAgent(BaseAgent):
    name = "FilingCasuistryAgent"

    def __init__(
        self,
        policy_loader: Optional[PolicyPackLoader] = None,
        model_router: Optional[ModelRouter] = None,
    ) -> None:
        super().__init__(model_router=model_router)
        self.loader = policy_loader or PolicyPackLoader()

    def evaluate(self, expediente: Expediente) -> FilingCasuistryOutput:
        bundle = self.loader.resolve(
            ccaa=expediente.inmueble.ccaa,
            municipio=expediente.inmueble.municipio,
            familia=expediente.familia,
            anio_construccion=expediente.inmueble.anio_construccion,
        )
        connector = get_filing_connector(bundle.connector_id)
        val = connector.validate_package(expediente, bundle.mandatory_fields)

        pkg = expediente.paquete_registro
        pkg.connector_id = bundle.connector_id
        pkg.portal_name = bundle.portal_name
        pkg.object_type = val.object_type
        pkg.fee_amount_eur = bundle.fee_amount_eur
        pkg.fee_description = bundle.fee_description
        pkg.xml_present = val.xml_present
        pkg.pdf_present = val.pdf_present
        pkg.xml_pdf_consistent = val.xml_pdf_consistent
        pkg.representation_verified = val.representation_verified
        pkg.attachments_valid = val.attachments_valid
        pkg.ready_to_file = val.ready_to_file
        pkg.blocking_reasons = val.blocking_reasons
        pkg.checklist = val.checklist

        summary = (
            f"Guardarraíl {bundle.connector_id}: "
            + (
                "LISTO PARA REGISTRO (todos los requisitos y HITL superados)."
                if val.ready_to_file
                else f"BLOQUEADO ({len(val.blocking_reasons)} requisitos pendientes)."
            )
        )
        self.record_trace(
            expediente,
            action="evaluate_filing_guardrail",
            summary=summary,
            details={
                "connector_id": bundle.connector_id,
                "ready_to_file": val.ready_to_file,
                "blocking_count": len(val.blocking_reasons),
            },
        )
        return FilingCasuistryOutput(
            ready_to_file=val.ready_to_file,
            blocking_reasons=val.blocking_reasons,
            checklist=val.checklist,
            fee_amount_eur=pkg.fee_amount_eur,
            fee_description=pkg.fee_description,
            object_type=pkg.object_type,
            summary=summary,
        )

    def submit_filing(self, expediente: Expediente) -> tuple[bool, str]:
        eval_res = self.evaluate(expediente)
        if not eval_res.ready_to_file:
            reasons = "; ".join(eval_res.blocking_reasons)
            msg = f"No se puede tramitar todavía. Bloqueos activos: {reasons}"
            self.record_trace(expediente, action="submit_blocked", summary=msg)
            return False, msg

        connector = get_filing_connector(expediente.paquete_registro.connector_id)
        receipt = connector.submit(expediente)
        expediente.paquete_registro.submission_reference = receipt.reference_code
        expediente.paquete_registro.label_code = receipt.label_code
        expediente.paquete_registro.subsanacion_required = False
        expediente.paquete_registro.subsanacion_reason = None
        expediente.estado = EstadoExpediente.REGISTRADO_ETIQUETA_EMITIDA

        self.record_trace(
            expediente,
            action="submit_filing",
            summary=receipt.message,
            details={
                "reference_code": receipt.reference_code,
                "label_code": receipt.label_code,
            },
        )
        return True, receipt.message

    def trigger_subsanacion(self, expediente: Expediente, reason: str) -> str:
        connector = get_filing_connector(expediente.paquete_registro.connector_id)
        receipt = connector.register_subsanacion(expediente, reason)
        expediente.paquete_registro.subsanacion_required = True
        expediente.paquete_registro.subsanacion_reason = reason
        expediente.estado = EstadoExpediente.REQUIERE_SUBSANACION

        self.record_trace(
            expediente,
            action="register_subsanacion",
            summary=receipt.message,
            details={"reason": reason},
        )
        return receipt.message
