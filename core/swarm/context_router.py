"""Constructor de contexto estructurado del expediente e intérprete de intención para el enjambre.

Objetivo:
  Cada vez que el usuario selecciona o crea un expediente y escribe en el chat, el orquestador
  construye un resumen estructurado del expediente activo (tipo, familia, tipología, datos
  conocidos y faltantes, documentos, fase del trámite, bloqueos, tasas y progreso) y lo combina
  con el prompt del usuario para interpretar su intención y activar únicamente los agentes
  necesarios para ayudarle a gestionar y finalizar el trámite con éxito.
"""

from __future__ import annotations

import json
import re
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field

from core.llm.gemini_client import GeminiClient
from core.models.expediente import (
    EstadoExpediente,
    EstadoFase,
    Expediente,
    FamiliaEdificacion,
    TipologiaEdificatoria,
)
from core.domain.certificate_catalog import CertificateCatalogLoader
class UserIntent(str, Enum):
    """Intenciones interpretadas a partir del contexto del expediente + prompt del usuario."""

    CASE_INTAKE_AND_UPDATE = "alta_o_datos_expediente"
    DOCUMENT_UPLOAD = "subida_documental"
    APPROVAL_OR_SLOT_ANSWER = "aprobacion_o_respuesta_datos"
    STATUS_AND_NEXT_STEPS = "consulta_estado_y_pasos"
    NORMATIVE_INQUIRY = "consulta_normativa"
    AUDIT_AND_CONSISTENCY = "auditoria_coherencia"
    TECHNICAL_CALC_AND_MEASURES = "calculo_tecnico_mejoras"
    FILING_AND_REGISTRATION = "tramitacion_registro"
    PAYMENT_AND_FEES = "gestion_tasas_pagos"
    SUBSANACION_HELP = "subsanacion_incidencia"
    CORRECTION = "correccion_dato"
    OUT_OF_SCOPE = "fuera_de_alcance"


class CaseContextSummary(BaseModel):
    """Snapshot estructurado y autocontenido del expediente activo para inyectar a los agentes."""

    expediente_id: str
    titulo: str
    persona_rol: str
    trigger_event: str = Field(
        default="chat_turn",
        description="created | selected | chat_turn",
    )
    is_new_case: bool = False
    familia_code: str
    familia_label: str
    tipologia_code: str
    tipologia_label: str
    tipo_certificado: Optional[str] = Field(
        default=None,
        description="Tipo de certificado por ciclo de vida (ej. CEE_EXISTENTE) desde el catálogo central",
    )

    disparador: Optional[str] = None
    estado: str
    progreso_pct: int
    fase_actual: dict[str, Any] = Field(default_factory=dict)
    fases_resumen: list[dict[str, Any]] = Field(default_factory=list)
    ubicacion: dict[str, Any] = Field(default_factory=dict)
    datos_inmueble_conocidos: dict[str, Any] = Field(default_factory=dict)
    datos_faltantes: list[dict[str, Any]] = Field(default_factory=list)
    documentos_resumen: list[dict[str, Any]] = Field(default_factory=list)
    hallazgos_criticos: list[dict[str, Any]] = Field(default_factory=list)
    hallazgos_advertencias_count: int = 0
    borrador_tecnico: dict[str, Any] = Field(default_factory=dict)
    paquete_registro: dict[str, Any] = Field(default_factory=dict)
    tramites_pago: list[dict[str, Any]] = Field(default_factory=list)
    bloqueos_secuenciales_activos: list[dict[str, Any]] = Field(default_factory=list)
    alertas_municipales: list[str] = Field(default_factory=list)
    next_action: str = ""
    historial_reciente: list[dict[str, str]] = Field(default_factory=list)

    def to_prompt_text(self) -> str:
        """Renderiza un resumen compacto y estructurado listo para prompts de agentes/LLM."""
        fase = self.fase_actual
        fase_str = (
            f"{fase.get('title', 'Sin fase')} ({fase.get('status', 'pendiente')})"
            if fase
            else "Sin fase activa"
        )
        known_items = [f"{k}={v}" for k, v in self.datos_inmueble_conocidos.items()]
        known_str = ", ".join(known_items) if known_items else "Ninguno aún"

        missing_items = [
            f"{m['label']}" + (f" [propuesta doc: {m['proposed_value']}]" if m.get("awaiting_approval") else "")
            for m in self.datos_faltantes[:6]
        ]
        missing_str = ", ".join(missing_items) if missing_items else "Ninguno"

        docs_str = (
            ", ".join(f"{d['filename']} ({d['doc_type']}, {d['validation_status']})" for d in self.documentos_resumen[:8])
            if self.documentos_resumen
            else "Sin documentos adjuntos"
        )

        crit_str = (
            "; ".join(f"{h['id']}: {h['title']}" for h in self.hallazgos_criticos)
            if self.hallazgos_criticos
            else "Ninguno"
        )

        pkg = self.paquete_registro
        blockers_str = "; ".join(pkg.get("blocking_reasons", [])[:4]) if pkg.get("blocking_reasons") else "Ninguno"

        fases_pipeline = " -> ".join(
            f"{f.get('code', '?')}:{f.get('title', '?')} [{f.get('status', '?')}]"
            for f in self.fases_resumen
        ) if self.fases_resumen else "Sin fases"

        lines = [
            f"EXPEDIENTE ACTIVO: {self.expediente_id} — {self.titulo} (evento: {self.trigger_event}, rol: {self.persona_rol})",
            f"- Tipo / Clasificación: {self.familia_label} | Tipología: {self.tipologia_label}"
            + (f" | Certificado: {self.tipo_certificado}" if self.tipo_certificado else "")
            + (f" | Disparador: {self.disparador}" if self.disparador else ""),
            f"- Estado global: {self.estado} ({self.progreso_pct}%) | Fase actual: {fase_str}",
            f"- Mapa end-to-end de fases: {fases_pipeline}",
            f"- Ubicación: {self.ubicacion.get('municipio', '?')} ({self.ubicacion.get('ccaa', '?')})"
            + (f", CP: {self.datos_inmueble_conocidos['codigo_postal']}" if self.datos_inmueble_conocidos.get("codigo_postal") else "")
            + (f", dir: {self.ubicacion['direccion']}" if self.ubicacion.get("direccion") else "")
            + (f", unidad: {self.datos_inmueble_conocidos['escalera_piso_puerta']}" if self.datos_inmueble_conocidos.get("escalera_piso_puerta") else "")
            + (f", RC: {self.ubicacion['referencia_catastral']}" if self.ubicacion.get("referencia_catastral") else ""),
            f"- Datos conocidos del inmueble: {known_str}",
            f"- Datos faltantes / pendientes: {missing_str}",
            f"- Documentos ({len(self.documentos_resumen)}): {docs_str}",
            f"- Hallazgos críticos abiertos: {crit_str} (advertencias: {self.hallazgos_advertencias_count})",
            f"- Borrador técnico: calificación estimada={self.borrador_tecnico.get('estimated_rating') or 'pendiente'}, "
            f"listo_simulación={self.borrador_tecnico.get('ready_for_simulation')}, "
            f"validado_técnico={self.borrador_tecnico.get('technician_validated')}",
            f"- Registro ({pkg.get('connector_id', 'es-ct-icaen')}): listo={pkg.get('ready_to_file')}, "
            f"tasa={pkg.get('fee_amount_eur', 0.0):.2f}€ ({pkg.get('fee_status')}), "
            f"firma={pkg.get('technician_signed')}, acta_visita={pkg.get('acta_visita_firmada')}, "
            f"bloqueos={blockers_str}",
            f"- Siguiente acción recomendada: {self.next_action}",
        ]
        if self.alertas_municipales:
            lines.append(f"- Alertas territoriales: {'; '.join(self.alertas_municipales[:3])}")
        if self.historial_reciente:
            hist_lines = "\n".join(
                f"  - {m['role']}: {m['content']}" for m in self.historial_reciente
            )
            lines.append(f"- Historial completo de esta conversación ({self.expediente_id}):\n{hist_lines}")
        return "\n".join(lines)


class IntentRoutingDecision(BaseModel):
    """Decisión de enrutamiento de intención y agentes a activar en este turno."""

    intent: UserIntent
    confidence: float = Field(default=0.85, ge=0.0, le=1.0)
    rationale: str = ""
    target_agents: list[str] = Field(default_factory=list)
    full_pipeline: bool = False
    needs_payment_proposal: bool = False
    payment_code: Optional[str] = None
    focus_topic: Optional[str] = None
    llm_used: bool = False


def resolve_certificate_type(expediente: Expediente) -> Optional[str]:
    """Resuelve el tipo de certificado (CEE_EXISTENTE, etc.) desde el catálogo central.
    
    Reglas:
    1. Si ya está marcado en el expediente, devolverlo.
    2. Si no, derivar basándose en familia + disparador + motivo_solicitud.
    3. Para CEE_EXISTENTE: se aplica si familia es A/D/E/F y disparador es venta/alquiler/ite.
    4. Para CEE_PROYECTO: se aplica si familia es B y disparador es obra_nueva.
    5. Para CEE_OBRA_TERMINADA: se aplica si familia es B y disparador es obra_nueva pero post-construcción.
    6. Para CEE_ACTUALIZACION: se aplica si tipo_tramite_cee es 'actualizacion_renovacion'.
    """
    if expediente.tipo_certificado:
        return expediente.tipo_certificado

    try:
        loader = CertificateCatalogLoader()
        catalog = loader.load_catalog()

        # Reglas de derivación basadas en familia + disparador
        if expediente.inmueble.tipo_tramite_cee == "actualizacion_renovacion":
            return "CEE_ACTUALIZACION"

        familia = expediente.familia.value
        disparador = expediente.disparador or ""

        # CEE_EXISTENTE: familia A/D/E/F + disparador venta/alquiler/ite
        if familia in ("A", "D", "E", "F") and disparador in ("venta", "alquiler", "ite", "uso_publico"):
            return "CEE_EXISTENTE"

        # CEE_PROYECTO: familia B + disparador obra_nueva + cee_phase proyecto
        if familia == "B" and disparador == "obra_nueva" and expediente.borrador_tecnico.cee_phase == "proyecto":
            return "CEE_PROYECTO"

        # CEE_OBRA_TERMINADA: familia B + disparador obra_nueva + cee_phase edificio_terminado
        if familia == "B" and disparador == "obra_nueva" and expediente.borrador_tecnico.cee_phase == "edificio_terminado":
            return "CEE_OBRA_TERMINADA"

        # CEE_REFORMA (mapeado a CEE_PROYECTO/OBRA_TERMINADA según fase)
        if familia == "C" and disparador == "reforma":
            if expediente.borrador_tecnico.cee_phase == "proyecto":
                return "CEE_PROYECTO"
            elif expediente.borrador_tecnico.cee_phase == "edificio_terminado":
                return "CEE_OBRA_TERMINADA"

        # Fallback: CEE_EXISTENTE por defecto si hay ambigüedad
        return "CEE_EXISTENTE"
    except Exception:
        # Si falla la carga del catálogo, retornar None sin romper
        return None



def build_case_context(
    expediente: Expediente,
    *,
    trigger_event: str = "chat_turn",
) -> CaseContextSummary:
    """Construye el resumen estructurado completo del expediente activo (corpus disjunto)."""
    inm = expediente.inmueble

    # Determinar fase activa actual (primera bloqueada o en_curso; si todas completadas, la última)
    active_phase = None
    for f in expediente.fases:
        if f.status in (EstadoFase.BLOQUEADA, EstadoFase.EN_CURSO):
            active_phase = f
            break
    if active_phase is None and expediente.fases:
        active_phase = expediente.fases[-1]

    fase_actual_dict = (
        {
            "code": active_phase.code,
            "title": active_phase.title,
            "status": active_phase.status.value,
            "blockers": list(active_phase.blockers),
        }
        if active_phase
        else {}
    )

    fases_resumen = [
        {
            "code": f.code,
            "title": f.title,
            "status": f.status.value,
            "blockers_count": len(f.blockers),
        }
        for f in expediente.fases
    ]

    known_fields: dict[str, Any] = {}
    candidate_keys = (
        "motivo_solicitud",
        "uso_principal",
        "direccion",
        "escalera_piso_puerta",
        "codigo_postal",
        "direccion_componentes",
        "referencia_catastral",
        "superficie_util_m2",
        "superficie_construida_m2",
        "altura_libre_m",
        "anio_construccion",
        "normativa_termica_aplicable",
        "orientacion",
        "posicion_en_bloque",
        "titular_nombre",
        "titular_nif",
        "sistema_constructivo",
        "tipo_ventanas",
        "tipo_vidrio",
        "sistema_acs",
        "sistema_calefaccion",
        "sistema_refrigeracion",
        "sistema_climatizacion",
    )
    for k in candidate_keys:
        val = getattr(inm, k, None)
        if val not in (None, "", []):
            known_fields[k] = val
    if inm.catalogacion_patrimonial:
        known_fields["catalogacion_patrimonial"] = True
    if inm.equipos_termicos:
        known_fields["equipos_termicos_count"] = len(inm.equipos_termicos)

    missing_list = [
        {
            "field_name": r.field_name,
            "label": r.label,
            "awaiting_approval": r.awaiting_approval,
            "proposed_value": r.proposed_value,
            "proposed_source": r.proposed_source,
            "requested_by_agent": r.requested_by_agent,
        }
        for r in expediente.pending_field_requests
    ]

    docs_resumen = [
        {
            "id": d.id,
            "filename": d.filename,
            "doc_type": d.doc_type.value,
            "validation_status": d.validation_status.value,
        }
        for d in expediente.documentos
    ]

    crit_list = [
        {
            "id": h.id,
            "title": h.title,
            "description": h.description,
        }
        for h in expediente.hallazgos_criticos_abiertos
    ]
    warn_count = sum(
        1 for h in expediente.hallazgos_auditoria if h.severity.value == "advertencia" and h.status == "abierto"
    )

    draft = expediente.borrador_tecnico
    pkg = expediente.paquete_registro
    user_msgs_count = sum(1 for m in expediente.mensajes if m.role == "user")
    is_new_case = (
        expediente.familia == FamiliaEdificacion.NO_CLASIFICADA
        and len(expediente.documentos) == 0
        and user_msgs_count == 0
    )

    # Historial completo de ESTA conversación (aislado por expediente, sin mezclar con otros expedientes)
    recent_history = [
        {
            "role": m.role,
            "content": (m.content[:500] + "…") if len(m.content) > 500 else m.content,
        }
        for m in expediente.mensajes[-30:]
    ]
    # Resolver tipo de certificado desde el catálogo central
    resolved_cert_type = resolve_certificate_type(expediente)
    if resolved_cert_type and not expediente.tipo_certificado:
        expediente.tipo_certificado = resolved_cert_type



    return CaseContextSummary(
        expediente_id=expediente.id,
        titulo=expediente.titulo,
        persona_rol=expediente.persona_rol,
        trigger_event=trigger_event,
        is_new_case=is_new_case,
        familia_code=expediente.familia.value,
        familia_label=expediente.familia_label,
        tipologia_code=expediente.tipologia_edificatoria.value,
        tipologia_label=expediente.tipologia_label,
        tipo_certificado=expediente.tipo_certificado or resolved_cert_type,

        disparador=expediente.disparador,
        estado=expediente.estado.value,
        progreso_pct=expediente.progreso_pct,
        fase_actual=fase_actual_dict,
        fases_resumen=fases_resumen,
        ubicacion={
            "ccaa": inm.ccaa,
            "municipio": inm.municipio,
            "direccion": inm.direccion,
            "referencia_catastral": inm.referencia_catastral,
        },
        datos_inmueble_conocidos=known_fields,
        datos_faltantes=missing_list,
        documentos_resumen=docs_resumen,
        hallazgos_criticos=crit_list,
        hallazgos_advertencias_count=warn_count,
        borrador_tecnico={
            "climate_zone": draft.climate_zone,
            "software_target": draft.software_target,
            "cee_phase": draft.cee_phase,
            "estimated_rating": draft.estimated_rating,
            "ready_for_simulation": draft.ready_for_simulation,
            "technician_validated": draft.technician_validated,
            "measures_count": len(draft.recommended_measures),
        },
        paquete_registro={
            "connector_id": pkg.connector_id,
            "portal_name": pkg.portal_name,
            "object_type": pkg.object_type,
            "fee_amount_eur": pkg.fee_amount_eur,
            "fee_status": pkg.fee_status,
            "xml_present": pkg.xml_present,
            "pdf_present": pkg.pdf_present,
            "acta_visita_firmada": pkg.acta_visita_firmada,
            "technician_signed": pkg.technician_signed,
            "ready_to_file": pkg.ready_to_file,
            "blocking_reasons": list(pkg.blocking_reasons),
            "subsanacion_required": pkg.subsanacion_required,
        },
        tramites_pago=[
            {
                "id": t.id,
                "codigo": t.codigo,
                "estado": t.estado.value,
                "importe_eur": t.importe_eur,
                "exento": t.exento,
            }
            for t in expediente.tramites_pago
        ],
        bloqueos_secuenciales_activos=[
            {
                "id": b.id,
                "title": b.title,
                "missing_prerequisites": list(b.missing_prerequisites),
            }
            for b in expediente.bloqueos_activos
        ],
        alertas_municipales=list(expediente.alertas_municipales),
        next_action=expediente.next_action,
        historial_reciente=recent_history,
    )


# --- Patrones deterministas de clasificación de intención ---

_STATUS_PATTERNS = re.compile(
    r"\b(?:c[oó]mo\s+(?:vamos|est[aá]|va)|estado\s+del?\s+expediente|resumen|qu[eé]\s+(?:me\s+)?falta|"
    r"siguientes?\s+pasos?|pr[oó]ximo\s+paso|por\s+d[oó]nde\s+(?:sigo|seguimos|empezamos|voy)|"
    r"qu[eé]\s+tengo\s+que\s+hacer|en\s+qu[eé]\s+fase|qu[eé]\s+necesito\s+para\s+(?:cerrar|terminar|finalizar|completar))\b",
    re.IGNORECASE,
)
_PAYMENT_PATTERNS = re.compile(
    r"\b(?:tasa|tasas|pagar|pago|pagos|autoliquidaci[oó]n|exenci[oó]n|bonificaci[oó]n|"
    r"cu[aá]nto\s+cuesta|importe|nrc|comprobante\s+de\s+pago|nota\s+simple.*pag)\b",
    re.IGNORECASE,
)
_PROPOSE_PAYMENT_PATTERNS = re.compile(
    r"\b(?:proponer|iniciar|generar|preparar|quiero\s+pagar|pagar\s+la\s+tasa|tramitar\s+el\s+pago|abonar)\b",
    re.IGNORECASE,
)
_FILING_PATTERNS = re.compile(
    r"\b(?:registrar|registro\s+(?:en\s+)?icaen|presentar|enviar\s+(?:a|al)\s+icaen|etiqueta|"
    r"firma\s+electr[oó]nica|autofirma|pades|acta\s+de\s+visita|xml.*pdf|tr[aá]mite\s+de\s+registro|"
    r"listo\s+para\s+(?:registrar|enviar))\b",
    re.IGNORECASE,
)
_TECHNICAL_PATTERNS = re.compile(
    r"\b(?:calificaci[oó]n|letra\s+energ[eé]tica|ce3x|hulc|borrador\s+t[eé]cnico|"
    r"mejoras?\s+energ[eé]ticas?|medidas?\s+de\s+mejora|envolvente|puentes?\s+t[eé]rmicos?|"
    r"demanda\s+energ[eé]tica|aerotermia|aislamiento|consumo\s+primario|emisiones\s+co2)\b",
    re.IGNORECASE,
)
_AUDIT_PATTERNS = re.compile(
    r"\b(?:contradicci[oó]n|contradicciones|discrepancia|inconsistencia|auditor[ií]a|"
    r"hallazgos?|errores?\s+en\s+(?:los\s+)?documentos?|coherencia|validar\s+datos)\b",
    re.IGNORECASE,
)
_NORMATIVE_PATTERNS = re.compile(
    r"\b(?:normativa|ley|decreto|decret|rd\s*390|cte|db-he|orpimo|patrimonio|amianto|"
    r"c[eé]dula\s+de\s+habitabilidad|reglas?\s+(?:aplicables|municipales)|obligatorio|"
    r"requisitos?\s+legales?|plazo\s+legal|vigencia)\b",
    re.IGNORECASE,
)
_SUBSANACION_PATTERNS = re.compile(
    r"\b(?:subsanaci[oó]n|subsanar|requerimiento|incidencia|rechazado\s+por\s+icaen)\b",
    re.IGNORECASE,
)
_CASE_TYPE_TRIGGER_PATTERNS = re.compile(
    r"\b(?:alquil|arrend|vent[ao]|compravent|obra\s+nueva|reforma\s+(?:integral|mayor)|"
    r"ampliaci[oó]n|edificio\s+p[uú]blico|p[uú]blica\s+concurrencia|local\s+comercial|"
    r"sujeto\s+a\s+ite|inspecci[oó]n\s+t[eé]cnica|quiero\s+(?:un|sacar\s+el)\s+cee|"
    r"necesito\s+(?:un|el)\s+(?:cee|certificado))\b",
    re.IGNORECASE,
)
_MILESTONE_UPDATE_PATTERNS = re.compile(
    r"\b(?:cfo|certificado\s+final\s+de\s+obra|edificio\s+terminado|fin\s+de\s+obra|"
    r"cee\s+de\s+proyecto|ya\s+tenemos\s+(?:el|la)|hemos\s+obtenido|aprobada\s+la\s+licencia)\b",
    re.IGNORECASE,
)
_OUT_OF_SCOPE_PATTERNS = re.compile(
    r"\b(?:declaraci[oó]n\s+de\s+la\s+renta|irpf|contrato\s+de\s+arras|hipoteca|divorcio|"
    r"receta\s+de\s+cocina|chiste|tiempo\s+ma[ñn]ana|vuelos?\s+a|bolsa\s+de\s+valores|"
    r"criptomoneda|bitcoin|traduce\s+al\s+ingl[eé]s|escribe\s+un\s+poema|multa\s+de\s+tr[aá]fico)\b",
    re.IGNORECASE,
)
_DOMAIN_ANCHOR_PATTERNS = re.compile(
    r"\b(?:cee|certificado|energ[eé]tic|catastro|icaen|ce3x|vivienda|piso|edificio|inmueble|"
    r"alquiler|venta|reforma|obra|ite|c[eé]dula|tasa|plano|ibi|caldera|ventana|fachada)\b",
    re.IGNORECASE,
)

FULL_PIPELINE_AGENTS = [
    "JurisdictionPolicyAgent",
    "ConsistencyAuditorAgent",
    "TechnicalCalcAgent",
    "FilingCasuistryAgent",
]

VALID_SWARM_AGENTS = {
    "DocumentIntakeAgent",
    "JurisdictionPolicyAgent",
    "ConsistencyAuditorAgent",
    "TechnicalCalcAgent",
    "FilingCasuistryAgent",
    "PaymentProcedureService",
}


def is_explicit_domain_command(text: str) -> bool:
    """Devuelve True si el mensaje es claramente una orden/consulta de dominio y no una respuesta de slot."""
    stripped = (text or "").strip()
    if not stripped:
        return False
    return bool(
        _PAYMENT_PATTERNS.search(stripped)
        or _SUBSANACION_PATTERNS.search(stripped)
        or _FILING_PATTERNS.search(stripped)
        or _AUDIT_PATTERNS.search(stripped)
        or _NORMATIVE_PATTERNS.search(stripped)
        or _TECHNICAL_PATTERNS.search(stripped)
        or _STATUS_PATTERNS.search(stripped)
    )


class CaseIntentRouter:
    """Interpreta la intención del usuario a partir del contexto del expediente + mensaje y elige agentes."""

    def interpret(
        self,
        context: CaseContextSummary,
        *,
        user_message: str = "",
        uploads_count: int = 0,
        state_mutated: bool = False,
        approval_handled: bool = False,
        slot_captured: bool = False,
        llm_client: Optional[GeminiClient] = None,
    ) -> IntentRoutingDecision:
        text = (user_message or "").strip()

        # 1. Subida de archivos -> ingesta documental + pipeline de sincronización completo
        if uploads_count > 0:
            return IntentRoutingDecision(
                intent=UserIntent.DOCUMENT_UPLOAD,
                confidence=0.98,
                rationale=f"El usuario adjunta {uploads_count} documento(s): se activa ingesta documental y actualización integral del expediente.",
                target_agents=["DocumentIntakeAgent", *FULL_PIPELINE_AGENTS],
                full_pipeline=True,
            )

        # 2. Aprobación/rechazo de propuesta o respuesta directa a un dato pendiente
        if approval_handled or slot_captured:
            agents = list(FULL_PIPELINE_AGENTS)
            if context.ubicacion.get("referencia_catastral"):
                agents.insert(0, "DocumentIntakeAgent")
            return IntentRoutingDecision(
                intent=UserIntent.APPROVAL_OR_SLOT_ANSWER,
                confidence=0.96,
                rationale="El usuario respondió o confirmó datos pendientes del expediente: se actualiza la BD y se re-evalúa el flujo.",
                target_agents=agents,
                full_pipeline=True,
            )

        # 3. Se extrajeron hechos nuevos del chat, hito de fase (ej. CFO / edificio terminado) o alta del expediente
        if (
            state_mutated
            or _MILESTONE_UPDATE_PATTERNS.search(text)
            or (
                context.familia_code == FamiliaEdificacion.NO_CLASIFICADA.value
                and _CASE_TYPE_TRIGGER_PATTERNS.search(text)
            )
        ):
            agents = list(FULL_PIPELINE_AGENTS)
            if context.ubicacion.get("referencia_catastral"):
                agents.insert(0, "DocumentIntakeAgent")
            return IntentRoutingDecision(
                intent=UserIntent.CASE_INTAKE_AND_UPDATE,
                confidence=0.94,
                rationale="El mensaje aporta datos o clasifica la actuación del expediente: se ejecuta la sincronización completa del enjambre.",
                target_agents=agents,
                full_pipeline=True,
            )

        # 3b. Límites claros de dominio: detectar peticiones claramente fuera de alcance ($0, 0 agentes)
        if text and _OUT_OF_SCOPE_PATTERNS.search(text) and not _DOMAIN_ANCHOR_PATTERNS.search(text):
            return IntentRoutingDecision(
                intent=UserIntent.OUT_OF_SCOPE,
                confidence=0.95,
                rationale="Petición fuera del catálogo de procesos y trámites edificatorios/CEE.",
                target_agents=[],
                full_pipeline=False,
                focus_topic=text,
            )

        # 3c. Si el LLM está habilitado y hay texto conversacional, clasificar con contexto completo ANTES de regex
        if text and llm_client is not None and llm_client.enabled:
            llm_decision = self._classify_with_llm(context, text, llm_client)
            if llm_decision is not None:
                return llm_decision

        # 4. Expediente en subsanación o usuario consulta por subsanación (fallback determinista sin LLM)
        if _SUBSANACION_PATTERNS.search(text) or (
            context.estado == EstadoExpediente.REQUIERE_SUBSANACION.value and not text
        ):
            return IntentRoutingDecision(
                intent=UserIntent.SUBSANACION_HELP,
                confidence=0.92,
                rationale="Consulta o incidencia de subsanación: se activan FilingCasuistryAgent y ConsistencyAuditorAgent.",
                target_agents=["ConsistencyAuditorAgent", "FilingCasuistryAgent"],
                full_pipeline=False,
                focus_topic=text or "subsanación ICAEN",
            )

        # 5. Gestión de tasas y trámites con pago
        if _PAYMENT_PATTERNS.search(text):
            wants_proposal = bool(_PROPOSE_PAYMENT_PATTERNS.search(text))
            pay_code = "TASA_ICAEN"
            low = text.lower()
            if "nota simple" in low or "registradores" in low:
                pay_code = "NOTA_SIMPLE_REGISTRADORES"
            elif "cédula" in low or "cedula" in low:
                pay_code = "TASA_CEDULA_AHC"
            agents = ["FilingCasuistryAgent", "PaymentProcedureService"]
            if context.familia_code == FamiliaEdificacion.NO_CLASIFICADA.value:
                agents.insert(0, "JurisdictionPolicyAgent")
            return IntentRoutingDecision(
                intent=UserIntent.PAYMENT_AND_FEES,
                confidence=0.92,
                rationale="El usuario pregunta o solicita gestionar tasas/pagos del expediente.",
                target_agents=agents,
                full_pipeline=False,
                needs_payment_proposal=wants_proposal,
                payment_code=pay_code,
                focus_topic=text,
            )

        # 6. Consulta de tramitación / registro / firma / acta de visita
        if _FILING_PATTERNS.search(text):
            agents = ["FilingCasuistryAgent"]
            if context.familia_code == FamiliaEdificacion.NO_CLASIFICADA.value:
                agents.insert(0, "JurisdictionPolicyAgent")
            return IntentRoutingDecision(
                intent=UserIntent.FILING_AND_REGISTRATION,
                confidence=0.90,
                rationale="El usuario consulta sobre registro oficial, firma electrónica, acta de visita o requisitos de envío.",
                target_agents=agents,
                full_pipeline=False,
                focus_topic=text,
            )

        # 7. Consulta técnica: calificación, CE3X, envolvente, mejoras
        if _TECHNICAL_PATTERNS.search(text):
            agents = ["TechnicalCalcAgent"]
            if context.familia_code == FamiliaEdificacion.NO_CLASIFICADA.value:
                agents.insert(0, "JurisdictionPolicyAgent")
            return IntentRoutingDecision(
                intent=UserIntent.TECHNICAL_CALC_AND_MEASURES,
                confidence=0.90,
                rationale="El usuario consulta sobre cálculo energético, borrador técnico o medidas de mejora.",
                target_agents=agents,
                full_pipeline=False,
                focus_topic=text,
            )

        # 8. Auditoría, coherencia y contradicciones
        if _AUDIT_PATTERNS.search(text):
            return IntentRoutingDecision(
                intent=UserIntent.AUDIT_AND_CONSISTENCY,
                confidence=0.90,
                rationale="El usuario solicita revisar coherencia, contradicciones o hallazgos de auditoría.",
                target_agents=["ConsistencyAuditorAgent"],
                full_pipeline=False,
                focus_topic=text,
            )

        # 9. Consulta normativa / jurisdicción / alertas municipales
        if _NORMATIVE_PATTERNS.search(text):
            return IntentRoutingDecision(
                intent=UserIntent.NORMATIVE_INQUIRY,
                confidence=0.90,
                rationale="El usuario consulta sobre normativa estatal, autonómica (Cataluña/ICAEN) o municipal.",
                target_agents=["JurisdictionPolicyAgent"],
                full_pipeline=False,
                focus_topic=text,
            )

        # 10. Consulta general de estado, progreso y próximos pasos
        if not text or _STATUS_PATTERNS.search(text):
            agents = ["FilingCasuistryAgent"]
            if context.hallazgos_criticos or context.estado == EstadoExpediente.RECOPILACION_DOCUMENTAL.value:
                agents.insert(0, "ConsistencyAuditorAgent")
            return IntentRoutingDecision(
                intent=UserIntent.STATUS_AND_NEXT_STEPS,
                confidence=0.91,
                rationale="El usuario solicita el estado actual, bloqueos o próximos pasos para completar el expediente.",
                target_agents=agents,
                full_pipeline=False,
                focus_topic="estado_y_pasos",
            )

        # 11. Si el LLM está habilitado y la intención es ambigua, clasificar con contexto completo del expediente
        if llm_client is not None and llm_client.enabled:
            llm_decision = self._classify_with_llm(context, text, llm_client)
            if llm_decision is not None:
                return llm_decision

        # 12. Fallback seguro:
        # - Si el expediente aún no está clasificado, intentar clasificar y sincronizar todo
        # - Si ya está clasificado y el mensaje es conversacional genérico, dar estado + próximos pasos
        if context.familia_code == FamiliaEdificacion.NO_CLASIFICADA.value:
            return IntentRoutingDecision(
                intent=UserIntent.CASE_INTAKE_AND_UPDATE,
                confidence=0.72,
                rationale="Expediente sin clasificar todavía: se ejecuta clasificación y sincronización inicial.",
                target_agents=list(FULL_PIPELINE_AGENTS),
                full_pipeline=True,
                focus_topic=text,
            )

        return IntentRoutingDecision(
            intent=UserIntent.STATUS_AND_NEXT_STEPS,
            confidence=0.70,
            rationale="Consulta conversacional sobre expediente activo: se evalúa estado actual y siguientes pasos.",
            target_agents=["ConsistencyAuditorAgent", "FilingCasuistryAgent"],
            full_pipeline=False,
            focus_topic=text,
        )

    def _classify_with_llm(
        self,
        context: CaseContextSummary,
        user_message: str,
        llm_client: GeminiClient,
    ) -> Optional[IntentRoutingDecision]:
        valid_intents = [i.value for i in UserIntent]
        system_prompt = (
            "Eres el enrutador de intención de Cert_Energetico_IA, una plataforma que ayuda a usuarios "
            "a gestionar expedientes de Certificados de Eficiencia Energética y realizar los trámites y pasos "
            "necesarios para finalizarlos exitosamente.\n"
            "Dado el CONTEXTO DEL EXPEDIENTE ACTIVO y el MENSAJE DEL USUARIO, devuelve SOLO un JSON válido con:\n"
            f"- intent: uno de {valid_intents}\n"
            "- target_agents: lista ordenada de agentes entre "
            "['DocumentIntakeAgent', 'JurisdictionPolicyAgent', 'ConsistencyAuditorAgent', "
            "'TechnicalCalcAgent', 'FilingCasuistryAgent', 'PaymentProcedureService']\n"
            "- full_pipeline: boolean (true solo si el mensaje aporta nuevos datos o cambia el tipo de expediente)\n"
            "- rationale: breve explicación en español (1 frase)."
        )
        user_prompt = (
            f"CONTEXTO DEL EXPEDIENTE:\n{context.to_prompt_text()}\n\n"
            f"MENSAJE DEL USUARIO:\n{user_message}"
        )
        raw = llm_client.generate_text(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            model="gemini-3.1-flash-lite",
            agent_name="CaseOrchestratorAgent",
            complex_context=False,
            light=True,
            max_output_tokens=220,
        )
        if not raw:
            return None
        try:
            cleaned = raw.strip()
            if cleaned.startswith("```"):
                cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE | re.DOTALL)
            data = json.loads(cleaned)
            intent_val = data.get("intent")
            intent = UserIntent(intent_val)
            raw_agents = data.get("target_agents") or []
            agents = [a for a in raw_agents if a in VALID_SWARM_AGENTS]
            if intent == UserIntent.OUT_OF_SCOPE:
                agents = []
            elif not agents:
                agents = ["FilingCasuistryAgent"]
            return IntentRoutingDecision(
                intent=intent,
                confidence=0.85,
                rationale=str(data.get("rationale") or "Clasificado con contexto del expediente."),
                target_agents=agents,
                full_pipeline=bool(data.get("full_pipeline", False)),
                focus_topic=user_message,
                llm_used=True,
            )
        except Exception:
            return None
