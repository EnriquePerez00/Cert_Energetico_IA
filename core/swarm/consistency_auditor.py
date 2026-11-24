"""4. Agente Auditor de Coherencia (ConsistencyAuditorAgent)."""

from __future__ import annotations

import re
from typing import Optional

from core.llm.model_router import ModelRouter
from core.models.agent_io import ConsistencyAuditOutput
from core.models.expediente import (
    EstadoValidacionDoc,
    Expediente,
    FamiliaEdificacion,
    HallazgoAuditoria,
    SeveridadHallazgo,
    TipoDocumento,
)
from core.policy.loader import PolicyPackLoader
from core.swarm.base import BaseAgent


CATASTRO_EXACT_RE = re.compile(r"^[0-9A-Z]{20}$")


class ConsistencyAuditorAgent(BaseAgent):
    name = "ConsistencyAuditorAgent"

    def __init__(
        self,
        policy_loader: Optional[PolicyPackLoader] = None,
        model_router: Optional[ModelRouter] = None,
    ) -> None:
        super().__init__(model_router=model_router)
        self.loader = policy_loader or PolicyPackLoader()

    def _add_or_keep(
        self,
        existing_resolved: dict[str, HallazgoAuditoria],
        new_list: list[HallazgoAuditoria],
        key_id: str,
        severity: SeveridadHallazgo,
        category: str,
        title: str,
        description: str,
        field_path: Optional[str] = None,
        sources: Optional[list[str]] = None,
    ) -> None:
        if key_id in existing_resolved:
            new_list.append(existing_resolved[key_id])
            return
        new_list.append(
            HallazgoAuditoria(
                id=key_id,
                severity=severity,
                category=category,
                title=title,
                description=description,
                field_path=field_path,
                sources_involved=sources or [],
                status="abierto",
            )
        )

    def run(self, expediente: Expediente) -> ConsistencyAuditOutput:
        bundle = self.loader.resolve(
            ccaa=expediente.inmueble.ccaa,
            municipio=expediente.inmueble.municipio,
            familia=expediente.familia,
            anio_construccion=expediente.inmueble.anio_construccion,
        )

        # Preservar hallazgos que ya fueron resueltos o aceptados manualmente
        existing_resolved = {
            h.id: h for h in expediente.hallazgos_auditoria if h.status in ("resuelto", "aceptado")
        }
        findings: list[HallazgoAuditoria] = []

        # 1. Cruce de superficie útil entre fuentes (Catastro, planos, chat, XML)
        surf_sources: list[tuple[str, float]] = []
        if prov := expediente.inmueble.campos_provenance.get("superficie_util_m2"):
            for prev in prov.previous_values:
                val = prev.get("value") or prev.get("proposed_value")
                if isinstance(val, (int, float)):
                    surf_sources.append((str(prev.get("source", "prev")), float(val)))
            if isinstance(prov.value, (int, float)):
                surf_sources.append((prov.source, float(prov.value)))

        for doc in expediente.documentos:
            if isinstance(doc.extracted_fields.get("superficie_util_m2"), (int, float)):
                src = f"doc:{doc.doc_type.value}:{doc.filename}"
                val = float(doc.extracted_fields["superficie_util_m2"])
                if (src, val) not in surf_sources:
                    surf_sources.append((src, val))

        if len(surf_sources) >= 2:
            vals = [v for _, v in surf_sources]
            min_v, max_v = min(vals), max(vals)
            if min_v > 0 and ((max_v - min_v) / min_v) > 0.05:
                self._add_or_keep(
                    existing_resolved,
                    findings,
                    key_id="AUD-SURF-MISMATCH",
                    severity=SeveridadHallazgo.CRITICO,
                    category="superficie",
                    title="Discrepancia de superficie útil entre fuentes",
                    description=(
                        f"Se detectan valores incompatibles de superficie útil ({min_v:.1f} m² vs {max_v:.1f} m², "
                        f"diferencia > 5%). Es necesario aclarar cuál prevalece antes del cálculo y registro."
                    ),
                    field_path="inmueble.superficie_util_m2",
                    sources=[f"{s}={v} m²" for s, v in surf_sources],
                )
                for doc in expediente.documentos:
                    if "superficie_util_m2" in doc.extracted_fields:
                        doc.validation_status = EstadoValidacionDoc.INCONSISTENTE

        # 1b. Coherencia superficie construida (Catastro) vs superficie útil (plano/chat)
        sup_util = expediente.inmueble.superficie_util_m2
        sup_constr = expediente.inmueble.superficie_construida_m2
        if sup_util is not None and sup_constr is not None and sup_constr > 0:
            ratio = sup_util / sup_constr
            if sup_util > sup_constr:
                question = (
                    f"La superficie útil ({sup_util:.1f} m²) supera la construida en Catastro ({sup_constr:.1f} m²). "
                    "¿Puedes confirmar si el plano incluye terraza o si hubo una ampliación?"
                )
                expediente.inmueble.mark_field_needs_confirmation("superficie_util_m2", question)
                self._add_or_keep(
                    existing_resolved,
                    findings,
                    key_id="AUD-SURF-UTIL-GT-CONSTR",
                    severity=SeveridadHallazgo.ADVERTENCIA,
                    category="superficie",
                    title="Superficie útil superior a la construida catastral (requiere confirmación)",
                    description=question,
                    field_path="inmueble.superficie_util_m2",
                    sources=[f"superficie_util_m2={sup_util}", f"superficie_construida_m2={sup_constr}"],
                )
            elif ratio < 0.72:
                question = (
                    f"Catastro indica {sup_constr:.1f} m² construidos pero consta {sup_util:.1f} m² útiles "
                    f"(relación {ratio * 100:.0f}%, inferior al rango habitual 75%-90%). "
                    "¿La diferencia corresponde a elementos comunes, galería o terraza no habitable?"
                )
                expediente.inmueble.mark_field_needs_confirmation("superficie_util_m2", question)
                self._add_or_keep(
                    existing_resolved,
                    findings,
                    key_id="AUD-SURF-CONSTR-RATIO",
                    severity=SeveridadHallazgo.ADVERTENCIA,
                    category="superficie",
                    title="Discordancia entre superficie construida catastral y útil (requiere confirmación)",
                    description=question,
                    field_path="inmueble.superficie_util_m2",
                    sources=[f"superficie_construida_m2={sup_constr}", f"superficie_util_m2={sup_util}"],
                )

        # 1c. Cruce de dirección entre IBI, Catastro y chat
        addr_prov = expediente.inmueble.campos_provenance.get("direccion")
        if addr_prov and addr_prov.previous_values:
            current_norm = re.sub(r"[^a-z0-9]", "", str(addr_prov.value or "").lower())
            prev_val = addr_prov.previous_values[-1].get("value") or addr_prov.previous_values[-1].get("proposed_value")
            prev_norm = re.sub(r"[^a-z0-9]", "", str(prev_val or "").lower())
            if current_norm and prev_norm and current_norm not in prev_norm and prev_norm not in current_norm:
                question = (
                    f"La dirección difiere entre fuentes ('{prev_val}' vs '{addr_prov.value}'). "
                    "¿Cuál es la dirección exacta (con escalera/piso/puerta)?"
                )
                expediente.inmueble.mark_field_needs_confirmation("direccion", question)
                self._add_or_keep(
                    existing_resolved,
                    findings,
                    key_id="AUD-ADDR-MISMATCH",
                    severity=SeveridadHallazgo.ADVERTENCIA,
                    category="administrativo",
                    title="Diferencia de dirección entre fuentes (requiere confirmación)",
                    description=question,
                    field_path="inmueble.direccion",
                    sources=[str(prev_val), str(addr_prov.value)],
                )

        # 2. Incompatibilidad entre año de construcción y sistema constructivo
        anio = expediente.inmueble.anio_construccion
        sist = (expediente.inmueble.sistema_constructivo or "").lower()
        if anio is not None and sist:
            if anio < 1980 and ("sate" in sist and "reforma" not in sist and "rehabilit" not in sist):
                self._add_or_keep(
                    existing_resolved,
                    findings,
                    key_id="AUD-YEAR-ENVELOPE",
                    severity=SeveridadHallazgo.CRITICO,
                    category="constructivo",
                    title="Año de construcción incompatible con sistema constructivo declarado",
                    description=(
                        f"El inmueble data de {anio} (anterior a NBE-CT-79), pero figura '{expediente.inmueble.sistema_constructivo}' "
                        "sin acreditar rehabilitación energética previa. Confirmar en visita técnica o aportar licencia de reforma."
                    ),
                    field_path="inmueble.sistema_constructivo",
                    sources=[f"anio_construccion={anio}", f"sistema_constructivo={expediente.inmueble.sistema_constructivo}"],
                )

        # 2b. Coherencia de caldera (condensación vs edificio antiguo sin año de instalación)
        if anio is not None and anio < 1995:
            for eq in expediente.inmueble.equipos_termicos:
                if eq.tipo_equipo == "caldera" and eq.tecnologia == "condensacion" and not eq.anio_instalacion:
                    question = (
                        f"El edificio es de {anio} pero la foto/ficha muestra una caldera de condensación "
                        f"({eq.marca or ''} {eq.modelo or ''}). ¿En qué año aproximado se instaló esta caldera?"
                    ).strip()
                    expediente.inmueble.mark_field_needs_confirmation("sistema_calefaccion", question)
                    self._add_or_keep(
                        existing_resolved,
                        findings,
                        key_id="AUD-BOILER-YEAR-CONFIRM",
                        severity=SeveridadHallazgo.ADVERTENCIA,
                        category="instalaciones",
                        title="Caldera de condensación en edificio antiguo (requiere confirmación de año)",
                        description=question,
                        field_path="inmueble.sistema_calefaccion",
                        sources=[f"anio_construccion={anio}", eq.source],
                    )
                    break

        # 3. Validación de formato de Referencia Catastral
        ref_cat = expediente.inmueble.referencia_catastral
        if ref_cat and not CATASTRO_EXACT_RE.match(ref_cat.strip().upper()):
            self._add_or_keep(
                existing_resolved,
                findings,
                key_id="AUD-CATASTRO-FMT",
                severity=SeveridadHallazgo.CRITICO,
                category="catastro",
                title="Formato de referencia catastral inválido",
                description=(
                    f"La referencia catastral '{ref_cat}' no cumple el formato estándar de 20 caracteres alfanuméricos "
                    "exigido por el registro ICAEN."
                ),
                field_path="inmueble.referencia_catastral",
                sources=["inmueble.referencia_catastral"],
            )

        # 4. Consistencia XML vs PDF del CEE (calificación, referencia catastral, titular)
        xml_docs = [d for d in expediente.documentos if d.doc_type == TipoDocumento.XML_CEE]
        pdf_docs = [d for d in expediente.documentos if d.doc_type == TipoDocumento.PDF_CEE]
        if xml_docs and pdf_docs:
            xml_fields = xml_docs[-1].extracted_fields
            pdf_fields = pdf_docs[-1].extracted_fields
            xml_rating = xml_fields.get("xml_rating")
            pdf_rating = pdf_fields.get("doc_rating")
            if xml_rating and pdf_rating and xml_rating != pdf_rating:
                self._add_or_keep(
                    existing_resolved,
                    findings,
                    key_id="AUD-XML-PDF-RATING",
                    severity=SeveridadHallazgo.CRITICO,
                    category="xml_pdf",
                    title="Inconsistencia de calificación entre XML y PDF del CEE",
                    description=(
                        f"El archivo XML indica calificación '{xml_rating}' mientras el PDF indica '{pdf_rating}'. "
                        "El ICAEN rechazará el expediente si XML y PDF no coinciden exactamente."
                    ),
                    field_path="paquete_registro.xml_pdf_consistent",
                    sources=[xml_docs[-1].filename, pdf_docs[-1].filename],
                )

            # Cruce de referencia catastral entre formulario, XML y PDF
            cat_candidates: list[tuple[str, str]] = []
            if ref_cat:
                cat_candidates.append(("expediente", ref_cat.strip().upper()))
            if xml_fields.get("referencia_catastral"):
                cat_candidates.append((xml_docs[-1].filename, str(xml_fields["referencia_catastral"]).strip().upper()))
            if pdf_fields.get("referencia_catastral"):
                cat_candidates.append((pdf_docs[-1].filename, str(pdf_fields["referencia_catastral"]).strip().upper()))
            if len({v for _, v in cat_candidates}) > 1:
                self._add_or_keep(
                    existing_resolved,
                    findings,
                    key_id="AUD-XML-PDF-CATASTRO",
                    severity=SeveridadHallazgo.CRITICO,
                    category="xml_pdf",
                    title="Discrepancia de referencia catastral entre formulario, XML y PDF",
                    description=(
                        "La referencia catastral no coincide exactamente entre el formulario del expediente, "
                        "el XML de cálculo y el PDF del CEE."
                    ),
                    field_path="inmueble.referencia_catastral",
                    sources=[f"{s}={v}" for s, v in cat_candidates],
                )

            # Cruce de titular entre XML y PDF si ambos lo declaran
            xml_tit = (xml_fields.get("titular_nombre") or "").strip().lower()
            pdf_tit = (pdf_fields.get("titular_nombre") or "").strip().lower()
            if xml_tit and pdf_tit and xml_tit != pdf_tit:
                self._add_or_keep(
                    existing_resolved,
                    findings,
                    key_id="AUD-XML-PDF-TITULAR",
                    severity=SeveridadHallazgo.CRITICO,
                    category="xml_pdf",
                    title="Discrepancia de titular entre XML y PDF del CEE",
                    description=(
                        f"El titular en XML ('{xml_fields.get('titular_nombre')}') no coincide con el PDF "
                        f"('{pdf_fields.get('titular_nombre')}')."
                    ),
                    field_path="inmueble.titular_nombre",
                    sources=[xml_docs[-1].filename, pdf_docs[-1].filename],
                )

        # 5. Umbrales normativos de superficie para familias D (>250 m²) y E (>500 m²)
        surf = expediente.inmueble.superficie_util_m2
        if expediente.familia == FamiliaEdificacion.D_EDIFICIO_PUBLICO_250 and surf is not None and surf <= 250:
            self._add_or_keep(
                existing_resolved,
                findings,
                key_id="AUD-FAM-D-THRESHOLD",
                severity=SeveridadHallazgo.ADVERTENCIA,
                category="normativa",
                title="Superficie inferior al umbral de 250 m² (Familia D)",
                description=f"Se declaró {surf} m² en un edificio público. Verificar si realmente supera los 250 m² exigidos para exhibición obligatoria.",
                field_path="inmueble.superficie_util_m2",
            )
        if expediente.familia == FamiliaEdificacion.E_PUBLICA_CONCURRENCIA_500 and surf is not None and surf <= 500:
            self._add_or_keep(
                existing_resolved,
                findings,
                key_id="AUD-FAM-E-THRESHOLD",
                severity=SeveridadHallazgo.ADVERTENCIA,
                category="normativa",
                title="Superficie inferior al umbral de 500 m² (Familia E)",
                description=f"Se declaró {surf} m² en local privado de pública concurrencia. Verificar si aplica Familia E (>500 m²) o venta/alquiler estándar.",
                field_path="inmueble.superficie_util_m2",
            )

        # 6. Faltas de campos obligatorios de la familia
        missing_fields = [
            f for f in bundle.mandatory_fields if not getattr(expediente.inmueble, f, None)
        ]
        if missing_fields:
            self._add_or_keep(
                existing_resolved,
                findings,
                key_id="AUD-MISSING-MANDATORY",
                severity=SeveridadHallazgo.ADVERTENCIA,
                category="completitud",
                title="Faltan campos obligatorios para la familia detectada",
                description=f"Pendientes de aportar o extraer: {', '.join(missing_fields)}.",
            )

        expediente.hallazgos_auditoria = findings
        critical_count = sum(
            1 for h in findings if h.severity == SeveridadHallazgo.CRITICO and h.status == "abierto"
        )
        warning_count = sum(
            1 for h in findings if h.severity == SeveridadHallazgo.ADVERTENCIA and h.status == "abierto"
        )

        summary = (
            f"Auditoría completada: {critical_count} críticos abiertos, "
            f"{warning_count} advertencias, {len(missing_fields)} campos obligatorios pendientes."
        )
        self.record_trace(
            expediente,
            action="audit_consistency",
            summary=summary,
            details={
                "critical_count": critical_count,
                "warning_count": warning_count,
                "missing_fields": missing_fields,
            },
        )

        return ConsistencyAuditOutput(
            hallazgos=findings,
            critical_count=critical_count,
            warning_count=warning_count,
            missing_mandatory_fields=missing_fields,
            summary=summary,
        )
