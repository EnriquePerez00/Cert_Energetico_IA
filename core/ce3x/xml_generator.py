"""Generador y validador del archivo XML oficial de intercambio del MITECO (DatosEnergeticosDelEdificio v2.1)."""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from typing import Any
from xml.dom import minidom

from core.ce3x.schemas import Ce3xCalculationResult, Ce3xNormalizedPayload

VALID_RATINGS = {"A", "B", "C", "D", "E", "F", "G"}

REQUIRED_PATHS = (
    "IdentificacionEdificio/Procedimiento",
    "IdentificacionEdificio/TipoDeEdificio",
    "IdentificacionEdificio/NormativaVigente",
    "IdentificacionEdificio/ReferenciaCatastral",
    "IdentificacionEdificio/Municipio",
    "IdentificacionEdificio/ZonaClimatica",
    "IdentificacionEdificio/AnoConstruccion",
    "DatosGeneralesyGeometria/SuperficieUtilHabitable",
    "Demanda/DemandaCalefaccion",
    "Demanda/DemandaRefrigeracion",
    "Consumo/EnergiaPrimariaNoRenovable",
    "EmisionesCO2",
    "Calificacion/CalificacionEnergiaPrimaria",
    "Calificacion/CalificacionEmisionesCO2",
    "MedidasDeMejora/MedidaDeMejora/Nombre",
)


def _sub(parent: ET.Element, tag: str, text: Any) -> ET.Element:
    elem = ET.SubElement(parent, tag)
    if text is not None:
        elem.text = str(text)
    return elem


def build_miteco_xml(
    payload: Ce3xNormalizedPayload,
    result: Ce3xCalculationResult,
) -> str:
    """Ensambla el XML canónico del MITECO (v2.1) compatible con ICAEN y demás CC. AA."""
    cad = payload.cadastral_data
    env = payload.envelope
    cert = payload.certificador or {}

    root = ET.Element("DatosEnergeticosDelEdificio", attrib={"version": "2.1"})

    cert_el = ET.SubElement(root, "DatosDelCertificador")
    _sub(cert_el, "NombreyApellidos", cert.get("name") or "Pendiente validación técnico competente")
    _sub(cert_el, "NIF", cert.get("nif") or "")
    _sub(cert_el, "RazonSocial", cert.get("college") or "")
    _sub(cert_el, "Titulacion", cert.get("qualification") or "Técnico Competente Habilitado")
    _sub(cert_el, "NumeroColegiado", cert.get("collegiate_no") or "")
    _sub(cert_el, "Fecha", cert.get("inspection_date") or date.today().isoformat())

    id_el = ET.SubElement(root, "IdentificacionEdificio")
    _sub(id_el, "NombreDelEdificio", cad.direccion or f"Inmueble {cad.cadastral_reference}")
    _sub(id_el, "Procedimiento", result.procedure_version)
    _sub(id_el, "AlcanceInformacionXML", "2.1")
    _sub(id_el, "TipoDeEdificio", payload.building_type)
    _sub(id_el, "NormativaVigente", cad.normativa_termica)
    _sub(id_el, "ReferenciaCatastral", cad.cadastral_reference)
    _sub(id_el, "Direccion", cad.direccion)
    _sub(id_el, "Municipio", cad.municipio)
    _sub(id_el, "Provincia", cad.provincia)
    _sub(id_el, "ComunidadAutonoma", cad.ccaa)
    _sub(id_el, "ZonaClimatica", result.climate_zone)
    _sub(id_el, "AnoConstruccion", cad.anio_construccion)

    geom_el = ET.SubElement(root, "DatosGeneralesyGeometria")
    _sub(geom_el, "NumeroDePlantasSobreRasante", cad.plantas_sobre_rasante)
    _sub(geom_el, "SuperficieUtilHabitable", f"{payload.useful_area_m2:.2f}")
    sup_c = cad.superficie_construida_m2 or round(payload.useful_area_m2 * 1.15, 2)
    _sub(geom_el, "SuperficieConstruida", f"{sup_c:.2f}")
    _sub(geom_el, "AlturaLibrePlanta", f"{env.altura_libre_m:.2f}")
    _sub(geom_el, "VolumenEspacioHabitable", f"{payload.useful_area_m2 * env.altura_libre_m:.2f}")
    _sub(geom_el, "OrientacionPrincipal", env.orientacion_principal)

    env_el = ET.SubElement(root, "DatosEnvolventeTermica")
    _sub(env_el, "ModoDefinicion", env.modo_definicion)
    _sub(env_el, "TransmitanciaFachada", f"{env.u_fachada:.2f}")
    _sub(env_el, "TransmitanciaCubierta", f"{env.u_cubierta:.2f}")
    _sub(env_el, "TransmitanciaSuelo", f"{env.u_suelo:.2f}")
    _sub(env_el, "TransmitanciaHuecos", f"{env.u_huecos:.2f}")
    _sub(env_el, "PuentesTermicosPorDefecto", str(env.puentes_termicos_por_defecto).lower())

    inst_el = ET.SubElement(root, "InstalacionesTermicas")
    for eq in payload.hvac_systems:
        eq_el = ET.SubElement(inst_el, "Equipo")
        _sub(eq_el, "Tipo", eq.tipo_equipo)
        _sub(eq_el, "Servicio", eq.servicio)
        _sub(eq_el, "Combustible", eq.combustible)
        if eq.potencia_nominal_kw is not None:
            _sub(eq_el, "PotenciaNominalKw", f"{eq.potencia_nominal_kw:.2f}")
        eff = eq.cop_scop if eq.cop_scop else ((eq.rendimiento_nominal_pct / 100.0) if eq.rendimiento_nominal_pct else 0.86)
        _sub(eq_el, "RendimientoEstacional", f"{eff:.2f}")
        marca_mod = " ".join(p for p in (eq.marca, eq.modelo) if p)
        if marca_mod:
            _sub(eq_el, "MarcaModelo", marca_mod)

    dem_el = ET.SubElement(root, "Demanda")
    _sub(dem_el, "DemandaCalefaccion", f"{result.heating_demand_kwh_m2:.2f}")
    _sub(dem_el, "DemandaRefrigeracion", f"{result.cooling_demand_kwh_m2:.2f}")
    _sub(dem_el, "DemandaACS", f"{result.acs_demand_kwh_m2:.2f}")

    con_el = ET.SubElement(root, "Consumo")
    _sub(con_el, "EnergiaPrimariaNoRenovable", f"{result.primary_energy_kwh_m2:.2f}")
    _sub(con_el, "EnergiaFinalTotal", f"{result.final_energy_kwh_m2:.2f}")

    _sub(root, "EmisionesCO2", f"{result.co2_kg_m2:.2f}")

    cal_el = ET.SubElement(root, "Calificacion")
    _sub(cal_el, "CalificacionEnergiaPrimaria", result.rating_primary_energy)
    _sub(cal_el, "CalificacionEmisionesCO2", result.rating_co2)

    meds_el = ET.SubElement(root, "MedidasDeMejora")
    for m in result.measures:
        m_el = ET.SubElement(meds_el, "MedidaDeMejora")
        _sub(m_el, "Nombre", m.nombre)
        _sub(m_el, "Categoria", m.categoria)
        _sub(m_el, "Descripcion", m.descripcion)
        _sub(m_el, "AhorroEnergiaPrimariaPct", f"{m.ahorro_energia_primaria_pct:.1f}")
        _sub(m_el, "NuevaEnergiaPrimariaNoRenovable", f"{m.nueva_energia_primaria_kwh_m2:.2f}")
        _sub(m_el, "NuevasEmisionesCO2", f"{m.nuevas_emisiones_co2_kg_m2:.2f}")
        _sub(m_el, "NuevaCalificacion", m.nueva_calificacion)
        _sub(m_el, "CosteEstimadoEur", f"{m.coste_estimado_eur:.0f}")
        _sub(m_el, "PlazoAmortizacionAnos", f"{m.plazo_amortizacion_anos:.1f}")

    rough = ET.tostring(root, encoding="utf-8")
    parsed = minidom.parseString(rough)
    return parsed.toprettyxml(indent="  ", encoding="utf-8").decode("utf-8")


def validate_miteco_xml_content(xml_content: str) -> tuple[bool, list[str], dict[str, Any]]:
    """Valida estructuralmente el XML frente al esquema oficial DatosEnergeticosDelEdificio v2.1."""
    errors: list[str] = []
    metrics: dict[str, Any] = {}

    try:
        root = ET.fromstring(xml_content.encode("utf-8"))
    except ET.ParseError as exc:
        return False, [f"XML mal formado: {exc}"], metrics

    root_tag = root.tag.split("}")[-1]
    if root_tag != "DatosEnergeticosDelEdificio":
        errors.append(f"Elemento raíz inválido: '{root_tag}' (esperado 'DatosEnergeticosDelEdificio').")

    for req_path in REQUIRED_PATHS:
        elem = root.find(req_path)
        if elem is None or not (elem.text or "").strip():
            errors.append(f"Falta elemento obligatorio: {req_path}")

    # Validar letras A-G
    for tag_path, key in (
        ("Calificacion/CalificacionEnergiaPrimaria", "rating_primary_energy"),
        ("Calificacion/CalificacionEmisionesCO2", "rating_co2"),
    ):
        el = root.find(tag_path)
        if el is not None and el.text:
            val = el.text.strip().upper()
            metrics[key] = val
            if val not in VALID_RATINGS:
                errors.append(f"Calificación inválida en {tag_path}: '{val}'")

    # Validar métricas numéricas
    for tag_path, key in (
        ("DatosGeneralesyGeometria/SuperficieUtilHabitable", "useful_area_m2"),
        ("Demanda/DemandaCalefaccion", "heating_demand_kwh_m2"),
        ("Demanda/DemandaRefrigeracion", "cooling_demand_kwh_m2"),
        ("Consumo/EnergiaPrimariaNoRenovable", "primary_energy_kwh_m2"),
        ("EmisionesCO2", "co2_kg_m2"),
    ):
        el = root.find(tag_path)
        if el is not None and el.text:
            try:
                num = float(el.text.strip().replace(",", "."))
                metrics[key] = num
                if num < 0:
                    errors.append(f"Valor negativo inválido en {tag_path}: {num}")
            except ValueError:
                errors.append(f"Valor no numérico en {tag_path}: '{el.text}'")

    rc_el = root.find("IdentificacionEdificio/ReferenciaCatastral")
    if rc_el is not None and rc_el.text:
        metrics["cadastral_reference"] = rc_el.text.strip().upper()
    proc_el = root.find("IdentificacionEdificio/Procedimiento")
    if proc_el is not None and proc_el.text:
        metrics["procedure"] = proc_el.text.strip()
    zone_el = root.find("IdentificacionEdificio/ZonaClimatica")
    if zone_el is not None and zone_el.text:
        metrics["climate_zone"] = zone_el.text.strip()

    measures = root.findall("MedidasDeMejora/MedidaDeMejora")
    metrics["measures_count"] = len(measures)
    if len(measures) < 1:
        errors.append("Debe incluirse al menos una medida de mejora en MedidasDeMejora.")

    return len(errors) == 0, errors, metrics


def write_miteco_xml(
    payload: Ce3xNormalizedPayload,
    result: Ce3xCalculationResult,
    output_path: str | Path,
) -> tuple[Path, str, bool, list[str]]:
    """Escribe el XML oficial MITECO en disco, calcula SHA-256 y ejecuta la validación."""
    xml_text = build_miteco_xml(payload, result)
    valid, errors, _ = validate_miteco_xml_content(xml_text)
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    xml_bytes = xml_text.encode("utf-8")
    path.write_bytes(xml_bytes)
    digest = hashlib.sha256(xml_bytes).hexdigest()
    return path, digest, valid, errors
