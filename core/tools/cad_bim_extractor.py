"""Tool/Skill: CadBimExtractorTool — Fase 1: Ingesta nativa de archivos de arquitectura CAD/BIM/Mediciones/GML.

Soporta de forma nativa (coste $0, sin dependencias externas obligatorias, con hooks opcionales a
`ifcopenshell`, `ezdxf` y `ODAFileConverter`/`dwg2dxf` cuando están instalados):
  - `.ifc` (IFC2x3 / IFC4 STEP-21 OpenBIM: Revit, Archicad, CYPE Architecture, Allplan)
  - `.dxf` (AutoCAD ASCII DXF: capas, polilíneas cerradas de áreas, cajetines TEXT/MTEXT/ATTRIB, bloques)
  - `.dwg` (AutoCAD binario: detección de versión AC10xx + conversión headless a DXF si hay ODA/LibreDWG)
  - `.bc3` (FIEBDC-3 mediciones y presupuestos: Presto, Arquímedes/CYPE, TCQ)
  - `.gml` (Catastro INSPIRE Building / CadastralParcel)
"""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from core.models.expediente import (
    CerramientoEnvolvente,
    EquipoTermico,
    ZonaTermica,
)


CAD_BIM_EXTENSIONS = {".ifc", ".dxf", ".dwg", ".bc3", ".gml"}

# Escala de unidades DXF ($INSUNITS) a metros
_DXF_INSUNITS_TO_METERS: dict[int, float] = {
    1: 0.0254,   # pulgadas
    2: 0.3048,   # pies
    4: 0.001,    # milímetros
    5: 0.01,     # centímetros
    6: 1.0,      # metros
}

_NON_HABITABLE_SPACE_KEYWORDS = (
    "terraza",
    "balcon",
    "balcón",
    "garaje",
    "parking",
    "aparcamiento",
    "trastero",
    "patio",
    "patio de luces",
    "cubierta",
    "azotea",
    "cuarto instalaciones",
    "cuarto de instalaciones",
    "portal",
    "escalera comun",
    "escalera común",
    "ascensor",
    "exterior",
    "jardin",
    "jardín",
)

_U_VALUE_RE = re.compile(
    r"\bU\s*[=:]\s*(\d+(?:[.,]\d{1,3})?)\s*(?:W/m[2²]K|W/m[2²]·K)?",
    re.IGNORECASE,
)
_G_VALUE_RE = re.compile(
    r"\bg\s*[=:]\s*(0[.,]\d{1,2})\b",
    re.IGNORECASE,
)
_ISOLATION_THICK_RE = re.compile(
    r"(?:lana\s+(?:mineral|de\s+roca)|xps|eps|poliestireno|poliuretano|sate|aislamiento\s+t[ée]rmico)[^\n;]{0,60}?(\d{2,3})\s*mm\b",
    re.IGNORECASE,
)
_COP_SCOP_RE = re.compile(r"\b(?:scop|cop)\s*[=:]?\s*(\d(?:[.,]\d{1,2})?)\b", re.IGNORECASE)
_EER_SEER_RE = re.compile(r"\b(?:seer|eer)\s*[=:]?\s*(\d(?:[.,]\d{1,2})?)\b", re.IGNORECASE)
_KW_RE = re.compile(r"\b(\d{1,3}(?:[.,]\d{1,2})?)\s*kW\b", re.IGNORECASE)


@dataclass
class CadBimExtractionResult:
    """Resultado estructurado de la extracción CAD/BIM/BC3/GML."""

    format_kind: str  # "ifc" | "dxf" | "dwg" | "bc3" | "gml"
    extracted_fields: dict[str, Any] = field(default_factory=dict)
    zonas_termicas: list[ZonaTermica] = field(default_factory=list)
    cerramientos: list[CerramientoEnvolvente] = field(default_factory=list)
    equipos_termicos: list[EquipoTermico] = field(default_factory=list)
    raw_text_summary: str = ""
    notes: list[str] = field(default_factory=list)
    confidence: float = 0.90


def _polygon_area_2d(pts: list[tuple[float, float]]) -> float:
    """Fórmula del zapatero (Shoelace) para el área de un polígono 2D cerrado."""
    if len(pts) < 3:
        return 0.0
    acc = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        acc += x1 * y2 - x2 * y1
    return abs(acc) * 0.5


def _azimuth_deg_to_cardinal(deg: float) -> str:
    """Convierte un ángulo en grados (0=N, 90=E, 180=S, 270=O) a orientación cardinal."""
    norm = deg % 360.0
    dirs = ["N", "NE", "E", "SE", "S", "SO", "O", "NO"]
    idx = int((norm + 22.5) // 45.0) % 8
    return dirs[idx]


def _is_habitable_space(name: str) -> bool:
    low = (name or "").strip().lower()
    if not low:
        return True
    return not any(k in low for k in _NON_HABITABLE_SPACE_KEYWORDS)


class CadBimExtractorTool:
    """Extrae geometría, envolvente, zonas térmicas, instalaciones y metadatos de archivos CAD/BIM."""

    name = "cad_bim_extractor"
    description = (
        "Parsea archivos técnicos de arquitectura e ingeniería (.ifc, .dxf, .dwg, .bc3, .gml) "
        "para inferir zonas térmicas, cerramientos con transmitancia U, equipos HVAC, orientación y "
        "datos catastrales/edificatorios."
    )

    @staticmethod
    def is_cad_bim_file(filename: str) -> bool:
        return Path(filename or "").suffix.lower() in CAD_BIM_EXTENSIONS

    def extract(
        self,
        filename: str,
        content_bytes: bytes,
        source_label: str,
    ) -> CadBimExtractionResult:
        ext = Path(filename or "").suffix.lower()
        if ext == ".ifc":
            return self._parse_ifc(content_bytes, source_label)
        if ext == ".dxf":
            return self._parse_dxf(content_bytes, source_label)
        if ext == ".dwg":
            return self._parse_dwg(filename, content_bytes, source_label)
        if ext == ".bc3":
            return self._parse_bc3(content_bytes, source_label)
        if ext == ".gml":
            return self._parse_gml(content_bytes, source_label)
        return CadBimExtractionResult(format_kind="unknown", notes=[f"Formato no reconocido: {ext}"])

    # ------------------------------------------------------------------
    # 1. IFC2x3 / IFC4 (STEP-21 OpenBIM)
    # ------------------------------------------------------------------
    def _parse_ifc(self, content_bytes: bytes, source_label: str) -> CadBimExtractionResult:
        res = CadBimExtractionResult(format_kind="ifc", confidence=0.92)
        text = content_bytes.decode("utf-8", errors="ignore")
        if "ISO-10303-21" not in text and "IFC" not in text.upper():
            res.notes.append("El archivo .ifc no contiene cabecera STEP-21 válida.")
            res.confidence = 0.5
            return res

        # Extraer versión del esquema IFC (IFC2X3 / IFC4 / IFC4X3)
        if m_schema := re.search(r"FILE_SCHEMA\s*\(\s*\(\s*'([^']+)'", text, re.IGNORECASE):
            res.notes.append(f"Esquema OpenBIM detectado: {m_schema.group(1)}")

        # Parsear entidades STEP: #ID=IFCTYPE(args...);
        entities: dict[str, tuple[str, str]] = {}
        for m in re.finditer(r"#(\d+)\s*=\s*(IFC[A-Z0-9_]+)\s*\(([^;]*)\)\s*;", text, re.IGNORECASE | re.DOTALL):
            entities[m.group(1)] = (m.group(2).upper(), m.group(3).strip())

        def _extract_quoted(args_str: str) -> list[str]:
            return re.findall(r"'((?:[^']|'')*)'", args_str)

        # Recopilar propiedades Pset (ThermalTransmittance, NetFloorArea, IsExternal, GlazingAreaFraction, NetHeight)
        pset_u_values: list[float] = []
        pset_g_values: list[float] = []
        space_areas: list[float] = []
        space_heights: list[float] = []
        prop_by_name: dict[str, list[Any]] = {}

        for _eid, (etype, args) in entities.items():
            if etype == "IFCPROPERTYSINGLEVALUE":
                q = _extract_quoted(args)
                if not q:
                    continue
                pname = q[0].strip()
                m_num = re.search(r"\(\s*(-?\d+(?:\.\d+)?)\s*\)", args)
                if m_num:
                    num_val = float(m_num.group(1))
                    prop_by_name.setdefault(pname.lower(), []).append(num_val)
                    if pname.lower() in ("thermaltransmittance", "uvalue", "u_value"):
                        pset_u_values.append(num_val)
                    elif pname.lower() in ("solarheatgaincoefficient", "glazingareafraction", "factor_solar"):
                        pset_g_values.append(num_val)
                    elif pname.lower() in ("netfloorarea", "grossfloorarea", "area"):
                        space_areas.append(num_val)
                    elif pname.lower() in ("netheight", "finishceilingheight", "altura_libre"):
                        if 1.8 <= num_val <= 12.0:
                            space_heights.append(num_val)
            elif etype in ("IFCQUANTITYAREA", "IFCQUANTITYLENGTH"):
                q = _extract_quoted(args)
                if not q:
                    continue
                qname = q[0].lower()
                nums = re.findall(r",\s*(\d+(?:\.\d+)?)\s*(?:,|$)", args)
                if nums:
                    val = float(nums[-1])
                    if etype == "IFCQUANTITYAREA" and any(k in qname for k in ("netfloor", "area", "superficie")):
                        space_areas.append(val)
                    elif etype == "IFCQUANTITYLENGTH" and any(k in qname for k in ("height", "altura")):
                        if 1.8 <= val <= 12.0:
                            space_heights.append(val)

        # IfcPostalAddress -> dirección, municipio, CP
        for _eid, (etype, args) in entities.items():
            if etype == "IFCPOSTALADDRESS":
                q = _extract_quoted(args)
                for token in q:
                    tok = token.strip()
                    if re.fullmatch(r"\d{5}", tok) and "codigo_postal" not in res.extracted_fields:
                        res.extracted_fields["codigo_postal"] = tok
                    elif any(k in tok.lower() for k in ("barcelona", "madrid", "girona", "tarragona", "lleida", "valencia", "sevilla")):
                        res.extracted_fields.setdefault("municipio", tok)
                    elif re.search(r"\d{1,4}", tok) and len(tok) >= 5 and "direccion" not in res.extracted_fields:
                        res.extracted_fields["direccion"] = tok

        # IfcSite -> coordenadas geográficas (RefLatitude, RefLongitude en grados, minutos, segundos)
        for _eid, (etype, args) in entities.items():
            if etype == "IFCSITE":
                tuples = re.findall(r"\(\s*(-?\d+)\s*,\s*(-?\d+)\s*,\s*(-?\d+)(?:\s*,\s*(-?\d+))?\s*\)", args)
                if len(tuples) >= 2:
                    def _dms(t: tuple[str, ...]) -> float:
                        d, m_, s = int(t[0]), int(t[1]), int(t[2])
                        sign = -1.0 if d < 0 else 1.0
                        return sign * (abs(d) + abs(m_) / 60.0 + abs(s) / 3600.0)
                    lat = _dms(tuples[0])
                    lon = _dms(tuples[1])
                    if -90 <= lat <= 90 and -180 <= lon <= 180 and (lat != 0 or lon != 0):
                        res.extracted_fields["coordenadas_geo"] = f"{lat:.6f}, {lon:.6f}"

        # IfcBuildingStorey -> plantas sobre rasante
        storeys: list[str] = []
        for _eid, (etype, args) in entities.items():
            if etype == "IFCBUILDINGSTOREY":
                q = _extract_quoted(args)
                sname = q[1] if len(q) > 1 else (q[0] if q else "Planta")
                if not any(k in sname.lower() for k in ("sotano", "sótano", "basement", "garaje", "subterraneo", "-1", "-2")):
                    storeys.append(sname)
        if storeys:
            res.extracted_fields["plantas_sobre_rasante"] = len(storeys)

        # IfcZone / IfcSpace -> zonas térmicas y superficie útil
        zones_count = 0
        for _eid, (etype, args) in entities.items():
            if etype == "IFCZONE":
                zones_count += 1
        if zones_count > 1:
            res.extracted_fields["numero_viviendas"] = zones_count

        spaces: list[ZonaTermica] = []
        idx_area = 0
        for _eid, (etype, args) in entities.items():
            if etype == "IFCSPACE":
                q = _extract_quoted(args)
                name = (q[2] if len(q) > 2 and q[2] else (q[1] if len(q) > 1 else "Estancia")).strip()
                area_val: Optional[float] = None
                if m_area := re.search(r"(\d+(?:[.,]\d{1,2})?)\s*(?:m2|m²)", name, re.IGNORECASE):
                    area_val = float(m_area.group(1).replace(",", "."))
                elif idx_area < len(space_areas):
                    area_val = round(space_areas[idx_area], 2)
                    idx_area += 1
                hab = _is_habitable_space(name)
                spaces.append(
                    ZonaTermica(
                        nombre=name,
                        uso="Residencial" if hab else "No habitable",
                        superficie_util_m2=area_val,
                        altura_libre_m=round(sum(space_heights) / len(space_heights), 2) if space_heights else None,
                        acondicionada=hab,
                        source=source_label,
                    )
                )
        res.zonas_termicas = spaces
        conditioned_areas = [z.superficie_util_m2 for z in spaces if z.acondicionada and z.superficie_util_m2]
        if conditioned_areas:
            res.extracted_fields["superficie_util_m2"] = round(sum(conditioned_areas), 2)
        elif space_areas:
            res.extracted_fields["superficie_util_m2"] = round(sum(space_areas), 2)

        if space_heights:
            res.extracted_fields["altura_libre_m"] = round(sum(space_heights) / len(space_heights), 2)

        # Orientación desde TrueNorth (IfcDirection)
        if m_tn := re.search(r"IFCDIRECTION\s*\(\s*\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\)\s*\)", text, re.IGNORECASE):
            dx, dy = float(m_tn.group(1)), float(m_tn.group(2))
            if dx != 0 or dy != 0:
                deg = math.degrees(math.atan2(dx, dy))
                res.extracted_fields["orientacion"] = _azimuth_deg_to_cardinal(deg)

        # Envolvente: IfcWall / IfcWallStandardCase, IfcRoof, IfcSlab, IfcWindow
        wall_count = 0
        roof_count = 0
        slab_count = 0
        window_count = 0
        for _eid, (etype, args) in entities.items():
            if etype in ("IFCWALL", "IFCWALLSTANDARDCASE"):
                wall_count += 1
            elif etype == "IFCROOF":
                roof_count += 1
            elif etype == "IFCSLAB":
                slab_count += 1
            elif etype == "IFCWINDOW":
                window_count += 1

        u_wall = next((u for u in pset_u_values if 0.1 <= u <= 3.5), None)
        u_win = next((u for u in pset_u_values if 0.6 <= u <= 6.0 and u != u_wall), None) or (
            u_wall if window_count and not wall_count else None
        )
        if wall_count:
            res.cerramientos.append(
                CerramientoEnvolvente(
                    nombre=f"Fachadas IFC ({wall_count} muros)",
                    tipo="fachada",
                    orientacion=res.extracted_fields.get("orientacion"),
                    transmitancia_u_w_m2k=u_wall,
                    source=source_label,
                )
            )
        if roof_count:
            res.cerramientos.append(
                CerramientoEnvolvente(
                    nombre=f"Cubiertas IFC ({roof_count} elementos)",
                    tipo="cubierta",
                    transmitancia_u_w_m2k=u_wall,
                    source=source_label,
                )
            )
        if window_count:
            res.cerramientos.append(
                CerramientoEnvolvente(
                    nombre=f"Huecos / Ventanas IFC ({window_count} uds)",
                    tipo="hueco",
                    orientacion=res.extracted_fields.get("orientacion"),
                    transmitancia_u_w_m2k=u_win,
                    factor_solar_g=pset_g_values[0] if pset_g_values else None,
                    source=source_label,
                )
            )

        # Instalaciones MEP: IfcBoiler, IfcHeatPump, IfcUnitaryEquipment, IfcLightFixture
        for _eid, (etype, args) in entities.items():
            if etype in ("IFCBOILER", "IFCHEATPUMP", "IFCUNITARYEQUIPMENT", "IFCCOOLER", "IFCSPACEHEATER"):
                q = _extract_quoted(args)
                desc = " ".join(x for x in q[1:4] if x).strip()
                if etype == "IFCHEATPUMP" or "aeroterm" in desc.lower():
                    eq_type, fuel, srv = "aerotermia", "Electricidad", "calefaccion_acs"
                    res.extracted_fields.setdefault("sistema_calefaccion", "Aerotermia / Bomba de calor aire-agua")
                    res.extracted_fields.setdefault("sistema_acs", "Aerotermia")
                elif etype == "IFCUNITARYEQUIPMENT":
                    eq_type, fuel, srv = "bomba_calor_split", "Electricidad", "climatizacion"
                    res.extracted_fields.setdefault("sistema_refrigeracion", "Bomba de calor (IFC MEP)")
                else:
                    eq_type, fuel, srv = "caldera", "Gas Natural", "calefaccion_acs"
                    res.extracted_fields.setdefault("sistema_calefaccion", "Caldera (IFC MEP)")
                res.equipos_termicos.append(
                    EquipoTermico(
                        tipo_equipo=eq_type,
                        servicio=srv,
                        modelo=desc[:45] if desc else etype,
                        combustible=fuel,
                        source=source_label,
                    )
                )

        # Objeto registral (edificio vs unidad)
        if len(storeys) >= 2 and (zones_count > 1 or len(spaces) >= 8):
            res.extracted_fields.setdefault("objeto_registral", "edificio")
            res.extracted_fields.setdefault("uso_principal", "Residencial")

        summary_bits = [
            f"IFC parseado: {len(spaces)} espacios",
            f"{len(storeys)} plantas" if storeys else "",
            f"{wall_count} muros / {window_count} huecos" if (wall_count or window_count) else "",
            f"{len(res.equipos_termicos)} equipos MEP" if res.equipos_termicos else "",
        ]
        res.raw_text_summary = " · ".join(b for b in summary_bits if b)
        res.notes.append(res.raw_text_summary)
        return res

    # ------------------------------------------------------------------
    # 2. AutoCAD ASCII DXF
    # ------------------------------------------------------------------
    def _parse_dxf(self, content_bytes: bytes, source_label: str) -> CadBimExtractionResult:
        res = CadBimExtractionResult(format_kind="dxf", confidence=0.88)
        text = content_bytes.decode("utf-8", errors="ignore")
        lines = [ln.strip() for ln in text.splitlines()]
        if len(lines) < 4:
            res.notes.append("Archivo DXF vacío o incompleto.")
            res.confidence = 0.4
            return res

        # Convertir a pares (group_code, value)
        pairs: list[tuple[str, str]] = []
        i = 0
        while i + 1 < len(lines):
            pairs.append((lines[i], lines[i + 1]))
            i += 2

        # 1. Escala $INSUNITS en HEADER
        unit_scale = 1.0
        for idx, (code, val) in enumerate(pairs):
            if code == "9" and val == "$INSUNITS" and idx + 1 < len(pairs) and pairs[idx + 1][0] == "70":
                try:
                    unit_code = int(pairs[idx + 1][1])
                    unit_scale = _DXF_INSUNITS_TO_METERS.get(unit_code, 1.0)
                except ValueError:
                    pass
                break

        # 2. Recorrer entidades: TEXT, MTEXT, ATTRIB, INSERT, LWPOLYLINE
        texts_found: list[str] = []
        block_inserts: list[tuple[str, float]] = []  # (block_name, rotation_deg)
        closed_polys: list[tuple[str, float]] = []   # (layer, area_m2)

        idx = 0
        n = len(pairs)
        while idx < n:
            code, val = pairs[idx]
            if code == "0" and val in ("TEXT", "MTEXT", "ATTRIB"):
                idx += 1
                while idx < n and pairs[idx][0] != "0":
                    c, v = pairs[idx]
                    if c in ("1", "3") and v:
                        # Limpiar códigos de formato MTEXT (ej. \P, {\f...;texto})
                        clean_t = re.sub(r"\\P", " ", v)
                        clean_t = re.sub(r"\\[A-Za-z][^;]*;", "", clean_t).replace("{", "").replace("}", "").strip()
                        if clean_t:
                            texts_found.append(clean_t)
                    idx += 1
                continue
            if code == "0" and val == "INSERT":
                bname = ""
                rot = 0.0
                idx += 1
                while idx < n and pairs[idx][0] != "0":
                    c, v = pairs[idx]
                    if c == "2":
                        bname = v
                    elif c == "50":
                        try:
                            rot = float(v)
                        except ValueError:
                            pass
                    idx += 1
                if bname:
                    block_inserts.append((bname, rot))
                continue
            if code == "0" and val == "LWPOLYLINE":
                layer = "0"
                flags = 0
                pts: list[tuple[float, float]] = []
                cur_x: Optional[float] = None
                idx += 1
                while idx < n and pairs[idx][0] != "0":
                    c, v = pairs[idx]
                    if c == "8":
                        layer = v
                    elif c == "70":
                        try:
                            flags = int(v)
                        except ValueError:
                            pass
                    elif c == "10":
                        try:
                            cur_x = float(v)
                        except ValueError:
                            cur_x = None
                    elif c == "20" and cur_x is not None:
                        try:
                            pts.append((cur_x * unit_scale, float(v) * unit_scale))
                        except ValueError:
                            pass
                        cur_x = None
                    idx += 1
                is_closed = bool(flags & 1) or (len(pts) >= 3 and pts[0] == pts[-1])
                if is_closed and len(pts) >= 3:
                    area = _polygon_area_2d(pts)
                    if 1.5 <= area <= 25000.0:
                        closed_polys.append((layer, round(area, 2)))
                continue
            idx += 1

        # Inferir zonas térmicas desde polilíneas cerradas en capas de superficies/estancias
        area_layers = [
            (lyr, ar)
            for lyr, ar in closed_polys
            if any(
                k in lyr.lower()
                for k in ("sup", "area", "estancia", "habit", "zona", "espacio", "piso", "vivienda", "room", "space", "planta")
            )
        ]
        target_polys = area_layers or closed_polys
        for j, (lyr, ar) in enumerate(target_polys, start=1):
            hab = _is_habitable_space(lyr)
            res.zonas_termicas.append(
                ZonaTermica(
                    nombre=f"{lyr} #{j}",
                    uso="Residencial" if hab else "No habitable",
                    superficie_util_m2=ar,
                    acondicionada=hab,
                    source=source_label,
                )
            )

        hab_sum = sum(z.superficie_util_m2 or 0.0 for z in res.zonas_termicas if z.acondicionada)
        if hab_sum >= 10.0:
            res.extracted_fields["superficie_util_m2"] = round(hab_sum, 2)

        # Detectar orientación por bloque de flecha de Norte + contar ventanas
        win_blocks = 0
        for bname, rot in block_inserts:
            low_b = bname.lower()
            if any(k in low_b for k in ("norte", "north", "brujula", "brújula")):
                res.extracted_fields["orientacion"] = _azimuth_deg_to_cardinal(rot)
            elif any(k in low_b for k in ("ventana", "window", "hueco", "carpinter")):
                win_blocks += 1
        if win_blocks > 0:
            res.cerramientos.append(
                CerramientoEnvolvente(
                    nombre=f"Ventanas DXF ({win_blocks} bloques)",
                    tipo="hueco",
                    orientacion=res.extracted_fields.get("orientacion"),
                    source=source_label,
                )
            )

        joined_text = "\n".join(texts_found)
        res.raw_text_summary = joined_text
        res.notes.append(
            f"DXF parseado (escala={unit_scale}m): {len(closed_polys)} polilíneas cerradas, "
            f"{len(texts_found)} anotaciones, {len(block_inserts)} bloques."
        )
        return res

    # ------------------------------------------------------------------
    # 3. AutoCAD binario DWG (conversión headless si existe ODA / LibreDWG)
    # ------------------------------------------------------------------
    def _parse_dwg(self, filename: str, content_bytes: bytes, source_label: str) -> CadBimExtractionResult:
        res = CadBimExtractionResult(format_kind="dwg", confidence=0.60)
        header = content_bytes[:6].decode("ascii", errors="ignore")
        if header.startswith("AC10"):
            res.notes.append(f"Cabecera AutoCAD DWG detectada ({header}).")
        else:
            res.notes.append("Archivo .dwg binario recibido.")

        dwg2dxf_bin = shutil.which("dwg2dxf")
        oda_bin = shutil.which("ODAFileConverter")
        if dwg2dxf_bin or oda_bin:
            with tempfile.TemporaryDirectory(prefix="cee_dwg_") as tmpdir:
                in_path = Path(tmpdir) / (Path(filename).name or "input.dwg")
                in_path.write_bytes(content_bytes)
                out_dxf = Path(tmpdir) / f"{in_path.stem}.dxf"
                try:
                    if dwg2dxf_bin:
                        subprocess.run(
                            [dwg2dxf_bin, "-o", str(out_dxf), str(in_path)],
                            check=True,
                            timeout=20,
                            capture_output=True,
                        )
                    elif oda_bin:
                        out_dir = Path(tmpdir) / "out"
                        out_dir.mkdir(exist_ok=True)
                        subprocess.run(
                            [oda_bin, str(tmpdir), str(out_dir), "ACAD2018", "DXF", "0", "1", in_path.name],
                            check=True,
                            timeout=25,
                            capture_output=True,
                        )
                        candidates = list(out_dir.glob("*.dxf"))
                        if candidates:
                            out_dxf = candidates[0]
                    if out_dxf.exists():
                        dxf_res = self._parse_dxf(out_dxf.read_bytes(), source_label)
                        dxf_res.format_kind = "dwg"
                        dxf_res.notes.insert(0, f"DWG ({header}) convertido automáticamente a DXF.")
                        return dxf_res
                except Exception as exc:
                    res.notes.append(f"Error convirtiendo DWG a DXF: {exc}")

        res.notes.append(
            "Para extraer geometría automática desde AutoCAD sin conversor local (ODAFileConverter/LibreDWG), "
            "exporta el plano a .dxf, .ifc o .pdf."
        )
        return res

    # ------------------------------------------------------------------
    # 4. FIEBDC-3 (.bc3) — Mediciones y Presupuestos (Presto / CYPE / TCQ)
    # ------------------------------------------------------------------
    def _parse_bc3(self, content_bytes: bytes, source_label: str) -> CadBimExtractionResult:
        res = CadBimExtractionResult(format_kind="bc3", confidence=0.90)
        try:
            text = content_bytes.decode("cp1252")
        except UnicodeDecodeError:
            text = content_bytes.decode("utf-8", errors="ignore")

        concepts: dict[str, str] = {}
        descriptions: list[str] = []
        for raw_rec in text.split("~"):
            rec = raw_rec.strip()
            if not rec:
                continue
            parts = rec.split("|")
            tag = parts[0].upper()
            if tag == "C" and len(parts) >= 4:
                code = parts[1].strip()
                summary = parts[3].strip()
                if code and summary:
                    concepts[code] = summary
                    descriptions.append(summary)
            elif tag == "T" and len(parts) >= 3:
                desc = parts[2].strip()
                if desc:
                    descriptions.append(desc)

        full_text = "\n".join(descriptions)
        low = full_text.lower()

        # Envolvente: aislamiento y transmitancias U en partidas de fachada, cubierta y carpintería
        for desc in descriptions:
            dlow = desc.lower()
            u_match = _U_VALUE_RE.search(desc)
            g_match = _G_VALUE_RE.search(desc)
            iso_match = _ISOLATION_THICK_RE.search(desc)
            u_val = float(u_match.group(1).replace(",", ".")) if u_match else None
            g_val = float(g_match.group(1).replace(",", ".")) if g_match else None
            iso_mm = float(iso_match.group(1)) if iso_match else None

            if any(k in dlow for k in ("fachada", "cerramiento exterior", "sate", "trasdosado")) and (u_val or iso_mm):
                res.cerramientos.append(
                    CerramientoEnvolvente(
                        nombre=desc[:60],
                        tipo="fachada",
                        transmitancia_u_w_m2k=u_val,
                        espesor_aislamiento_mm=iso_mm,
                        material=desc[:80],
                        source=source_label,
                    )
                )
            elif any(k in dlow for k in ("cubierta", "azotea", "tejado")) and (u_val or iso_mm):
                res.cerramientos.append(
                    CerramientoEnvolvente(
                        nombre=desc[:60],
                        tipo="cubierta",
                        transmitancia_u_w_m2k=u_val,
                        espesor_aislamiento_mm=iso_mm,
                        material=desc[:80],
                        source=source_label,
                    )
                )
            elif any(k in dlow for k in ("ventana", "carpinter", "acristalamiento", "vidrio")) and (u_val or g_val):
                res.cerramientos.append(
                    CerramientoEnvolvente(
                        nombre=desc[:60],
                        tipo="hueco",
                        transmitancia_u_w_m2k=u_val,
                        factor_solar_g=g_val,
                        material=desc[:80],
                        source=source_label,
                    )
                )

            # Equipos HVAC / Aerotermia / Caldera en partidas BC3
            if any(k in dlow for k in ("aerotermia", "bomba de calor", "caldera", "conductos", "climatiz")):
                kw_m = _KW_RE.search(desc)
                cop_m = _COP_SCOP_RE.search(desc)
                eer_m = _EER_SEER_RE.search(desc)
                if kw_m or cop_m or "aerotermia" in dlow:
                    eq_type = "aerotermia" if "aerotermia" in dlow else ("bomba_calor_split" if "bomba de calor" in dlow else "caldera")
                    res.equipos_termicos.append(
                        EquipoTermico(
                            tipo_equipo=eq_type,
                            servicio="calefaccion_acs" if eq_type != "bomba_calor_split" else "climatizacion",
                            potencia_nominal_kw=float(kw_m.group(1).replace(",", ".")) if kw_m else None,
                            cop_scop=float(cop_m.group(1).replace(",", ".")) if cop_m else None,
                            eer_seer=float(eer_m.group(1).replace(",", ".")) if eer_m else None,
                            combustible="Electricidad" if eq_type in ("aerotermia", "bomba_calor_split") else "Gas Natural",
                            modelo=desc[:45],
                            source=source_label,
                        )
                    )

        if "obra nueva" in low:
            res.extracted_fields["motivo_solicitud"] = "obra_nueva"
        elif "rehabilitaci" in low or "reforma" in low:
            res.extracted_fields["motivo_solicitud"] = "reforma"

        res.raw_text_summary = full_text[:8000]
        res.notes.append(
            f"BC3 FIEBDC-3 parseado: {len(concepts)} partidas, {len(res.cerramientos)} cerramientos, "
            f"{len(res.equipos_termicos)} equipos HVAC."
        )
        return res

    # ------------------------------------------------------------------
    # 5. GML INSPIRE Catastro (Building / CadastralParcel)
    # ------------------------------------------------------------------
    def _parse_gml(self, content_bytes: bytes, source_label: str) -> CadBimExtractionResult:
        res = CadBimExtractionResult(format_kind="gml", confidence=0.95)
        try:
            root = ET.fromstring(content_bytes)
        except ET.ParseError:
            res.notes.append("Archivo .gml no es un XML válido.")
            res.confidence = 0.3
            return res

        for elem in root.iter():
            tag = elem.tag.split("}")[-1].lower()
            val = (elem.text or "").strip()
            if not val:
                continue
            if tag in ("reference", "nationalcadastralreference", "localid"):
                clean_rc = re.sub(r"[^0-9A-Z]", "", val.upper())
                if len(clean_rc) == 20:
                    res.extracted_fields["referencia_catastral"] = clean_rc
            elif tag == "numberoffloorsaboveground" and val.isdigit():
                res.extracted_fields["plantas_sobre_rasante"] = int(val)
            elif tag == "numberofdwellings" and val.isdigit():
                n_viv = int(val)
                res.extracted_fields["numero_viviendas"] = n_viv
                if n_viv > 1:
                    res.extracted_fields["objeto_registral"] = "edificio"
            elif tag in ("currentuse", "buildingnature"):
                if "residential" in val.lower() or "residencial" in val.lower():
                    res.extracted_fields["uso_principal"] = "Residencial"
                elif "office" in val.lower() or "commercial" in val.lower():
                    res.extracted_fields["uso_principal"] = "Terciario"
            elif tag in ("beginning", "end", "dateofconstruction"):
                if m_y := re.search(r"(18\d{2}|19\d{2}|20\d{2})", val):
                    res.extracted_fields.setdefault("anio_construccion", int(m_y.group(1)))
            elif tag in ("value", "areavalue", "officialarea"):
                try:
                    area = float(val.replace(",", "."))
                    if 10.0 <= area <= 100000.0:
                        res.extracted_fields.setdefault("superficie_construida_m2", round(area, 2))
                except ValueError:
                    pass

        res.notes.append(f"GML INSPIRE parseado: {len(res.extracted_fields)} campos catastrales extraídos.")
        return res
