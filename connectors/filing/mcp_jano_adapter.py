"""Adaptador de frontera MCP para delegar la Fase 4 al servidor MCP de Jano.IA.

IMPORTANTE: La ejecución telemática real de Fase 4 permanece PENDIENTE hasta activar
el servicio MCP externo (`jano-public-admin-gateway`). Este adaptador ensambla el
`McpFilingBundle` verificado, planifica las herramientas MCP de Jano.IA y ofrece
la recepción de entregables de Fase 5 (Etiqueta Oficial + Justificante de Registro).
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any, Optional

import httpx

from connectors.filing.base import FilingValidationResult
from core.models.expediente import EstadoExpediente, Expediente, TipoDocumento
from core.models.mcp_filing import (
    JanoMcpServerConfig,
    JanoMcpSimulationResult,
    McpFilingArtifact,
    McpFilingBundle,
)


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

    def build_jano_dossier_payload(
        self,
        expediente: Expediente,
        *,
        include_nrc: bool = False,
    ) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
        """Mapea un Expediente a los campos, adjuntos Zero-Custody y consentimientos de Jano.IA."""
        inm = expediente.inmueble
        tech = expediente.borrador_tecnico
        pkg = expediente.paquete_registro

        fields: dict[str, Any] = {
            "applicant_id": inm.titular_nif or "12345678Z",
            "applicant_name": inm.titular_nombre or "Titular Expediente",
            "cadastral_ref": inm.referencia_catastral or "",
            "property_address": inm.direccion or "",
            "municipality": inm.municipio or "Barcelona",
            "cee_phase": tech.cee_phase or "existente",
            "estimated_rating": (tech.estimated_rating or "E").strip().upper(),
            "fee_amount_eur": pkg.fee_amount_eur,
            "representation_declaration": True,
        }
        if include_nrc:
            nrc = next(
                (t.referencia_pago_nrc for t in expediente.tramites_pago if t.referencia_pago_nrc),
                None,
            )
            if nrc:
                fields["nrc_code"] = nrc

        # Mapear tipos de documento internos -> doc_key de Jano.IA ICAEN
        doc_key_map = {
            TipoDocumento.XML_CEE: ("xml_cee", "application/xml", False),
            TipoDocumento.PDF_CEE: ("pdf_cee", "application/pdf", True),
            TipoDocumento.REPRESENTACION_TITULARIDAD: ("representacion_titularidad", "application/pdf", False),
            TipoDocumento.DECLARACION_REPRESENTACION: ("representacion_titularidad", "application/pdf", False),
            TipoDocumento.ESCRITURA_NOTA_SIMPLE: ("representacion_titularidad", "application/pdf", False),
            TipoDocumento.ACTA_VISITA: ("acta_visita", "application/pdf", False),
            TipoDocumento.JUSTIFICANTE_TASA: ("justificante_tasa", "application/pdf", False),
        }
        seen_keys: set[str] = set()
        attachments: list[dict[str, Any]] = []
        pades_ok = bool(pkg.signature_evidence and pkg.signature_evidence.pades_valid) or pkg.technician_signed
        # Priorizar documentos específicos de representación sobre nota simple genérica
        ordered_docs = sorted(
            expediente.documentos,
            key=lambda d: 1 if d.doc_type == TipoDocumento.ESCRITURA_NOTA_SIMPLE else 0,
        )
        for doc in ordered_docs:
            mapped = doc_key_map.get(doc.doc_type)
            if not mapped:
                continue
            doc_key, default_mime, requires_sig = mapped
            if doc_key in seen_keys:
                continue
            seen_keys.add(doc_key)
            attachments.append(
                {
                    "doc_key": doc_key,
                    "filename": doc.filename,
                    "mime_type": doc.mime_type or default_mime,
                    "size_bytes": max(1, int(doc.size_bytes or 1024)),
                    "sha256": doc.sha256 or "a" * 64,
                    "has_digital_signature": pades_ok if requires_sig else False,
                }
            )

        consents = ["representation_declaration"]
        return fields, attachments, consents

    def execute_simulated_icaen_filing(
        self,
        expediente: Expediente,
        *,
        stop_before_payment: bool = False,
        identity_method: str = "idcat_mobil",
        otp_code: str = "000000",
        simulated_nrc: Optional[str] = None,
        transport: Optional[httpx.BaseTransport] = None,
        timeout_sec: float = 15.0,
    ) -> JanoMcpSimulationResult:
        """Ejecuta el flujo completo contra el servidor MCP de Jano.IA en modo SIMULACIÓN.

        Garantía de seguridad:
        - SIEMPRE opera con `simulate='sandbox-otp'` / `'sandbox-payment'`.
        - NUNCA ejecuta un cargo bancario real ni un registro vinculante real.
        - Si `stop_before_payment=True`, se detiene en el Payment Firewall (`awaiting_payment`)
          justo antes de simular el pago de tasas.
        """
        client = JanoMcpStreamableHttpClient(
            self.config,
            transport=transport,
            timeout_sec=timeout_sec,
        )
        steps_log: list[dict[str, Any]] = []

        def _call(tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
            payload = client.call_tool(tool_name, arguments)
            steps_log.append(
                {
                    "tool": tool_name,
                    "ok": "error" not in payload and not payload.get("isError"),
                    "status": payload.get("status")
                    or ("ready" if payload.get("ready_to_execute") else None)
                    or ("valid" if payload.get("valid") else None),
                }
            )
            if "error" in payload or payload.get("isError"):
                raise RuntimeError(f"Jano.IA MCP tool '{tool_name}' failed: {payload}")
            return payload

        try:
            client.initialize()

            # 1. search_procedures
            search_res = _call(
                "search_procedures",
                {"query": "certificat eficiencia energetica", "limit": 5},
            )
            procs = search_res.get("procedures") or []
            icaen_proc = next(
                (p for p in procs if "icaen" in (p.get("id") or "").lower()),
                procs[0] if procs else None,
            )
            if not icaen_proc:
                raise RuntimeError("No se encontró el trámite ICAEN en Jano.IA MCP.")
            procedure_id = icaen_proc["id"]
            sia_code = icaen_proc.get("sia_code")

            # 2. inspect_procedure_execution_spec
            _call("inspect_procedure_execution_spec", {"procedure_id": procedure_id})

            # 3. validate_procedure_dossier (sin NRC para forzar la parada en Payment Gate si tasa > 0)
            fields, attachments, consents = self.build_jano_dossier_payload(
                expediente,
                include_nrc=False,
            )
            preflight = _call(
                "validate_procedure_dossier",
                {
                    "procedure_id": procedure_id,
                    "identity_method": identity_method,
                    "execution_mode": "cloud_ephemeral",
                    "fields": fields,
                    "explicit_consents": consents,
                    "attachments": attachments,
                },
            )
            if not preflight.get("ready_to_execute"):
                return JanoMcpSimulationResult(
                    expediente_id=expediente.id,
                    procedure_id=procedure_id,
                    sia_code=sia_code,
                    preflight_ready=False,
                    preflight_issues=preflight.get("issues") or [],
                    final_status="preflight_blocked",
                    steps_executed=steps_log,
                )

            # 4. start_procedure_session (Modo 2 Cloud Efímero, sandbox-otp)
            start_res = _call(
                "start_procedure_session",
                {
                    "procedure_id": procedure_id,
                    "identity_method": identity_method,
                    "execution_mode": "cloud_ephemeral",
                    "fields": fields,
                    "explicit_consents": consents,
                    "attachments": attachments,
                    "simulate": "sandbox-otp",
                },
            )
            session_id = start_res["session_id"]

            # 5. advance_procedure_session (OTP -> Payment Gate o Pre-Commit si exento letra A)
            after_otp = _call(
                "advance_procedure_session",
                {
                    "session_id": session_id,
                    "otp_code": otp_code,
                    "simulate": "sandbox-otp",
                },
            )
            status = after_otp["status"]
            draft = after_otp.get("draft_summary") or {}
            calculated_fee = float(draft.get("calculated_fee_eur") or 0.0)
            payment_gate_reached = status == "awaiting_payment"

            if payment_gate_reached and stop_before_payment:
                expediente.paquete_registro.mcp_submission_status = "awaiting_payment_gate"
                return JanoMcpSimulationResult(
                    expediente_id=expediente.id,
                    procedure_id=procedure_id,
                    sia_code=sia_code,
                    session_id=session_id,
                    preflight_ready=True,
                    payment_gate_reached=True,
                    stopped_before_payment=True,
                    payment_simulated=False,
                    calculated_fee_eur=calculated_fee,
                    final_status=status,
                    steps_executed=steps_log,
                )

            # 6. Si pasó por Payment Gate, simular NRC sin ejecutar cobro real
            nrc_used: Optional[str] = None
            if payment_gate_reached:
                nrc_to_send = (
                    simulated_nrc
                    or next(
                        (t.referencia_pago_nrc for t in expediente.tramites_pago if t.referencia_pago_nrc),
                        None,
                    )
                    or f"SIM-NRC-{expediente.id[-6:].upper()}"
                )
                after_pay = _call(
                    "advance_procedure_session",
                    {
                        "session_id": session_id,
                        "payment_reference_nrc": nrc_to_send,
                        "simulate": "sandbox-payment",
                    },
                )
                status = after_pay["status"]
                draft = after_pay.get("draft_summary") or {}
                nrc_used = nrc_to_send
            else:
                after_pay = after_otp

            # 7. Confirmación Pre-Commit Gate (simulado, sin envío real a sede)
            commit_token = draft.get("commit_challenge_token")
            if status == "awaiting_final_commit":
                final_res = _call(
                    "advance_procedure_session",
                    {
                        "session_id": session_id,
                        "commit_challenge_token": commit_token,
                        "user_confirmed_commit": True,
                        "simulate": "sandbox-payment",
                    },
                )
            else:
                final_res = after_pay

            receipt = final_res.get("receipt") or {}
            csv_code = receipt.get("csv_code")
            csv_verified = False
            if csv_code:
                csv_res = _call(
                    "verify_official_csv",
                    {"csv_code": csv_code, "institution_id": "ES-CAT-ICAEN"},
                )
                csv_verified = bool(csv_res.get("valid"))

            submission_ref = receipt.get("registration_number") or f"ICAEN-SIM-{expediente.id[-6:]}"
            label_code = receipt.get("label_code") or (
                f"ETQ-CT-{(expediente.borrador_tecnico.estimated_rating or 'E').upper()}-SIM001"
            )

            # 8. Ingesta Fase 5 en el Expediente local
            phase5 = self.ingest_phase5_deliverables(
                expediente,
                submission_reference=submission_ref,
                label_code=label_code,
            )

            return JanoMcpSimulationResult(
                expediente_id=expediente.id,
                procedure_id=procedure_id,
                sia_code=sia_code,
                session_id=session_id,
                preflight_ready=True,
                payment_gate_reached=payment_gate_reached,
                stopped_before_payment=False,
                payment_simulated=bool(receipt.get("payment_simulated", True)),
                calculated_fee_eur=calculated_fee,
                nrc_code=nrc_used,
                commit_challenge_token=commit_token,
                final_status=final_res.get("status", "completed"),
                submission_reference=submission_ref,
                expediente_number=receipt.get("expediente_number"),
                csv_code=csv_code,
                csv_verified=csv_verified,
                verification_url=receipt.get("verification_url"),
                label_code=label_code,
                fecha_caducidad_cee=phase5.get("fecha_caducidad_cee"),
                steps_executed=steps_log,
            )
        finally:
            client.close()


class JanoMcpStreamableHttpClient:
    """Cliente minimalista JSON-RPC 2.0 Streamable HTTP para el servidor MCP de Jano.IA."""

    def __init__(
        self,
        config: JanoMcpServerConfig,
        *,
        transport: Optional[httpx.BaseTransport] = None,
        timeout_sec: float = 15.0,
    ) -> None:
        self.config = config
        raw_url = config.mcp_url.rstrip("/")
        self.endpoint_url = f"{raw_url}/"
        self._req_id = 0
        self._session_id: Optional[str] = None
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            **config.build_auth_headers(),
        }
        self._client = httpx.Client(
            headers=headers,
            transport=transport,
            timeout=timeout_sec,
            follow_redirects=True,
        )

    def close(self) -> None:
        self._client.close()

    def _next_id(self) -> int:
        self._req_id += 1
        return self._req_id

    @staticmethod
    def _parse_response(resp: httpx.Response) -> dict[str, Any]:
        resp.raise_for_status()
        ct = resp.headers.get("content-type", "")
        if "text/event-stream" in ct:
            for line in resp.text.splitlines():
                if line.startswith("data:"):
                    raw = line[len("data:") :].strip()
                    if raw:
                        return json.loads(raw)
            raise RuntimeError(f"Respuesta SSE vacía del servidor MCP (HTTP {resp.status_code})")
        return resp.json()

    def initialize(self) -> dict[str, Any]:
        payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "cert-energetico-ia", "version": "1.0.0"},
            },
        }
        resp = self._client.post(self.endpoint_url, json=payload)
        data = self._parse_response(resp)
        sid = resp.headers.get("mcp-session-id")
        if sid:
            self._session_id = sid
        return data

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        headers = {"mcp-session-id": self._session_id} if self._session_id else {}
        payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        resp = self._client.post(self.endpoint_url, json=payload, headers=headers)
        envelope = self._parse_response(resp)
        if "error" in envelope:
            return envelope
        result = envelope.get("result") or {}
        if result.get("isError"):
            return result
        content = result.get("content") or []
        if content and isinstance(content[0], dict) and "text" in content[0]:
            try:
                return json.loads(content[0]["text"])
            except Exception:
                return {"raw_text": content[0]["text"]}
        return result
