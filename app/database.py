"""SQLite persistence for incidents, timeline, approvals, actions, reports."""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import settings
from .models import Incident, IncidentReport, IncidentStatus, utcnow_iso

_lock = threading.Lock()
_db_path: Optional[str] = None


def configure(db_path: Optional[str] = None) -> str:
    global _db_path
    _db_path = db_path or settings.database_path
    Path(_db_path).parent.mkdir(parents=True, exist_ok=True)
    _init()
    return _db_path


def _path() -> str:
    return _db_path or settings.database_path


def _connect() -> sqlite3.Connection:
    p = _path()
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _init() -> None:
    conn = _connect()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS incidents (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                service TEXT NOT NULL,
                scenario TEXT NOT NULL,
                status TEXT NOT NULL,
                severity TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                report_json TEXT
            );
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                incident_id TEXT NOT NULL,
                ts TEXT NOT NULL,
                kind TEXT NOT NULL,
                message TEXT NOT NULL,
                data_json TEXT,
                FOREIGN KEY (incident_id) REFERENCES incidents(id)
            );
            CREATE TABLE IF NOT EXISTS approvals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                incident_id TEXT NOT NULL,
                action TEXT NOT NULL,
                target TEXT NOT NULL,
                action_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                requested_at TEXT NOT NULL,
                decided_at TEXT,
                decided_by TEXT,
                reason TEXT
            );
            CREATE TABLE IF NOT EXISTS actions (
                id TEXT PRIMARY KEY,
                incident_id TEXT NOT NULL,
                action TEXT NOT NULL,
                target TEXT NOT NULL,
                parameters_json TEXT NOT NULL,
                result_json TEXT,
                executed_at TEXT NOT NULL,
                idempotency_key TEXT UNIQUE
            );
            """
        )
        conn.commit()
    finally:
        conn.close()


def save_incident(incident: Incident) -> None:
    with _lock:
        conn = _connect()
        try:
            conn.execute(
                """INSERT INTO incidents (id,title,description,service,scenario,status,severity,created_at,updated_at,report_json)
                   VALUES (?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET
                     title=excluded.title, description=excluded.description,
                     service=excluded.service, scenario=excluded.scenario,
                     status=excluded.status, severity=excluded.severity,
                     updated_at=excluded.updated_at, report_json=excluded.report_json""",
                (
                    incident.id,
                    incident.title,
                    incident.description,
                    incident.service,
                    incident.scenario,
                    incident.status.value,
                    incident.severity.value if incident.severity else None,
                    incident.created_at,
                    utcnow_iso(),
                    incident.report.model_dump_json() if incident.report else None,
                ),
            )
            conn.commit()
        finally:
            conn.close()


def get_incident(incident_id: str) -> Optional[Incident]:
    conn = _connect()
    try:
        row = conn.execute("SELECT * FROM incidents WHERE id=?", (incident_id,)).fetchone()
        if not row:
            return None
        report = None
        if row["report_json"]:
            report = IncidentReport.model_validate_json(row["report_json"])
        sev = row["severity"]
        from .models import Severity

        return Incident(
            id=row["id"],
            title=row["title"],
            description=row["description"],
            service=row["service"],
            scenario=row["scenario"],
            status=IncidentStatus(row["status"]),
            severity=Severity(sev) if sev else None,
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            report=report,
        )
    finally:
        conn.close()


def list_incidents(limit: int = 50) -> List[Incident]:
    conn = _connect()
    try:
        rows = conn.execute("SELECT * FROM incidents ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        out: List[Incident] = []
        for row in rows:
            report = None
            if row["report_json"]:
                try:
                    report = IncidentReport.model_validate_json(row["report_json"])
                except Exception:
                    report = None
            from .models import Severity

            out.append(
                Incident(
                    id=row["id"],
                    title=row["title"],
                    description=row["description"],
                    service=row["service"],
                    scenario=row["scenario"],
                    status=IncidentStatus(row["status"]),
                    severity=Severity(row["severity"]) if row["severity"] else None,
                    created_at=row["created_at"],
                    updated_at=row["updated_at"],
                    report=report,
                )
            )
        return out
    finally:
        conn.close()


def append_event(incident_id: str, kind: str, message: str, data: Optional[Dict[str, Any]] = None) -> None:
    with _lock:
        conn = _connect()
        try:
            conn.execute(
                "INSERT INTO events (incident_id,ts,kind,message,data_json) VALUES (?,?,?,?,?)",
                (incident_id, utcnow_iso(), kind, message, json.dumps(data or {})),
            )
            conn.commit()
        finally:
            conn.close()


def get_timeline(incident_id: str) -> List[Dict[str, Any]]:
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT ts,kind,message,data_json FROM events WHERE incident_id=? ORDER BY id ASC", (incident_id,)
        ).fetchall()
        out = []
        for r in rows:
            try:
                data = json.loads(r["data_json"]) if r["data_json"] else {}
            except Exception:
                data = {}
            out.append({"ts": r["ts"], "kind": r["kind"], "message": r["message"], "data": data})
        return out
    finally:
        conn.close()


def create_approval(incident_id: str, action: str, target: str, action_json: Dict[str, Any]) -> int:
    with _lock:
        conn = _connect()
        try:
            cur = conn.execute(
                "INSERT INTO approvals (incident_id,action,target,action_json,status,requested_at) VALUES (?,?,?,?,?,?)",
                (incident_id, action, target, json.dumps(action_json), "pending", utcnow_iso()),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()


def get_pending_approval(incident_id: str) -> Optional[Dict[str, Any]]:
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT * FROM approvals WHERE incident_id=? AND status='pending' ORDER BY id DESC LIMIT 1",
            (incident_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def decide_approval(incident_id: str, approved: bool, decided_by: str = "operator", reason: str = "") -> bool:
    with _lock:
        conn = _connect()
        try:
            row = conn.execute(
                "SELECT * FROM approvals WHERE incident_id=? AND status='pending' ORDER BY id DESC LIMIT 1",
                (incident_id,),
            ).fetchone()
            if not row:
                return False
            conn.execute(
                "UPDATE approvals SET status=?, decided_at=?, decided_by=?, reason=? WHERE id=?",
                ("approved" if approved else "rejected", utcnow_iso(), decided_by, reason, row["id"]),
            )
            conn.commit()
            return True
        finally:
            conn.close()


def record_action(
    action_id: str,
    incident_id: str,
    action: str,
    target: str,
    parameters: Dict[str, Any],
    result: Dict[str, Any],
    idempotency_key: str,
) -> bool:
    """Returns False if duplicate idempotency key (action already executed)."""
    with _lock:
        conn = _connect()
        try:
            existing = conn.execute(
                "SELECT id FROM actions WHERE idempotency_key=?", (idempotency_key,)
            ).fetchone()
            if existing:
                return False
            conn.execute(
                """INSERT INTO actions (id,incident_id,action,target,parameters_json,result_json,executed_at,idempotency_key)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (
                    action_id,
                    incident_id,
                    action,
                    target,
                    json.dumps(parameters),
                    json.dumps(result),
                    utcnow_iso(),
                    idempotency_key,
                ),
            )
            conn.commit()
            return True
        except sqlite3.IntegrityError:
            return False
        finally:
            conn.close()


# Ensure default DB initialized on import (safe for tests that override via configure())
try:
    Path(settings.database_path).parent.mkdir(parents=True, exist_ok=True)
    _db_path = settings.database_path
    _init()
except Exception:
    pass
