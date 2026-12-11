"""Tests de duplicidad/conflicto: fuentes externas (Catastro/IBI) prevalecen sobre manual/chat.

Validación del sistema de propuestas de sustitución:
- Cuando existe un valor desde fuente oficial (Catastro, IBI, etc., prec. 80)
- Y llega un valor distinto desde chat/manual (prec. 75)
- El nuevo valor NO se aplica silenciosamente, generando propuesta de sustitución
- El usuario puede confirmar (Sí) para sustituir o rechazar (No) para mantener el externo
"""

from __future__ import annotations

import pytest

from core.models.expediente import (
    Expediente,
    EstadoExpediente,
    FamiliaEdificacion,
    PendingSubstitutionProposal,
    is_external_official_source,
    source_precedence,
)
from core.storage.sqlite_store import SQLiteCaseStore
from core.swarm.data_resolver import (
    CaseDataResolver,
    format_substitution_proposals_suggestion,
    process_substitution_reply,
)


@pytest.fixture
def store():
    """Crear store SQLite temporal para tests."""
    return SQLiteCaseStore(db_path=":memory:")


@pytest.fixture
def expediente(store):
    """Crear un expediente de prueba con familia clasificada."""
    exp = Expediente(
        titulo="Test Duplicidad",
        familia=FamiliaEdificacion.A_VIVIENDA_EXISTENTE,
        estado=EstadoExpediente.RECOPILACION_DOCUMENTAL,
    )
    exp.inmueble.municipio = "Barcelona"
    exp.inmueble.ccaa = "Cataluña"
    store.save(exp.id, exp)
    return exp


class TestExternalSourcePrecedence:
    """Verificar que fuentes externas (Catastro, IBI, Escritura, XML) tienen precedencia 80."""

    def test_catastro_sources_have_precedence_80(self):
        """Catastro, IBI, Escritura, XML deben tener precedencia 80."""
        assert source_precedence("api:catastro") == 80
        assert source_precedence("doc:catastro") == 80
        assert source_precedence("doc:recibo_ibi") == 80
        assert source_precedence("doc:escritura_nota_simple") == 80
        assert source_precedence("doc:xml_cee") == 80

    def test_chat_sources_have_precedence_75(self):
        """Chat genérico debe tener precedencia 75 (menor que externo)."""
        assert source_precedence("chat") == 75
        assert source_precedence("chat_generico") == 75

    def test_chat_correction_has_precedence_90(self):
        """Correcciones explícitas del usuario tienen precedencia 90 (mayor que todo)."""
        assert source_precedence("chat_correction") == 90
        assert source_precedence("user_approved") == 90
        assert source_precedence("chat_slot_answer") == 90

    def test_is_external_official_source_detector(self):
        """Verificar que el detector identifica correctamente fuentes externas."""
        assert is_external_official_source("api:catastro") is True
        assert is_external_official_source("doc:recibo_ibi") is True
        assert is_external_official_source("chat") is False
        assert is_external_official_source("chat_correction") is False



class TestConflictDictEnrichment:
    """Verificar que el dict de conflicto incluye metadatos de precedencia."""

    def test_conflict_dict_has_precedence_fields(self, expediente):
        """El dict de conflicto debe incluir precedencia y external status."""
        # Establecer valor desde Catastro
        inm = expediente.inmueble
        inm.set_field_with_provenance(
            field_name="superficie_util_m2",
            value=80,
            source="api:catastro",
            confidence=0.98,
            validated=False,
        )

        # Ahora proponer un valor distinto desde chat
        conflict = inm.set_field_with_provenance(
            field_name="superficie_util_m2",
            value=85,
            source="chat",
            confidence=0.75,
            validated=False,
        )

        assert conflict is not None
        assert conflict["field"] == "superficie_util_m2"
        assert conflict["existing_value"] == 80
        assert conflict["existing_source"] == "api:catastro"
        assert conflict["new_value"] == 85
        assert conflict["new_source"] == "chat"
        assert "existing_precedence" in conflict
        assert conflict["existing_precedence"] == 80
        assert conflict["new_precedence"] == 75
        assert conflict["existing_is_external"] is True
        assert conflict["requires_user_validation"] is True



class TestPendingSubstitutionProposal:
    """Verificar que las propuestas de sustitución se generan y almacenan correctamente."""

    def test_substitution_proposal_created_on_conflict(self, expediente):
        """Cuando hay conflicto externo vs. chat, se debe crear una propuesta."""
        # Establecer valor desde IBI
        inm = expediente.inmueble
        inm.set_field_with_provenance(
            field_name="anio_construccion",
            value=1995,
            source="doc:recibo_ibi",
            confidence=0.99,
            validated=False,
        )

        # El usuario propone un año diferente
        conflict = inm.set_field_with_provenance(
            field_name="anio_construccion",
            value=1998,
            source="chat",
            confidence=0.70,
            validated=False,
        )

        # Simular lo que hace el orquestador: crear propuesta de sustitución
        if conflict and conflict.get("requires_user_validation"):
            prop = PendingSubstitutionProposal(
                field_name=conflict["field"],
                label="Año de construcción del edificio",
                existing_value=conflict["existing_value"],
                existing_source=conflict["existing_source"],
                proposed_value=conflict["new_value"],
                proposed_source=conflict["new_source"],
                is_external_conflict=True,
                notified_in_chat=False,
            )
            expediente.pending_substitutions.append(prop)

        assert len(expediente.pending_substitutions) == 1
        prop = expediente.pending_substitutions[0]
        assert prop.field_name == "anio_construccion"
        assert prop.existing_value == 1995
        assert prop.proposed_value == 1998
        assert prop.is_external_conflict is True

    def test_no_substitution_when_values_equal(self, expediente):
        """Si el valor nuevo es igual al existente, no crear propuesta."""
        inm = expediente.inmueble
        inm.set_field_with_provenance(
            field_name="municipio",
            value="Barcelona",
            source="api:catastro",
            confidence=0.99,
        )

        # Mismo valor desde chat
        conflict = inm.set_field_with_provenance(
            field_name="municipio",
            value="Barcelona",
            source="chat",
            confidence=0.80,
        )

        # No debe haber conflicto si los valores son iguales
        assert conflict is None


    def test_substitution_proposal_format(self, expediente):
        """Verificar que el texto de propuesta es natural y legible."""
        # Crear propuesta manualmente
        prop = PendingSubstitutionProposal(
            field_name="superficie_util_m2",
            label="Superficie útil (m²)",
            existing_value=80.0,
            existing_source="api:catastro",
            proposed_value=85.0,
            proposed_source="chat",
            is_external_conflict=True,
        )
        expediente.pending_substitutions.append(prop)

        # Formatear propuesta
        result = format_substitution_proposals_suggestion(expediente.pending_substitutions)
        assert result is not None
        text, field_name = result
        assert field_name == "superficie_util_m2"
        assert "⚠️" in text  # Icono de alerta
        assert "Posible duplicidad" in text
        assert "80.0" in text  # Valor existente
        assert "85.0" in text  # Valor propuesto
        assert "¿Sustituyo" in text


class TestSubstitutionApprovalWorkflow:
    """Verificar el flujo completo: generar propuesta → usuario responde Sí/No → aplicar/rechazar."""

    def test_user_accepts_substitution(self, expediente):
        """Si el usuario dice 'Sí', se sustituye el valor y se usa chat_correction."""
        inm = expediente.inmueble

        # Valor oficial desde Catastro
        inm.set_field_with_provenance(
            field_name="altura_libre_m",
            value=2.50,
            source="api:catastro",
            confidence=0.95,
            validated=False,
        )

        # Crear propuesta (simulando lo que hace el orquestador)
        prop = PendingSubstitutionProposal(
            field_name="altura_libre_m",
            label="Altura libre interior (m)",
            existing_value=2.50,
            existing_source="api:catastro",
            proposed_value=2.70,
            proposed_source="chat",
            is_external_conflict=True,
        )
        expediente.pending_substitutions.append(prop)

        # Usuario acepta la sustitución
        user_response = "Sí, es correcto."
        accepted, rejected = process_substitution_reply(
            expediente, user_response, llm_client=None
        )

        # Verificar que se aceptó
        assert len(accepted) == 1
        assert accepted[0][0] == "altura_libre_m"
        assert accepted[0][1] == 2.70
        assert accepted[0][2] == "chat_correction"

        # Verificar que el valor se actualizó en el modelo
        prov = inm.campos_provenance.get("altura_libre_m")
        assert prov.value == 2.70
        assert prov.source == "chat_correction"
        assert source_precedence("chat_correction") == 90

    def test_user_rejects_substitution(self, expediente):
        """Si el usuario dice 'No', se mantiene el valor oficial y se descarta la propuesta."""
        inm = expediente.inmueble

        # Valor oficial desde Escritura
        inm.set_field_with_provenance(
            field_name="referencia_catastral",
            value="1234567AC1234D",
            source="doc:escritura_nota_simple",
            confidence=0.98,
            validated=False,
        )

        # Crear propuesta
        prop = PendingSubstitutionProposal(
            field_name="referencia_catastral",
            label="Referencia catastral (20 caracteres)",
            existing_value="1234567AC1234D",
            existing_source="doc:escritura_nota_simple",
            proposed_value="1234567AC1234E",  # Usuario mecanografió mal
            proposed_source="chat",
            is_external_conflict=True,
        )
        expediente.pending_substitutions.append(prop)

        # Usuario rechaza la sustitución
        user_response = "No, el de la escritura está bien."
        accepted, rejected = process_substitution_reply(
            expediente, user_response, llm_client=None
        )

        # Verificar que se rechazó
        assert len(rejected) == 1
        assert rejected[0][0] == "referencia_catastral"

        # Verificar que el valor original se mantuvo
        prov = inm.campos_provenance.get("referencia_catastral")
        assert prov.value == "1234567AC1234D"
        assert prov.source == "doc:escritura_nota_simple"

    def test_no_substitution_when_external_already_prevails(self, expediente):
        """Si el chat tiene menor precedencia y ya hay valor oficial, no pisar sin validación."""
        inm = expediente.inmueble

        # Valor oficial: Catastro (prec. 80)
        inm.set_field_with_provenance(
            field_name="anio_construccion",
            value=2000,
            source="doc:catastro",
            confidence=0.95,
        )

        # Usuario intenta sobrescribir con chat (prec. 75)
        conflict = inm.set_field_with_provenance(
            field_name="anio_construccion",
            value=2005,
            source="chat",
            confidence=0.70,
            force_override=False,  # Sin override explícito
        )

        # El valor NO debe cambiar silenciosamente
        assert inm.anio_construccion == 2000
        assert conflict is not None  # Debe devolver conflicto


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
