"""Tests unitarios del directorio de 19 CC.AA./Ciudades Autónomas y PolicyPackLoader."""

from __future__ import annotations

import pytest

from core.llm.gemini_client import GeminiClient
from core.models.expediente import Expediente, FamiliaEdificacion
from core.policy.loader import PolicyPackLoader
from core.swarm.jurisdiction import JurisdictionPolicyAgent


def test_regulatory_feeds_contains_all_19_territories_with_clean_urls():
    loader = PolicyPackLoader()
    registries = loader.list_regional_registries()
    assert len(registries) == 19

    codes = {r["ccaa_code"] for r in registries}
    expected_codes = {
        "ES-AN", "ES-AR", "ES-AS", "ES-IB", "ES-CN", "ES-CB", "ES-CL", "ES-CM",
        "ES-CT", "ES-VC", "ES-EX", "ES-GA", "ES-MD", "ES-MC", "ES-NC", "ES-PV",
        "ES-RI", "ES-CE", "ES-ML",
    }
    assert codes == expected_codes

    for r in registries:
        url = r["url_tramitacion"]
        assert url.startswith("https://")
        assert "google.com/search" not in url


@pytest.mark.parametrize(
    ("prompt", "expected_ccaa", "expected_city", "expected_zone", "expected_free"),
    [
        ("Alquiler piso en Madrid", "ES-MD", "Madrid", "D3", True),
        ("Venta vivienda en Bilbao", "ES-PV", "Bilbao", "C1", True),
        ("Piso en alquiler en Sevilla", "ES-AN", "Sevilla", "B4", True),
        ("Vivienda en venta en Las Palmas", "ES-CN", "Las Palmas", "A3", True),
        ("Piso en alquiler en Palma de Mallorca", "ES-IB", "Palma", "B3", False),
        ("Vivienda en A Coruña", "ES-GA", "A Coruña", "C1", False),
        ("Local en Murcia", "ES-MC", "Murcia", "B3", False),
        ("Piso en Zaragoza", "ES-AR", "Zaragoza", "D3", False),
        ("Vivienda en Ceuta", "ES-CE", "Ceuta", "A3", False),
    ],
)
def test_jurisdiction_and_loader_resolve_all_spain(
    prompt: str, expected_ccaa: str, expected_city: str, expected_zone: str, expected_free: bool
):
    loader = PolicyPackLoader()
    agent = JurisdictionPolicyAgent(policy_loader=loader, llm_client=GeminiClient(enable_llm=False))
    exp = Expediente(titulo="Test Territorial")

    out = agent.run(exp, user_message=prompt)
    assert out.ccaa == expected_ccaa
    assert out.municipio == expected_city
    assert exp.borrador_tecnico.climate_zone == expected_zone
    assert exp.paquete_registro.portal_url is not None
    assert exp.paquete_registro.portal_url.startswith("https://")

    if expected_free:
        assert exp.paquete_registro.regimen_tasa == "gratuita"
        assert exp.paquete_registro.fee_status == "exenta_sin_pago"
        assert exp.paquete_registro.fee_amount_eur == 0.0
    else:
        assert exp.paquete_registro.regimen_tasa != "gratuita"
