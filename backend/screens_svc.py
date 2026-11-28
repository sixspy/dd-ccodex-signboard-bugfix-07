"""屏幕台账。"""
from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Header, HTTPException

from audit_svc import write_audit, write_history
from auth import current_user, require_writer
from db import connect, rows_to_list
from models import SCREEN_STATUS_LABEL, ZONE_TYPE_LABEL
from validators import require_code, require_screen_status, require_title

router = APIRouter(prefix="/api/screens", tags=["screens"])


def _enrich(row: dict, zone: dict | None = None) -> dict:
    row["status_label"] = SCREEN_STATUS_LABEL.get(row["status"], row["status"])
    if zone:
        row["zone_code"] = zone["code"]
        row["zone_title"] = zone["title"]
        row["zone_type_label"] = ZONE_TYPE_LABEL.get(zone["zone_type"], zone["zone_type"])
        row["risk_level"] = zone["risk_level"]
    return row


@router.get("")
def list_screens(authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT s.*, z.code zone_code, z.title zone_title, z.zone_type, z.risk_level
            FROM screens s JOIN zones z ON z.id=s.zone_id
            ORDER BY s.id
            """
        ).fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d["status_label"] = SCREEN_STATUS_LABEL.get(d["status"], d["status"])
        d["zone_type_label"] = ZONE_TYPE_LABEL.get(d["zone_type"], d["zone_type"])
        items.append(d)
    return {"items": items}


@router.post("")
def create_screen(body: dict, authorization: str | None = Header(default=None)):
    """登记屏幕——「屏幕编码创建互斥」写入口。

    口径：同编码第二笔**整笔拒写**，正式屏幕册零增，败方只留痕。
    互斥由两道闸共同守：库层 ux_screens_code 唯一索引，加上 BEGIN IMMEDIATE
    写事务把「查重 + 插入」收成一个不可分割单元（防双路并发齐成）。
    """
    user = current_user(authorization)
    require_writer(user)
    code = require_code(body.get("code"), "屏幕编码")
    title = require_title(body.get("title"), "屏幕标题")
    status = require_screen_status(body.get("status") or "offline")
    resolution = (body.get("resolution") or "1920x1080").strip()
    orientation = body.get("orientation") or "landscape"
    zone_code = (body.get("zone_code") or "").strip()
    note = body.get("note") or ""

    conflict: str | None = None
    sid: int | None = None
    # isolation_level=None = 纯自动提交，事务边界完全由这里的 BEGIN IMMEDIATE 掌控。
    conn = connect(isolation_level=None)
    try:
        # 立即取写锁：并发第二路在此排队，前一路提交后重查必然见到已落行的编码。
        conn.execute("BEGIN IMMEDIATE")
        zone = conn.execute("SELECT * FROM zones WHERE code=?", (zone_code,)).fetchone()
        if not zone:
            conn.rollback()
            raise HTTPException(404, "分区不存在")
        if conn.execute("SELECT 1 FROM screens WHERE code=?", (code,)).fetchone():
            conflict = "编码已存在"
            # 败方只留痕：拒写事件与写事务同事务落盘，回滚不了「已拒」这条事实。
            write_history(
                "screen", 0, "code_conflict", f"拒写屏幕 {code}：{conflict}", user["username"], conn=conn
            )
            conn.commit()
        else:
            try:
                cur = conn.execute(
                    "INSERT INTO screens(code,title,zone_id,resolution,status,orientation,note) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (code, title, zone["id"], resolution, status, orientation, note),
                )
                sid = cur.lastrowid
                conn.commit()
            except sqlite3.IntegrityError:
                # 兜底：即便绕过上面的查重，唯一索引仍会拒第二笔。
                conn.rollback()
                conflict = "编码唯一索引拒写"
                conn.execute("BEGIN IMMEDIATE")
                write_history(
                    "screen", 0, "code_conflict", f"拒写屏幕 {code}：{conflict}", user["username"], conn=conn
                )
                conn.commit()
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()

    if conflict is not None:
        raise HTTPException(409, f"屏幕编码已存在：{code}")

    # 成功路径的留痕独立连接；拒写路径已在事务内留痕，绝不落 create 成功痕迹。
    write_history("screen", sid, "create", f"登记屏幕 {code}", user["username"])
    write_audit(user["username"], "screen.create", {"id": sid, "code": code})
    return {"id": sid, "code": code}


@router.patch("/{screen_id}")
def patch_screen(screen_id: int, body: dict, authorization: str | None = Header(default=None)):
    user = current_user(authorization)
    require_writer(user)
    with connect() as conn:
        row = conn.execute("SELECT * FROM screens WHERE id=?", (screen_id,)).fetchone()
        if not row:
            raise HTTPException(404, "屏幕不存在")
        status = require_screen_status(body.get("status", row["status"]))
        title = require_title(body.get("title", row["title"]), "屏幕标题")
        note = body.get("note", row["note"])
        conn.execute(
            "UPDATE screens SET title=?, status=?, note=? WHERE id=?",
            (title, status, note, screen_id),
        )
        conn.commit()
    write_history("screen", screen_id, "patch", f"屏幕状态={status}", user["username"])
    return {"ok": True}
