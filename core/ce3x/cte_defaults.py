"""Tablas reglamentarias CTE DB-HE, factores de paso IDAE y librería por defecto de CE3X v3.2."""

from __future__ import annotations

from typing import Any

# Zonas climáticas CTE DB-HE (Anejo B) por municipio/provincia
CLIMATE_ZONE_BY_MUNICIPIO: dict[str, str] = {
    "barcelona": "C2",
    "l'hospitalet de llobregat": "C2",
    "hospitalet": "C2",
    "badalona": "C2",
    "sabadell": "C2",
    "terrassa": "C2",
    "mataro": "C2",
    "mataró": "C2",
    "girona": "D2",
    "tarragona": "B3",
    "lleida": "D3",
    "madrid": "D3",
    "valencia": "B3",
    "alicante": "B4",
    "castellon": "B3",
    "sevilla": "B4",
    "malaga": "A3",
    "málaga": "A3",
    "cordoba": "B4",
    "córdoba": "B4",
    "granada": "C3",
    "zaragoza": "D3",
    "bilbao": "C1",
    "san sebastian": "C1",
    "donostia": "C1",
    "vitoria": "D1",
    "pamplona": "D1",
    "a coruna": "C1",
    "a coruña": "C1",
    "vigo": "C1",
    "oviedo": "C1",
    "santander": "C1",
    "murcia": "B3",
    "palma": "B3",
    "palma de mallorca": "B3",
    "las palmas": "alpha3",
    "santa cruz de tenerife": "alpha3",
    "valladolid": "D2",
    "burgos": "E1",
    "leon": "E1",
    "león": "E1",
    "soria": "E1",
    "avila": "E1",
    "ávila": "E1",
    "segovia": "D2",
    "toledo": "C4",
    "badajoz": "C4",
    "caceres": "C4",
    "cáceres": "C4",
}

# Severidad climática relativa (invierno -> calefacción, verano -> refrigeración)
CLIMATE_SEVERITY: dict[str, tuple[float, float]] = {
    "alpha3": (0.25, 0.90),
    "A3": (0.45, 1.15),
    "A4": (0.45, 1.35),
    "B3": (0.72, 1.10),
    "B4": (0.70, 1.35),
    "C1": (0.95, 0.45),
    "C2": (0.92, 0.85),
    "C3": (0.98, 1.15),
    "C4": (0.98, 1.35),
    "D1": (1.25, 0.45),
    "D2": (1.22, 0.80),
    "D3": (1.28, 1.18),
    "E1": (1.55, 0.40),
}

# Factores de paso oficiales IDAE / RITE-CTE (España peninsular):
# (kWh_EP_nren / kWh_final, kg_CO2 / kWh_final)
FACTORES_PASO_CTE: dict[str, tuple[float, float]] = {
    "electricidad": (1.954, 0.331),
    "gas_natural": (1.190, 0.252),
    "gasoleo_c": (1.179, 0.311),
    "glp": (1.201, 0.254),
    "biomasa": (0.085, 0.018),
    "aerotermia": (1.954, 0.331),
}

# Librería tipológica por defecto de CE3X según año de construcción (W/m²·K)
ENVELOPE_DEFAULTS_BY_ERA: list[tuple[int, dict[str, Any]]] = [
    (
        1980,
        {
            "era_code": "PRE_NBE_CT_79",
            "normativa": "Anterior a NBE-CT-79 (sin aislamiento térmico reglamentario)",
            "u_fachada": 2.15,
            "u_cubierta": 1.85,
            "u_suelo": 1.55,
            "u_huecos": 5.20,
            "factor_solar_huecos": 0.78,
        },
    ),
    (
        2006,
        {
            "era_code": "NBE_CT_79",
            "normativa": "NBE-CT-79 (RD 2429/1979)",
            "u_fachada": 1.35,
            "u_cubierta": 1.15,
            "u_suelo": 1.10,
            "u_huecos": 4.20,
            "factor_solar_huecos": 0.75,
        },
    ),
    (
        2013,
        {
            "era_code": "CTE_2006",
            "normativa": "CTE DB-HE 2006 (RD 314/2006)",
            "u_fachada": 0.73,
            "u_cubierta": 0.45,
            "u_suelo": 0.50,
            "u_huecos": 3.10,
            "factor_solar_huecos": 0.68,
        },
    ),
    (
        2019,
        {
            "era_code": "CTE_2013",
            "normativa": "CTE DB-HE 2013 (Orden FOM/1635/2013)",
            "u_fachada": 0.52,
            "u_cubierta": 0.38,
            "u_suelo": 0.44,
            "u_huecos": 2.30,
            "factor_solar_huecos": 0.62,
        },
    ),
    (
        9999,
        {
            "era_code": "CTE_2019",
            "normativa": "CTE DB-HE 2019 / 2022 (RD 732/2019)",
            "u_fachada": 0.38,
            "u_cubierta": 0.30,
            "u_suelo": 0.36,
            "u_huecos": 1.80,
            "factor_solar_huecos": 0.56,
        },
    ),
]


def infer_climate_zone(municipio: str = "", provincia: str = "", default: str = "C2") -> str:
    for candidate in (municipio, provincia):
        key = (candidate or "").strip().lower()
        if key in CLIMATE_ZONE_BY_MUNICIPIO:
            return CLIMATE_ZONE_BY_MUNICIPIO[key]
    return default


def get_envelope_defaults_for_year(anio_construccion: int, climate_zone: str = "C2") -> dict[str, Any]:
    """Devuelve los valores por defecto reglamentarios de CE3X según año de construcción y zona."""
    year = anio_construccion or 1975
    base = ENVELOPE_DEFAULTS_BY_ERA[0][1]
    for max_year, spec in ENVELOPE_DEFAULTS_BY_ERA:
        if year <= max_year:
            base = dict(spec)
            break

    # Ajuste ligero por zona climática severa en invierno (D/E) a partir de CTE 2006
    if year >= 2007 and climate_zone and climate_zone[0].upper() in ("D", "E"):
        base["u_fachada"] = round(base["u_fachada"] * 0.88, 2)
        base["u_cubierta"] = round(base["u_cubierta"] * 0.88, 2)
        base["u_huecos"] = round(base["u_huecos"] * 0.90, 2)
    return base


def default_seasonal_efficiency(tipo_equipo: str, combustible: str, servicio: str) -> float:
    """Rendimiento estacional (eta / SCOP / SEER) por defecto según CE3X."""
    tipo = (tipo_equipo or "").lower()
    comb = (combustible or "").lower()
    serv = (servicio or "").lower()

    if "aeroterm" in tipo or "aeroterm" in comb:
        return 3.40 if "refrig" not in serv else 3.60
    if "bomba" in tipo or "split" in tipo or "inverter" in tipo:
        return 2.90 if "refrig" in serv else 2.75
    if "condens" in tipo:
        return 0.96
    if "caldera" in tipo:
        return 0.86 if comb in ("gas_natural", "glp") else 0.82
    if "termo" in tipo or "radiador" in tipo or comb == "electricidad":
        return 0.98
    return 0.85


def rating_from_primary_energy(pe_kwh_m2: float, climate_zone: str = "C2") -> str:
    """Escala oficial aproximada A-G para consumo de energía primaria no renovable (kWh/m²·año)."""
    win_factor, _ = CLIMATE_SEVERITY.get(climate_zone, (0.92, 0.85))
    scale = 0.75 + 0.25 * win_factor
    thresholds = [42.0, 72.0, 112.0, 155.0, 210.0, 260.0]
    letters = ["A", "B", "C", "D", "E", "F"]
    for limit, letter in zip(thresholds, letters):
        if pe_kwh_m2 <= limit * scale:
            return letter
    return "G"


def rating_from_co2(co2_kg_m2: float, climate_zone: str = "C2") -> str:
    """Escala oficial aproximada A-G para emisiones de CO₂ (kg CO₂/m²·año)."""
    win_factor, _ = CLIMATE_SEVERITY.get(climate_zone, (0.92, 0.85))
    scale = 0.75 + 0.25 * win_factor
    thresholds = [8.5, 14.5, 22.5, 32.5, 46.0, 58.0]
    letters = ["A", "B", "C", "D", "E", "F"]
    for limit, letter in zip(thresholds, letters):
        if co2_kg_m2 <= limit * scale:
            return letter
    return "G"
