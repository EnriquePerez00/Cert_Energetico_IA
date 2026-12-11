"""Context variables para propagar user_id, case_id y acumulador de telemetría sin acoplamiento directo."""

from contextvars import ContextVar
from typing import Optional

# Variables de contexto thread-safe para capturar usuario/expediente sin modificar firmas
_user_id_var: ContextVar[Optional[str]] = ContextVar("user_id", default=None)
_case_id_var: ContextVar[Optional[str]] = ContextVar("case_id", default=None)

# Acumulador de telemetría para el turno actual: (n_llm_calls, total_tokens, total_cost_usd)
_turn_telemetry_var: ContextVar[dict] = ContextVar(
    "turn_telemetry",
    default={"n_llm_calls": 0, "total_tokens": 0, "total_cost_usd": 0.0, "agents": set()},
)


def set_user_context(user_id: Optional[str]) -> None:
    """Establece el user_id en el contexto actual."""
    _user_id_var.set(user_id)


def get_user_context() -> Optional[str]:
    """Obtiene el user_id del contexto actual."""
    return _user_id_var.get()


def set_case_context(case_id: Optional[str]) -> None:
    """Establece el case_id en el contexto actual."""
    _case_id_var.set(case_id)


def get_case_context() -> Optional[str]:
    """Obtiene el case_id del contexto actual."""
    return _case_id_var.get()


def clear_context() -> None:
    """Limpia los contextos."""
    _user_id_var.set(None)
    _case_id_var.set(None)
    _turn_telemetry_var.set({"n_llm_calls": 0, "total_tokens": 0, "total_cost_usd": 0.0, "agents": set()})


def accumulate_turn_telemetry(
    agent_name: Optional[str] = None,
    n_llm_calls: int = 1,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    cost_usd: float = 0.0,
) -> None:
    """Acumula métricas de un evento LLM en el acumulador del turno actual."""
    telemetry = _turn_telemetry_var.get()
    telemetry["n_llm_calls"] += n_llm_calls
    telemetry["total_tokens"] += prompt_tokens + completion_tokens
    telemetry["total_cost_usd"] += cost_usd
    if agent_name:
        telemetry["agents"].add(agent_name)
    _turn_telemetry_var.set(telemetry)


def get_turn_telemetry() -> dict:
    """Obtiene el acumulador de telemetría del turno actual."""
    return _turn_telemetry_var.get().copy()
