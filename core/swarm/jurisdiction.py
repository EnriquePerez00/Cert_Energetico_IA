"""2. Agente Normativo y Geográfico (JurisdictionPolicyAgent)."""

from __future__ import annotations

import re
from typing import Optional

from core.llm.gemini_client import GeminiClient
from core.llm.model_router import ModelRouter
from core.models.agent_io import JurisdictionPolicyOutput
from core.models.expediente import Expediente, FamiliaEdificacion
from core.policy.loader import PolicyPackLoader
from core.swarm.base import BaseAgent


class JurisdictionPolicyAgent(BaseAgent):
    name = "JurisdictionPolicyAgent"

    def __init__(
        self,
        policy_loader: Optional[PolicyPackLoader] = None,
        llm_client: Optional[GeminiClient] = None,
        model_router: Optional[ModelRouter] = None,
    ) -> None:
        super().__init__(model_router=model_router or (llm_client.router if llm_client else None))
        self.loader = policy_loader or PolicyPackLoader()
        self.llm = llm_client or GeminiClient(router=self.model_router)

    def _detect_jurisdiction(self, text: str, expediente: Expediente) -> tuple[str, str]:
        lower = text.lower()
        ccaa = expediente.inmueble.ccaa or "ES-CT"
        municipio = expediente.inmueble.municipio or "Barcelona"

        if "madrid" in lower:
            ccaa, municipio = "ES-MD", "Madrid"
        elif "valencia" in lower:
            ccaa, municipio = "ES-VC", "Valencia"
        elif "sevilla" in lower:
            ccaa, municipio = "ES-AN", "Sevilla"
        elif any(k in lower for k in ("girona", "gerona")):
            ccaa, municipio = "ES-CT", "Girona"
        elif "tarragona" in lower:
            ccaa, municipio = "ES-CT", "Tarragona"
        elif "lleida" in lower or "lérida" in lower:
            ccaa, municipio = "ES-CT", "Lleida"
        elif any(k in lower for k in ("barcelona", "eixample", "gràcia", "gracia", "sarrià", "poblenou", "sants", "ciutat vella")):
            ccaa, municipio = "ES-CT", "Barcelona"
        elif any(k in lower for k in ("cataluña", "catalunya", "icaen")):
            ccaa = "ES-CT"

        return ccaa, municipio

    def _detect_family_and_trigger(
        self, text: str, expediente: Expediente
    ) -> tuple[FamiliaEdificacion, Optional[str]]:
        lower = text.lower()
        fam = expediente.familia
        trigger = expediente.disparador

        # Prioridad a disparadores específicos
        if any(k in lower for k in ("ite", "inspección técnica", "inspeccion tecnica", "iee", "certificado de aptitud")):
            fam = FamiliaEdificacion.F_EDIFICIO_ITE
            trigger = "ITE / inspección técnica de edificio"
            expediente.inmueble.sujeto_ite = True
            expediente.inmueble.objeto_registral = "edificio"
        elif any(k in lower for k in ("obra nueva", "nueva construcción", "nueva construccion", "promoción nueva", "edificio nuevo")):
            fam = FamiliaEdificacion.B_OBRA_NUEVA
            trigger = "Obra nueva"
            expediente.inmueble.vinculado_licencia_obras = True
            expediente.inmueble.objeto_registral = "edificio"
        elif any(k in lower for k in ("reforma mayor", "reforma integral", "ampliación", "ampliacion", "rehabilitación energética", "rehabilitacion")):
            fam = FamiliaEdificacion.C_REFORMA_AMPLIACION
            trigger = "Reforma / ampliación mayor"
            expediente.inmueble.vinculado_licencia_obras = True
            expediente.inmueble.objeto_registral = "ampliacion"
        elif any(
            k in lower
            for k in (
                "edificio público",
                "edificio publico",
                "administración pública",
                "ayuntamiento",
                "escuela pública",
                "biblioteca municipal",
                "centro cívico",
                "centro civico",
                "uso público",
            )
        ):
            fam = FamiliaEdificacion.D_EDIFICIO_PUBLICO_250
            trigger = "Edificio público >250 m²"
            expediente.inmueble.objeto_registral = "edificio"
        elif any(
            k in lower
            for k in (
                "pública concurrencia",
                "publica concurrencia",
                "local comercial",
                "hotel",
                "restaurante",
                "centro comercial",
                "gimnasio",
                "clínica privada",
                "supermercado",
                "oficina abierta",
            )
        ):
            # Si es >500 m² o menciona explícitamente pública concurrencia
            surf = expediente.inmueble.superficie_util_m2 or 0
            if "concurrencia" in lower or surf >= 500 or re.search(r"\b([5-9]\d{2}|\d{4,})\s*m", lower):
                fam = FamiliaEdificacion.E_PUBLICA_CONCURRENCIA_500
                trigger = "Edificio/local privado de pública concurrencia >500 m²"
                expediente.inmueble.objeto_registral = "unidad"
            elif fam == FamiliaEdificacion.NO_CLASIFICADA:
                fam = FamiliaEdificacion.E_PUBLICA_CONCURRENCIA_500
                trigger = "Local / terciario privada concurrencia"
        elif any(k in lower for k in ("alquiler", "alquilar", "arrendar", "arrendamiento", "venta", "vender", "compraventa", "piso", "vivienda", "ático", "atico", "casa")):
            if fam == FamiliaEdificacion.NO_CLASIFICADA:
                fam = FamiliaEdificacion.A_VIVIENDA_EXISTENTE
            if "alquil" in lower or "arrend" in lower:
                trigger = "Alquiler de vivienda existente"
            elif "vent" in lower or "compraventa" in lower:
                trigger = "Compraventa de vivienda existente"
            elif not trigger:
                trigger = "Venta / alquiler de vivienda existente"

        # Detección de flags municipales de Barcelona
        if any(k in lower for k in ("catalogado", "patrimonio", "fachada protegida", "bien cultural", "modernista")):
            expediente.inmueble.catalogacion_patrimonial = True
        if any(k in lower for k in ("licencia de obras", "comunicado de obras", "comunicación previa", "permiso de obras")):
            expediente.inmueble.vinculado_licencia_obras = True

        return fam, trigger

    def run(self, expediente: Expediente, user_message: str = "") -> JurisdictionPolicyOutput:
        ccaa, municipio = self._detect_jurisdiction(user_message, expediente)
        expediente.inmueble.ccaa = ccaa
        expediente.inmueble.municipio = municipio

        fam, trigger = self._detect_family_and_trigger(user_message, expediente)
        llm_called = False
        # Solo invocamos flash-lite si las reglas deterministas ($0) no lograron clasificar la familia
        if fam == FamiliaEdificacion.NO_CLASIFICADA and user_message.strip() and self.llm.enabled:
            profile = self.get_model_profile()
            letter = self.llm.generate_text(
                system_prompt=(
                    "Clasifica la solicitud de Certificado Energético en España en UNA sola letra (A, B, C, D, E o F): "
                    "A=vivienda venta/alquiler, B=obra nueva, C=reforma/ampliación mayor, "
                    "D=edificio público >250m2, E=privado pública concurrencia >500m2, F=edificio ITE. "
                    "Responde SOLO la letra o UNCLASSIFIED."
                ),
                user_prompt=user_message,
                model=profile.model_id,
                max_output_tokens=10,
            )
            llm_called = True
            if letter and letter.strip().upper() in {"A", "B", "C", "D", "E", "F"}:
                fam = FamiliaEdificacion(letter.strip().upper())

        expediente.familia = fam
        if trigger:
            expediente.disparador = trigger

        bundle = self.loader.resolve(
            ccaa=ccaa,
            municipio=municipio,
            familia=fam,
            anio_construccion=expediente.inmueble.anio_construccion,
            catalogacion_patrimonial=expediente.inmueble.catalogacion_patrimonial,
            vinculado_licencia_obras=expediente.inmueble.vinculado_licencia_obras,
            sujeto_ite=expediente.inmueble.sujeto_ite,
        )

        expediente.reglas_activas = bundle.rules
        expediente.alertas_municipales = bundle.municipal_alerts
        expediente.borrador_tecnico.climate_zone = bundle.climate_zone
        expediente.borrador_tecnico.software_target = bundle.software_recommended
        expediente.paquete_registro.connector_id = bundle.connector_id
        expediente.paquete_registro.portal_name = bundle.portal_name
        expediente.paquete_registro.fee_amount_eur = bundle.fee_amount_eur
        expediente.paquete_registro.fee_description = bundle.fee_description

        summary = (
            f"Clasificado en {expediente.familia_label} ({bundle.ccaa} / {bundle.municipio}). "
            f"{len(bundle.rules)} reglas activas, tasa orientativa {bundle.fee_amount_eur:.2f} €."
        )
        self.record_trace(
            expediente,
            action="resolve_policy",
            summary=summary,
            details={
                "familia": fam.value,
                "ccaa": bundle.ccaa,
                "municipio": bundle.municipio,
                "connector_id": bundle.connector_id,
                "rules_count": len(bundle.rules),
            },
            llm_called=llm_called,
        )

        return JurisdictionPolicyOutput(
            familia_detectada=fam,
            disparador_detectado=trigger,
            ccaa=bundle.ccaa,
            municipio=bundle.municipio,
            obligatorio=True,
            plazo_referencia=bundle.plazo_referencia,
            tasa_estimada_eur=bundle.fee_amount_eur,
            tasa_descripcion=bundle.fee_description,
            reglas_aplicables=bundle.rules,
            alertas_municipales=bundle.municipal_alerts,
            checklist_documental=bundle.checklist,
            summary=summary,
        )
