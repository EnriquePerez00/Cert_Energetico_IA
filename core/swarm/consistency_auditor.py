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
from core.storage.knowledge_graph import KnowledgeGraphStore
from core.swarm.base import BaseAgent
from core.tools.regulatory_library import RegulatoryLibraryTool


CATASTRO_EXACT_RE = re.compile(r"^[0-9A-Z]{20}$")


class ConsistencyAuditorAgent(BaseAgent):
    name = "ConsistencyAuditorAgent"

    def __init__(
        self,
        policy_loader: Optional[PolicyPackLoader] = None,
        model_router: Optional[ModelRouter] = None,
        kg_store: Optional[KnowledgeGraphStore] = None,
        regulatory_tool: Optional[RegulatoryLibraryTool] = None,
    ) -> None:
        super().__init__(model_router=model_router)
        self.loader = policy_loader or PolicyPackLoader()
        self.kg = kg_store
        self.regulatory_tool = regulatory_tool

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
        normative_ref: Optional[str] = None,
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
                normative_ref=normative_ref,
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

        # 1c. Cruce de dirección entre IBI, Catastro y chat (ignorar si ambos valores son corrección del usuario en chat)
        addr_prov = expediente.inmueble.campos_provenance.get("direccion")
        if addr_prov and addr_prov.previous_values:
            last_prev = addr_prov.previous_values[-1]
            curr_src = (addr_prov.source or "").lower()
            prev_src = str(last_prev.get("source") or "").lower()
            both_from_chat = curr_src.startswith("chat") and prev_src.startswith("chat")
            if not both_from_chat:
                current_norm = re.sub(r"[^a-z0-9]", "", str(addr_prov.value or "").lower())
                prev_val = last_prev.get("value") or last_prev.get("proposed_value")
                prev_norm = re.sub(r"[^a-z0-9]", "", str(prev_val or "").lower())
                if current_norm and prev_norm and current_norm not in prev_norm and prev_norm not in current_norm:
                    suggested_full = None
                    try:
                        from connectors.admins.google_maps_client import GoogleMapsClient
                        gmaps = GoogleMapsClient()
                        if gmaps.enabled:
                            candidate = str(addr_prov.value) if re.search(r"\d+", str(addr_prov.value or "")) else str(prev_val)
                            res = gmaps.geocode(candidate, municipio=expediente.inmueble.municipio)
                            if res and res.formatted_address:
                                suggested_full = res.formatted_address
                    except Exception:
                        suggested_full = None

                    if suggested_full:
                        question = (
                            f"La dirección difiere entre fuentes ('{prev_val}' vs '{addr_prov.value}'). "
                            f"¿Confirmas **{suggested_full}** o cuál es la dirección exacta (con escalera/piso/puerta)?"
                        )
                    else:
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
                normative_ref="ES-CT-ICAEN-CRITERIOS · Art. 2",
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

        # 7. Auditoría de dependencias secuenciales del Knowledge Graph (MOD-01 a MOD-12)
        if self.kg is not None:
            self.kg.evaluate_expediente_knowledge_graph(expediente)

        present_types = {d.doc_type for d in expediente.documentos}
        # Si el usuario pretende tramitar Licencia de Primera Ocupación (LPO) sin CFO o sin copia sellada SETID ICT en plurifamiliar
        if TipoDocumento.LICENCIA_PRIMERA_OCUPACION in present_types:
            for blk in expediente.bloqueos_secuenciales:
                if blk.id == "BLK-02-TELECOM-PRIMERA-OCUPACION" and blk.blocked:
                    self._add_or_keep(
                        existing_resolved,
                        findings,
                        key_id="AUD-KG-BLK-02-ICT-LPO",
                        severity=SeveridadHallazgo.CRITICO,
                        category="knowledge_graph",
                        title="Bloqueo de Telecomunicaciones sobre Primera Ocupación (MOD-05 -> MOD-01)",
                        description=(
                            f"{blk.description} Requisitos pendientes: {'; '.join(blk.missing_prerequisites)}."
                        ),
                        sources=["KnowledgeGraph:BLK-02-TELECOM-PRIMERA-OCUPACION"],
                    )
        # Si es promoción HPO (MOD-12) y aún no consta Calificación Provisional o Definitiva
        if expediente.inmueble.regimen_hpo and not (
            TipoDocumento.CALIFICACION_PROVISIONAL_HPO in present_types
            or TipoDocumento.CALIFICACION_DEFINITIVA_HPO in present_types
        ):
            self._add_or_keep(
                existing_resolved,
                findings,
                key_id="AUD-KG-MOD12-HPO",
                severity=SeveridadHallazgo.ADVERTENCIA,
                category="knowledge_graph",
                title="Promoción sujeta a HPO/VPO (MOD-12): pendiente expediente de Calificación ante Agència de l'Habitatge",
                description=(
                    "Se ha detectado régimen de Vivienda Protegida (HPO). Es obligatorio tramitar la Calificación "
                    "Provisional (Ex-Ante) y Definitiva (Ex-Post) ante la Agència de l'Habitatge de Catalunya / IMHAB."
                ),
                sources=["KnowledgeGraph:MOD-12"],
            )

        # 8. Auditoría normativa paramétrica vía RegulatoryLibraryTool (RD 390/2021, CTE DB-HE, Decret 141/2012, ORPIMO)
        if self.regulatory_tool is not None and expediente.familia != FamiliaEdificacion.NO_CLASIFICADA:
            sev_map = {
                "critico": SeveridadHallazgo.CRITICO,
                "advertencia": SeveridadHallazgo.ADVERTENCIA,
                "info": SeveridadHallazgo.INFO,
            }
            # 8a. Eficiencia Energética (RD 390/2021 + CTE DB-HE Zona C2 + ICAEN)
            ee_res = self.regulatory_tool.check_thresholds(
                "eficiencia_energetica",
                {
                    "familia": expediente.familia.value,
                    "cee_phase": expediente.borrador_tecnico.cee_phase,
                    "software_target": expediente.borrador_tecnico.software_target,
                    "estimated_rating": expediente.borrador_tecnico.estimated_rating,
                    "inspection_date": expediente.borrador_tecnico.inspection_date,
                    "primary_energy_kwh_m2": expediente.borrador_tecnico.primary_energy_kwh_m2,
                    "porcentaje_envolvente_reformada": expediente.inmueble.porcentaje_envolvente_reformada,
                },
            )
            for f in ee_res.get("findings", []):
                self._add_or_keep(
                    existing_resolved,
                    findings,
                    key_id=f["id"],
                    severity=sev_map.get(f["severity"], SeveridadHallazgo.ADVERTENCIA),
                    category="normativa_cee",
                    title=f["title"],
                    description=f["description"],
                    normative_ref=f.get("source_ref"),
                    sources=[f"RegulatoryLibrary:{f.get('source_ref', 'RD390/2021')}"],
                )

            # 8b. Habitabilidad (Decret 141/2012) para expedientes residenciales con datos dimensionales
            if expediente.familia in (
                FamiliaEdificacion.A_VIVIENDA_EXISTENTE,
                FamiliaEdificacion.B_OBRA_NUEVA,
                FamiliaEdificacion.C_REFORMA_AMPLIACION,
            ) and (
                expediente.inmueble.superficie_util_m2 is not None
                or expediente.inmueble.altura_libre_m is not None
            ):
                hab_res = self.regulatory_tool.check_thresholds(
                    "habitabilidad",
                    {
                        "primera_ocupacion": expediente.familia == FamiliaEdificacion.B_OBRA_NUEVA or expediente.inmueble.cambio_uso,
                        "obra_nueva": expediente.familia == FamiliaEdificacion.B_OBRA_NUEVA,
                        "cambio_uso": expediente.inmueble.cambio_uso,
                        "municipio": expediente.inmueble.municipio,
                        "anio_construccion": expediente.inmueble.anio_construccion,
                        "superficie_util_m2": expediente.inmueble.superficie_util_m2,
                        "altura_libre_m": expediente.inmueble.altura_libre_m,
                    },
                )
                for f in hab_res.get("findings", []):
                    self._add_or_keep(
                        existing_resolved,
                        findings,
                        key_id=f["id"],
                        severity=sev_map.get(f["severity"], SeveridadHallazgo.ADVERTENCIA),
                        category="habitabilidad",
                        title=f["title"],
                        description=f["description"],
                        normative_ref=f.get("source_ref"),
                        sources=[f"RegulatoryLibrary:{f.get('source_ref', 'Decret 141/2012')}"],
                    )

            # 8c. ORPIMO / Patrimonio Barcelona
            if expediente.inmueble.catalogacion_patrimonial or expediente.inmueble.cambio_uso:
                orp_res = self.regulatory_tool.check_thresholds(
                    "orpimo",
                    {
                        "obra_nueva": expediente.familia == FamiliaEdificacion.B_OBRA_NUEVA,
                        "cambio_uso": expediente.inmueble.cambio_uso,
                        "afecta_estructura": expediente.inmueble.afecta_estructura,
                        "afecta_fachada": expediente.familia == FamiliaEdificacion.C_REFORMA_AMPLIACION,
                        "catalogacion_patrimonial": expediente.inmueble.catalogacion_patrimonial,
                        "nivel_patrimonio": expediente.inmueble.nivel_patrimonio,
                    },
                )
                for f in orp_res.get("findings", []):
                    self._add_or_keep(
                        existing_resolved,
                        findings,
                        key_id=f["id"],
                        severity=sev_map.get(f["severity"], SeveridadHallazgo.ADVERTENCIA),
                        category="orpimo_patrimonio",
                        title=f["title"],
                        description=f["description"],
                        normative_ref=f.get("source_ref"),
                        sources=[f"RegulatoryLibrary:{f.get('source_ref', 'ORPIMO BCN')}"],
                    )

        # 9. Auditoría cruzada CAD/BIM (Fase 3): zonas térmicas vs superficie, límites CTE DB-HE1 y alcance edificio/unidad
        inm = expediente.inmueble
        if inm.zonas_termicas:
            cad_hab_sum = round(
                sum(z.superficie_util_m2 or 0.0 for z in inm.zonas_termicas if z.acondicionada), 2
            )
            if cad_hab_sum > 0 and inm.superficie_util_m2 and inm.superficie_util_m2 > 0:
                diff_ratio = abs(cad_hab_sum - inm.superficie_util_m2) / inm.superficie_util_m2
                if diff_ratio > 0.05:
                    self._add_or_keep(
                        existing_resolved,
                        findings,
                        key_id="AUD-CAD-BIM-SURF-DIFF",
                        severity=SeveridadHallazgo.ADVERTENCIA,
                        category="cad_bim_geometria",
                        title="Desviación entre suma de zonas térmicas CAD/BIM y superficie útil declarada",
                        description=(
                            f"La suma de espacios acondicionados del archivo CAD/BIM ({cad_hab_sum:.1f} m²) "
                            f"difiere en {diff_ratio * 100:.1f}% de la superficie útil del expediente "
                            f"({inm.superficie_util_m2:.1f} m²). Revisar exclusión de terrazas/zonas comunes."
                        ),
                        field_path="inmueble.superficie_util_m2",
                        sources=[f"cad_bim_zonas={cad_hab_sum} m²", f"superficie_util_m2={inm.superficie_util_m2} m²"],
                    )

        # 9b. Comprobación de transmitancias U extraídas de IFC/BC3 frente a límites CTE DB-HE1 (Obra nueva o reforma >25%)
        is_cte_enforced = expediente.familia == FamiliaEdificacion.B_OBRA_NUEVA or (
            expediente.familia == FamiliaEdificacion.C_REFORMA_AMPLIACION
            and (inm.porcentaje_envolvente_reformada or 0.0) > 25.0
        )
        if is_cte_enforced and inm.cerramientos:
            # Límites CTE DB-HE1 Tabla 3.1.1.a (Zona climática C2 por defecto / Barcelona)
            u_limits = {"fachada": 0.49, "cubierta": 0.40, "suelo": 0.65, "hueco": 2.10}
            u_breaches: list[str] = []
            for c in inm.cerramientos:
                if c.transmitancia_u_w_m2k is None:
                    continue
                lim = u_limits.get((c.tipo or "").lower())
                if lim is not None and c.transmitancia_u_w_m2k > lim:
                    u_breaches.append(
                        f"{c.nombre or c.tipo}: U={c.transmitancia_u_w_m2k:.2f} > U_lim={lim:.2f} W/m²K"
                    )
            if u_breaches:
                self._add_or_keep(
                    existing_resolved,
                    findings,
                    key_id="AUD-CTE-HE1-U-LIMIT",
                    severity=SeveridadHallazgo.CRITICO,
                    category="cte_db_he1",
                    title="Cerramientos CAD/BIM/BC3 superan el límite de transmitancia CTE DB-HE1",
                    description=(
                        "Los siguientes elementos superan los valores límite U_lim de CTE DB-HE1 (Tabla 3.1.1.a): "
                        + "; ".join(u_breaches)
                    ),
                    field_path="inmueble.cerramientos",
                    normative_ref="ES-CTE-DB-HE · HE1 Tabla 3.1.1.a",
                    sources=u_breaches,
                )

        # 9c. Coherencia alcance edificio completo vs unidad individual
        if (
            inm.objeto_registral == "unidad"
            and ((inm.numero_viviendas is not None and inm.numero_viviendas > 1) or len(inm.zonas_termicas) >= 10)
        ):
            self._add_or_keep(
                existing_resolved,
                findings,
                key_id="AUD-BUILDING-MULTIUNIT-SCOPE",
                severity=SeveridadHallazgo.ADVERTENCIA,
                category="alcance_registral",
                title="Archivo CAD/BIM corresponde a edificio multivivienda pero el expediente es de unidad individual",
                description=(
                    f"El archivo técnico detecta {inm.numero_viviendas or len(inm.zonas_termicas)} unidades/espacios, "
                    "pero el objeto registral está fijado en 'unidad'. Confirmar si se certifica el edificio completo "
                    "(HULC/CYPETHERM) o únicamente una vivienda individual."
                ),
                field_path="inmueble.objeto_registral",
                sources=[f"objeto_registral={inm.objeto_registral}", f"numero_viviendas={inm.numero_viviendas}"],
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
