"""Modelos Pydantic v2 del motor CE3X v3.2 y del intercambio oficial MITECO."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class CadastralDataModel(BaseModel):
    """Datos catastrales normalizados desde la Sede Electrónica del Catastro."""

    cadastral_reference: str = Field(..., min_length=14, max_length=20)
    municipio: str = "Barcelona"
    provincia: str = "BARCELONA"
    ccaa: str = "ES-CT"
    direccion: str = ""
    anio_construccion: int = 1975
    normativa_termica: str = "Anterior a NBE-CT-79 (sin aislamiento térmico reglamentario)"
    superficie_construida_m2: Optional[float] = None
    uso_principal: str = "Residencial"
    plantas_sobre_rasante: int = 5
    coordenadas_geo: Optional[str] = None
    climate_zone: str = "C2"
    source_mode: str = "offline_fallback"


class HvacSystemInput(BaseModel):
    """Instalación térmica (calefacción, ACS o refrigeración) extraída de visión/facturas/usuario."""

    tipo_equipo: str = Field(default="caldera_estandar", description="caldera | termo_electrico | bomba_calor | aerotermia | split | radiador_electrico")
    servicio: str = Field(default="calefaccion_acs", description="calefaccion | acs | refrigeracion | calefaccion_acs | climatizacion")
    combustible: str = Field(default="gas_natural", description="gas_natural | electricidad | gasoleo_c | glp | biomasa")
    potencia_nominal_kw: Optional[float] = None
    rendimiento_nominal_pct: Optional[float] = None
    cop_scop: Optional[float] = None
    marca: Optional[str] = None
    modelo: Optional[str] = None


class EnvelopeSpec(BaseModel):
    """Definición de la envolvente térmica (por defecto CE3X o medida en visita)."""

    modo_definicion: Literal["por_defecto_ce3x", "estimado_con_mejoras", "medido"] = "por_defecto_ce3x"
    u_fachada: float = Field(default=1.80, gt=0.05, le=6.0)
    u_cubierta: float = Field(default=1.40, gt=0.05, le=6.0)
    u_suelo: float = Field(default=1.20, gt=0.05, le=6.0)
    u_huecos: float = Field(default=4.50, gt=0.5, le=6.5)
    factor_solar_huecos: float = Field(default=0.75, gt=0.1, le=1.0)
    orientacion_principal: str = "S"
    posicion_en_bloque: str = "intermedia"
    altura_libre_m: float = Field(default=2.50, gt=1.8, le=12.0)
    superficie_fachada_m2: Optional[float] = None
    superficie_huecos_m2: Optional[float] = None
    puentes_termicos_por_defecto: bool = True
    tipo_ventanas: Optional[str] = None
    tipo_vidrio: Optional[str] = None
    protecciones_solares: Optional[str] = None


class Ce3xNormalizedPayload(BaseModel):
    """Payload JSON normalizado listo para compilar a proyecto .cex y ejecutar cálculo (CE3X / HULC / CYPETHERM)."""

    procedure_version: str = "CE3X v3.2"
    software_engine: Literal["CE3X", "HULC", "CYPETHERM"] = "CE3X"
    cadastral_data: CadastralDataModel
    useful_area_m2: float = Field(..., gt=5.0)
    building_type: Literal["vivienda_bloque", "vivienda_unifamiliar", "edificio_viviendas", "terciario"] = "vivienda_bloque"
    cee_phase: Literal["existente", "proyecto", "edificio_terminado"] = "existente"
    envelope: EnvelopeSpec
    hvac_systems: list[HvacSystemInput] = Field(default_factory=list)
    zonas_termicas: list[dict[str, Any]] = Field(default_factory=list)
    cerramientos_detalle: list[dict[str, Any]] = Field(default_factory=list)
    numero_viviendas: Optional[int] = None
    catalogacion_patrimonial: bool = False
    potencia_iluminacion_w_m2: Optional[float] = None
    caudal_ventilacion_m3_h: Optional[float] = None
    certificador: dict[str, Any] = Field(default_factory=dict)


class Ce3xMeasureResult(BaseModel):
    """Paquete de medida de mejora calculado por el motor CE3X."""

    nombre: str
    categoria: str
    descripcion: str
    ahorro_energia_primaria_pct: float
    nueva_energia_primaria_kwh_m2: float
    nuevas_emisiones_co2_kg_m2: float
    nueva_calificacion: str
    coste_estimado_eur: float
    plazo_amortizacion_anos: float
    prioridad: str = "alta"
    normative_ref: str = "ES-CTE-DB-HE · HE1 / RD 390/2021 Art. 9"


class Ce3xCalculationResult(BaseModel):
    """Resultado completo de la ejecución del motor CE3X (calificación + artefactos)."""

    procedure_version: str = "CE3X v3.2"
    engine_mode: Literal["synthetic_cte", "wine_cli"] = "synthetic_cte"
    cadastral_reference: str
    climate_zone: str
    useful_area_m2: float
    heating_demand_kwh_m2: float
    cooling_demand_kwh_m2: float
    acs_demand_kwh_m2: float
    final_energy_kwh_m2: float
    primary_energy_kwh_m2: float
    co2_kg_m2: float
    rating_primary_energy: str
    rating_co2: str
    validity_years: int
    measures: list[Ce3xMeasureResult] = Field(default_factory=list)
    cex_file_path: Optional[str] = None
    xml_file_path: Optional[str] = None
    xml_sha256: Optional[str] = None
    xsd_valid: bool = False
    validation_errors: list[str] = Field(default_factory=list)
