"""3. Agente Documental, Visión y Agregación (DocumentIntakeAgent).

Ejecuta el pipeline de agregación de información apoyado en tools/skills dedicados:
- DocumentVaultTool: almacenamiento seguro y acceso a documentos por expediente.
- DocumentClassifierTool: Etapa A.1 clasificación automática (IBI, Nota Simple, Plano, 4 fotos guiadas).
- MultimodalExtractorTool: Etapa A.2 OCR estructurado + visión computacional (placas de equipos, ventanas).
- CatastroEnrichmentTool: Etapa B enriquecimiento autónomo vía Sede Electrónica del Catastro.
- CaseStateMapperTool: Etapa D volcado a los 4 bloques canónicos con provenance y detección de conflictos.
"""

from __future__ import annotations

from typing import Any, Optional

from core.llm.gemini_client import GeminiClient
from core.models.agent_io import DocumentIntakeOutput
from core.models.expediente import (
    Documento,
    EstadoValidacionDoc,
    Expediente,
    TipoDocumento,
)
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.base import BaseAgent
from core.tools import (
    CATASTRO_RE,
    DIRECCION_RE,
    NIF_RE,
    SURFACE_CONSTR_RE,
    SURFACE_UTIL_RE,
    TITULAR_RE,
    YEAR_RE,
    CaseStateMapperTool,
    CatastroEnrichmentResult,
    CatastroEnrichmentTool,
    DocumentClassifierTool,
    DocumentVaultTool,
    MultimodalExtractorTool,
    get_aggregator_tools_manifest,
)


__all__ = [
    "CATASTRO_RE",
    "DIRECCION_RE",
    "DocumentIntakeAgent",
    "NIF_RE",
    "SURFACE_CONSTR_RE",
    "SURFACE_UTIL_RE",
    "TITULAR_RE",
    "YEAR_RE",
]


class DocumentIntakeAgent(BaseAgent):
    name = "DocumentIntakeAgent"

    def __init__(
        self,
        llm_client: Optional[GeminiClient] = None,
        store: Optional[SQLiteCaseStore] = None,
        allow_catastro_network: Optional[bool] = None,
    ) -> None:
        self.llm = llm_client or GeminiClient()
        super().__init__(model_router=self.llm.router)
        self.vault_tool = DocumentVaultTool(store=store)
        self.classifier_tool = DocumentClassifierTool()
        self.extractor_tool = MultimodalExtractorTool(llm_client=self.llm)
        self.catastro_tool = CatastroEnrichmentTool(
            vault=self.vault_tool,
            allow_network=allow_catastro_network,
        )
        self.mapper_tool = CaseStateMapperTool()

    @property
    def tools_manifest(self) -> list[dict[str, str]]:
        return get_aggregator_tools_manifest()

    def list_case_documents(self, expediente: Expediente) -> list[dict[str, Any]]:
        """Skill de acceso al repositorio de documentos asociados al expediente."""
        return self.vault_tool.list_case_documents(expediente)

    def read_case_document_text(self, expediente: Expediente, doc_id: str) -> Optional[str]:
        """Skill de lectura de contenido de un documento almacenado del expediente."""
        return self.vault_tool.read_document_text(expediente, doc_id)

    def resolve_and_enrich_from_catastro(self, expediente: Expediente) -> CatastroEnrichmentResult:
        """Etapa B completa: si falta RC pero hay dirección+municipio, resuelve vía DNPLOC y luego enriquece vía DNPRC."""
        if not expediente.inmueble.referencia_catastral and expediente.inmueble.direccion:
            loc_res = self.catastro_tool.resolve_rc_from_address(expediente)
            if loc_res.needs_floor_door or loc_res.needs_address_clarification:
                action_name = (
                    "tool:catastro_dnploc_ambiguous"
                    if loc_res.needs_floor_door
                    else "tool:catastro_dnploc_not_found"
                )
                self.record_trace(
                    expediente,
                    action=action_name,
                    summary=loc_res.summary,
                    details={
                        "tool": self.catastro_tool.name,
                        "source_mode": loc_res.source_mode,
                        "candidate_units_count": loc_res.candidate_units_count,
                        "needs_floor_door": loc_res.needs_floor_door,
                        "needs_address_clarification": loc_res.needs_address_clarification,
                    },
                    llm_called=False,
                )
                return loc_res
            if loc_res.success and loc_res.referencia_catastral:
                self.record_trace(
                    expediente,
                    action="tool:catastro_dnploc_resolved",
                    summary=loc_res.summary,
                    details={
                        "tool": self.catastro_tool.name,
                        "source_mode": loc_res.source_mode,
                        "referencia_catastral": loc_res.referencia_catastral,
                    },
                    llm_called=False,
                )
        return self.enrich_from_catastro(expediente)

    def enrich_from_catastro(self, expediente: Expediente) -> CatastroEnrichmentResult:
        """Etapa B: Invoca autónomamente la Sede Electrónica del Catastro cuando hay RC de 20 chars."""
        result = self.catastro_tool.enrich(expediente)
        if result.success and result.source_mode != "cached":
            self.record_trace(
                expediente,
                action="tool:catastro_enrichment",
                summary=result.summary,
                details={
                    "tool": self.catastro_tool.name,
                    "source_mode": result.source_mode,
                    "referencia_catastral": result.referencia_catastral,
                    "enriched_keys": list(result.enriched_fields.keys()),
                    "artifact_doc_id": result.artifact_doc_id,
                },
                llm_called=False,
            )
        return result

    def ingest(
        self,
        expediente: Expediente,
        filename: str,
        content_bytes: bytes,
        mime_type: str = "application/octet-stream",
        file_path: Optional[str] = None,
    ) -> DocumentIntakeOutput:
        # 1. Almacenamiento seguro en el Vault del expediente
        stored = self.vault_tool.store_document(
            expediente.id,
            filename,
            content_bytes,
            existing_path=file_path,
        )

        text_preview = ""
        try:
            text_preview = content_bytes.decode("utf-8", errors="ignore")
        except Exception:
            text_preview = ""

        # 2. Etapa A.1: Clasificación automática
        doc_type = self.classifier_tool.classify(filename, text_preview, mime_type)

        # 3. Etapa A.2: Extracción multimodal (OCR estructurado + Visión computacional)
        source_label = f"doc:{doc_type.value}:{filename}"
        profile = self.get_model_profile()
        extraction = self.extractor_tool.extract_document(
            filename=filename,
            content_bytes=content_bytes,
            mime_type=mime_type,
            doc_type=doc_type,
            source_label=source_label,
            model_id=profile.model_id,
        )

        if extraction.suggested_doc_type is not None:
            doc_type = extraction.suggested_doc_type
            source_label = f"doc:{doc_type.value}:{filename}"

        extracted = extraction.extracted_fields
        equipos = extraction.equipos_detectados
        zonas_termicas = extraction.zonas_termicas
        cerramientos = extraction.cerramientos
        extraction_notes = extraction.notes
        confidence = extraction.confidence
        llm_called = extraction.llm_called

        # Flags de paquete de registro
        if doc_type == TipoDocumento.XML_CEE:
            expediente.paquete_registro.xml_present = True
        elif doc_type == TipoDocumento.PDF_CEE:
            expediente.paquete_registro.pdf_present = True
        elif doc_type == TipoDocumento.JUSTIFICANTE_TASA:
            expediente.paquete_registro.fee_status = "pagada"
        elif doc_type in (TipoDocumento.ESCRITURA_NOTA_SIMPLE, TipoDocumento.REPRESENTACION_TITULARIDAD):
            expediente.paquete_registro.representation_verified = True

        # Crear documento y registrarlo en el expediente
        doc = Documento(
            filename=filename,
            doc_type=doc_type,
            mime_type=mime_type,
            file_path=str(stored.file_path),
            size_bytes=stored.size_bytes,
            sha256=stored.sha256,
            extracted_fields=extracted,
            confidence=confidence,
        )

        # 4. Etapa D: Mapeo al objeto canónico del expediente (4 bloques + Equipos + Zonas + Cerramientos)
        mapping = self.mapper_tool.apply(
            expediente,
            extracted_fields=extracted,
            source_label=source_label,
            confidence=confidence,
            equipos=equipos,
            zonas_termicas=zonas_termicas,
            cerramientos=cerramientos,
            source_doc_id=doc.id,
        )
        conflicts = mapping.conflicts

        # Estado de validación documental + diagnóstico accionable si el archivo es ilegible o incompleto
        is_image_or_pdf = (mime_type or "").lower().startswith(("image/", "application/pdf"))
        unreadable_hint: Optional[str] = None
        if conflicts:
            val_status = EstadoValidacionDoc.INCONSISTENTE
        elif len(content_bytes) == 0 or (is_image_or_pdf and not extracted and not equipos and confidence < 0.45):
            val_status = EstadoValidacionDoc.INCOMPLETO
            if doc_type in (
                TipoDocumento.FOTO_PLACA_CALDERA_ACS,
                TipoDocumento.FOTO_PLACA_CLIMA,
                TipoDocumento.FICHA_EQUIPO_FOTO,
            ):
                unreadable_hint = (
                    "No se han podido leer los datos del equipo (imagen borrosa, recortada o sin texto legible). "
                    "Puedes subir una foto más nítida de la placa o escribir marca, modelo y combustible en el chat."
                )
            elif doc_type in (TipoDocumento.RECIBO_IBI, TipoDocumento.CATASTRO, TipoDocumento.ESCRITURA_NOTA_SIMPLE):
                unreadable_hint = (
                    "No se han detectado datos legibles en el documento (PDF escaneado sin texto o archivo incompleto). "
                    "Puedes subir una copia más nítida o indicar la dirección exacta o referencia catastral de 20 caracteres."
                )
            else:
                unreadable_hint = (
                    "El archivo no contiene datos legibles o está incompleto. "
                    "Puedes subir una versión más nítida o aportar el dato directamente en el chat."
                )
        elif extracted or equipos or doc_type in (
            TipoDocumento.JUSTIFICANTE_TASA,
            TipoDocumento.PDF_CEE,
            TipoDocumento.FICHA_EQUIPO_FOTO,
            TipoDocumento.FOTO_PLACA_CALDERA_ACS,
            TipoDocumento.FOTO_PLACA_CLIMA,
            TipoDocumento.FOTO_VENTANA_ENVOLVENTE,
            TipoDocumento.FOTO_FACHADA_SALON,
            TipoDocumento.RECIBO_IBI,
            TipoDocumento.ITE_INFORME,
            TipoDocumento.LICENCIA_OBRAS,
            TipoDocumento.CEDULA_HABITABILIDAD,
            TipoDocumento.CERTIFICADO_AMIANTO,
        ):
            val_status = EstadoValidacionDoc.VALIDO
        else:
            val_status = EstadoValidacionDoc.INCOMPLETO
            unreadable_hint = (
                "No se han podido extraer campos estructurados del archivo. "
                "Indica el dato clave en el chat o adjunta un documento alternativo (IBI, nota simple, plano o foto de equipo)."
            )

        extra_eq_msg = f" + {len(equipos)} equipo(s) térmico(s) identificado(s)" if equipos else ""
        summary = (
            f"Documento '{filename}' clasificado como {doc_type.value} ({val_status.value}). "
            f"Campos extraídos: {', '.join(extracted.keys()) if extracted else 'ninguno estructurado'}{extra_eq_msg}."
        )
        if unreadable_hint:
            summary = f"{summary} {unreadable_hint}"
        doc.validation_status = val_status
        doc.summary = summary
        doc.notes = [f"Conflicto en {c['field']}: {c['existing_value']} vs {c['new_value']}" for c in conflicts]
        if extraction_notes:
            doc.notes.extend(extraction_notes)
        if unreadable_hint:
            doc.notes.append(unreadable_hint)
        if equipos:
            for eq in equipos:
                eq_desc = " ".join(
                    p for p in [eq.tipo_equipo, eq.marca, eq.modelo, f"{eq.potencia_nominal_kw} kW" if eq.potencia_nominal_kw else None] if p
                )
                doc.notes.append(f"Equipo detectado: {eq_desc}")

        expediente.documentos.append(doc)

        self.record_trace(
            expediente,
            action="ingest_document",
            summary=summary,
            details={
                "doc_id": doc.id,
                "doc_type": doc_type.value,
                "tools_used": [
                    self.vault_tool.name,
                    self.classifier_tool.name,
                    self.extractor_tool.name,
                    self.mapper_tool.name,
                ],
                "extracted_keys": list(extracted.keys()),
                "equipos_count": len(equipos),
                "conflicts_count": len(conflicts),
                "sha256_prefix": stored.sha256[:12],
            },
            llm_called=llm_called,
        )

        return DocumentIntakeOutput(
            documento=doc,
            extracted_fields=extracted,
            conflicts_detected=conflicts,
            summary=summary,
        )
