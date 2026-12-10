import sqlite3
from pathlib import Path

from backend.app.core.schemas import RunState, TraceEvent


class SQLiteCheckpointStore:
    """Durable SQLite store for RunState checkpoints and TraceEvent logs."""

    def __init__(self, db_path: str = "nexus_checkpoints.db") -> None:
        self._db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    state_json TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS trace_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    event_json TEXT NOT NULL
                )
                """
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_trace_run_id ON trace_events(run_id)"
            )

    def save_run(self, state: RunState) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO runs (run_id, status, updated_at, state_json)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status = excluded.status,
                    updated_at = excluded.updated_at,
                    state_json = excluded.state_json
                """,
                (state.run_id, state.status.value, state.updated_at, state.model_dump_json()),
            )

    def get_run(self, run_id: str) -> RunState | None:
        cur = self._conn.execute(
            "SELECT state_json FROM runs WHERE run_id = ?", (run_id,)
        )
        row = cur.fetchone()
        if row is None:
            return None
        return RunState.model_validate_json(str(row[0]))

    def list_runs(self, limit: int = 50) -> list[RunState]:
        cur = self._conn.execute(
            "SELECT state_json FROM runs ORDER BY updated_at DESC LIMIT ?", (limit,)
        )
        return [RunState.model_validate_json(str(row[0])) for row in cur.fetchall()]

    def append_event(self, event: TraceEvent) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO trace_events (run_id, event_json) VALUES (?, ?)",
                (event.run_id, event.model_dump_json()),
            )

    def get_events(self, run_id: str) -> list[TraceEvent]:
        cur = self._conn.execute(
            "SELECT event_json FROM trace_events WHERE run_id = ? ORDER BY id ASC",
            (run_id,),
        )
        return [TraceEvent.model_validate_json(str(row[0])) for row in cur.fetchall()]

    def close(self) -> None:
        self._conn.close()
