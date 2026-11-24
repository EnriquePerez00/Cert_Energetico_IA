"""1. Orquestador de Expediente (CaseOrchestratorAgent)."""

from __future__ import annotations

import re
from typing import Optional

from core.llm.gemini_client import GeminiClient
from core.models.agent_io import OrchestratorTurnOutput
from core.models.expediente import (
    ChatMessage,
    EstadoExpediente,
    EstadoFase,
    Expediente,
    FamiliaEdificacion,
    utc_now_iso,
)
from core.policy.loader import PolicyPackLoader
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.base import BaseAgent
from core.swarm.consistency_auditor import ConsistencyAuditorAgent
from core.swarm.document_intake import (
    CATASTRO_RE,
    DIRECCION_RE,
    NIF_RE,
    SURFACE_UTIL_RE,
    TITULAR_RE,
    YEAR_RE,
    DocumentIntakeAgent,
)
from core.swarm.filing_casuistry import FilingCasuistryAgent
from core.swarm.jurisdiction import JurisdictionPolicyAgent
from core.swarm.technical_calc import TechnicalCalcAgent


INLINE_SURF_RE = re.compile(r"\b(\d{2,5}(?:[.,]\d{1,2})?)\s*(?:m2|m²)\b", re.IGNORECASE)
INLINE_YEAR_RE = re.compile(r"\b(?:de|del|año|construido en)\s+(18\d{2}|19\d{2}|20\d{2})\b", re.IGNORECASE)
STREET_RE = re.compile(
    r"\b((?:carrer|calle|c/|av\.|avinguda|avenida|passeig|paseo|plaça|plaza|rambla)\s+[A-ZÁÉÍÓÚÑa-záéíóúñ0-9 ,ºª-]{4,70})",
    re.IGNORECASE,
)


class CaseOrchestratorAgent(BaseAgent):
    name = "CaseOrchestratorAgent"

    def __init__(
        self,
        store: Optional[SQLiteCaseStore] = None,
        llm_client: Optional[GeminiClient] = None,
        policy_loader: Optional[PolicyPackLoader] = None,
    ) -> None:
        self.store = store or SQLiteCaseStore()
        self.llm = llm_client or GeminiClient()
        super().__init__(model_router=self.llm.router)
        self.policy_loader = policy_loader or PolicyPackLoader()

        self.jurisdiction_agent = JurisdictionPolicyAgent(
            self.policy_loader, llm_client=self.llm, model_router=self.model_router
        )
        self.document_agent = DocumentIntakeAgent(self.llm, store=self.store)
        self.auditor_agent = ConsistencyAuditorAgent(self.policy_loader, model_router=self.model_router)
        self.technical_agent = TechnicalCalcAgent(llm_client=self.llm, model_router=self.model_router)
        self.filing_agent = FilingCasuistryAgent(self.policy_loader, model_router=self.model_router)

    def create_case(
        self,
        titulo: str = "Nuevo expediente CEE",
        ccaa: str = "ES-CT",
        municipio: str = "Barcelona",
        persona_rol: str = "propietario",
    ) -> Expediente:
        exp = Expediente(titulo=titulo, persona_rol=persona_rol)
        exp.inmueble.ccaa = ccaa
        exp.inmueble.municipio = municipio
        exp.mensajes.append(
            ChatMessage(
                role="assistant",
                content=(
                    f"Hola, he abierto el expediente **{exp.id}** ({municipio}, {ccaa}). "
                    "Cuéntame qué tipo de inmueble es, el motivo del CEE (venta, alquiler, obra nueva, "
                    "reforma mayor, edificio público >250 m², pública concurrencia >500 m² o ITE) "
                    "y sube cualquier documento que tengas (Catastro, escrituras, planos, facturas, fotos o XML)."
                ),
                quick_actions=[
                    {"label": "Piso en alquiler (Barcelona)", "message": "Quiero un CEE para alquilar un piso en Carrer Balmes 120, Barcelona, 85 m2, construido en 1978, titular Laura Puig"},
                    {"label": "Edificio con ITE (>45 años)", "message": "Necesito CEE de edificio completo por ITE en Carrer Mallorca 240, Barcelona, 950 m2, construido en 1965, titular Comunidad Mallorca 240"},
                    {"label": "Local pública concurrencia >500 m²", "message": "Local comercial de pública concurrencia de 620 m2 en Avinguda Diagonal 410, Barcelona, año 1995, titular Retail BCN SL"},
                ],
                agents_invoked=[self.name],
            )
        )
        return self.store.save(exp)

    def _extract_chat_facts(self, expediente: Expediente, text: str) -> list[str]:
        inm = expediente.inmueble
        extracted, equipos = self.document_agent.extractor_tool.extract_from_text(
            text,
            source_label="chat",
        )

        # Fallbacks conversacionales flexibles (calle sin etiqueta, m2 inline, año inline)
        if "direccion" not in extracted:
            if m := STREET_RE.search(text):
                addr = m.group(1).strip().rstrip(".,;")
                if not inm.direccion:
                    extracted["direccion"] = addr
        if "superficie_util_m2" not in extracted:
            if m := INLINE_SURF_RE.search(text):
                extracted["superficie_util_m2"] = float(m.group(1).replace(",", "."))
        if "anio_construccion" not in extracted:
            if m := INLINE_YEAR_RE.search(text):
                extracted["anio_construccion"] = int(m.group(1))

        mapping = self.document_agent.mapper_tool.apply(
            expediente,
            extracted_fields=extracted,
            source_label="chat",
            confidence=0.80,
            equipos=equipos,
        )
        updated = list(mapping.applied_fields)
        if mapping.equipos_added:
            updated.append("equipos_termicos")

        # Actualizar título automáticamente si era genérico y ya tenemos dirección
        if expediente.titulo == "Nuevo expediente CEE" and inm.direccion:
            expediente.titulo = f"{inm.direccion} ({inm.municipio})"

        return updated

    def _build_vivienda_guided_prompt(self, expediente: Expediente) -> Optional[str]:
        """Genera una guía de captación de baja fricción para CEE de vivienda (Familia A)."""
        if expediente.familia != FamiliaEdificacion.A_VIVIENDA_EXISTENTE:
            return None
        inm = expediente.inmueble
        tips: list[str] = []
        if not inm.referencia_catastral or not inm.titular_nif:
            tips.append("sube un **recibo de IBI** o **nota simple** (o pásame la referencia catastral de 20 caracteres)")
        if not inm.superficie_util_m2 or not inm.orientacion:
            tips.append("adjunta un **plano de la vivienda** (si lo tienes)")
        missing_photos = [p["title"] for p in expediente.guided_photo_checklist if not p["completed"]]
        if missing_photos and expediente.estado == EstadoExpediente.RECOPILACION_DOCUMENTAL:
            tips.append(f"sesión fotográfica rápida (2 min): {', '.join(missing_photos[:2])}")
        if not tips:
            return None
        return "Para completar los 4 bloques mínimos sin formularios técnicos: " + "; ".join(tips) + "."

    def _sync_state_machine(self, expediente: Expediente) -> None:
        """Actualiza las 5 fases y el EstadoExpediente global respetando los checkpoints HITL."""
        fases = {f.code: f for f in expediente.fases}
        now = utc_now_iso()

        # F1: Alta y clasificación
        if expediente.familia != FamiliaEdificacion.NO_CLASIFICADA:
            fases["F1_ALTA_CLASIFICACION"].status = EstadoFase.COMPLETADA
            fases["F1_ALTA_CLASIFICACION"].completed_at = fases["F1_ALTA_CLASIFICACION"].completed_at or now
            fases["F1_ALTA_CLASIFICACION"].blockers = []
        else:
            fases["F1_ALTA_CLASIFICACION"].status = EstadoFase.EN_CURSO

        # F2: Ingesta y auditoría
        critical = expediente.hallazgos_criticos_abiertos
        missing = [
            h for h in expediente.hallazgos_auditoria if h.id == "AUD-MISSING-MANDATORY" and h.status == "abierto"
        ]
        if critical:
            fases["F2_INGESTA_AUDITORIA"].status = EstadoFase.BLOQUEADA
            fases["F2_INGESTA_AUDITORIA"].blockers = [h.title for h in critical]
        elif expediente.familia != FamiliaEdificacion.NO_CLASIFICADA and not missing:
            fases["F2_INGESTA_AUDITORIA"].status = EstadoFase.COMPLETADA
            fases["F2_INGESTA_AUDITORIA"].completed_at = fases["F2_INGESTA_AUDITORIA"].completed_at or now
            fases["F2_INGESTA_AUDITORIA"].blockers = []
        elif expediente.familia != FamiliaEdificacion.NO_CLASIFICADA:
            fases["F2_INGESTA_AUDITORIA"].status = EstadoFase.EN_CURSO
            fases["F2_INGESTA_AUDITORIA"].blockers = [m.description for m in missing]

        # F3: Borrador técnico y visita/revisión HITL
        if expediente.borrador_tecnico.technician_validated and not critical:
            fases["F3_BORRADOR_TECNICO_HITL"].status = EstadoFase.COMPLETADA
            fases["F3_BORRADOR_TECNICO_HITL"].completed_at = fases["F3_BORRADOR_TECNICO_HITL"].completed_at or now
            fases["F3_BORRADOR_TECNICO_HITL"].blockers = []
        elif fases["F2_INGESTA_AUDITORIA"].status == EstadoFase.COMPLETADA:
            fases["F3_BORRADOR_TECNICO_HITL"].status = EstadoFase.EN_CURSO
            fases["F3_BORRADOR_TECNICO_HITL"].blockers = ["Pendiente visita presencial y validación por técnico competente (HITL)."]
        else:
            fases["F3_BORRADOR_TECNICO_HITL"].status = EstadoFase.PENDIENTE

        # F4: Casuística, tasa y firma HITL
        pkg = expediente.paquete_registro
        if pkg.ready_to_file:
            fases["F4_CASUISTICA_REGISTRO"].status = EstadoFase.COMPLETADA
            fases["F4_CASUISTICA_REGISTRO"].completed_at = fases["F4_CASUISTICA_REGISTRO"].completed_at or now
            fases["F4_CASUISTICA_REGISTRO"].blockers = []
        elif fases["F3_BORRADOR_TECNICO_HITL"].status == EstadoFase.COMPLETADA:
            fases["F4_CASUISTICA_REGISTRO"].status = EstadoFase.EN_CURSO
            fases["F4_CASUISTICA_REGISTRO"].blockers = pkg.blocking_reasons
        else:
            fases["F4_CASUISTICA_REGISTRO"].status = EstadoFase.PENDIENTE
            fases["F4_CASUISTICA_REGISTRO"].blockers = []

        # F5: Registro ICAEN y etiqueta
        if expediente.estado == EstadoExpediente.REQUIERE_SUBSANACION:
            fases["F5_TRAMITACION_ETIQUETA"].status = EstadoFase.BLOQUEADA
            fases["F5_TRAMITACION_ETIQUETA"].blockers = [pkg.subsanacion_reason or "Subsanación requerida por ICAEN"]
            return
        if expediente.estado == EstadoExpediente.REGISTRADO_ETIQUETA_EMITIDA:
            fases["F5_TRAMITACION_ETIQUETA"].status = EstadoFase.COMPLETADA
            fases["F5_TRAMITACION_ETIQUETA"].completed_at = fases["F5_TRAMITACION_ETIQUETA"].completed_at or now
            fases["F5_TRAMITACION_ETIQUETA"].blockers = []
            return

        # Determinar EstadoExpediente global
        if pkg.ready_to_file:
            expediente.estado = EstadoExpediente.LISTO_PARA_REGISTRO
            fases["F5_TRAMITACION_ETIQUETA"].status = EstadoFase.EN_CURSO
            expediente.next_action = f"Todo validado. Confirmar envío del paquete a {pkg.portal_name}."
        elif fases["F2_INGESTA_AUDITORIA"].status == EstadoFase.COMPLETADA and not expediente.borrador_tecnico.technician_validated:
            expediente.estado = EstadoExpediente.PENDIENTE_REVISION_TECNICA
            expediente.next_action = "Coordinar visita presencial y validación del técnico competente (HITL)."
        elif fases["F3_BORRADOR_TECNICO_HITL"].status == EstadoFase.COMPLETADA:
            expediente.estado = EstadoExpediente.PENDIENTE_REVISION_TECNICA
            expediente.next_action = pkg.blocking_reasons[0] if pkg.blocking_reasons else "Completar XML/PDF, firma y tasa ICAEN."
        else:
            expediente.estado = EstadoExpediente.RECOPILACION_DOCUMENTAL
            if critical:
                expediente.next_action = f"Resolver contradicción crítica: {critical[0].title}"
            elif missing:
                expediente.next_action = missing[0].description
            else:
                expediente.next_action = "Aportar dirección, motivo del CEE y documentación del inmueble."

    def _build_quick_actions(self, expediente: Expediente) -> list[dict[str, str]]:
        actions: list[dict[str, str]] = []
        if expediente.hallazgos_criticos_abiertos:
            actions.append({"label": "Ver hallazgos críticos", "action": "focus_tab:normativa"})
        if expediente.estado == EstadoExpediente.PENDIENTE_REVISION_TECNICA and not expediente.borrador_tecnico.technician_validated:
            actions.append({"label": "Validar visita técnica (HITL)", "action": "hitl_validate_tech"})
        if expediente.borrador_tecnico.technician_validated and not expediente.paquete_registro.technician_signed:
            actions.append({"label": "Registrar firma electrónica técnico", "action": "hitl_sign_tech"})
        if expediente.paquete_registro.fee_status == "pendiente" and expediente.familia != FamiliaEdificacion.NO_CLASIFICADA:
            actions.append({"label": f"Confirmar tasa ICAEN ({expediente.paquete_registro.fee_amount_eur:.2f} €)", "action": "hitl_confirm_fee"})
        if expediente.estado == EstadoExpediente.LISTO_PARA_REGISTRO:
            actions.append({"label": "Enviar registro a ICAEN", "action": "hitl_submit_filing"})
        if expediente.estado == EstadoExpediente.REGISTRADO_ETIQUETA_EMITIDA:
            actions.append({"label": "Simular requerimiento de subsanación", "action": "simulate_subsanacion"})
        return actions

    def handle_turn(
        self,
        expediente_id: str,
        user_message: str = "",
        uploads: Optional[list[tuple[str, bytes, str]]] = None,
    ) -> OrchestratorTurnOutput:
        exp = self.store.get(expediente_id)
        if not exp:
            raise KeyError(f"Expediente {expediente_id} no encontrado")

        uploads = uploads or []
        attachment_names = [u[0] for u in uploads]
        if user_message or attachment_names:
            exp.mensajes.append(
                ChatMessage(
                    role="user",
                    content=user_message or f"Adjunto documentación ({', '.join(attachment_names)}).",
                    attachments=attachment_names,
                )
            )

        invoked: list[str] = [self.name]
        parts: list[str] = []

        # 1. Extraer hechos del chat
        if user_message:
            extracted_chat = self._extract_chat_facts(exp, user_message)
            if extracted_chat:
                self.record_trace(exp, "extract_chat_facts", f"Campos extraídos del chat: {', '.join(extracted_chat)}")

        # 2. Ingesta documental multimodal (Etapa A: DocumentIntakeAgent)
        if uploads:
            invoked.append(self.document_agent.name)
            for filename, content, mime_type in uploads:
                saved_path = self.store.save_upload(exp.id, filename, content)
                intake = self.document_agent.ingest(
                    exp,
                    filename=filename,
                    content_bytes=content,
                    mime_type=mime_type,
                    file_path=str(saved_path),
                )
                parts.append(f"- **Documento procesado:** {intake.summary}")

        # 2b. Enriquecimiento autónomo vía Sede Electrónica del Catastro (Etapa B)
        if exp.inmueble.referencia_catastral:
            cat_res = self.document_agent.enrich_from_catastro(exp)
            if cat_res.success and cat_res.source_mode != "cached":
                if self.document_agent.name not in invoked:
                    invoked.append(self.document_agent.name)
                parts.append(f"- **Enriquecimiento Catastro (Etapa B):** {cat_res.summary}")

        # 3. Clasificación y motor normativo (JurisdictionPolicyAgent)
        invoked.append(self.jurisdiction_agent.name)
        jur = self.jurisdiction_agent.run(exp, user_message=user_message)
        parts.append(f"- **Normativa y clasificación:** {jur.summary}")
        if jur.alertas_municipales:
            parts.append(
                "- **Alertas territoriales (Cataluña/Barcelona):** "
                + "; ".join(jur.alertas_municipales[:3])
            )

        # 4. Auditoría de coherencia y validación cruzada (Etapa C: ConsistencyAuditorAgent)
        invoked.append(self.auditor_agent.name)
        audit = self.auditor_agent.run(exp)
        parts.append(f"- **Auditoría de coherencia:** {audit.summary}")

        # 5. Borrador técnico (TechnicalCalcAgent)
        if exp.familia != FamiliaEdificacion.NO_CLASIFICADA:
            invoked.append(self.technical_agent.name)
            tech = self.technical_agent.run(exp)
            parts.append(f"- **Borrador técnico:** {tech.summary}")

        # 6. Evaluación de casuística y guardarraíl de registro (FilingCasuistryAgent)
        invoked.append(self.filing_agent.name)
        filing = self.filing_agent.evaluate(exp)
        parts.append(f"- **Estado de tramitación ({exp.paquete_registro.connector_id}):** {filing.summary}")

        # 7. Actualizar máquina de estados (Etapa D)
        self._sync_state_machine(exp)

        # 7b. Preguntas directas de confirmación (discordancias no bloqueantes) y guía de captación
        confirm_items = exp.campos_requieren_confirmacion
        if confirm_items:
            q_lines = "\n".join(f"  - {c['question']}" for c in confirm_items[:3])
            parts.append(f"- **Requiere tu confirmación:**\n{q_lines}")

        guided_hint = self._build_vivienda_guided_prompt(exp)
        if guided_hint:
            parts.append(f"- **Captación guiada (vivienda):** {guided_hint}")

        # 8. Redactar respuesta (flash-lite en turnos rutinarios; escala a flash si hay críticos o >1 adjunto)
        deterministic_reply = "\n".join(parts) + f"\n\n**Siguiente acción recomendada:** {exp.next_action}"
        reply = deterministic_reply
        complex_turn = bool(exp.hallazgos_criticos_abiertos) or len(uploads) > 1
        orch_llm_called = False
        if self.llm.enabled:
            llm_reply = self.llm.generate_text(
                system_prompt=(
                    "Eres el Orquestador de Cert_Energetico_IA, asistente experto en Certificados de Eficiencia Energética en España "
                    "(Cataluña / ICAEN y Barcelona). Redacta una respuesta clara, breve y estructurada en español resumiendo los resultados "
                    "del enjambre de agentes sin inventar datos que no estén en el resumen proporcionado."
                ),
                user_prompt=(
                    f"Mensaje del usuario: {user_message}\n"
                    f"Estado del expediente: {exp.estado.value}\n"
                    f"Resumen del enjambre:\n{deterministic_reply}"
                ),
                agent_name=self.name,
                complex_context=complex_turn,
                max_output_tokens=450,
            )
            orch_llm_called = llm_reply is not None
            if llm_reply:
                reply = llm_reply

        self.record_trace(
            exp,
            action="synthesize_turn",
            summary=f"Turno orquestado ({'complejo' if complex_turn else 'rutinario'}). Estado: {exp.estado.value}.",
            details={"complex_context": complex_turn, "agents_invoked": invoked},
            llm_called=orch_llm_called,
            complex_context=complex_turn,
        )

        quick_actions = self._build_quick_actions(exp)
        exp.mensajes.append(
            ChatMessage(
                role="assistant",
                content=reply,
                quick_actions=quick_actions,
                agents_invoked=invoked,
            )
        )
        self.store.save(exp)

        return OrchestratorTurnOutput(
            expediente_id=exp.id,
            estado_actual=exp.estado,
            reply_markdown=reply,
            next_action=exp.next_action,
            quick_actions=quick_actions,
            agents_invoked=invoked,
        )

    # --- Acciones explícitas Human-in-the-Loop (HITL) ---

    def resolve_finding(self, expediente_id: str, finding_id: str, resolution_note: str) -> Expediente:
        exp = self.store.get(expediente_id)
        if not exp:
            raise KeyError(expediente_id)
        for h in exp.hallazgos_auditoria:
            if h.id == finding_id:
                h.status = "resuelto"
                h.resolution_note = resolution_note
                break
        self.auditor_agent.run(exp)
        self.filing_agent.evaluate(exp)
        self._sync_state_machine(exp)
        exp.mensajes.append(
            ChatMessage(
                role="system",
                content=f"Hallazgo **{finding_id}** marcado como resuelto: _{resolution_note}_. Estado actual: **{exp.estado.value}**.",
                agents_invoked=[self.auditor_agent.name, self.filing_agent.name],
            )
        )
        return self.store.save(exp)

    def hitl_validate_technician(
        self,
        expediente_id: str,
        technician_name: str,
        collegiate_no: str,
        inspection_date: str,
        notes: str = "",
    ) -> Expediente:
        exp = self.store.get(expediente_id)
        if not exp:
            raise KeyError(expediente_id)
        exp.borrador_tecnico.technician_validated = True
        exp.borrador_tecnico.technician_name = technician_name
        exp.borrador_tecnico.technician_collegiate_no = collegiate_no
        exp.borrador_tecnico.inspection_date = inspection_date
        exp.borrador_tecnico.technician_notes = notes
        # Marcar campos clave como validados por técnico en pizarra compartida
        for key in ("superficie_util_m2", "referencia_catastral", "anio_construccion"):
            if key in exp.inmueble.campos_provenance:
                exp.inmueble.campos_provenance[key].validated = True
        self.record_trace(
            exp,
            action="hitl_technician_validation",
            summary=f"Inspección y borrador técnico validados por {technician_name} (Col. {collegiate_no}).",
        )
        self.filing_agent.evaluate(exp)
        self._sync_state_machine(exp)
        exp.mensajes.append(
            ChatMessage(
                role="technician",
                content=(
                    f"**Validación técnica (HITL) registrada:** {technician_name} (Col. {collegiate_no}), "
                    f"visita el {inspection_date}. {notes}\n\n**Siguiente acción:** {exp.next_action}"
                ),
                quick_actions=self._build_quick_actions(exp),
                agents_invoked=[self.filing_agent.name],
            )
        )
        return self.store.save(exp)

    def hitl_sign_technician(self, expediente_id: str, technician_name: str) -> Expediente:
        exp = self.store.get(expediente_id)
        if not exp:
            raise KeyError(expediente_id)
        exp.paquete_registro.technician_signed = True
        self.record_trace(
            exp,
            action="hitl_technician_signature",
            summary=f"Firma electrónica habilitada confirmada por el técnico {technician_name}.",
        )
        self.filing_agent.evaluate(exp)
        self._sync_state_machine(exp)
        exp.mensajes.append(
            ChatMessage(
                role="technician",
                content=f"**Firma electrónica habilitada registrada** por {technician_name}. Estado: **{exp.estado.value}**.",
                quick_actions=self._build_quick_actions(exp),
                agents_invoked=[self.filing_agent.name],
            )
        )
        return self.store.save(exp)

    def hitl_sign_upload_pdf(
        self,
        expediente_id: str,
        filename: str,
        pdf_bytes: bytes,
        technician_name: str = "Arq. Marc Soler",
        provider_id: str = "autofirma_local",
    ) -> Expediente:
        """Registra un PDF del CEE firmado con PAdES (AutoFirma/CE3X), verifica su integridad y congela SHA-256."""
        from connectors.signing import get_signing_provider
        from core.models.expediente import Documento, EstadoValidacionDoc, TipoDocumento

        exp = self.store.get(expediente_id)
        if not exp:
            raise KeyError(expediente_id)

        provider = get_signing_provider(provider_id)
        evidence = provider.verify_signed_pdf(
            pdf_bytes,
            filename=filename,
            expected_signer_name=technician_name,
        )

        saved_path = self.store.save_upload(expediente_id, filename, pdf_bytes)
        sha256_hex = evidence.pdf_sha256 or ""

        doc = Documento(
            filename=filename,
            doc_type=TipoDocumento.PDF_CEE,
            mime_type="application/pdf",
            file_path=str(saved_path),
            size_bytes=len(pdf_bytes),
            sha256=sha256_hex,
            validation_status=(
                EstadoValidacionDoc.VALIDO
                if evidence.pades_valid and not evidence.modified_after_signing
                else EstadoValidacionDoc.INCONSISTENTE
            ),
            confidence=1.0 if evidence.pades_valid else 0.4,
            summary=(
                f"PDF CEE firmado ({evidence.status}) — SHA-256: {sha256_hex[:12]}…"
            ),
            notes=list(evidence.verification_notes),
        )
        evidence.pdf_doc_id = doc.id
        exp.documentos.append(doc)
        exp.paquete_registro.signature_evidence = evidence
        exp.paquete_registro.pdf_present = True
        exp.paquete_registro.technician_signed = bool(
            evidence.pades_valid and not evidence.modified_after_signing
        )

        self.record_trace(
            exp,
            action="hitl_pades_verification",
            summary=(
                f"Verificación PAdES ({evidence.verifier_engine}): estado={evidence.status}, "
                f"SHA-256={sha256_hex[:12]}…."
            ),
            details={
                "provider": evidence.provider,
                "status": evidence.status,
                "pades_valid": evidence.pades_valid,
                "modified_after_signing": evidence.modified_after_signing,
                "pdf_sha256": sha256_hex,
            },
        )
        self.filing_agent.evaluate(exp)
        self._sync_state_machine(exp)

        if exp.paquete_registro.technician_signed:
            msg = (
                f"**Firma electrónica PAdES verificada** en `{filename}` "
                f"(motor `{evidence.verifier_engine}`, SHA-256 `{sha256_hex[:12]}…`). "
                f"Estado del expediente: **{exp.estado.value}**."
            )
        else:
            notes_str = " ".join(evidence.verification_notes)
            msg = (
                f"**Firma electrónica RECHAZADA** en `{filename}` (`{evidence.status}`). "
                f"{notes_str}"
            )

        exp.mensajes.append(
            ChatMessage(
                role="technician",
                content=msg,
                attachments=[filename],
                quick_actions=self._build_quick_actions(exp),
                agents_invoked=[self.filing_agent.name],
            )
        )
        return self.store.save(exp)

    def hitl_confirm_fee(self, expediente_id: str) -> Expediente:
        exp = self.store.get(expediente_id)
        if not exp:
            raise KeyError(expediente_id)
        exp.paquete_registro.fee_status = "confirmada_usuario"
        self.record_trace(
            exp,
            action="hitl_fee_confirmed",
            summary=f"Tasa autonómica ({exp.paquete_registro.fee_amount_eur:.2f} €) confirmada explícitamente por usuario/técnico.",
        )
        self.filing_agent.evaluate(exp)
        self._sync_state_machine(exp)
        exp.mensajes.append(
            ChatMessage(
                role="system",
                content=f"**Tasa autonómica confirmada explícitamente** ({exp.paquete_registro.fee_amount_eur:.2f} €). Estado: **{exp.estado.value}**.",
                quick_actions=self._build_quick_actions(exp),
                agents_invoked=[self.filing_agent.name],
            )
        )
        return self.store.save(exp)

    def hitl_submit_filing(self, expediente_id: str) -> tuple[bool, Expediente, str]:
        exp = self.store.get(expediente_id)
        if not exp:
            raise KeyError(expediente_id)
        ok, msg = self.filing_agent.submit_filing(exp)
        self._sync_state_machine(exp)
        exp.mensajes.append(
            ChatMessage(
                role="assistant",
                content=msg,
                quick_actions=self._build_quick_actions(exp),
                agents_invoked=[self.filing_agent.name],
            )
        )
        return ok, self.store.save(exp), msg

    def trigger_subsanacion(self, expediente_id: str, reason: str) -> Expediente:
        exp = self.store.get(expediente_id)
        if not exp:
            raise KeyError(expediente_id)
        msg = self.filing_agent.trigger_subsanacion(exp, reason)
        self._sync_state_machine(exp)
        exp.mensajes.append(
            ChatMessage(
                role="system",
                content=f"**Incidencia / Subsanación post-envío:** {msg}",
                quick_actions=[{"label": "Re-evaluar y reenviar tras subsanación", "action": "hitl_submit_filing"}],
                agents_invoked=[self.filing_agent.name],
            )
        )
        return self.store.save(exp)
