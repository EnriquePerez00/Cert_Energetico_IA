"""Tests deterministas (y prueba live opcional) de resolución catastral por dirección."""

from __future__ import annotations

import os

import httpx
import pytest

from connectors.admins.catastro_client import CatastroApiClient
from core.models.expediente import Expediente
from core.tools.catastro_enrichment import CatastroEnrichmentTool


# Valores reales verificados contra la Sede Electrónica del Catastro para AV JOSEP TARRADELLAS 97, Barcelona
REAL_PARCEL_RC14 = "8322602DF2882C"
REAL_RESIDENTIAL_5_2_IZQ_RC = "8322602DF2882C0275OF"  # Es:E (Esquerra), Pl:05, Pt:02, Residencial, 123 m2, 1978
REAL_RESIDENTIAL_5_2_DER_RC = "8322602DF2882C0239ID"  # Es:D (Dreta), Pl:05, Pt:02, Residencial, 123 m2, 1978
REAL_PARKING_RC = "8322602DF2882C0035ZE"  # Es:D, Pl:P3, Pt:5, Almacen-Estacionamiento, 23 m2, 1978


def test_josep_tarradellas_97_fast_path_resolves_real_residential_rc():
    """Fast-path Planta+Puerta (sin Escalera en query) resuelve 8322602DF2882C0275OF (Es:E <-> IZQ)."""
    seen_queries: list[dict[str, str]] = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        params = dict(request.url.params)
        seen_queries.append({"url": url, **params})
        if "Consulta_DNPLOC" in url:
            # Debe filtrar en servidor por Planta=05 y Puerta=02 sin mandar Escalera (evita fallo ES/CAT)
            assert params.get("Planta") == "05"
            assert params.get("Puerta") == "02"
            assert "Escalera" not in params
            return httpx.Response(
                200,
                json={
                    "consulta_dnplocResult": {
                        "control": {"cudnp": 2},
                        "lrcdnp": {
                            "rcdnp": [
                                {
                                    "rc": {"pc1": "8322602", "pc2": "DF2882C", "car": "0239", "cc1": "I", "cc2": "D"},
                                    "dt": {"locs": {"lous": {"lourb": {"loint": {"es": "D", "pt": "05", "pu": "02"}}}}},
                                    "debi": {"luso": "Residencial", "sfc": "123", "ant": "1978"},
                                },
                                {
                                    "rc": {"pc1": "8322602", "pc2": "DF2882C", "car": "0275", "cc1": "O", "cc2": "F"},
                                    "dt": {"locs": {"lous": {"lourb": {"loint": {"es": "E", "pt": "05", "pu": "02"}}}}},
                                    "debi": {"luso": "Residencial", "sfc": "123", "ant": "1978"},
                                },
                            ]
                        },
                    }
                },
            )
        return httpx.Response(404)

    tool = CatastroEnrichmentTool(
        allow_network=True,
        api_client=CatastroApiClient(transport=httpx.MockTransport(mock_handler)),
    )
    exp = Expediente()
    exp.inmueble.municipio = "Barcelona"
    exp.inmueble.direccion = "Josep Tarradellas 97, Esc. Izq., 5º 2ª"
    exp.inmueble.escalera_piso_puerta = "Esc. Izq., 5º 2ª"
    exp.inmueble.direccion_componentes = {
        "sigla": "AV",
        "calle": "Josep Tarradellas",
        "numero": "97",
        "escalera": "IZQ",
        "planta": "05",
        "puerta": "02",
    }

    res = tool.resolve_rc_from_address(exp)
    assert res.success is True
    assert res.source_mode == "dnploc_resolved"
    assert res.referencia_catastral == REAL_RESIDENTIAL_5_2_IZQ_RC
    assert exp.inmueble.referencia_catastral == REAL_RESIDENTIAL_5_2_IZQ_RC
    assert len(seen_queries) == 1


def test_catastro_filters_out_parking_rc_in_favor_of_residential():
    """Si coinciden una vivienda residencial y un almacén/estacionamiento, prioriza la vivienda."""
    def mock_handler(request: httpx.Request) -> httpx.Response:
        if "Consulta_DNPLOC" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "consulta_dnplocResult": {
                        "control": {"cudnp": 2},
                        "lrcdnp": {
                            "rcdnp": [
                                {
                                    "rc": {"pc1": "8322602", "pc2": "DF2882C", "car": "0035", "cc1": "Z", "cc2": "E"},
                                    "dt": {"locs": {"lous": {"lourb": {"loint": {"es": "E", "pt": "05", "pu": "02"}}}}},
                                    "debi": {"luso": "Almacen-Estacionamiento.Uso Residencial", "sfc": "23", "ant": "1978"},
                                },
                                {
                                    "rc": {"pc1": "8322602", "pc2": "DF2882C", "car": "0275", "cc1": "O", "cc2": "F"},
                                    "dt": {"locs": {"lous": {"lourb": {"loint": {"es": "E", "pt": "05", "pu": "02"}}}}},
                                    "debi": {"luso": "Residencial", "sfc": "123", "ant": "1978"},
                                },
                            ]
                        },
                    }
                },
            )
        return httpx.Response(404)

    tool = CatastroEnrichmentTool(
        allow_network=True,
        api_client=CatastroApiClient(transport=httpx.MockTransport(mock_handler)),
    )
    exp = Expediente()
    exp.inmueble.municipio = "Barcelona"
    exp.inmueble.direccion = "Av. Josep Tarradellas 97, 5-2 esc izq"
    res = tool.resolve_rc_from_address(exp)
    assert res.success is True
    assert res.referencia_catastral == REAL_RESIDENTIAL_5_2_IZQ_RC
    assert res.referencia_catastral != REAL_PARKING_RC


def test_catastro_obtener_callejero_numerero_and_rccoor_params():
    """Verifica endpoints y parámetros WCF JSON reales: ObtenerCallejero (NomVia), ObtenerNumerero y RCCOOR (CoorX/CoorY)."""
    def mock_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        p = request.url.params
        if "ObtenerCallejero" in url:
            assert p.get("NomVia") == "JOSEP TARRADELLAS"
            return httpx.Response(
                200,
                json={
                    "consulta_callejeroResult": {
                        "callejero": {"calle": [{"dir": {"tv": "AV", "nv": "JOSEP TARRADELLAS"}}]}
                    }
                },
            )
        if "ObtenerNumerero" in url:
            assert p.get("NomVia") == "JOSEP TARRADELLAS"
            assert p.get("Numero") == "97"
            return httpx.Response(
                200,
                json={
                    "consulta_numereroResult": {
                        "nump": [{"pc": {"pc1": "8322602", "pc2": "DF2882C"}, "num": {"pnp": "97"}}]
                    }
                },
            )
        if "Consulta_RCCOOR" in url:
            assert p.get("CoorX") == "2.142545"
            assert p.get("CoorY") == "41.387165"
            return httpx.Response(
                200,
                json={
                    "Consulta_RCCOORResult": {
                        "coordenadas": {
                            "coord": [
                                {
                                    "pc": {"pc1": "8322602", "pc2": "DF2882C"},
                                    "ldt": "AV JOSEP TARRADELLAS 97 BARCELONA (BARCELONA)",
                                }
                            ]
                        }
                    }
                },
            )
        return httpx.Response(404)

    client = CatastroApiClient(transport=httpx.MockTransport(mock_handler))

    via_res = client.consulta_via("BARCELONA", "BARCELONA", "JOSEP TARRADELLAS")
    assert via_res.ok is True
    assert via_res.data["vias"] == [{"sigla": "AV", "calle": "JOSEP TARRADELLAS"}]

    num_res = client.consulta_numerero("BARCELONA", "BARCELONA", "AV", "JOSEP TARRADELLAS", "97")
    assert num_res.ok is True
    assert num_res.data["portales"] == [{"rc14": REAL_PARCEL_RC14, "numero": "97"}]

    coor_res = client.consulta_rccoor(lat=41.387165, lon=2.142545)
    assert coor_res.ok is True
    assert coor_res.data["parcelas"][0]["rc14"] == REAL_PARCEL_RC14


def test_catastro_timeout_reports_timeout_instead_of_portal_not_found():
    """Un timeout de red en Catastro no debe afirmarse al usuario como 'portal inexistente'."""
    def mock_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    tool = CatastroEnrichmentTool(
        allow_network=True,
        api_client=CatastroApiClient(transport=httpx.MockTransport(mock_handler)),
    )
    exp = Expediente()
    exp.inmueble.municipio = "Barcelona"
    exp.inmueble.direccion = "Av. Josep Tarradellas 97, 5-2 esc izq"
    res = tool.resolve_rc_from_address(exp)
    assert res.success is False
    assert res.source_mode == "dnploc_timeout"
    assert "no ha respondido a tiempo" in res.summary.lower()
    assert "no he encontrado" not in res.summary.lower()


@pytest.mark.skipif(
    os.getenv("ALLOW_CATASTRO_IN_TESTS", "0").strip().lower() not in ("1", "true", "yes"),
    reason="Prueba live contra la Sede Electrónica del Catastro (activar con ALLOW_CATASTRO_IN_TESTS=1).",
)
def test_live_catastro_josep_tarradellas_97_resolves_real_rc():
    """Prueba real end-to-end contra OVC Catastro: 'josep tarradellas 97, 5-2 escalera izquierda, barcelona'."""
    tool = CatastroEnrichmentTool(allow_network=True)
    exp = Expediente()
    exp.inmueble.municipio = "Barcelona"
    exp.inmueble.direccion = "josep tarradellas 97, 5-2 escalera izquierda, barcelona"
    exp.inmueble.escalera_piso_puerta = "Esc. Izq., 5º 2ª"
    exp.inmueble.direccion_componentes = {
        "sigla": "AV",
        "calle": "Josep Tarradellas",
        "numero": "97",
        "escalera": "IZQ",
        "planta": "05",
        "puerta": "02",
    }

    res = tool.resolve_rc_from_address(exp)
    assert res.success is True
    assert res.referencia_catastral == REAL_RESIDENTIAL_5_2_IZQ_RC

    # Verificar también que la RC de parking indicada en el caso pertenece a la misma parcela pero uso Almacén-Estacionamiento
    parking_res = tool.api_client.consulta_dnprc(REAL_PARKING_RC, provincia="BARCELONA", municipio="BARCELONA")
    assert parking_res.ok is True
    assert parking_res.data["referencia_catastral"] == REAL_PARKING_RC
    assert parking_res.data["referencia_catastral"].startswith(REAL_PARCEL_RC14)
    assert "Almacen-Estacionamiento" in str(parking_res.data["uso_principal"])
