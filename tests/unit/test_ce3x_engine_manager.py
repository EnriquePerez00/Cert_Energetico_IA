"""Tests del gestor bajo demanda Ce3xEngineManager (arranque, búfer concurrente y auto-apagado)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from core.ce3x.engine import compile_ce3x_payload_core, parse_cadastral_data_core
from core.ce3x.manager import Ce3xBufferFullError, Ce3xEngineManager, Ce3xEngineState
from web.app import create_app


def _make_payload(rc: str, area: float = 85.0):
    cad = parse_cadastral_data_core(rc, municipio="Barcelona", allow_network=False)
    payload, _ = compile_ce3x_payload_core(
        cadastral_data=cad,
        hvac_systems=[
            {
                "tipo_equipo": "caldera_estandar",
                "servicio": "calefaccion_acs",
                "combustible": "gas_natural",
                "rendimiento_nominal_pct": 88.0,
            }
        ],
        useful_area=area,
    )
    return payload


def test_default_idle_timeout_is_30_seconds(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("CE3X_IDLE_TIMEOUT_SECONDS", raising=False)
    mgr = Ce3xEngineManager(max_workers=1)
    try:
        assert mgr.idle_timeout_s == 30.0
        assert mgr.get_status()["state"] == Ce3xEngineState.STOPPED.value
        assert mgr.get_status()["active_workers"] == 0
    finally:
        mgr.close()


def test_on_demand_startup_buffer_multiple_requests_and_idle_shutdown(tmp_path: Path):
    mgr = Ce3xEngineManager(
        idle_timeout_s=0.6,
        startup_warmup_s=0.15,
        buffer_maxsize=16,
        max_workers=2,
        watchdog_poll_s=0.1,
    )
    try:
        # 1. Inicialmente apagado (scale-to-zero)
        st0 = mgr.get_status()
        assert st0["state"] == "stopped"
        assert st0["active_workers"] == 0
        assert st0["start_count"] == 0

        # 2. Encolar múltiples solicitudes concurrentes en el búfer
        rcs = [f"123456{i}DF3813D000{i}WP" for i in range(1, 7)]
        futures = [
            mgr.submit(_make_payload(rc, area=70.0 + idx * 5.0), output_dir=tmp_path)
            for idx, rc in enumerate(rcs)
        ]

        results = [f.result(timeout=15.0) for f in futures]
        assert len(results) == 6
        for rc, res in zip(rcs, results):
            assert res.cadastral_reference == rc
            assert res.xsd_valid is True
            assert res.rating_primary_energy in {"A", "B", "C", "D", "E", "F", "G"}

        # 3. El motor está encendido tras servir la ráfaga y solo arrancó una vez
        st_running = mgr.get_status()
        assert st_running["state"] == "running"
        assert st_running["active_workers"] == 2
        assert st_running["start_count"] == 1
        assert st_running["total_requests_served"] == 6

        # 4. Esperar a que venza el idle_timeout_s (0.6s) -> auto-apagado automático
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            if mgr.get_status()["state"] == "stopped":
                break
            time.sleep(0.1)

        st_stopped = mgr.get_status()
        assert st_stopped["state"] == "stopped"
        assert st_stopped["active_workers"] == 0
        assert st_stopped["shutdown_count"] == 1

        # 5. Nueva solicitud vuelve a arrancar el motor transparentemente
        res_again = mgr.calculate(_make_payload("9999999DF3813D0009ZZ", area=92.0), output_dir=tmp_path)
        assert res_again.cadastral_reference == "9999999DF3813D0009ZZ"
        st_restarted = mgr.get_status()
        assert st_restarted["start_count"] == 2
        assert st_restarted["total_requests_served"] == 7
    finally:
        mgr.close()


def test_buffer_backpressure_raises_when_full():
    # Búfer de tamaño 1 y warmup lento para forzar llenado del búfer
    mgr = Ce3xEngineManager(
        idle_timeout_s=5.0,
        startup_warmup_s=0.4,
        buffer_maxsize=1,
        max_workers=1,
    )
    try:
        p = _make_payload("5555555DF3813D0005AA")
        futures = []
        hit_full = False
        for _ in range(10):
            try:
                futures.append(mgr.submit(p))
            except Ce3xBufferFullError:
                hit_full = True
                break
        assert hit_full is True
        for f in futures:
            assert f.result(timeout=15.0).xsd_valid is True
    finally:
        mgr.close()


def test_web_api_ce3x_calculate_and_status(tmp_path: Path):
    app = create_app(data_dir=tmp_path, enable_llm=False)
    client = TestClient(app)

    resp = client.post(
        "/api/ce3x/calculate",
        json={
            "cadastral_data": {
                "cadastral_reference": "7777777DF3813D0007BB",
                "municipio": "Barcelona",
                "anio_construccion": 1979,
                "climate_zone": "C2",
            },
            "hvac_systems": [
                {
                    "tipo_equipo": "caldera_estandar",
                    "servicio": "calefaccion_acs",
                    "combustible": "gas_natural",
                }
            ],
            "useful_area": 82.0,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["result"]["cadastral_reference"] == "7777777DF3813D0007BB"
    assert body["result"]["xsd_valid"] is True
    assert body["engine_status"]["state"] == "running"
    assert body["engine_status"]["idle_timeout_s"] == 30.0

    st = client.get("/api/ce3x/status")
    assert st.status_code == 200
    assert st.json()["total_requests_served"] >= 1
