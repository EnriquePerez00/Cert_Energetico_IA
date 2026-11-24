"""Esquema canónico del Expediente CEE (v1) — independiente de CC.AA. y municipio."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional
from uuid import uuid4

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class FamiliaEdificacion(str, Enum):
    A_VIVIENDA_EXISTENTE = "A"
    B_OBRA_NUEVA = "B"
    C_REFORMA_AMPLIACION = "C"
    D_EDIFICIO_PUBLICO_250 = "D"
    E_PUBLICA_CONCURRENCIA_500 = "E"
    F_EDIFICIO_ITE = "F"
    NO_CLASIFICADA = "UNCLASSIFIED"


FAMILIA_LABELS: dict[FamiliaEdificacion, str] = {
    FamiliaEdificacion.A_VIVIENDA_EXISTENTE: "Familia A · Vivienda existente (venta/alquiler)",
    FamiliaEdificacion.B_OBRA_NUEVA: "Familia B · Obra nueva",
    FamiliaEdificacion.C_REFORMA_AMPLIACION: "Familia C · Reforma / ampliación mayor",
    FamiliaEdificacion.D_EDIFICIO_PUBLICO_250: "Familia D · Edificio público >250 m²",
    FamiliaEdificacion.E_PUBLICA_CONCURRENCIA_500: "Familia E · Privado pública concurrencia >500 m²",
    FamiliaEdificacion.F_EDIFICIO_ITE: "Familia F · Edificio sujeto a ITE / equivalente",
    FamiliaEdificacion.NO_CLASIFICADA: "Pendiente de clasificación",
}


class EstadoExpediente(str, Enum):
    RECOPILACION_DOCUMENTAL = "Recopilación documental"
    PENDIENTE_REVISION_TECNICA = "Pendiente visita/revisión técnica"
    LISTO_PARA_REGISTRO = "Listo para registro"
    EN_TRAMITACION_ICAEN = "En tramitación ICAEN"
    REGISTRADO_ETIQUETA_EMITIDA = "Registrado / Etiqueta emitida"
    REQUIERE_SUBSANACION = "Requiere subsanación"


class EstadoFase(str, Enum):
    PENDIENTE = "pendiente"
    EN_CURSO = "en_curso"
    COMPLETADA = "completada"
    BLOQUEADA = "bloqueada"


class EstadoValidacionDoc(str, Enum):
    VALIDO = "Válido"
    INCOMPLETO = "Incompleto"
    INCONSISTENTE = "Inconsistente"
    PENDIENTE = "Pendiente"


class TipoDocumento(str, Enum):
    CATASTRO = "catastro"
    RECIBO_IBI = "recibo_ibi"
    ESCRITURA_NOTA_SIMPLE = "escritura_nota_simple"
    PLANO = "plano"
    FACTURA_ENERGIA = "factura_energia"
    FICHA_EQUIPO_FOTO = "ficha_equipo_foto"
    FOTO_PLACA_CALDERA_ACS = "foto_placa_caldera_acs"
    FOTO_PLACA_CLIMA = "foto_placa_clima"
    FOTO_VENTANA_ENVOLVENTE = "foto_ventana_envolvente"
    FOTO_FACHADA_SALON = "foto_fachada_salon"
    XML_CEE = "xml_cee"
    PDF_CEE = "pdf_cee"
    JUSTIFICANTE_TASA = "justificante_tasa"
    REPRESENTACION_TITULARIDAD = "representacion_titularidad"
    DECLARACION_REPRESENTACION = "declaracion_representacion"
    JUSTIFICANTE_REGISTRO_ICAEN = "justificante_registro_icaen"
    ETIQUETA_OFICIAL = "etiqueta_oficial"
    INFORME_CLIENTE = "informe_cliente"
    ITE_INFORME = "ite_informe"
    LICENCIA_OBRAS = "licencia_obras"
    CEDULA_HABITABILIDAD = "cedula_habitabilidad"
    CERTIFICADO_AMIANTO = "certificado_amianto"
    OTRO = "otro"


class SeveridadHallazgo(str, Enum):
    INFO = "info"
    ADVERTENCIA = "advertencia"
    CRITICO = "critico"


class EquipoTermico(BaseModel):
    """Equipo térmico identificado (caldera, termo, split, bomba de calor, etc.)."""

    tipo_equipo: str = Field(
        ..., description="caldera | termo_electrico | calentador | bomba_calor_split | aerotermia | conductos | radiadores | otro"
    )
    servicio: str = Field(
        default="calefaccion_acs", description="acs | calefaccion | refrigeracion | calefaccion_acs | climatizacion"
    )
    marca: Optional[str] = None
    modelo: Optional[str] = None
    potencia_nominal_kw: Optional[float] = None
    combustible: Optional[str] = None
    tecnologia: Optional[str] = Field(
        default=None, description="condensacion | atmosferica | estanca | inverter | resistencia_electrica"
    )
    anio_instalacion: Optional[int] = None
    source: str = "chat"
    source_doc_id: Optional[str] = None


class ProvenanceValue(BaseModel):
    """Dato estructurado con origen, fecha, confianza y estado de validación."""

    value: Any
    source: str = Field(..., description="Origen del dato (ej. chat, doc:catastro, api:catastro, technician)")
    updated_at: str = Field(default_factory=utc_now_iso)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    validated: bool = Field(default=False)
    needs_confirmation: bool = Field(default=False)
    confirmation_question: Optional[str] = None
    previous_values: list[dict[str, Any]] = Field(default_factory=list)


def infer_normativa_termica(anio_construccion: Optional[int]) -> Optional[str]:
    """Determina la normativa térmica aplicable por defecto en CE3X según el año de construcción."""
    if anio_construccion is None:
        return None
    if anio_construccion < 1981:
        return "Anterior a NBE-CT-79 (sin exigencia térmica)"
    if anio_construccion < 2007:
        return "NBE-CT-79"
    if anio_construccion < 2014:
        return "CTE DB-HE 2006"
    if anio_construccion < 2020:
        return "CTE DB-HE 2013"
    return "CTE DB-HE 2019"


class InmuebleData(BaseModel):
    """Datos estructurados del inmueble en 4 bloques CEE con trazabilidad por campo."""

    # Bloque 1: Administrativo e identificación
    direccion: Optional[str] = None
    escalera_piso_puerta: Optional[str] = None
    municipio: str = "Barcelona"
    ccaa: str = "ES-CT"
    codigo_postal: Optional[str] = None
    referencia_catastral: Optional[str] = None
    titular_nombre: Optional[str] = None
    titular_nif: Optional[str] = None
    motivo_solicitud: Optional[str] = Field(
        default=None, description="venta | alquiler | obra_nueva | reforma | ite | uso_publico"
    )
    tramita_tercero: bool = Field(
        default=False, description="True si presenta el expediente un representante distinto del titular"
    )
    representante_autorizado: Optional[str] = None
    representante_nif: Optional[str] = None

    # Bloque 2: Geometría y características generales
    superficie_util_m2: Optional[float] = None
    superficie_construida_m2: Optional[float] = None
    altura_libre_m: Optional[float] = None
    anio_construccion: Optional[int] = None
    normativa_termica_aplicable: Optional[str] = None
    orientacion: Optional[str] = Field(default=None, description="N | S | E | O | NE | NO | SE | SO")
    posicion_en_bloque: Optional[str] = Field(
        default=None, description="planta_intermedia | bajo | atico | unifamiliar"
    )
    plantas_sobre_rasante: Optional[int] = None
    coordenadas_geo: Optional[str] = None
    croquis_catastral_url: Optional[str] = None
    uso_principal: Optional[str] = None

    # Bloque 3: Envolvente térmica (huecos y cerramientos)
    sistema_constructivo: Optional[str] = None
    tipo_ventanas: Optional[str] = Field(
        default=None, description="madera | aluminio_sin_rpt | aluminio_con_rpt | pvc"
    )
    tipo_vidrio: Optional[str] = Field(
        default=None, description="simple | doble_climalit | doble_bajo_emisivo | triple"
    )
    protecciones_solares: Optional[str] = Field(
        default=None, description="persianas_con_cajon | persianas | toldos | lamas | sin_proteccion"
    )

    # Bloque 4: Instalaciones térmicas (energía y consumos)
    sistema_acs: Optional[str] = None
    sistema_calefaccion: Optional[str] = None
    sistema_refrigeracion: Optional[str] = None
    sistema_climatizacion: Optional[str] = None
    equipos_termicos: list[EquipoTermico] = Field(default_factory=list)

    # Flags registrales y municipales
    objeto_registral: str = Field(default="unidad", description="unidad | edificio | ampliacion")
    catalogacion_patrimonial: bool = False
    vinculado_licencia_obras: bool = False
    sujeto_ite: bool = False
    campos_provenance: dict[str, ProvenanceValue] = Field(default_factory=dict)

    def set_field_with_provenance(
        self,
        field_name: str,
        value: Any,
        source: str,
        confidence: float = 0.85,
        validated: bool = False,
        needs_confirmation: bool = False,
        confirmation_question: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """Actualiza un campo respetando la regla de pizarra compartida.

        Si ya existe un valor distinto, registra el historial y devuelve un dict de conflicto
        para que ConsistencyAuditorAgent lo evalúe, sin sobrescribir silenciosamente datos validados.
        """
        existing = self.campos_provenance.get(field_name)
        conflict: Optional[dict[str, Any]] = None

        if existing is not None and existing.value != value:
            conflict = {
                "field": field_name,
                "existing_value": existing.value,
                "existing_source": existing.source,
                "new_value": value,
                "new_source": source,
            }
            if existing.validated and not validated:
                # Regla de coordinación: ningún agente sobrescribe datos validados
                existing.previous_values.append(
                    {
                        "proposed_value": value,
                        "source": source,
                        "timestamp": utc_now_iso(),
                        "confidence": confidence,
                        "rejected_because_validated": True,
                    }
                )
                return conflict

            history = list(existing.previous_values)
            history.append(
                {
                    "value": existing.value,
                    "source": existing.source,
                    "updated_at": existing.updated_at,
                    "confidence": existing.confidence,
                }
            )
            self.campos_provenance[field_name] = ProvenanceValue(
                value=value,
                source=source,
                confidence=confidence,
                validated=validated,
                needs_confirmation=needs_confirmation,
                confirmation_question=confirmation_question,
                previous_values=history,
            )
        else:
            self.campos_provenance[field_name] = ProvenanceValue(
                value=value,
                source=source,
                confidence=confidence,
                validated=validated,
                needs_confirmation=needs_confirmation,
                confirmation_question=confirmation_question,
            )

        if hasattr(self, field_name):
            setattr(self, field_name, value)
        if field_name == "anio_construccion" and isinstance(value, int):
            norm = infer_normativa_termica(value)
            if norm:
                self.normativa_termica_aplicable = norm
        if field_name == "sistema_calefaccion" and value and not self.sistema_climatizacion:
            self.sistema_climatizacion = str(value)
        return conflict

    def mark_field_needs_confirmation(self, field_name: str, question: str) -> None:
        """Marca un campo como 'requiere confirmación' sin bloquear/fallar el pipeline."""
        prov = self.campos_provenance.get(field_name)
        if prov is None:
            prov = ProvenanceValue(
                value=getattr(self, field_name, None),
                source="audit",
                confidence=0.5,
                needs_confirmation=True,
                confirmation_question=question,
            )
            self.campos_provenance[field_name] = prov
        else:
            prov.needs_confirmation = True
            prov.confirmation_question = question

    def add_or_update_equipo(self, equipo: EquipoTermico) -> None:
        """Registra o actualiza un equipo térmico evitando duplicados exactos."""
        for idx, existing in enumerate(self.equipos_termicos):
            if (
                existing.tipo_equipo == equipo.tipo_equipo
                and existing.servicio == equipo.servicio
                and (not existing.modelo or not equipo.modelo or existing.modelo == equipo.modelo)
            ):
                self.equipos_termicos[idx] = equipo
                return
        self.equipos_termicos.append(equipo)

    def get_vivienda_blocks_status(self) -> list[dict[str, Any]]:
        """Calcula el estado de completitud de los 4 bloques mínimos de CEE de vivienda."""
        blocks = [
            {
                "id": "bloque_1_administrativo",
                "title": "1. Administrativo e identificación",
                "fields": [
                    ("direccion", "Dirección completa", self.direccion),
                    ("referencia_catastral", "Referencia catastral (20 chars)", self.referencia_catastral),
                    ("titular_nombre", "Titular (nombre)", self.titular_nombre),
                    ("titular_nif", "Titular (NIF/NIE)", self.titular_nif),
                    ("motivo_solicitud", "Motivo (venta/alquiler)", self.motivo_solicitud),
                ],
            },
            {
                "id": "bloque_2_geometria",
                "title": "2. Geometría y características",
                "fields": [
                    ("superficie_util_m2", "Superficie útil (m²)", self.superficie_util_m2),
                    ("altura_libre_m", "Altura libre promedio (m)", self.altura_libre_m),
                    ("anio_construccion", "Año de construcción", self.anio_construccion),
                    ("orientacion", "Orientación", self.orientacion),
                    ("posicion_en_bloque", "Posición en bloque", self.posicion_en_bloque),
                ],
            },
            {
                "id": "bloque_3_envolvente",
                "title": "3. Envolvente térmica",
                "fields": [
                    ("sistema_constructivo", "Cerramientos exteriores", self.sistema_constructivo),
                    ("tipo_ventanas", "Tipo de ventanas", self.tipo_ventanas),
                    ("tipo_vidrio", "Tipo de vidrio", self.tipo_vidrio),
                    ("protecciones_solares", "Persianas / toldos", self.protecciones_solares),
                ],
            },
            {
                "id": "bloque_4_instalaciones",
                "title": "4. Instalaciones térmicas",
                "fields": [
                    ("sistema_acs", "Agua Caliente Sanitaria (ACS)", self.sistema_acs),
                    ("sistema_calefaccion", "Calefacción", self.sistema_calefaccion or self.sistema_climatizacion),
                    ("sistema_refrigeracion", "Refrigeración", self.sistema_refrigeracion),
                    ("equipos_termicos", "Placa / datos de equipo", len(self.equipos_termicos) or None),
                ],
            },
        ]
        result: list[dict[str, Any]] = []
        for b in blocks:
            items = []
            filled = 0
            needs_confirm = 0
            for key, label, val in b["fields"]:
                prov = self.campos_provenance.get(key)
                is_present = val is not None and val != ""
                if is_present:
                    filled += 1
                is_confirm = bool(prov and prov.needs_confirmation)
                if is_confirm:
                    needs_confirm += 1
                items.append(
                    {
                        "key": key,
                        "label": label,
                        "value": val,
                        "present": is_present,
                        "source": prov.source if prov else None,
                        "needs_confirmation": is_confirm,
                        "confirmation_question": prov.confirmation_question if prov else None,
                    }
                )
            total = len(items)
            result.append(
                {
                    "id": b["id"],
                    "title": b["title"],
                    "filled": filled,
                    "total": total,
                    "pct": int((filled / total) * 100) if total else 0,
                    "needs_confirmation_count": needs_confirm,
                    "items": items,
                }
            )
        return result


class Documento(BaseModel):
    id: str = Field(default_factory=lambda: f"doc-{uuid4().hex[:8]}")
    filename: str
    doc_type: TipoDocumento = TipoDocumento.OTRO
    mime_type: str = "application/octet-stream"
    file_path: Optional[str] = None
    size_bytes: int = 0
    sha256: Optional[str] = None
    uploaded_at: str = Field(default_factory=utc_now_iso)
    validation_status: EstadoValidacionDoc = EstadoValidacionDoc.PENDIENTE
    extracted_fields: dict[str, Any] = Field(default_factory=dict)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    summary: str = ""
    notes: list[str] = Field(default_factory=list)


class FaseTramite(BaseModel):
    code: str
    title: str
    status: EstadoFase = EstadoFase.PENDIENTE
    description: str = ""
    blockers: list[str] = Field(default_factory=list)
    completed_at: Optional[str] = None


class HallazgoAuditoria(BaseModel):
    id: str = Field(default_factory=lambda: f"aud-{uuid4().hex[:8]}")
    severity: SeveridadHallazgo
    category: str
    title: str
    description: str
    field_path: Optional[str] = None
    sources_involved: list[str] = Field(default_factory=list)
    status: str = Field(default="abierto", description="abierto | resuelto | aceptado")
    resolution_note: Optional[str] = None
    created_at: str = Field(default_factory=utc_now_iso)


class ReglaTerritorial(BaseModel):
    id: str
    scope: str = Field(..., description="estatal | autonomica | municipal")
    jurisdiction_code: str
    title: str
    description: str
    mandatory: bool = True
    category: str = "normativa"
    status: str = Field(default="pendiente", description="pendiente | cumplida | alerta | no_aplica")


class ChecklistItem(BaseModel):
    id: str
    category: str
    label: str
    required: bool = True
    completed: bool = False
    notes: str = ""


class TechnicalMeasure(BaseModel):
    title: str
    category: str
    estimated_saving_pct: float
    estimated_cost_eur: float
    payback_years: Optional[float] = None
    priority: str = "media"
    justification: str


class TechnicalDraft(BaseModel):
    climate_zone: str = "C2"  # Barcelona por defecto (CTE DB-HE)
    software_target: str = "CE3X"
    envelope_summary: str = ""
    installations_summary: str = ""
    estimated_rating: Optional[str] = None
    primary_energy_kwh_m2: Optional[float] = None
    co2_kg_m2: Optional[float] = None
    recommended_measures: list[TechnicalMeasure] = Field(default_factory=list)
    usage_recommendations: list[str] = Field(default_factory=list)
    ready_for_simulation: bool = False
    technician_validated: bool = False
    technician_name: Optional[str] = None
    technician_collegiate_no: Optional[str] = None
    inspection_date: Optional[str] = None
    technician_notes: Optional[str] = None


class SignatureEvidence(BaseModel):
    """Evidencia criptográfica y de trazabilidad de la firma electrónica del CEE."""

    provider: str = Field(
        default="autofirma_local",
        description="autofirma_local | pades_upload | signaturit | hitl_manual",
    )
    status: str = Field(
        default="pendiente",
        description="pendiente | solicitada | firmada_verificada | invalida | alterada_post_firma",
    )
    signature_level: str = Field(
        default="QES_PAdES",
        description="QES_PAdES | AES_REPRESENTACION",
    )
    signer_name: Optional[str] = None
    signer_nif: Optional[str] = None
    issuer: Optional[str] = None
    signed_at: Optional[str] = None
    pdf_doc_id: Optional[str] = None
    pdf_sha256: Optional[str] = None
    pades_valid: bool = False
    modified_after_signing: bool = False
    verifier_engine: str = "structural_pades"
    verification_notes: list[str] = Field(default_factory=list)
    external_request_id: Optional[str] = None


class FilingPackage(BaseModel):
    connector_id: str = "es-ct-icaen"
    portal_name: str = "ICAEN — Tràmits gencat (Catalunya)"
    object_type: str = "unidad"
    fee_amount_eur: float = 0.0
    fee_description: str = ""
    fee_status: str = Field(default="pendiente", description="pendiente | confirmada_usuario | pagada")
    xml_present: bool = False
    pdf_present: bool = False
    xml_pdf_consistent: bool = False
    representation_verified: bool = False
    technician_signed: bool = False
    signature_evidence: Optional[SignatureEvidence] = None
    attachments_valid: bool = True
    ready_to_file: bool = False
    blocking_reasons: list[str] = Field(default_factory=list)
    submission_reference: Optional[str] = None
    label_code: Optional[str] = None
    subsanacion_required: bool = False
    subsanacion_reason: Optional[str] = None
    checklist: list[ChecklistItem] = Field(default_factory=list)


class ChatMessage(BaseModel):
    id: str = Field(default_factory=lambda: f"msg-{uuid4().hex[:8]}")
    role: str = Field(..., description="user | assistant | system | technician")
    content: str
    timestamp: str = Field(default_factory=utc_now_iso)
    attachments: list[str] = Field(default_factory=list)
    quick_actions: list[dict[str, str]] = Field(default_factory=list)
    agents_invoked: list[str] = Field(default_factory=list)


class AgentTraceEvent(BaseModel):
    id: str = Field(default_factory=lambda: f"trc-{uuid4().hex[:8]}")
    agent_name: str
    action: str
    summary: str
    timestamp: str = Field(default_factory=utc_now_iso)
    details: dict[str, Any] = Field(default_factory=dict)


def default_fases() -> list[FaseTramite]:
    return [
        FaseTramite(
            code="F1_ALTA_CLASIFICACION",
            title="1. Alta y clasificación normativa",
            status=EstadoFase.EN_CURSO,
            description="Identificación de familia de edificación (A–F), disparador y normativa estatal/autonómica/municipal.",
        ),
        FaseTramite(
            code="F2_INGESTA_AUDITORIA",
            title="2. Recopilación documental y auditoría",
            status=EstadoFase.PENDIENTE,
            description="Extracción de datos de Catastro, escrituras, planos, facturas y fotos; detección de inconsistencias.",
        ),
        FaseTramite(
            code="F3_BORRADOR_TECNICO_HITL",
            title="3. Borrador técnico y visita/revisión (HITL)",
            status=EstadoFase.PENDIENTE,
            description="Preparación de parámetros de cálculo, medidas de mejora y validación presencial por técnico competente.",
        ),
        FaseTramite(
            code="F4_CASUISTICA_REGISTRO",
            title="4. Casuística, tasa y firma (HITL)",
            status=EstadoFase.PENDIENTE,
            description="Verificación XML–PDF, legitimación, confirmación de tasa ICAEN y firma electrónica del técnico.",
        ),
        FaseTramite(
            code="F5_TRAMITACION_ETIQUETA",
            title="5. Registro ICAEN y emisión de etiqueta",
            status=EstadoFase.PENDIENTE,
            description="Envío a sede autonómica, gestión de eventuales subsanaciones y emisión de justificante + etiqueta.",
        ),
    ]


class Expediente(BaseModel):
    """Modelo canónico único del expediente CEE (schemas/expediente.v1.json)."""

    schema_version: str = "1.0.0"
    id: str = Field(default_factory=lambda: f"EXP-{uuid4().hex[:6].upper()}")
    titulo: str = "Nuevo expediente CEE"
    persona_rol: str = Field(
        default="propietario",
        description="propietario | gestor | tecnico",
    )
    familia: FamiliaEdificacion = FamiliaEdificacion.NO_CLASIFICADA
    disparador: Optional[str] = None
    estado: EstadoExpediente = EstadoExpediente.RECOPILACION_DOCUMENTAL
    inmueble: InmuebleData = Field(default_factory=InmuebleData)
    fases: list[FaseTramite] = Field(default_factory=default_fases)
    documentos: list[Documento] = Field(default_factory=list)
    reglas_activas: list[ReglaTerritorial] = Field(default_factory=list)
    alertas_municipales: list[str] = Field(default_factory=list)
    hallazgos_auditoria: list[HallazgoAuditoria] = Field(default_factory=list)
    borrador_tecnico: TechnicalDraft = Field(default_factory=TechnicalDraft)
    paquete_registro: FilingPackage = Field(default_factory=FilingPackage)
    next_action: str = "Indica la dirección, tipo de inmueble y motivo del certificado (venta, alquiler, obra nueva, reforma, ITE o uso público)."
    mensajes: list[ChatMessage] = Field(default_factory=list)
    trazas_agentes: list[AgentTraceEvent] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)

    @property
    def familia_label(self) -> str:
        return FAMILIA_LABELS.get(self.familia, self.familia.value)

    @property
    def vigencia_max_anos(self) -> int:
        """Vigencia legal RD 390/2021: 10 años general; 5 años si calificación energética es G."""
        if (self.borrador_tecnico.estimated_rating or "").strip().upper() == "G":
            return 5
        return 10

    @property
    def progreso_pct(self) -> int:
        if not self.fases:
            return 0
        done = sum(1 for f in self.fases if f.status == EstadoFase.COMPLETADA)
        in_prog = sum(1 for f in self.fases if f.status == EstadoFase.EN_CURSO)
        return min(100, int(((done + 0.4 * in_prog) / len(self.fases)) * 100))

    @property
    def hallazgos_criticos_abiertos(self) -> list[HallazgoAuditoria]:
        return [
            h
            for h in self.hallazgos_auditoria
            if h.severity == SeveridadHallazgo.CRITICO and h.status == "abierto"
        ]

    @property
    def campos_requieren_confirmacion(self) -> list[dict[str, Any]]:
        pending: list[dict[str, Any]] = []
        for field_name, prov in self.inmueble.campos_provenance.items():
            if prov.needs_confirmation:
                pending.append(
                    {
                        "field": field_name,
                        "value": prov.value,
                        "source": prov.source,
                        "question": prov.confirmation_question
                        or f"Confirma el valor de '{field_name}' ({prov.value}).",
                    }
                )
        return pending

    @property
    def vivienda_blocks(self) -> list[dict[str, Any]]:
        return self.inmueble.get_vivienda_blocks_status()

    @property
    def guided_photo_checklist(self) -> list[dict[str, Any]]:
        """Estado de la sesión fotográfica guiada de 2 minutos (4 fotos clave)."""
        present_types = {d.doc_type for d in self.documentos}
        has_generic_eq = TipoDocumento.FICHA_EQUIPO_FOTO in present_types
        return [
            {
                "id": "foto_1_caldera_acs",
                "doc_type": TipoDocumento.FOTO_PLACA_CALDERA_ACS.value,
                "title": "Foto 1 · Placa de caldera o termo eléctrico",
                "hint": "Debajo o en un lateral del equipo (marca, modelo, kW, combustible).",
                "completed": (
                    TipoDocumento.FOTO_PLACA_CALDERA_ACS in present_types
                    or (has_generic_eq and bool(self.inmueble.sistema_acs or self.inmueble.sistema_calefaccion))
                ),
            },
            {
                "id": "foto_2_clima",
                "doc_type": TipoDocumento.FOTO_PLACA_CLIMA.value,
                "title": "Foto 2 · Placa de aire acondicionado / split",
                "hint": "Pegatina en unidad interior o compresor exterior.",
                "completed": (
                    TipoDocumento.FOTO_PLACA_CLIMA in present_types
                    or bool(self.inmueble.sistema_refrigeracion)
                ),
            },
            {
                "id": "foto_3_ventana",
                "doc_type": TipoDocumento.FOTO_VENTANA_ENVOLVENTE.value,
                "title": "Foto 3 · Detalle de ventana representativa",
                "hint": "Esquina del marco para ver material/RPT, perfil de doble vidrio y cajón de persiana.",
                "completed": (
                    TipoDocumento.FOTO_VENTANA_ENVOLVENTE in present_types
                    or bool(self.inmueble.tipo_ventanas and self.inmueble.tipo_vidrio)
                ),
            },
            {
                "id": "foto_4_fachada_salon",
                "doc_type": TipoDocumento.FOTO_FACHADA_SALON.value,
                "title": "Foto 4 · Vista general de salón o fachada/balcón",
                "hint": "Permite verificar cerramientos, altura libre, persianas/toldos y orientación.",
                "completed": TipoDocumento.FOTO_FACHADA_SALON in present_types,
            },
        ]
