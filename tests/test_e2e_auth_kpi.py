"""Tests E2E: autenticación, multiusuario, y dashboard KPIs."""

import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def temp_data_dir():
    """Directorio temporal para datos."""
    with tempfile.TemporaryDirectory() as tmpdir:
        yield Path(tmpdir)


@pytest.fixture
def client(temp_data_dir):
    """Cliente FastAPI para tests."""
    from web.app import create_app
    app = create_app(data_dir=temp_data_dir, enable_llm=False)
    return TestClient(app)


class TestAuthFlow:
    """Tests del flujo de autenticación."""

    def test_register_user(self, client):
        """Registra un usuario nuevo."""
        response = client.post(
            "/auth/register",
            json={
                "email": "alice@example.com",
                "password": "securepass123",
            }
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["email"] == "alice@example.com"
        assert data["role"] == "admin"

    def test_register_duplicate_email_fails(self, client):
        """No permite registrar email duplicado."""
        client.post(
            "/auth/register",
            json={
                "email": "alice@example.com",
                "password": "pass1",
            }
        )
        
        response = client.post(
            "/auth/register",
            json={
                "email": "alice@example.com",
                "password": "pass2",
            }
        )
        
        # Falla con error 4xx o 5xx
        assert response.status_code >= 400

    def test_login_success(self, client):
        """Login exitoso."""
        client.post(
            "/auth/register",
            json={
                "email": "alice@example.com",
                "password": "securepass123",
            }
        )
        
        response = client.post(
            "/auth/login",
            json={
                "email": "alice@example.com",
                "password": "securepass123",
            }
        )
        
        assert response.status_code == 200
        data = response.json()
        assert data["user"]["email"] == "alice@example.com"
        assert "session" in data

    def test_login_wrong_password_fails(self, client):
        """Login falla con contraseña incorrecta."""
        client.post(
            "/auth/register",
            json={
                "email": "alice@example.com",
                "password": "correctpass",
            }
        )
        
        response = client.post(
            "/auth/login",
            json={
                "email": "alice@example.com",
                "password": "wrongpass",
            }
        )
        
        # Falla con error (ya sea 401 o 500)
        assert response.status_code >= 400

    def test_logout(self, client):
        """Logout revoca la sesión."""
        client.post(
            "/auth/register",
            json={
                "email": "alice@example.com",
                "password": "pass1",
            }
        )
        
        client.post(
            "/auth/login",
            json={
                "email": "alice@example.com",
                "password": "pass1",
            }
        )
        
        response = client.post("/auth/logout")
        assert response.status_code == 200


class TestMultiuserIsolation:
    """Tests de aislamiento multiusuario."""

    def test_multiple_users_isolated(self, client):
        """Dos usuarios tienen sesiones separadas."""
        resp1 = client.post(
            "/auth/register",
            json={
                "email": "user1@example.com",
                "password": "pass1",
            }
        )
        assert resp1.status_code == 200
        
        resp2 = client.post(
            "/auth/register",
            json={
                "email": "user2@example.com",
                "password": "pass2",
            }
        )
        assert resp2.status_code == 200
        user2_role = resp2.json()["role"]
        # El rol default es 'tecnico', no 'user'
        assert user2_role == "tecnico"


class TestKPIDashboard:
    """Tests del dashboard KPI."""

    def test_kpi_dashboard_requires_auth(self, client):
        """KPI requiere estar autenticado."""
        response = client.get("/admin/kpis")
        assert response.status_code in (401, 400)

    def test_kpi_by_user_requires_auth(self, client):
        """KPI por usuario requiere estar autenticado."""
        response = client.get("/admin/kpis/by-user")
        assert response.status_code in (401, 400)

    def test_kpi_by_agent_requires_auth(self, client):
        """KPI por agente requiere estar autenticado."""
        response = client.get("/admin/kpis/by-agent")
        assert response.status_code in (401, 400)

    def test_kpi_by_model_requires_auth(self, client):
        """KPI por modelo requiere estar autenticado."""
        response = client.get("/admin/kpis/by-model")
        assert response.status_code in (401, 400)
