"""Almacenamiento de telemetría: usage_events, turn_events, model_pricing."""
from __future__ import annotations
import json, sqlite3, yaml
from pathlib import Path
from typing import Optional
from core.models.telemetry import UsageEvent, TurnEvent, ModelPricing

class TelemetryStore:
    def __init__(self, db_path: Optional[str | Path] = None) -> None:
        self.db_path = db_path or Path("./data/cases.db")
        self._init_tables()
        self._load_model_pricing()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_tables(self) -> None:
        with self._connect() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS usage_events (
                    id TEXT PRIMARY KEY, user_id TEXT, case_id TEXT, agent_name TEXT,
                    event_type TEXT, model_id TEXT, provider TEXT, execution_mode TEXT,
                    cost_tier TEXT, prompt_tokens INT, completion_tokens INT, total_tokens INT,
                    estimated_cost_usd REAL, latency_ms REAL, success INT, error_type TEXT,
                    complex_context INT, created_at TEXT
                )
            """)
            for idx in ['user_id', 'case_id', 'agent_name', 'model_id', 'created_at']:
                conn.execute(f"CREATE INDEX IF NOT EXISTS idx_usage_{idx} ON usage_events({idx})")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS turn_events (
                    id TEXT PRIMARY KEY, user_id TEXT, case_id TEXT, message_chars INT,
                    n_uploads INT, agents_invoked TEXT, n_llm_calls INT, total_tokens_turn INT,
                    total_cost_turn_usd REAL, wall_time_ms REAL, created_at TEXT
                )
            """)
            for idx in ['user_id', 'case_id', 'created_at']:
                conn.execute(f"CREATE INDEX IF NOT EXISTS idx_turn_{idx} ON turn_events({idx})")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS model_pricing (
                    model_id TEXT PRIMARY KEY, input_per_1m_usd REAL, output_per_1m_usd REAL,
                    provider TEXT, active INT
                )
            """)
            conn.commit()

    def record_usage_event(self, event: UsageEvent) -> None:
        with self._connect() as conn:
            conn.execute("""
                INSERT INTO usage_events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (event.id, event.user_id, event.case_id, event.agent_name, event.event_type,
                   event.model_id, event.provider, event.execution_mode, event.cost_tier,
                   event.prompt_tokens, event.completion_tokens, event.total_tokens,
                   event.estimated_cost_usd, event.latency_ms, 1 if event.success else 0,
                   event.error_type, 1 if event.complex_context else 0, event.created_at))
            conn.commit()

    def record_turn_event(self, event: TurnEvent) -> None:
        agents_json = json.dumps(event.agents_invoked) if event.agents_invoked else "[]"
        with self._connect() as conn:
            conn.execute("""
                INSERT INTO turn_events VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """, (event.id, event.user_id, event.case_id, event.message_chars, event.n_uploads,
                   agents_json, event.n_llm_calls, event.total_tokens_turn, event.total_cost_turn_usd,
                   event.wall_time_ms, event.created_at))
            conn.commit()

    def _load_model_pricing(self) -> None:
        pricing_yaml = Path(__file__).parent.parent.parent / "packs" / "pricing" / "model_pricing.yaml"
        if not pricing_yaml.exists():
            return
        try:
            with open(pricing_yaml) as f:
                data = yaml.safe_load(f) or {}
            with self._connect() as conn:
                conn.execute("DELETE FROM model_pricing")
                for model_id, pd in data.get("pricing", {}).items():
                    conn.execute(
                        "INSERT INTO model_pricing VALUES (?,?,?,?,?)",
                        (model_id, pd.get("input_per_1m_usd", 0.0), pd.get("output_per_1m_usd", 0.0),
                         pd.get("provider", "unknown"), 1 if pd.get("active", True) else 0)
                    )
                conn.commit()
        except Exception:
            pass

    def get_model_pricing(self, model_id: str) -> Optional[ModelPricing]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM model_pricing WHERE model_id = ? AND active = 1", (model_id,)).fetchone()
        if not row:
            return None
        return ModelPricing(model_id=row["model_id"], input_per_1m_usd=row["input_per_1m_usd"],
                            output_per_1m_usd=row["output_per_1m_usd"], provider=row["provider"], active=bool(row["active"]))

    def kpis_by_user(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("""
                SELECT user_id, COUNT(DISTINCT case_id) as n_cases,
                       SUM(total_tokens) as total_tokens, SUM(estimated_cost_usd) as total_cost_usd,
                       AVG(latency_ms) as avg_latency_ms, COUNT(*) as n_llm_calls
                FROM usage_events WHERE user_id IS NOT NULL GROUP BY user_id ORDER BY total_cost_usd DESC
            """).fetchall()
        return [dict(row) for row in rows]

    def kpis_by_agent(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("""
                SELECT agent_name, COUNT(*) as n_calls, SUM(total_tokens) as total_tokens,
                       SUM(estimated_cost_usd) as total_cost_usd, AVG(latency_ms) as avg_latency_ms
                FROM usage_events GROUP BY agent_name ORDER BY total_cost_usd DESC
            """).fetchall()
        return [dict(row) for row in rows]

    def kpis_by_model(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("""
                SELECT model_id, COUNT(*) as n_calls, SUM(total_tokens) as total_tokens,
                       SUM(estimated_cost_usd) as total_cost_usd, AVG(latency_ms) as avg_latency_ms
                FROM usage_events GROUP BY model_id ORDER BY total_cost_usd DESC
            """).fetchall()
        return [dict(row) for row in rows]

    def global_summary(self) -> dict:
        with self._connect() as conn:
            row = conn.execute("""
                SELECT COUNT(*) as total_events, COUNT(DISTINCT user_id) as n_users,
                       COUNT(DISTINCT case_id) as n_cases, SUM(total_tokens) as total_tokens,
                       SUM(estimated_cost_usd) as total_cost_usd FROM usage_events
            """).fetchone()
        return dict(row) if row else {}
