"""6. Agente de Tramitación y Casuística (FilingCasuistryAgent)."""

from __future__ import annotations

from typing import Optional

from connectors.filing import get_filing_connector
from connectors.filing.mcp_jano_adapter import JanoMcpFilingAdapter
from core.llm.model_router import ModelRouter
from core.models.agent_io import FilingCasuistryOutput
from core.models.expediente import EstadoExpediente, Expediente
from core.models.mcp_filing import JanoMcpServerConfig, McpFilingBundle
from core.policy.loader import PolicyPackLoader
from core.swarm.base import BaseAgent
from core.tools.regulatory_library import RegulatoryLibraryTool


class FilingCasuistryAgent(BaseAgent):
    name = "FilingCasuistryAgent"

    def __init__(
        self,
        policy_loader: Optional[PolicyPackLoader] = None,
        model_router: Optional[ModelRouter] = None,
        regulatory_tool: Optional[RegulatoryLibraryTool] = None,
        mcp_adapter: Optional[JanoMcpFilingAdapter] = None,
    ) -> None:
        super().__init__(model_router=model_router)
        self.loader = policy_loader or PolicyPackLoader()
        self.regulatory_tool = regulatory_tool
        self.mcp_adapter = mcp_adapter or JanoMcpFilingAdapter(JanoMcpServerConfig.from_env())

    def evaluate(self, expediente: Expediente) -> FilingCasuistryOutput:
        bundle = self.loader.resolve(
            ccaa=expediente.inmueble.ccaa,
            municipio=expediente.inmueble.municipio,
            familia=expediente.familia,
            anio_construccion=expediente.inmueble.anio_construccion,
        )
        connector = get_filing_connector(bundle.connector_id)

        pkg = expediente.paquete_registro
        pkg.connector_id = bundle.connector_id
        pkg.portal_name = bundle.portal_name
        pkg.portal_url = bundle.portal_url
        pkg.regimen_tasa = bundle.regimen_tasa
        if bundle.regimen_tasa == "gratuita":
            pkg.fee_status = "exenta_sin_pago"

        # Aplicar cálculo dinámico de exención/bonificación ICAEN (A=0€, B=50%, C-G=100%)
        effective_fee = bundle.fee_amount_eur
        fee_desc = bundle.fee_description
        if hasattr(connector, "compute_effective_fee"):
            effective_fee, is_exempt, note = connector.compute_effective_fee(
                bundle.fee_amount_eur, expediente.borrador_tecnico.estimated_rating
            )
            if note:
                fee_desc = f"{bundle.fee_description} · {note}"
            if is_exempt:
                pkg.fee_status = "exenta_sin_pago"
            elif pkg.fee_status == "exenta_sin_pago":
                pkg.fee_status = "pendiente"

        pkg.fee_amount_eur = effective_fee
        pkg.fee_description = fee_desc

        val = connector.validate_package(expediente, bundle.mandatory_fields)
        pkg.object_type = val.object_type
        pkg.xml_present = val.xml_present
        pkg.pdf_present = val.pdf_present
        pkg.xml_pdf_consistent = val.xml_pdf_consistent
        pkg.representation_verified = val.representation_verified
        pkg.acta_visita_firmada = val.acta_visita_firmada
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

    def prepare_mcp_handoff(self, expediente: Expediente) -> McpFilingBundle:
        """Ensambla el paquete McpFilingBundle para el servidor MCP de Jano.IA (Fase 4 pendiente)."""
        bundle_cfg = self.loader.resolve(
            ccaa=expediente.inmueble.ccaa,
            municipio=expediente.inmueble.municipio,
            familia=expediente.familia,
            anio_construccion=expediente.inmueble.anio_construccion,
        )
        connector = get_filing_connector(bundle_cfg.connector_id)
        val = connector.validate_package(expediente, bundle_cfg.mandatory_fields)
        mcp_bundle = self.mcp_adapter.build_handoff_bundle(expediente, val)
        if mcp_bundle.ready_for_mcp and expediente.estado != EstadoExpediente.REGISTRADO_ETIQUETA_EMITIDA:
            expediente.estado = EstadoExpediente.LISTO_PARA_PRESENTACION_MCP
        self.record_trace(
            expediente,
            action="prepare_mcp_handoff",
            summary=(
                f"Hand-off MCP ({self.mcp_adapter.config.server_name}) "
                + ("LISTO (Fase 4 pendiente de ejecución externa)." if mcp_bundle.ready_for_mcp else f"BLOQUEADO ({len(mcp_bundle.blocking_reasons)} requisitos pendientes).")
            ),
            details={
                "mcp_server": self.mcp_adapter.config.server_name,
                "mcp_user": self.mcp_adapter.config.client_user,
                "ready_for_mcp": mcp_bundle.ready_for_mcp,
                "artifacts_count": len(mcp_bundle.artifacts),
                "execution_status": mcp_bundle.execution_status,
            },
        )
        return mcp_bundle

    def receive_mcp_phase5_result(
        self,
        expediente: Expediente,
        *,
        submission_reference: str,
        label_code: str,
        issued_date: Optional[str] = None,
    ) -> dict[str, object]:
        """Fase 5: registra los entregables oficiales tras la presentación externa por MCP."""
        result = self.mcp_adapter.ingest_phase5_deliverables(
            expediente,
            submission_reference=submission_reference,
            label_code=label_code,
            issued_date=issued_date,
        )
        self.record_trace(
            expediente,
            action="receive_mcp_phase5_deliverables",
            summary=f"Entregables Fase 5 recibidos vía MCP: ref={submission_reference}, etiqueta={label_code}, caducidad={result['fecha_caducidad_cee']}.",
            details=result,
        )
        return result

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
