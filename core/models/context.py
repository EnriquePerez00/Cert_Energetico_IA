"""Context variables para propagar user_id y case_id sin acoplamiento directo."""

from contextvars import ContextVar
from typing import Optional

# Variables de contexto thread-safe para capturar usuario/expediente sin modificar firmas
_user_id_var: ContextVar[Optional[str]] = ContextVar("user_id", default=None)
_case_id_var: ContextVar[Optional[str]] = ContextVar("case_id", default=None)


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
