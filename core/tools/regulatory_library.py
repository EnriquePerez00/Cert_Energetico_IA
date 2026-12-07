"""Tool transversal: RegulatoryLibraryTool — Consulta híbrida del Corpus Normativo y Reglas Paramétricas.

Expone 3 operaciones para todos los agentes del enjambre:
  1. search_regulations(query, jurisdiction, procedure_type, top_k) -> búsqueda híbrida FTS5 + coseno local.
  2. get_article(norm_id, article_ref) -> recuperación exacta de un artículo/anexo.
  3. check_thresholds(domain, params) -> evaluación determinista (Capa 1 YAML) con citas exactas `source_ref`
     para `orpimo`, `habitabilidad`, `ite` y `eficiencia_energetica`.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from core.storage.regulatory_store import RegulatoryStore
from core.storage.sqlite_store import SQLiteCaseStore


class RegulatoryLibraryTool:
    """Skill transversal para consulta de reglamentos oficiales y evaluación paramétrica."""

    name = "regulatory_library"
    description = (
        "Consulta la biblioteca oficial de reglamentos consolidados de Barcelona/Cataluña/España "
        "(ORPIMO, TRLUC, Llei 16/2015, Decret 141/2012, RD 390/2021, CTE DB-HE, ICAEN y Decret 67/2015) "
        "mediante búsqueda híbrida FTS5+semántica, recuperación exacta por artículo y evaluación de umbrales."
    )

    def __init__(
        self,
        regulatory_store: Optional[RegulatoryStore] = None,
        case_store: Optional[SQLiteCaseStore] = None,
    ) -> None:
        if regulatory_store is not None:
            self.store = regulatory_store
        elif case_store is not None:
            self.store = case_store.regulatory
        else:
            self.store = SQLiteCaseStore().regulatory

    def search_regulations(
        self,
        query: str,
        *,
        jurisdiction: Optional[str] = "ES-CT-BCN",
        procedure_type: Optional[str] = None,
        top_k: int = 5,
    ) -> list[dict[str, Any]]:
        hits = self.store.search_hybrid(
            query,
            jurisdiction=jurisdiction,
            procedure_type=procedure_type,
            top_k=top_k,
        )
        return [h.to_dict() for h in hits]

    def get_article(self, norm_id: str, article_ref: str) -> Optional[dict[str, Any]]:
        hit = self.store.get_article(norm_id, article_ref)
        return hit.to_dict() if hit else None

    def get_stats(self) -> dict[str, Any]:
        return self.store.get_stats()

    def check_thresholds(self, domain: str, params: dict[str, Any]) -> dict[str, Any]:
        """Evalúa reglas duras de Capa 1 (YAML) devolviendo hallazgos y citas exactas `source_ref`."""
        dom = domain.strip().lower()
        if dom == "orpimo":
            return self._check_orpimo(params)
        if dom == "habitabilidad":
            return self._check_habitabilidad(params)
        if dom == "ite":
            return self._check_ite(params)
        if dom == "eficiencia_energetica":
            return self._check_eficiencia_energetica(params)
        return {
            "domain": dom,
            "compliant": True,
            "findings": [],
            "metadata": {},
            "summary": f"Dominio paramétrico no reconocido: {dom}",
        }

    def _check_orpimo(self, params: dict[str, Any]) -> dict[str, Any]:
        cfg = self.store.load_parametric_rules("orpimo")
        regimes = cfg.get("regimes") or {}
        heritage = cfg.get("heritage_restrictions") or {}
        findings: list[dict[str, Any]] = []

        obra_nueva = bool(params.get("obra_nueva", False))
        cambio_uso = bool(params.get("cambio_uso", False))
        afecta_estructura = bool(params.get("afecta_estructura", False))
        afecta_fachada = bool(params.get("afecta_fachada", False))
        modifica_distribucion = bool(params.get("modifica_distribucion", False))
        afecta_instalaciones = bool(params.get("afecta_instalaciones_generales", False))
        catalogado = bool(params.get("catalogacion_patrimonial", False))
        nivel = str(params.get("nivel_patrimonio") or ("B" if catalogado else "")).upper()

        pat_cfg = heritage.get(nivel) if nivel in heritage else None

        if (
            obra_nueva
            or cambio_uso
            or afecta_estructura
            or (afecta_fachada and pat_cfg and pat_cfg.get("forces_licencia_obra_mayor_on_envelope"))
        ):
            regime_key = "LLICENCIA_OBRA_MAJOR"
        elif modifica_distribucion and afecta_instalaciones:
            regime_key = "COMUNICAT_DIFERIT"
        elif modifica_distribucion:
            regime_key = "COMUNICAT_IMMEDIAT"
        else:
            regime_key = "ASSABENTAT"

        reg = regimes.get(regime_key, {})

        if pat_cfg and pat_cfg.get("forbids_external_sate") and (afecta_fachada or params.get("propone_sate")):
            findings.append(
                {
                    "id": "REG-ORPIMO-PATRIMONI-SATE",
                    "severity": "critico" if params.get("propone_sate") else "advertencia",
                    "title": f"Restricción patrimonial en fachada (Nivel {nivel} — {pat_cfg.get('name', '')})",
                    "description": (
                        "En inmuebles catalogados en Barcelona (niveles A, B o C) está restringido/prohibido "
                        "el SATE exterior que altere la fachada y se requiere dictamen de Comissió de Patrimoni."
                    ),
                    "source_ref": pat_cfg.get("source_ref", "ES-CT-BCN-ORPIMO · Art. 22"),
                }
            )

        if cambio_uso:
            findings.append(
                {
                    "id": "REG-ORPIMO-CAMBIO-USO",
                    "severity": "advertencia",
                    "title": "Cambio de uso sujeto a Llicència d'Obres Majors y Anexo 1 (Decret 141/2012)",
                    "description": (
                        "La conversión de local a vivienda en Barcelona requiere licencia expresa, proyecto técnico, "
                        "IIT (COAC/EAC) y cumplimiento íntegro de habitabilidad de Primera Ocupación (Anexo 1)."
                    ),
                    "source_ref": "ES-CT-BCN-ORPIMO · Art. 6.4 y ES-CT-TRLUC-LLEI16-2015 · Art. 187",
                }
            )

        return {
            "domain": "orpimo",
            "compliant": not any(f["severity"] == "critico" for f in findings),
            "recommended_regime": regime_key,
            "regime_details": reg,
            "findings": findings,
            "summary": f"Régimen ORPIMO Barcelona: {reg.get('label', regime_key)} ({reg.get('source_ref', '')}).",
        }

    def _check_habitabilidad(self, params: dict[str, Any]) -> dict[str, Any]:
        cfg = self.store.load_parametric_rules("habitabilidad")
        modalidades = cfg.get("modalidades") or {}
        is_primera = bool(params.get("primera_ocupacion", False)) or bool(params.get("obra_nueva", False)) or bool(params.get("cambio_uso", False))
        mod_key = "PRIMERA_OCUPACION" if is_primera else "SEGUNDA_OCUPACION"
        mod = modalidades.get(mod_key, {})

        sup_util = params.get("superficie_util_m2")
        altura = params.get("altura_libre_m")
        municipio = str(params.get("municipio") or "Barcelona").lower()
        cambio_uso = bool(params.get("cambio_uso", False))
        anio = params.get("anio_construccion")

        findings: list[dict[str, Any]] = []
        source_ref = mod.get("source_ref", "ES-CT-DECRET-141-2012")

        if is_primera:
            min_sup = (
                float(mod.get("min_superficie_util_m2_bcn_cambio_uso", 40.0))
                if (cambio_uso and "barcelona" in municipio)
                else float(mod.get("min_superficie_util_m2_ct", 36.0))
            )
            min_alt = float(mod.get("min_altura_libre_general_m", 2.50))
        else:
            min_sup = (
                float(mod.get("min_superficie_util_m2_pre_1984", 15.0))
                if (anio is not None and int(anio) < 1984)
                else float(mod.get("min_superficie_util_m2", 20.0))
            )
            min_alt = float(mod.get("min_altura_libre_general_m", 2.20))

        if sup_util is not None and float(sup_util) < min_sup:
            findings.append(
                {
                    "id": f"REG-HAB-SUP-{mod_key}",
                    "severity": "critico",
                    "title": f"Superficie útil ({float(sup_util):.1f} m²) inferior al mínimo de habitabilidad ({min_sup:.0f} m²)",
                    "description": (
                        f"Para {mod.get('label', mod_key)} ({mod.get('anexo', '')}), la superficie útil mínima "
                        f"exigible es de {min_sup:.0f} m²."
                    ),
                    "source_ref": source_ref,
                }
            )

        if altura is not None and float(altura) < min_alt:
            findings.append(
                {
                    "id": f"REG-HAB-ALT-{mod_key}",
                    "severity": "critico",
                    "title": f"Altura libre ({float(altura):.2f} m) inferior al mínimo reglamentario ({min_alt:.2f} m)",
                    "description": (
                        f"Para {mod.get('label', mod_key)} ({mod.get('anexo', '')}), la altura libre mínima "
                        f"en piezas habitables es de {min_alt:.2f} m."
                    ),
                    "source_ref": source_ref,
                }
            )

        return {
            "domain": "habitabilidad",
            "compliant": len(findings) == 0,
            "modalidad": mod_key,
            "anexo": mod.get("anexo", ""),
            "thresholds": {"min_superficie_util_m2": min_sup, "min_altura_libre_m": min_alt},
            "findings": findings,
            "summary": (
                f"Habitabilidad {mod_key} ({mod.get('anexo', '')}): "
                + ("CUMPLE umbrales dimensionales." if not findings else f"{len(findings)} incumplimientos detectados.")
            ),
        }

    def _check_ite(self, params: dict[str, Any]) -> dict[str, Any]:
        cfg = self.store.load_parametric_rules("ite")
        anio = params.get("anio_construccion")
        current_year = int(params.get("current_year") or date.today().year)
        es_plurifamiliar = bool(params.get("es_plurifamiliar", True))
        deficiencia = str(params.get("deficiencia_maxima") or "sin_deficiencias").lower()

        mandatory_age = int(cfg.get("mandatory_age_years", 45))
        age = (current_year - int(anio)) if anio is not None else None
        ite_obligatoria = bool(es_plurifamiliar and age is not None and age >= mandatory_age)

        findings: list[dict[str, Any]] = []
        if ite_obligatoria:
            findings.append(
                {
                    "id": "REG-ITE-45-OBLIGATORIA",
                    "severity": "advertencia",
                    "title": f"Edificio plurifamiliar con {age} años (>= {mandatory_age}): ITE y Certificado de Aptitud obligatorios",
                    "description": (
                        "Conforme al Decret 67/2015, debe tramitarse el informe ITE ante la Agència de l'Habitatge "
                        "de Catalunya (validez 4 meses para presentación) junto con el CEE del edificio completo."
                    ),
                    "source_ref": cfg.get("source_ref_obligation", "ES-CT-DECRET-67-2015 · Art. 5"),
                }
            )
        if anio is not None and int(anio) < int(cfg.get("asbestos_check_max_build_year", 2002)):
            findings.append(
                {
                    "id": "REG-ITE-AMIANTO-2002",
                    "severity": "info",
                    "title": "Finca anterior a 2002: inspección visual de fibrocemento/amianto en Barcelona",
                    "description": "Verificar bajantes, cubiertas y depósitos con amianto en el informe ITE y visita técnica.",
                    "source_ref": "ES-CT-DECRET-67-2015 · Art. 9",
                }
            )

        apt_map = cfg.get("aptitude_validity_by_deficiency") or {}
        apt_info = apt_map.get(deficiencia, apt_map.get("sin_deficiencias", {}))

        return {
            "domain": "ite",
            "compliant": True,
            "ite_obligatoria": ite_obligatoria,
            "building_age_years": age,
            "aptitude": apt_info,
            "findings": findings,
            "summary": f"ITE ({age or 'N/D'} años): {'Obligatoria' if ite_obligatoria else 'No obligatoria por edad'}.",
        }

    def _check_eficiencia_energetica(self, params: dict[str, Any]) -> dict[str, Any]:
        cfg = self.store.load_parametric_rules("eficiencia_energetica")
        findings: list[dict[str, Any]] = []

        familia = str(params.get("familia") or "A").upper()
        cee_phase = str(params.get("cee_phase") or ("proyecto" if familia == "B" else "existente")).lower()
        software = str(params.get("software_target") or "").strip()
        rating = str(params.get("estimated_rating") or "").strip().upper()
        inspection_date_str = params.get("inspection_date")
        ref_date = params.get("reference_date") or date.today()
        if isinstance(ref_date, str):
            try:
                ref_date = datetime.fromisoformat(ref_date[:10]).date()
            except ValueError:
                ref_date = date.today()
        pe_val = params.get("primary_energy_kwh_m2")
        pct_env = params.get("porcentaje_envolvente_reformada")

        # 1. Validar programa reconocido según fase / familia (Art. 4 RD 390/2021)
        sw_cfg = cfg.get("recognized_software") or {}
        is_new_or_major = (
            familia == "B"
            or cee_phase == "proyecto"
            or (familia == "C" and pct_env is not None and float(pct_env) > 25.0)
        )
        sw_bucket = sw_cfg.get("obra_nueva_o_reforma_mayor" if is_new_or_major else "edificio_existente", {})
        allowed_sw = [s.upper() for s in sw_bucket.get("allowed", [])]
        if software and allowed_sw:
            sw_up = software.upper()
            if not any(a in sw_up for a in allowed_sw):
                findings.append(
                    {
                        "id": "REG-CEE-SOFTWARE-INADECUADO",
                        "severity": "critico",
                        "title": f"Software '{software}' no adecuado para fase/tipología ({'obra nueva/reforma >25%' if is_new_or_major else 'existente'})",
                        "description": (
                            f"Para este supuesto se exige procedimiento reconocido entre: "
                            f"{', '.join(sw_bucket.get('allowed', []))}."
                        ),
                        "source_ref": sw_bucket.get("source_ref", "ES-RD-390-2021 · Art. 4"),
                    }
                )

        # 2. Validar antelación máxima de visita presencial (<= 90 días / 3 meses, Art. 6.5 RD 390/2021)
        max_days = int(cfg.get("inspection_max_age_days", 90))
        if inspection_date_str and cee_phase != "proyecto":
            try:
                insp_d = datetime.fromisoformat(str(inspection_date_str)[:10]).date()
                delta_days = (ref_date - insp_d).days
                if delta_days > max_days:
                    findings.append(
                        {
                            "id": "REG-CEE-VISITA-CADUCADA",
                            "severity": "critico",
                            "title": f"Visita presencial caducada ({delta_days} días > máximo {max_days} días / 3 meses)",
                            "description": (
                                "El Art. 6.5 del RD 390/2021 exige que la visita presencial del técnico competente "
                                "se realice con una antelación máxima de 3 meses antes de la emisión del CEE."
                            ),
                            "source_ref": cfg.get("inspection_source_ref", "ES-RD-390-2021 · Art. 6.5"),
                        }
                    )
            except ValueError:
                pass

        # 3. Validar límites CTE DB-HE Zona C2 (Barcelona) si obra nueva o reforma >25% envolvente
        cte_c2 = cfg.get("cte_db_he_c2_limits") or {}
        if pe_val is not None:
            if familia == "B" and float(pe_val) > float(cte_c2.get("c_ep_nren_new_residential_kwh_m2", 32.0)):
                findings.append(
                    {
                        "id": "REG-CTE-HE0-C2-OBRA-NUEVA",
                        "severity": "advertencia",
                        "title": f"Energía primaria ({float(pe_val):.1f} kWh/m²·año) supera límite CTE DB-HE0 Zona C2 (32 kWh/m²·año)",
                        "description": (
                            "En obra nueva residencial en Barcelona (Zona Climática C2), el límite orientativo "
                            "de consumo de energía primaria no renovable es de 32 kWh/m²·año."
                        ),
                        "source_ref": cte_c2.get("source_ref", "ES-CTE-DB-HE · HE0 Art. 1"),
                    }
                )
            elif (
                familia == "C"
                and pct_env is not None
                and float(pct_env) > float(cte_c2.get("envelope_reform_threshold_pct", 25.0))
                and float(pe_val) > float(cte_c2.get("c_ep_nren_reform_residential_kwh_m2", 55.0))
            ):
                findings.append(
                    {
                        "id": "REG-CTE-HE0-C2-REFORMA",
                        "severity": "advertencia",
                        "title": f"Reforma >25% envolvente: energía primaria ({float(pe_val):.1f}) supera referencia CTE DB-HE0 Zona C2 (55 kWh/m²·año)",
                        "description": (
                            "Al renovar más del 25% de la envolvente térmica en Zona C2 (Barcelona) aplica "
                            "verificación de CTE DB-HE0 y HE1."
                        ),
                        "source_ref": cte_c2.get("source_ref", "ES-CTE-DB-HE · HE0 Art. 1"),
                    }
                )

        # 4. Vigencia legal del CEE (10 años general; 5 años si letra G)
        val_cfg = cfg.get("validity_years") or {}
        validity_years = int(val_cfg.get("rating_G", 5)) if rating == "G" else int(val_cfg.get("default", 10))

        return {
            "domain": "eficiencia_energetica",
            "compliant": not any(f["severity"] == "critico" for f in findings),
            "cee_phase": cee_phase,
            "validity_years": validity_years,
            "validity_source_ref": val_cfg.get("source_ref", "ES-RD-390-2021 · Art. 11"),
            "cte_db_he_c2_limits": cte_c2,
            "thermal_bridges_items": (cfg.get("icaen_criteria") or {}).get("thermal_bridges_items", []),
            "findings": findings,
            "summary": (
                f"CEE ({cee_phase}, vigencia {validity_years} años): "
                + ("conforme a umbrales RD 390/2021 y CTE DB-HE C2." if not findings else f"{len(findings)} hallazgos normativos.")
            ),
        }
