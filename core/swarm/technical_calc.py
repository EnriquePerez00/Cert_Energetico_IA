"""5. Agente Técnico de Cálculo y Mejoras (TechnicalCalcAgent)."""

from __future__ import annotations

from typing import Optional

from core.llm.gemini_client import GeminiClient
from core.llm.model_router import ModelRouter
from core.models.agent_io import TechnicalCalcOutput
from core.models.expediente import (
    Expediente,
    FamiliaEdificacion,
    TechnicalMeasure,
)
from core.swarm.base import BaseAgent


class TechnicalCalcAgent(BaseAgent):
    name = "TechnicalCalcAgent"

    def __init__(
        self,
        llm_client: Optional[GeminiClient] = None,
        model_router: Optional[ModelRouter] = None,
    ) -> None:
        super().__init__(model_router=model_router or (llm_client.router if llm_client else None))
        self.llm = llm_client or GeminiClient(router=self.model_router)

    def run(self, expediente: Expediente) -> TechnicalCalcOutput:
        inm = expediente.inmueble
        draft = expediente.borrador_tecnico
        anio = inm.anio_construccion or 1975
        surf = inm.superficie_util_m2 or 80.0

        # Estimación preliminar de demanda/calificación según año, familia y climatización
        if expediente.familia == FamiliaEdificacion.B_OBRA_NUEVA:
            rating, pe, co2 = "A", 38.0, 7.5
        elif anio >= 2015:
            rating, pe, co2 = "B", 65.0, 13.0
        elif anio >= 2007:
            rating, pe, co2 = "C", 102.0, 21.0
        elif anio >= 1981:
            rating, pe, co2 = "E", 168.0, 35.0
        else:
            rating, pe, co2 = "F", 225.0, 48.0

        if inm.sistema_climatizacion and "aerotermia" in inm.sistema_climatizacion.lower():
            if rating in ("F", "E"):
                rating, pe, co2 = "D", 132.0, 26.0

        draft.estimated_rating = rating
        draft.primary_energy_kwh_m2 = pe
        draft.co2_kg_m2 = co2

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

        draft.envelope_summary = (
            f"Zona climática {draft.climate_zone} ({inm.municipio}). "
            f"Superficie útil: {surf:.1f} m². Año: {anio}{norm_str}. "
            + (f"{' · '.join(geom_extra)}. " if geom_extra else "")
            + f"Cerramientos: {inm.sistema_constructivo or 'Por verificar en inspección presencial'}."
            + (f" Huecos: {', '.join(huecos_extra)}." if huecos_extra else "")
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
                    ]
                    if p
                )
                for e in inm.equipos_termicos
            ]
            eq_str = f" Equipos: {'; '.join(eq_labels)}."
        draft.installations_summary = (
            f"Calefacción: {inm.sistema_calefaccion or inm.sistema_climatizacion or 'Por confirmar en visita'}. "
            f"ACS: {inm.sistema_acs or 'Por confirmar en visita'}. "
            f"Refrigeración: {inm.sistema_refrigeracion or 'Por confirmar'}."
            f"{eq_str}"
        )

        measures: list[TechnicalMeasure] = []
        if inm.catalogacion_patrimonial:
            measures.append(
                TechnicalMeasure(
                    title="Aislamiento térmico por el interior (trasdosado) respetando fachada catalogada",
                    category="envolvente",
                    estimated_saving_pct=18.0,
                    estimated_cost_eur=round(surf * 55.0, 0),
                    payback_years=7.5,
                    priority="alta",
                    justification="Inmueble con catalogación patrimonial en Barcelona: se evita SATE exterior para preservar la fachada.",
                )
            )
        elif anio < 2007:
            measures.append(
                TechnicalMeasure(
                    title="Mejora de envolvente térmica (aislamiento en cámara/SATE) y carpinterías con RPT",
                    category="envolvente",
                    estimated_saving_pct=24.0,
                    estimated_cost_eur=round(surf * 85.0, 0),
                    payback_years=8.5,
                    priority="alta",
                    justification=f"Edificio de {anio} (previo a CTE 2006) con alta transmitancia térmica en zona {draft.climate_zone}.",
                )
            )

        measures.append(
            TechnicalMeasure(
                title="Sustitución de generación térmica por bomba de calor / aerotermia de alta eficiencia",
                category="instalaciones",
                estimated_saving_pct=28.0,
                estimated_cost_eur=6500.0 if expediente.familia == FamiliaEdificacion.A_VIVIENDA_EXISTENTE else 18500.0,
                payback_years=6.0 if expediente.familia == FamiliaEdificacion.A_VIVIENDA_EXISTENTE else 5.5,
                priority="alta",
                justification="Reduce drásticamente emisiones de CO₂ y consumo de energía primaria no renovable.",
            )
        )

        if expediente.familia in (
            FamiliaEdificacion.D_EDIFICIO_PUBLICO_250,
            FamiliaEdificacion.E_PUBLICA_CONCURRENCIA_500,
            FamiliaEdificacion.F_EDIFICIO_ITE,
            FamiliaEdificacion.B_OBRA_NUEVA,
        ):
            measures.append(
                TechnicalMeasure(
                    title="Iluminación LED con control de presencia/luz natural y fotovoltaica en cubierta",
                    category="renovables_iluminacion",
                    estimated_saving_pct=20.0,
                    estimated_cost_eur=12000.0,
                    payback_years=4.5,
                    priority="media",
                    justification="Alto potencial de autoconsumo en zona climática C2 (Barcelona) y reducción de demanda terciaria/comunitaria.",
                )
            )

        draft.recommended_measures = measures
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

        summary = (
            f"Borrador técnico preparado para {draft.software_target} (Zona {draft.climate_zone}): "
            f"estimación preliminar letra {rating} ({pe:.0f} kWh/m²·año) con {len(measures)} medidas de mejora."
        )
        self.record_trace(
            expediente,
            action="prepare_technical_draft",
            summary=summary,
            details={
                "software": draft.software_target,
                "estimated_rating": rating,
                "measures_count": len(measures),
                "ready_for_simulation": draft.ready_for_simulation,
            },
        )
        return TechnicalCalcOutput(borrador_tecnico=draft, summary=summary)
