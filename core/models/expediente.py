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


class TipologiaEdificatoria(str, Enum):
    """Matriz de tipología edificatoria integral (foco Cataluña)."""

    VIVIENDA_UNIFAMILIAR_NUEVA = "VIVIENDA_UNIFAMILIAR_NUEVA"
    VIVIENDA_REFORMA_PISO = "VIVIENDA_REFORMA_PISO"
    BLOQUE_VIVIENDAS_PLURIFAMILIAR = "BLOQUE_VIVIENDAS_PLURIFAMILIAR"
    EDIFICIO_OFICINAS_TERCIARIO = "EDIFICIO_OFICINAS_TERCIARIO"
    VIVIENDA_PUBLICA_HPO = "VIVIENDA_PUBLICA_HPO"
    NO_CLASIFICADA = "UNCLASSIFIED"


TIPOLOGIA_LABELS: dict[TipologiaEdificatoria, str] = {
    TipologiaEdificatoria.VIVIENDA_UNIFAMILIAR_NUEVA: "Vivienda Individual (Unifamiliar aislada o adosada)",
    TipologiaEdificatoria.VIVIENDA_REFORMA_PISO: "Vivienda Individual (Reforma / Piso en bloque)",
    TipologiaEdificatoria.BLOQUE_VIVIENDAS_PLURIFAMILIAR: "Bloque de Viviendas (Residencial Plurifamiliar)",
    TipologiaEdificatoria.EDIFICIO_OFICINAS_TERCIARIO: "Edificio de Oficinas / Terciario (Administrativo / Comercial)",
    TipologiaEdificatoria.VIVIENDA_PUBLICA_HPO: "Vivienda Pública / Protegida (Promoción HPO / VPO)",
    TipologiaEdificatoria.NO_CLASIFICADA: "Tipología pendiente de clasificar",
}


class ModuloActuacionCode(str, Enum):
    """Catálogo consolidado de 12 módulos de actuaciones técnicas independientes."""

    MOD_01_ESTRUCTURA_ENVOLVENTE = "MOD-01"
    MOD_02_ACONDICIONAMIENTO_INTERIOR = "MOD-02"
    MOD_03_SEGURIDAD_VIA_PUBLICA = "MOD-03"
    MOD_04_INFRAESTRUCTURA_ELECTRICA = "MOD-04"
    MOD_05_TELECOMUNICACIONES_ICT = "MOD-05"
    MOD_06_CLIMATIZACION_GAS = "MOD-06"
    MOD_07_AGUA_SANEAMIENTO_PCI = "MOD-07"
    MOD_08_APARATOS_ELEVADORES = "MOD-08"
    MOD_09_ACTIVIDAD_MEDIO_AMBIENTE = "MOD-09"
    MOD_10_EFICIENCIA_HABITABILIDAD_ITE = "MOD-10"
    MOD_11_REGULARIZACION_CATASTRAL_NOTARIAL = "MOD-11"
    MOD_12_VIVIENDA_PROTEGIDA_HPO = "MOD-12"


class FaseTemporalActuacion(str, Enum):
    EX_ANTE = "EX_ANTE"
    EX_POST = "EX_POST"
    AMBAS = "AMBAS"


class ActuacionModuloStatus(BaseModel):
    """Estado de un módulo de actuación técnica (MOD-01..MOD-12) dentro del expediente."""

    module_code: str = Field(..., description="MOD-01 a MOD-12")
    title: str
    short_title: str = ""
    phase: FaseTemporalActuacion = FaseTemporalActuacion.AMBAS
    mandatory: bool = True
    ex_ante_summary: Optional[str] = None
    ex_post_summary: Optional[str] = None
    ex_ante_status: str = Field(
        default="pendiente",
        description="no_aplica | pendiente | en_curso | completado | bloqueado",
    )
    ex_post_status: str = Field(
        default="pendiente",
        description="no_aplica | pendiente | en_curso | completado | bloqueado",
    )
    competent_technicians: list[str] = Field(default_factory=list)
    authorities: list[str] = Field(default_factory=list)
    regulations: list[str] = Field(default_factory=list)
    completed_procedures: list[str] = Field(default_factory=list)
    pending_procedures: list[str] = Field(default_factory=list)


class BloqueoSecuencialStatus(BaseModel):
    """Estado de evaluación de uno de los 4 bloqueos críticos entre subprocesos técnicos."""

    id: str
    title: str
    description: str
    target_module: str
    target_phase: str
    gate_action: str
    blocked: bool = True
    missing_prerequisites: list[str] = Field(default_factory=list)
    satisfied_prerequisites: list[str] = Field(default_factory=list)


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
    LISTO_PARA_PRESENTACION_MCP = "Listo para presentación MCP"
    EN_TRAMITACION_ICAEN = "En tramitación ICAEN"
    REGISTRADO_ETIQUETA_EMITIDA = "Registrado / Etiqueta emitida"
    REQUIERE_SUBSANACION = "Requiere subsanación"
    NO_SUJETO_EXENTO = "No sujeto / Exento (Art. 3.2 RD 390/2021)"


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
    ACTA_VISITA = "acta_visita"
    REPRESENTACION_TITULARIDAD = "representacion_titularidad"
    DECLARACION_REPRESENTACION = "declaracion_representacion"
    JUSTIFICANTE_REGISTRO_ICAEN = "justificante_registro_icaen"
    ETIQUETA_OFICIAL = "etiqueta_oficial"
    INFORME_CLIENTE = "informe_cliente"
    INFORME_TECNICO_DOCX = "informe_tecnico_docx"
    ITE_INFORME = "ite_informe"
    LICENCIA_OBRAS = "licencia_obras"
    CEDULA_HABITABILIDAD = "cedula_habitabilidad"
    CERTIFICADO_AMIANTO = "certificado_amianto"
    # Documentos extendidos del catálogo modular MOD-01..MOD-12
    PROYECTO_TECNICO = "proyecto_tecnico"
    CFO = "cfo"
    FIANZA_RCD = "fianza_rcd"
    CERTIFICADO_RCD = "certificado_rcd"
    DICTAMEN_PATRIMONIO = "dictamen_patrimonio"
    LICENCIA_PRIMERA_OCUPACION = "licencia_primera_ocupacion"
    ESTUDIO_SEGURIDAD_SALUD = "estudio_seguridad_salud"
    PLAN_SEGURIDAD_SALUD = "plan_seguridad_salud"
    APERTURA_CENTRO_TRABAJO = "apertura_centro_trabajo"
    LIBRO_INCIDENCIAS = "libro_incidencias"
    LICENCIA_VIA_PUBLICA = "licencia_via_publica"
    ACTA_RETIRADA_VIA_PUBLICA = "acta_retirada_via_publica"
    CONVENIO_ACOMETIDA = "convenio_acometida"
    DICTAMEN_OCA = "dictamen_oca"
    CIE_BOLETIN_ELECTRICO = "cie_boletin_electrico"
    PROYECTO_ICT = "proyecto_ict"
    PROTOCOLO_PRUEBAS_ICT = "protocolo_pruebas_ict"
    CFO_ICT = "cfo_ict"
    CERTIFICADO_RITE = "certificado_rite"
    CONTRATO_MANTENIMIENTO = "contrato_mantenimiento"
    BOLETIN_GAS = "boletin_gas"
    BOLETIN_AGUA = "boletin_agua"
    CERTIFICADO_DESINFECCION_AGUA = "certificado_desinfeccion_agua"
    ACTA_PCI = "acta_pci"
    REGISTRO_RAE = "registro_rae"
    PROYECTO_ACTIVIDAD = "proyecto_actividad"
    INFORME_BOMBEROS = "informe_bomberos"
    ENSAYO_ACUSTICO_EAC = "ensayo_acustico_eac"
    CERTIFICADO_FIN_ACTIVIDAD = "certificado_fin_actividad"
    LIBRO_EDIFICIO = "libro_edificio"
    GML_GEORREFERENCIADO = "gml_georreferenciado"
    MODELO_CATASTRO_900N = "modelo_catastro_900n"
    SEGURO_DECENAL = "seguro_decenal"
    CALIFICACION_PROVISIONAL_HPO = "calificacion_provisional_hpo"
    # Nuevos tipos para catálogo de certificados por ciclo de vida
    ARCHIVO_FUENTE_MOTOR = "archivo_fuente_motor"  # .cte/.cex (CE3X/HULC/CYPETHERM)
    PDF_CEE_PROYECTO = "pdf_cee_proyecto"
    ANEXO_VARIACIONES_PROYECTO = "anexo_variaciones_proyecto"
    JUSTIFICANTE_BAJA_REGISTRO_ANTERIOR = "justificante_baja_registro_anterior"

    CALIFICACION_DEFINITIVA_HPO = "calificacion_definitiva_hpo"
    OTRO = "otro"


class SeveridadHallazgo(str, Enum):
    INFO = "info"
    ADVERTENCIA = "advertencia"
    CRITICO = "critico"


class ModoGestionTramite(str, Enum):
    SIN_PAGO_AGENTE = "SIN_PAGO_AGENTE"
    CON_PAGO_USUARIO = "CON_PAGO_USUARIO"


class EstadoTramitePago(str, Enum):
    NO_APLICA_EXENTO = "NO_APLICA_EXENTO"
    PENDIENTE_PROPUESTA = "PENDIENTE_PROPUESTA"
    PROPUESTO_CHAT = "PROPUESTO_CHAT"
    ESPERANDO_COMPROBANTE = "ESPERANDO_COMPROBANTE"
    COMPROBANTE_VALIDADO = "COMPROBANTE_VALIDADO"
    COMPROBANTE_RECHAZADO = "COMPROBANTE_RECHAZADO"


class TramitePago(BaseModel):
    """Trámite administrativo con tasa/pago que debe ejecutar el usuario y acreditar con comprobante."""

    id: str = Field(default_factory=lambda: f"pag-{uuid4().hex[:8]}")
    codigo: str = Field(
        ..., description="TASA_ICAEN | NOTA_SIMPLE_REGISTRADORES | TASA_CEDULA_AHC | TASA_ITE_AHC"
    )
    administracion: str
    concepto: str
    modo_gestion: ModoGestionTramite = ModoGestionTramite.CON_PAGO_USUARIO
    importe_eur: float = 0.0
    exento: bool = False
    motivo_exencion_bonificacion: Optional[str] = None
    portal_pago_url: str = ""
    template_guia_id: Optional[str] = None
    estado: EstadoTramitePago = EstadoTramitePago.PENDIENTE_PROPUESTA
    referencia_pago_nrc: Optional[str] = None
    importe_acreditado_eur: Optional[float] = None
    comprobante_doc_id: Optional[str] = None
    comprobante_sha256: Optional[str] = None
    validacion_notas: list[str] = Field(default_factory=list)
    propuesto_at: Optional[str] = None
    confirmado_at: Optional[str] = None


class CerramientoEnvolvente(BaseModel):
    """Cerramiento individual de la envolvente térmica para modelado CE3X/HULC."""

    nombre: Optional[str] = None
    tipo: str = Field(
        ...,
        description="fachada | medianera | cubierta | suelo | hueco | particion_interior",
    )
    orientacion: Optional[str] = Field(default=None, description="N | S | E | O | NE | NO | SE | SO")
    superficie_m2: Optional[float] = None
    superficie_huecos_m2: Optional[float] = None
    transmitancia_u_w_m2k: Optional[float] = None
    factor_solar_g: Optional[float] = None
    espesor_aislamiento_mm: Optional[float] = None
    material: Optional[str] = None
    patron_sombras: Optional[str] = Field(
        default=None,
        description="voladizo | retranqueo | edificio_colindante | lamas | sin_sombras",
    )
    source: str = "chat"
    source_doc_id: Optional[str] = None


class ZonaTermica(BaseModel):
    """Zona térmica, estancia o unidad edificatoria extraída de CAD/BIM (IFC/DXF) o plano."""

    nombre: str
    uso: str = "Residencial"
    planta: Optional[str] = None
    superficie_util_m2: Optional[float] = None
    altura_libre_m: Optional[float] = None
    referencia_catastral_unidad: Optional[str] = None
    acondicionada: bool = True
    source: str = "cad_bim"
    source_doc_id: Optional[str] = None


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
    vector_energetico: Optional[str] = Field(
        default=None,
        description="electricidad | gas_natural | biomasa | glp | gasoleo | solar_termica",
    )
    tecnologia: Optional[str] = Field(
        default=None, description="condensacion | atmosferica | estanca | inverter | resistencia_electrica"
    )
    rendimiento_nominal_pct: Optional[float] = None
    cop_scop: Optional[float] = None
    eer_seer: Optional[float] = None
    volumen_acumulacion_l: Optional[float] = None
    anio_instalacion: Optional[int] = None
    source: str = "chat"
    source_doc_id: Optional[str] = None


class EstadoCampo(str, Enum):
    VACIO = "vacio"
    PROPUESTO = "propuesto"
    VALIDADO = "validado"
    CONFLICTO = "conflicto"


def source_precedence(source: str) -> int:
    """Jerarquía determinista de precedencia entre fuentes de datos CEE.
    
    Precedencia (mayor = más autoridad):
      100 - Validación manual / técnico (correcciones HITL)
       90 - Correcciones explícitas del usuario (chat_correction, user_approved, chat_slot_answer)
       80 - Fuentes oficiales (Catastro, IBI, Escritura, XML CEE, Apis catastrales)
       75 - Chat genérico del usuario (aportación en conversación)
       70 - Documentos adjuntos genéricos, Google Maps Geocoding
       40 - Inferencias deterministas (ej. CCAA del CP)
       50 - Otros (default)
    
    CAMBIO: chat genérico pasó de 60 a 75, superando doc genérico (70).
    Efecto: datos aportados en chat nunca se pisan silenciosamente por documentos adjuntos.
    """
    src = (source or "").strip().lower()
    if any(k in src for k in ("hitl", "technician", "tecnico")):
        return 100
    if any(k in src for k in ("chat_correction", "user_approved", "chat_slot_answer", "explicit_correction")):
        return 90
    if src.startswith("api:catastro") or any(
        src.startswith(p)
        for p in ("doc:catastro", "doc:recibo_ibi", "doc:escritura_nota_simple", "doc:xml_cee")
    ):
        return 80
    if src.startswith("chat"):
        return 75  # ↑ Subido de 60: chat genérico > doc genérico
    if src.startswith("doc:") or src.startswith("api:google_maps"):
        return 70
    if src.startswith("inferred:"):
        return 40
    return 50


def is_external_official_source(source: str) -> bool:
    """Determina si una fuente es oficial/externa (precedencia == 80: Catastro, IBI, Escritura, XML, API catastral)."""
    return source_precedence(source) == 80


class ProvenanceValue(BaseModel):
    """Dato estructurado con origen, fecha, confianza y estado de validación."""

    value: Any
    source: str = Field(..., description="Origen del dato (ej. chat, doc:catastro, api:catastro, technician)")
    updated_at: str = Field(default_factory=utc_now_iso)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    validated: bool = Field(default=False)
    status: EstadoCampo = Field(default=EstadoCampo.PROPUESTO)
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
    direccion_componentes: Optional[dict[str, Optional[str]]] = None
    municipio: str = "Barcelona"
    ccaa: str = "ES-CT"
    codigo_postal: Optional[str] = None
    referencia_catastral: Optional[str] = None
    titular_nombre: Optional[str] = None
    titular_nif: Optional[str] = None
    titular_telefono: Optional[str] = None
    titular_email: Optional[str] = None
    interviniente_calidad: str = Field(
        default="Propietario",
        description="Propietario | Arrendatario | Administrador de fincas | Representante",
    )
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
    numero_viviendas: Optional[int] = None
    zonas_termicas: list[ZonaTermica] = Field(default_factory=list)
    coordenadas_geo: Optional[str] = None
    croquis_catastral_url: Optional[str] = None
    uso_principal: Optional[str] = None

    # Bloque 3: Envolvente térmica (huecos y cerramientos)
    sistema_constructivo: Optional[str] = None
    cerramientos: list[CerramientoEnvolvente] = Field(default_factory=list)
    tipo_ventanas: Optional[str] = Field(
        default=None, description="madera | aluminio_sin_rpt | aluminio_con_rpt | pvc"
    )
    tipo_vidrio: Optional[str] = Field(
        default=None, description="simple | doble_climalit | doble_bajo_emisivo | triple"
    )
    protecciones_solares: Optional[str] = Field(
        default=None, description="persianas_con_cajon | persianas | toldos | lamas | sin_proteccion"
    )

    # Bloque 4: Instalaciones térmicas, iluminación terciario y ventilación (RITE / CTE HE3)
    sistema_acs: Optional[str] = None
    sistema_calefaccion: Optional[str] = None
    sistema_refrigeracion: Optional[str] = None
    sistema_climatizacion: Optional[str] = None
    equipos_termicos: list[EquipoTermico] = Field(default_factory=list)
    potencia_iluminacion_w_m2: Optional[float] = None
    tipo_luminarias: Optional[str] = None
    control_iluminacion: Optional[str] = None
    caudal_ventilacion_m3_h: Optional[float] = None

    # Modalidad de trámite CEE (nuevo vs. actualización/renovación de certificado previo)
    tipo_tramite_cee: str = Field(
        default="nuevo",
        description="nuevo | actualizacion_renovacion",
    )
    codigo_registro_previo: Optional[str] = None
    calificacion_previa: Optional[str] = None
    fecha_caducidad_previa: Optional[str] = None

    # Ámbito RD 390/2021 (Art. 3.1 reformas/VUT y Art. 3.2 exclusiones)
    es_vivienda_uso_turistico: bool = False
    porcentaje_ampliacion_superficie_volumen: Optional[float] = Field(
        default=None,
        description="Incremento porcentual de superficie o volumen en ampliación (>10% y >50 m2 útiles obliga a CEE)",
    )
    superficie_util_ampliada_m2: Optional[float] = None
    renueva_instalaciones_termicas_total: bool = False
    edificio_aislado: bool = False
    uso_provisional_anios: Optional[float] = None
    es_industrial_defensa_agricola_baja_demanda: bool = False
    compra_para_demolicion_o_reforma_integral: bool = False
    bic_alteracion_inaceptable: bool = False
    exencion_rd390_codigo: Optional[str] = None
    exencion_rd390_motivo: Optional[str] = None
    requiere_declaracion_responsable_exencion: bool = False

    # Flags registrales, municipales y de alcance de actuaciones (MOD-01..MOD-12)
    objeto_registral: str = Field(default="unidad", description="unidad | edificio | ampliacion")
    catalogacion_patrimonial: bool = False
    nivel_patrimonio: Optional[str] = Field(default=None, description="Nivel Catàleg Patrimoni BCN: A | B | C | D")
    vinculado_licencia_obras: bool = False
    cambio_uso: bool = False
    afecta_estructura: bool = False
    porcentaje_envolvente_reformada: Optional[float] = Field(
        default=None, description="Porcentaje de superficie de envolvente térmica renovada en reforma (>25% dispara CTE DB-HE)"
    )
    sujeto_ite: bool = False
    regimen_hpo: bool = Field(default=False, description="True si la promoción está sujeta a VPO / HPO (MOD-12)")
    ocupacion_via_publica: bool = Field(default=False, description="True si requiere andamios, grúa o cubas en vía pública (MOD-03)")
    tiene_ascensor: bool = Field(default=False, description="True si incluye instalación o puesta en servicio de ascensor (MOD-08)")
    potencia_termica_kw: Optional[float] = Field(default=None, description="Potencia térmica total estimada (RITE >70 kW dispara MOD-06)")
    potencia_electrica_kw: Optional[float] = Field(default=None, description="Potencia eléctrica prevista (BT >100kW residencial o >50kW terciario)")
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
        force_override: bool = False,
    ) -> Optional[dict[str, Any]]:
        """Actualiza un campo respetando la regla de pizarra compartida y precedencia de fuentes.

        Si ya existe un valor distinto:
          - Nunca sobrescribe datos validados por técnico salvo que `validated=True`.
          - Respeta la jerarquía de precedencia (`source_precedence`): una fuente de menor
            autoridad (ej. inferencia o chat genérico frente a Catastro/IBI) no sobrescribe
            silenciosamente salvo `force_override=True` (corrección explícita del usuario).
          - Registra el historial y devuelve un dict de conflicto para `ConsistencyAuditorAgent`.
        """
        existing = self.campos_provenance.get(field_name)
        conflict: Optional[dict[str, Any]] = None

        if existing is not None and existing.value != value:
            existing_prec = source_precedence(existing.source)
            new_prec = source_precedence(source)
            conflict = {
                "field": field_name,
                "existing_value": existing.value,
                "existing_source": existing.source,
                "existing_precedence": existing_prec,
                "existing_is_external": is_external_official_source(existing.source),
                "new_value": value,
                "new_source": source,
                "new_precedence": new_prec,
                "requires_user_validation": is_external_official_source(existing.source) and new_prec < existing_prec,
            }
            if existing.validated and not validated:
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

            if not validated and not force_override and source_precedence(source) < source_precedence(existing.source):
                existing.previous_values.append(
                    {
                        "proposed_value": value,
                        "source": source,
                        "timestamp": utc_now_iso(),
                        "confidence": confidence,
                        "rejected_by_precedence": True,
                    }
                )
                if confidence >= 0.70:
                    existing.status = EstadoCampo.CONFLICTO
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
            new_status = (
                EstadoCampo.VALIDADO
                if validated
                else (EstadoCampo.PROPUESTO if (needs_confirmation or source.startswith("inferred:")) else EstadoCampo.VALIDADO if confidence >= 0.85 else EstadoCampo.PROPUESTO)
            )
            self.campos_provenance[field_name] = ProvenanceValue(
                value=value,
                source=source,
                confidence=confidence,
                validated=validated,
                status=new_status,
                needs_confirmation=needs_confirmation,
                confirmation_question=confirmation_question,
                previous_values=history,
            )
        else:
            new_status = (
                EstadoCampo.VALIDADO
                if validated
                else (EstadoCampo.PROPUESTO if (needs_confirmation or source.startswith("inferred:")) else EstadoCampo.VALIDADO if confidence >= 0.85 else EstadoCampo.PROPUESTO)
            )
            self.campos_provenance[field_name] = ProvenanceValue(
                value=value,
                source=source,
                confidence=confidence,
                validated=validated,
                status=new_status,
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
        return None  # Conflict solo si fue rechazada

    def invalidate_catastro_derived_fields(self, *, keep_fields: Optional[set[str]] = None) -> list[str]:
        """Invalida campos derivados de una finca/RC previa cuando el usuario corrige a otra dirección."""
        keep = keep_fields or set()
        derived_keys = (
            "referencia_catastral",
            "anio_construccion",
            "superficie_construida_m2",
            "uso_principal",
            "plantas_sobre_rasante",
            "coordenadas_geo",
            "croquis_catastral_url",
        )
        invalidated: list[str] = []
        for k in derived_keys:
            if k in keep:
                continue
            prov = self.campos_provenance.get(k)
            src = (prov.source if prov else "").lower()
            if getattr(self, k, None) is not None and (
                not prov or (not prov.validated and (src.startswith("api:") or src.startswith("inferred:")))
            ):
                setattr(self, k, None)
                self.campos_provenance.pop(k, None)
                invalidated.append(k)
        if "anio_construccion" in invalidated:
            self.normativa_termica_aplicable = None
        return invalidated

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
    normative_ref: Optional[str] = None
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
    normative_ref: Optional[str] = None
    target_rating: Optional[str] = None
    new_primary_energy_kwh_m2: Optional[float] = None


class TechnicalDraft(BaseModel):
    climate_zone: str = "C2"  # Barcelona por defecto (CTE DB-HE)
    software_target: str = "CE3X"
    cee_phase: str = Field(
        default="existente",
        description="proyecto (Ex-Ante) | edificio_terminado (Ex-Post) | existente",
    )
    envelope_summary: str = ""
    installations_summary: str = ""
    estimated_rating: Optional[str] = None
    primary_energy_kwh_m2: Optional[float] = None
    co2_kg_m2: Optional[float] = None
    heating_demand_kwh_m2: Optional[float] = None
    cooling_demand_kwh_m2: Optional[float] = None
    validity_years: int = 10
    thermal_bridges_checklist: list[str] = Field(default_factory=list)
    cte_db_he_limits: dict[str, Any] = Field(default_factory=dict)
    normative_citations: list[str] = Field(default_factory=list)
    recommended_measures: list[TechnicalMeasure] = Field(default_factory=list)
    fiscal_incentives: list[str] = Field(default_factory=list)
    usage_recommendations: list[str] = Field(default_factory=list)
    ready_for_simulation: bool = False
    technician_validated: bool = False
    technician_name: Optional[str] = None
    technician_nif: Optional[str] = None
    technician_qualification: Optional[str] = None
    technician_collegiate_no: Optional[str] = None
    technician_college: Optional[str] = None
    inspection_date: Optional[str] = None
    inspection_time: Optional[str] = None
    technician_notes: Optional[str] = None
    ce3x_engine_mode: Optional[str] = None
    ce3x_project_doc_id: Optional[str] = None
    ce3x_xml_doc_id: Optional[str] = None
    ce3x_xsd_valid: bool = False
    visit_mode: str = Field(
        default="presencial",
        description="presencial | remota_con_datos | no_requiere_proyecto",
    )
    visit_data_complete: bool = False
    # Provenance tracking for fields like inspection_date, technician_* (Paso 1b)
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
        force_override: bool = False,
    ) -> Optional[dict[str, Any]]:
        """Escribe un campo con provenance, respetando precedencia y protección de datos validados."""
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

            if (
                not validated
                and not force_override
                and source_precedence(source) < source_precedence(existing.source)
            ):
                existing.previous_values.append(
                    {
                        "proposed_value": value,
                        "source": source,
                        "timestamp": utc_now_iso(),
                        "confidence": confidence,
                        "rejected_by_precedence": True,
                    }
                )
                if confidence >= 0.70:
                    existing.status = EstadoCampo.CONFLICTO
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
            new_status = (
                EstadoCampo.VALIDADO
                if validated
                else (
                    EstadoCampo.PROPUESTO
                    if (needs_confirmation or source.startswith("inferred:"))
                    else (EstadoCampo.VALIDADO if confidence >= 0.85 else EstadoCampo.PROPUESTO)
                )
            )
            self.campos_provenance[field_name] = ProvenanceValue(
                value=value,
                source=source,
                confidence=confidence,
                validated=validated,
                status=new_status,
                needs_confirmation=needs_confirmation,
                confirmation_question=confirmation_question,
                previous_values=history,
            )
        else:
            new_status = (
                EstadoCampo.VALIDADO
                if validated
                else (
                    EstadoCampo.PROPUESTO
                    if (needs_confirmation or source.startswith("inferred:"))
                    else (EstadoCampo.VALIDADO if confidence >= 0.85 else EstadoCampo.PROPUESTO)
                )
            )
            self.campos_provenance[field_name] = ProvenanceValue(
                value=value,
                source=source,
                confidence=confidence,
                validated=validated,
                status=new_status,
                needs_confirmation=needs_confirmation,
                confirmation_question=confirmation_question,
            )

        if hasattr(self, field_name):
            setattr(self, field_name, value)
        return None  # Conflict solo si fue rechazada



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
    portal_url: Optional[str] = None
    regimen_tasa: str = Field(default="tasa_autonomica")
    object_type: str = "unidad"
    fee_amount_eur: float = 0.0
    fee_description: str = ""
    fee_status: str = Field(default="pendiente", description="pendiente | confirmada_usuario | pagada | exenta_sin_pago")
    xml_present: bool = False
    pdf_present: bool = False
    xml_pdf_consistent: bool = False
    representation_verified: bool = False
    acta_visita_firmada: bool = False
    acta_visita_doc_id: Optional[str] = None
    technician_signed: bool = False
    signature_evidence: Optional[SignatureEvidence] = None
    attachments_valid: bool = True
    ready_to_file: bool = False
    mcp_ready: bool = False
    mcp_provider: str = "jano-public-admin-gateway"
    mcp_submission_status: str = Field(
        default="pending_external_mcp",
        description="pending_external_mcp | ready_for_mcp | submitted_via_mcp | completed",
    )
    blocking_reasons: list[str] = Field(default_factory=list)
    # Provenance tracking for fields like acta_visita_firmada, technician_signed, etc. (Paso 1b)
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
        force_override: bool = False,
    ) -> Optional[dict[str, Any]]:
        """Escribe un campo con provenance, respetando precedencia y protección de datos validados."""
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

            if (
                not validated
                and not force_override
                and source_precedence(source) < source_precedence(existing.source)
            ):
                existing.previous_values.append(
                    {
                        "proposed_value": value,
                        "source": source,
                        "timestamp": utc_now_iso(),
                        "confidence": confidence,
                        "rejected_by_precedence": True,
                    }
                )
                if confidence >= 0.70:
                    existing.status = EstadoCampo.CONFLICTO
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
            new_status = (
                EstadoCampo.VALIDADO
                if validated
                else (
                    EstadoCampo.PROPUESTO
                    if (needs_confirmation or source.startswith("inferred:"))
                    else (EstadoCampo.VALIDADO if confidence >= 0.85 else EstadoCampo.PROPUESTO)
                )
            )
            self.campos_provenance[field_name] = ProvenanceValue(
                value=value,
                source=source,
                confidence=confidence,
                validated=validated,
                status=new_status,
                needs_confirmation=needs_confirmation,
                confirmation_question=confirmation_question,
                previous_values=history,
            )
        else:
            new_status = (
                EstadoCampo.VALIDADO
                if validated
                else (
                    EstadoCampo.PROPUESTO
                    if (needs_confirmation or source.startswith("inferred:"))
                    else (EstadoCampo.VALIDADO if confidence >= 0.85 else EstadoCampo.PROPUESTO)
                )
            )
            self.campos_provenance[field_name] = ProvenanceValue(
                value=value,
                source=source,
                confidence=confidence,
                validated=validated,
                status=new_status,
                needs_confirmation=needs_confirmation,
                confirmation_question=confirmation_question,
            )

        if hasattr(self, field_name):
            setattr(self, field_name, value)
        return None  # Conflict solo si fue rechazada

    submission_reference: Optional[str] = None
    label_code: Optional[str] = None
    fecha_caducidad_cee: Optional[str] = None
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
            title="3. Informe técnico y visita/ validación cliente",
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


class PendingFieldRequest(BaseModel):
    """Dato concreto requerido por un agente: o bien falta por pedir, o bien se identificó en un documento
    del mismo expediente y espera aprobación explícita del usuario en el chat antes de incorporarse."""

    field_name: str
    label: str
    question: str
    requested_by_agent: str
    reason: str
    doc_hint: Optional[str] = None
    awaiting_approval: bool = False
    proposed_value: Optional[Any] = None
    proposed_source: Optional[str] = None
    notified_in_chat: bool = False
    ask_count: int = 0
    deferred: bool = False
    created_at: str = Field(default_factory=utc_now_iso)


class PendingSubstitutionProposal(BaseModel):
    """Propuesta de sustitución de un valor existente (típicamente de fuente externa/oficial) 
    por un valor nuevo (manual/chat), sujeta a validación explícita del usuario.
    
    Se genera cuando:
    - Ya existe un valor para un campo desde fuente oficial (Catastro, IBI, etc., prec.==80)
    - Llega un valor nuevo distinto desde chat/manual (prec.==75)
    - El nuevo valor no puede pisar el antiguo por precedencia
    - Necesitamos que el usuario valide explícitamente si sustituir o mantener el externo
    """

    field_name: str
    label: str
    existing_value: Any
    existing_source: str
    proposed_value: Any
    proposed_source: str
    question: str = Field(
        default="",
        description="Texto de pregunta naturalizado para mostrar al usuario (ej. '¿Sustituir 80 m² por 85 m²?')",
    )
    is_external_conflict: bool = Field(
        default=True,
        description="True si el valor existente es de fuente externa oficial que prevale sobre el manual",
    )
    notified_in_chat: bool = False
    created_at: str = Field(default_factory=utc_now_iso)



class InformeTecnicoSignatureParty(BaseModel):
    """Evidencia de firma digital individual (técnico certificador o cliente/propietario)."""

    role: str = Field(..., description="technician | client")
    signer_name: str
    signer_id_doc: Optional[str] = None  # NIF / NIE / CIF / N.º Colegiado
    signer_email: Optional[str] = None
    signed_at: str = Field(default_factory=utc_now_iso)
    signature_method: str = Field(
        default="web_canvas_itsdangerous",
        description="web_canvas_itsdangerous | autofirma_pades | signaturit_qtsp",
    )
    signature_image_b64: Optional[str] = None
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    document_sha256: Optional[str] = None
    verification_hash: Optional[str] = None



class InformeTecnicoSignatureWorkflow(BaseModel):
    """Flujo de doble firma digital (técnico en app + cliente por enlace firmado enviado vía email)."""

    status: str = Field(
        default="borrador",
        description="borrador | firmado_tecnico | enviado_cliente | firmado_ambos",
    )
    document_sha256: Optional[str] = None
    technician_signature: Optional[InformeTecnicoSignatureParty] = None
    client_signature: Optional[InformeTecnicoSignatureParty] = None
    client_email_sent_to: Optional[str] = None
    client_email_sent_at: Optional[str] = None
    client_email_provider: Optional[str] = None
    client_email_message_id: Optional[str] = None
    client_sign_url: Optional[str] = None
    signed_docx_doc_id: Optional[str] = None
    signed_docx_sha256: Optional[str] = None


class InformeTecnicoData(BaseModel):
    """Estado del Informe Técnico de Eficiencia Energética (.docx) referenciado por expediente."""

    caso: Optional[str] = Field(
        default=None,
        description="A (Piso/Apartamento) | B (Edificio Plurifamiliar) | C (Unifamiliar)",
    )
    caso_manual_override: bool = False
    docx_doc_id: Optional[str] = None
    docx_filename: Optional[str] = None
    docx_sha256: Optional[str] = None
    last_generated_at: Optional[str] = None
    overrides: dict[str, Any] = Field(default_factory=dict)
    firma: InformeTecnicoSignatureWorkflow = Field(default_factory=InformeTecnicoSignatureWorkflow)


class Expediente(BaseModel):
    """Modelo canónico único del expediente CEE (schemas/expediente.v1.json)."""

    schema_version: str = "1.0.0"
    id: str = Field(default_factory=lambda: f"EXP-{uuid4().hex[:6].upper()}")
    owner_id: Optional[str] = None  # Multiusuario: quien cre\u00f3/posee el expediente
    titulo: str = "Nuevo expediente CEE"
    persona_rol: str = Field(
        default="propietario",
        description="propietario | gestor | tecnico",
    )
    familia: FamiliaEdificacion = FamiliaEdificacion.NO_CLASIFICADA
    tipologia_edificatoria: TipologiaEdificatoria = TipologiaEdificatoria.NO_CLASIFICADA
    tipo_certificado: Optional[str] = Field(
        default=None,
        description="Tipo de certificado por ciclo de vida (ej. CEE_EXISTENTE). Derivado del catálogo central.",
    )

    disparador: Optional[str] = None
    estado: EstadoExpediente = EstadoExpediente.RECOPILACION_DOCUMENTAL
    inmueble: InmuebleData = Field(default_factory=InmuebleData)
    fases: list[FaseTramite] = Field(default_factory=default_fases)
    modulos_actuacion: list[ActuacionModuloStatus] = Field(default_factory=list)
    bloqueos_secuenciales: list[BloqueoSecuencialStatus] = Field(default_factory=list)
    documentos: list[Documento] = Field(default_factory=list)
    reglas_activas: list[ReglaTerritorial] = Field(default_factory=list)
    alertas_municipales: list[str] = Field(default_factory=list)
    hallazgos_auditoria: list[HallazgoAuditoria] = Field(default_factory=list)
    borrador_tecnico: TechnicalDraft = Field(default_factory=TechnicalDraft)
    informe_tecnico: InformeTecnicoData = Field(default_factory=InformeTecnicoData)
    paquete_registro: FilingPackage = Field(default_factory=FilingPackage)
    tramites_pago: list[TramitePago] = Field(default_factory=list)
    pending_field_requests: list[PendingFieldRequest] = Field(default_factory=list)
    pending_substitutions: list[PendingSubstitutionProposal] = Field(
        default_factory=list,
        description="Propuestas de sustitución de valores existentes (típicamente externos/oficiales) por valores nuevos (manual/chat), pendientes de validación del usuario.",
    )
    rejected_field_proposals: list[str] = Field(default_factory=list)
    next_action: str = "Indica la dirección, tipo de inmueble y motivo del certificado (venta, alquiler, obra nueva, reforma, ITE o uso público)."
    mensajes: list[ChatMessage] = Field(default_factory=list)
    trazas_agentes: list[AgentTraceEvent] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)

    @property
    def familia_label(self) -> str:
        return FAMILIA_LABELS.get(self.familia, self.familia.value)

    @property
    def tipologia_label(self) -> str:
        return TIPOLOGIA_LABELS.get(self.tipologia_edificatoria, self.tipologia_edificatoria.value)

    @property
    def bloqueos_activos(self) -> list[BloqueoSecuencialStatus]:
        return [b for b in self.bloqueos_secuenciales if b.blocked]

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
