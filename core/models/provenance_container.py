"""Mixin ProvenanceContainer — generalización de provenance con historial para cualquier modelo.

Permite que TechnicalDraft, FilingPackage y otros registros canónicos tengan el mismo
nivel de trazabilidad que InmuebleData: historial, conflictos, precedencia, validación.
"""

from __future__ import annotations

from typing import Any, Optional

from core.models.expediente import ProvenanceValue, EstadoCampo, source_precedence, is_external_official_source, utc_now_iso


class ProvenanceContainer:
    """Mixin que añade capacidades de provenance (historial, precedencia, validación)
    a cualquier modelo que lo herede."""

    # Debe ser inicializado en __init__ de la clase que herede
    _campos_provenance: dict[str, ProvenanceValue] = {}

    def set_field_with_provenance(
        self,
        field_name: str,
        value: Any,
        source: str,
        confidence: float = 0.85,
        validated: bool = False,
        needs_confirmation: bool = False,
        confirmation_question: Optional[str] = None,
        force_override: bool = False,
    ) -> Optional[dict[str, Any]]:
        """Actualiza un campo respetando precedencia y protección de datos validados.

        Retorna un dict de conflicto si hay discrepancia, o None si OK.
        """
        if not hasattr(self, "_campos_provenance"):
            self._campos_provenance = {}

        existing = self._campos_provenance.get(field_name)
        conflict: Optional[dict[str, Any]] = None

        if existing is not None and existing.value != value:
            existing_prec = source_precedence(existing.source)
            new_prec = source_precedence(source)
            conflict = {
                "field": field_name,
                "existing_value": existing.value,
                "existing_source": existing.source,
                "existing_precedence": existing_prec,
                "existing_is_external": is_external_official_source(existing.source),
                "new_value": value,
                "new_source": source,
                "new_precedence": new_prec,
                "requires_user_validation": is_external_official_source(existing.source) and new_prec < existing_prec,
            }
            # No sobrescribir datos validados por técnico
            if existing.validated and not validated:
                existing.previous_values.append(
                    {
                        "proposed_value": value,
                        "source": source,
                        "timestamp": utc_now_iso(),
                        "confidence": confidence,
                        "rejected_because_validated": True,
                    }
                )
                return conflict

            # Respetar precedencia de fuentes
            if (
                not validated
                and not force_override
                and source_precedence(source) < source_precedence(existing.source)
            ):
                existing.previous_values.append(
                    {
                        "proposed_value": value,
                        "source": source,
                        "timestamp": utc_now_iso(),
                        "confidence": confidence,
                        "rejected_by_precedence": True,
                    }
                )
                if confidence >= 0.70:
                    existing.status = EstadoCampo.CONFLICTO
                return conflict

            # Actualizar con historial
            history = list(existing.previous_values)
            history.append(
                {
                    "value": existing.value,
                    "source": existing.source,
                    "updated_at": existing.updated_at,
                    "confidence": existing.confidence,
                }
            )
            new_status = (
                EstadoCampo.VALIDADO
                if validated
                else (
                    EstadoCampo.PROPUESTO
                    if (
                        needs_confirmation
                        or source.startswith("inferred:")
                    )
                    else (
                        EstadoCampo.VALIDADO
                        if confidence >= 0.85
                        else EstadoCampo.PROPUESTO
                    )
                )
            )
            self._campos_provenance[field_name] = ProvenanceValue(
                value=value,
                source=source,
                confidence=confidence,
                validated=validated,
                status=new_status,
                needs_confirmation=needs_confirmation,
                confirmation_question=confirmation_question,
                previous_values=history,
            )
        else:
            # Nuevo campo
            new_status = (
                EstadoCampo.VALIDADO
                if validated
                else (
                    EstadoCampo.PROPUESTO
                    if (
                        needs_confirmation
                        or source.startswith("inferred:")
                    )
                    else (
                        EstadoCampo.VALIDADO
                        if confidence >= 0.85
                        else EstadoCampo.PROPUESTO
                    )
                )
            )
            self._campos_provenance[field_name] = ProvenanceValue(
                value=value,
                source=source,
                confidence=confidence,
                validated=validated,
                status=new_status,
                needs_confirmation=needs_confirmation,
                confirmation_question=confirmation_question,
            )

        # Actualizar el atributo del objeto si existe
        if hasattr(self, field_name):
            setattr(self, field_name, value)

        return conflict

    def get_field_provenance(self, field_name: str) -> Optional[ProvenanceValue]:
        """Obtiene la información de provenance de un campo."""
        if not hasattr(self, "_campos_provenance"):
            return None
        return self._campos_provenance.get(field_name)
