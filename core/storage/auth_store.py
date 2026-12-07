"""Almacenamiento de usuarios y sesiones para autenticación multiusuario."""
from __future__ import annotations
import sqlite3, uuid, hashlib
from pathlib import Path
from typing import Optional
from datetime import datetime, timedelta, timezone
from core.models.auth import User, Session
from core.models.expediente import utc_now_iso

class AuthStore:
    def __init__(self, db_path: Optional[str | Path] = None) -> None:
        self.db_path = db_path or Path("./data/cases.db")
        self._init_tables()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_tables(self) -> None:
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
                    display_name TEXT, role TEXT, is_active INT, created_at TEXT, last_login_at TEXT
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_users_email ON users(email)")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, user_id TEXT NOT NULL, created_at TEXT,
                    expires_at TEXT, ip_address TEXT, user_agent TEXT,
                    FOREIGN KEY (user_id) REFERENCES users(id)
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_expires_at ON sessions(expires_at)")
            conn.commit()

    @staticmethod
    def hash_password(password: str) -> str:
        """Hash con argon2 (passlib lo maneja)."""
        try:
            from passlib.context import CryptContext
            pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")
            return pwd_context.hash(password)
        except ImportError:
            # Fallback simple si passlib no está instalado (dev/test)
            return hashlib.sha256(password.encode()).hexdigest()

    @staticmethod
    def verify_password(password: str, hash_val: str) -> bool:
        """Verificar contraseña."""
        try:
            from passlib.context import CryptContext
            pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")
            return pwd_context.verify(password, hash_val)
        except ImportError:
            return hashlib.sha256(password.encode()).hexdigest() == hash_val

    def create_user(self, email: str, password: str, display_name: str = "", role: str = "tecnico") -> Optional[User]:
        """Crear un nuevo usuario. El primer usuario es admin."""
        user_id = f"usr-{uuid.uuid4().hex[:8]}"
        with self._connect() as conn:
            # Contar usuarios existentes
            count_row = conn.execute("SELECT COUNT(*) as cnt FROM users").fetchone()
            is_first = (count_row["cnt"] or 0) == 0
            assigned_role = "admin" if is_first else role
            
            try:
                conn.execute("""
                    INSERT INTO users (id, email, password_hash, display_name, role, is_active, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (user_id, email, self.hash_password(password), display_name or email.split("@")[0],
                       assigned_role, 1, utc_now_iso()))
                conn.commit()
                return User(id=user_id, email=email, display_name=display_name or email.split("@")[0],
                           role=assigned_role, is_active=True, created_at=utc_now_iso())
            except sqlite3.IntegrityError:
                return None

    def verify_credentials(self, email: str, password: str) -> Optional[User]:
        """Verificar credenciales."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE email = ? AND is_active = 1",
                             (email,)).fetchone()
        if not row:
            return None
        if not self.verify_password(password, row["password_hash"]):
            return None
        # Actualizar last_login_at
        with self._connect() as conn:
            conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?",
                        (utc_now_iso(), row["id"]))
            conn.commit()
        return User(id=row["id"], email=row["email"], display_name=row["display_name"],
                   role=row["role"], is_active=bool(row["is_active"]), created_at=row["created_at"],
                   last_login_at=row["last_login_at"])

    def create_session(self, user_id: str, ip_address: Optional[str] = None,
                       user_agent: Optional[str] = None, expires_in_hours: int = 24) -> Optional[Session]:
        """Crear una sesión (server-side)."""
        session_id = f"sess-{uuid.uuid4().hex[:8]}"
        created_at = datetime.now(timezone.utc)
        expires_at = created_at + timedelta(hours=expires_in_hours)
        with self._connect() as conn:
            conn.execute("""
                INSERT INTO sessions (id, user_id, created_at, expires_at, ip_address, user_agent)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (session_id, user_id, created_at.isoformat(), expires_at.isoformat(), ip_address, user_agent))
            conn.commit()
        return Session(id=session_id, user_id=user_id, created_at=created_at.isoformat(),
                      expires_at=expires_at.isoformat(), ip_address=ip_address, user_agent=user_agent)

    def get_user_by_session(self, session_id: str) -> Optional[User]:
        """Obtener usuario desde session_id. Validar que la sesión no ha expirado."""
        with self._connect() as conn:
            row = conn.execute("""
                SELECT u.* FROM users u
                INNER JOIN sessions s ON u.id = s.user_id
                WHERE s.id = ? AND s.expires_at > ? AND u.is_active = 1
            """, (session_id, datetime.now(timezone.utc).isoformat())).fetchone()
        if not row:
            return None
        return User(id=row["id"], email=row["email"], display_name=row["display_name"],
                   role=row["role"], is_active=bool(row["is_active"]), created_at=row["created_at"],
                   last_login_at=row["last_login_at"])

    def revoke_session(self, session_id: str) -> bool:
        """Revocar una sesión (logout)."""
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
            conn.commit()
        return True

    def get_user_by_id(self, user_id: str) -> Optional[User]:
        """Obtener usuario por ID."""
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            return None
        return User(id=row["id"], email=row["email"], display_name=row["display_name"],
                   role=row["role"], is_active=bool(row["is_active"]), created_at=row["created_at"],
                   last_login_at=row["last_login_at"])
