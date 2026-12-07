"""Enrutador de modelos LLM por agente orientado a eficiencia coste vs. precisión (LiteLLM)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional


@dataclass(frozen=True)
class AgentModelProfile:
    """Perfil de modelo asignado a un agente específico."""

    agent_name: str
    model_id: str
    fallback_model_id: Optional[str]
    execution_mode: str  # "deterministic_only" | "deterministic_first" | "llm_light" | "llm_multimodal" | "llm_balanced"
    cost_tier: str       # "zero" | "ultra_low" | "low" | "medium"
    rationale: str
    resolved_from_proxy: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_name": self.agent_name,
            "model_id": self.model_id,
            "fallback_model_id": self.fallback_model_id,
            "execution_mode": self.execution_mode,
            "cost_tier": self.cost_tier,
            "rationale": self.rationale,
            "resolved_from_proxy": self.resolved_from_proxy,
        }


DEFAULT_AGENT_PROFILES: dict[str, dict[str, Any]] = {
    "CaseOrchestratorAgent": {
        "env_var": "LLM_MODEL_ORCHESTRATOR",
        "legacy_env_var": "GEMINI_MODEL_ORCHESTRATOR",
        "default_model": "gemini-3.8-flash",
        "preferred_models": [
            "gemini-3.8-flash",
            "gemini-3.5-flash",
            "gpt-5-mini",
            "gpt-4.1-mini",
            "claude-haiku-5-5",
            "gemini-3.1-flash-lite",
        ],
        "escalation_env_var": "LLM_MODEL_ORCHESTRATOR_COMPLEX",
        "legacy_escalation_env_var": "GEMINI_MODEL_ORCHESTRATOR_COMPLEX",
        "escalation_model": "gpt-5-mini",
        "escalation_preferred_models": [
            "gpt-5-mini",
            "gpt-4.1-mini",
            "claude-sonnet-5-5",
            "gemini-3.8-flash",
        ],
        "execution_mode": "llm_balanced",
        "cost_tier": "low",
        "rationale": (
            "Orquestación conversacional, Dialogue State Tracking (DST), inferencia de datos cerrados y síntesis "
            "con gemini-3.8-flash (óptimo accuracy/coste en español y JSON estructurado); escala a gpt-5-mini "
            "ante contradicciones críticas o múltiples adjuntos."
        ),
    },
    "JurisdictionPolicyAgent": {
        "env_var": "LLM_MODEL_JURISDICTION",
        "legacy_env_var": "GEMINI_MODEL_JURISDICTION",
        "default_model": "gemini-3.1-flash-lite",
        "preferred_models": [
            "gemini-3.1-flash-lite",
            "claude-haiku-5-5",
            "gemini-3.8-flash",
            "gpt-4.1-mini",
        ],
        "escalation_env_var": None,
        "legacy_escalation_env_var": None,
        "escalation_model": None,
        "escalation_preferred_models": [],
        "execution_mode": "deterministic_first",
        "cost_tier": "zero",
        "rationale": (
            "Resolución de reglas YAML (Estatal/ICAEN/Barcelona), tasas y plazos 100% determinista ($0). "
            "Solo usa gemini-3.1-flash-lite si la familia de edificación queda ambigua."
        ),
    },
    "DocumentIntakeAgent": {
        "env_var": "LLM_MODEL_DOCUMENT_INTAKE",
        "legacy_env_var": "GEMINI_MODEL_DOCUMENT_INTAKE",
        "default_model": "gemini-3.8-flash",
        "preferred_models": [
            "gemini-3.8-flash",
            "gemini-3.5-flash",
            "gemini-2.5-flash",
            "gpt-5-mini",
            "gpt-4.1-mini",
        ],
        "escalation_env_var": None,
        "legacy_escalation_env_var": None,
        "escalation_model": None,
        "escalation_preferred_models": [],
        "execution_mode": "llm_multimodal",
        "cost_tier": "low",
        "rationale": (
            "XML y texto plano se parsean localmente a coste $0; usa gemini-3.8-flash multimodal "
            "(mejor relación coste/precisión en OCR y visión de placas/ventanas/IBI) para PDFs escaneados e imágenes."
        ),
    },
    "ConsistencyAuditorAgent": {
        "env_var": "LLM_MODEL_AUDITOR",
        "legacy_env_var": "GEMINI_MODEL_AUDITOR",
        "default_model": "gpt-5-mini",
        "preferred_models": [
            "gpt-5-mini",
            "gpt-4.1-mini",
            "gemini-3.8-flash",
            "claude-sonnet-5-5",
        ],
        "escalation_env_var": None,
        "legacy_escalation_env_var": None,
        "escalation_model": None,
        "escalation_preferred_models": [],
        "execution_mode": "deterministic_first",
        "cost_tier": "zero",
        "rationale": (
            "Cruces numéricos y normativos (superficie >5%, Catastro 20 chars, XML-PDF, año vs envolvente) "
            "son deterministas ($0); gpt-5-mini queda reservado para ambigüedades semánticas con alta precisión lógica."
        ),
    },
    "TechnicalCalcAgent": {
        "env_var": "LLM_MODEL_TECHNICAL",
        "legacy_env_var": "GEMINI_MODEL_TECHNICAL",
        "default_model": "gpt-5-mini",
        "preferred_models": [
            "gpt-5-mini",
            "gpt-4.1-mini",
            "claude-sonnet-5-5",
            "gemini-3.8-flash",
        ],
        "escalation_env_var": None,
        "legacy_escalation_env_var": None,
        "escalation_model": None,
        "escalation_preferred_models": [],
        "execution_mode": "llm_balanced",
        "cost_tier": "low",
        "rationale": (
            "Estructuración de parámetros de envolvente/instalaciones y justificación técnica CE3X/CTE "
            "con gpt-5-mini (alto rigor técnico y estructurado a coste contenido, evitando modelos Pro/Opus)."
        ),
    },
    "FilingCasuistryAgent": {
        "env_var": "LLM_MODEL_FILING",
        "legacy_env_var": "GEMINI_MODEL_FILING",
        "default_model": "gemini-3.1-flash-lite",
        "preferred_models": [
            "gemini-3.1-flash-lite",
            "claude-haiku-5-5",
            "gemini-3.8-flash",
            "gpt-4.1-mini",
        ],
        "escalation_env_var": None,
        "legacy_escalation_env_var": None,
        "escalation_model": None,
        "escalation_preferred_models": [],
        "execution_mode": "deterministic_only",
        "cost_tier": "zero",
        "rationale": (
            "Guardarraíles legales, checklist ICAEN y bloqueos HITL deben ser 100% deterministas y auditables ($0). "
            "Si se redactan textos de subsanación, usa gemini-3.1-flash-lite."
        ),
    },
}


def _env_first(*names: Optional[str]) -> str:
    for name in names:
        if not name:
            continue
        val = os.getenv(name, "").strip()
        if val:
            return val
    return ""


class ModelRouter:
    """Resuelve el modelo más eficiente (coste vs. accuracy) para cada agente y contexto.

    Cuando el backend descubre los modelos reales disponibles en el proxy LiteLLM
    (`refresh_available_models`), cada agente selecciona automáticamente el primer
    candidato disponible de su lista ordenada `preferred_models`.
    """

    def __init__(
        self,
        overrides: Optional[dict[str, str]] = None,
        available_models: Optional[list[str]] = None,
    ) -> None:
        self.overrides = overrides or {}
        self.available_models: list[str] = []
        self._available_set: set[str] = set()
        self.last_refreshed_at: Optional[str] = None
        if available_models:
            self.refresh_available_models(available_models)

    def refresh_available_models(self, models: list[str]) -> list[str]:
        """Actualiza el catálogo vivo de modelos expuestos por el proxy LiteLLM."""
        cleaned = sorted({str(m).strip() for m in (models or []) if str(m).strip()})
        self.available_models = cleaned
        self._available_set = set(cleaned)
        self.last_refreshed_at = datetime.now(timezone.utc).isoformat()
        return self.available_models

    def _pick_from_preferred(
        self,
        preferred: list[str],
        fallback: Optional[str],
    ) -> tuple[Optional[str], bool]:
        if self._available_set:
            for cand in preferred:
                if cand in self._available_set:
                    return cand, True
            if fallback and fallback in self._available_set:
                return fallback, True
        return (preferred[0] if preferred else fallback), False

    def get_profile(self, agent_name: str, *, complex_context: bool = False) -> AgentModelProfile:
        cfg = DEFAULT_AGENT_PROFILES.get(agent_name)
        if not cfg:
            default_model = _env_first("LLM_DEFAULT_MODEL", "GEMINI_MODEL") or "gemini-3.8-flash"
            return AgentModelProfile(
                agent_name=agent_name,
                model_id=self.overrides.get(agent_name, default_model),
                fallback_model_id=None,
                execution_mode="llm_light",
                cost_tier="low",
                rationale="Perfil genérico orientado a equilibrio precisión/coste.",
                resolved_from_proxy=default_model in self._available_set,
            )

        explicit_override = self.overrides.get(agent_name) or _env_first(
            cfg.get("env_var"), cfg.get("legacy_env_var")
        )
        if explicit_override:
            base_model = explicit_override
            resolved_base = explicit_override in self._available_set
        else:
            picked, resolved_base = self._pick_from_preferred(
                list(cfg.get("preferred_models") or []),
                cfg.get("default_model"),
            )
            base_model = str(picked or cfg["default_model"])

        explicit_esc = _env_first(
            cfg.get("escalation_env_var"), cfg.get("legacy_escalation_env_var")
        )
        if explicit_esc:
            esc_model: Optional[str] = explicit_esc
            resolved_esc = explicit_esc in self._available_set
        elif cfg.get("escalation_preferred_models") or cfg.get("escalation_model"):
            esc_model, resolved_esc = self._pick_from_preferred(
                list(cfg.get("escalation_preferred_models") or []),
                cfg.get("escalation_model"),
            )
        else:
            esc_model = None
            resolved_esc = False

        selected_model = base_model
        resolved_from_proxy = resolved_base
        cost_tier = str(cfg["cost_tier"])
        if complex_context and esc_model and agent_name not in self.overrides:
            selected_model = esc_model
            resolved_from_proxy = resolved_esc
            cost_tier = "low"

        return AgentModelProfile(
            agent_name=agent_name,
            model_id=selected_model,
            fallback_model_id=esc_model,
            execution_mode=str(cfg["execution_mode"]),
            cost_tier=cost_tier,
            rationale=str(cfg["rationale"]),
            resolved_from_proxy=resolved_from_proxy,
        )

    def get_routing_matrix(self) -> list[dict[str, Any]]:
        return [self.get_profile(name).to_dict() for name in DEFAULT_AGENT_PROFILES]

    def get_discovery_summary(self) -> dict[str, Any]:
        return {
            "available_models_count": len(self.available_models),
            "available_models": list(self.available_models),
            "last_refreshed_at": self.last_refreshed_at,
            "agents": self.get_routing_matrix(),
        }
