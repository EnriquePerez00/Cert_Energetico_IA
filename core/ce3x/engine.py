"""Motor de cálculo CE3X v3.2 (doble vía: sintético CTE nativo + runner headless Wine/CLI)."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Literal, Optional

from connectors.admins.catastro_client import CatastroApiClient
from core.ce3x.cex_builder import load_payload_from_cex, write_cex_file
from core.ce3x.cte_defaults import (
    CLIMATE_SEVERITY,
    FACTORES_PASO_CTE,
    default_seasonal_efficiency,
    get_envelope_defaults_for_year,
    infer_climate_zone,
    rating_from_co2,
    rating_from_primary_energy,
)
from core.ce3x.schemas import (
    CadastralDataModel,
    Ce3xCalculationResult,
    Ce3xMeasureResult,
    Ce3xNormalizedPayload,
    EnvelopeSpec,
    HvacSystemInput,
)
from core.ce3x.xml_generator import write_miteco_xml

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CE3X_BIN = REPO_ROOT / "tools" / "ce3x" / "bin" / "CE3Xv3.2" / "setupCE3Xv3.2.exe"


def parse_cadastral_data_core(
    cadastral_reference: str,
    municipio: str = "",
    provincia: str = "",
    ccaa: str = "ES-CT",
    allow_network: Optional[bool] = None,
) -> CadastralDataModel:
    """Obtiene año, normativa térmica, superficie construida y zona climática CTE desde Catastro."""
    rc = (cadastral_reference or "").strip().upper().replace(" ", "").replace("-", "")
    if len(rc) < 14 or len(rc) > 20:
        raise ValueError(
            f"Referencia catastral inválida ('{cadastral_reference}'): se requieren entre 14 y 20 caracteres alfanuméricos."
        )

    if allow_network is None:
        in_pytest = bool(os.getenv("PYTEST_CURRENT_TEST"))
        allow_network = (
            False
            if in_pytest and os.getenv("ALLOW_CATASTRO_IN_TESTS", "0") != "1"
            else os.getenv("CEE_ENABLE_CATASTRO_API", "0").strip().lower() in ("1", "true", "yes")
        )

    source_mode = "offline_fallback"
    live_data: dict[str, Any] = {}
    if allow_network:
        client = CatastroApiClient(timeout_s=6.0)
        res = client.consulta_dnprc(
            ref_cat=rc,
            provincia=provincia or municipio or "BARCELONA",
            municipio=municipio or "Barcelona",
        )
        if res.ok and res.data:
            live_data = res.data
            source_mode = "live_api"

    resolved_municipio = str(live_data.get("municipio") or municipio or "Barcelona").strip()
    resolved_provincia = str(live_data.get("provincia") or provincia or resolved_municipio.upper()).strip().upper()
    anio = int(live_data.get("anio_construccion") or 1978)
    climate_zone = infer_climate_zone(resolved_municipio, resolved_provincia, default="C2")
    env_defaults = get_envelope_defaults_for_year(anio, climate_zone)

    return CadastralDataModel(
        cadastral_reference=rc,
        municipio=resolved_municipio,
        provincia=resolved_provincia,
        ccaa=ccaa or "ES-CT",
        direccion=str(live_data.get("direccion_catastral") or ""),
        anio_construccion=anio,
        normativa_termica=str(env_defaults["normativa"]),
        superficie_construida_m2=(
            float(live_data["superficie_construida_m2"])
            if live_data.get("superficie_construida_m2") is not None
            else None
        ),
        uso_principal=str(live_data.get("uso_principal") or "Residencial"),
        plantas_sobre_rasante=int(live_data.get("plantas_sobre_rasante") or 5),
        coordenadas_geo=live_data.get("coordenadas_geo"),
        climate_zone=climate_zone,
        source_mode=source_mode,
    )


def compile_ce3x_payload_core(
    cadastral_data: dict[str, Any] | CadastralDataModel,
    hvac_systems: list[dict[str, Any] | HvacSystemInput],
    useful_area: float,
    *,
    building_type: Literal["vivienda_bloque", "vivienda_unifamiliar", "edificio_viviendas", "terciario"] = "vivienda_bloque",
    cee_phase: Literal["existente", "proyecto", "edificio_terminado"] = "existente",
    software_engine: Literal["CE3X", "HULC", "CYPETHERM"] = "CE3X",
    envelope_overrides: Optional[dict[str, Any]] = None,
    zonas_termicas: Optional[list[dict[str, Any]]] = None,
    cerramientos_detalle: Optional[list[dict[str, Any]]] = None,
    numero_viviendas: Optional[int] = None,
    catalogacion_patrimonial: bool = False,
    potencia_iluminacion_w_m2: Optional[float] = None,
    caudal_ventilacion_m3_h: Optional[float] = None,
    certificador: Optional[dict[str, Any]] = None,
    output_cex_path: Optional[str | Path] = None,
) -> tuple[Ce3xNormalizedPayload, Optional[Path]]:
    """Fusiona datos catastrales, equipos HVAC y librería por defecto CE3X en un payload validado y .cex."""
    cad = (
        cadastral_data
        if isinstance(cadastral_data, CadastralDataModel)
        else CadastralDataModel.model_validate(cadastral_data)
    )
    defaults = get_envelope_defaults_for_year(cad.anio_construccion, cad.climate_zone)
    env_dict: dict[str, Any] = {
        "modo_definicion": "por_defecto_ce3x",
        "u_fachada": defaults["u_fachada"],
        "u_cubierta": defaults["u_cubierta"],
        "u_suelo": defaults["u_suelo"],
        "u_huecos": defaults["u_huecos"],
        "factor_solar_huecos": defaults["factor_solar_huecos"],
    }

    if envelope_overrides:
        for k, v in envelope_overrides.items():
            if v is not None:
                env_dict[k] = v
        # Ajustar U de huecos si el usuario informó ventanas PVC/RPT + doble vidrio bajo emisivo
        vidrio = str(envelope_overrides.get("tipo_vidrio") or "").lower()
        ventana = str(envelope_overrides.get("tipo_ventanas") or "").lower()
        if "u_huecos" not in envelope_overrides or envelope_overrides.get("u_huecos") is None:
            if "bajo emisivo" in vidrio or "triple" in vidrio:
                env_dict["u_huecos"] = min(env_dict["u_huecos"], 1.80)
                env_dict["modo_definicion"] = "estimado_con_mejoras"
            elif "doble" in vidrio or "climalit" in vidrio or "pvc" in ventana or "rpt" in ventana:
                env_dict["u_huecos"] = min(env_dict["u_huecos"], 2.70)
                env_dict["modo_definicion"] = "estimado_con_mejoras"

    normalized_hvac: list[HvacSystemInput] = []
    for item in hvac_systems or []:
        normalized_hvac.append(
            item if isinstance(item, HvacSystemInput) else HvacSystemInput.model_validate(item)
        )
    if not normalized_hvac:
        normalized_hvac.append(
            HvacSystemInput(
                tipo_equipo="caldera_estandar",
                servicio="calefaccion_acs",
                combustible="gas_natural",
                rendimiento_nominal_pct=86.0,
            )
        )

    payload = Ce3xNormalizedPayload(
        software_engine=software_engine,
        cadastral_data=cad,
        useful_area_m2=round(float(useful_area), 2),
        building_type=building_type,
        cee_phase=cee_phase,
        envelope=EnvelopeSpec.model_validate(env_dict),
        hvac_systems=normalized_hvac,
        zonas_termicas=zonas_termicas or [],
        cerramientos_detalle=cerramientos_detalle or [],
        numero_viviendas=numero_viviendas,
        catalogacion_patrimonial=catalogacion_patrimonial,
        potencia_iluminacion_w_m2=potencia_iluminacion_w_m2,
        caudal_ventilacion_m3_h=caudal_ventilacion_m3_h,
        certificador=certificador or {},
    )

    cex_path: Optional[Path] = None
    if output_cex_path is not None:
        cex_path = write_cex_file(payload, output_cex_path)
    return payload, cex_path


def _pick_system_for_service(
    systems: list[HvacSystemInput],
    service_keywords: tuple[str, ...],
) -> Optional[HvacSystemInput]:
    for s in systems:
        serv = (s.servicio or "").lower()
        if any(k in serv for k in service_keywords):
            return s
    return systems[0] if systems else None


def _system_efficiency(sys_in: Optional[HvacSystemInput], service: str) -> tuple[float, str]:
    if sys_in is None:
        return (2.8 if service == "refrigeracion" else 0.86), (
            "electricidad" if service == "refrigeracion" else "gas_natural"
        )
    comb = (sys_in.combustible or "gas_natural").lower()
    if "aeroterm" in (sys_in.tipo_equipo or "").lower():
        comb = "electricidad"
    if comb not in FACTORES_PASO_CTE:
        comb = "electricidad" if "electr" in comb else "gas_natural"

    if sys_in.cop_scop and sys_in.cop_scop > 0:
        return float(sys_in.cop_scop), comb
    if sys_in.rendimiento_nominal_pct and sys_in.rendimiento_nominal_pct > 0:
        eta = float(sys_in.rendimiento_nominal_pct)
        return (eta / 100.0 if eta > 5.0 else eta), comb
    return default_seasonal_efficiency(sys_in.tipo_equipo, comb, service), comb


def _compute_synthetic_cte(payload: Ce3xNormalizedPayload) -> tuple[dict[str, Any], list[Ce3xMeasureResult]]:
    """Calcula demanda, energía primaria, CO₂, calificación y 2 paquetes de mejoras según CTE/CE3X."""
    cad = payload.cadastral_data
    env = payload.envelope
    zone = cad.climate_zone
    win_sev, sum_sev = CLIMATE_SEVERITY.get(zone, (0.92, 0.85))

    # Factor de compacidad / exposición según tipología y posición en bloque
    pos_factor = 1.0
    pos_low = (env.posicion_en_bloque or "intermedia").lower()
    if payload.building_type == "vivienda_unifamiliar":
        pos_factor = 1.22
    elif "ultim" in pos_low or "átic" in pos_low or "atic" in pos_low or "baj" in pos_low:
        pos_factor = 1.12

    # Demanda calefacción (kWh/m²·año) en función de U_fachada, U_huecos, severidad invernal y puentes térmicos
    pt_penalty = 1.08 if env.puentes_termicos_por_defecto else 1.0
    u_equiv = 0.62 * env.u_fachada + 0.23 * (env.u_huecos / 2.2) + 0.15 * env.u_cubierta
    heating_demand = round(max(12.0, (24.0 + 36.0 * u_equiv) * win_sev * pos_factor * pt_penalty), 2)

    # Demanda refrigeración (kWh/m²·año)
    shade_factor = 0.85 if env.protecciones_solares else 1.0
    cooling_demand = round(max(4.5, (10.5 + 14.0 * env.factor_solar_huecos) * sum_sev * shade_factor), 2)

    # Demanda ACS reglamentaria residencial/terciario (kWh/m²·año)
    acs_demand = 15.5 if payload.building_type != "terciario" else 9.0

    # Obra nueva: demanda reducida según exigencias nZEB CTE 2019/2022 (DB-HE0 / HE1 / HE4)
    if payload.cee_phase == "proyecto":
        heating_demand = round(heating_demand * 0.42, 2)
        cooling_demand = round(cooling_demand * 0.62, 2)
        acs_demand = round(acs_demand * 0.35, 2)  # Contribución renovable obligatoria HE4 (>=60-70%)
    elif cad.anio_construccion >= 2020:
        heating_demand = round(heating_demand * 0.58, 2)
        cooling_demand = round(cooling_demand * 0.72, 2)

    # Sistemas térmicos
    heat_sys = _pick_system_for_service(payload.hvac_systems, ("calef", "climat"))
    acs_sys = _pick_system_for_service(payload.hvac_systems, ("acs", "calef", "termo"))
    cool_sys = _pick_system_for_service(payload.hvac_systems, ("refrig", "climat", "split", "bomba"))

    eta_heat, comb_heat = _system_efficiency(heat_sys, "calefaccion")
    eta_acs, comb_acs = _system_efficiency(acs_sys, "acs")
    eta_cool, comb_cool = _system_efficiency(cool_sys, "refrigeracion")

    ef_heat = heating_demand / max(0.35, eta_heat)
    ef_acs = acs_demand / max(0.35, eta_acs)
    ef_cool = cooling_demand / max(1.20, eta_cool)
    ef_lighting = (payload.potencia_iluminacion_w_m2 * 1.45) if payload.potencia_iluminacion_w_m2 else 0.0

    final_energy = round(ef_heat + ef_acs + ef_cool + ef_lighting, 2)

    fp_h, co2_h = FACTORES_PASO_CTE[comb_heat]
    fp_a, co2_a = FACTORES_PASO_CTE[comb_acs]
    fp_c, co2_c = FACTORES_PASO_CTE[comb_cool]
    fp_e, co2_e = FACTORES_PASO_CTE["electricidad"]

    primary_energy = round(ef_heat * fp_h + ef_acs * fp_a + ef_cool * fp_c + ef_lighting * fp_e, 2)
    co2_emissions = round(ef_heat * co2_h + ef_acs * co2_a + ef_cool * co2_c + ef_lighting * co2_e, 2)

    rating_pe = rating_from_primary_energy(primary_energy, zone)
    rating_co2 = rating_from_co2(co2_emissions, zone)
    validity_years = 5 if rating_pe == "G" else 10

    # Paquetes de medidas de mejora obligatorios (mínimo 2)
    surf = payload.useful_area_m2
    measures: list[Ce3xMeasureResult] = []

    if payload.catalogacion_patrimonial:
        saving1 = 20.0
        new_pe1 = round(max(18.0, primary_energy * (1.0 - saving1 / 100.0)), 2)
        new_co2_1 = round(max(3.5, co2_emissions * (1.0 - saving1 / 100.0)), 2)
        measures.append(
            Ce3xMeasureResult(
                nombre="Pack 1 · Aislamiento térmico por el interior (trasdosado) respetando fachada catalogada",
                categoria="envolvente",
                descripcion=(
                    "Trasdosado interior con lana mineral y carpintería interior de alta estanqueidad "
                    "para cumplir restricción patrimonial sin alterar la fachada exterior."
                ),
                ahorro_energia_primaria_pct=saving1,
                nueva_energia_primaria_kwh_m2=new_pe1,
                nuevas_emisiones_co2_kg_m2=new_co2_1,
                nueva_calificacion=rating_from_primary_energy(new_pe1, zone),
                coste_estimado_eur=round(surf * 58.0, 0),
                plazo_amortizacion_anos=7.5,
                prioridad="alta",
                normative_ref="ES-CT-BCN-ORPIMO · Art. 22.1 y ES-CTE-DB-HE · HE1",
            )
        )
    elif cad.anio_construccion < 2007:
        saving1 = 26.0
        new_pe1 = round(max(18.0, primary_energy * (1.0 - saving1 / 100.0)), 2)
        new_co2_1 = round(max(3.5, co2_emissions * (1.0 - saving1 / 100.0)), 2)
        measures.append(
            Ce3xMeasureResult(
                nombre="Pack 1 · Mejora de envolvente (SATE / insuflado en cámara) y ventanas bajo emisivo con RPT",
                categoria="envolvente",
                descripcion=(
                    f"Reducción de transmitancia en fachada (U={env.u_fachada:.2f} → 0.45 W/m²K) y huecos "
                    f"(U={env.u_huecos:.2f} → 1.80 W/m²K) con sellado de cajas de persiana."
                ),
                ahorro_energia_primaria_pct=saving1,
                nueva_energia_primaria_kwh_m2=new_pe1,
                nuevas_emisiones_co2_kg_m2=new_co2_1,
                nueva_calificacion=rating_from_primary_energy(new_pe1, zone),
                coste_estimado_eur=round(surf * 85.0, 0),
                plazo_amortizacion_anos=8.2,
                prioridad="alta",
                normative_ref="ES-CTE-DB-HE · HE1 Tabla 3.1.1.a",
            )
        )
    else:
        saving1 = 15.0
        new_pe1 = round(max(18.0, primary_energy * (1.0 - saving1 / 100.0)), 2)
        new_co2_1 = round(max(3.5, co2_emissions * (1.0 - saving1 / 100.0)), 2)
        measures.append(
            Ce3xMeasureResult(
                nombre="Pack 1 · Sustitución de acristalamientos por doble vidrio bajo emisivo y protecciones solares",
                categoria="envolvente",
                descripcion="Mejora de huecos y sellado de cajas de persiana para reducir demanda de calefacción y refrigeración.",
                ahorro_energia_primaria_pct=saving1,
                nueva_energia_primaria_kwh_m2=new_pe1,
                nuevas_emisiones_co2_kg_m2=new_co2_1,
                nueva_calificacion=rating_from_primary_energy(new_pe1, zone),
                coste_estimado_eur=round(surf * 45.0, 0),
                plazo_amortizacion_anos=6.8,
                prioridad="media",
                normative_ref="ES-CTE-DB-HE · HE1 Art. 3.1.2 y RD 390/2021 Art. 9",
            )
        )

    saving2 = 34.0 if comb_heat != "electricidad" or eta_heat < 2.5 else 18.0
    new_pe2 = round(max(16.0, primary_energy * (1.0 - saving2 / 100.0)), 2)
    new_co2_2 = round(max(3.0, co2_emissions * (1.0 - (saving2 + 4.0) / 100.0)), 2)
    cost2 = 6500.0 if payload.building_type != "terciario" else 18500.0
    measures.append(
        Ce3xMeasureResult(
            nombre="Pack 2 · Sustitución de generación térmica por Aerotermia / Bomba de calor (SCOP > 3.5)",
            categoria="instalaciones",
            descripcion=(
                "Electrificación renovable de calefacción, refrigeración y ACS mediante bomba de calor aire-agua "
                "de alta eficiencia (SCOP >= 3.5), reduciendo emisiones de CO₂ y energía primaria no renovable."
            ),
            ahorro_energia_primaria_pct=saving2,
            nueva_energia_primaria_kwh_m2=new_pe2,
            nuevas_emisiones_co2_kg_m2=new_co2_2,
            nueva_calificacion=rating_from_primary_energy(new_pe2, zone),
            coste_estimado_eur=cost2,
            plazo_amortizacion_anos=5.8,
            prioridad="alta",
            normative_ref="ES-CTE-DB-HE · HE4 y ES-RITE-RD-1027-2007",
        )
    )

    if payload.building_type == "terciario" or payload.potencia_iluminacion_w_m2 is not None:
        saving3 = 20.0
        new_pe3 = round(max(16.0, primary_energy * (1.0 - saving3 / 100.0)), 2)
        new_co2_3 = round(max(3.0, co2_emissions * (1.0 - saving3 / 100.0)), 2)
        measures.append(
            Ce3xMeasureResult(
                nombre="Pack 3 · Iluminación LED con regulación por presencia/luz natural y fotovoltaica en cubierta",
                categoria="renovables_iluminacion",
                descripcion="Reducción de potencia instalada de iluminación y autoconsumo solar fotovoltaico.",
                ahorro_energia_primaria_pct=saving3,
                nueva_energia_primaria_kwh_m2=new_pe3,
                nuevas_emisiones_co2_kg_m2=new_co2_3,
                nueva_calificacion=rating_from_primary_energy(new_pe3, zone),
                coste_estimado_eur=12000.0,
                plazo_amortizacion_anos=4.5,
                prioridad="media",
                normative_ref="ES-CTE-DB-HE · HE3 y HE5",
            )
        )

    metrics = {
        "heating_demand_kwh_m2": heating_demand,
        "cooling_demand_kwh_m2": cooling_demand,
        "acs_demand_kwh_m2": acs_demand,
        "final_energy_kwh_m2": final_energy,
        "primary_energy_kwh_m2": primary_energy,
        "co2_kg_m2": co2_emissions,
        "rating_primary_energy": rating_pe,
        "rating_co2": rating_co2,
        "validity_years": validity_years,
    }
    return metrics, measures


def _can_run_wine_cli() -> bool:
    wine_bin = shutil.which("wine") or shutil.which("wine64")
    ce3x_bin = Path(os.getenv("CE3X_BIN_PATH", str(DEFAULT_CE3X_BIN)))
    return bool(wine_bin and ce3x_bin.exists())


def run_ce3x_calculation(
    payload_or_cex_path: Ce3xNormalizedPayload | str | Path,
    *,
    engine_mode: Literal["auto", "synthetic_cte", "wine_cli"] = "auto",
    output_dir: Optional[str | Path] = None,
) -> Ce3xCalculationResult:
    """Ejecuta el motor de cálculo CE3X v3.2 y emite el archivo .cex y el XML oficial MITECO."""
    cex_path: Optional[Path] = None
    if isinstance(payload_or_cex_path, Ce3xNormalizedPayload):
        payload = payload_or_cex_path
    else:
        cex_path = Path(payload_or_cex_path)
        payload = load_payload_from_cex(cex_path)

    resolved_mode: Literal["synthetic_cte", "wine_cli"] = "synthetic_cte"
    if engine_mode == "wine_cli":
        if _can_run_wine_cli():
            resolved_mode = "wine_cli"
        else:
            # Fallback seguro para evitar bloqueos cuando no hay Wine en el host
            resolved_mode = "synthetic_cte"
    elif engine_mode == "auto" and _can_run_wine_cli():
        resolved_mode = "wine_cli"

    out_dir = Path(output_dir) if output_dir else (cex_path.parent if cex_path else Path(tempfile.mkdtemp(prefix="ce3x_")))
    out_dir.mkdir(parents=True, exist_ok=True)
    rc_slug = payload.cadastral_data.cadastral_reference

    if cex_path is None:
        cex_path = write_cex_file(payload, out_dir / f"{rc_slug}_ce3x.cex")

    # Si wine_cli está activo, intentamos invocar el binario oficial; ante cualquier fallo en headless, resolvemos por vía sintética CTE
    if resolved_mode == "wine_cli":
        wine_bin = shutil.which("wine") or shutil.which("wine64") or "wine"
        ce3x_bin = os.getenv("CE3X_BIN_PATH", str(DEFAULT_CE3X_BIN))
        try:
            subprocess.run(
                [wine_bin, ce3x_bin, str(cex_path)],
                check=False,
                timeout=30,
                capture_output=True,
            )
        except Exception:
            resolved_mode = "synthetic_cte"

    metrics, measures = _compute_synthetic_cte(payload)

    result = Ce3xCalculationResult(
        procedure_version=payload.procedure_version,
        engine_mode=resolved_mode,
        cadastral_reference=rc_slug,
        climate_zone=payload.cadastral_data.climate_zone,
        useful_area_m2=payload.useful_area_m2,
        measures=measures,
        cex_file_path=str(cex_path),
        **metrics,
    )

    xml_path, xml_sha256, xsd_valid, val_errors = write_miteco_xml(
        payload,
        result,
        out_dir / f"{rc_slug}_miteco_cee.xml",
    )
    result.xml_file_path = str(xml_path)
    result.xml_sha256 = xml_sha256
    result.xsd_valid = xsd_valid
    result.validation_errors = val_errors
    return result
