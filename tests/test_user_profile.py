"""Tests para la Ficha de Usuario, Facturación y endpoints asociados."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from core.models.user_profile import PerfilUsuario
from core.storage.sqlite_store import SQLiteCaseStore
from web.app import create_app


@pytest.fixture
def test_client(tmp_path):
    app = create_app(data_dir=tmp_path, enable_llm=False)
    client = TestClient(app)
    return client, app.state.store


def test_user_profile_crud(tmp_path):
    store = SQLiteCaseStore(data_dir=tmp_path)
    # Default inicial vacío
    initial = store.get_user_profile()
    assert isinstance(initial, PerfilUsuario)
    assert initial.nombre == ""
    assert initial.factura_empresa is False

    # Guardar perfil persona física
    p = PerfilUsuario(
        nombre="Carlos",
        apellidos="Vidal Mas",
        numero_colegiado="COAC-9912",
        nif="47881234K",
        factura_empresa=False,
    )
    store.save_user_profile(p)
    loaded = store.get_user_profile()
    assert loaded.nombre == "Carlos"
    assert loaded.apellidos == "Vidal Mas"
    assert loaded.numero_colegiado == "COAC-9912"
    assert loaded.nif == "47881234K"
    assert loaded.factura_empresa is False

    # Guardar con datos de empresa y facturación pública
    p_empresa = PerfilUsuario(
        nombre="Carlos",
        apellidos="Vidal Mas",
        numero_colegiado="COAC-9912",
        nif="47881234K",
        factura_empresa=True,
        razon_social="Certificaciones Eficientes BCN S.L.",
        cif="B67890123",
        domicilio_social="Rambla Catalunya 10, 2º",
        codigo_postal="08007",
        municipio_fiscal="Barcelona",
        provincia_fiscal="Barcelona",
        iban="ES9121000418450200051332",
        email_facturacion="admin@certbcn.com",
        dir3_organo_gestor="A09000001",
        dir3_unidad_tramitadora="GE0000001",
        dir3_oficina_contable="A09000002",
    )
    store.save_user_profile(p_empresa)
    loaded2 = store.get_user_profile()
    assert loaded2.factura_empresa is True
    assert loaded2.razon_social == "Certificaciones Eficientes BCN S.L."
    assert loaded2.cif == "B67890123"
    assert loaded2.dir3_organo_gestor == "A09000001"


def test_user_profile_endpoints(test_client):
    client, store = test_client

    # 1. GET / carga página inicial con título actualizado y diálogo
    res = client.get("/")
    assert res.status_code == 200
    assert "Asistente gestion de expedientes y permisos (CEE)" in res.text
    assert "user-profile-dialog" in res.text
    assert "Modo Determinista Local" not in res.text

    # 2. GET /user-profile
    res_form = client.get("/user-profile")
    assert res_form.status_code == 200
    assert "Datos del Profesional" in res_form.text

    # 3. POST /user-profile
    form_data = {
        "nombre": "Marta",
        "apellidos": "Solsona Rius",
        "numero_colegiado": "COAC-33211",
        "nif": "53229988X",
        "factura_empresa": "true",
        "razon_social": "Arquitectura S.L.",
        "cif": "B12345678",
        "domicilio_social": "Paseo de Gracia 45",
        "codigo_postal": "08008",
        "municipio_fiscal": "Barcelona",
        "provincia_fiscal": "Barcelona",
        "iban": "ES91 2100 0000 0000 0000 0000",
        "email_facturacion": "facturas@arquitectura.cat",
        "dir3_organo_gestor": "A09000001",
        "dir3_unidad_tramitadora": "GE0000001",
        "dir3_oficina_contable": "A09000002",
    }
    post_res = client.post("/user-profile", data=form_data)
    assert post_res.status_code == 200
    assert "Ficha de usuario y facturación actualizada correctamente" in post_res.text

    # 4. Verificar API JSON
    api_res = client.get("/api/user-profile")
    assert api_res.status_code == 200
    data = api_res.json()
    assert data["nombre"] == "Marta"
    assert data["apellidos"] == "Solsona Rius"
    assert data["numero_colegiado"] == "COAC-33211"
    assert data["nif"] == "53229988X"
    assert data["factura_empresa"] is True
    assert data["razon_social"] == "Arquitectura S.L."
    assert data["cif"] == "B12345678"
    assert data["iban"] == "ES9121000000000000000000"
