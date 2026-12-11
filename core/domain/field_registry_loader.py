"""Loader del Field Registry — fuente única de verdad de campos CEE."""

from pathlib import Path
from typing import Any, Optional
import yaml


class FieldRegistry:
    """Acceso centralizado al registro único de campos."""
    
    _instance = None
    _data: Optional[dict[str, Any]] = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._data = cls._load()
        return cls._instance
    
    @staticmethod
    def _load() -> dict[str, Any]:
        """Carga field_registry.yaml del packs/registry/."""
        registry_path = Path(__file__).parent.parent.parent / "packs" / "registry" / "field_registry.yaml"
        if not registry_path.exists():
            raise FileNotFoundError(f"Field registry no encontrado en {registry_path}")
        with open(registry_path, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    
    @property
    def version(self) -> str:
        return self._data.get("version", "1.0.0")
    
    @property
    def fields(self) -> list[dict[str, Any]]:
        """Devuelve lista de todos los campos."""
        return self._data.get("fields", [])
    
    @property
    def phases(self) -> dict[str, dict[str, Any]]:
        """Fases de recopilación (intake, visita, cierre)."""
        return self._data.get("phases", {})
    
    @property
    def parsers(self) -> dict[str, dict[str, Any]]:
        """Definiciones de parsers."""
        return self._data.get("parsers", {})
    
    def get_field(self, key: str) -> Optional[dict[str, Any]]:
        """Obtiene definición de un campo por clave."""
        for field in self.fields:
            if field.get("key") == key:
                return field
        return None
    
    def fields_by_phase(self, phase: str) -> list[dict[str, Any]]:
        """Devuelve campos de una fase específica, ordenados por PRIORITY_ORDER."""
        return sorted(
            [f for f in self.fields if f.get("phase") == phase and f.get("chat") is not None],
            key=lambda f: PRIORITY_ORDER.index(f.get("key")) if f.get("key") in PRIORITY_ORDER else 999
        )
    
    def fields_with_chat(self) -> list[dict[str, Any]]:
        """Devuelve solo campos que se preguntan en chat."""
        return [f for f in self.fields if f.get("chat") is not None]


# Orden de prioridad: derivado del registry pero con fallback
PRIORITY_ORDER = [
    "motivo_solicitud",
    "direccion",
    "escalera_piso_puerta",
    "referencia_catastral",
    "titular_nombre",
    "titular_nif",
    "titular_telefono",
    "titular_email",
    "superficie_util_m2",
    "anio_construccion",
    "altura_libre_m",
    "orientacion",
    "sistema_constructivo",
    "tipo_ventanas",
    "tipo_vidrio",
    "protecciones_solares",
    "sistema_acs",
    "sistema_calefaccion",
    "inspection_date",
    "inspection_time",
]
