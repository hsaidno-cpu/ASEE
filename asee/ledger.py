from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from contextlib import contextmanager
import hashlib
import json
import sqlite3


class EvidenceLedger:
    """Append-only SQLite ledger protected by a SHA-256 hash chain."""

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _initialize(self) -> None:
        with self._connection() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("""CREATE TABLE IF NOT EXISTS ledger_events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                recorded_at TEXT NOT NULL,
                event_type TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                previous_digest TEXT NOT NULL,
                digest TEXT NOT NULL UNIQUE
            )""")
            conn.execute("""CREATE TRIGGER IF NOT EXISTS ledger_no_update
                BEFORE UPDATE ON ledger_events BEGIN SELECT RAISE(ABORT, 'append-only ledger'); END""")
            conn.execute("""CREATE TRIGGER IF NOT EXISTS ledger_no_delete
                BEFORE DELETE ON ledger_events BEGIN SELECT RAISE(ABORT, 'append-only ledger'); END""")

    @staticmethod
    def _canonical(value: Any) -> str:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    def append(self, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not event_type or not isinstance(payload, dict):
            raise ValueError("event_type must be non-empty and payload must be an object")
        with self._connection() as conn:
            row = conn.execute("SELECT seq, digest FROM ledger_events ORDER BY seq DESC LIMIT 1").fetchone()
            previous = row["digest"] if row else "GENESIS"
            seq = (row["seq"] + 1) if row else 1
            recorded_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
            body = {"seq": seq, "recorded_at": recorded_at, "event_type": event_type, "payload": payload, "previous_digest": previous}
            digest = hashlib.sha256(self._canonical(body).encode("utf-8")).hexdigest()
            conn.execute(
                "INSERT INTO ledger_events(seq, recorded_at, event_type, payload_json, previous_digest, digest) VALUES (?, ?, ?, ?, ?, ?)",
                (seq, recorded_at, event_type, self._canonical(payload), previous, digest),
            )
        return {**body, "digest": digest}

    def verify(self) -> dict[str, Any]:
        with self._connection() as conn:
            rows = conn.execute("SELECT * FROM ledger_events ORDER BY seq").fetchall()
        previous = "GENESIS"
        checked = 0
        for row in rows:
            payload = json.loads(row["payload_json"])
            body = {
                "seq": row["seq"],
                "recorded_at": row["recorded_at"],
                "event_type": row["event_type"],
                "payload": payload,
                "previous_digest": previous,
            }
            actual = hashlib.sha256(self._canonical(body).encode("utf-8")).hexdigest()
            if row["previous_digest"] != previous or row["digest"] != actual:
                return {"valid": False, "checked_events": checked, "failed_sequence": row["seq"], "reason": "hash_chain_mismatch"}
            previous = actual
            checked += 1
        return {"valid": True, "checked_events": checked, "head_digest": previous}

    def export(self) -> list[dict[str, Any]]:
        with self._connection() as conn:
            rows = conn.execute("SELECT * FROM ledger_events ORDER BY seq").fetchall()
        return [{"seq": r["seq"], "recorded_at": r["recorded_at"], "event_type": r["event_type"], "payload": json.loads(r["payload_json"]), "previous_digest": r["previous_digest"], "digest": r["digest"]} for r in rows]
