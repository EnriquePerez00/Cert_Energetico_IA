"""2. Agente Normativo y Geográfico (JurisdictionPolicyAgent)."""

from __future__ import annotations

import re
from typing import Optional

from core.llm.gemini_client import GeminiClient
from core.llm.model_router import ModelRouter
from core.models.agent_io import JurisdictionPolicyOutput
from core.models.expediente import (
    EstadoExpediente,
    EstadoFase,
    Expediente,
    FamiliaEdificacion,
    TipologiaEdificatoria,
    utc_now_iso,
)
from core.policy.loader import PolicyPackLoader
from core.storage.knowledge_graph import KnowledgeGraphStore
from core.swarm.base import BaseAgent
from core.tools.regulatory_library import RegulatoryLibraryTool


class JurisdictionPolicyAgent(BaseAgent):
    name = "JurisdictionPolicyAgent"

    def __init__(
        self,
        policy_loader: Optional[PolicyPackLoader] = None,
        llm_client: Optional[GeminiClient] = None,
        model_router: Optional[ModelRouter] = None,
        kg_store: Optional[KnowledgeGraphStore] = None,
        regulatory_tool: Optional[RegulatoryLibraryTool] = None,
    ) -> None:
        super().__init__(model_router=model_router or (llm_client.router if llm_client else None))
        self.loader = policy_loader or PolicyPackLoader()
        self.llm = llm_client or GeminiClient(router=self.model_router)
        self.kg = kg_store
        self.regulatory_tool = regulatory_tool

    def _detect_jurisdiction(self, text: str, expediente: Expediente) -> tuple[str, str]:
        lower = text.lower()
        ccaa = expediente.inmueble.ccaa or "ES-CT"
        municipio = expediente.inmueble.municipio or "Barcelona"

        # Mapeo de las 17 CC.AA. y 2 Ciudades Autónomas (ciudades principales + nombre comunidad)
        jurisdiction_patterns: list[tuple[tuple[str, ...], str, str]] = [
            (("barcelona", "eixample", "gràcia", "gracia", "sarrià", "poblenou", "sants", "ciutat vella"), "ES-CT", "Barcelona"),
            (("girona", "gerona"), "ES-CT", "Girona"),
            (("tarragona",), "ES-CT", "Tarragona"),
            (("lleida", "lérida"), "ES-CT", "Lleida"),
            (("madrid", "comunidad de madrid"), "ES-MD", "Madrid"),
            (("valencia", "valència", "comunitat valenciana", "ivace"), "ES-VC", "Valencia"),
            (("alicante", "alacant"), "ES-VC", "Alicante"),
            (("castellón", "castellon", "castelló"), "ES-VC", "Castellón"),
            (("sevilla", "andalucía", "andalucia"), "ES-AN", "Sevilla"),
            (("málaga", "malaga"), "ES-AN", "Málaga"),
            (("granada",), "ES-AN", "Granada"),
            (("córdoba", "cordoba"), "ES-AN", "Córdoba"),
            (("cádiz", "cadiz"), "ES-AN", "Cádiz"),
            (("zaragoza", "aragón", "aragon"), "ES-AR", "Zaragoza"),
            (("huesca",), "ES-AR", "Huesca"),
            (("teruel",), "ES-AR", "Teruel"),
            (("oviedo", "asturias"), "ES-AS", "Oviedo"),
            (("gijón", "gijon"), "ES-AS", "Gijón"),
            (("palma", "mallorca", "baleares", "balears", "ibiza", "menorca", "caib"), "ES-IB", "Palma"),
            (("las palmas", "gran canaria", "canarias"), "ES-CN", "Las Palmas"),
            (("tenerife", "santa cruz de tenerife"), "ES-CN", "Santa Cruz de Tenerife"),
            (("santander", "cantabria"), "ES-CB", "Santander"),
            (("valladolid", "castilla y león", "castilla y leon", "jcyl"), "ES-CL", "Valladolid"),
            (("burgos",), "ES-CL", "Burgos"),
            (("salamanca",), "ES-CL", "Salamanca"),
            (("león",), "ES-CL", "León"),
            (("toledo", "castilla-la mancha", "castilla la mancha", "jccm"), "ES-CM", "Toledo"),
            (("albacete",), "ES-CM", "Albacete"),
            (("mérida", "merida", "extremadura", "juntaex"), "ES-EX", "Mérida"),
            (("badajoz",), "ES-EX", "Badajoz"),
            (("cáceres", "caceres"), "ES-EX", "Cáceres"),
            (("a coruña", "la coruña", "coruña", "galicia", "inega"), "ES-GA", "A Coruña"),
            (("vigo",), "ES-GA", "Vigo"),
            (("santiago de compostela",), "ES-GA", "Santiago de Compostela"),
            (("murcia", "región de murcia", "carm"), "ES-MC", "Murcia"),
            (("cartagena",), "ES-MC", "Cartagena"),
            (("pamplona", "navarra"), "ES-NC", "Pamplona"),
            (("bilbao", "país vasco", "pais vasco", "euskadi", "vizcaya", "bizkaia"), "ES-PV", "Bilbao"),
            (("san sebastián", "san sebastian", "donostia", "guipúzcoa"), "ES-PV", "San Sebastián"),
            (("vitoria", "gasteiz", "álava"), "ES-PV", "Vitoria"),
            (("logroño", "logrono", "la rioja"), "ES-RI", "Logroño"),
            (("ceuta",), "ES-CE", "Ceuta"),
            (("melilla",), "ES-ML", "Melilla"),
        ]
        for keywords, code, city in jurisdiction_patterns:
            if any(re.search(rf"\b{re.escape(k)}\b", lower) for k in keywords):
                return code, city

        if any(k in lower for k in ("cataluña", "catalunya", "icaen")):
            ccaa = "ES-CT"

        return ccaa, municipio

    def _detect_exemption_art3_2(
        self, text: str, expediente: Expediente
    ) -> Optional[tuple[str, str, bool]]:
        """Evalúa exclusiones del Art. 3.2 del RD 390/2021.

        Devuelve `(codigo_exencion, motivo_detallado, requiere_declaracion_responsable)` o `None`.
        """
        lower = text.lower()
        inm = expediente.inmueble

        # 1. Compra para demolición o reforma integral / desmantelamiento
        if inm.compra_para_demolicion_o_reforma_integral or any(
            k in lower
            for k in (
                "para demolición",
                "para demolicion",
                "para demoler",
                "para derribo",
                "compra para reforma integral",
                "desmantelamiento",
            )
        ):
            inm.compra_para_demolicion_o_reforma_integral = True
            return (
                "ART3_2_DEMOLICION_REFORMA_INTEGRAL",
                "Exento por Art. 3.2.e del RD 390/2021: inmueble adquirido con el fin expreso de demolición o reforma integral. Requiere formalización mediante declaración responsable del comprador ante el órgano competente.",
                True,
            )

        # 2. Construcción provisional con plazo <= 2 años
        if (inm.uso_provisional_anios is not None and inm.uso_provisional_anios <= 2.0) or any(
            k in lower
            for k in (
                "construcción provisional",
                "construccion provisional",
                "caseta de obra",
                "uso provisional",
                "plazo igual o inferior a 2 años",
                "menos de 2 años",
            )
        ):
            if inm.uso_provisional_anios is None:
                inm.uso_provisional_anios = 2.0
            return (
                "ART3_2_PROVISIONAL_2_ANIOS",
                "Exento por Art. 3.2.b del RD 390/2021: construcción provisional con plazo previsto de utilización igual o inferior a 2 años.",
                False,
            )

        # 3. Edificios industriales, de la defensa y agrícolas de baja demanda energética sin zona residencial
        has_residential_zone = (
            ("vivienda" in lower and "sin vivienda" not in lower)
            or (
                "residencial" in lower
                and "sin zona residencial" not in lower
                and "no residencial" not in lower
                and "sin uso residencial" not in lower
            )
        )
        if inm.es_industrial_defensa_agricola_baja_demanda or (
            any(
                k in lower
                for k in (
                    "nave industrial",
                    "taller industrial",
                    "almacén agrícola",
                    "almacen agricola",
                    "nave agrícola",
                    "nave agricola",
                    "edificio de la defensa",
                    "uso agrícola no residencial",
                )
            )
            and not has_residential_zone
        ):
            inm.es_industrial_defensa_agricola_baja_demanda = True
            return (
                "ART3_2_INDUSTRIAL_DEFENSA_AGRICOLA",
                "Exento por Art. 3.2.c del RD 390/2021: edificio industrial, de la defensa o agrícola destinado a talleres, almacenes o procesos de baja demanda energética sin zona residencial permanente.",
                False,
            )

        # 4. Edificio protegido oficialmente (BIC) cuando altere inaceptablemente su carácter o aspecto
        if inm.bic_alteracion_inaceptable or (
            any(k in lower for k in ("bien de interés cultural", "bien de interes cultural", "bic", "patrimonio protegido"))
            and any(k in lower for k in ("alteración inaceptable", "alteracion inaceptable", "exento por patrimonio", "exención bic", "exencion bic"))
        ):
            inm.bic_alteracion_inaceptable = True
            return (
                "ART3_2_BIC_PATRIMONIO_INACEPTABLE",
                "Exento por Art. 3.2.a del RD 390/2021: edificio protegido oficialmente (BIC/patrimonio) en el que el cumplimiento de exigencias alteraría de manera inaceptable su carácter o aspecto.",
                False,
            )

        # 5. Edificio físicamente aislado con superficie útil total < 50 m²
        # OJO: NO aplica a un piso < 50 m² dentro de un bloque plurifamiliar.
        is_flat_in_block = (
            inm.posicion_en_bloque in ("planta_intermedia", "bajo", "atico")
            or any(k in lower for k in ("piso", "apartamento", "en bloque", "plurifamiliar", "ático", "atico"))
        )
        is_isolated = inm.edificio_aislado or any(
            k in lower
            for k in (
                "edificio aislado",
                "construcción aislada",
                "construccion aislada",
                "casa aislada",
                "caseta aislada",
                "cabaña aislada",
                "cabana aislada",
            )
        )
        if is_isolated and not is_flat_in_block:
            inm.edificio_aislado = True
            surf = inm.superficie_util_m2
            if surf is None:
                m_surf = re.search(r"\b(\d{1,3}(?:[.,]\d{1,2})?)\s*(?:m2|m²)\b", lower)
                if m_surf:
                    surf = float(m_surf.group(1).replace(",", "."))
            if surf is not None and surf < 50.0:
                return (
                    "ART3_2_AISLADO_MENOR_50M2",
                    f"Exento por Art. 3.2.d del RD 390/2021: edificio físicamente aislado con superficie útil total ({surf:.1f} m²) inferior a 50 m².",
                    False,
                )

        return None

    def _detect_renewal_or_update(self, text: str, expediente: Expediente) -> None:
        lower = text.lower()
        if any(
            k in lower
            for k in (
                "actualizar certificado",
                "actualización del certificado",
                "actualizacion del certificado",
                "actualizar el cee",
                "renovar certificado",
                "renovación del certificado",
                "renovacion del certificado",
                "renovar el cee",
                "certificado caducado",
                "cee caducado",
                "sustituir certificado",
            )
        ):
            expediente.inmueble.tipo_tramite_cee = "actualizacion_renovacion"
            m_prev = re.search(r"\b(?:ICAEN|CEE|REG)[-_]?[A-Z0-9-]{4,24}\b", text)
            if m_prev and not expediente.inmueble.codigo_registro_previo:
                expediente.inmueble.codigo_registro_previo = m_prev.group(0)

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
        elif any(k in lower for k in ("reforma mayor", "reforma integral", "ampliación", "ampliacion", "rehabilitación energética", "rehabilitacion", "renovación total de instalaciones", "renovacion total de instalaciones")):
            fam = FamiliaEdificacion.C_REFORMA_AMPLIACION
            trigger = "Reforma / ampliación mayor"
            expediente.inmueble.vinculado_licencia_obras = True
            expediente.inmueble.objeto_registral = "ampliacion"
            if "renovación total" in lower or "renovacion total" in lower:
                expediente.inmueble.renueva_instalaciones_termicas_total = True
        elif (
            expediente.inmueble.renueva_instalaciones_termicas_total
            or (expediente.inmueble.porcentaje_envolvente_reformada or 0) > 25.0
            or (
                (expediente.inmueble.porcentaje_ampliacion_superficie_volumen or 0) > 10.0
                and (expediente.inmueble.superficie_util_ampliada_m2 or 0) > 50.0
            )
        ):
            fam = FamiliaEdificacion.C_REFORMA_AMPLIACION
            trigger = "Reforma / ampliación sujeta a Art. 3.1 RD 390/2021"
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
        elif any(
            k in lower
            for k in (
                "apartamento turístico",
                "apartamento turistico",
                "vivienda de uso turístico",
                "vivienda de uso turistico",
                "alquiler turístico",
                "alquiler turistico",
                "vut",
                "hut",
            )
        ):
            expediente.inmueble.es_vivienda_uso_turistico = True
            if fam == FamiliaEdificacion.NO_CLASIFICADA:
                fam = FamiliaEdificacion.A_VIVIENDA_EXISTENTE
            trigger = "Vivienda / apartamento de uso turístico (VUT — Art. 3.1 RD 390/2021)"
        elif any(k in lower for k in ("alquiler", "alquilar", "arrendar", "arrendamiento", "venta", "vender", "compraventa", "piso", "vivienda", "ático", "atico", "casa")):
            if fam == FamiliaEdificacion.NO_CLASIFICADA:
                fam = FamiliaEdificacion.A_VIVIENDA_EXISTENTE
            if "alquil" in lower or "arrend" in lower:
                trigger = "Alquiler de vivienda existente"
            elif "vent" in lower or "compraventa" in lower:
                trigger = "Compraventa de vivienda existente"
            elif not trigger:
                trigger = "Venta / alquiler de vivienda existente"

        # Detección de flags municipales de Barcelona y régimen HPO/VPO
        if any(k in lower for k in ("catalogado", "patrimonio", "fachada protegida", "bien cultural", "modernista", "bcin", "bcil")):
            expediente.inmueble.catalogacion_patrimonial = True
            if "bcin" in lower or "nivel a" in lower:
                expediente.inmueble.nivel_patrimonio = "A"
            elif "bcil" in lower or "nivel b" in lower:
                expediente.inmueble.nivel_patrimonio = "B"
            elif "nivel c" in lower:
                expediente.inmueble.nivel_patrimonio = "C"
            elif "nivel d" in lower:
                expediente.inmueble.nivel_patrimonio = "D"
        if any(k in lower for k in ("cambio de uso", "local a vivienda", "local comercial a vivienda", "conversión a vivienda", "conversion a vivienda")):
            expediente.inmueble.cambio_uso = True
            expediente.inmueble.vinculado_licencia_obras = True
        if any(k in lower for k in ("estructura", "muro de carga", "forjado", "apeo", "pilar estructural")):
            expediente.inmueble.afecta_estructura = True
            expediente.inmueble.vinculado_licencia_obras = True
        if any(k in lower for k in ("licencia de obras", "comunicado de obras", "comunicación previa", "permiso de obras", "assabentat", "comunicat")):
            expediente.inmueble.vinculado_licencia_obras = True
        if any(k in lower for k in ("vpo", "hpo", "protección oficial", "proteccion oficial", "vivienda protegida", "vivienda pública", "vivienda publica", "imhab")):
            expediente.inmueble.regimen_hpo = True
            if fam == FamiliaEdificacion.NO_CLASIFICADA:
                fam = FamiliaEdificacion.B_OBRA_NUEVA
                trigger = "Promoción de vivienda protegida (HPO / VPO)"
                expediente.inmueble.objeto_registral = "edificio"
        if any(k in lower for k in ("andamio", "grúa", "grua", "vía pública", "via publica", "cuba")):
            expediente.inmueble.ocupacion_via_publica = True
        if any(k in lower for k in ("ascensor", "montacargas", "elevador", "rae")):
            expediente.inmueble.tiene_ascensor = True

        return fam, trigger

    def _detect_building_typology(
        self, text: str, expediente: Expediente, fam: FamiliaEdificacion
    ) -> TipologiaEdificatoria:
        lower = text.lower()
        if expediente.inmueble.regimen_hpo or any(
            k in lower for k in ("vpo", "hpo", "vivienda protegida", "protección oficial", "proteccion oficial", "vivienda pública", "vivienda publica")
        ):
            return TipologiaEdificatoria.VIVIENDA_PUBLICA_HPO

        if any(k in lower for k in ("unifamiliar", "adosada", "adosado", "chalet", "casa aislada", "vivienda unifamiliar")):
            return TipologiaEdificatoria.VIVIENDA_UNIFAMILIAR_NUEVA

        if fam in (FamiliaEdificacion.D_EDIFICIO_PUBLICO_250, FamiliaEdificacion.E_PUBLICA_CONCURRENCIA_500) or any(
            k in lower
            for k in (
                "edificio de oficinas",
                "oficinas",
                "terciario",
                "local comercial",
                "pública concurrencia",
                "publica concurrencia",
                "hotel",
                "centro comercial",
                "biblioteca",
            )
        ):
            return TipologiaEdificatoria.EDIFICIO_OFICINAS_TERCIARIO

        if fam == FamiliaEdificacion.F_EDIFICIO_ITE or any(
            k in lower
            for k in (
                "bloque de viviendas",
                "plurifamiliar",
                "edificio de viviendas",
                "promoción nueva",
                "promocion nueva",
                "comunidad de propietarios",
                "finca",
                "ict",
                "setid",
            )
        ):
            return TipologiaEdificatoria.BLOQUE_VIVIENDAS_PLURIFAMILIAR

        if fam == FamiliaEdificacion.B_OBRA_NUEVA:
            surf = expediente.inmueble.superficie_util_m2 or 0
            if surf > 400 or "promoción" in lower or "promocion" in lower or "edificio" in lower:
                return TipologiaEdificatoria.BLOQUE_VIVIENDAS_PLURIFAMILIAR
            return TipologiaEdificatoria.VIVIENDA_UNIFAMILIAR_NUEVA

        if fam in (FamiliaEdificacion.A_VIVIENDA_EXISTENTE, FamiliaEdificacion.C_REFORMA_AMPLIACION):
            return TipologiaEdificatoria.VIVIENDA_REFORMA_PISO

        return expediente.tipologia_edificatoria

    def run(self, expediente: Expediente, user_message: str = "") -> JurisdictionPolicyOutput:
        ccaa, municipio = self._detect_jurisdiction(user_message, expediente)
        expediente.inmueble.ccaa = ccaa
        expediente.inmueble.municipio = municipio

        # Detectar si es actualización/renovación de CEE existente
        self._detect_renewal_or_update(user_message, expediente)

        # Gate temprano: evaluar exclusiones del Art. 3.2 RD 390/2021 -> estado terminal NO_SUJETO_EXENTO
        exemption = self._detect_exemption_art3_2(user_message, expediente)
        if exemption is not None:
            ex_code, ex_reason, needs_decl = exemption
            expediente.inmueble.exencion_rd390_codigo = ex_code
            expediente.inmueble.exencion_rd390_motivo = ex_reason
            expediente.inmueble.requiere_declaracion_responsable_exencion = needs_decl
            expediente.estado = EstadoExpediente.NO_SUJETO_EXENTO
            expediente.disparador = f"Exento Art. 3.2 RD 390/2021 ({ex_code})"
            now_iso = utc_now_iso()
            for fase in expediente.fases:
                fase.status = EstadoFase.COMPLETADA
                fase.blockers = []
                fase.completed_at = fase.completed_at or now_iso
            expediente.next_action = (
                "Expediente finalizado como NO SUJETO / EXENTO (Art. 3.2 RD 390/2021). "
                + (
                    "Formalizar Declaración Responsable de compra para demolición/reforma integral ante el órgano autonómico."
                    if needs_decl
                    else "No se requiere emisión ni registro de Certificado de Eficiencia Energética."
                )
            )
            self.record_trace(
                expediente,
                action="exemption_art3_2_finalized",
                summary=ex_reason,
                details={
                    "exencion_codigo": ex_code,
                    "requiere_declaracion_responsable": needs_decl,
                    "estado_final": EstadoExpediente.NO_SUJETO_EXENTO.value,
                    "ccaa": ccaa,
                    "municipio": municipio,
                },
                llm_called=False,
            )
            return JurisdictionPolicyOutput(
                familia_detectada=expediente.familia,
                tipologia_detectada=expediente.tipologia_edificatoria,
                disparador_detectado=expediente.disparador,
                ccaa=ccaa,
                municipio=municipio,
                obligatorio=False,
                plazo_referencia="No aplica (exento Art. 3.2 RD 390/2021)",
                tasa_estimada_eur=0.0,
                tasa_descripcion="Exento de certificación energética — sin tasa aplicable.",
                reglas_aplicables=[],
                alertas_municipales=[f"[{ex_code}] {ex_reason}"],
                checklist_documental=[],
                modulos_actuacion=[],
                bloqueos_secuenciales=[],
                summary=ex_reason,
            )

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

        # Sincronizar motivo_solicitud si ya conocemos familia/disparador
        # CAMBIO: NO usar "venta_alquiler" compuesto. Si es ambiguo, dejar None para que el chat lo pregunte.
        if not expediente.inmueble.motivo_solicitud and fam != FamiliaEdificacion.NO_CLASIFICADA:
            motivo_by_fam = {
                FamiliaEdificacion.A_VIVIENDA_EXISTENTE: (
                    "alquiler"
                    if trigger and "alquiler" in trigger.lower()
                    else ("venta" if trigger and ("venta" in trigger.lower() or "compraventa" in trigger.lower()) else None)
                ),
                FamiliaEdificacion.B_OBRA_NUEVA: "obra_nueva",
                FamiliaEdificacion.C_REFORMA_AMPLIACION: "reforma",
                FamiliaEdificacion.D_EDIFICIO_PUBLICO_250: "edificio_publico",
                FamiliaEdificacion.E_PUBLICA_CONCURRENCIA_500: "publica_concurrencia",
                FamiliaEdificacion.F_EDIFICIO_ITE: "ite",
            }
            inferred_motivo = motivo_by_fam.get(fam)
            if inferred_motivo:
                expediente.inmueble.set_field_with_provenance(
                    field_name="motivo_solicitud",
                    value=inferred_motivo,
                    source="agent:JurisdictionPolicyAgent",
                    confidence=0.88,
                )

        tipologia = self._detect_building_typology(user_message, expediente, fam)
        expediente.tipologia_edificatoria = tipologia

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
        expediente.alertas_municipales = list(bundle.municipal_alerts)
        expediente.borrador_tecnico.climate_zone = bundle.climate_zone
        expediente.borrador_tecnico.software_target = bundle.software_recommended
        expediente.paquete_registro.connector_id = bundle.connector_id
        expediente.paquete_registro.portal_name = bundle.portal_name
        expediente.paquete_registro.portal_url = bundle.portal_url
        expediente.paquete_registro.regimen_tasa = bundle.regimen_tasa
        expediente.paquete_registro.fee_amount_eur = bundle.fee_amount_eur
        expediente.paquete_registro.fee_description = bundle.fee_description
        if bundle.regimen_tasa == "gratuita":
            expediente.paquete_registro.fee_status = "exenta_sin_pago"

        if expediente.inmueble.tipo_tramite_cee == "actualizacion_renovacion":
            renewal_note = (
                "[RD390-ACTUALIZACION] Trámite de actualización/renovación de CEE existente"
                + (f" (previo: {expediente.inmueble.codigo_registro_previo})" if expediente.inmueble.codigo_registro_previo else "")
                + ": el nuevo registro cancelará de oficio el certificado anterior."
            )
            if renewal_note not in expediente.alertas_municipales:
                expediente.alertas_municipales.append(renewal_note)

        # Determinar fase del CEE (Proyecto Ex-Ante vs Edificio Terminado Ex-Post vs Existente)
        lower_msg = user_message.lower()
        has_cfo = any(d.doc_type.value == "cfo" for d in expediente.documentos)
        if has_cfo or any(k in lower_msg for k in ("edificio terminado", "fin de obra", "final de obra", "cfo")):
            if fam in (FamiliaEdificacion.B_OBRA_NUEVA, FamiliaEdificacion.C_REFORMA_AMPLIACION):
                expediente.borrador_tecnico.cee_phase = "edificio_terminado"
        elif fam == FamiliaEdificacion.B_OBRA_NUEVA or "cee de proyecto" in lower_msg or "en proyecto" in lower_msg:
            expediente.borrador_tecnico.cee_phase = "proyecto"
        elif not expediente.borrador_tecnico.cee_phase:
            expediente.borrador_tecnico.cee_phase = "existente"

        # Consulta de Capa 1 (ORPIMO Barcelona) vía RegulatoryLibraryTool cuando hay obra o patrimonio
        if self.regulatory_tool is not None and (
            expediente.inmueble.vinculado_licencia_obras
            or expediente.inmueble.cambio_uso
            or expediente.inmueble.afecta_estructura
            or expediente.inmueble.catalogacion_patrimonial
        ):
            orpimo_res = self.regulatory_tool.check_thresholds(
                "orpimo",
                {
                    "obra_nueva": fam == FamiliaEdificacion.B_OBRA_NUEVA,
                    "cambio_uso": expediente.inmueble.cambio_uso,
                    "afecta_estructura": expediente.inmueble.afecta_estructura,
                    "afecta_fachada": "fachada" in lower_msg or "envolvente" in lower_msg or fam == FamiliaEdificacion.C_REFORMA_AMPLIACION,
                    "modifica_distribucion": any(k in lower_msg for k in ("redistribuc", "tabiqu", "reforma integral", "reforma")),
                    "afecta_instalaciones_generales": any(k in lower_msg for k in ("instalaciones", "reforma integral", "reforma mayor", "proyecto")),
                    "catalogacion_patrimonial": expediente.inmueble.catalogacion_patrimonial,
                    "nivel_patrimonio": expediente.inmueble.nivel_patrimonio,
                },
            )
            orpimo_alert = f"[ORPIMO-{orpimo_res['recommended_regime']}] {orpimo_res['summary']}"
            if orpimo_alert not in expediente.alertas_municipales:
                expediente.alertas_municipales.append(orpimo_alert)

        # Evaluar el Knowledge Graph (MOD-01 a MOD-12 + Matriz Ex-Ante/Ex-Post + Bloqueos BLK-01..04)
        modulos_kg = expediente.modulos_actuacion
        bloqueos_kg = expediente.bloqueos_secuenciales
        if self.kg is not None:
            modulos_kg, bloqueos_kg = self.kg.evaluate_expediente_knowledge_graph(expediente)

        active_gates = sum(1 for b in bloqueos_kg if b.blocked)
        summary = (
            f"Clasificado en {expediente.familia_label} · Tipología: {expediente.tipologia_label} "
            f"({bundle.ccaa} / {bundle.municipio}). "
            f"{len(modulos_kg)} módulos técnicos activos (Ex-Ante/Ex-Post), "
            f"{active_gates} bloqueos secuenciales abiertos, "
            f"{len(bundle.rules)} reglas normativas, tasa CEE orientativa {bundle.fee_amount_eur:.2f} €."
        )
        self.record_trace(
            expediente,
            action="resolve_policy_and_kg",
            summary=summary,
            details={
                "familia": fam.value,
                "tipologia": tipologia.value,
                "ccaa": bundle.ccaa,
                "municipio": bundle.municipio,
                "connector_id": bundle.connector_id,
                "rules_count": len(bundle.rules),
                "modulos_count": len(modulos_kg),
                "active_gates": active_gates,
            },
            llm_called=llm_called,
        )

        return JurisdictionPolicyOutput(
            familia_detectada=fam,
            tipologia_detectada=tipologia,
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
            modulos_actuacion=modulos_kg,
            bloqueos_secuenciales=bloqueos_kg,
            summary=summary,
        )
