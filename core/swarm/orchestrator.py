"""1. Orquestador de Expediente (CaseOrchestratorAgent)."""

from __future__ import annotations

import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Optional

from core.llm.gemini_client import GeminiClient
from core.models.agent_io import OrchestratorTurnOutput
from core.models.mcp_filing import McpFilingBundle
from core.models.expediente import (
    ChatMessage,
    EstadoExpediente,
    EstadoFase,
    Expediente,
    FamiliaEdificacion,
    PendingSubstitutionProposal,
    utc_now_iso,
)
from core.models.telemetry import TurnEvent
from core.models.context import get_user_context, get_case_context, get_turn_telemetry, clear_context
from core.policy.loader import PolicyPackLoader
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.base import BaseAgent
from core.swarm.consistency_auditor import ConsistencyAuditorAgent
from core.swarm.context_router import (
    CaseContextSummary,
    CaseIntentRouter,
    IntentRoutingDecision,
    UserIntent,
    build_case_context,
    is_explicit_domain_command,
)
from core.swarm.data_resolver import (
    CaseDataResolver,
    format_approval_candidates_suggestion,
    format_missing_data_suggestion,
)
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
from core.tools.regulatory_library import RegulatoryLibraryTool
from core.reports.library import _visita_readiness


INLINE_SURF_RE = re.compile(r"\b(\d{2,5}(?:[.,]\d{1,2})?)\s*(?:m2|m²)\b", re.IGNORECASE)
INLINE_YEAR_RE = re.compile(r"\b(?:de|del|año|construido en)\s+(18\d{2}|19\d{2}|20\d{2})\b", re.IGNORECASE)
STREET_RE = re.compile(
    r"\b((?:carrer|calle|c/|av\.|avinguda|avenida|passeig|paseo|plaça|placa|plaza|rambla|travessera|traves[ií]a|ronda|gran\s+v[ií]a|v[ií]a|cam[ií]|camino|passatge|pasaje)\s+[A-ZÁÉÍÓÚÑa-záéíóúñ'\-\s]{2,40}?,?\s+\d{1,4}(?:\s*,?\s*\d{1,2}[ºª°]\s*[A-Za-z0-9ºª°]{0,3})?)(?=\s*(?:,|\.|;|$|\ben\b|\bbarcelona\b|\bmadrid\b|\bvalencia\b|\bsevilla\b|\bgirona\b|\btarragona\b|\blleida\b))",
    re.IGNORECASE,
)
BARE_ADDRESS_RE = re.compile(
    r"^\s*([A-ZÁÉÍÓÚÑa-záéíóúñ][A-ZÁÉÍÓÚÑa-záéíóúñ'\-]{1,25}(?:\s+[A-ZÁÉÍÓÚÑa-záéíóúñ'\-]{2,25}){0,4}\s+\d{1,4}(?:\s*-\s*\d{1,4})?(?:\s*,\s*(?:esc\.?|escalera|piso|planta|bajo|bajos|ático|atico|\d{1,2}\s*[-/ºª°]\s*[A-Za-z0-9ºª°]{1,3})[^\n;]{0,40})?)\s*$",
    re.IGNORECASE,
)
_BARE_ADDRESS_EXCLUDE_RE = re.compile(
    r"\b(?:m2|m²|kw|kwh|eur|euros?|años?|habitaciones?|personas?|plantas?|superficie|altura|construido|alquiler|venta|reforma|tengo|son|unos?|aprox)\b",
    re.IGNORECASE,
)
PORTAL_CORRECTION_RE = re.compile(
    r"\b(?:portal|n[úu]mero|n[º°]\.?|es\s+el|el\s+portal\s+es(?:\s+el)?)\s*(\d{1,4})\b",
    re.IGNORECASE,
)
_TRIVIAL_SHORT_REPLY_RE = re.compile(
    r"^\s*(?:s[ií]|no|ok|vale|confirmo|perfecto|gracias|hola|de acuerdo|\d{1,5}(?:[.,]\d{1,2})?\s*(?:m2|m²|m)?|[0-9A-Z]{20})\s*[.!]?\s*$",
    re.IGNORECASE,
)
LLM_EXTRACTION_MIN_CHARS = 18
LLM_EXTRACTION_MIN_WORDS = 4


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
        self.regulatory_tool = RegulatoryLibraryTool(regulatory_store=self.store.regulatory)
        self.data_resolver = CaseDataResolver()
        self.intent_router = CaseIntentRouter()

        self.jurisdiction_agent = JurisdictionPolicyAgent(
            self.policy_loader,
            llm_client=self.llm,
            model_router=self.model_router,
            kg_store=self.store.kg,
            regulatory_tool=self.regulatory_tool,
        )
        self.document_agent = DocumentIntakeAgent(self.llm, store=self.store)
        self.auditor_agent = ConsistencyAuditorAgent(
            self.policy_loader,
            model_router=self.model_router,
            kg_store=self.store.kg,
            regulatory_tool=self.regulatory_tool,
        )
        self.technical_agent = TechnicalCalcAgent(
            llm_client=self.llm,
            model_router=self.model_router,
            regulatory_tool=self.regulatory_tool,
            vault=self.document_agent.vault_tool,
        )
        self.filing_agent = FilingCasuistryAgent(
            self.policy_loader,
            model_router=self.model_router,
            regulatory_tool=self.regulatory_tool,
        )

    def get_case_context(
        self,
        expediente_id: str,
        *,
        trigger_event: str = "selected",
    ) -> CaseContextSummary:
        """Devuelve el resumen estructurado del expediente activo para el chat o los agentes."""
        exp = self.store.get(expediente_id)
        if not exp:
            raise KeyError(f"Expediente {expediente_id} no encontrado")
        return build_case_context(exp, trigger_event=trigger_event)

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
        initial_ctx = build_case_context(exp, trigger_event="created")
        self.record_trace(
            exp,
            action="case_context_initialized",
            summary=f"Contexto inicial del expediente {exp.id} listo ({municipio}, {ccaa}, rol={persona_rol}).",
            details={
                "trigger_event": "created",
                "estado": initial_ctx.estado,
                "fase_actual": initial_ctx.fase_actual.get("code"),
                "progreso_pct": initial_ctx.progreso_pct,
            },
        )
        exp.mensajes.append(
            ChatMessage(
                role="assistant",
                content="Hola, ¿por dónde empezamos?",
                quick_actions=[],
                agents_invoked=[],
            )
        )
        return self.store.save(exp)

    def _should_use_llm_for_chat_extraction(
        self,
        text: str,
        *,
        has_pending_context: bool = False,
    ) -> bool:
        """Usa LLM para extraer hechos; en respuestas breves a una pregunta activa (ej. 'es el 97') también lo activa."""
        if not self.llm.enabled:
            return False
        stripped = (text or "").strip()
        if not stripped:
            return False
        if _TRIVIAL_SHORT_REPLY_RE.match(stripped):
            return False
        if has_pending_context:
            return True
        words = [w for w in stripped.split() if any(ch.isalnum() for ch in w)]
        return len(stripped) >= LLM_EXTRACTION_MIN_CHARS or len(words) >= LLM_EXTRACTION_MIN_WORDS

    @staticmethod
    def _last_assistant_message(expediente: Expediente) -> str:
        for msg in reversed(expediente.mensajes):
            if msg.role == "assistant" and (msg.content or "").strip():
                return msg.content.strip()
        return ""

    def _extract_chat_facts(
        self,
        expediente: Expediente,
        text: str,
        *,
        pre_turn_context: Optional[CaseContextSummary] = None,
        medium_proposals_out: Optional[dict[str, tuple[Any, str, str]]] = None,
    ) -> list[str]:
        inm = expediente.inmueble
        extracted: dict[str, Any] = {}
        equipos: list[Any] = []
        llm_extracted_keys: list[str] = []
        is_correction = False
        replace_address = False

        last_assistant = self._last_assistant_message(expediente)
        has_pending = bool(
            expediente.pending_field_requests
            or (last_assistant and "?" in last_assistant)
        )

        # 1. Extracción semántica LLM-first (Dialogue State Tracking)
        if self._should_use_llm_for_chat_extraction(text, has_pending_context=has_pending):
            ctx_txt = pre_turn_context.to_prompt_text() if pre_turn_context is not None else ""
            try:
                llm_facts = self.llm.extract_chat_facts_json(
                    text,
                    context_text=ctx_txt,
                    last_assistant_message=last_assistant,
                    agent_name=self.name,
                )
            except TypeError:
                llm_facts = self.llm.extract_chat_facts_json(
                    text,
                    context_text=ctx_txt,
                    agent_name=self.name,
                )
            if isinstance(llm_facts, dict):
                is_correction = bool(llm_facts.get("is_correction"))
                replace_address = bool(llm_facts.get("replace_address"))
                raw_hypotheses = llm_facts.get("inferred_hypotheses")
                for key, raw_val in llm_facts.items():
                    if key in ("is_correction", "replace_address", "inferred_hypotheses") or raw_val in (None, "", []):
                        continue
                    val = raw_val
                    if key in ("superficie_util_m2", "superficie_construida_m2", "altura_libre_m"):
                        try:
                            val = float(str(raw_val).replace(",", "."))
                        except ValueError:
                            continue
                    elif key == "anio_construccion":
                        try:
                            val = int(raw_val)
                        except (ValueError, TypeError):
                            continue
                    elif key == "referencia_catastral":
                        compact = re.sub(r"[\s\-]", "", str(raw_val).upper())
                        if not re.fullmatch(r"[0-9A-Z]{20}", compact):
                            continue
                        val = compact
                    elif key == "titular_nif":
                        val = str(raw_val).strip().upper()
                    elif key == "direccion_componentes" and isinstance(raw_val, dict):
                        val = {
                            k: (str(v).strip() if v not in (None, "") else None)
                            for k, v in raw_val.items()
                            if k in ("sigla", "calle", "numero", "escalera", "planta", "puerta")
                            and v not in (None, "")
                        }
                        if not val:
                            continue
                    elif isinstance(raw_val, str):
                        val = raw_val.strip()
                    extracted[key] = val
                    llm_extracted_keys.append(key)

                # Política de 3 bandas de confianza para inferencias implícitas:
                # - Alta (>= 0.85): se incorpora al estado y se confirma en positivo.
                # - Media (0.55 - 0.84): se pasa como propuesta cerrada para validar con el usuario.
                # - Baja (< 0.55): se descarta para evitar alucinaciones.
                if isinstance(raw_hypotheses, list):
                    for hyp in raw_hypotheses:
                        if not isinstance(hyp, dict):
                            continue
                        h_field = str(hyp.get("field") or "").strip()
                        h_val = hyp.get("value")
                        h_reason = str(hyp.get("reason") or "").strip()
                        try:
                            h_conf = float(hyp.get("confidence", 0.0))
                        except (TypeError, ValueError):
                            h_conf = 0.0
                        if (
                            not h_field
                            or h_val in (None, "")
                            or h_field in extracted
                            or getattr(inm, h_field, None) not in (None, "")
                        ):
                            continue
                        if h_conf >= 0.85:
                            extracted[h_field] = h_val
                            llm_extracted_keys.append(h_field)
                        elif 0.55 <= h_conf < 0.85 and medium_proposals_out is not None:
                            medium_proposals_out[h_field] = (h_val, "inferred:chat_llm", h_reason)

        # 2. Fallback determinista ($0) solo para modo sin LLM o campos no cubiertos por LLM
        regex_extracted, equipos = self.document_agent.extractor_tool.extract_from_text(
            text,
            source_label="chat",
        )
        for k, v in regex_extracted.items():
            if k not in extracted and v is not None:
                extracted[k] = v

        if not llm_extracted_keys:
            if "direccion" not in extracted:
                has_pending_direccion = any(
                    r.field_name == "direccion" and not r.awaiting_approval
                    for r in expediente.pending_field_requests
                )
                if m := STREET_RE.search(text):
                    extracted["direccion"] = m.group(1).strip().rstrip(".,;")
                elif inm.direccion and (m_portal := PORTAL_CORRECTION_RE.search(text)):
                    new_num = m_portal.group(1)
                    if re.search(r"\b\d{1,4}(?:\s*-\s*\d{1,4})?\b", inm.direccion):
                        extracted["direccion"] = re.sub(
                            r"\b\d{1,4}(?:\s*-\s*\d{1,4})?\b", new_num, inm.direccion, count=1
                        )
                    else:
                        extracted["direccion"] = f"{inm.direccion.strip()} {new_num}"
                    extracted["direccion_componentes"] = {"numero": new_num}
                    is_correction = True
                elif (
                    not inm.direccion
                    and not has_pending_direccion
                    and not _BARE_ADDRESS_EXCLUDE_RE.search(text)
                    and (m_bare := BARE_ADDRESS_RE.match(text.strip()))
                ):
                    extracted["direccion"] = m_bare.group(1).strip().rstrip(".,;")
            if "superficie_util_m2" not in extracted:
                if m := INLINE_SURF_RE.search(text):
                    extracted["superficie_util_m2"] = float(m.group(1).replace(",", "."))
            if "anio_construccion" not in extracted:
                if m := INLINE_YEAR_RE.search(text):
                    extracted["anio_construccion"] = int(m.group(1))

        # Si el LLM corrigió solo direccion_componentes.numero sin actualizar el texto plano `direccion`,
        # sincronizar también `direccion` preservando el resto de la cadena.
        if (
            "direccion" not in extracted
            and isinstance(extracted.get("direccion_componentes"), dict)
            and extracted["direccion_componentes"].get("numero")
            and inm.direccion
        ):
            new_num = str(extracted["direccion_componentes"]["numero"]).strip()
            if re.search(r"\b\d{1,4}(?:\s*-\s*\d{1,4})?\b", inm.direccion):
                extracted["direccion"] = re.sub(
                    r"\b\d{1,4}(?:\s*-\s*\d{1,4})?\b", new_num, inm.direccion, count=1
                )

        source_lbl = (
            "chat_correction"
            if is_correction
            else ("chat_llm" if llm_extracted_keys else "chat")
        )
        confidence = 0.92 if is_correction else (0.88 if llm_extracted_keys else 0.80)
        
        # Paso 3: Enrutar facts al bus canónico en lugar de mapper_tool
        # Convertir extracted fields a facts (source_path, value, context) format
        facts = []
        for field_name, value in extracted.items():
            source_path = CHAT_FIELD_TO_SOURCE_PATH.get(field_name)
            if source_path:
                facts.append((source_path, value, f"Chat: {field_name}"))
        
        # Enrutar all facts a través del bus canónico
        conflicts = self._commit_canonical_facts(
            expediente,
            facts,
            source=source_lbl,
            confidence=confidence,
            validated=False,
            force_override=is_correction,
        )
        
        # Consolidar derivados después de commit (ej. direccion_componentes → escalera_piso_puerta)
        _consolidate_escalera_piso_puerta_from_direccion_componentes(expediente, source_label=source_lbl)
        
        # NUEVO: Procesar conflictos de duplicidad (cuando valor externo prevale sobre manual)
        # Generar propuestas de sustitución para valores que requieren validación del usuario
        if conflicts:
            from core.models.expediente import PendingSubstitutionProposal
            from core.swarm.data_resolver import format_substitution_proposals_suggestion
            
            for conflict in conflicts:
                if (conflict.get("requires_user_validation") 
                    and conflict.get("existing_is_external")
                    and conflict["new_value"] != conflict["existing_value"]):
                    
                    # Crear propuesta de sustitución
                    field_name = conflict["field"]
                    label = INMUEBLE_MAPPABLE_FIELDS.get(field_name, {}).get("label", field_name)
                    
                    prop = PendingSubstitutionProposal(
                        field_name=field_name,
                        label=label,
                        existing_value=conflict["existing_value"],
                        existing_source=conflict["existing_source"],
                        proposed_value=conflict["new_value"],
                        proposed_source=conflict["new_source"],
                        is_external_conflict=True,
                        notified_in_chat=False,
                    )
                    expediente.pending_substitutions.append(prop)
                    self.record_trace(
                        expediente,
                        action="substitution_proposal_created",
                        summary=f"Propuesta de sustitución: {field_name} = {conflict['new_value']} (actual: {conflict['existing_value']} desde {conflict['existing_source']})",
                    )
        
        # Mantener compatibilidad: registrar equipos (no están en bus aún)
        # TODO: Paso 7a - Agregar equipos_termicos al bus canónico también
        updated = [field_name for field_name in extracted.keys() 
                   if CHAT_FIELD_TO_SOURCE_PATH.get(field_name)]
        if equipos:
            # Agregar equipos directamente (manejo legacy)
            for equipo in equipos:
                expediente.inmueble.add_or_update_equipo(equipo)
            updated.append("equipos_termicos")

        # Si el usuario corrigió explícitamente la dirección en el chat, cerrar posible alerta previa de discrepancia
        # e invalidar datos derivados de la finca/RC anterior si cambió a otra dirección
        if (is_correction or "direccion" in updated) and "direccion" in updated:
            for h in expediente.hallazgos_auditoria:
                if h.id == "AUD-ADDR-MISMATCH" and h.status == "abierto":
                    h.status = "resuelto"
                    h.resolution_note = "Dirección actualizada explícitamente por el usuario en el chat."
            if (is_correction or replace_address) and "referencia_catastral" not in extracted:
                if replace_address:
                    inm.invalidate_catastro_derived_fields(keep_fields=set(extracted.keys()))
                else:
                    rc_prov = inm.campos_provenance.get("referencia_catastral")
                    rc_src = (rc_prov.source if rc_prov else "").lower()
                    if inm.referencia_catastral and (not rc_prov or (not rc_prov.validated and (rc_src.startswith("api:") or rc_src.startswith("chat")))):
                        inm.referencia_catastral = None
                        inm.campos_provenance.pop("referencia_catastral", None)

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

        # F3: Informe técnico y visita/ validación cliente
        # Gate legal DURO conforme Art. 6.5 RD 390/2021 e ICAEN Criterios Art. 4
        # - Proyecto (cee_phase="proyecto"): NO requiere visita presencial
        # - Existente/Terminado: visita obligatoria (hasta 90 días) + acta firmada + datos completos
        
        cee_phase = expediente.borrador_tecnico.cee_phase or "existente"
        is_proyecto = cee_phase == "proyecto"
        visita_readiness = _visita_readiness(expediente)
        
        if is_proyecto:
            # Art. 8 RD 390/2021: CEE de Proyecto no requiere visita presencial
            expediente.borrador_tecnico.visit_mode = "no_requiere_proyecto"
            if expediente.borrador_tecnico.technician_validated and not critical:
                fases["F3_BORRADOR_TECNICO_HITL"].status = EstadoFase.COMPLETADA
                fases["F3_BORRADOR_TECNICO_HITL"].completed_at = fases["F3_BORRADOR_TECNICO_HITL"].completed_at or now
                fases["F3_BORRADOR_TECNICO_HITL"].blockers = []
            elif fases["F2_INGESTA_AUDITORIA"].status == EstadoFase.COMPLETADA:
                fases["F3_BORRADOR_TECNICO_HITL"].status = EstadoFase.EN_CURSO
                fases["F3_BORRADOR_TECNICO_HITL"].blockers = ["Pendiente validación del técnico competente (Proyecto no requiere visita presencial)."]
            else:
                fases["F3_BORRADOR_TECNICO_HITL"].status = EstadoFase.PENDIENTE
        else:
            # Edificio existente/terminado: aplicar Art. 6.5 RD 390/2021 (GATE DURO)
            # Requisitos: technician_validated + visit_data_complete + acta_visita_firmada + visita ≤ 90 días
            blockers_f3: list[str] = []
            
            if not expediente.borrador_tecnico.technician_validated:
                blockers_f3.append("Validación técnica no completada (HITL).")
            
            if not visita_readiness["complete"]:
                missing_datos = visita_readiness.get("missing", [])
                missing_str = ", ".join(missing_datos[:3])  # mostrar top 3
                blockers_f3.append(f"Datos de visita incompletos: {missing_str}{' ...' if len(missing_datos) > 3 else ''}.")
                if not visita_readiness["photos_complete"]:
                    fotos_encontradas = len(visita_readiness.get("photos", set()))
                    blockers_f3.append(f"Fotos requeridas: {fotos_encontradas}/4 adjuntas (fachada, ventana, caldera/ACS, clima).")
            
            if not expediente.paquete_registro.acta_visita_firmada:
                blockers_f3.append("Acta de visita presencial no firmada (art. 6.5 RD 390/2021).")
            
            if blockers_f3:
                fases["F3_BORRADOR_TECNICO_HITL"].status = EstadoFase.BLOQUEADA
                fases["F3_BORRADOR_TECNICO_HITL"].blockers = blockers_f3
            else:
                # Todos los requisitos cumplidos → F3 COMPLETADA
                expediente.borrador_tecnico.visit_data_complete = True
                expediente.borrador_tecnico.visit_mode = "remota_con_datos" if visita_readiness.get("photos_complete") else "presencial"
                fases["F3_BORRADOR_TECNICO_HITL"].status = EstadoFase.COMPLETADA
                fases["F3_BORRADOR_TECNICO_HITL"].completed_at = fases["F3_BORRADOR_TECNICO_HITL"].completed_at or now
                fases["F3_BORRADOR_TECNICO_HITL"].blockers = []
            
            # Gestionar F3 EN_CURSO si se cumple parte de requisitos
            if (fases["F3_BORRADOR_TECNICO_HITL"].status not in (EstadoFase.COMPLETADA, EstadoFase.BLOQUEADA) 
                and fases["F2_INGESTA_AUDITORIA"].status == EstadoFase.COMPLETADA):
                fases["F3_BORRADOR_TECNICO_HITL"].status = EstadoFase.EN_CURSO
                if not blockers_f3:
                    fases["F3_BORRADOR_TECNICO_HITL"].blockers = ["Pendiente visita presencial y validación por técnico competente (HITL)."]
            elif fases["F3_BORRADOR_TECNICO_HITL"].status not in (EstadoFase.COMPLETADA, EstadoFase.BLOQUEADA):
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

        # Estado terminal: NO_SUJETO_EXENTO (Art. 3.2 RD 390/2021) — expediente finalizado
        if expediente.estado == EstadoExpediente.NO_SUJETO_EXENTO:
            for f in expediente.fases:
                f.status = EstadoFase.COMPLETADA
                f.blockers = []
                f.completed_at = f.completed_at or now
            return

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
        if expediente.estado == EstadoExpediente.NO_SUJETO_EXENTO:
            return []
        actions: list[dict[str, str]] = []
        if expediente.hallazgos_criticos_abiertos:
            actions.append({"label": "Ver hallazgos críticos", "action": "focus_tab:normativa"})
        if expediente.estado == EstadoExpediente.PENDIENTE_REVISION_TECNICA and not expediente.borrador_tecnico.technician_validated:
            actions.append({"label": "Validar visita técnica (HITL)", "action": "hitl_validate_tech"})
        if expediente.borrador_tecnico.technician_validated and not expediente.paquete_registro.acta_visita_firmada:
            actions.append({"label": "Acreditar Acta de Visita firmada", "action": "hitl_acta_visita"})
        if expediente.borrador_tecnico.technician_validated and not expediente.paquete_registro.technician_signed:
            actions.append({"label": "Registrar firma electrónica técnico", "action": "hitl_sign_tech"})
        if expediente.paquete_registro.fee_status == "pendiente" and expediente.familia != FamiliaEdificacion.NO_CLASIFICADA:
            actions.append({"label": f"Confirmar tasa ICAEN ({expediente.paquete_registro.fee_amount_eur:.2f} €)", "action": "hitl_confirm_fee"})
        if expediente.estado == EstadoExpediente.LISTO_PARA_REGISTRO:
            actions.append({"label": "Enviar registro a ICAEN", "action": "hitl_submit_filing"})
        if expediente.estado == EstadoExpediente.REGISTRADO_ETIQUETA_EMITIDA:
            actions.append({"label": "Simular requerimiento de subsanación", "action": "simulate_subsanacion"})
        return actions

    def _build_operational_suggestion(self, exp: Expediente, ctx: CaseContextSummary) -> Optional[str]:
        """Genera una sugerencia breve y accionable para que el usuario valide o aporte información faltante."""
        if exp.estado == EstadoExpediente.NO_SUJETO_EXENTO:
            return None
        if exp.hallazgos_criticos_abiertos:
            h = exp.hallazgos_criticos_abiertos[0]
            return f"Revisa y aclara **{h.title}** (pestaña Normativa/Auditoría) para desbloquear la siguiente fase."
        if exp.pending_field_requests:
            nxt = exp.pending_field_requests[0]
            if nxt.awaiting_approval and nxt.proposed_value is not None:
                return format_approval_candidates_suggestion(exp.pending_field_requests, max_items=3)
            return format_missing_data_suggestion(exp.pending_field_requests, max_items=3)
        if exp.estado == EstadoExpediente.PENDIENTE_REVISION_TECNICA:
            if not exp.borrador_tecnico.technician_validated:
                return "Cuando realices la inspección presencial, registra la validación técnica (HITL) para pasar al registro."
            if not exp.paquete_registro.acta_visita_firmada:
                return "Adjunta o acredita el **Acta de Visita firmada** para desbloquear el registro."
            if not exp.paquete_registro.technician_signed:
                return "Firma el PDF del CEE con AutoFirma/PAdES y súbelo para verificar la firma."
            if exp.paquete_registro.fee_status == "pendiente":
                return f"Confirma o inicia el pago de la tasa ({exp.paquete_registro.fee_amount_eur:.2f} €) para dejarlo listo."
        if exp.estado == EstadoExpediente.LISTO_PARA_REGISTRO:
            return f"Ya puedes confirmar el envío del expediente a **{exp.paquete_registro.portal_name}**."
        return None

    def _build_focused_intent_reply(
        self,
        exp: Expediente,
        ctx: CaseContextSummary,
        routing: IntentRoutingDecision,
        agent_parts: list[str],
        *,
        user_message: str,
    ) -> str:
        """Construye una respuesta corta, operativa y orientada a los siguientes pasos sin volcar el contexto."""
        lines: list[str] = []

        if routing.intent == UserIntent.STATUS_AND_NEXT_STEPS:
            if ctx.hallazgos_criticos:
                lines.append(
                    f"Hay **{len(ctx.hallazgos_criticos)} bloqueo(s) crítico(s)** pendientes: "
                    + "; ".join(h["title"] for h in ctx.hallazgos_criticos[:2])
                    + "."
                )
            elif ctx.datos_faltantes:
                faltan = ", ".join(m["label"].lower() for m in ctx.datos_faltantes[:3])
                lines.append(f"Para avanzar faltan estos datos: **{faltan}**.")
            elif exp.paquete_registro.blocking_reasons:
                lines.append(
                    "Pendiente para cerrar el trámite: "
                    + "; ".join(exp.paquete_registro.blocking_reasons[:3])
                    + "."
                )
            else:
                lines.append(f"El expediente está en **{exp.estado.value}** y sin bloqueos críticos.")

        elif routing.intent == UserIntent.NORMATIVE_INQUIRY:
            if exp.reglas_activas:
                top_rules = "; ".join(f"{r.title}" for r in exp.reglas_activas[:3])
                lines.append(f"Normativa clave aplicable ({exp.inmueble.municipio}): {top_rules}.")
            if exp.alertas_municipales:
                lines.append(f"Aviso importante: {exp.alertas_municipales[0]}")
            if user_message and self.regulatory_tool is not None:
                hits = self.regulatory_tool.search_regulations(
                    user_message,
                    jurisdiction=exp.inmueble.ccaa,
                    top_k=2,
                )
                if hits:
                    refs = "; ".join(
                        f"{h.get('norm_id', '')} {h.get('article_ref', '')}".strip()
                        for h in hits
                    )
                    lines.append(f"Referencias: {refs}.")

        elif routing.intent == UserIntent.AUDIT_AND_CONSISTENCY:
            if exp.hallazgos_criticos_abiertos:
                crit_txt = "; ".join(f"**{h.title}**" for h in exp.hallazgos_criticos_abiertos[:3])
                lines.append(f"Detectadas contradicciones críticas: {crit_txt}.")
            else:
                lines.append("No hay contradicciones críticas abiertas en los datos y documentos actuales.")

        elif routing.intent == UserIntent.TECHNICAL_CALC_AND_MEASURES:
            draft = exp.borrador_tecnico
            if draft.estimated_rating:
                lines.append(
                    f"Calificación preliminar estimada: **{draft.estimated_rating}** "
                    f"(vigencia {draft.validity_years} años, {draft.software_target} · Zona {draft.climate_zone})."
                )
            if draft.recommended_measures:
                meds = "; ".join(
                    f"{m.title} (~{m.estimated_saving_pct:.0f}% ahorro)"
                    for m in draft.recommended_measures[:2]
                )
                lines.append(f"Mejoras sugeridas: {meds}.")

        elif routing.intent == UserIntent.PAYMENT_AND_FEES:
            pkg = exp.paquete_registro
            lines.append(
                f"Tasa autonómica: **{pkg.fee_amount_eur:.2f} €** (estado: {pkg.fee_status})."
            )
            if not exp.tramites_pago and pkg.fee_amount_eur > 0:
                lines.append(
                    "Si quieres abonarla ahora, dime *«iniciar pago de la tasa»* y te paso el enlace y guía oficial."
                )

        elif routing.intent in (UserIntent.FILING_AND_REGISTRATION, UserIntent.SUBSANACION_HELP):
            pkg = exp.paquete_registro
            if pkg.subsanacion_required and pkg.subsanacion_reason:
                lines.append(f"Subsanación pendiente: {pkg.subsanacion_reason}")
            elif pkg.blocking_reasons:
                lines.append(
                    "Antes de registrar falta: " + "; ".join(pkg.blocking_reasons[:3]) + "."
                )
            elif pkg.ready_to_file:
                lines.append(f"Todo validado y listo para presentar en **{pkg.portal_name}**.")

        elif routing.intent == UserIntent.OUT_OF_SCOPE:
            lines.append(
                "Esa solicitud queda fuera de mi ámbito. Estoy especializado exclusivamente en la gestión de "
                "**Certificados de Eficiencia Energética (CEE)** y trámites edificatorios asociados "
                "(identificación catastral, documentación técnica, cálculo CE3X, tasas y registro oficial en ICAEN)."
            )
            if exp.next_action:
                lines.append(f"Si quieres seguir con este expediente, el **siguiente paso** es: {exp.next_action}")
            return "\n".join(lines)

        lines.append(f"**Siguiente paso:** {exp.next_action}")
        suggestion = self._build_operational_suggestion(exp, ctx)
        if suggestion and suggestion.lower() not in exp.next_action.lower():
            lines.append(f"**Sugerencia:** {suggestion}")
        return "\n".join(lines)
    def _emit_turn_event(
        self,
        expediente_id: str,
        user_message: str,
        n_uploads: int,
        agents_invoked: list[str],
        wall_time_ms: float,
    ) -> None:
        """Emite un evento TurnEvent con telemetría acumulada del turno."""
        try:
            user_id = get_user_context() or "unknown"
            case_id = get_case_context() or expediente_id
            telemetry = get_turn_telemetry()
            
            turn_event = TurnEvent(
                user_id=user_id,
                case_id=case_id,
                message_chars=len(user_message),
                n_uploads=n_uploads,
                agents_invoked=list(telemetry.get("agents", set())) or agents_invoked,
                n_llm_calls=telemetry.get("n_llm_calls", 0),
                total_tokens_turn=telemetry.get("total_tokens", 0),
                total_cost_turn_usd=telemetry.get("total_cost_usd", 0.0),
                wall_time_ms=wall_time_ms,
            )
            self.store.telemetry.record_turn_event(turn_event)
        except Exception:
            # Best-effort: no fallar si hay error en telemetría
            pass



    def handle_turn(
        self,
        expediente_id: str,
        user_message: str = "",
        uploads: Optional[list[tuple[str, bytes, str]]] = None,
    ) -> OrchestratorTurnOutput:
        t0_wall = time.perf_counter()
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
        newly_saved_slots: list[tuple[str, object]] = []
        approved_proposals: list[tuple[str, object, str]] = []
        rejected_proposals: list[tuple[str, object, str]] = []
        slot_captured: list[tuple[str, object]] = []

        # 0. Construir contexto estructurado del expediente activo ANTES de interpretar la intención
        pre_turn_context = build_case_context(exp, trigger_event="chat_turn")

        # 1. Procesar aprobaciones/rechazos sobre candidatos detectados en documentos del mismo expediente,
        #    extraer hechos del chat y capturar respuestas directas (slot-filling)
        medium_proposals: dict[str, tuple[Any, str, str]] = {}
        if user_message:
            approved_proposals, rejected_proposals = self.data_resolver.process_approval_reply(
                exp, user_message=user_message, llm_client=self.llm
            )
            if approved_proposals:
                self.record_trace(
                    exp,
                    action="field_proposal_approved_to_db",
                    summary="Datos confirmados por el usuario e incorporados a BD: "
                    + ", ".join(f"{k}={v} ({src})" for k, v, src in approved_proposals),
                )
            if rejected_proposals:
                self.record_trace(
                    exp,
                    action="field_proposal_rejected",
                    summary="Propuestas descartadas por el usuario: "
                    + ", ".join(f"{k}={v} ({src})" for k, v, src in rejected_proposals),
                )

            # NUEVO: Procesar respuestas sobre propuestas de sustitución (Sí/No para duplicidades)
            substitution_accepted, substitution_rejected = self.data_resolver.process_substitution_reply(
                exp, user_message=user_message, llm_client=self.llm
            )
            if substitution_accepted:
                self.record_trace(
                    exp,
                    action="substitution_proposal_accepted",
                    summary="Sustituciones confirmadas por el usuario e incorporadas a BD: "
                    + ", ".join(f"{k}={v} ({src})" for k, v, src in substitution_accepted),
                )
                # Agregar a approved_proposals para reporting consistente
                approved_proposals.extend(substitution_accepted)
            if substitution_rejected:
                self.record_trace(
                    exp,
                    action="substitution_proposal_rejected",
                    summary="Sustituciones descartadas (manteniendo valor externo): "
                    + ", ".join(f"{k}={v} ({src})" for k, v, src in substitution_rejected),
                )

            extracted_chat = self._extract_chat_facts(
                exp,
                user_message,
                pre_turn_context=pre_turn_context,
                medium_proposals_out=medium_proposals,
            )
            if extracted_chat:
                self.record_trace(exp, "extract_chat_facts", f"Campos extraídos del chat: {', '.join(extracted_chat)}")
                for f_key in extracted_chat:
                    if f_key != "equipos_termicos":
                        newly_saved_slots.append((f_key, getattr(exp.inmueble, f_key, None)))

            if not is_explicit_domain_command(user_message):
                slot_captured = self.data_resolver.capture_pending_answer(
                    exp,
                    user_message=user_message,
                    already_extracted_fields=set(extracted_chat) | {k for k, _, _ in approved_proposals},
                    llm_client=self.llm,
                )
            if slot_captured:
                newly_saved_slots.extend(slot_captured)
                self.record_trace(
                    exp,
                    action="slot_answer_saved_to_db",
                    summary="Datos respondidos en chat guardados en BD para todos los agentes: "
                    + ", ".join(f"{k}={v}" for k, v in slot_captured),
                    details={"captured_slots": {k: v for k, v in slot_captured}},
                )

        # 1b. Interpretar intención combinando contexto del expediente + mensaje del usuario y decidir agentes
        state_mutated = bool(approved_proposals or rejected_proposals or newly_saved_slots or uploads)
        routing_context = build_case_context(exp, trigger_event="chat_turn") if state_mutated else pre_turn_context
        routing = self.intent_router.interpret(
            routing_context,
            user_message=user_message,
            uploads_count=len(uploads),
            state_mutated=state_mutated,
            approval_handled=bool(approved_proposals or rejected_proposals),
            slot_captured=bool(slot_captured),
            llm_client=self.llm,
        )
        target_set = set(routing.target_agents)
        self.record_trace(
            exp,
            action="interpret_intent_and_route",
            summary=f"Intención '{routing.intent.value}' -> agentes seleccionados: {', '.join(routing.target_agents)}.",
            details={
                "intent": routing.intent.value,
                "confidence": routing.confidence,
                "rationale": routing.rationale,
                "target_agents": list(routing.target_agents),
                "full_pipeline": routing.full_pipeline,
                "case_context_snapshot": {
                    "expediente_id": routing_context.expediente_id,
                    "familia": routing_context.familia_code,
                    "estado": routing_context.estado,
                    "fase_actual": routing_context.fase_actual.get("code"),
                    "progreso_pct": routing_context.progreso_pct,
                },
            },
            llm_called=routing.llm_used,
        )

        # 2. Ingesta documental multimodal (Etapa A: DocumentIntakeAgent)
        # Guardado en disco en paralelo cuando llegan múltiples archivos (margen seguro de CPU)
        if uploads and "DocumentIntakeAgent" in target_set:
            invoked.append(self.document_agent.name)
            if len(uploads) > 1:
                max_workers = min(len(uploads), max(1, (os.cpu_count() or 4) - 2))
                with ThreadPoolExecutor(max_workers=max_workers) as pool:
                    saved_paths = list(
                        pool.map(lambda u: self.store.save_upload(exp.id, u[0], u[1]), uploads)
                    )
            else:
                saved_paths = [self.store.save_upload(exp.id, uploads[0][0], uploads[0][1])]
            for (filename, content, mime_type), saved_path in zip(uploads, saved_paths):
                intake = self.document_agent.ingest(
                    exp,
                    filename=filename,
                    content_bytes=content,
                    mime_type=mime_type,
                    file_path=str(saved_path),
                )
                parts.append(f"- **Documento procesado:** {intake.summary}")

        # 2b. Resolución autónoma de RC por dirección (DNPLOC) + Enriquecimiento vía Sede Electrónica del Catastro (Etapa B)
        catastro_needs_floor_door = False
        catastro_needs_address_clarification = False
        catastro_clarification_hint: Optional[str] = None
        can_query_catastro = bool(
            exp.inmueble.referencia_catastral or (exp.inmueble.direccion and exp.inmueble.municipio)
        )
        if can_query_catastro and (routing.full_pipeline or "DocumentIntakeAgent" in target_set):
            cat_res = self.document_agent.resolve_and_enrich_from_catastro(exp)
            catastro_needs_floor_door = bool(cat_res.needs_floor_door)
            catastro_needs_address_clarification = bool(cat_res.needs_address_clarification)
            catastro_clarification_hint = cat_res.clarification_hint
            if cat_res.success and cat_res.source_mode != "cached":
                if self.document_agent.name not in invoked:
                    invoked.append(self.document_agent.name)
                parts.append(f"- **Enriquecimiento Catastro (Etapa B):** {cat_res.summary}")
            elif cat_res.needs_floor_door or cat_res.needs_address_clarification:
                if self.document_agent.name not in invoked:
                    invoked.append(self.document_agent.name)
                parts.append(f"- **Catastro (Etapa B):** {cat_res.summary}")

        # 3. Clasificación y motor normativo (JurisdictionPolicyAgent)
        is_exempt_terminal = False
        if "JurisdictionPolicyAgent" in target_set:
            invoked.append(self.jurisdiction_agent.name)
            jur = self.jurisdiction_agent.run(exp, user_message=user_message)
            parts.append(f"- **Normativa y clasificación:** {jur.summary}")
            if not jur.obligatorio and exp.estado == EstadoExpediente.NO_SUJETO_EXENTO:
                is_exempt_terminal = True
            elif jur.alertas_municipales:
                parts.append(
                    "- **Alertas territoriales:** "
                    + "; ".join(jur.alertas_municipales[:3])
                )

        # Si el expediente es NO_SUJETO_EXENTO (Art. 3.2 RD 390/2021), finalizamos sin ejecutar auditoría ni cálculo
        if is_exempt_terminal:
            self._sync_state_machine(exp)
            exp.pending_field_requests = []
            reply = (
                f"**Expediente finalizado — {EstadoExpediente.NO_SUJETO_EXENTO.value}**\n\n"
                f"{exp.inmueble.exencion_rd390_motivo}\n\n"
                f"**Resolución:** {exp.next_action}"
            )
            exp.mensajes.append(
                ChatMessage(
                    role="assistant",
                    content=reply,
                    quick_actions=[],
                    agents_invoked=invoked,
                )
            )
            self.store.save(exp)
            final_ctx = build_case_context(exp, trigger_event="chat_turn")
            
            # Emitir evento de turno con telemetría acumulada
            wall_time_ms = (time.perf_counter() - t0_wall) * 1000
            self._emit_turn_event(
                expediente_id=exp.id,
                user_message=user_message,
                n_uploads=len(uploads),
                agents_invoked=invoked,
                wall_time_ms=wall_time_ms,
            )
            
            return OrchestratorTurnOutput(
                expediente_id=exp.id,
                estado_actual=exp.estado,
                reply_markdown=reply,
                next_action=exp.next_action,
                quick_actions=[],
                agents_invoked=invoked,
                intent=routing.intent.value,
                intent_rationale=routing.rationale,
                case_context=final_ctx.model_dump(),
            )

        # 4. Auditoría de coherencia y validación cruzada (Etapa C: ConsistencyAuditorAgent)
        if "ConsistencyAuditorAgent" in target_set:
            invoked.append(self.auditor_agent.name)
            audit = self.auditor_agent.run(exp)
            parts.append(f"- **Auditoría de coherencia:** {audit.summary}")

        # 5. Borrador técnico (TechnicalCalcAgent)
        if "TechnicalCalcAgent" in target_set and exp.familia != FamiliaEdificacion.NO_CLASIFICADA:
            invoked.append(self.technical_agent.name)
            tech = self.technical_agent.run(exp)
            parts.append(f"- **Borrador técnico:** {tech.summary}")

        # 6. Evaluación de casuística y guardarraíl de registro (FilingCasuistryAgent)
        if "FilingCasuistryAgent" in target_set:
            invoked.append(self.filing_agent.name)
            filing = self.filing_agent.evaluate(exp)
            parts.append(f"- **Estado de tramitación ({exp.paquete_registro.connector_id}):** {filing.summary}")

        # 6b. Propuesta de trámite con pago si el usuario lo solicitó explícitamente (sin publicar aparte en chat)
        payment_proposed_msg: Optional[ChatMessage] = None
        if "PaymentProcedureService" in target_set and routing.needs_payment_proposal:
            from core.swarm.payment_procedure import PaymentProcedureService

            invoked.append("PaymentProcedureService")
            svc = PaymentProcedureService()
            pay_code = routing.payment_code or "TASA_ICAEN"
            tramite, payment_proposed_msg = svc.propose_payment(
                exp,
                codigo=pay_code,
                append_to_chat=False,
            )
            parts.append(
                f"- **Gestión de pago ({pay_code}):** modo `{tramite.modo_gestion.value}`, "
                f"importe **{tramite.importe_eur:.2f} €**, estado `{tramite.estado.value}`."
            )

        # 7. Actualizar máquina de estados (Etapa D), Knowledge Graph y cola interactiva de datos faltantes
        self._sync_state_machine(exp)
        self.store.kg.evaluate_expediente_knowledge_graph(exp)

        approval_messages: list[ChatMessage] = []
        if routing.full_pipeline or routing.intent == UserIntent.STATUS_AND_NEXT_STEPS:
            bundle_for_slots = self.policy_loader.resolve(
                ccaa=exp.inmueble.ccaa,
                municipio=exp.inmueble.municipio,
                familia=exp.familia,
                anio_construccion=exp.inmueble.anio_construccion,
            )
            pending_reqs, approval_messages = self.data_resolver.compute_pending_field_requests(
                exp,
                mandatory_fields=bundle_for_slots.mandatory_fields,
                catastro_needs_floor_door=catastro_needs_floor_door,
                catastro_needs_address_clarification=catastro_needs_address_clarification,
                tipo_certificado=exp.tipo_certificado,
                medium_confidence_proposals=medium_proposals,
            )
            if pending_reqs and exp.estado == EstadoExpediente.RECOPILACION_DOCUMENTAL and not exp.hallazgos_criticos_abiertos:
                if pending_reqs[0].awaiting_approval:
                    exp.next_action = (
                        f"Revisar y confirmar en el chat los datos identificados en tus documentos "
                        f"({len([r for r in pending_reqs if r.awaiting_approval])} pendiente(s) de aprobación)."
                    )
                else:
                    exp.next_action = (
                        format_missing_data_suggestion(pending_reqs, max_items=3)
                        or pending_reqs[0].label
                    )

        interactive_lines: list[str] = []
        if routing.full_pipeline:
            interactive_lines = self.data_resolver.format_interactive_summary(
                exp,
                newly_saved=newly_saved_slots,
                approved_proposals=approved_proposals,
                rejected_proposals=rejected_proposals,
                max_suggestions=3,
            )

        # 8. Refrescar contexto final del expediente y redactar UNA ÚNICA respuesta consolidada del orquestador
        final_context = build_case_context(exp, trigger_event="chat_turn")
        if payment_proposed_msg is not None:
            deterministic_reply = payment_proposed_msg.content
        elif routing.full_pipeline:
            op_lines: list[str] = []
            # Canal único del orquestador: sin duplicar peticiones en paralelo ni informar de actividad interna.
            # Prioridad estricta (1 único bloque accionable por turno):
            #   1) Bloqueos críticos abiertos
            #   2) Discordancias que requieren confirmación explícita
            #   3) Datos sugeridos para avanzar (máx. 2-3) o candidatos documentales por confirmar
            #   4) Siguiente paso operativo si ya no faltan datos
            if exp.hallazgos_criticos_abiertos:
                crit_titles = "; ".join(h.title for h in exp.hallazgos_criticos_abiertos[:2])
                op_lines.append(f"**Atención:** {crit_titles}.")
            elif exp.pending_substitutions:
                # NUEVO: Mostrar propuestas de sustitución (duplicidades usuario vs. oficial)
                from core.swarm.data_resolver import format_substitution_proposals_suggestion
                result = format_substitution_proposals_suggestion(exp.pending_substitutions, max_items=1)
                if result:
                    sub_text, _ = result
                    op_lines.append(sub_text)
            elif exp.campos_requieren_confirmacion:
                confirm_items = exp.campos_requieren_confirmacion[:2]
                if len(confirm_items) == 1:
                    op_lines.append(f"**Requiere tu confirmación:** {confirm_items[0]['question']}")
                else:
                    q_lines = "\n".join(f"- {c['question']}" for c in confirm_items)
                    op_lines.append(f"**Requiere tu confirmación:**\n{q_lines}")
            elif catastro_needs_address_clarification and catastro_clarification_hint:
                op_lines.append(catastro_clarification_hint)
            elif interactive_lines:
                op_lines.extend(interactive_lines)
                # Añadir aviso de expectativas sobre pago y certificado cuando se pida fecha de visita
                pending_inspection = any(r.field_name in ("inspection_date", "inspection_time") for r in exp.pending_field_requests)
                if pending_inspection and exp.estado == EstadoExpediente.RECOPILACION_DOCUMENTAL:
                    op_lines.append(
                        "\n**Importante:** El pago de la tasa (12,90 €) y la emisión del certificado energético quedan pendientes "
                        "hasta confirmar y realizar la visita presencial (dentro de 90 días según RD 390/2021)."
                    )
            else:
                suggestion = self._build_operational_suggestion(exp, final_context)
                op_lines.append(suggestion or exp.next_action)
            deterministic_reply = "\n".join(op_lines)
        else:
            deterministic_reply = self._build_focused_intent_reply(
                exp,
                final_context,
                routing,
                parts,
                user_message=user_message,
            )

        reply = deterministic_reply
        complex_turn = bool(exp.hallazgos_criticos_abiertos) or len(uploads) > 1
        orch_llm_called = False
        if self.llm.enabled and payment_proposed_msg is None:
            llm_reply = self.llm.generate_text(
                system_prompt=(
                    "Eres el ÚNICO agente conversacional (orquestador) de Cert_Energetico_IA para gestionar expedientes "
                    "y completar trámites de Certificados de Eficiencia Energética en España (Cataluña / ICAEN y Barcelona). "
                    "Tienes visión completa del mapa end-to-end de fases del proyecto (F1 a F5), de la intención del usuario "
                    "y de todos los datos conocidos y pendientes de esta conversación, pero NO vuelques el estado técnico en bruto.\n"
                    "Reglas estrictas de comunicación inteligente:\n"
                    "1) Eres la única voz frente al usuario: consolida todo en un único mensaje coherente, natural y proactivo.\n"
                    "2) NUNCA vuelvas a pedir información que YA figura en 'Datos conocidos del inmueble', en 'Ubicación', "
                    "en 'Tipo / Clasificación' o que el usuario ya haya indicado en mensajes anteriores (dirección, portal, "
                    "escalera, planta/puerta, código postal, superficie o motivo).\n"
                    "3) CONFIRMA EN POSITIVO y ANTICIPA: cuando el sistema haya resuelto o inferido datos cerrados "
                    "(por ejemplo, RC catastral, año de construcción, tipología de vivienda o fase completada), confírmalos "
                    "brevemente en una frase y guía directamente hacia el siguiente dato crítico de la fase actual.\n"
                    "4) Si ya se dispone de la referencia catastral NO la pidas. Si Catastro encontró varias fincas candidatas "
                    "en el resumen operativo, muestra esas opciones concretas para que el usuario elija con un número.\n"
                    "5) NO informes de pasos internos (BD, agentes, trazas técnicas) ni lances listas de preguntas.\n"
                    "6) Responde de forma concisa y resolutiva (2-3 frases): responde cualquier duda o consulta, confirma "
                    "lo avanzado y solicita como máximo 1 o 2 datos realmente pendientes para cerrar la fase actual.\n"
                    "7) No inventes datos que no estén en el contexto."
                ),
                user_prompt=(
                    f"CONTEXTO DEL EXPEDIENTE ACTIVO:\n{final_context.to_prompt_text()}\n\n"
                    f"INTENCIÓN INTERPRETADA: {routing.intent.value} ({routing.rationale})\n"
                    f"AGENTES ACTIVADOS: {', '.join(invoked)}\n"
                    f"MENSAJE DEL USUARIO: {user_message}\n\n"
                    f"RESUMEN OPERATIVO:\n{deterministic_reply}"
                ),
                agent_name=self.name,
                complex_context=complex_turn,
                max_output_tokens=380,
            )
            orch_llm_called = llm_reply is not None
            if llm_reply:
                reply = llm_reply

        self.record_trace(
            exp,
            action="synthesize_turn",
            summary=f"Turno orquestado ({'complejo' if complex_turn else 'rutinario'}, intención={routing.intent.value}). Estado: {exp.estado.value}.",
            details={
                "complex_context": complex_turn,
                "agents_invoked": invoked,
                "intent": routing.intent.value,
                "full_pipeline": routing.full_pipeline,
                "approval_candidates_count": len(approval_messages),
            },
            llm_called=orch_llm_called,
            complex_context=complex_turn,
        )

        quick_actions = (
            list(payment_proposed_msg.quick_actions)
            if payment_proposed_msg is not None and payment_proposed_msg.quick_actions
            else self._build_quick_actions(exp)
        )
        # Canal único de chat: el orquestador publica SIEMPRE exactamente UN mensaje por turno
        exp.mensajes.append(
            ChatMessage(
                role="assistant",
                content=reply,
                quick_actions=quick_actions,
                agents_invoked=invoked,
            )
        )
        if approval_messages:
            self.record_trace(
                exp,
                action="request_user_approval_for_case_doc_fields",
                summary=f"Consolidados {len(approval_messages)} candidato(s) documentales del expediente en el mensaje único del orquestador.",
            )
        # Regeneración automática e incremental del Informe Técnico (.docx) codificado en el expediente
        try:
            from core.reports.docx_generator import sync_informe_tecnico_docx

            sync_informe_tecnico_docx(exp, store=self.store)
        except Exception:
            pass
        self.store.save(exp)

        # Emitir evento de turno con telemetría acumulada
        wall_time_ms = (time.perf_counter() - t0_wall) * 1000
        self._emit_turn_event(
            expediente_id=exp.id,
            user_message=user_message,
            n_uploads=len(uploads),
            agents_invoked=invoked,
            wall_time_ms=wall_time_ms,
        )

        return OrchestratorTurnOutput(
            expediente_id=exp.id,
            estado_actual=exp.estado,
            reply_markdown=reply,
            next_action=exp.next_action,
            quick_actions=quick_actions,
            agents_invoked=invoked,
            intent=routing.intent.value,
            intent_rationale=routing.rationale,
            case_context=final_context.model_dump(),
        )

    # --- Frontera MCP Jano.IA (Fase 4 pendiente) y recepción Fase 5 ---

    def prepare_mcp_filing_bundle(self, expediente_id: str) -> McpFilingBundle:
        """Prepara el contrato McpFilingBundle para el servidor MCP de Jano.IA sin ejecutar envío."""
        exp = self.store.get(expediente_id)
        if not exp:
            raise KeyError(expediente_id)
        bundle = self.filing_agent.prepare_mcp_handoff(exp)
        self.store.save(exp)
        return bundle

    def receive_mcp_phase5_deliverables(
        self,
        expediente_id: str,
        *,
        submission_reference: str,
        label_code: str,
        issued_date: Optional[str] = None,
    ) -> Expediente:
        """Fase 5: incorpora al expediente la etiqueta oficial y justificante tras el envío MCP."""
        exp = self.store.get(expediente_id)
        if not exp:
            raise KeyError(expediente_id)
        result = self.filing_agent.receive_mcp_phase5_result(
            exp,
            submission_reference=submission_reference,
            label_code=label_code,
            issued_date=issued_date,
        )
        self._sync_state_machine(exp)
        exp.mensajes.append(
            ChatMessage(
                role="system",
                content=(
                    f"**Registro completado (Fase 5 MCP):** Ref. `{submission_reference}` · "
                    f"Etiqueta `{label_code}` · Vigencia hasta **{result['fecha_caducidad_cee']}**."
                ),
                agents_invoked=[self.filing_agent.name],
            )
        )
        return self.store.save(exp)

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
        self.store.kg.evaluate_expediente_knowledge_graph(exp)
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
        technician_nif: Optional[str] = None,
        technician_qualification: Optional[str] = None,
        technician_college: Optional[str] = None,
        inspection_time: Optional[str] = None,
    ) -> Expediente:
        exp = self.store.get(expediente_id)
        if not exp:
            raise KeyError(expediente_id)
        exp.borrador_tecnico.technician_validated = True
        exp.borrador_tecnico.technician_name = technician_name
        exp.borrador_tecnico.technician_collegiate_no = collegiate_no
        exp.borrador_tecnico.inspection_date = inspection_date
        exp.borrador_tecnico.technician_notes = notes
        if technician_nif:
            exp.borrador_tecnico.technician_nif = technician_nif
        if technician_qualification:
            exp.borrador_tecnico.technician_qualification = technician_qualification
        if technician_college:
            exp.borrador_tecnico.technician_college = technician_college
        if inspection_time:
            exp.borrador_tecnico.inspection_time = inspection_time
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
        self.store.kg.evaluate_expediente_knowledge_graph(exp)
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

    def hitl_sign_acta_visita(
        self,
        expediente_id: str,
        filename: Optional[str] = None,
        file_bytes: Optional[bytes] = None,
        mime_type: str = "application/pdf",
        signed_by: Optional[str] = None,
    ) -> Expediente:
        """Acredita la firma del Acta de Visita Presencial (art. 6.5 RD 390/2021), archivando el documento si se sube."""
        import hashlib
        from core.models.expediente import Documento, EstadoValidacionDoc, TipoDocumento

        exp = self.store.get(expediente_id)
        if not exp:
            raise KeyError(expediente_id)

        attachments: list[str] = []
        sha256_hex: Optional[str] = None
        if filename and file_bytes is not None:
            saved_path = self.store.save_upload(expediente_id, filename, file_bytes)
            sha256_hex = hashlib.sha256(file_bytes).hexdigest()
            doc = Documento(
                filename=filename,
                doc_type=TipoDocumento.ACTA_VISITA,
                mime_type=mime_type,
                file_path=str(saved_path),
                size_bytes=len(file_bytes),
                sha256=sha256_hex,
                validation_status=EstadoValidacionDoc.VALIDO,
                confidence=1.0,
                summary=f"Acta de visita presencial firmada — SHA-256: {sha256_hex[:12]}…",
            )
            exp.documentos.append(doc)
            exp.paquete_registro.acta_visita_doc_id = doc.id
            attachments.append(filename)

        exp.paquete_registro.acta_visita_firmada = True
        signer_label = signed_by or exp.inmueble.titular_nombre or "Propietario / Representante"
        self.record_trace(
            exp,
            action="hitl_acta_visita_signed",
            summary=f"Acta de visita presencial firmada por {signer_label} y técnico competente (art. 6.5 RD 390/2021).",
            details={"filename": filename, "sha256": sha256_hex, "signed_by": signer_label},
        )
        self.filing_agent.evaluate(exp)
        self._sync_state_machine(exp)
        self.store.kg.evaluate_expediente_knowledge_graph(exp)
        exp.mensajes.append(
            ChatMessage(
                role="system",
                content=(
                    f"**Acta de Visita Presencial firmada acreditada** ({signer_label}"
                    + (f" · archivo `{filename}`" if filename else "")
                    + f"). Estado actual: **{exp.estado.value}**."
                ),
                attachments=attachments,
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
        self.store.kg.evaluate_expediente_knowledge_graph(exp)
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
        self.store.kg.evaluate_expediente_knowledge_graph(exp)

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
        self.store.kg.evaluate_expediente_knowledge_graph(exp)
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
        self.store.kg.evaluate_expediente_knowledge_graph(exp)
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

    def propose_payment_procedure(
        self, expediente_id: str, codigo: str = "TASA_ICAEN"
    ) -> Expediente:
        """Propone un trámite con pago al usuario vía chat (o lo marca exento si importe=0€)."""
        from core.swarm.payment_procedure import PaymentProcedureService

        exp = self.store.get(expediente_id)
        if not exp:
            raise KeyError(expediente_id)
        self.filing_agent.evaluate(exp)
        svc = PaymentProcedureService()
        tramite, _ = svc.propose_payment(exp, codigo=codigo)
        self.record_trace(
            exp,
            action="propose_payment_procedure",
            summary=f"Trámite {codigo}: modo={tramite.modo_gestion.value}, importe={tramite.importe_eur:.2f} €, estado={tramite.estado.value}.",
            details={"tramite_id": tramite.id, "codigo": codigo, "importe_eur": tramite.importe_eur},
        )
        self.filing_agent.evaluate(exp)
        self._sync_state_machine(exp)
        return self.store.save(exp)

    def confirm_payment_with_receipt(
        self,
        expediente_id: str,
        tramite_id: str,
        filename: str,
        file_bytes: bytes,
    ) -> tuple[bool, Expediente]:
        """Valida el comprobante de pago subido por el usuario y actualiza el expediente."""
        from core.swarm.payment_procedure import PaymentProcedureService

        exp = self.store.get(expediente_id)
        if not exp:
            raise KeyError(expediente_id)
        saved_path = self.store.save_upload(expediente_id, filename, file_bytes)
        svc = PaymentProcedureService()
        ok, tramite, _ = svc.submit_payment_receipt(
            exp, tramite_id=tramite_id, filename=filename, file_bytes=file_bytes, saved_path=saved_path
        )
        self.record_trace(
            exp,
            action="confirm_payment_receipt",
            summary=f"Comprobante {filename} para {tramite.codigo}: {'VALIDADO' if ok else 'RECHAZADO'} (NRC={tramite.referencia_pago_nrc}).",
            details={"tramite_id": tramite.id, "ok": ok, "sha256": tramite.comprobante_sha256},
        )
        self.filing_agent.evaluate(exp)
        self._sync_state_machine(exp)
        return ok, self.store.save(exp)


# ============================================================================
# Paso 2: Punto centralizado de enrutamiento de hechos canónicos (Paso 2 del plan)
# ============================================================================

    def _commit_canonical_facts(
        self,
        expediente: Expediente,
        facts: list[tuple[str, Any, str]],
        source: str,
        confidence: float = 0.85,
        validated: bool = False,
        force_override: bool = False,
    ) -> list[dict[str, Any]]:
        """Enruta múltiples hechos validados hacia el bus canónico con provenance.
    
        Este método es el PUNTO ÚNICO DE ENTRADA para cualquier dato que venga del chat,
        herramientas, formularios, HITL, etc. Centraliza:
        - Normalización de valores (ej. fechas relativas, NIFs, altura)
        - Escritura con `set_by_path` respetando precedencia
        - Registro de conflictos para auditoría
    
        Args:
            expediente: el expediente canónico.
            facts: lista de (source_path, valor, contexto). Ej.
                [("inmueble.altura_libre_m", 2.75, "De chat"), ...]
            source: origen global (ej. "chat", "hitl", "technician_form", etc.).
            confidence: confianza global (0.0-1.0).
            validated: si True, el técnico validó estos datos explícitamente.
            force_override: si True, sobrescribe incluso si hay conflicto de precedencia.
    
        Returns:
            Lista de conflictos (diccionarios), vacía si todo OK.
        """
        from core.reports.library import set_by_path
    
        conflicts = []
        for source_path, value, context in facts:
            # Paso 7: Normalizar valores según tipo de campo
            field_name = source_path.split('.')[-1]
            normalized_value = DataNormalizer.normalize_field(field_name, value)
            
            # Escribir mediante el bus canónico
            success, conflict = set_by_path(
                expediente,
                source_path,
                normalized_value,
                source=source,
                confidence=confidence,
                validated=validated,
                force_override=force_override,
            )
        
            if not success and conflict:
                conflicts.append(conflict)
    
        return conflicts


# ============================================================================
# Paso 2b: Consolidadores de datos (post-commit derivados)
# ============================================================================

def _consolidate_escalera_piso_puerta_from_direccion_componentes(expediente: Expediente, source_label: str = "consolidacion:direccion_componentes") -> None:
    """
    Si direccion_componentes tiene escalera/planta/puerta pero escalera_piso_puerta está vacío,
    compone el string normalizado y lo guarda.
    
    Ejemplo: {escalera:'IZQ', planta:'05', puerta:'02'} → 'Esc. IZQ., 5º 2ª'
    """
    inm = expediente.inmueble
    
    # Si escalera_piso_puerta ya tiene valor, no sobrescribir
    if inm.escalera_piso_puerta:
        return
    
    # Extraer componentes
    dc = inm.direccion_componentes or {}
    escalera = str(dc.get("escalera") or "").strip() if dc.get("escalera") else None
    planta = str(dc.get("planta") or "").strip() if dc.get("planta") else None
    puerta = str(dc.get("puerta") or "").strip() if dc.get("puerta") else None
    
    if not (escalera or planta or puerta):
        return
    
    # Componer el string normalizado (similar al formato en el test)
    parts = []
    if escalera:
        # Normalizar escalera: IZQ -> IZQ, DER -> DER, A -> A, etc.
        esc_norm = escalera.upper()
        # Agregar punto si es una abreviatura común
        if esc_norm in ("IZQ", "DER", "IZQDA", "DRCHA", "IZQUIERDA", "DERECHA"):
            esc_norm = esc_norm[:3].upper() + "."  # IZQ. o DER.
        parts.append(f"Esc. {esc_norm}")
    if planta:
        # Convertir planta a formato legible (ej. '05' → '5º', 'BJ' → 'Bajo')
        planta_norm = planta.upper()
        if planta_norm == "BJ":
            parts.append("Bajo")
        elif planta_norm == "AT":
            parts.append("Ático")
        else:
            # Limpiar ceros a la izquierda y agregar símbolo ordinal
            try:
                p_int = int(planta_norm)
                parts.append(f"{p_int}º")
            except ValueError:
                parts.append(f"{planta_norm}º")
    
    if puerta:
        # Convertir puerta a formato legible (ej. '02' → '2ª')
        puerta_norm = puerta.upper()
        try:
            # Si es número, convertir a string sin ceros a izq + ª
            if puerta_norm.isdigit():
                p_int = int(puerta_norm)
                parts.append(f"{p_int}ª")
            else:
                # Si es letra, dejar tal cual + ª
                parts.append(f"{puerta_norm}ª")
        except (ValueError, AttributeError):
            parts.append(f"{puerta_norm}ª")
    
    composed = ", ".join([parts[0]]) + (", " + " ".join(parts[1:]) if len(parts) > 1 else "")
    
    if composed:
        inm.set_field_with_provenance(
            field_name="escalera_piso_puerta",
            value=composed,
            source=source_label,
            confidence=0.90,
        )


# ============================================================================
# Paso 3: Mapa de traducción de campos a source_paths (chat -> bus canónico)
# ============================================================================

# Diccionario de mapeo: field_name → source_path
# Estos son los campos que el chat puede extraer y deben redirigirse al bus
CHAT_FIELD_TO_SOURCE_PATH = {
    # Inmueble (bloque 1-4: administrativo, geometría, envolvente, instalaciones)
    "direccion": "inmueble.direccion",
    "direccion_componentes": "inmueble.direccion_componentes",
    "referencia_catastral": "inmueble.referencia_catastral",
    "escalera_piso_puerta": "inmueble.escalera_piso_puerta",
    "titular_nombre": "inmueble.titular_nombre",
    "titular_nif": "inmueble.titular_nif",
    "titular_telefono": "inmueble.titular_telefono",
    "titular_email": "inmueble.titular_email",
    "superficie_util_m2": "inmueble.superficie_util_m2",
    "superficie_construida_m2": "inmueble.superficie_construida_m2",
    "altura_libre_m": "inmueble.altura_libre_m",
    "anio_construccion": "inmueble.anio_construccion",
    "orientacion": "inmueble.orientacion",
    "sistema_constructivo": "inmueble.sistema_constructivo",
    "tipo_ventanas": "inmueble.tipo_ventanas",
    "tipo_vidrio": "inmueble.tipo_vidrio",
    "protecciones_solares": "inmueble.protecciones_solares",
    "sistema_acs": "inmueble.sistema_acs",
    "sistema_calefaccion": "inmueble.sistema_calefaccion",
    "sistema_refrigeracion": "inmueble.sistema_refrigeracion",
    # Borrador técnico (visita/inspección)
    "inspection_date": "borrador_tecnico.inspection_date",
    "visit_data_complete": "borrador_tecnico.visit_data_complete",
    # Paquete de registro (tasa/pago)
    "fee_amount_eur": "paquete_registro.fee_amount_eur",
}


# ============================================================================
# Paso 7: Normalizadores de datos para Paso 2a (_commit_canonical_facts)
# ============================================================================

class DataNormalizer:
    """Normaliza valores de entrada según el tipo de campo (altura, NIF, fechas, etc)."""
    
    @staticmethod
    def normalize_altura(value: Any) -> Optional[float]:
        """Convierte '2,75m' o '2,75m²' a 2.75 (float).
        
        Guard: NO confundir m² (superficie) con m (altura lineal).
        Si el valor viene con 'm²', ignorar el 'm' y parsear como altura.
        """
        if value is None:
            return None
        s = str(value).strip().lower()
        # Remover 'm²' o 'm' del final
        s = s.rstrip('m²').rstrip('m').rstrip()
        # Remover espacios en blanco
        s = s.replace(' ', '')
        # Cambiar ',' decimal a '.'
        s = s.replace(',', '.')
        try:
            return float(s)
        except ValueError:
            return None
    
    @staticmethod
    def normalize_nif(value: Any) -> Optional[str]:
        """Normaliza NIF: '12.345.678-A' -> '12345678A'."""
        if value is None:
            return None
        s = str(value).strip().upper()
        # Remover espacios, puntos, guiones
        s = s.replace(' ', '').replace('.', '').replace('-', '')
        # Validar formato: 8 dígitos + 1 letra
        import re
        if re.match(r'^[0-9]{8}[A-Z]$', s):
            return s
        return None
    
    @staticmethod
    def normalize_fecha_relativa(value: Any) -> Optional[str]:
        """Convierte 'hoy' -> date.today().isoformat(), 'mañana' -> tomorrow, etc."""
        from datetime import date, timedelta
        if value is None:
            return None
        s = str(value).strip().lower()
        if s in ('hoy', 'today', 'today()', "d'avui"):
            return date.today().isoformat()
        if s in ('mañana', 'tomorrow', 'tomorrow()', "demaña"):
            return (date.today() + timedelta(days=1)).isoformat()
        if s in ('ayer', 'yesterday', 'yesterday()', 'ahir'):
            return (date.today() - timedelta(days=1)).isoformat()
        # Si ya es una fecha ISO (ej. '2026-12-09'), retornarla
        try:
            if 'T' in s:
                return s[:10]  # Remover hora si la hay
            if re.match(r'^\d{4}-\d{2}-\d{2}$', s):
                return s
        except:
            pass
        return value  # Retornar original si no es reconocible
    
    @staticmethod
    def normalize_field(field_name: str, value: Any) -> Any:
        """Dispatch a normalizador según nombre de campo."""
        import re
        
        if 'altura' in field_name.lower():
            return DataNormalizer.normalize_altura(value)
        if 'nif' in field_name.lower():
            return DataNormalizer.normalize_nif(value)
        if 'date' in field_name.lower() or 'fecha' in field_name.lower():
            return DataNormalizer.normalize_fecha_relativa(value)
        
        return value  # Sin normalización para otros campos

