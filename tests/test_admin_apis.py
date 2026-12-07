"""Fase B: Pruebas de conectores API de administraciones SIN pago (Catastro, ICAEN Open Data, Open Data BCN)."""

from __future__ import annotations

import httpx

from connectors.admins import (
    BcnPatrimoniClient,
    CatastroApiClient,
    IcaenOpenDataClient,
)
from core.models.expediente import Expediente


def test_catastro_dnprc_success_enriches_inmueble():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["Provincia"] == "BARCELONA"
        assert request.url.params["RefCat"] == "1234567DF3813D0008WP"
        return httpx.Response(
            200,
            json={
                "consulta_dnprcResult": {
                    "control": {"cudnp": 1},
                    "bico": {
                        "bi": {
                            "idbi": {
                                "rc": {
                                    "pc1": "1234567",
                                    "pc2": "DF3813D",
                                    "car": "0008",
                                    "cc1": "W",
                                    "cc2": "P",
                                }
                            },
                            "ldt": "CL MALLORCA 184 Es:1 Pl:03 Pt:02 08015 BARCELONA",
                            "debi": {"luso": "Residencial", "sfc": "84", "ant": "1974"},
                        }
                    },
                }
            },
        )

    exp = Expediente(titulo="Test Catastro")
    exp.inmueble.referencia_catastral = "1234567DF3813D0008WP"
    exp.inmueble.municipio = "Barcelona"

    client = CatastroApiClient(transport=httpx.MockTransport(handler))
    res = client.enrich_expediente(exp)
    assert res.ok is True
    assert exp.inmueble.superficie_construida_m2 == 84.0
    assert exp.inmueble.anio_construccion == 1974
    assert exp.inmueble.uso_principal == "Residencial"


def test_catastro_business_error_and_timeout_fallback():
    # 1. Error de negocio lerr
    def err_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"consulta_dnprcResult": {"lerr": {"err": [{"cod": "43", "des": "LA REFERENCIA CATASTRAL NO EXISTE"}]}}},
        )

    c_err = CatastroApiClient(transport=httpx.MockTransport(err_handler))
    res_err = c_err.consulta_dnprc("0000000XX0000X0000XX")
    assert res_err.ok is False
    assert res_err.error_category == "business_error"
    assert res_err.fallback_used is True

    # 2. Timeout de red -> fallback no bloqueante
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("OVC timeout", request=request)

    c_to = CatastroApiClient(transport=httpx.MockTransport(timeout_handler))
    res_to = c_to.consulta_dnprc("1234567DF3813D0008WP")
    assert res_to.ok is False
    assert res_to.error_category == "network"
    assert res_to.fallback_used is True


def test_icaen_opendata_detects_existing_valid_cee():
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[
                {
                    "num_cas": "ICAEN-2023-004512",
                    "referencia_cadastral": "1234567DF3813D0008WP",
                    "qualificacio_energetica": "E",
                    "data_entrada": "2023-05-10",
                }
            ],
        )

    client = IcaenOpenDataClient(transport=httpx.MockTransport(handler))
    res = client.lookup_by_referencia_catastral("1234567DF3813D0008WP")
    assert res.ok is True
    assert res.data["found"] is True
    assert res.data["rating"] == "E"
    assert res.data["num_cas"] == "ICAEN-2023-004512"


def test_icaen_opendata_429_rate_limit_graceful():
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="Too Many Requests")

    client = IcaenOpenDataClient(transport=httpx.MockTransport(handler))
    res = client.lookup_by_referencia_catastral("1234567DF3813D0008WP")
    assert res.ok is False
    assert res.status_code == 429
    assert res.error_category == "rate_limit"
    assert res.fallback_used is True


def test_bcn_patrimoni_sets_catalogacion_flag():
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "success": True,
                "result": {
                    "name": "patrimoni-arquitectonic-protegit",
                    "protection_level": "B",
                    "resources": [{"format": "WMS"}],
                },
            },
        )

    exp = Expediente(titulo="Finca Eixample Catalogada")
    client = BcnPatrimoniClient(transport=httpx.MockTransport(handler))
    res = client.check_patrimoni(exp)
    assert res.ok is True
    assert res.data["catalogado"] is True
    assert exp.inmueble.catalogacion_patrimonial is True
