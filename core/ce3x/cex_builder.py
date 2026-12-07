"""Compilador de archivos de proyecto CE3X (.cex) estructurados en formato INI."""

from __future__ import annotations

import configparser
import json
from pathlib import Path

from core.ce3x.schemas import Ce3xNormalizedPayload


def build_cex_content(payload: Ce3xNormalizedPayload) -> str:
    """Genera el contenido de texto plano estructurado .cex a partir de un payload validado."""
    cad = payload.cadastral_data
    env = payload.envelope
    useful = round(payload.useful_area_m2, 2)
    volume = round(useful * env.altura_libre_m, 2)
    fachada_m2 = round(env.superficie_fachada_m2 or (useful * 0.42), 2)
    huecos_m2 = round(env.superficie_huecos_m2 or (fachada_m2 * 0.22), 2)

    lines: list[str] = [
        "# Proyecto CE3X generado automáticamente por Cert_Energetico_IA",
        f"# Procedimiento: {payload.procedure_version}",
        "",
        "[DATOS_GENERALES]",
        f"procedimiento = {payload.procedure_version}",
        f"referencia_catastral = {cad.cadastral_reference}",
        f"direccion = {cad.direccion}",
        f"municipio = {cad.municipio}",
        f"provincia = {cad.provincia}",
        f"comunidad_autonoma = {cad.ccaa}",
        f"zona_climatica = {cad.climate_zone}",
        f"anio_construccion = {cad.anio_construccion}",
        f"normativa_termica = {cad.normativa_termica}",
        f"tipo_edificio = {payload.building_type}",
        f"fase_cee = {payload.cee_phase}",
        f"superficie_util_m2 = {useful}",
        f"superficie_construida_m2 = {cad.superficie_construida_m2 or round(useful * 1.15, 2)}",
        f"altura_libre_m = {env.altura_libre_m}",
        f"volumen_habitable_m3 = {volume}",
        f"plantas_sobre_rasante = {cad.plantas_sobre_rasante}",
        f"catalogacion_patrimonial = {str(payload.catalogacion_patrimonial).lower()}",
        "",
        "[ENVOLVENTE]",
        f"modo_definicion = {env.modo_definicion}",
        f"orientacion_principal = {env.orientacion_principal}",
        f"posicion_en_bloque = {env.posicion_en_bloque}",
        f"superficie_fachada_m2 = {fachada_m2}",
        f"superficie_huecos_m2 = {huecos_m2}",
        f"u_fachada = {env.u_fachada}",
        f"u_cubierta = {env.u_cubierta}",
        f"u_suelo = {env.u_suelo}",
        f"u_huecos = {env.u_huecos}",
        f"factor_solar_huecos = {env.factor_solar_huecos}",
        f"puentes_termicos_por_defecto = {str(env.puentes_termicos_por_defecto).lower()}",
        f"tipo_ventanas = {env.tipo_ventanas or 'por_defecto_ce3x'}",
        f"tipo_vidrio = {env.tipo_vidrio or 'por_defecto_ce3x'}",
        f"protecciones_solares = {env.protecciones_solares or 'sin_especificar'}",
        "",
        "[INSTALACIONES]",
        f"num_equipos = {len(payload.hvac_systems)}",
    ]

    for idx, eq in enumerate(payload.hvac_systems, start=1):
        lines.extend(
            [
                f"equipo_{idx}_tipo = {eq.tipo_equipo}",
                f"equipo_{idx}_servicio = {eq.servicio}",
                f"equipo_{idx}_combustible = {eq.combustible}",
                f"equipo_{idx}_potencia_kw = {eq.potencia_nominal_kw or ''}",
                f"equipo_{idx}_rendimiento_pct = {eq.rendimiento_nominal_pct or ''}",
                f"equipo_{idx}_cop_scop = {eq.cop_scop or ''}",
                f"equipo_{idx}_marca = {eq.marca or ''}",
                f"equipo_{idx}_modelo = {eq.modelo or ''}",
            ]
        )

    lines.extend(
        [
            "",
            "[PAYLOAD_JSON]",
            f"normalized_json = {json.dumps(payload.model_dump(mode='json'), ensure_ascii=False)}",
            "",
        ]
    )
    return "\n".join(lines)


def write_cex_file(payload: Ce3xNormalizedPayload, output_path: str | Path) -> Path:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build_cex_content(payload), encoding="utf-8")
    return path


def load_payload_from_cex(cex_path: str | Path) -> Ce3xNormalizedPayload:
    """Reconstruye un Ce3xNormalizedPayload desde un archivo .cex compilado."""
    path = Path(cex_path)
    if not path.exists():
        raise FileNotFoundError(f"Archivo .cex no encontrado: {path}")

    parser = configparser.ConfigParser(interpolation=None)
    parser.read(path, encoding="utf-8")

    if parser.has_option("PAYLOAD_JSON", "normalized_json"):
        raw = json.loads(parser.get("PAYLOAD_JSON", "normalized_json"))
        return Ce3xNormalizedPayload.model_validate(raw)

    # Reconstrucción desde secciones INI estándar [DATOS_GENERALES], [ENVOLVENTE], [INSTALACIONES]
    dg = parser["DATOS_GENERALES"]
    env = parser["ENVOLVENTE"]
    hvac: list[dict[str, object]] = []
    if parser.has_section("INSTALACIONES"):
        inst = parser["INSTALACIONES"]
        count = inst.getint("num_equipos", fallback=0)
        for i in range(1, count + 1):
            hvac.append(
                {
                    "tipo_equipo": inst.get(f"equipo_{i}_tipo", "caldera_estandar"),
                    "servicio": inst.get(f"equipo_{i}_servicio", "calefaccion_acs"),
                    "combustible": inst.get(f"equipo_{i}_combustible", "gas_natural"),
                    "potencia_nominal_kw": float(inst.get(f"equipo_{i}_potencia_kw")) if inst.get(f"equipo_{i}_potencia_kw") else None,
                    "rendimiento_nominal_pct": float(inst.get(f"equipo_{i}_rendimiento_pct")) if inst.get(f"equipo_{i}_rendimiento_pct") else None,
                    "cop_scop": float(inst.get(f"equipo_{i}_cop_scop")) if inst.get(f"equipo_{i}_cop_scop") else None,
                    "marca": inst.get(f"equipo_{i}_marca") or None,
                    "modelo": inst.get(f"equipo_{i}_modelo") or None,
                }
            )

    return Ce3xNormalizedPayload.model_validate(
        {
            "procedure_version": dg.get("procedimiento", "CE3X v3.2"),
            "cadastral_data": {
                "cadastral_reference": dg.get("referencia_catastral", "0000000XX0000X0000XX"),
                "direccion": dg.get("direccion", ""),
                "municipio": dg.get("municipio", "Barcelona"),
                "provincia": dg.get("provincia", "BARCELONA"),
                "ccaa": dg.get("comunidad_autonoma", "ES-CT"),
                "climate_zone": dg.get("zona_climatica", "C2"),
                "anio_construccion": dg.getint("anio_construccion", fallback=1975),
                "normativa_termica": dg.get("normativa_termica", ""),
                "superficie_construida_m2": dg.getfloat("superficie_construida_m2", fallback=95.0),
                "plantas_sobre_rasante": dg.getint("plantas_sobre_rasante", fallback=5),
            },
            "useful_area_m2": dg.getfloat("superficie_util_m2", fallback=80.0),
            "building_type": dg.get("tipo_edificio", "vivienda_bloque"),
            "cee_phase": dg.get("fase_cee", "existente"),
            "catalogacion_patrimonial": dg.getboolean("catalogacion_patrimonial", fallback=False),
            "envelope": {
                "modo_definicion": env.get("modo_definicion", "por_defecto_ce3x"),
                "orientacion_principal": env.get("orientacion_principal", "S"),
                "posicion_en_bloque": env.get("posicion_en_bloque", "intermedia"),
                "u_fachada": env.getfloat("u_fachada", fallback=1.80),
                "u_cubierta": env.getfloat("u_cubierta", fallback=1.40),
                "u_suelo": env.getfloat("u_suelo", fallback=1.20),
                "u_huecos": env.getfloat("u_huecos", fallback=4.50),
                "factor_solar_huecos": env.getfloat("factor_solar_huecos", fallback=0.75),
                "altura_libre_m": dg.getfloat("altura_libre_m", fallback=2.50),
                "puentes_termicos_por_defecto": env.getboolean("puentes_termicos_por_defecto", fallback=True),
            },
            "hvac_systems": hvac,
        }
    )
