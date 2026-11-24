"""Enrutador de modelos LLM por agente orientado a reducir costes (Cost-Aware Model Routing)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class AgentModelProfile:
    """Perfil de modelo asignado a un agente específico."""

    agent_name: str
    model_id: str
    fallback_model_id: Optional[str]
    execution_mode: str  # "deterministic_only" | "deterministic_first" | "llm_light" | "llm_multimodal" | "llm_balanced"
    cost_tier: str       # "zero" | "ultra_low" | "low" | "medium"
    rationale: str

    def to_dict(self) -> dict[str, Optional[str]]:
        return {
            "agent_name": self.agent_name,
            "model_id": self.model_id,
            "fallback_model_id": self.fallback_model_id,
            "execution_mode": self.execution_mode,
            "cost_tier": self.cost_tier,
            "rationale": self.rationale,
        }


DEFAULT_AGENT_PROFILES: dict[str, dict[str, Optional[str]]] = {
    "CaseOrchestratorAgent": {
        "env_var": "GEMINI_MODEL_ORCHESTRATOR",
        "default_model": "gemini-2.5-flash-lite",
        "escalation_env_var": "GEMINI_MODEL_ORCHESTRATOR_COMPLEX",
        "escalation_model": "gemini-2.5-flash",
        "execution_mode": "llm_light",
        "cost_tier": "ultra_low",
        "rationale": (
            "Síntesis conversacional rutinaria y routing con flash-lite (coste mínimo); "
            "escala automáticamente a flash solo cuando hay contradicciones críticas o múltiples adjuntos."
        ),
    },
    "JurisdictionPolicyAgent": {
        "env_var": "GEMINI_MODEL_JURISDICTION",
        "default_model": "gemini-2.5-flash-lite",
        "escalation_env_var": None,
        "escalation_model": None,
        "execution_mode": "deterministic_first",
        "cost_tier": "zero",
        "rationale": (
            "Resolución de reglas YAML (Estatal/ICAEN/Barcelona), tasas y plazos 100% determinista ($0). "
            "Solo usa flash-lite si la familia de edificación queda ambigua."
        ),
    },
    "DocumentIntakeAgent": {
        "env_var": "GEMINI_MODEL_DOCUMENT_INTAKE",
        "default_model": "gemini-2.5-flash",
        "escalation_env_var": None,
        "escalation_model": None,
        "execution_mode": "llm_multimodal",
        "cost_tier": "low",
        "rationale": (
            "XML y texto plano se parsean localmente a coste $0; usa gemini-2.5-flash multimodal "
            "(mejor relación coste/precisión en OCR y visión) solo para PDFs escaneados e imágenes."
        ),
    },
    "ConsistencyAuditorAgent": {
        "env_var": "GEMINI_MODEL_AUDITOR",
        "default_model": "gemini-2.5-flash",
        "escalation_env_var": None,
        "escalation_model": None,
        "execution_mode": "deterministic_first",
        "cost_tier": "zero",
        "rationale": (
            "Cruces numéricos y normativos (superficie >5%, Catastro 20 chars, XML-PDF, año vs envolvente) "
            "son deterministas ($0) para máxima fiabilidad; flash queda reservado para ambigüedades semánticas."
        ),
    },
    "TechnicalCalcAgent": {
        "env_var": "GEMINI_MODEL_TECHNICAL",
        "default_model": "gemini-2.5-flash",
        "escalation_env_var": None,
        "escalation_model": None,
        "execution_mode": "llm_balanced",
        "cost_tier": "low",
        "rationale": (
            "Estructuración de parámetros de envolvente/instalaciones y justificación de medidas de mejora "
            "con gemini-2.5-flash (evita modelos Pro costosos manteniendo rigor técnico)."
        ),
    },
    "FilingCasuistryAgent": {
        "env_var": "GEMINI_MODEL_FILING",
        "default_model": "gemini-2.5-flash-lite",
        "escalation_env_var": None,
        "escalation_model": None,
        "execution_mode": "deterministic_only",
        "cost_tier": "zero",
        "rationale": (
            "Guardarraíles legales, checklist ICAEN y bloqueos HITL deben ser 100% deterministas y auditables ($0). "
            "Si se redactan textos de subsanación, usa flash-lite."
        ),
    },
}


class ModelRouter:
    """Resuelve el modelo más económico y adecuado para cada agente y contexto."""

    def __init__(self, overrides: Optional[dict[str, str]] = None) -> None:
        self.overrides = overrides or {}

    def get_profile(self, agent_name: str, *, complex_context: bool = False) -> AgentModelProfile:
        cfg = DEFAULT_AGENT_PROFILES.get(agent_name)
        if not cfg:
            default_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash-lite")
            return AgentModelProfile(
                agent_name=agent_name,
                model_id=self.overrides.get(agent_name, default_model),
                fallback_model_id=None,
                execution_mode="llm_light",
                cost_tier="ultra_low",
                rationale="Perfil genérico orientado a bajo coste.",
            )

        env_var = cfg["env_var"] or ""
        base_model = (
            self.overrides.get(agent_name)
            or (os.getenv(env_var, "").strip() if env_var else "")
            or str(cfg["default_model"])
        )

        esc_env = cfg.get("escalation_env_var")
        esc_model = (
            (os.getenv(esc_env, "").strip() if esc_env else "")
            or cfg.get("escalation_model")
        )

        selected_model = base_model
        cost_tier = str(cfg["cost_tier"])
        if complex_context and esc_model and agent_name not in self.overrides:
            selected_model = esc_model
            cost_tier = "low"

        return AgentModelProfile(
            agent_name=agent_name,
            model_id=selected_model,
            fallback_model_id=esc_model,
            execution_mode=str(cfg["execution_mode"]),
            cost_tier=cost_tier,
            rationale=str(cfg["rationale"]),
        )

    def get_routing_matrix(self) -> list[dict[str, Optional[str]]]:
        return [self.get_profile(name).to_dict() for name in DEFAULT_AGENT_PROFILES]
