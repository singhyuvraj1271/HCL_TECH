"""SQLite persistence layer for SupplyGuard incidents, idempotency, and HITL state."""

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from supplyguard.config import settings


def get_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Return a SQLite connection with row access by column name."""
    path = db_path or settings.database_path
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Optional[str] = None) -> None:
    """Initialize required SQLite tables if they do not exist."""
    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS incidents (
                incident_id TEXT PRIMARY KEY,
                idempotency_key TEXT UNIQUE,
                status TEXT NOT NULL,
                report_json TEXT NOT NULL,
                saved_state_json TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                incident_id TEXT NOT NULL,
                action TEXT NOT NULL,
                actor TEXT NOT NULL,
                notes TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY (incident_id) REFERENCES incidents (incident_id)
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


def check_db_health(db_path: Optional[str] = None) -> bool:
    """Verify the SQLite database is reachable and initialized."""
    try:
        conn = get_connection(db_path)
        conn.execute("SELECT 1").fetchone()
        conn.close()
        return True
    except sqlite3.Error:
        return False


def save_incident(
    incident_id: str,
    status: str,
    report: Dict[str, Any],
    idempotency_key: Optional[str] = None,
    saved_state: Optional[Dict[str, Any]] = None,
    db_path: Optional[str] = None,
) -> None:
    """Insert or update an incident record and optional HITL checkpoint state."""
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection(db_path)
    try:
        conn.execute(
            """
            INSERT INTO incidents (
                incident_id, idempotency_key, status, report_json, saved_state_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(incident_id) DO UPDATE SET
                status = excluded.status,
                report_json = excluded.report_json,
                saved_state_json = COALESCE(excluded.saved_state_json, incidents.saved_state_json),
                updated_at = excluded.updated_at
            """,
            (
                incident_id,
                idempotency_key,
                status,
                json.dumps(report, default=str),
                json.dumps(saved_state, default=str) if saved_state is not None else None,
                now,
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def get_incident(incident_id: str, db_path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Fetch an incident by incident_id."""
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)
        ).fetchone()
        if not row:
            return None
        return {
            "incident_id": row["incident_id"],
            "idempotency_key": row["idempotency_key"],
            "status": row["status"],
            "report": json.loads(row["report_json"]),
            "saved_state": json.loads(row["saved_state_json"]) if row["saved_state_json"] else None,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
    finally:
        conn.close()


def get_incident_by_idempotency_key(
    idempotency_key: str, db_path: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """Fetch an existing incident using its Idempotency-Key header."""
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM incidents WHERE idempotency_key = ?", (idempotency_key,)
        ).fetchone()
        if not row:
            return None
        return {
            "incident_id": row["incident_id"],
            "idempotency_key": row["idempotency_key"],
            "status": row["status"],
            "report": json.loads(row["report_json"]),
            "saved_state": json.loads(row["saved_state_json"]) if row["saved_state_json"] else None,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
    finally:
        conn.close()


def list_incidents(limit: int = 50, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """List recent incidents for the dashboard/UI."""
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT incident_id, status, created_at, updated_at, report_json FROM incidents ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [
            {
                "incident_id": r["incident_id"],
                "status": r["status"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
                "report": json.loads(r["report_json"]),
            }
            for r in rows
        ]
    finally:
        conn.close()


def add_audit_log(
    incident_id: str,
    action: str,
    actor: str = "system",
    notes: str = "",
    db_path: Optional[str] = None,
) -> None:
    """Append an audit trail entry for an incident."""
    now = datetime.now(timezone.utc).isoformat()
    conn = get_connection(db_path)
    try:
        conn.execute(
            """
            INSERT INTO audit_logs (incident_id, action, actor, notes, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (incident_id, action, actor, notes, now),
        )
        conn.commit()
    finally:
        conn.close()


def get_audit_logs(incident_id: str, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Fetch chronological audit trail entries for a given incident."""
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT id, incident_id, action, actor, notes, created_at
            FROM audit_logs
            WHERE incident_id = ?
            ORDER BY id ASC
            """,
            (incident_id,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()
