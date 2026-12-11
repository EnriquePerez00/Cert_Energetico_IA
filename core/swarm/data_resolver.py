"""Resolutor interactivo de datos faltantes y aprobación explícita en chat (corpus disjunto por expediente).

Reglas de diseño estrictas:
  1. **Corpus disjunto por expediente**: SOLO se inspeccionan los datos (`expediente.inmueble`) y
     documentos (`expediente.documentos`) asociados al MISMO expediente. Nunca se buscan datos en
     otros expedientes.
  2. **Aprobación explícita por cada dato identificado**: cuando falta un dato obligatorio en
     `expediente.inmueble` pero se identifica un candidato en los documentos del mismo expediente,
     NO se sobrescribe silenciosamente la BD; se genera un mensaje individual en el chat por cada
     dato identificado solicitando confirmación explícita al usuario:
       "Para el trámite <X>, necesito <campo> y he identificado esa información en <doc> como <valor>.
        ¿Confirmas que es válida y la incorporo al expediente?"
  3. **Persistencia compartida tras confirmación o respuesta directa**: una vez el usuario aprueba
     el dato propuesto (o responde directamente en el chat), se guarda en `expediente.inmueble`
     (SQLite) y queda inmediatamente disponible para el resto de agentes del enjambre.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from core.llm.gemini_client import GeminiClient
from core.models.expediente import (
    ChatMessage,
    EstadoExpediente,
    Expediente,
    FamiliaEdificacion,
    PendingFieldRequest,
)
from core.tools.case_state_mapper import INMUEBLE_MAPPABLE_FIELDS
from core.tools.multimodal_extractor import (
    CATASTRO_RE,
    NIF_RE,
    ORIENTACION_NORMALIZE,
    MultimodalExtractorTool,
)
from core.domain.parsers_registro import (
    parse_telefono_es,
    parse_email,
    parse_fecha_relativa_o_iso,
    parse_hora_hm,
)


PRIORITY_ORDER: list[str] = [
    "motivo_solicitud",
    "direccion",
    "referencia_catastral",
    "titular_nombre",
    "superficie_util_m2",
    "anio_construccion",
    "altura_libre_m",
    "titular_nif",
    # Contacto del propietario (opcionales)
    "titular_telefono",
    "titular_email",
    # Campos de visita (Fase 3: recogida remota) — se activan solo cuando estado == PENDIENTE_REVISION_TECNICA
    "sistema_constructivo",
    "tipo_ventanas",
    "tipo_vidrio",
    "protecciones_solares",
    "sistema_acs",
    "sistema_calefaccion",
    "orientacion",
    # Cierre y fecha de visita (última pregunta)
    "inspection_date",
    "inspection_time",
]

FIELD_SPECS: dict[str, dict[str, str]] = {
    "motivo_solicitud": {
        "label": "Motivo del trámite / actuación",
        "question": "¿Para qué actuación o trámite lo necesitas (por ejemplo: alquiler, venta, obra nueva, reforma o ITE)?",
        "agent": "JurisdictionPolicyAgent",
        "reason": "Necesario para determinar la normativa, familia edificatoria y procedimiento aplicable.",
        "doc_hint": "",
    },
    "direccion": {
        "label": "Dirección completa del inmueble",
        "question": "¿Cuál es la dirección completa del inmueble (calle, número y, si aplica, piso/puerta)?",
        "agent": "ConsistencyAuditorAgent",
        "reason": "Dato obligatorio para identificar el inmueble en el expediente, Catastro y registros oficiales.",
        "doc_hint": "También puedes subir un recibo de IBI o nota simple.",
    },
    "escalera_piso_puerta": {
        "label": "Planta y puerta de la vivienda",
        "question": "¿Qué planta y puerta es exactamente la vivienda (por ejemplo: 3º 2ª) para localizar su referencia catastral?",
        "agent": "DocumentIntakeAgent",
        "reason": "Necesaria para identificar la finca exacta dentro del edificio en la Sede del Catastro.",
        "doc_hint": "",
    },
    "referencia_catastral": {
        "label": "Referencia catastral (20 caracteres)",
        "question": "¿Tienes la referencia catastral del inmueble (20 caracteres)? Si me la das, podré consultar Catastro automáticamente.",
        "agent": "ConsistencyAuditorAgent",
        "reason": "Obligatoria para enriquecer datos catastrales y tramitar el registro oficial.",
        "doc_hint": "Aparece en el recibo del IBI o en la escritura.",
    },
    "titular_nombre": {
        "label": "Nombre y apellidos (o razón social) del titular",
        "question": "¿A nombre de quién figura la propiedad o promoción del inmueble (nombre y apellidos o razón social)?",
        "agent": "FilingCasuistryAgent",
        "reason": "Necesario para acreditar la titularidad y preparar la documentación de registro.",
        "doc_hint": "También puedes adjuntar la nota simple o escritura.",
    },
    "superficie_util_m2": {
        "label": "Superficie útil aproximada (m²)",
        "question": "¿Cuál es la superficie útil aproximada del inmueble en m²?",
        "agent": "TechnicalCalcAgent",
        "reason": "Requerida para el borrador técnico, el cálculo energético y la comprobación de habitabilidad.",
        "doc_hint": "Si tienes un plano o cédula anterior, puedes adjuntarlo.",
    },
    "anio_construccion": {
        "label": "Año de construcción del edificio",
        "question": "¿En qué año se construyó el edificio (aproximadamente)?",
        "agent": "TechnicalCalcAgent",
        "reason": "Determina la normativa térmica aplicable (NBE-CT-79 / CTE), ITE (>45 años) y aviso de amianto (<2002).",
        "doc_hint": "Si ya aportaste la referencia catastral, lo consultaremos en Catastro.",
    },
    "altura_libre_m": {
        "label": "Altura libre interior (m)",
        "question": "¿Qué altura libre aproximada tienen los techos en metros (por ejemplo, 2,60 m)?",
        "agent": "TechnicalCalcAgent",
        "reason": "Necesaria para el volumen térmico del CEE y la verificación de habitabilidad (Decret 141/2012).",
        "doc_hint": "",
    },
    "titular_nif": {
        "label": "NIF/NIE/CIF del titular",
        "question": "¿Cuál es el NIF/NIE o CIF del titular para la autoliquidación y el registro?",
        "agent": "FilingCasuistryAgent",
        "reason": "Necesario para los formularios de autoliquidación de tasas y declaración de representación.",
        "doc_hint": "",
    },
    # ===== CAMPOS DE VISITA (Art. 6.5.2 RD 390/2021 + ICAEN Criterios Art. 4) =====
    "sistema_constructivo": {
        "label": "Sistema constructivo de la envolvente",
        "question": "¿Cuál es el sistema constructivo principal de la fachada/envolvente? (por ejemplo: ladrillo cerámico, hormigón, panel sándwich, madera)",
        "agent": "TechnicalCalcAgent",
        "reason": "Dato obligatorio para el CEE conforme Art. 6.5.2 RD 390/2021: necesario para evaluar transmitancia térmica de la envolvente.",
        "doc_hint": "Búscalo en el proyecto constructivo, escritura o fotografías de fachada.",
    },
    "tipo_ventanas": {
        "label": "Tipo de ventanas (material y rotura térmica)",
        "question": "¿Qué tipo de ventanas tiene? (por ejemplo: aluminio con rotura térmica, aluminio sin RPT, PVC, madera)",
        "agent": "TechnicalCalcAgent",
        "reason": "Dato obligatorio para el CEE: determina la transmitancia térmica de la envolvente (Art. 6.5.2 RD 390/2021).",
        "doc_hint": "Aparece en el proyecto técnico o puedes fotografiar una ventana.",
    },
    "tipo_vidrio": {
        "label": "Tipo de vidrio (simple, doble, triple, bajo emisivo)",
        "question": "¿Qué tipo de vidrio tienen las ventanas? (simple, doble, triple, doble bajo emisivo, etc.)",
        "agent": "TechnicalCalcAgent",
        "reason": "Parámetro clave de la transmitancia térmica de huecos para el cálculo CEE (Art. 6.5.2 RD 390/2021).",
        "doc_hint": "Suele indicarse en las carpinterías o proyecto de reforma.",
    },
    "protecciones_solares": {
        "label": "Protecciones solares (persianas, cortinas, lamas, etc.)",
        "question": "¿Qué sistemas de protección solar tiene? (persianas, cortinas, lamas, toldos, etc.)",
        "agent": "TechnicalCalcAgent",
        "reason": "Dato obligatorio para evaluar ganancia solar en el CEE conforme ICAEN Criterios Art. 4.",
        "doc_hint": "Fotogafía de fachada o detalles de proyecto.",
    },
    "sistema_acs": {
        "label": "Sistema de Agua Caliente Sanitaria (ACS)",
        "question": "¿Qué sistema de ACS tiene? (caldera, bomba de calor, calentador instantáneo, solar, acumulador eléctrico, etc.)",
        "agent": "TechnicalCalcAgent",
        "reason": "Dato obligatorio para el CEE: determina demanda de energía para ACS (Art. 6.5.2 RD 390/2021).",
        "doc_hint": "Búscalo en el proyecto o fotografía de la placa/caldera.",
    },
    "sistema_calefaccion": {
        "label": "Sistema de calefacción",
        "question": "¿Qué sistema de calefacción tiene? (caldera de gas, radiadores, suelo radiante, bomba de calor, etc.)",
        "agent": "TechnicalCalcAgent",
        "reason": "Dato obligatorio para el CEE: determina demanda de energía para calefacción (Art. 6.5.2 RD 390/2021).",
        "doc_hint": "Aparece en documentación técnica o fotografía de equipo.",
    },
    "orientacion": {
        "label": "Orientación principal del inmueble",
        "question": "¿Cuál es la orientación principal de la fachada? (Norte, Sur, Este, Oeste, o combinadas: NE, SE, etc.)",
        "agent": "TechnicalCalcAgent",
        "reason": "Parámetro de cálculo CEE para ganancias solares y demanda energética conforme Art. 6.5.2 RD 390/2021.",
        "doc_hint": "Revisa la brújula en el proyecto o plano de situación.",
    },
    "titular_telefono": {
        "label": "Teléfono del propietario / solicitante",
        "question": "¿Cuál es el teléfono del propietario o solicitante? (Opcional, pero útil para avisos de visita: formato 6–9 + 8 dígitos)",
        "agent": "DocumentIntakeAgent",
        "reason": "Dato opcional para facilitar la coordinación de la visita presencial.",
        "doc_hint": "",
    },
    "titular_email": {
        "label": "Email del propietario / solicitante",
        "question": "¿Cuál es el correo electrónico del propietario o solicitante? (Opcional, pero recomendado para notificaciones)",
        "agent": "DocumentIntakeAgent",
        "reason": "Dato opcional para comunicar cambios en el expediente y estado de la visita.",
        "doc_hint": "",
    },
    "inspection_date": {
        "label": "Fecha de la visita presencial",
        "question": "¿Qué fecha coordinamos la visita presencial? (ej. 'mañana', '3 diciembre' o '2026-12-15')",
        "agent": "DocumentIntakeAgent",
        "reason": "Obligatoria según Art. 6.5 RD 390/2021: visita ≤ 90 días + acta presencial firmada. El pago y emisión del certificado quedan pendientes hasta confirmar la visita.",
        "doc_hint": "",
    },
    "inspection_time": {
        "label": "Hora de la visita presencial",
        "question": "¿A qué hora? (ej. '10:30', '14:00')",
        "agent": "DocumentIntakeAgent",
        "reason": "Dato opcional para concretar la cita con el técnico competente.",
        "doc_hint": "",
    },
}
BARE_NUMBER_RE = re.compile(
    r"^\s*(?:unos?|aprox\.?|aproximadamente|son|tiene|es|de)?\s*(\d{1,5}(?:[.,]\d{1,2})?)\s*(?:m2|m²|metros(?:\s*cuadrados)?|m)?\s*[.!]?\s*$",
    re.IGNORECASE,
)
BARE_YEAR_RE = re.compile(
    r"^\s*(?:en\s+|de\s+|del\s+|año\s+)?(18\d{2}|19\d{2}|20[0-3]\d)\s*[.!]?\s*$",
    re.IGNORECASE,
)
QUESTION_WORDS = (
    "?", "¿", "qué ", "que ", "cómo ", "como ", "cuál ", "cual ",
    "cuánto ", "cuanto ", "dónde ", "donde ", "puedes ", "ayuda",
)
AFFIRMATIVE_RE = re.compile(
    r"^\s*(?:s[ií]|confirmo|confirmado|vale|ok|de acuerdo|correcto|adelante|incorp[oó]ral[oa]|apr[ou]eb[oa]|perfecto|v[aá]lid[oa])(?:[\s,!.:;].*)?$",
    re.IGNORECASE,
)
NEGATIVE_RE = re.compile(
    r"^\s*(?:no|incorrecto|rechaz[oa]|descarta|no es v[aá]lid[oa]|falso|err[oó]neo)(?:[\s,!.:;].*)?$",
    re.IGNORECASE,
)
APPROVE_ALL_RE = re.compile(r"\b(?:todo|todos|todas|ambos|ambas)\b", re.IGNORECASE)
DEFER_FIELD_RE = re.compile(
    r"\b(?:no\s+(?:lo\s+)?s[eé]|ni\s+idea|no\s+(?:tengo|dispongo)|m[aá]s\s+(?:tarde|adelante)|"
    r"luego\s+te\s+lo\s+(?:digo|paso)|ahora\s+no\s+(?:lo\s+)?(?:s[eé]|tengo)|siguiente\s+pregunta|saltar|pasar)\b",
    re.IGNORECASE,
)


def _looks_like_question(text: str) -> bool:
    stripped = text.strip().lower()
    if not stripped:
        return True
    if stripped.endswith("?") or stripped.startswith("¿"):
        return True
    return any(stripped.startswith(q) for q in QUESTION_WORDS)


def _proposal_key(field_name: str, source: str, value: Any) -> str:
    return f"{field_name}::{source}::{value}"


def _inline_label(label: str) -> str:
    """Normaliza una etiqueta de campo para integrarla dentro de una frase."""
    clean = label.strip()
    if not clean:
        return clean
    if clean.startswith(("NIF", "NIE", "CIF", "IBI", "CEE", "ITE")):
        return clean
    return clean[0].lower() + clean[1:]


def format_approval_candidates_suggestion(
    pending_requests: list[PendingFieldRequest],
    *,
    max_items: int = 3,
) -> Optional[str]:
    """Consolida en un único bloque (máximo 2-3 datos) los candidatos detectados en documentos del mismo expediente."""
    approval_pending = [
        r for r in pending_requests if r.awaiting_approval and r.proposed_value is not None
    ]
    if not approval_pending:
        return None

    limit = max(1, min(max_items, 3))
    selected = approval_pending[:limit]
    if len(selected) == 1:
        r = selected[0]
        src = f" (`{r.proposed_source}`)" if r.proposed_source else ""
        return (
            f"He localizado **{_inline_label(r.label)}** como **{r.proposed_value}**{src}. "
            "Confírmame si es correcto para incorporarlo al expediente o indícame otro valor."
        )

    bullets = "\n".join(
        f"- **{_inline_label(r.label).capitalize()}**: **{r.proposed_value}**"
        + (f" (`{r.proposed_source}`)" if r.proposed_source else "")
        for r in selected
    )
    return (
        "He localizado estos datos en la documentación del expediente:\n"
        f"{bullets}\n"
        "Confírmame si son válidos para incorporarlos o indícame cualquier corrección."
    )


def format_missing_data_suggestion(
    pending_requests: list[PendingFieldRequest],
    *,
    max_items: int = 3,
) -> Optional[str]:
    """Redacta un comentario breve sugiriendo como máximo 2 o 3 datos para ir avanzando (sin listas de preguntas)."""
    non_approval = [r for r in pending_requests if not r.awaiting_approval]
    if not non_approval:
        return None

    limit = max(1, min(max_items, 3))
    selected = non_approval[:limit]
    labels = [f"**{_inline_label(r.label)}**" for r in selected]

    if len(labels) == 1:
        items_str = labels[0]
    elif len(labels) == 2:
        items_str = f"{labels[0]} o {labels[1]}"
    else:
        items_str = f"{', '.join(labels[:-1])} o {labels[-1]}"

    return f"Para ir avanzando, puedes facilitarme {items_str}."


def format_substitution_proposals_suggestion(
    pending_substitutions: list,  # list[PendingSubstitutionProposal]
    *,
    max_items: int = 1,
) -> Optional[tuple[str, str]]:  # (text, field_name)
    """Genera el texto de propuesta de sustitución para la primera propuesta pendiente.
    
    Retorna tupla (texto_naturalizado, field_name) o None si no hay propuestas.
    """
    if not pending_substitutions:
        return None
    
    # Tomar solo la primera propuesta (mostrar de una en una)
    prop = pending_substitutions[0]
    
    # Generar pregunta naturalizada
    text = (
        f"⚠️ **Posible duplicidad:** la **{_inline_label(prop.label).lower()}** ya consta como **{prop.existing_value}** "
        f"(origen: {prop.existing_source}, fuente que prevalece). Me indicas **{prop.proposed_value}**.\n\n"
        f"¿Sustituyo el valor oficial por **{prop.proposed_value}**?"
    )
    
    return (text, prop.field_name)


def _process_substitution_reply_impl(
    expediente,  # Expediente
    user_message: str,
    llm_client=None,
) -> tuple[list[tuple[str, Any, str]], list[tuple[str, Any, str]]]:
    """Implementación interna de procesamiento de respuestas de sustitución (Sí/No).
    
    Retorna (accepted, rejected) donde cada tupla es (field_name, new_value, source).
    """
    from core.models.expediente import PendingSubstitutionProposal
    
    accepted: list[tuple[str, Any, str]] = []
    rejected: list[tuple[str, Any, str]] = []
    
    text = user_message.strip()
    pending_subs = [s for s in expediente.pending_substitutions if not s.notified_in_chat]
    
    if not text or not pending_subs:
        return accepted, rejected
    
    is_yes = False
    is_no = False
    
    # Detectar sí/no
    if llm_client and llm_client.enabled and not AFFIRMATIVE_RE.match(text) and not NEGATIVE_RE.match(text):
        raw = llm_client.generate_text(
            system_prompt="Determina si el usuario acepta o rechaza la sustitución de un valor.\nDevuelve SOLO JSON: {\"decision\": \"approve\"|\"reject\"|\"other\"}",
            user_prompt=f"PROPUESTA: {pending_subs[0].field_name}={pending_subs[0].proposed_value}\nRESPUESTA: {text}",
            max_output_tokens=60,
        )
        if raw:
            try:
                cleaned_raw = re.sub(r"^```(?:json)?\\s*|\\s*```$", "", raw.strip(), flags=re.IGNORECASE | re.DOTALL)
                dec = json.loads(cleaned_raw)
                if dec.get("decision") == "approve":
                    is_yes = True
                elif dec.get("decision") == "reject":
                    is_no = True
            except Exception:
                pass
    
    if not is_yes and not is_no:
        is_yes = bool(AFFIRMATIVE_RE.match(text))
        is_no = bool(NEGATIVE_RE.match(text))
    
    if not is_yes and not is_no:
        return accepted, rejected
    
    sub = pending_subs[0]
    inm = expediente.inmueble
    
    if is_yes:
        # Aplicar la sustitución con force_override=True
        # Esto hace que source="chat_correction" (prec. 90) supere al externo (prec. 80)
        inm.set_field_with_provenance(
            field_name=sub.field_name,
            value=sub.proposed_value,
            source="chat_correction",
            confidence=0.95,
            validated=True,  # Usuario validó explícitamente
            force_override=True,
        )
        accepted.append((sub.field_name, sub.proposed_value, "chat_correction"))
        sub.notified_in_chat = True
        
        # Resolver hallazgo asociado si existe
        for h in expediente.hallazgos_auditoria:
            if h.id.startswith("AUD-") and h.status == "abierto" and sub.field_name in (h.field_path or ""):
                h.status = "resuelto"
                h.resolution_note = "Usuario sustituyó el valor y validó el cambio en el chat."
                break
    
    elif is_no:
        # Descartar la propuesta, mantener el valor externo
        rejected.append((sub.field_name, sub.proposed_value, sub.proposed_source))
        sub.notified_in_chat = True
    
    # Limpiar propuestas ya notificadas
    expediente.pending_substitutions = [s for s in expediente.pending_substitutions if not s.notified_in_chat]
    
    return accepted, rejected


def process_substitution_reply(
    expediente,  # Expediente
    user_message: str,
    llm_client=None,
) -> tuple[list[tuple[str, Any, str]], list[tuple[str, Any, str]]]:
    """Wrapper a nivel de módulo para mantener compatibilidad con importes externos (tests).
    
    Delega a la implementación interna _process_substitution_reply_impl.
    """
    return _process_substitution_reply_impl(expediente, user_message, llm_client)
    
    is_yes = False
    is_no = False
    
    # Detectar sí/no
    if llm_client and llm_client.enabled and not AFFIRMATIVE_RE.match(text) and not NEGATIVE_RE.match(text):
        raw = llm_client.generate_text(
            system_prompt="Determina si el usuario acepta o rechaza la sustitución de un valor.\nDevuelve SOLO JSON: {\"decision\": \"approve\"|\"reject\"|\"other\"}",
            user_prompt=f"PROPUESTA: {pending_subs[0].field_name}={pending_subs[0].proposed_value}\nRESPUESTA: {text}",
            model="gemini-3.1-flash-lite",
            light=True,
            max_output_tokens=60,
        )
        if raw:
            try:
                cleaned_raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE | re.DOTALL)
                dec = json.loads(cleaned_raw)
                if dec.get("decision") == "approve":
                    is_yes = True
                elif dec.get("decision") == "reject":
                    is_no = True
            except Exception:
                pass
    
    if not is_yes and not is_no:
        is_yes = bool(AFFIRMATIVE_RE.match(text))
        is_no = bool(NEGATIVE_RE.match(text))
    
    if not is_yes and not is_no:
        return accepted, rejected
    
    sub = pending_subs[0]
    inm = expediente.inmueble
    
    if is_yes:
        # Aplicar la sustitución con force_override=True
        # Esto hace que source="chat_correction" (prec. 90) supere al externo (prec. 80)
        inm.set_field_with_provenance(
            field_name=sub.field_name,
            value=sub.proposed_value,
            source="chat_correction",
            confidence=0.95,
            validated=True,  # Usuario validó explícitamente
            force_override=True,
        )
        accepted.append((sub.field_name, sub.proposed_value, "chat_correction"))
        sub.notified_in_chat = True
        
        # Resolver hallazgo asociado si existe
        for h in expediente.hallazgos_auditoria:
            if h.id.startswith("AUD-") and h.status == "abierto" and sub.field_name in (h.field_path or ""):
                h.status = "resuelto"
                h.resolution_note = "Usuario sustituyó el valor y validó el cambio en el chat."
                break
    
    elif is_no:
        # Descartar la propuesta, mantener el valor externo
        rejected.append((sub.field_name, sub.proposed_value, sub.proposed_source))
        sub.notified_in_chat = True
    
    # Limpiar propuestas ya notificadas
    expediente.pending_substitutions = [s for s in expediente.pending_substitutions if not s.notified_in_chat]
    
    return accepted, rejected


class CaseDataResolver:
    """Coordina la verificación en el corpus disjunto del expediente, aprobación en chat y slot-filling."""

    def __init__(self, extractor: Optional[MultimodalExtractorTool] = None) -> None:
        self.extractor = extractor or MultimodalExtractorTool()


    def _parse_direct_slot_value(
        self,
        field_name: str,
        user_message: str,
        llm_client: Optional[GeminiClient] = None,
    ) -> Optional[Any]:
        text = user_message.strip()
        if not text or _looks_like_question(text):
            return None
        low = text.lower()

        if field_name == "referencia_catastral":
            if m := CATASTRO_RE.search(text.upper()):
                return m.group(1)
            compact = re.sub(r"[\s\-]", "", text.upper())
            if re.fullmatch(r"[0-9A-Z]{20}", compact):
                return compact
            return None

        if field_name == "titular_nif":
            if m := NIF_RE.search(text.upper()):
                return m.group(1)
            return None

        # LLM-first para campos semánticos y lenguaje natural cuando el LLM está habilitado
        if llm_client is not None and llm_client.enabled:
            raw = llm_client.generate_text(
                system_prompt=(
                    f"Extrae únicamente el valor normalizado del campo '{field_name}' del mensaje del usuario.\n"
                    "Si el campo es 'escalera_piso_puerta', normaliza formatos como '3-1' o 'escalera B 3-1' "
                    "a 'Esc. B, 3º 1ª' o '3º 1ª'.\n"
                    "Si el campo es 'motivo_solicitud', devuelve uno de "
                    "['alquiler', 'venta', 'obra_nueva', 'reforma', 'ite'].\n"
                    "Si el campo es 'orientacion', devuelve uno de ['N','S','E','O','NE','NO','SE','SO'].\n"
                    'Devuelve SOLO JSON válido {"value": ...} o {"value": null} si no aparece.'
                ),
                user_prompt=text,
                max_output_tokens=100,
            )
            if raw:
                try:
                    cleaned_raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE | re.DOTALL)
                    parsed = json.loads(cleaned_raw)
                    val = parsed.get("value")
                    if val not in (None, ""):
                        return val
                except Exception:
                    pass

        if field_name == "superficie_util_m2":
            if m := BARE_NUMBER_RE.match(text):
                val = float(m.group(1).replace(",", "."))
                if 10.0 <= val <= 50000.0:
                    return val
            return None

        if field_name == "altura_libre_m":
            if m := BARE_NUMBER_RE.match(text):
                val = float(m.group(1).replace(",", "."))
                if 1.8 <= val <= 6.0:
                    return val
            return None

        if field_name == "anio_construccion":
            if m := BARE_YEAR_RE.match(text):
                return int(m.group(1))
            return None

        if field_name == "orientacion":
            for k, norm in ORIENTACION_NORMALIZE.items():
                if low == k or f" {k}" in f" {low}":
                    return norm
            return None

        if field_name == "motivo_solicitud":
            if any(k in low for k in ("alquil", "arrend")):
                return "alquiler"
            if any(k in low for k in ("vent", "compravent")):
                return "venta"
            if any(k in low for k in ("obra nueva", "nueva planta", "promoci")):
                return "obra_nueva"
            if any(k in low for k in ("reform", "rehabilit", "ampliac")):
                return "reforma"
            if "ite" in low or "inspección técnica" in low:
                return "ite"
            return None

        if field_name == "escalera_piso_puerta":
            cleaned = text.strip().rstrip(".")
            if 1 <= len(cleaned) <= 35 and re.search(
                r"(?:\d{1,2}\s*[ºª°]|\bbajo\b|\bbaix\b|\b[áa]tico\b|\bentresuelo\b|\bprincipal\b|\bpiso\b|\bplanta\b|\bpuerta\b)",
                cleaned,
                re.IGNORECASE,
            ):
                return cleaned
            return None

        if field_name == "direccion":
            cleaned = re.sub(
                r"^(?:no\s*,?\s*)?(?:la\s+direcci[oó]n\s+es|est[aá]\s+en|es\s+en|es|en)\s+",
                "",
                text,
                flags=re.IGNORECASE,
            ).strip().rstrip(".")
            if 5 <= len(cleaned) <= 110 and any(ch.isalpha() for ch in cleaned) and (
                any(ch.isdigit() for ch in cleaned)
                or any(
                    k in cleaned.lower()
                    for k in (
                        "carrer", "calle", "c/", "av", "avinguda", "avenida",
                        "passeig", "paseo", "plaça", "plaza", "rambla", "via", "ronda", "travessera",
                    )
                )
            ):
                return cleaned
            return None

        if field_name == "titular_nombre":
            cleaned = re.sub(
                r"^(?:no\s*,?\s*)?(?:el\s+titular\s+es|la\s+titular\s+es|el\s+propietario\s+es|la\s+propietaria\s+es|a\s+nombre\s+de|soy|me\s+llamo|es)\s+",
                "",
                text,
                flags=re.IGNORECASE,
            ).strip().rstrip(".")
            words = [w for w in cleaned.split() if any(c.isalpha() for c in w)]
            if 1 <= len(words) <= 7 and len(cleaned) <= 70 and not any(ch.isdigit() for ch in cleaned):
                if cleaned.lower() not in {"si", "sí", "no", "ok", "vale", "hola", "gracias", "confirmo"}:
                    return cleaned
            return None

        return None

    def process_approval_reply(
        self,
        expediente: Expediente,
        user_message: str,
        llm_client: Optional[GeminiClient] = None,
    ) -> tuple[list[tuple[str, Any, str]], list[tuple[str, Any, str]]]:
        """Procesa confirmaciones o rechazos del usuario sobre datos identificados en documentos del expediente.

        Devuelve `(approved, rejected)` donde cada tupla es `(field_name, value, source_doc)`.
        """
        approved: list[tuple[str, Any, str]] = []
        rejected: list[tuple[str, Any, str]] = []

        text = user_message.strip()
        pending_approvals = [r for r in expediente.pending_field_requests if r.awaiting_approval]
        if not text or not pending_approvals:
            return approved, rejected

        is_yes = False
        is_no = False
        apply_all = False
        llm_used = False
        if llm_client is not None and llm_client.enabled and not AFFIRMATIVE_RE.match(text) and not NEGATIVE_RE.match(text):
            candidates_summary = "; ".join(
                f"{r.field_name}={r.proposed_value}" for r in pending_approvals[:4]
            )
            raw = llm_client.generate_text(
                system_prompt=(
                    "Determina si el usuario aprueba o rechaza los datos propuestos.\n"
                    'Devuelve SOLO JSON válido: {"decision": "approve"|"reject"|"other", "all": true|false}'
                ),
                user_prompt=f"PROPUESTAS: {candidates_summary}\nRESPUESTA USUARIO: {text}",
                model="gemini-3.1-flash-lite",
                light=True,
                max_output_tokens=60,
            )
            if raw:
                try:
                    cleaned_raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.IGNORECASE | re.DOTALL)
                    dec = json.loads(cleaned_raw)
                    if dec.get("decision") == "approve":
                        is_yes = True
                        apply_all = bool(dec.get("all"))
                        llm_used = True
                    elif dec.get("decision") == "reject":
                        is_no = True
                        apply_all = bool(dec.get("all"))
                        llm_used = True
                except Exception:
                    pass

        if not llm_used:
            is_yes = bool(AFFIRMATIVE_RE.match(text))
            is_no = bool(NEGATIVE_RE.match(text))
            apply_all = bool(APPROVE_ALL_RE.search(text))

        if not is_yes and not is_no:
            return approved, rejected

        inm = expediente.inmueble
        targets = pending_approvals if apply_all else [pending_approvals[0]]

        if is_yes:
            for req in targets:
                if req.proposed_value is None:
                    continue
                src = req.proposed_source or "documento_expediente"
                inm.set_field_with_provenance(
                    field_name=req.field_name,
                    value=req.proposed_value,
                    source=f"doc_approved:{src}",
                    confidence=0.95,
                    validated=True,
                )
                if req.field_name == "direccion" and expediente.titulo.startswith("Nuevo expediente"):
                    expediente.titulo = f"{req.proposed_value} ({inm.municipio})"
                approved.append((req.field_name, req.proposed_value, src))
        elif is_no:
            for req in targets:
                src = req.proposed_source or "documento_expediente"
                pkey = _proposal_key(req.field_name, src, req.proposed_value)
                if pkey not in expediente.rejected_field_proposals:
                    expediente.rejected_field_proposals.append(pkey)
                rejected.append((req.field_name, req.proposed_value, src))
                # Si el usuario ya dio el valor corregido tras el "no, es ...", lo capturamos aquí
                corrected = self._parse_direct_slot_value(req.field_name, text, llm_client=llm_client)
                if corrected is not None and str(corrected) != str(req.proposed_value):
                    inm.set_field_with_provenance(
                        field_name=req.field_name,
                        value=corrected,
                        source="chat_slot_answer",
                        confidence=0.95,
                        validated=True,
                    )
                    if req.field_name == "direccion" and expediente.titulo.startswith("Nuevo expediente"):
                        expediente.titulo = f"{corrected} ({inm.municipio})"
                    approved.append((req.field_name, corrected, "chat_usuario"))

        # Limpiar de pending_field_requests los ya aprobados o rechazados
        handled_fields = {f for f, _, _ in approved} | {f for f, _, _ in rejected}
        expediente.pending_field_requests = [
            r
            for r in expediente.pending_field_requests
            if r.field_name not in handled_fields and getattr(inm, r.field_name, None) in (None, "")
        ]
        return approved, rejected

    def process_substitution_reply(
        self,
        expediente: Expediente,
        user_message: str,
        llm_client: Optional[GeminiClient] = None,
    ) -> tuple[list[tuple[str, Any, str]], list[tuple[str, Any, str]]]:
        """Procesa respuestas del usuario sobre propuestas de sustitución (Sí/No).
        
        Delega a la función de módulo _process_substitution_reply_impl.
        Retorna (accepted, rejected) donde cada tupla es (field_name, new_value, source).
        """
        return _process_substitution_reply_impl(expediente, user_message, llm_client)

    def capture_pending_answer(
        self,
        expediente: Expediente,
        user_message: str,
        already_extracted_fields: set[str],
        llm_client: Optional[GeminiClient] = None,
    ) -> list[tuple[str, Any]]:
        """Captura respuestas directas del usuario a los datos pendientes solicitados por el enjambre."""
        captured: list[tuple[str, Any]] = []
        if not user_message.strip() or not expediente.pending_field_requests:
            return captured

        inm = expediente.inmueble
        draft = expediente.borrador_tecnico
        # Regla anti-bucle: si el usuario indica explícitamente que no sabe o difiere el dato,
        # marcamos el primer campo pendiente como diferido y avanzamos con el resto.
        if DEFER_FIELD_RE.search(user_message):
            for req in expediente.pending_field_requests:
                if not req.awaiting_approval and not req.deferred:
                    req.deferred = True
                    req.ask_count += 1
                    break
            return captured

        for req in list(expediente.pending_field_requests):
            if req.awaiting_approval:
                continue
            fname = req.field_name
            # Para inmueble, verificar en inm; para borrador_tecnico, verificar en draft
            if fname in already_extracted_fields:
                continue
            # Verificar existencia según destino del campo
            if fname in ("inspection_date", "inspection_time"):
                if getattr(draft, fname, None) not in (None, ""):
                    continue
            else:
                if getattr(inm, fname, None) not in (None, ""):
                    continue
            val = self._parse_direct_slot_value(fname, user_message, llm_client=llm_client)
            if val is not None:
                # Enrutar según destino del campo
                if fname in ("inspection_date", "inspection_time"):
                    # Guardar en borrador_tecnico
                    draft.set_field_with_provenance(
                        field_name=fname,
                        value=val,
                        source="chat_slot_answer",
                        confidence=0.90,
                    )
                else:
                    # Guardar en inmueble
                    inm.set_field_with_provenance(
                        field_name=fname,
                        value=val,
                        source="chat_slot_answer",
                        confidence=0.90,
                    )
                captured.append((fname, val))
                if fname == "direccion" and expediente.titulo.startswith("Nuevo expediente"):
                    expediente.titulo = f"{val} ({inm.municipio})"
                break

        # Limpiar pending_field_requests: eliminar campos ya completados (en inm o draft)
        expediente.pending_field_requests = [
            r for r in expediente.pending_field_requests
            if (
                (r.field_name in ("inspection_date", "inspection_time") and getattr(draft, r.field_name, None) in (None, ""))
                or (r.field_name not in ("inspection_date", "inspection_time") and getattr(inm, r.field_name, None) in (None, ""))
            )
        ]
        return captured

    def find_document_candidates_in_same_case(
        self,
        expediente: Expediente,
        missing_fields: list[str],
    ) -> dict[str, tuple[Any, str]]:
        """Busca candidatos para datos faltantes EXCLUSIVAMENTE en los documentos de ESTE expediente.

        Nunca consulta otros expedientes (corpus disjunto). Devuelve `{field_name: (value, filename)}`.
        """
        candidates: dict[str, tuple[Any, str]] = {}
        inm = expediente.inmueble
        rejected_set = set(expediente.rejected_field_proposals)

        for doc in expediente.documentos:
            doc_fields = dict(doc.extracted_fields or {})
            if doc.summary:
                summary_fields, _ = self.extractor.extract_from_text(
                    doc.summary, doc_type=doc.doc_type, source_label=f"doc_candidate:{doc.filename}"
                )
                for k, v in summary_fields.items():
                    doc_fields.setdefault(k, v)

            for fname in missing_fields:
                if fname in candidates:
                    continue
                if fname not in INMUEBLE_MAPPABLE_FIELDS:
                    continue
                if getattr(inm, fname, None) not in (None, ""):
                    continue
                val = doc_fields.get(fname)
                if val in (None, ""):
                    continue
                if _proposal_key(fname, doc.filename, val) in rejected_set:
                    continue
                candidates[fname] = (val, doc.filename)

        return candidates

    @staticmethod
    def _load_catalog_required_fields(expediente: Expediente, tipo_certificado: Optional[str] = None) -> list[str]:
        """Obtiene campos obligatorios mapeables desde el catálogo central para el tipo de certificado."""
        cert_type_id = tipo_certificado or expediente.tipo_certificado
        if not cert_type_id:
            return []
        try:
            from core.domain.certificate_catalog import CertificateCatalogLoader

            catalog = CertificateCatalogLoader().load_catalog()
            cert = catalog.get_certificate_type(cert_type_id)
            if not cert:
                return []
            fields: list[str] = []
            for phase in cert.phases:
                req_inputs = getattr(phase, "required_inputs", None)
                phase_fields = (
                    (req_inputs.get("fields") or [])
                    if isinstance(req_inputs, dict)
                    else list(getattr(phase, "required_fields", None) or [])
                )
                for rf in phase_fields:
                    if rf in INMUEBLE_MAPPABLE_FIELDS and rf not in fields:
                        fields.append(rf)
            return fields
        except Exception:
            return []

    def compute_pending_field_requests(
        self,
        expediente: Expediente,
        mandatory_fields: list[str],
        *,
        catastro_needs_floor_door: bool = False,
        catastro_needs_address_clarification: bool = False,
        tipo_certificado: Optional[str] = None,
        medium_confidence_proposals: Optional[dict[str, tuple[Any, str, str]]] = None,
    ) -> tuple[list[PendingFieldRequest], list[ChatMessage]]:
        """Evalúa qué datos faltan en el expediente, busca candidatos en SUS propios documentos,
        incorpora propuestas de confianza media (0.55–0.84) y aplica regla anti-bucle."""
        inm = expediente.inmueble
        prev_by_field = {r.field_name: r for r in expediente.pending_field_requests}
        prev_top_field = (
            expediente.pending_field_requests[0].field_name
            if expediente.pending_field_requests and not expediente.pending_field_requests[0].awaiting_approval
            else None
        )

        # Combinar mandatory_fields de política con campos obligatorios del catálogo central
        # únicamente mientras el expediente está en recopilación documental (o si no hay mandatory_fields).
        effective_mandatory = list(mandatory_fields)
        if not effective_mandatory or expediente.estado == EstadoExpediente.RECOPILACION_DOCUMENTAL:
            for cf in self._load_catalog_required_fields(expediente, tipo_certificado=tipo_certificado):
                if cf not in effective_mandatory:
                    effective_mandatory.append(cf)
        # Cuando el expediente entra en fase de visita (PENDIENTE_REVISION_TECNICA),
        # añadir los campos obligatorios de envolvente e instalaciones (Art. 6.5.2 RD 390/2021)
        elif expediente.estado == EstadoExpediente.PENDIENTE_REVISION_TECNICA:
            visita_fields = [
                "sistema_constructivo",
                "tipo_ventanas",
                "tipo_vidrio",
                "protecciones_solares",
                "sistema_acs",
                "sistema_calefaccion",
                "orientacion",
                "inspection_date",  # Fecha de visita: última pregunta
            ]
            for vf in visita_fields:
                if vf not in effective_mandatory:
                    effective_mandatory.append(vf)

        # Regla de prerrequisitos: si Catastro está pendiente de aclarar dirección o planta/puerta,
        # diferimos referencia_catastral y anio_construccion porque se resolverán automáticamente al obtener ese dato.
        defer_catastro_derived = (catastro_needs_floor_door or catastro_needs_address_clarification) and not inm.referencia_catastral
        deferred_fields = {"referencia_catastral", "anio_construccion"} if defer_catastro_derived else set()

        required_ordered: list[str] = []
        if expediente.familia == FamiliaEdificacion.NO_CLASIFICADA and not inm.motivo_solicitud:
            required_ordered.append("motivo_solicitud")
        if catastro_needs_floor_door and not inm.referencia_catastral and not inm.escalera_piso_puerta:
            required_ordered.append("escalera_piso_puerta")
        for pf in PRIORITY_ORDER:
            if pf in deferred_fields:
                continue
            if pf in effective_mandatory and pf not in required_ordered:
                required_ordered.append(pf)
        for mf in effective_mandatory:
            if mf in deferred_fields:
                continue
            if mf not in required_ordered:
                required_ordered.append(mf)
        for hyp_field in (medium_confidence_proposals or {}):
            if hyp_field in INMUEBLE_MAPPABLE_FIELDS and hyp_field not in required_ordered and hyp_field not in deferred_fields:
                required_ordered.append(hyp_field)

        still_missing = [f for f in required_ordered if getattr(inm, f, None) in (None, "")]
        doc_candidates = self.find_document_candidates_in_same_case(expediente, still_missing)
        rejected_set = set(expediente.rejected_field_proposals)
        med_proposals = medium_confidence_proposals or {}

        tramite_label = (
            expediente.disparador
            or (expediente.familia_label if expediente.familia != FamiliaEdificacion.NO_CLASIFICADA else "este expediente")
        )

        requests: list[PendingFieldRequest] = []
        approval_messages: list[ChatMessage] = []

        for fname in still_missing:
            spec = FIELD_SPECS.get(
                fname,
                {
                    "label": fname.replace("_", " ").capitalize(),
                    "question": f"¿Puedes facilitarme el dato de **{fname.replace('_', ' ')}**?",
                    "agent": "CaseOrchestratorAgent",
                    "reason": "Dato necesario para completar el expediente.",
                    "doc_hint": "",
                },
            )
            prev = prev_by_field.get(fname)

            if fname in doc_candidates:
                prop_val, prop_src = doc_candidates[fname]
                already_notified = bool(
                    prev
                    and prev.awaiting_approval
                    and prev.notified_in_chat
                    and prev.proposed_value == prop_val
                    and prev.proposed_source == prop_src
                )
                approval_question = (
                    f"Para el trámite **{tramite_label}**, necesito **{spec['label']}** y he identificado "
                    f"esta información en `{prop_src}` como **{prop_val}**. "
                    f"¿Confirmas que es válida y la incorporo al expediente?"
                )
                req = PendingFieldRequest(
                    field_name=fname,
                    label=spec["label"],
                    question=approval_question,
                    requested_by_agent=spec["agent"],
                    reason=spec["reason"],
                    doc_hint=f"Detectado en `{prop_src}` (mismo expediente).",
                    awaiting_approval=True,
                    proposed_value=prop_val,
                    proposed_source=prop_src,
                    notified_in_chat=True,
                )
                requests.append(req)

                if not already_notified:
                    approval_messages.append(
                        ChatMessage(
                            role="assistant",
                            content=approval_question,
                            quick_actions=[
                                {
                                    "label": f"Sí, incorporar {spec['label']}",
                                    "action": f"approve_field:{fname}",
                                },
                                {
                                    "label": "No, indicar otro valor",
                                    "action": f"reject_field:{fname}",
                                },
                            ],
                            agents_invoked=[spec["agent"]],
                        )
                    )
            elif fname in med_proposals:
                prop_val, prop_src, prop_reason = med_proposals[fname]
                if _proposal_key(fname, prop_src, prop_val) not in rejected_set:
                    reason_prefix = f"Por {prop_reason}, asumo" if prop_reason else "Asumo"
                    approval_question = (
                        f"{reason_prefix} **{_inline_label(spec['label'])}** como **{prop_val}**. "
                        "¿Es correcto o prefieres indicar otro valor?"
                    )
                    requests.append(
                        PendingFieldRequest(
                            field_name=fname,
                            label=spec["label"],
                            question=approval_question,
                            requested_by_agent=spec["agent"],
                            reason=prop_reason or spec["reason"],
                            doc_hint=f"Inferido ({prop_src}).",
                            awaiting_approval=True,
                            proposed_value=prop_val,
                            proposed_source=prop_src,
                            notified_in_chat=True,
                        )
                    )
                    continue
            else:
                prev_asks = prev.ask_count if prev else 0
                prev_deferred = prev.deferred if prev else False
                if prev_top_field == fname and not prev_deferred:
                    prev_asks += 1
                # Regla anti-bucle: si se preguntó >= 2 veces seguidas sin respuesta, diferirlo al final
                is_deferred = prev_deferred or (prev_asks >= 2 and len(still_missing) > 1)
                requests.append(
                    PendingFieldRequest(
                        field_name=fname,
                        label=spec["label"],
                        question=spec["question"],
                        requested_by_agent=spec["agent"],
                        reason=spec["reason"],
                        doc_hint=spec.get("doc_hint") or None,
                        awaiting_approval=False,
                        ask_count=prev_asks,
                        deferred=is_deferred,
                    )
                )

        # Priorizar: 1) aprobaciones pendientes, 2) campos activos no diferidos, 3) diferidos por anti-bucle
        requests.sort(key=lambda r: (0 if r.awaiting_approval else 1, 1 if r.deferred else 0))
        expediente.pending_field_requests = requests
        return requests, approval_messages

    def format_interactive_summary(
        self,
        expediente: Expediente,
        *,
        newly_saved: list[tuple[str, Any]],
        approved_proposals: list[tuple[str, Any, str]],
        rejected_proposals: list[tuple[str, Any, str]],
        max_suggestions: int = 3,
    ) -> list[str]:
        """Sugiere de forma concisa hasta 2-3 datos que el usuario puede facilitar para avanzar,
        sin informar de pasos internos ni actualizaciones de BD."""
        _ = (newly_saved, approved_proposals, rejected_proposals)
        lines: list[str] = []

        # Priorizar candidatos detectados en documentos (consolidados en un único bloque, máx. 2-3)
        approval_pending = [r for r in expediente.pending_field_requests if r.awaiting_approval]
        if approval_pending:
            approval_text = format_approval_candidates_suggestion(
                expediente.pending_field_requests,
                max_items=max_suggestions,
            )
            if approval_text:
                lines.append(approval_text)
        else:
            suggestion = format_missing_data_suggestion(
                expediente.pending_field_requests,
                max_items=max_suggestions,
            )
            if suggestion:
                lines.append(suggestion)

        return lines


# ============================================================================
# Paso 4: Integrar catalog.yaml + canonical_registry para campos requeridos
# ============================================================================

def get_required_fields_for_certificate_type(certificate_type: str = "CEE_EXISTENTE") -> list[str]:
    """Obtiene los campos requeridos para un tipo de certificado desde catalog.yaml.
    
    Este método reemplazará la lista hardcodeada PRIORITY_ORDER.
    Por ahora usa un fallback a PRIORITY_ORDER.
    
    TODO: Implementar lectura dinámica de packs/certificates/catalog.yaml
    """
    # Fallback a PRIORITY_ORDER por ahora
    return PRIORITY_ORDER



def _determine_current_phase(expediente):
    """Determina la fase actual del expediente (intake | visita | cierre)."""
    from core.models.expediente import EstadoExpediente
    estado = expediente.estado
    if estado == EstadoExpediente.RECOPILACION_DOCUMENTAL:
        return "intake"
    elif estado == EstadoExpediente.PENDIENTE_REVISION_TECNICA:
        return "visita"
    else:
        return "cierre"


def _filter_by_phase_then_order(fields, expediente, registry, defer_cierre=True):
    """Filtra campos para la fase actual, opcionalmente diferiendo fase 'cierre'.
    Si defer_cierre=True, NO incluye inspection_date hasta que no queden pendientes de fases anteriores.
    """
    result = []
    cierre_fields = []
    for field in fields:
        field_def = registry.get_field(field) if hasattr(registry, "get_field") else None
        field_phase = field_def.get("phase", "intake") if field_def else "intake"
        if defer_cierre and field_phase == "cierre":
            cierre_fields.append(field)
        else:
            result.append(field)
    if defer_cierre and not result:
        result.extend(cierre_fields)
    return result
