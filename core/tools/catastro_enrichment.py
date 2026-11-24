"""Tool/Skill: CatastroEnrichmentTool — Etapa B: Enriquecimiento autónomo vía Sede Electrónica del Catastro."""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Optional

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


@dataclass
class CatastroEnrichmentResult:
    success: bool
    source_mode: str  # "live_api" | "offline_fallback" | "skipped"
    referencia_catastral: Optional[str] = None
    enriched_fields: dict[str, Any] = field(default_factory=dict)
    conflicts: list[dict[str, Any]] = field(default_factory=list)
    summary: str = ""
    artifact_doc_id: Optional[str] = None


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
    ) -> None:
        self.vault = vault
        if allow_network is None:
            self.allow_network = os.getenv("CEE_ENABLE_CATASTRO_API", "0").strip().lower() in ("1", "true", "yes")
        else:
            self.allow_network = allow_network
        self.timeout_seconds = timeout_seconds

    def _query_live_catastro(self, ref_cat: str) -> Optional[dict[str, Any]]:
        """Consulta el endpoint público oficial Consulta_DNPRC de la Sede Electrónica del Catastro."""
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
            payload = self._query_live_catastro(ref_cat)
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
