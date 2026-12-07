"""Tool/Skill: MultimodalExtractorTool — Etapa A.2: OCR estructurado y visión computacional para los 4 bloques CEE."""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from core.llm.gemini_client import GeminiClient
from core.models.expediente import CerramientoEnvolvente, EquipoTermico, TipoDocumento, ZonaTermica
from core.tools.cad_bim_extractor import CAD_BIM_EXTENSIONS, CadBimExtractorTool


# --- Patrones deterministas ($0) para los 4 bloques CEE de vivienda ---
CATASTRO_RE = re.compile(r"\b([0-9A-Z]{20})\b")
SURFACE_UTIL_RE = re.compile(
    r"(?:superficie\s*(?:útil|util)\s*(?:habitable)?|sup\.?\s*(?:útil|util)|superficie)\s*[:=]?\s*(\d{2,5}(?:[.,]\d{1,2})?)\s*(?:m2|m²)?",
    re.IGNORECASE,
)
SURFACE_DWELLING_RE = re.compile(
    r"\b(?:piso|vivienda|inmueble|local|apartamento)\s+(?:de\s+)?(\d{2,5}(?:[.,]\d{1,2})?)\s*(?:m2|m²)\b",
    re.IGNORECASE,
)
SURFACE_CONSTR_RE = re.compile(
    r"(?:superficie\s*construida|sup\.?\s*construida)\s*[:=]?\s*(\d{2,5}(?:[.,]\d{1,2})?)\s*(?:m2|m²)?",
    re.IGNORECASE,
)
ALTURA_LIBRE_RE = re.compile(
    r"(?:altura\s*(?:libre)?(?:\s*promedio)?|techo\s*de)\s*[:=]?\s*(\d(?:[.,]\d{1,2})?)\s*m\b",
    re.IGNORECASE,
)
YEAR_RE = re.compile(
    r"(?:año\s*(?:de\s*)?construcci[oó]n|construido\s*en|antig[uü]edad|any\s*construcci[oó])\s*[:=]?\s*(18\d{2}|19\d{2}|20\d{2})",
    re.IGNORECASE,
)
EQUIPO_YEAR_RE = re.compile(
    r"(?:año\s*(?:de\s*)?instalaci[oó]n|instalad[oa]\s*en|fabricaci[oó]n|year)\s*[:=]?\s*(19\d{2}|20\d{2})",
    re.IGNORECASE,
)
TITULAR_RE = re.compile(
    r"(?:titular|propietario|propietaria|promotor|sujeto\s*pasivo)\s*[:=]\s*([A-ZÁÉÍÓÚÑa-záéíóúñ0-9 .,&-]{3,60})",
    re.IGNORECASE,
)
NIF_RE = re.compile(r"\b([0-9]{8}[A-Z]|[XYZ][0-9]{7}[A-Z]|[A-HJNP-SUVW][0-9]{7}[0-9A-J])\b")
DIRECCION_RE = re.compile(
    r"(?:direcci[oó]n|domicilio|emplazamiento|ubicaci[oó]n|situaci[oó]n)\s*[:=]\s*([^\n;]{5,90})",
    re.IGNORECASE,
)
ESCALERA_PISO_RE = re.compile(
    r"\b((?:esc\.?|escalera)\s*(?:izquierda|derecha|izq\.?|der\.?|[A-Z0-9]+)\s*,?\s*)?(\d{1,2}[ºª°]\s*[A-Z0-9ºª°]{1,4}|\d{1,2}\s*[-/]\s*\d{1,2}|bajos?\s*[A-Z0-9]?|[áa]tico\s*[A-Z0-9]?|entresuelo\s*[A-Z0-9]?|principal\s*[A-Z0-9]?)(?:\s*,?\s*(?:esc\.?|escalera)\s*(?:izquierda|derecha|izq\.?|der\.?|[A-Z0-9]+))?",
    re.IGNORECASE,
)
ORIENTACION_RE = re.compile(
    r"(?:orientaci[oó]n|fachada\s*principal)\s*[:=]?\s*(norte|sur|este|oeste|noreste|noroeste|sureste|suroeste|\bNE\b|\bNO\b|\bSE\b|\bSO\b|\bN\b|\bS\b|\bE\b|\bO\b)",
    re.IGNORECASE,
)
RATING_RE = re.compile(r"(?:calificaci[oó]n|letra|rating)\s*[:=]?\s*([A-G])\b", re.IGNORECASE)
POTENCIA_KW_RE = re.compile(
    r"(?:potencia(?:\s*nominal|\s*térmica|\s*termica)?|p\.?\s*nom\.?|pn|capacidad)\s*[:=]?\s*(\d{1,3}(?:[.,]\d{1,2})?)\s*kW\b",
    re.IGNORECASE,
)
MODELO_RE = re.compile(
    r"(?:modelo|model|ref\.?\s*equipo)\s*[:=]\s*([A-Za-z0-9 ._\-/]{2,45})",
    re.IGNORECASE,
)
MARCA_RE = re.compile(
    r"(?:marca|fabricante|brand)\s*[:=]\s*([A-Za-zÁÉÍÓÚÑ0-9 .\-]{2,30})",
    re.IGNORECASE,
)

KNOWN_BRANDS = (
    "Junkers",
    "Bosch",
    "Vaillant",
    "Baxi",
    "Roca",
    "Saunier Duval",
    "Ferroli",
    "Ariston",
    "Daikin",
    "Mitsubishi",
    "Fujitsu",
    "LG",
    "Samsung",
    "Panasonic",
    "Viessmann",
    "Cointra",
    "Fagor",
    "Fleck",
)

ORIENTACION_NORMALIZE = {
    "norte": "N",
    "sur": "S",
    "este": "E",
    "oeste": "O",
    "noreste": "NE",
    "noroeste": "NO",
    "sureste": "SE",
    "suroeste": "SO",
    "n": "N",
    "s": "S",
    "e": "E",
    "o": "O",
    "ne": "NE",
    "no": "NO",
    "se": "SE",
    "so": "SO",
}


@dataclass
class ExtractionResult:
    extracted_fields: dict[str, Any] = field(default_factory=dict)
    equipos_detectados: list[EquipoTermico] = field(default_factory=list)
    zonas_termicas: list[ZonaTermica] = field(default_factory=list)
    cerramientos: list[CerramientoEnvolvente] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    confidence: float = 0.85
    llm_called: bool = False
    suggested_doc_type: Optional[TipoDocumento] = None


class MultimodalExtractorTool:
    """Extrae datos estructurados de los 4 bloques CEE desde texto, XML, PDFs e imágenes."""

    name = "multimodal_extractor"
    description = (
        "Ejecuta OCR estructurado y visión computacional sobre documentos (IBI, Nota Simple, Catastro, "
        "planos, XML) y fotografías (placas de caldera/termo, aire acondicionado, ventanas, fachadas) "
        "para poblar los 4 bloques mínimos del expediente de vivienda."
    )

    def __init__(self, llm_client: Optional[GeminiClient] = None) -> None:
        self.llm = llm_client
        self.cad_bim_tool = CadBimExtractorTool()

    def parse_xml_cee(self, raw_text: str) -> dict[str, Any]:
        extracted: dict[str, Any] = {}
        try:
            root = ET.fromstring(raw_text)
        except ET.ParseError:
            return extracted

        tag_map = {
            "referenciacatastral": "referencia_catastral",
            "superficieutil": "superficie_util_m2",
            "superficiehabitable": "superficie_util_m2",
            "superficieutilhabitable": "superficie_util_m2",
            "superficieconstruida": "superficie_construida_m2",
            "anoconstruccion": "anio_construccion",
            "anioconstruccion": "anio_construccion",
            "direccion": "direccion",
            "municipio": "municipio",
            "zonaclimatica": "xml_climate_zone",
            "procedimiento": "xml_software",
            "calificacion": "xml_rating",
            "calificacionenergetica": "xml_rating",
            "calificacionenergiaprimaria": "xml_rating",
            "energiaprimarianorenovable": "xml_primary_energy_kwh_m2",
            "emisionesco2": "xml_co2_kg_m2",
            "demandacalefaccion": "xml_heating_demand_kwh_m2",
            "demandarefrigeracion": "xml_cooling_demand_kwh_m2",
            "fechavisita": "xml_inspection_date",
            "titular": "titular_nombre",
            "alturalibre": "altura_libre_m",
        }
        float_keys = {
            "superficie_util_m2",
            "superficie_construida_m2",
            "altura_libre_m",
            "xml_primary_energy_kwh_m2",
            "xml_co2_kg_m2",
            "xml_heating_demand_kwh_m2",
            "xml_cooling_demand_kwh_m2",
        }
        measures_count = 0
        for elem in root.iter():
            tag_clean = elem.tag.split("}")[-1].lower().replace("_", "")
            if tag_clean in ("medida", "medidamejora", "medidademejora"):
                measures_count += 1
            if tag_clean in tag_map and elem.text and elem.text.strip():
                key = tag_map[tag_clean]
                val: Any = elem.text.strip()
                if key in float_keys:
                    try:
                        val = float(val.replace(",", "."))
                    except ValueError:
                        continue
                elif key == "anio_construccion":
                    try:
                        val = int(val)
                    except ValueError:
                        continue
                elif key == "xml_rating":
                    val = val.upper()[:1]
                extracted[key] = val
        if measures_count > 0:
            extracted["xml_measures_count"] = measures_count
        return extracted

    def extract_from_text(
        self,
        text: str,
        doc_type: TipoDocumento = TipoDocumento.OTRO,
        source_label: str = "chat",
    ) -> tuple[dict[str, Any], list[EquipoTermico]]:
        """Extracción determinista ($0) de los 4 bloques CEE y equipos térmicos."""
        extracted: dict[str, Any] = {}
        equipos: list[EquipoTermico] = []
        low = text.lower()

        # --- Bloque 1: Administrativo e identificación ---
        if m := CATASTRO_RE.search(text):
            extracted["referencia_catastral"] = m.group(1)
        if m := TITULAR_RE.search(text):
            extracted["titular_nombre"] = m.group(1).strip().rstrip(".,;")
        if m := NIF_RE.search(text):
            extracted["titular_nif"] = m.group(1)
        if m := DIRECCION_RE.search(text):
            extracted["direccion"] = m.group(1).strip()
        if m := ESCALERA_PISO_RE.search(text):
            extracted["escalera_piso_puerta"] = m.group(0).strip()
        if any(k in low for k in ("alquiler", "alquilar", "arrendar", "arrendamiento")):
            extracted["motivo_solicitud"] = "alquiler"
        elif any(k in low for k in ("venta", "vender", "compraventa")):
            extracted["motivo_solicitud"] = "venta"
        elif any(k in low for k in ("obra nueva", "nueva construcción", "nueva construccion", "promoción nueva")):
            extracted["motivo_solicitud"] = "obra_nueva"
        elif any(k in low for k in ("reforma mayor", "reforma integral", "rehabilitación", "rehabilitacion", "ampliación", "ampliacion", "reforma")):
            extracted["motivo_solicitud"] = "reforma"
        elif any(k in low for k in ("ite", "inspección técnica", "inspeccion tecnica", "iee")):
            extracted["motivo_solicitud"] = "ite"
        elif any(k in low for k in ("edificio público", "edificio publico", "administración pública", "ayuntamiento")):
            extracted["motivo_solicitud"] = "edificio_publico"
        elif any(k in low for k in ("pública concurrencia", "publica concurrencia", "local comercial")):
            extracted["motivo_solicitud"] = "publica_concurrencia"

        # --- Bloque 2: Geometría y características generales ---
        if m := SURFACE_UTIL_RE.search(text):
            extracted["superficie_util_m2"] = float(m.group(1).replace(",", "."))
        elif m := SURFACE_DWELLING_RE.search(text):
            extracted["superficie_util_m2"] = float(m.group(1).replace(",", "."))
        if m := SURFACE_CONSTR_RE.search(text):
            extracted["superficie_construida_m2"] = float(m.group(1).replace(",", "."))
        if m := ALTURA_LIBRE_RE.search(text):
            val_h = float(m.group(1).replace(",", "."))
            if 1.8 <= val_h <= 6.0:
                extracted["altura_libre_m"] = val_h
        if m := YEAR_RE.search(text):
            extracted["anio_construccion"] = int(m.group(1))
        if m := ORIENTACION_RE.search(text):
            norm_o = ORIENTACION_NORMALIZE.get(m.group(1).strip().lower())
            if norm_o:
                extracted["orientacion"] = norm_o

        if any(k in low for k in ("ático", "atico", "última planta", "ultima planta")):
            extracted["posicion_en_bloque"] = "atico"
        elif any(k in low for k in ("planta baja", "bajos", "piso bajo")):
            extracted["posicion_en_bloque"] = "bajo"
        elif any(k in low for k in ("planta intermedia", "piso intermedio", "entreplantas")):
            extracted["posicion_en_bloque"] = "planta_intermedia"
        elif any(k in low for k in ("unifamiliar", "chalet", "casa adosada", "casa aislada")):
            extracted["posicion_en_bloque"] = "unifamiliar"

        if m := RATING_RE.search(text):
            extracted["doc_rating"] = m.group(1).upper()

        # --- Bloque 3: Envolvente térmica (cerramientos, ventanas, vidrio, protecciones) ---
        if "sate" in low:
            extracted["sistema_constructivo"] = "Fachada con aislamiento SATE"
        elif "doble tabique" in low and ("cámara" in low or "camara" in low):
            if "aislado" in low or "aislamiento" in low:
                extracted["sistema_constructivo"] = "Doble tabique con cámara de aire aislada"
            else:
                extracted["sistema_constructivo"] = "Doble tabique con cámara de aire sin aislar"
        elif "sin aislamiento" in low or "cámara de aire sin aislar" in low or "camara de aire sin aislar" in low:
            extracted["sistema_constructivo"] = "Muro de ladrillo con cámara sin aislamiento"
        elif "obra vista" in low or "muro de carga" in low:
            extracted["sistema_constructivo"] = "Muro de carga / fábrica tradicional"

        if "pvc" in low:
            extracted["tipo_ventanas"] = "pvc"
        elif "aluminio" in low and ("con rpt" in low or "con rotura" in low or "rotura de puente térmico" in low or "rotura de puente termico" in low):
            if "sin rotura" in low or "sin rpt" in low:
                extracted["tipo_ventanas"] = "aluminio_sin_rpt"
            else:
                extracted["tipo_ventanas"] = "aluminio_con_rpt"
        elif "aluminio" in low:
            extracted["tipo_ventanas"] = "aluminio_sin_rpt"
        elif "ventana" in low and "madera" in low or "carpintería de madera" in low or "carpinteria de madera" in low:
            extracted["tipo_ventanas"] = "madera"

        if "triple vidrio" in low or "triple acristalamiento" in low:
            extracted["tipo_vidrio"] = "triple"
        elif "bajo emisivo" in low or "baja emisividad" in low:
            extracted["tipo_vidrio"] = "doble_bajo_emisivo"
        elif any(k in low for k in ("climalit", "doble vidrio", "doble cristal", "doble acristalamiento")):
            extracted["tipo_vidrio"] = "doble_climalit"
        elif any(k in low for k in ("vidrio simple", "cristal simple", "monolítico", "monolitico")):
            extracted["tipo_vidrio"] = "simple"

        if "cajón de persiana" in low or "cajon de persiana" in low:
            extracted["protecciones_solares"] = "persianas_con_cajon"
        elif "persiana" in low and "toldo" in low:
            extracted["protecciones_solares"] = "persianas_y_toldos"
        elif "persiana" in low:
            extracted["protecciones_solares"] = "persianas"
        elif "toldo" in low:
            extracted["protecciones_solares"] = "toldos"

        # --- Bloque 4: Instalaciones térmicas (ACS, Calefacción, Refrigeración, Equipos) ---
        if "aerotermia" in low:
            extracted["sistema_calefaccion"] = "Aerotermia / Bomba de calor aire-agua"
            extracted["sistema_climatizacion"] = "Bomba de calor / Aerotermia"
            extracted.setdefault("sistema_acs", "Aerotermia")
        elif "suelo radiante" in low:
            extracted["sistema_calefaccion"] = "Suelo radiante"
            extracted["sistema_climatizacion"] = "Suelo radiante"
        elif "caldera" in low and ("condensación" in low or "condensacion" in low):
            extracted["sistema_calefaccion"] = "Caldera de gas natural de condensación (radiadores)"
            extracted["sistema_climatizacion"] = "Caldera de gas natural de condensación"
            extracted.setdefault("sistema_acs", "Caldera mixta de gas natural de condensación")
        elif "caldera" in low and ("atmosférica" in low or "atmosferica" in low):
            extracted["sistema_calefaccion"] = "Caldera atmosférica de gas"
            extracted["sistema_climatizacion"] = "Caldera atmosférica de gas"
            extracted.setdefault("sistema_acs", "Caldera mixta atmosférica de gas")
        elif "caldera" in low and "gas" in low:
            extracted["sistema_calefaccion"] = "Caldera estanca/gas natural"
            extracted["sistema_climatizacion"] = "Caldera atmosférica/estanca de gas"
            extracted.setdefault("sistema_acs", "Caldera de gas")
        elif "emisores térmicos" in low or "emisores termicos" in low or "radiadores eléctricos" in low:
            extracted["sistema_calefaccion"] = "Emisores térmicos eléctricos"
            extracted["sistema_climatizacion"] = "Emisores térmicos eléctricos"

        if "termo eléctrico" in low or "termo electrico" in low:
            extracted["sistema_acs"] = "Termo eléctrico"
        elif "calentador" in low:
            extracted["sistema_acs"] = "Calentador de gas"

        if "sin refrigeración" in low or "sin aire acondicionado" in low or "no tiene aire" in low:
            extracted["sistema_refrigeracion"] = "Sin refrigeración"
        elif "conductos" in low and ("aire" in low or "clima" in low or "bomba de calor" in low):
            extracted["sistema_refrigeracion"] = "Bomba de calor por conductos"
            extracted.setdefault("sistema_climatizacion", "Bomba de calor por conductos")
        elif any(k in low for k in ("split", "aire acondicionado", "bomba de calor aire-aire")):
            extracted["sistema_refrigeracion"] = "Bomba de calor aire-aire (split)"
            extracted.setdefault("sistema_climatizacion", "Bomba de calor aire-aire (splits)")

        # Extracción de placa de características (EquipoTermico)
        equipo = self._extract_equipo_termico(text, doc_type=doc_type, source_label=source_label)
        if equipo is not None:
            equipos.append(equipo)

        return extracted, equipos

    def _extract_equipo_termico(
        self,
        text: str,
        doc_type: TipoDocumento,
        source_label: str,
    ) -> Optional[EquipoTermico]:
        low = text.lower()
        marca: Optional[str] = None
        if m := MARCA_RE.search(text):
            marca = m.group(1).strip().rstrip(".,;")
        else:
            for b in KNOWN_BRANDS:
                if b.lower() in low:
                    marca = b
                    break

        modelo: Optional[str] = None
        if m := MODELO_RE.search(text):
            modelo = m.group(1).strip().rstrip(".,;")

        potencia_kw: Optional[float] = None
        if m := POTENCIA_KW_RE.search(text):
            potencia_kw = float(m.group(1).replace(",", "."))

        anio_inst: Optional[int] = None
        if m := EQUIPO_YEAR_RE.search(text):
            anio_inst = int(m.group(1))

        combustible: Optional[str] = None
        if "gas natural" in low:
            combustible = "Gas Natural"
        elif "propano" in low or "glp" in low or "butano" in low:
            combustible = "GLP / Propano"
        elif "gasoil" in low or "gasóleo" in low:
            combustible = "Gasóleo"
        elif any(k in low for k in ("eléctric", "electric", "inverter", "bomba de calor", "split", "aerotermia", "230v")):
            combustible = "Electricidad"

        tecnologia: Optional[str] = None
        if "condensación" in low or "condensacion" in low:
            tecnologia = "condensacion"
        elif "atmosférica" in low or "atmosferica" in low:
            tecnologia = "atmosferica"
        elif "estanca" in low:
            tecnologia = "estanca"
        elif "inverter" in low:
            tecnologia = "inverter"

        # Solo creamos EquipoTermico si hay evidencia real de placa/equipo
        has_plate_signal = any([marca, modelo, potencia_kw]) or doc_type in (
            TipoDocumento.FOTO_PLACA_CALDERA_ACS,
            TipoDocumento.FOTO_PLACA_CLIMA,
        )
        if not has_plate_signal:
            return None

        if doc_type == TipoDocumento.FOTO_PLACA_CLIMA or any(k in low for k in ("split", "aire acondicionado", "compresor", "daikin", "mitsubishi", "fujitsu")):
            tipo_equipo = "bomba_calor_split"
            servicio = "refrigeracion" if "calefacción" not in low else "climatizacion"
        elif "aerotermia" in low:
            tipo_equipo = "aerotermia"
            servicio = "calefaccion_acs"
        elif "termo" in low:
            tipo_equipo = "termo_electrico"
            servicio = "acs"
        elif "calentador" in low:
            tipo_equipo = "calentador"
            servicio = "acs"
        else:
            tipo_equipo = "caldera"
            servicio = "calefaccion_acs"

        return EquipoTermico(
            tipo_equipo=tipo_equipo,
            servicio=servicio,
            marca=marca,
            modelo=modelo,
            potencia_nominal_kw=potencia_kw,
            combustible=combustible,
            tecnologia=tecnologia,
            anio_instalacion=anio_inst,
            source=source_label,
        )

    @staticmethod
    def _extract_xlsx_text(content_bytes: bytes) -> str:
        """Extrae texto tabular de hojas .xlsx sin dependencias externas (zipfile + XML)."""
        try:
            with zipfile.ZipFile(io.BytesIO(content_bytes)) as zf:
                names = zf.namelist()
                shared_strings: list[str] = []
                if "xl/sharedStrings.xml" in names:
                    ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
                    for si in ss_root:
                        shared_strings.append("".join(si.itertext()).strip())

                sheet_names = sorted(
                    n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
                )
                lines: list[str] = []
                ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
                for sheet in sheet_names[:5]:
                    root = ET.fromstring(zf.read(sheet))
                    for row in root.findall(".//s:row", ns):
                        cells: list[str] = []
                        for c in row.findall("s:c", ns):
                            c_type = c.attrib.get("t", "")
                            if c_type == "s":
                                v_el = c.find("s:v", ns)
                                if v_el is not None and v_el.text and v_el.text.isdigit():
                                    idx = int(v_el.text)
                                    if 0 <= idx < len(shared_strings):
                                        cells.append(shared_strings[idx])
                            elif c_type == "inlineStr":
                                txt = "".join(c.itertext()).strip()
                                if txt:
                                    cells.append(txt)
                            else:
                                v_el = c.find("s:v", ns)
                                if v_el is not None and v_el.text and v_el.text.strip():
                                    cells.append(v_el.text.strip())
                        if cells:
                            lines.append(" | ".join(cells))
                return "\n".join(lines)
        except Exception:
            return ""

    def extract_document(
        self,
        filename: str,
        content_bytes: bytes,
        mime_type: str,
        doc_type: TipoDocumento,
        source_label: str,
        *,
        model_id: Optional[str] = None,
    ) -> ExtractionResult:
        """Ejecuta extracción híbrida: parser determinista $0 + Gemini Vision cuando corresponde."""
        ext = Path(filename).suffix.lower()

        # Ruta especializada CAD/BIM/Mediciones/GML (.ifc, .dxf, .dwg, .bc3, .gml)
        if ext in CAD_BIM_EXTENSIONS:
            cad_res = self.cad_bim_tool.extract(filename, content_bytes, source_label)
            extracted = dict(cad_res.extracted_fields)
            equipos = list(cad_res.equipos_termicos)
            if cad_res.raw_text_summary:
                txt_fields, txt_equipos = self.extract_from_text(
                    cad_res.raw_text_summary, doc_type=doc_type, source_label=source_label
                )
                for k, v in txt_fields.items():
                    if k not in extracted and v is not None:
                        extracted[k] = v
                for eq in txt_equipos:
                    if not any(e.tipo_equipo == eq.tipo_equipo and e.marca == eq.marca for e in equipos):
                        equipos.append(eq)
            return ExtractionResult(
                extracted_fields=extracted,
                equipos_detectados=equipos,
                zonas_termicas=cad_res.zonas_termicas,
                cerramientos=cad_res.cerramientos,
                notes=cad_res.notes,
                confidence=cad_res.confidence,
                llm_called=False,
            )

        is_image = mime_type.startswith("image/") or ext in {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
        is_xlsx = (
            ext == ".xlsx"
            or mime_type == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        is_binary_non_text = is_image or ext in {".dwg", ".zip", ".xls", ".docx", ".pptx", ".7z", ".rar"}
        is_real_binary_pdf = (mime_type == "application/pdf" or ext == ".pdf") and content_bytes.startswith(b"%PDF-")

        text_content = ""
        if is_xlsx:
            text_content = self._extract_xlsx_text(content_bytes)
        elif not is_binary_non_text and not is_real_binary_pdf:
            try:
                text_content = content_bytes.decode("utf-8", errors="ignore")
            except Exception:
                text_content = ""

        if doc_type == TipoDocumento.XML_CEE:
            extracted = self.parse_xml_cee(text_content)
            return ExtractionResult(extracted_fields=extracted, confidence=0.96, llm_called=False)

        if text_content:
            extracted, equipos = self.extract_from_text(text_content, doc_type=doc_type, source_label=source_label)
        else:
            extracted, equipos = {}, []

        confidence = 0.85
        llm_called = False
        suggested_doc_type: Optional[TipoDocumento] = None

        can_send_to_llm = is_image or mime_type == "application/pdf" or ext == ".pdf" or bool(text_content)
        needs_vision = can_send_to_llm and (
            is_image
            or is_xlsx
            or (mime_type == "application/pdf" and len(extracted) == 0)
            or (len(extracted) == 0 and len(equipos) == 0)
        )

        if self.llm is not None and self.llm.enabled and needs_vision:
            llm_bytes = text_content.encode("utf-8") if (is_xlsx and text_content) else content_bytes
            llm_mime = "text/plain" if (is_xlsx and text_content) else mime_type
            llm_data = self.llm.extract_document_json(
                filename,
                llm_mime,
                llm_bytes,
                model=model_id,
                doc_type_hint=doc_type.value,
            )
            llm_called = True
            if isinstance(llm_data, dict):
                if llm_data.get("doc_type") in {t.value for t in TipoDocumento}:
                    suggested_doc_type = TipoDocumento(llm_data["doc_type"])
                for k, v in llm_data.items():
                    if k in ("doc_type", "summary", "equipo_termico") or v is None:
                        continue
                    if k not in extracted:
                        extracted[k] = v
                eq_raw = llm_data.get("equipo_termico")
                if isinstance(eq_raw, dict) and any(eq_raw.values()):
                    try:
                        equipos.append(
                            EquipoTermico(
                                tipo_equipo=str(eq_raw.get("tipo_equipo") or "caldera"),
                                servicio=str(eq_raw.get("servicio") or "calefaccion_acs"),
                                marca=eq_raw.get("marca"),
                                modelo=eq_raw.get("modelo"),
                                potencia_nominal_kw=eq_raw.get("potencia_nominal_kw"),
                                combustible=eq_raw.get("combustible"),
                                tecnologia=eq_raw.get("tecnologia"),
                                anio_instalacion=eq_raw.get("anio_instalacion"),
                                source=source_label,
                            )
                        )
                    except Exception:
                        pass
                confidence = 0.90

        return ExtractionResult(
            extracted_fields=extracted,
            equipos_detectados=equipos,
            confidence=confidence,
            llm_called=llm_called,
            suggested_doc_type=suggested_doc_type,
        )
