"""Modelos de telemetría y eventos de uso para análisis SaaS (Fases 0-1)."""

from __future__ import annotations

from typing import Any, Optional
from pydantic import BaseModel, Field, ConfigDict

from core.models.expediente import utc_now_iso


class UsageEvent(BaseModel):
    """Un evento por llamada LLM: tokens, coste, latencia, atribuido a usuario+caso+agente."""

    model_config = ConfigDict(json_encoders={type(None): lambda v: None})

    id: str = Field(default_factory=lambda: f"evt-{__import__('uuid').uuid4().hex[:8]}")
    user_id: Optional[str] = None  # Será rellenado por contextvar en web/app.py
    case_id: Optional[str] = None
    agent_name: str  # CaseOrchestratorAgent, DocumentIntakeAgent, etc.
    event_type: str  # chat_turn, doc_extraction, audit, technical_calc, etc.
    
    model_id: str  # gemini-3.8-flash, gpt-5-mini, etc.
    provider: str  # litellm, google_genai
    execution_mode: str  # llm_balanced, deterministic_first, etc.
    cost_tier: str  # zero, ultra_low, low, medium
    
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    
    estimated_cost_usd: float = 0.0  # Calculado con ModelPricing
    latency_ms: float = 0.0
    success: bool = True
    error_type: Optional[str] = None  # None si success=True, ej. "timeout", "rate_limit"
    
    complex_context: bool = False  # Si fue escalada a un modelo caro
    created_at: str = Field(default_factory=utc_now_iso)


class TurnEvent(BaseModel):
    """Un evento por turno (iteración) de chat: agrega UsageEvents del turno."""

    id: str = Field(default_factory=lambda: f"turn-{__import__('uuid').uuid4().hex[:8]}")
    user_id: Optional[str] = None
    case_id: Optional[str] = None
    
    message_chars: int = 0  # Chars del mensaje del usuario
    n_uploads: int = 0
    agents_invoked: list[str] = Field(default_factory=list)  # JSON list de nombres
    n_llm_calls: int = 0  # Cuántas UsageEvent se emitieron en este turno
    
    total_tokens_turn: int = 0  # Suma de tokens de todas las llamadas
    total_cost_turn_usd: float = 0.0
    wall_time_ms: float = 0.0  # Tiempo real (wall clock) del turno
    
    created_at: str = Field(default_factory=utc_now_iso)


class ModelPricing(BaseModel):
    """Tabla de precios por modelo (editable vía YAML o admin API)."""

    model_id: str  # gemini-3.8-flash, gpt-5-mini, etc.
    input_per_1m_usd: float = 0.0  # $ por 1M tokens de input
    output_per_1m_usd: float = 0.0  # $ por 1M tokens de output
    provider: str = "unknown"  # litellm, google_genai, etc.
    active: bool = True

    @classmethod
    def estimate_cost(cls, model_id: str, prompt_tokens: int, completion_tokens: int, pricing: Optional[ModelPricing] = None) -> float:
        """Calcula coste estimado en USD."""
        if pricing is None or not pricing.active:
            return 0.0
        input_cost = (prompt_tokens / 1_000_000) * pricing.input_per_1m_usd if pricing.input_per_1m_usd else 0.0
        output_cost = (completion_tokens / 1_000_000) * pricing.output_per_1m_usd if pricing.output_per_1m_usd else 0.0
        return round(input_cost + output_cost, 8)

