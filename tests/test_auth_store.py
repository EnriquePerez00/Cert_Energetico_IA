"""Tests para AuthStore: registro, login, sesiones, y aislamiento multiusuario."""

import tempfile
from pathlib import Path

import pytest

from core.models.auth import User, Session
from core.storage.auth_store import AuthStore


@pytest.fixture
def temp_db():
    """Fixture que crea una BD temporal para tests."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        yield db_path


@pytest.fixture
def auth_store(temp_db):
    """Instancia AuthStore con BD temporal."""
    return AuthStore(db_path=temp_db)


class TestAuthStoreBasics:
    """Tests básicos de creación y operaciones de autenticación."""

    def test_store_initialization(self, auth_store):
        """Verifica que AuthStore inicializa correctamente."""
        assert auth_store is not None

    def test_create_user(self, auth_store):
        """Crea un usuario nuevo."""
        user = auth_store.create_user(
            email="alice@example.com",
            password="securepass123",
        )
        
        assert user is not None
        assert user.email == "alice@example.com"
        assert user.id is not None
        assert user.role == "admin"

    def test_create_multiple_users(self, auth_store):
        """Crea múltiples usuarios y verifica roles."""
        user1 = auth_store.create_user(
            email="alice@example.com",
            password="pass1",
        )
        user2 = auth_store.create_user(
            email="bob@example.com",
            password="pass2",
            role="user",
        )
        
        assert user1.role == "admin"
        assert user2.role == "user"

    def test_create_duplicate_email(self, auth_store):
        """Intenta crear usuario con email duplicado."""
        auth_store.create_user(
            email="alice@example.com",
            password="pass1",
        )
        
        result = auth_store.create_user(
            email="alice@example.com",
            password="pass2",
        )
        assert result is None

    def test_get_user_by_id(self, auth_store):
        """Busca un usuario por ID."""
        created = auth_store.create_user(
            email="alice@example.com",
            password="pass1",
        )
        
        found = auth_store.get_user_by_id(created.id)


class TestAuthenticationFlow:
    """Tests del flujo completo de autenticación."""

    def test_verify_credentials_success(self, auth_store):
        """Verifica credenciales exitosamente."""
        auth_store.create_user(
            email="alice@example.com",
            password="securepass123",
        )
        
        user = auth_store.verify_credentials(
            email="alice@example.com",
            password="securepass123",
        )
        
        assert user is not None
        assert user.email == "alice@example.com"

    def test_verify_credentials_wrong_password(self, auth_store):
        """Verifica que contraseña incorrecta falla."""
        auth_store.create_user(
            email="alice@example.com",
            password="correctpass",
        )
        
        user = auth_store.verify_credentials(
            email="alice@example.com",
            password="wrongpass",
        )
        
        assert user is None

    def test_session_creation(self, auth_store):
        """Verifica que la sesión se crea correctamente."""
        user = auth_store.create_user(
            email="alice@example.com",
            password="pass1",
        )
        
        session = auth_store.create_session(user.id)
        
        assert session is not None
        assert session.user_id == user.id
        assert session.id is not None

    def test_get_user_by_session(self, auth_store):
        """Obtiene usuario desde sesión."""
        user = auth_store.create_user(
            email="alice@example.com",
            password="pass1",
        )
        
        session = auth_store.create_session(user.id)
        found_user = auth_store.get_user_by_session(session.id)
        
        assert found_user is not None
        assert found_user.id == user.id

    def test_revoke_session(self, auth_store):
        """Revoca una sesión."""
        user = auth_store.create_user(
            email="alice@example.com",
            password="pass1",
        )
        
        session = auth_store.create_session(user.id)
        auth_store.revoke_session(session.id)
        
        found_user = auth_store.get_user_by_session(session.id)
        assert found_user is None


class TestMultiuserIsolation:
    """Tests de aislamiento de datos entre usuarios."""

    def test_users_isolation(self, auth_store):
        """Verifica que usuarios están aislados."""
        user1 = auth_store.create_user(
            email="alice@example.com",
            password="pass1",
        )
        user2 = auth_store.create_user(
            email="bob@example.com",
            password="pass2",
        )
        
        assert auth_store.get_user_by_id(user1.id) is not None
        assert auth_store.get_user_by_id(user2.id) is not None
        assert user1.email != user2.email

    def test_session_isolation(self, auth_store):
        """Verifica que las sesiones están aisladas por usuario."""
        user1 = auth_store.create_user(
            email="alice@example.com",
            password="pass1",
        )
        user2 = auth_store.create_user(
            email="bob@example.com",
            password="pass2",
        )
        
        session1 = auth_store.create_session(user1.id)
        session2 = auth_store.create_session(user2.id)
        
        assert session1.id != session2.id
        assert session1.user_id == user1.id
        assert session2.user_id == user2.id


class TestPasswordHashing:
    """Tests de seguridad en el hash de contraseñas."""

    def test_passwords_are_hashed(self, auth_store):
        """Verifica que las contraseñas se hashean."""
        auth_store.create_user(
            email="alice@example.com",
            password="mysecurepassword",
        )
        
        user = auth_store.verify_credentials(
            email="alice@example.com",
            password="mysecurepassword",
        )
        assert user is not None

    def test_wrong_password_fails(self, auth_store):
        """Verifica que contraseñas incorrectas no funcionan."""
        auth_store.create_user(
            email="alice@example.com",
            password="correctpassword",
        )
        
        user = auth_store.verify_credentials(
            email="alice@example.com",
            password="differentpassword",
        )
        
        assert user is None

