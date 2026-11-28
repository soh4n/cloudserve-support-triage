from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any


CREATE_SQL = """
CREATE TABLE IF NOT EXISTS decisions (
    decision_id TEXT PRIMARY KEY,
    timestamp TEXT NOT NULL,
    ticket_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    input_summary TEXT NOT NULL,
    model TEXT NOT NULL,
    prediction TEXT NOT NULL,
    confidence REAL NOT NULL,
    alternatives TEXT NOT NULL,
    sources_used TEXT NOT NULL,
    threshold_applied REAL NOT NULL,
    action_taken TEXT NOT NULL,
    reason TEXT NOT NULL,
    guardrail_results TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    requirement_ids TEXT NOT NULL
)
"""


class DecisionLogger:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as connection:
            with connection:
                connection.execute(CREATE_SQL)

    def log(self, decision: dict[str, Any]) -> None:
        fields = (
            "decision_id", "timestamp", "ticket_id", "stage", "input_summary", "model",
            "prediction", "confidence", "alternatives", "sources_used", "threshold_applied",
            "action_taken", "reason", "guardrail_results", "prompt_version", "requirement_ids",
        )
        values = []
        for field in fields:
            value = decision[field]
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False, sort_keys=True)
            values.append(value)
        with closing(sqlite3.connect(self.path, timeout=30)) as connection:
            with connection:
                connection.execute(
                    f"INSERT INTO decisions ({', '.join(fields)}) VALUES ({', '.join('?' for _ in fields)})",
                    values,
                )

    def count(self) -> int:
        with closing(sqlite3.connect(self.path)) as connection:
            row = connection.execute("SELECT COUNT(*) FROM decisions").fetchone()
        return int(row[0]) if row else 0

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        with closing(sqlite3.connect(self.path)) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                "SELECT timestamp, ticket_id, action_taken, confidence, reason, prompt_version "
                "FROM decisions ORDER BY timestamp DESC LIMIT ?",
                (max(1, min(limit, 200)),),
            ).fetchall()
        return [dict(row) for row in rows]
