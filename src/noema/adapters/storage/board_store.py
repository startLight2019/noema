"""SQLite storage for Bento live board pinned cards and Pulse monitoring rules."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from noema.core.models import FrozenModel, QueryContract
from noema.core.pulse import PulseAlert, PulseRule


class PinnedCard(FrozenModel):
    """Governed QueryContract pinned to the live Bento Grid board."""

    id: str
    title: str
    contract: QueryContract
    created_at: str


class SqliteBoardStore:
    """Zero-dependency SQLite store for Bento Grid cards and Pulse rules."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS board_cards (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                contract_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS pulse_rules (
                id TEXT PRIMARY KEY,
                rule_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS pulse_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                rule_id TEXT NOT NULL,
                rule_name TEXT NOT NULL,
                triggered INTEGER NOT NULL,
                severity TEXT NOT NULL,
                alert_json TEXT NOT NULL,
                evaluated_at TEXT NOT NULL
            );
            """
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def save_card(self, card: PinnedCard) -> PinnedCard:
        self._conn.execute(
            """
            INSERT INTO board_cards (id, title, contract_json, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title = excluded.title,
                contract_json = excluded.contract_json
            """,
            (card.id, card.title, card.contract.model_dump_json(), card.created_at),
        )
        self._conn.commit()
        return card

    def list_cards(self) -> list[PinnedCard]:
        rows = self._conn.execute(
            "SELECT * FROM board_cards ORDER BY created_at DESC"
        ).fetchall()
        return [
            PinnedCard(
                id=str(row["id"]),
                title=str(row["title"]),
                contract=QueryContract.model_validate(json.loads(row["contract_json"])),
                created_at=str(row["created_at"]),
            )
            for row in rows
        ]

    def delete_card(self, card_id: str) -> bool:
        cur = self._conn.execute("DELETE FROM board_cards WHERE id = ?", (card_id,))
        self._conn.commit()
        return cur.rowcount > 0

    def save_rule(self, rule: PulseRule) -> PulseRule:
        now = datetime.now(UTC).isoformat()
        self._conn.execute(
            """
            INSERT INTO pulse_rules (id, rule_json, created_at)
            VALUES (?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET rule_json = excluded.rule_json
            """,
            (rule.id, rule.model_dump_json(), now),
        )
        self._conn.commit()
        return rule

    def list_rules(self) -> list[PulseRule]:
        rows = self._conn.execute("SELECT * FROM pulse_rules ORDER BY created_at ASC").fetchall()
        return [
            PulseRule.model_validate(json.loads(row["rule_json"]))
            for row in rows
        ]

    def delete_rule(self, rule_id: str) -> bool:
        cur = self._conn.execute("DELETE FROM pulse_rules WHERE id = ?", (rule_id,))
        self._conn.commit()
        return cur.rowcount > 0

    def save_alert(self, alert: PulseAlert) -> None:
        self._conn.execute(
            """
            INSERT INTO pulse_alerts (
                rule_id, rule_name, triggered, severity, alert_json, evaluated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                alert.rule_id,
                alert.rule_name,
                int(alert.triggered),
                alert.severity,
                alert.model_dump_json(),
                alert.evaluated_at,
            ),
        )
        self._conn.commit()

    def list_alerts(self, limit: int = 30) -> list[PulseAlert]:
        rows = self._conn.execute(
            "SELECT alert_json FROM pulse_alerts ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [PulseAlert.model_validate_json(row["alert_json"]) for row in rows]
