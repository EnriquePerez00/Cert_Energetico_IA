"""Tool/Skill: CatastroEnrichmentTool — Etapa B: Enriquecimiento autónomo vía Sede Electrónica del Catastro."""

from __future__ import annotations

import json
import os
import re
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Optional

from dotenv import load_dotenv

from connectors.admins.catastro_client import CatastroApiClient
from connectors.admins.google_maps_client import GoogleMapsGeocodingClient
from core.models.expediente import (
    Documento,
    EstadoValidacionDoc,
    Expediente,
    TipoDocumento,
    infer_normativa_termica,
)
from core.tools.document_vault import DocumentVaultTool


CATASTRO_DNPRC_URL = (
    "http://ovc.catastro.meh.es/ovcservweb/OVCSWLocalizacionRC/OVCCallejero.asmx/Consulta_DNPRC"
)
CATASTRO_CROQUIS_BASE = (
    "https://www1.sedecatastro.gob.es/CYCBienInmueble/OVCConCiud.aspx?del=8&mun=900&RefC="
)

_SIGLA_MAP: dict[str, str] = {
    "carrer": "CL",
    "calle": "CL",
    "c/": "CL",
    "c.": "CL",
    "avinguda": "AV",
    "avenida": "AV",
    "av": "AV",
    "av.": "AV",
    "avda": "AV",
    "avda.": "AV",
    "passeig": "PG",
    "paseo": "PG",
    "pg": "PG",
    "pg.": "PG",
    "plaça": "PZ",
    "placa": "PZ",
    "plaza": "PZ",
    "pl": "PZ",
    "pl.": "PZ",
    "rambla": "RB",
    "rbla": "RB",
    "travessera": "TR",
    "travesia": "TR",
    "ronda": "RD",
    "via": "VI",
    "gran via": "GV",
    "cami": "CM",
    "camí": "CM",
    "camino": "CM",
    "passatge": "PS",
    "pasaje": "PS",
}

_PROVINCIA_BY_MUNICIPIO: dict[str, str] = {
    "barcelona": "BARCELONA",
    "l'hospitalet de llobregat": "BARCELONA",
    "hospitalet": "BARCELONA",
    "badalona": "BARCELONA",
    "sabadell": "BARCELONA",
    "terrassa": "BARCELONA",
    "mataro": "BARCELONA",
    "mataró": "BARCELONA",
    "girona": "GIRONA",
    "tarragona": "TARRAGONA",
    "lleida": "LLEIDA",
    "madrid": "MADRID",
    "valencia": "VALENCIA",
    "sevilla": "SEVILLA",
}


def parse_address_for_catastro(direccion: str) -> Optional[dict[str, Optional[str]]]:
    """Desglosa una dirección libre española/catalana en sigla, calle, número, escalera y planta/puerta."""
    raw = (direccion or "").strip()
    if not raw:
        return None
    # Cortar municipio o CP si viene al final tras coma
    clean = re.sub(r",?\s*\b\d{5}\b.*$", "", raw).strip()
    m_num = re.search(r"\b(\d{1,4}(?:\s*-\s*\d{1,4})?)\b", clean)
    if not m_num:
        return None
    numero = re.sub(r"\s+", "", m_num.group(1))
    before = clean[: m_num.start()].strip().rstrip(",.-")
    after = clean[m_num.end() :].strip().lstrip(",.- ")

    sigla = "CL"
    calle = before
    low_before = before.lower()
    for prefix, code in sorted(_SIGLA_MAP.items(), key=lambda kv: -len(kv[0])):
        if low_before.startswith(prefix + " ") or low_before == prefix:
            sigla = code
            calle = before[len(prefix) :].strip()
            break
    # Quitar artículos/preposiciones iniciales comunes ("de ", "del ", "d'", "de la ", "de les ")
    calle = re.sub(r"^(?:de\s+les\s+|de\s+los\s+|de\s+la\s+|del\s+|de\s+|d['’])", "", calle, flags=re.IGNORECASE).strip()
    if len(calle) < 2:
        return None

    escalera: Optional[str] = None
    planta: Optional[str] = None
    puerta: Optional[str] = None
    if after:
        # Cortar por coma o menciones de m2/municipio para no confundir "110 m2" con una planta
        after_head = re.split(r"[,.;]|\b(?:barcelona|madrid|valencia|sevilla|girona|tarragona|lleida|piso\s+de|m2|m²)\b", after, maxsplit=1, flags=re.IGNORECASE)[0].strip()
        if m_esc := re.search(r"\b(?:esc\.?|escalera)\s*([A-Za-z0-9]+)\b", after_head, re.IGNORECASE):
            escalera = m_esc.group(1).strip().upper()
            after_head = (after_head[: m_esc.start()] + " " + after_head[m_esc.end() :]).strip()
        m_pp = re.search(r"\b(\d{1,2})\s*[ºª°]\s*[-,/ ]*\s*([A-Za-z0-9]{1,3})?", after_head)
        if not m_pp:
            m_pp = re.search(r"\b(\d{1,2})\s*[-/]\s*([A-Za-z0-9]{1,3})\b", after_head)
        if m_pp and int(m_pp.group(1)) <= 35:
            planta = m_pp.group(1).zfill(2)
            if m_pp.group(2):
                puerta = m_pp.group(2).strip().upper().zfill(2) if m_pp.group(2).isdigit() else m_pp.group(2).strip().upper()
        elif "bajo" in after_head.lower() or "baix" in after_head.lower():
            planta = "BJ"

    return {
        "sigla": sigla,
        "calle": calle,
        "numero": numero,
        "escalera": escalera,
        "planta": planta,
        "puerta": puerta,
    }


def _norm_unit_token(val: Optional[str]) -> str:
    txt = (val or "").strip().upper()
    txt = re.sub(r"[ºª°]", "", txt)
    if txt.isdigit():
        return txt.zfill(2)
    return txt


_ESCALERA_EQUIV: list[set[str]] = [
    # IZQ / IZQUIERDA: solo equivalencias lingüísticas (castellano/catalán), NO letra de escalera arbitraria
    {"I", "IZ", "IZQ", "IZDA", "IZQUIERDA", "ESQ", "ESQUERRA"},
    # DER / DERECHA: solo equivalencias lingüísticas
    {"D", "DR", "DER", "DCHA", "DERECHA", "DRETA"},
    # CENTRO / CENTRE
    {"C", "CT", "CEN", "CENTRO", "CENTRE"},
]


def _staircase_matches(user_esc: Optional[str], catastro_esc: Optional[str]) -> bool:
    """Compara escalera (letra/número) del usuario con la del Catastro.
    
    - Comparación literal por defecto (ej. D == D, E == E).
    - Solo aplica equivalencia IZQ/DCHA si el usuario aportó explícitamente esos términos.
    - Devuelve True si no hay escalera del usuario (aplica planta+puerta para desambiguar).
    """
    if not user_esc or not catastro_esc:
        return True  # Si falta uno, considerar compatible (desambiguar por planta+puerta)
    u = _norm_unit_token(user_esc)
    c = _norm_unit_token(catastro_esc)
    # 1. Igualdad literal (ej. "D" == "D")
    if u == c:
        return True
    # 2. Equivalencia semántica SOLO si el usuario usó términos izq/der/centro explícitos
    if any(term in u for term in ("IZQ", "IZDA", "IZQUIERDA", "ESQ", "ESQUERRA")):
        # Usuario dijo "izquierda" — comparar con el grupo izquierdo (incl. I/IZ y E de Esquerra en Catastro CAT)
        return any(term in c for term in ("IZQ", "IZDA", "IZQUIERDA", "ESQ", "ESQUERRA")) or c in ("I", "IZ", "E", "1", "01", "A")
    if any(term in u for term in ("DER", "DCHA", "DERECHA", "DRETA")):
        # Usuario dijo "derecha" — comparar con el grupo derecho (incl. D/DR en Catastro ES/CAT)
        return any(term in c for term in ("DER", "DCHA", "DERECHA", "DRETA")) or c in ("D", "DR", "2", "02", "B")
    # 3. No aplica equivalencia para letras arbitrarias (no interpretar E como IZQ ni B como DER)
    return False


def _expand_portal_candidates(raw_num: str) -> list[str]:
    """Expande portales simples o rangos (ej. '97-101' -> ['97-101', '97', '99', '101'])."""
    cleaned = str(raw_num or "").strip()
    if not cleaned:
        return []
    out: list[str] = [cleaned]
    if "-" in cleaned:
        parts = [p.strip() for p in cleaned.split("-") if p.strip()]
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            a, b = int(parts[0]), int(parts[1])
            if a <= b and (b - a) <= 10:
                step = 2 if (a % 2 == b % 2) else 1
                for n in range(a, b + 1, step):
                    s = str(n)
                    if s not in out:
                        out.append(s)
        for p in parts:
            if p not in out:
                out.append(p)
    return out


@dataclass
class CatastroEnrichmentResult:
    success: bool
    source_mode: str  # "live_api" | "offline_fallback" | "skipped" | "cached" | "dnploc_resolved" | "dnploc_ambiguous"
    referencia_catastral: Optional[str] = None
    enriched_fields: dict[str, Any] = field(default_factory=dict)
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    summary: str = ""
    artifact_doc_id: Optional[str] = None
    needs_floor_door: bool = False
    needs_address_clarification: bool = False
    clarification_hint: Optional[str] = None
    candidate_units_count: int = 0


class CatastroEnrichmentTool:
    """Consulta la Sede Electrónica del Catastro para enriquecer automáticamente el expediente.

    Recupera año de construcción oficial, superficie construida catastral, uso principal,
    coordenadas geográficas, plantas sobre rasante y enlace a cartografía/croquis catastral.
    En modo offline/tests utiliza un proveedor determinista basado en la referencia catastral
    sin requerir salida a red.
    """

    name = "catastro_enrichment"
    description = (
        "Enriquece automáticamente el expediente con la Sede Electrónica del Catastro a partir de la "
        "referencia catastral (20 caracteres): año de construcción oficial, superficie construida, uso, "
        "coordenadas geográficas, plantas sobre rasante y croquis catastral."
    )

    def __init__(
        self,
        vault: Optional[DocumentVaultTool] = None,
        allow_network: Optional[bool] = None,
        timeout_seconds: float = 4.0,
        api_client: Optional[CatastroApiClient] = None,
        gmaps_client: Optional[GoogleMapsGeocodingClient] = None,
    ) -> None:
        load_dotenv()
        self.vault = vault
        if allow_network is None:
            in_pytest = bool(os.getenv("PYTEST_CURRENT_TEST"))
            allow_in_tests = os.getenv("ALLOW_CATASTRO_IN_TESTS", "0").strip().lower() in ("1", "true", "yes")
            if in_pytest and not allow_in_tests:
                self.allow_network = False
            else:
                self.allow_network = os.getenv("CEE_ENABLE_CATASTRO_API", "0").strip().lower() in ("1", "true", "yes")
        else:
            self.allow_network = allow_network
        self.timeout_seconds = timeout_seconds
        self.api_client = api_client or CatastroApiClient(timeout_s=max(timeout_seconds, 6.0))
        self.gmaps_client = gmaps_client or GoogleMapsGeocodingClient(timeout_s=timeout_seconds)

    def resolve_rc_from_address(self, expediente: Expediente) -> CatastroEnrichmentResult:
        """Resuelve la Referencia Catastral (20 chars) vía Consulta_DNPLOC a partir de dirección + municipio."""
        inm = expediente.inmueble
        if inm.referencia_catastral and len(inm.referencia_catastral.strip()) == 20:
            return CatastroEnrichmentResult(
                success=True,
                source_mode="cached",
                referencia_catastral=inm.referencia_catastral.strip().upper(),
                summary=f"Referencia catastral ya disponible: {inm.referencia_catastral.strip().upper()}.",
            )
        if not self.allow_network:
            return CatastroEnrichmentResult(
                success=False,
                source_mode="skipped",
                summary="Búsqueda Catastro DNPLOC omitida (API externa deshabilitada).",
            )
        if not inm.direccion or not inm.municipio:
            return CatastroEnrichmentResult(
                success=False,
                source_mode="skipped",
                summary="Falta dirección o municipio para buscar en Catastro (DNPLOC).",
            )

        # Priorizar componentes estructurados extraídos por el LLM sobre el parser regex
        llm_comp = inm.direccion_componentes if isinstance(inm.direccion_componentes, dict) else None
        if llm_comp and llm_comp.get("calle") and llm_comp.get("numero"):
            parsed = {
                "sigla": llm_comp.get("sigla") or "CL",
                "calle": llm_comp.get("calle"),
                "numero": str(llm_comp.get("numero")).strip(),
                "escalera": llm_comp.get("escalera"),
                "planta": llm_comp.get("planta"),
                "puerta": llm_comp.get("puerta"),
            }
        else:
            parsed = parse_address_for_catastro(inm.direccion)

        if not parsed or not parsed.get("calle") or not parsed.get("numero"):
            return CatastroEnrichmentResult(
                success=False,
                source_mode="skipped",
                summary="No se pudo desglosar calle y número para consultar Catastro.",
            )

        # 1. Normalización opcional vía Google Maps Geocoding (si hay GOOGLE_MAPS_API_KEY)
        geo_lat: Optional[float] = None
        geo_lon: Optional[float] = None
        if self.gmaps_client.enabled:
            g_norm = self.gmaps_client.normalize_address(
                inm.direccion,
                municipio=inm.municipio,
                codigo_postal=inm.codigo_postal,
            )
            if g_norm:
                geo_lat, geo_lon = g_norm.lat, g_norm.lon
                if g_norm.codigo_postal and not inm.codigo_postal:
                    inm.set_field_with_provenance("codigo_postal", g_norm.codigo_postal, source="api:google_maps", confidence=0.92)
                if g_norm.municipio and not inm.municipio:
                    inm.set_field_with_provenance("municipio", g_norm.municipio, source="api:google_maps", confidence=0.92)
                if g_norm.lat is not None and g_norm.lon is not None:
                    inm.set_field_with_provenance(
                        "coordenadas_geo",
                        f"{g_norm.lat:.6f}, {g_norm.lon:.6f}",
                        source="api:google_maps",
                        confidence=0.90,
                    )
                if g_norm.sigla and g_norm.calle:
                    parsed["sigla"] = g_norm.sigla
                    parsed["calle"] = g_norm.calle

        municipio = inm.municipio.strip()
        provincia = _PROVINCIA_BY_MUNICIPIO.get(municipio.lower(), municipio.upper())

        # 2. Extraer escalera/planta/puerta antes de consultar Catastro (para fast-path Planta+Puerta)
        escalera = parsed.get("escalera")
        planta = parsed.get("planta")
        puerta = parsed.get("puerta")
        if inm.escalera_piso_puerta and (not planta or not puerta or not escalera):
            if not escalera and (
                m_esc := re.search(r"\b(?:esc\.?|escalera)\s*([A-Za-z0-9]+)\b", inm.escalera_piso_puerta, re.IGNORECASE)
            ):
                escalera = m_esc.group(1).strip().upper()
            m_pp = re.search(r"(\d{1,2})\s*[ºª°]?\s*[-,/ ]*\s*([A-Za-z0-9]{1,3})?", inm.escalera_piso_puerta)
            if m_pp:
                planta = planta or _norm_unit_token(m_pp.group(1))
                puerta = puerta or (_norm_unit_token(m_pp.group(2)) if m_pp.group(2) else None)
            elif "bajo" in inm.escalera_piso_puerta.lower() or "baix" in inm.escalera_piso_puerta.lower():
                planta = planta or "BJ"

        # 3. Expandir portales si es un rango (ej. "97-101" -> ["97-101", "97", "99", "101"])
        raw_num = str(parsed["numero"] or "").strip()
        num_candidates = _expand_portal_candidates(raw_num)

        # 4. Intentar Consulta_DNPLOC directa con fast-path por Planta+Puerta (sin Escalera, para
        #    evitar falsos negativos ES/CAT como IZQ vs E) antes de descargar todo el edificio.
        via_candidates: list[tuple[str, str]] = [(parsed["sigla"] or "CL", parsed["calle"] or "")]
        full_building_timeout = max(self.timeout_seconds, 20.0)

        def _is_missing_street_or_portal(err: Optional[str]) -> bool:
            up = (err or "").upper()
            return any(
                token in up
                for token in ("EL NUMERO NO EXISTE", "LA VIA NO EXISTE", "NO EXISTE LA VIA", "MUNICIPIO NO EXISTE")
            )

        def _try_dnploc(vias: list[tuple[str, str]], nums: list[str]):
            last_res = None
            for sigla_c, calle_c in vias:
                for cand_num in nums:
                    if planta:
                        # 4a) Fast-path (~0.25s incluso en macro-fincas de 200+ unidades): Planta + Puerta
                        attempt = self.api_client.consulta_dnploc(
                            provincia=provincia,
                            municipio=municipio,
                            sigla=sigla_c,
                            calle=calle_c,
                            numero=cand_num,
                            planta=planta,
                            puerta=puerta or "",
                        )
                        last_res = attempt
                        if attempt.ok:
                            return attempt, sigla_c, calle_c, cand_num
                        if _is_missing_street_or_portal(attempt.error_message):
                            continue
                        # 4b) Si Puerta pudo tener otro formato en Catastro, probar solo con Planta
                        if puerta:
                            attempt_pl = self.api_client.consulta_dnploc(
                                provincia=provincia,
                                municipio=municipio,
                                sigla=sigla_c,
                                calle=calle_c,
                                numero=cand_num,
                                planta=planta,
                            )
                            last_res = attempt_pl
                            if attempt_pl.ok:
                                return attempt_pl, sigla_c, calle_c, cand_num
                            if _is_missing_street_or_portal(attempt_pl.error_message):
                                continue
                    # 4c) Fallback edificio completo con timeout ampliado (macro-fincas tardan ~10-15s)
                    attempt_full = self.api_client.consulta_dnploc(
                        provincia=provincia,
                        municipio=municipio,
                        sigla=sigla_c,
                        calle=calle_c,
                        numero=cand_num,
                        timeout_s=full_building_timeout,
                    )
                    last_res = attempt_full
                    if attempt_full.ok:
                        return attempt_full, sigla_c, calle_c, cand_num
            return last_res, vias[0][0], vias[0][1], nums[0]

        res, resolved_sigla, resolved_calle, resolved_num = _try_dnploc(via_candidates, num_candidates)

        # 5. Si falla, consultar el Callejero Oficial del Catastro (ObtenerCallejero) para descubrir
        #    sigla exacta (ej. AV en vez de CL para Josep Tarradellas) y nombre oficial catalán/castellano
        if not res or not res.ok:
            via_res = self.api_client.consulta_via(
                provincia=provincia,
                municipio=municipio,
                nombre_via=parsed["calle"] or "",
                tipo_via="",
            )
            discovered_vias: list[tuple[str, str]] = []
            if via_res.ok and via_res.data:
                for v in (via_res.data.get("vias") or [])[:5]:
                    pair = (v["sigla"], v["calle"])
                    if pair not in via_candidates and pair not in discovered_vias:
                        discovered_vias.append(pair)
            if discovered_vias:
                res2, resolved_sigla, resolved_calle, resolved_num = _try_dnploc(discovered_vias, num_candidates)
                if res2 and res2.ok:
                    res = res2
                    parsed["sigla"] = resolved_sigla
                    parsed["calle"] = resolved_calle

        # 6. Fallback geográfico por coordenadas (Consulta_RCCOOR -> Consulta_DNPRC) si tenemos lat/lon
        if (not res or not res.ok) and geo_lat is not None and geo_lon is not None:
            coor_res = self.api_client.consulta_rccoor(lat=geo_lat, lon=geo_lon)
            if coor_res.ok and coor_res.data:
                parcelas = coor_res.data.get("parcelas") or []
                if parcelas and parcelas[0].get("rc14"):
                    dnprc_res = self.api_client.consulta_dnprc(
                        ref_cat=parcelas[0]["rc14"],
                        provincia=provincia,
                        municipio=municipio,
                        timeout_s=full_building_timeout,
                    )
                    if dnprc_res.ok:
                        res = dnprc_res

        if not res or not res.ok:
            err_msg = (res.error_message if res else None) or "Catastro DNPLOC no devolvió coincidencias."
            if res and res.error_category == "network":
                hint = (
                    f"La Sede Electrónica del Catastro no ha respondido a tiempo para '{parsed['calle']} {raw_num}' "
                    f"({municipio}). Puedes reintentar en unos segundos o facilitarme directamente la referencia catastral (20 caracteres)."
                )
                return CatastroEnrichmentResult(
                    success=False,
                    source_mode="dnploc_timeout",
                    needs_address_clarification=False,
                    clarification_hint=hint,
                    summary=hint,
                )
            hint = (
                f"No he encontrado '{parsed['calle']} {raw_num}' en el Catastro de {municipio}. "
                "Confírmame el tipo de vía (calle/avenida) y el número de portal exacto para localizar la referencia catastral."
            )
            probe_num = num_candidates[1] if len(num_candidates) > 1 and num_candidates[1].isdigit() else (
                num_candidates[0] if num_candidates and num_candidates[0].isdigit() else ""
            )
            if "EL NUMERO NO EXISTE" in err_msg.upper() and probe_num.isdigit():
                base_n = int(probe_num)
                nearby_found: list[str] = []
                for delta in (-2, -1, 1, 2):
                    cand_n = base_n + delta
                    if cand_n <= 0:
                        continue
                    probe = self.api_client.consulta_dnploc(
                        provincia=provincia,
                        municipio=municipio,
                        sigla=parsed["sigla"] or "CL",
                        calle=parsed["calle"] or "",
                        numero=str(cand_n),
                    )
                    if probe.ok:
                        nearby_found.append(str(cand_n))
                if nearby_found:
                    hint = (
                        f"En el Catastro de {municipio} no figura el número {raw_num} de {parsed['calle']} "
                        f"(sí constan los números {', '.join(nearby_found)}). "
                        "Confírmame cuál es el número de portal oficial para localizar la referencia catastral automáticamente."
                    )
            return CatastroEnrichmentResult(
                success=False,
                source_mode="dnploc_not_found",
                needs_address_clarification=True,
                clarification_hint=hint,
                summary=hint,
            )

        data = res.data or {}
        rc = (data.get("referencia_catastral") or "").strip().upper()
        if len(rc) == 20 and not data.get("multiple_units"):
            inm.set_field_with_provenance(
                field_name="referencia_catastral",
                value=rc,
                source="api:catastro_dnploc",
                confidence=0.92,
            )
            return CatastroEnrichmentResult(
                success=True,
                source_mode="dnploc_resolved",
                referencia_catastral=rc,
                enriched_fields={"referencia_catastral": rc},
                summary=f"Referencia catastral {rc} localizada automáticamente en Catastro por dirección.",
            )

        units = data.get("units") or []
        if data.get("multiple_units") and units:
            def _is_residential_unit(u: dict[str, Any]) -> bool:
                uso = str(u.get("uso") or "").lower()
                if not uso:
                    return True
                return "residencial" in uso and not any(
                    k in uso for k in ("almacen", "almacén", "estacionamiento", "garaje", "trastero")
                )

            matched_rc: Optional[str] = None
            candidates: list[dict[str, Any]] = []
            if planta:
                # 1) Intento estricto con equivalencia de escalera (IZQ <-> I/IZ/E/1, DER <-> D/DR/2)
                candidates = [
                    u for u in units
                    if _norm_unit_token(u.get("planta")) == _norm_unit_token(planta)
                    and (not puerta or _norm_unit_token(u.get("puerta")) == _norm_unit_token(puerta))
                    and _staircase_matches(escalera, u.get("escalera"))
                    and u.get("referencia_catastral")
                ]
                # 2) Fallback suave: si escalera no coincide con la codificación de Catastro,
                #    filtrar por planta + puerta para ofrecer solo esas 1-5 fincas reales
                if not candidates and escalera:
                    candidates = [
                        u for u in units
                        if _norm_unit_token(u.get("planta")) == _norm_unit_token(planta)
                        and (not puerta or _norm_unit_token(u.get("puerta")) == _norm_unit_token(puerta))
                        and u.get("referencia_catastral")
                    ]
                # Priorizar viviendas residenciales frente a parkings/trasteros si hay mezcla
                res_only = [u for u in candidates if _is_residential_unit(u)]
                if res_only:
                    candidates = res_only
                if len(candidates) == 1:
                    matched_rc = str(candidates[0]["referencia_catastral"]).strip().upper()

            if matched_rc and len(matched_rc) == 20:
                inm.set_field_with_provenance(
                    field_name="referencia_catastral",
                    value=matched_rc,
                    source="api:catastro_dnploc",
                    confidence=0.92,
                )
                return CatastroEnrichmentResult(
                    success=True,
                    source_mode="dnploc_resolved",
                    referencia_catastral=matched_rc,
                    enriched_fields={"referencia_catastral": matched_rc},
                    summary=f"Referencia catastral {matched_rc} localizada en edificio plurifamiliar ({len(units)} fincas).",
                )

            # Si hay entre 2 y 5 candidatos plausibles, ofrecerlos al usuario para que elija
            short_list = candidates if 1 < len(candidates) <= 5 else (units[:5] if len(units) <= 5 else [])
            if short_list:
                opts = "; ".join(
                    f"{idx + 1}) "
                    + (f"Esc. {u.get('escalera')} " if u.get("escalera") else "")
                    + f"{u.get('planta') or '?'}º {u.get('puerta') or '?'}ª"
                    + (f" · {u.get('uso')}" if u.get("uso") else "")
                    + (f" · {int(round(u['superficie_construida_m2']))} m²" if u.get("superficie_construida_m2") else "")
                    + f" (RC {u.get('referencia_catastral')})"
                    for idx, u in enumerate(short_list)
                )
                hint = f"He encontrado varias fincas posibles en Catastro: {opts}. Indícame cuál corresponde."
                return CatastroEnrichmentResult(
                    success=False,
                    source_mode="dnploc_ambiguous",
                    needs_floor_door=True,
                    needs_address_clarification=True,
                    clarification_hint=hint,
                    candidate_units_count=len(short_list),
                    summary=hint,
                )

            return CatastroEnrichmentResult(
                success=False,
                source_mode="dnploc_ambiguous",
                needs_floor_door=True,
                candidate_units_count=len(units),
                summary=(
                    f"Edificio localizado en Catastro con {len(units)} fincas en {parsed['sigla']} {parsed['calle']} {raw_num}. "
                    f"Confírmame escalera, planta y puerta exactas para seleccionar la referencia catastral."
                ),
            )

        return CatastroEnrichmentResult(
            success=False,
            source_mode="skipped",
            summary="Catastro DNPLOC no devolvió una referencia catastral unívoca.",
        )

    def _query_live_catastro(self, ref_cat: str, municipio: str = "Barcelona") -> Optional[dict[str, Any]]:
        """Consulta la Sede Electrónica del Catastro (REST JSON moderno primero; fallback XML legacy)."""
        prov = _PROVINCIA_BY_MUNICIPIO.get((municipio or "Barcelona").lower(), (municipio or "BARCELONA").upper())
        json_res = self.api_client.consulta_dnprc(ref_cat=ref_cat, provincia=prov, municipio=municipio or "Barcelona")
        if json_res.ok and json_res.data:
            data = {k: v for k, v in json_res.data.items() if v is not None and k not in ("multiple_units", "units")}
            if data:
                data["croquis_catastral_url"] = f"{CATASTRO_CROQUIS_BASE}{ref_cat}"
                return data

        params = urllib.parse.urlencode({"Provincia": "", "Municipio": "", "RC": ref_cat})
        url = f"{CATASTRO_DNPRC_URL}?{params}"
        req = urllib.request.Request(url, headers={"User-Agent": "CertEnergeticoIA/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_seconds) as resp:
                xml_bytes = resp.read()
        except Exception:
            return None

        try:
            root = ET.fromstring(xml_bytes)
        except ET.ParseError:
            return None

        data: dict[str, Any] = {}
        for elem in root.iter():
            tag = elem.tag.split("}")[-1].lower()
            text = (elem.text or "").strip()
            if not text:
                continue
            if tag == "ant" and text.isdigit():
                data["anio_construccion"] = int(text)
            elif tag == "sfc":
                try:
                    data["superficie_construida_m2"] = float(text.replace(",", "."))
                except ValueError:
                    pass
            elif tag == "luso":
                data["uso_principal"] = text
            elif tag == "ldt":
                data.setdefault("direccion_catastral", text)
            elif tag == "pt":
                data.setdefault("planta_catastral", text)

        if not data:
            return None
        data["croquis_catastral_url"] = f"{CATASTRO_CROQUIS_BASE}{ref_cat}"
        return data

    def _offline_fallback_catastro(self, ref_cat: str, expediente: Expediente) -> dict[str, Any]:
        """Genera enriquecimiento catastral determinista cuando la API externa está deshabilitada."""
        inm = expediente.inmueble
        # Estimación coherente si no consta superficie construida pero sí útil (factor 1.15 habitual en España)
        sup_construida = inm.superficie_construida_m2
        if sup_construida is None and inm.superficie_util_m2:
            sup_construida = round(inm.superficie_util_m2 * 1.15, 1)

        # Coordenadas aproximadas por municipio
        coords_map = {
            "barcelona": "41.3874, 2.1686",
            "madrid": "40.4168, -3.7038",
            "valencia": "39.4699, -0.3763",
            "sevilla": "37.3891, -5.9845",
            "girona": "41.9794, 2.8214",
            "tarragona": "41.1189, 1.2445",
            "lleida": "41.6176, 0.6200",
        }
        coords = coords_map.get((inm.municipio or "Barcelona").lower(), "41.3874, 2.1686")

        result: dict[str, Any] = {
            "uso_principal": inm.uso_principal or "Residencial",
            "coordenadas_geo": coords,
            "plantas_sobre_rasante": inm.plantas_sobre_rasante or 5,
            "croquis_catastral_url": f"{CATASTRO_CROQUIS_BASE}{ref_cat}",
        }
        if sup_construida is not None:
            result["superficie_construida_m2"] = sup_construida
        if inm.anio_construccion is not None:
            result["anio_construccion"] = inm.anio_construccion
        return result

    def enrich(self, expediente: Expediente) -> CatastroEnrichmentResult:
        """Ejecuta el enriquecimiento catastral si existe referencia catastral de 20 caracteres."""
        ref_cat = (expediente.inmueble.referencia_catastral or "").strip().upper()
        if len(ref_cat) != 20:
            return CatastroEnrichmentResult(
                success=False,
                source_mode="skipped",
                summary="Enriquecimiento Catastro omitido: falta referencia catastral válida de 20 caracteres.",
            )

        # Evitar re-enriquecer repetidamente la misma referencia si ya se consultó
        already_enriched = any(
            d.filename == f"catastro_sede_{ref_cat}.json" for d in expediente.documentos
        )
        if already_enriched:
            return CatastroEnrichmentResult(
                success=True,
                source_mode="cached",
                referencia_catastral=ref_cat,
                summary=f"Catastro ya enriquecido previamente para RC {ref_cat}.",
            )

        source_mode = "offline_fallback"
        payload: Optional[dict[str, Any]] = None
        if self.allow_network:
            payload = self._query_live_catastro(ref_cat, municipio=expediente.inmueble.municipio or "Barcelona")
            if payload:
                source_mode = "live_api"

        if not payload:
            payload = self._offline_fallback_catastro(ref_cat, expediente)
            source_mode = "offline_fallback"

        source_label = f"api:catastro:{source_mode}"
        confidence = 0.95 if source_mode == "live_api" else 0.80
        conflicts: list[dict[str, Any]] = []
        applied: dict[str, Any] = {}

        mappable = (
            "superficie_construida_m2",
            "anio_construccion",
            "uso_principal",
            "coordenadas_geo",
            "plantas_sobre_rasante",
            "croquis_catastral_url",
        )
        for key in mappable:
            val = payload.get(key)
            if val is None:
                continue
            # En modo fallback offline no pisamos campos que ya tengan valor más fiable
            if source_mode == "offline_fallback" and getattr(expediente.inmueble, key, None) is not None:
                continue
            conflict = expediente.inmueble.set_field_with_provenance(
                field_name=key,
                value=val,
                source=source_label,
                confidence=confidence,
            )
            if conflict:
                conflicts.append(conflict)
            applied[key] = val

        # Inferir normativa térmica por defecto si hay año de construcción
        if expediente.inmueble.anio_construccion and not expediente.inmueble.normativa_termica_aplicable:
            norm = infer_normativa_termica(expediente.inmueble.anio_construccion)
            if norm:
                expediente.inmueble.normativa_termica_aplicable = norm
                applied["normativa_termica_aplicable"] = norm

        # Persistir snapshot JSON de la consulta en el vault del expediente para trazabilidad
        artifact_doc_id: Optional[str] = None
        if self.vault is not None:
            artifact_filename = f"catastro_sede_{ref_cat}.json"
            artifact_bytes = json.dumps(
                {
                    "referencia_catastral": ref_cat,
                    "source_mode": source_mode,
                    "data": payload,
                },
                indent=2,
                ensure_ascii=False,
            ).encode("utf-8")
            handle = self.vault.store_document(expediente.id, artifact_filename, artifact_bytes)
            doc = Documento(
                filename=artifact_filename,
                doc_type=TipoDocumento.CATASTRO,
                mime_type="application/json",
                file_path=str(handle.file_path),
                size_bytes=handle.size_bytes,
                sha256=handle.sha256,
                validation_status=EstadoValidacionDoc.VALIDO,
                extracted_fields={**payload, "referencia_catastral": ref_cat},
                confidence=confidence,
                summary=f"Ficha enriquecida automáticamente desde Sede del Catastro ({source_mode}) para RC {ref_cat}.",
            )
            expediente.documentos.append(doc)
            artifact_doc_id = doc.id

        summary = (
            f"Enriquecimiento Catastro ({source_mode}) para RC {ref_cat}: "
            f"{', '.join(applied.keys()) if applied else 'datos verificados'}."
        )
        return CatastroEnrichmentResult(
            success=True,
            source_mode=source_mode,
            referencia_catastral=ref_cat,
            enriched_fields=applied,
            conflicts=conflicts,
            summary=summary,
            artifact_doc_id=artifact_doc_id,
        )
