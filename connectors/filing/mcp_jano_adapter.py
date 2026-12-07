"""Adaptador de frontera MCP para delegar la Fase 4 al servidor MCP de Jano.IA.

IMPORTANTE: La ejecución telemática real de Fase 4 permanece PENDIENTE hasta activar
el servicio MCP externo (`jano-public-admin-gateway`). Este adaptador ensambla el
`McpFilingBundle` verificado, planifica las herramientas MCP de Jano.IA y ofrece
la recepción de entregables de Fase 5 (Etiqueta Oficial + Justificante de Registro).
"""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

from connectors.filing.base import FilingValidationResult
from core.models.expediente import EstadoExpediente, Expediente, TipoDocumento
from core.models.mcp_filing import JanoMcpServerConfig, McpFilingArtifact, McpFilingBundle


FILING_ARTIFACT_TYPES = {
    TipoDocumento.XML_CEE,
    TipoDocumento.PDF_CEE,
    TipoDocumento.REPRESENTACION_TITULARIDAD,
    TipoDocumento.DECLARACION_REPRESENTACION,
    TipoDocumento.ACTA_VISITA,
    TipoDocumento.PLANO,
    TipoDocumento.JUSTIFICANTE_TASA,
    TipoDocumento.ESCRITURA_NOTA_SIMPLE,
    TipoDocumento.CATASTRO,
}


class JanoMcpFilingAdapter:
    """Prepara expedientes verificados para su consumo por el servidor MCP de Jano.IA."""

    def __init__(self, config: Optional[JanoMcpServerConfig] = None) -> None:
        self.config = config or JanoMcpServerConfig.from_env()

    def prepare_jano_tool_plan(self, expediente: Expediente) -> list[dict[str, Any]]:
        """Construye la secuencia de tools MCP de Jano.IA sin ejecutar la presentación."""
        ccaa = expediente.inmueble.ccaa or "ES-CT"
        return [
            {
                "step": 1,
                "mcp_tool": "search_procedures",
                "arguments": {
                    "query": f"certificado eficiencia energetica {expediente.inmueble.municipio} {ccaa}",
                    "territory": ccaa,
                },
                "status": "pending_external_mcp",
            },
            {
                "step": 2,
                "mcp_tool": "validate_procedure_dossier",
                "arguments": {
                    "expediente_id": expediente.id,
                    "referencia_catastral": expediente.inmueble.referencia_catastral,
                    "cee_phase": expediente.borrador_tecnico.cee_phase,
                    "tipo_tramite_cee": expediente.inmueble.tipo_tramite_cee,
                },
                "status": "pending_external_mcp",
            },
            {
                "step": 3,
                "mcp_tool": "start_procedure_session",
                "arguments": {
                    "expediente_id": expediente.id,
                    "ccaa_code": ccaa,
                    "portal_url": expediente.paquete_registro.portal_url,
                },
                "status": "pending_external_mcp",
            },
            {
                "step": 4,
                "mcp_tool": "advance_procedure_session",
                "arguments": {
                    "expediente_id": expediente.id,
                    "mode": "phase4_deferred",
                },
                "status": "pending_external_mcp",
            },
            {
                "step": 5,
                "mcp_tool": "verify_official_csv",
                "arguments": {"expediente_id": expediente.id},
                "status": "pending_phase5",
            },
        ]

    def build_handoff_bundle(
        self,
        expediente: Expediente,
        validation: FilingValidationResult,
    ) -> McpFilingBundle:
        """Genera el contrato inmutable McpFilingBundle listo para Jano.IA (sin enviar)."""
        pkg = expediente.paquete_registro
        inm = expediente.inmueble
        tech = expediente.borrador_tecnico

        artifacts = [
            McpFilingArtifact(
                doc_id=doc.id,
                doc_type=doc.doc_type.value,
                filename=doc.filename,
                file_path=doc.file_path,
                mime_type=doc.mime_type,
                size_bytes=doc.size_bytes,
                sha256=doc.sha256,
                verified=doc.validation_status.value == "Válido",
            )
            for doc in expediente.documentos
            if doc.doc_type in FILING_ARTIFACT_TYPES
        ]

        nrc_code = next(
            (t.referencia_pago_nrc for t in expediente.tramites_pago if t.referencia_pago_nrc),
            None,
        )

        ready = bool(validation.ready_to_file)
        exec_status = "ready_for_mcp" if ready else "pending_external_mcp"
        pkg.mcp_ready = ready
        pkg.mcp_provider = self.config.server_name
        pkg.mcp_submission_status = exec_status

        return McpFilingBundle(
            expediente_id=expediente.id,
            ccaa_code=inm.ccaa,
            municipio=inm.municipio,
            portal_name=pkg.portal_name,
            portal_url=pkg.portal_url,
            cee_phase=tech.cee_phase,
            tipo_tramite_cee=inm.tipo_tramite_cee,
            codigo_registro_previo=inm.codigo_registro_previo,
            regimen_tasa=pkg.regimen_tasa,
            fee_amount_eur=pkg.fee_amount_eur,
            fee_status=pkg.fee_status,
            nrc_code=nrc_code,
            inmueble_summary={
                "direccion": inm.direccion,
                "referencia_catastral": inm.referencia_catastral,
                "titular_nombre": inm.titular_nombre,
                "titular_nif": inm.titular_nif,
                "superficie_util_m2": inm.superficie_util_m2,
                "anio_construccion": inm.anio_construccion,
                "familia": expediente.familia.value,
            },
            technician_summary={
                "name": tech.technician_name,
                "nif": tech.technician_nif,
                "collegiate_no": tech.technician_collegiate_no,
                "college": tech.technician_college,
                "inspection_date": tech.inspection_date,
                "software_target": tech.software_target,
                "estimated_rating": tech.estimated_rating,
                "validity_years": tech.validity_years,
                "pades_verified": bool(pkg.signature_evidence and pkg.signature_evidence.pades_valid),
            },
            artifacts=artifacts,
            ready_for_mcp=ready,
            blocking_reasons=list(validation.blocking_reasons),
            mcp_server=self.config.to_public_dict(),
            jano_tool_plan=self.prepare_jano_tool_plan(expediente),
            execution_status=exec_status,
        )

    @staticmethod
    def compute_expiry_date(rating: Optional[str], issued_iso: Optional[str] = None) -> str:
        base = date.fromisoformat(issued_iso[:10]) if issued_iso else date.today()
        years = 5 if (rating or "").strip().upper() == "G" else 10
        try:
            expiry = base.replace(year=base.year + years)
        except ValueError:
            expiry = base.replace(year=base.year + years, day=28)
        return expiry.isoformat()

    def ingest_phase5_deliverables(
        self,
        expediente: Expediente,
        *,
        submission_reference: str,
        label_code: str,
        issued_date: Optional[str] = None,
    ) -> dict[str, Any]:
        """Fase 5: registra los entregables oficiales devueltos por el servicio MCP externo."""
        pkg = expediente.paquete_registro
        pkg.submission_reference = submission_reference
        pkg.label_code = label_code
        pkg.fecha_caducidad_cee = self.compute_expiry_date(
            expediente.borrador_tecnico.estimated_rating,
            issued_iso=issued_date,
        )
        pkg.mcp_submission_status = "completed"
        pkg.subsanacion_required = False
        pkg.subsanacion_reason = None
        expediente.estado = EstadoExpediente.REGISTRADO_ETIQUETA_EMITIDA
        return {
            "submission_reference": submission_reference,
            "label_code": label_code,
            "fecha_caducidad_cee": pkg.fecha_caducidad_cee,
            "cancels_previous_cee": expediente.inmueble.codigo_registro_previo
            if expediente.inmueble.tipo_tramite_cee == "actualizacion_renovacion"
            else None,
        }
