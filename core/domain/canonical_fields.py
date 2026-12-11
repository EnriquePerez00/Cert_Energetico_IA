"""Registro canónico de campos y rutas, derivado del contrato data_mapping en library.yaml.

Este módulo centraliza la definición de qué campos son escribibles, dónde viven (source_path),
qué validadores aplican, y aliases. Reemplaza las listas hardcodeadas dispersas
(INMUEBLE_MAPPABLE_FIELDS, FIELD_SPECS, etc.) por una única fuente declarativa.

Principio: library.yaml es el contrato bidireccional. Se lee para renderizar templates
y se usa también para validar/escribir datos identificados en chat, tools o formularios.
Trámite nuevo = agregar template + data_mapping en YAML, sin tocar el motor.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional

from core.reports.library import default_template_library


@dataclass
class CanonicalFieldInfo:
    """Metadatos de un campo canónico identificado en el contrato de templates."""

    logical_key: str
    source_path: str
    writable: bool = True
    validators: list[Callable[[Any], tuple[bool, Optional[str]]]] = None
    aliases: list[str] = None
    required: bool = True
    description: str = ""

    def __post_init__(self):
        if self.validators is None:
            self.validators = []
        if self.aliases is None:
            self.aliases = []


class CanonicalFieldRegistry:
    """Índice centralizado de campos canónicos derivado de library.yaml."""

    def __init__(self):
        """Construye el registro a partir de los data_mapping de todos los templates."""
        self._fields: dict[str, CanonicalFieldInfo] = {}
        self._source_path_index: dict[str, str] = {}  # source_path → logical_key
        self._reload()

    def _reload(self):
        """Lee library.yaml y construye el registro de campos únicos."""
        self._fields.clear()
        self._source_path_index.clear()

        # Recorre todos los templates y sus data_mapping
        for tpl in default_template_library.list_templates():
            for field_map in tpl.data_mapping:
                key = field_map.key
                source_path = field_map.source_path

                # Evitar duplicados: si ya existe, verifica que sea compatible
                if key in self._fields:
                    existing = self._fields[key]
                    # Si los source_path son iguales, OK; sino, warning
                    if existing.source_path != source_path:
                        # Puede haber alias (ej. multiple templates que apuntan a campos similares)
                        if source_path not in existing.aliases:
                            existing.aliases.append(source_path)
                else:
                    # Crear nuevo campo
                    info = CanonicalFieldInfo(
                        logical_key=key,
                        source_path=source_path,
                        required=field_map.required,
                        description=field_map.description,
                    )
                    self._fields[key] = info
                    self._source_path_index[source_path] = key

    def get_field(self, logical_key: str) -> Optional[CanonicalFieldInfo]:
        """Obtiene metadatos de un campo por clave lógica."""
        return self._fields.get(logical_key)

    def get_field_by_source_path(self, source_path: str) -> Optional[CanonicalFieldInfo]:
        """Obtiene metadatos de un campo por source_path (ruta en Expediente)."""
        key = self._source_path_index.get(source_path)
        return self._fields.get(key) if key else None

    def list_all_fields(self) -> list[CanonicalFieldInfo]:
        """Lista todos los campos canónicos."""
        return list(self._fields.values())

    def list_fields_by_phase(self, phase_code: str) -> list[CanonicalFieldInfo]:
        """Filtra campos aplicables a una fase (Fase 1, 2, 3, etc.)."""
        # TODO: si library.yaml agrega fase por template, implementar aquí
        return self.list_all_fields()

    def list_required_fields_for_certificate_type(
        self, certificate_type: str
    ) -> list[CanonicalFieldInfo]:
        """Lee catalog.yaml (si está disponible) y obtiene los campos mínimos requeridos
        por ese tipo de certificado.
        
        Por ahora, retorna todos; será usado cuando se integre con catalog.yaml en Paso 4.
        """
        return [f for f in self.list_all_fields() if f.required]


# Instancia global del registro
canonical_registry = CanonicalFieldRegistry()
