"""5. Agente Técnico de Cálculo y Mejoras (TechnicalCalcAgent) integrado con motor CE3X v3.2."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal, Optional

from core.ce3x.cte_defaults import infer_climate_zone
from core.ce3x.engine import compile_ce3x_payload_core
from core.ce3x.manager import Ce3xEngineManager, get_default_ce3x_manager
from core.ce3x.schemas import CadastralDataModel, HvacSystemInput
from core.llm.gemini_client import GeminiClient
from core.llm.model_router import ModelRouter
from core.models.agent_io import TechnicalCalcOutput
from core.models.expediente import (
    Documento,
    EstadoValidacionDoc,
    Expediente,
    FamiliaEdificacion,
    TechnicalMeasure,
    TipoDocumento,
    TipologiaEdificatoria,
)
from core.swarm.base import BaseAgent
from core.tools.document_vault import DocumentVaultTool
from core.tools.regulatory_library import RegulatoryLibraryTool


class TechnicalCalcAgent(BaseAgent):
    name = "TechnicalCalcAgent"

    @staticmethod
    def _rating_from_pe(pe_kwh_m2: float) -> str:
        if pe_kwh_m2 <= 42.0:
            return "A"
        if pe_kwh_m2 <= 72.0:
            return "B"
        if pe_kwh_m2 <= 112.0:
            return "C"
        if pe_kwh_m2 <= 155.0:
            return "D"
        if pe_kwh_m2 <= 210.0:
            return "E"
        if pe_kwh_m2 <= 260.0:
            return "F"
        return "G"

    def __init__(
        self,
        llm_client: Optional[GeminiClient] = None,
        model_router: Optional[ModelRouter] = None,
        regulatory_tool: Optional[RegulatoryLibraryTool] = None,
        vault: Optional[DocumentVaultTool] = None,
        engine_manager: Optional[Ce3xEngineManager] = None,
    ) -> None:
        super().__init__(model_router=model_router or (llm_client.router if llm_client else None))
        self.llm = llm_client or GeminiClient(router=self.model_router)
        self.regulatory_tool = regulatory_tool
        self.vault = vault
        self.engine_manager = engine_manager

    @staticmethod
    def _infer_fuel_from_text(text: str) -> str:
        low = (text or "").lower()
        if "aeroterm" in low:
            return "aerotermia"
        if "gasoleo" in low or "gasóleo" in low or "diésel" in low or "diesel" in low:
            return "gasoleo_c"
        if "biomasa" in low or "pellet" in low:
            return "biomasa"
        if "glp" in low or "butano" in low or "propano" in low:
            return "glp"
        if "electr" in low or "termo" in low or "bomba" in low or "split" in low:
            return "electricidad"
        return "gas_natural"

    def _build_hvac_inputs(self, expediente: Expediente) -> list[HvacSystemInput]:
        inm = expediente.inmueble
        systems: list[HvacSystemInput] = []

        for eq in inm.equipos_termicos:
            systems.append(
                HvacSystemInput(
                    tipo_equipo=eq.tipo_equipo or "caldera_estandar",
                    servicio=eq.servicio or "calefaccion_acs",
                    combustible=self._infer_fuel_from_text(eq.combustible or eq.tipo_equipo),
                    potencia_nominal_kw=eq.potencia_nominal_kw,
                    rendimiento_nominal_pct=eq.rendimiento_nominal_pct,
                    cop_scop=eq.cop_scop,
                    marca=eq.marca,
                    modelo=eq.modelo,
                )
            )

        if not systems:
            heat_desc = inm.sistema_calefaccion or inm.sistema_climatizacion or ""
            acs_desc = inm.sistema_acs or ""
            cool_desc = inm.sistema_refrigeracion or ""
            if heat_desc:
                systems.append(
                    HvacSystemInput(
                        tipo_equipo="aerotermia" if "aeroterm" in heat_desc.lower() else (
                            "bomba_calor" if "bomba" in heat_desc.lower() else "caldera_estandar"
                        ),
                        servicio="calefaccion_acs" if not acs_desc else "calefaccion",
                        combustible=self._infer_fuel_from_text(heat_desc),
                    )
                )
            if acs_desc:
                systems.append(
                    HvacSystemInput(
                        tipo_equipo="termo_electrico" if "termo" in acs_desc.lower() else "caldera_estandar",
                        servicio="acs",
                        combustible=self._infer_fuel_from_text(acs_desc),
                    )
                )
            if cool_desc:
                systems.append(
                    HvacSystemInput(
                        tipo_equipo="split_inverter",
                        servicio="refrigeracion",
                        combustible="electricidad",
                    )
                )
        return systems

    def _persist_ce3x_artifact(
        self,
        expediente: Expediente,
        source_path: Optional[str],
        *,
        filename: str,
        doc_type: TipoDocumento,
        mime_type: str,
        summary: str,
        extracted_fields: dict[str, Any],
    ) -> Optional[str]:
        if self.vault is None or not source_path:
            return None
        path = Path(source_path)
        if not path.exists():
            return None
        raw_bytes = path.read_bytes()
        handle = self.vault.store_document(expediente.id, filename, raw_bytes)

        # Actualizar si ya existía el artefacto generado previamente para este expediente
        for existing in expediente.documentos:
            if existing.filename == filename:
                existing.file_path = str(handle.file_path)
                existing.size_bytes = handle.size_bytes
                existing.sha256 = handle.sha256
                existing.extracted_fields = extracted_fields
                existing.summary = summary
                existing.validation_status = EstadoValidacionDoc.VALIDO
                return existing.id

        doc = Documento(
            filename=filename,
            doc_type=doc_type,
            mime_type=mime_type,
            file_path=str(handle.file_path),
            size_bytes=handle.size_bytes,
            sha256=handle.sha256,
            validation_status=EstadoValidacionDoc.VALIDO,
            extracted_fields=extracted_fields,
            confidence=0.95,
            summary=summary,
        )
        expediente.documentos.append(doc)
        return doc.id

    def run(self, expediente: Expediente) -> TechnicalCalcOutput:
        inm = expediente.inmueble
        draft = expediente.borrador_tecnico
        is_obra_nueva = expediente.familia == FamiliaEdificacion.B_OBRA_NUEVA
        anio = inm.anio_construccion or (2025 if is_obra_nueva else 1975)
        surf = inm.superficie_util_m2 or 80.0
        zone = infer_climate_zone(inm.municipio or "", default=draft.climate_zone or "C2")
        draft.climate_zone = zone

        building_type: Literal["vivienda_bloque", "vivienda_unifamiliar", "edificio_viviendas", "terciario"] = "vivienda_bloque"
        software_engine: Literal["CE3X", "HULC", "CYPETHERM"] = "CE3X"
        is_whole_building = (
            inm.objeto_registral == "edificio"
            or (inm.numero_viviendas is not None and inm.numero_viviendas > 1)
            or expediente.tipologia_edificatoria == TipologiaEdificatoria.BLOQUE_VIVIENDAS_PLURIFAMILIAR
        )
        if expediente.familia in (
            FamiliaEdificacion.D_EDIFICIO_PUBLICO_250,
            FamiliaEdificacion.E_PUBLICA_CONCURRENCIA_500,
        ) or expediente.tipologia_edificatoria == TipologiaEdificatoria.EDIFICIO_OFICINAS_TERCIARIO or inm.potencia_iluminacion_w_m2 is not None:
            building_type = "terciario"
            if is_obra_nueva or (surf >= 500.0):
                software_engine = "CYPETHERM"
        elif is_whole_building:
            building_type = "edificio_viviendas"
            if is_obra_nueva or len(inm.zonas_termicas) > 1:
                software_engine = "HULC"
        elif expediente.tipologia_edificatoria == TipologiaEdificatoria.VIVIENDA_UNIFAMILIAR_NUEVA:
            building_type = "vivienda_unifamiliar"
            if is_obra_nueva and len(inm.zonas_termicas) > 1:
                software_engine = "HULC"

        cee_phase: Literal["existente", "proyecto", "edificio_terminado"] = (
            "proyecto"
            if expediente.familia == FamiliaEdificacion.B_OBRA_NUEVA and draft.cee_phase == "existente"
            else (draft.cee_phase if draft.cee_phase in ("existente", "proyecto", "edificio_terminado") else "existente")  # type: ignore[assignment]
        )

        rc = (inm.referencia_catastral or "0000000XX0000X0000XX").strip().upper()
        cadastral = CadastralDataModel(
            cadastral_reference=rc if 14 <= len(rc) <= 20 else "0000000XX0000X0000XX",
            municipio=inm.municipio or "Barcelona",
            provincia=(inm.municipio or "BARCELONA").upper(),
            ccaa=inm.ccaa or "ES-CT",
            direccion=inm.direccion or "",
            anio_construccion=anio,
            normativa_termica=inm.normativa_termica_aplicable or "Inferida por defecto CE3X",
            superficie_construida_m2=inm.superficie_construida_m2,
            uso_principal=inm.uso_principal or "Residencial",
            plantas_sobre_rasante=inm.plantas_sobre_rasante or 5,
            coordenadas_geo=inm.coordenadas_geo,
            climate_zone=zone,
            source_mode="expediente_state",
        )

        envelope_overrides: dict[str, Any] = {
            "orientacion_principal": inm.orientacion or "S",
            "posicion_en_bloque": inm.posicion_en_bloque or "intermedia",
            "altura_libre_m": inm.altura_libre_m or 2.50,
            "tipo_ventanas": inm.tipo_ventanas,
            "tipo_vidrio": inm.tipo_vidrio,
            "protecciones_solares": inm.protecciones_solares,
        }
        if inm.cerramientos:
            def _weighted_u(items: list[Any]) -> Optional[float]:
                vals = [(c.transmitancia_u_w_m2k, c.superficie_m2 or 1.0) for c in items if c.transmitancia_u_w_m2k is not None]
                if not vals:
                    return None
                tot_w = sum(w for _, w in vals)
                return round(sum(u * w for u, w in vals) / tot_w, 3) if tot_w > 0 else None

            fachadas = [c for c in inm.cerramientos if "fachada" in (c.tipo or "").lower()]
            cubiertas = [c for c in inm.cerramientos if "cubierta" in (c.tipo or "").lower()]
            suelos = [c for c in inm.cerramientos if "suelo" in (c.tipo or "").lower()]
            huecos = [c for c in inm.cerramientos if "hueco" in (c.tipo or "").lower()]

            if fachadas:
                fach_area = sum((c.superficie_m2 or 0.0) for c in fachadas)
                if fach_area > 0:
                    envelope_overrides["superficie_fachada_m2"] = round(fach_area, 2)
                huecos_sum = sum((c.superficie_huecos_m2 or 0.0) for c in fachadas)
                if huecos_sum > 0:
                    envelope_overrides["superficie_huecos_m2"] = round(huecos_sum, 2)
                if (u_f := _weighted_u(fachadas)) is not None:
                    envelope_overrides["u_fachada"] = u_f
                envelope_overrides["modo_definicion"] = "medido"
            if cubiertas and (u_c := _weighted_u(cubiertas)) is not None:
                envelope_overrides["u_cubierta"] = u_c
                envelope_overrides["modo_definicion"] = "medido"
            if suelos and (u_s := _weighted_u(suelos)) is not None:
                envelope_overrides["u_suelo"] = u_s
                envelope_overrides["modo_definicion"] = "medido"
            if huecos:
                if (u_h := _weighted_u(huecos)) is not None:
                    envelope_overrides["u_huecos"] = u_h
                    envelope_overrides["modo_definicion"] = "medido"
                g_vals = [c.factor_solar_g for c in huecos if c.factor_solar_g is not None]
                if g_vals:
                    envelope_overrides["factor_solar_huecos"] = round(sum(g_vals) / len(g_vals), 2)

        hvac_inputs = self._build_hvac_inputs(expediente)
        if not hvac_inputs and is_obra_nueva:
            hvac_inputs = [
                HvacSystemInput(
                    tipo_equipo="aerotermia",
                    servicio="climatizacion",
                    combustible="aerotermia",
                    cop_scop=3.8,
                ),
                HvacSystemInput(
                    tipo_equipo="aerotermia",
                    servicio="acs",
                    combustible="aerotermia",
                    cop_scop=3.4,
                ),
            ]

        payload, _ = compile_ce3x_payload_core(
            cadastral_data=cadastral,
            hvac_systems=hvac_inputs,
            useful_area=surf,
            building_type=building_type,
            cee_phase=cee_phase,
            software_engine=software_engine,
            envelope_overrides=envelope_overrides,
            zonas_termicas=[z.model_dump() for z in inm.zonas_termicas],
            cerramientos_detalle=[c.model_dump() for c in inm.cerramientos],
            numero_viviendas=inm.numero_viviendas,
            catalogacion_patrimonial=bool(inm.catalogacion_patrimonial),
            potencia_iluminacion_w_m2=inm.potencia_iluminacion_w_m2,
            caudal_ventilacion_m3_h=inm.caudal_ventilacion_m3_h,
            certificador={
                "name": draft.technician_name,
                "nif": draft.technician_nif,
                "qualification": draft.technician_qualification,
                "collegiate_no": draft.technician_collegiate_no,
                "college": draft.technician_college,
                "inspection_date": draft.inspection_date,
            },
        )

        engine_mode_env = os.getenv("CE3X_ENGINE_MODE", "auto")
        if engine_mode_env not in ("auto", "synthetic_cte", "wine_cli"):
            engine_mode_env = "auto"

        manager = self.engine_manager or get_default_ce3x_manager()
        ce3x_res = manager.calculate(
            payload,
            engine_mode=engine_mode_env,  # type: ignore[arg-type]
        )

        if software_engine == "HULC":
            draft.software_target = "HULC / CYPETHERM HE Plus (puente MITECO XML)"
        elif software_engine == "CYPETHERM":
            draft.software_target = "CYPETHERM HE Plus (puente MITECO XML)"
        else:
            draft.software_target = draft.software_target or "CE3X v3.2"
        draft.estimated_rating = ce3x_res.rating_primary_energy
        draft.primary_energy_kwh_m2 = ce3x_res.primary_energy_kwh_m2
        draft.co2_kg_m2 = ce3x_res.co2_kg_m2
        draft.heating_demand_kwh_m2 = ce3x_res.heating_demand_kwh_m2
        draft.cooling_demand_kwh_m2 = ce3x_res.cooling_demand_kwh_m2
        draft.validity_years = ce3x_res.validity_years
        draft.ce3x_engine_mode = ce3x_res.engine_mode
        draft.ce3x_xsd_valid = ce3x_res.xsd_valid

        # Enriquecer borrador con criterios técnicos oficiales (RD 390/2021, CTE DB-HE Zona C2, ICAEN)
        if self.regulatory_tool is not None:
            ee_cfg = self.regulatory_tool.check_thresholds(
                "eficiencia_energetica",
                {
                    "familia": expediente.familia.value,
                    "cee_phase": draft.cee_phase,
                    "software_target": draft.software_target,
                    "estimated_rating": ce3x_res.rating_primary_energy,
                    "primary_energy_kwh_m2": ce3x_res.primary_energy_kwh_m2,
                    "porcentaje_envolvente_reformada": inm.porcentaje_envolvente_reformada,
                },
            )
            draft.validity_years = int(ee_cfg.get("validity_years", draft.validity_years))
            draft.thermal_bridges_checklist = list(ee_cfg.get("thermal_bridges_items", []))
            draft.cte_db_he_limits = dict(ee_cfg.get("cte_db_he_c2_limits", {}))
        else:
            draft.thermal_bridges_checklist = [
                "Encuentro fachada–forjado y cubierta",
                "Pilares integrados en fachada y esquinas",
                "Contorno de huecos (jambas, dinteles, alféizares)",
                "Cajas de persiana",
            ]

        citations = [
            "ES-RD-390-2021 · Art. 4 (Programas reconocidos: CE3X v3.2 / HULC / CERMA / CYPETHERM)",
            "ES-RD-390-2021 · Art. 6.5 (Visita presencial <= 3 meses) y Art. 11 (Vigencia 10/5 años)",
            "ES-CTE-DB-HE · HE1 Tabla 3.1.1.a y Art. 3.1.2 (Zona climática y puentes térmicos)",
            "ES-CT-ICAEN-CRITERIOS · Art. 1, Art. 2 y Art. 4 (Registro XML-PDF PAdES y control ICAEN)",
        ]
        if draft.cee_phase in ("proyecto", "edificio_terminado"):
            citations.append("ES-RD-390-2021 · Art. 8 (Coordinación CEE de Proyecto Ex-Ante y Edificio Terminado Ex-Post)")
        if inm.catalogacion_patrimonial:
            citations.append("ES-CT-BCN-ORPIMO · Art. 22 (Restricción envolvente/fachada en inmueble catalogado)")
        draft.normative_citations = citations

        norm_str = f" · Normativa: {inm.normativa_termica_aplicable}" if inm.normativa_termica_aplicable else ""
        geom_extra = []
        if inm.altura_libre_m:
            geom_extra.append(f"Altura libre: {inm.altura_libre_m:.2f} m")
        if inm.orientacion:
            geom_extra.append(f"Orientación: {inm.orientacion}")
        if inm.posicion_en_bloque:
            geom_extra.append(f"Posición: {inm.posicion_en_bloque}")
        huecos_extra = []
        if inm.tipo_ventanas:
            huecos_extra.append(f"Ventanas: {inm.tipo_ventanas}")
        if inm.tipo_vidrio:
            huecos_extra.append(f"Vidrio: {inm.tipo_vidrio}")
        if inm.protecciones_solares:
            huecos_extra.append(f"Protecciones: {inm.protecciones_solares}")

        if inm.cerramientos:
            geom_extra.append(f"Cerramientos medidos: {len(inm.cerramientos)}")
        draft.envelope_summary = (
            f"Fase CEE: {draft.cee_phase} · Zona climática {draft.climate_zone} ({inm.municipio}). "
            f"Superficie útil: {surf:.1f} m². Año: {anio}{norm_str}. "
            + (f"{' · '.join(geom_extra)}. " if geom_extra else "")
            + f"Cerramientos: {inm.sistema_constructivo or f'Por defecto CE3X (U_fachada={payload.envelope.u_fachada:.2f} W/m²K)'}."
            + (f" Huecos: {', '.join(huecos_extra)}." if huecos_extra else "")
            + f" Puentes térmicos a modelar: {len(draft.thermal_bridges_checklist)} tipologías (CTE DB-HE1)."
        )

        eq_str = ""
        if inm.equipos_termicos:
            eq_labels = [
                " ".join(
                    p
                    for p in [
                        e.tipo_equipo,
                        e.marca,
                        e.modelo,
                        f"{e.potencia_nominal_kw} kW" if e.potencia_nominal_kw else None,
                        f"rend. {e.rendimiento_nominal_pct:.0f}%" if e.rendimiento_nominal_pct else None,
                        f"SCOP {e.cop_scop:.2f}" if e.cop_scop else None,
                    ]
                    if p
                )
                for e in inm.equipos_termicos
            ]
            eq_str = f" Equipos: {'; '.join(eq_labels)}."
        terciario_str = ""
        if inm.potencia_iluminacion_w_m2 is not None or inm.caudal_ventilacion_m3_h is not None:
            t_parts = []
            if inm.potencia_iluminacion_w_m2 is not None:
                t_parts.append(f"Iluminación: {inm.potencia_iluminacion_w_m2:.1f} W/m²")
            if inm.caudal_ventilacion_m3_h is not None:
                t_parts.append(f"Ventilación: {inm.caudal_ventilacion_m3_h:.0f} m³/h")
            terciario_str = f" Terciario ({', '.join(t_parts)})."
        draft.installations_summary = (
            f"Calefacción: {inm.sistema_calefaccion or inm.sistema_climatizacion or 'Por confirmar en visita'}. "
            f"ACS: {inm.sistema_acs or 'Por confirmar en visita'}. "
            f"Refrigeración: {inm.sistema_refrigeracion or 'Por confirmar'}."
            f"{eq_str}{terciario_str}"
        )

        draft.recommended_measures = [
            TechnicalMeasure(
                title=m.nombre,
                category=m.categoria,
                estimated_saving_pct=m.ahorro_energia_primaria_pct,
                estimated_cost_eur=m.coste_estimado_eur,
                payback_years=m.plazo_amortizacion_anos,
                priority=m.prioridad,
                justification=m.descripcion,
                normative_ref=m.normative_ref,
                target_rating=m.nueva_calificacion,
                new_primary_energy_kwh_m2=m.nueva_energia_primaria_kwh_m2,
            )
            for m in ce3x_res.measures
        ]

        draft.fiscal_incentives = [
            f"IBI (Art. 74 TRLRHL / Ordenanzas Fiscales de {inm.municipio}): posibles bonificaciones de hasta el 50 % por alcanzar calificación A/B o instalar aprovechamiento solar.",
            f"ICIO (Art. 103 TRLRHL / {inm.municipio}): posibles bonificaciones del 50 % al 95 % en obras de rehabilitación energética y renovables certificadas.",
        ]
        draft.usage_recommendations = [
            "Mantener la temperatura de consigna entre 19–21 °C en calefacción (invierno) y 25–26 °C en refrigeración (verano).",
            "Ventilar la vivienda de forma cruzada durante 5–10 minutos diarios a primera hora para renovar el aire sin enfriar cerramientos.",
            "Aprovechar protecciones solares (persianas y toldos) en verano en las horas de máxima insolación y la radiación solar en invierno.",
            "Realizar mantenimiento preventivo anual de caldera/aerotermia y limpieza de filtros del aire acondicionado split.",
            "Ajustar la potencia contratada y aprovechar franjas horarias valle en consumos eléctricos diferibles.",
        ]
        draft.ready_for_simulation = bool(
            inm.direccion and inm.superficie_util_m2 and inm.referencia_catastral
        )

        # Persistir .cex y .xml oficial MITECO en el vault si el expediente está listo para simulación
        if self.vault is not None and draft.ready_for_simulation:
            draft.ce3x_project_doc_id = self._persist_ce3x_artifact(
                expediente,
                ce3x_res.cex_file_path,
                filename=f"ce3x_proyecto_{cadastral.cadastral_reference}.cex",
                doc_type=TipoDocumento.OTRO,
                mime_type="text/plain",
                summary=f"Proyecto CE3X v3.2 generado automáticamente ({ce3x_res.engine_mode}).",
                extracted_fields={
                    "procedure": ce3x_res.procedure_version,
                    "engine_mode": ce3x_res.engine_mode,
                    "climate_zone": ce3x_res.climate_zone,
                },
            )
            draft.ce3x_xml_doc_id = self._persist_ce3x_artifact(
                expediente,
                ce3x_res.xml_file_path,
                filename=f"ce3x_oficial_{cadastral.cadastral_reference}.xml",
                doc_type=TipoDocumento.XML_CEE,
                mime_type="application/xml",
                summary=(
                    f"XML oficial MITECO generado por CE3X v3.2 ({ce3x_res.engine_mode}): "
                    f"letra {ce3x_res.rating_primary_energy}, {ce3x_res.primary_energy_kwh_m2:.1f} kWh/m²·año, "
                    f"{ce3x_res.co2_kg_m2:.1f} kg CO₂/m²·año."
                ),
                extracted_fields={
                    "referencia_catastral": cadastral.cadastral_reference,
                    "xml_software": ce3x_res.procedure_version,
                    "xml_climate_zone": ce3x_res.climate_zone,
                    "xml_rating": ce3x_res.rating_primary_energy,
                    "xml_primary_energy_kwh_m2": ce3x_res.primary_energy_kwh_m2,
                    "xml_co2_kg_m2": ce3x_res.co2_kg_m2,
                    "xml_heating_demand_kwh_m2": ce3x_res.heating_demand_kwh_m2,
                    "xml_cooling_demand_kwh_m2": ce3x_res.cooling_demand_kwh_m2,
                    "xml_measures_count": len(ce3x_res.measures),
                },
            )

        summary = (
            f"Borrador técnico calculado con CE3X v3.2 ({ce3x_res.engine_mode}, Zona {draft.climate_zone}): "
            f"calificación {ce3x_res.rating_primary_energy} ({ce3x_res.primary_energy_kwh_m2:.1f} kWh/m²·año, "
            f"{ce3x_res.co2_kg_m2:.1f} kg CO₂/m²·año) con {len(draft.recommended_measures)} paquetes de mejora."
        )
        self.record_trace(
            expediente,
            action="prepare_technical_draft",
            summary=summary,
            details={
                "software": draft.software_target,
                "ce3x_engine_mode": ce3x_res.engine_mode,
                "estimated_rating": ce3x_res.rating_primary_energy,
                "primary_energy_kwh_m2": ce3x_res.primary_energy_kwh_m2,
                "co2_kg_m2": ce3x_res.co2_kg_m2,
                "measures_count": len(draft.recommended_measures),
                "xsd_valid": ce3x_res.xsd_valid,
                "ready_for_simulation": draft.ready_for_simulation,
            },
        )
        return TechnicalCalcOutput(borrador_tecnico=draft, summary=summary)
