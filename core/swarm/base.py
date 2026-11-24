"""Clase base para los agentes del swarm con trazabilidad y perfil de modelo LLM."""

from __future__ import annotations

from typing import Any, Optional

from core.llm.model_router import AgentModelProfile, ModelRouter
from core.models.expediente import AgentTraceEvent, Expediente


class BaseAgent:
    name: str = "BaseAgent"

    def __init__(self, model_router: Optional[ModelRouter] = None) -> None:
        self.model_router = model_router or ModelRouter()

    def get_model_profile(self, *, complex_context: bool = False) -> AgentModelProfile:
        return self.model_router.get_profile(self.name, complex_context=complex_context)

    def record_trace(
        self,
        expediente: Expediente,
        action: str,
        summary: str,
        details: Optional[dict[str, Any]] = None,
        *,
        llm_called: bool = False,
        complex_context: bool = False,
    ) -> None:
        profile = self.get_model_profile(complex_context=complex_context)
        merged = dict(details or {})
        merged.setdefault("model_assigned", profile.model_id)
        merged.setdefault("execution_mode", profile.execution_mode)
        merged.setdefault("cost_tier", profile.cost_tier if llm_called else "zero")
        merged.setdefault("llm_called", llm_called)

        expediente.trazas_agentes.append(
            AgentTraceEvent(
                agent_name=self.name,
                action=action,
                summary=summary,
                details=merged,
            )
        )
