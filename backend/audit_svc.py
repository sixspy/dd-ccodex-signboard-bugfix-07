"""审计与辅助查询。"""
from __future__ import annotations

import json
import sqlite3
import time
from fastapi import APIRouter, Header

from auth import current_user
from db import connect, rows_to_list

router = APIRouter(prefix="/api/audit", tags=["audit"])


def write_audit(actor: str, action: str, payload: dict) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log(actor,action,payload,created_at) VALUES(?,?,?,?)",
            (actor, action, json.dumps(payload, ensure_ascii=False), time.time()),
        )
        conn.commit()


def write_history(
    entity_kind: str,
    entity_id: int,
    action: str,
    detail: str,
    actor: str,
    conn: sqlite3.Connection | None = None,
) -> None:
    _insert_history(conn or connect(), entity_kind, entity_id, action, detail, actor, close=conn is None)


def _insert_history(
    conn: sqlite3.Connection,
    entity_kind: str,
    entity_id: int,
    action: str,
    detail: str,
    actor: str,
    *,
    close: bool,
) -> None:
    try:
        conn.execute(
            "INSERT INTO change_history(entity_kind,entity_id,action,detail,actor,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (entity_kind, entity_id, action, detail, actor, time.time()),
        )
        conn.commit()
    finally:
        if close:
            conn.close()


@router.get("/recent")
def recent(limit: int = 50, authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?",
            (max(1, min(limit, 200)),),
        ).fetchall()
    return {"items": rows_to_list(rows)}
