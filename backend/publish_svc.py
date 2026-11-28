"""发布上屏（正式事务 vs 影子升正 空桩可扩展）。"""
from __future__ import annotations

import sqlite3
import time
from fastapi import APIRouter, Header, HTTPException

from audit_svc import write_audit, write_history
from auth import current_user, require_writer
from db import connect, rows_to_list
from locks import acquire, release
from policies import assert_playlist_ready, assert_screen_online, assert_window_open
from validators import require_positive_int, require_title

router = APIRouter(prefix="/api/publish", tags=["publish"])


@router.get("/official")
def list_official(authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        rows = rows_to_list(
            conn.execute(
                """
                SELECT p.*, s.code screen_code, s.title screen_title,
                       pl.code playlist_code, w.code window_code
                FROM publications p
                JOIN screens s ON s.id=p.screen_id
                JOIN playlists pl ON pl.id=p.playlist_id
                JOIN time_windows w ON w.id=p.window_id
                WHERE p.official=1
                ORDER BY p.id DESC
                """
            ).fetchall()
        )
    return {"items": rows}


@router.get("/shadows")
def list_shadows(authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        rows = rows_to_list(
            conn.execute(
                """
                SELECT sh.*, s.code screen_code, pl.code playlist_code, w.code window_code
                FROM publish_shadows sh
                JOIN screens s ON s.id=sh.screen_id
                JOIN playlists pl ON pl.id=sh.playlist_id
                JOIN time_windows w ON w.id=sh.window_id
                ORDER BY sh.id DESC
                """
            ).fetchall()
        )
    return {"items": rows}


def _load_refs(conn, screen_id, playlist_id, window_id):
    screen = conn.execute("SELECT * FROM screens WHERE id=?", (screen_id,)).fetchone()
    playlist = conn.execute("SELECT * FROM playlists WHERE id=?", (playlist_id,)).fetchone()
    window = conn.execute("SELECT * FROM time_windows WHERE id=?", (window_id,)).fetchone()
    if not screen or not playlist or not window:
        raise HTTPException(404, "屏幕/清单/时段窗不存在")
    assert_screen_online(screen["status"])
    assert_playlist_ready(playlist["status"])
    assert_window_open(window["status"])
    return screen, playlist, window


def assert_screen_code_unique(conn, screen: sqlite3.Row, actor: str) -> None:
    """发布前的账实联查：屏幕编码在正式台账必须恰一行。

    BUGFIX-07：修复前创建口放过重码，发布侧又只按 screen_id 落库，于是双行同码
    屏幕仍可上屏，账面「单编码齐套」成假绿。这里把屏幕编码唯一性与发布外键放在
    **同一事务**里联查：编码不唯一即整笔拒写，正式发布册零改，只留痕。
    """
    code = screen["code"]
    dup = conn.execute(
        "SELECT COUNT(*) c FROM screens WHERE code=?", (code,)
    ).fetchone()["c"]
    if dup == 1:
        return
    write_history(
        "publication",
        0,
        "code_conflict",
        f"拒写发布：屏幕编码 {code} 在台账出现 {dup} 行，账实不齐",
        actor,
        conn=conn,
    )
    raise HTTPException(409, f"屏幕编码账实不齐（{code} 共 {dup} 行），禁止发布")


@router.post("/official")
def publish_official(body: dict, authorization: str | None = Header(default=None)):
    """甲路径：同事务写入正式发布并升版本。"""
    user = current_user(authorization)
    require_writer(user)
    screen_id = require_positive_int(body.get("screen_id"), "屏幕编号")
    playlist_id = require_positive_int(body.get("playlist_id"), "清单编号")
    window_id = require_positive_int(body.get("window_id"), "时段编号")
    summary = require_title(body.get("summary") or "正式发布", "发布摘要")
    layout_id = body.get("layout_id")
    lock_key = f"publish:{screen_id}"
    acquire(lock_key, user["username"])
    try:
        # BEGIN IMMEDIATE：编码账实联查与正式发布写入同事务，避免查后插入之间被改写。
        with connect(isolation_level=None) as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                screen, _, _ = _load_refs(conn, screen_id, playlist_id, window_id)
                assert_screen_code_unique(conn, screen, user["username"])
                prev = conn.execute(
                    "SELECT version FROM publications WHERE screen_id=? AND official=1",
                    (screen_id,),
                ).fetchone()
                version = (prev["version"] + 1) if prev else 1
                conn.execute("DELETE FROM publications WHERE screen_id=? AND official=1", (screen_id,))
                cur = conn.execute(
                    "INSERT INTO publications(screen_id,playlist_id,window_id,layout_id,version,summary,status,official,published_at,published_by) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        screen_id,
                        playlist_id,
                        window_id,
                        layout_id,
                        version,
                        summary,
                        "published",
                        1,
                        time.time(),
                        user["username"],
                    ),
                )
                pid = cur.lastrowid
                conn.commit()
            except Exception:
                if conn.in_transaction:
                    conn.rollback()
                raise
        write_history("publication", pid, "publish_official", summary, user["username"])
        write_audit(user["username"], "publish.official", {"id": pid, "version": version})
        return {"id": pid, "version": version, "path": "official"}
    finally:
        release(lock_key, user["username"])


@router.post("/shadow")
def create_shadow(body: dict, authorization: str | None = Header(default=None)):
    """乙路径第一步：只写影子草案，正式区零改。"""
    user = current_user(authorization)
    require_writer(user)
    screen_id = require_positive_int(body.get("screen_id"), "屏幕编号")
    playlist_id = require_positive_int(body.get("playlist_id"), "清单编号")
    window_id = require_positive_int(body.get("window_id"), "时段编号")
    summary = require_title(body.get("summary") or "影子发布草案", "发布摘要")
    layout_id = body.get("layout_id")
    with connect(isolation_level=None) as conn:
        try:
            conn.execute("BEGIN IMMEDIATE")
            screen, _, _ = _load_refs(conn, screen_id, playlist_id, window_id)
            assert_screen_code_unique(conn, screen, user["username"])
            cur = conn.execute(
                "INSERT INTO publish_shadows(screen_id,playlist_id,window_id,layout_id,summary,status,created_at,created_by) VALUES(?,?,?,?,?,?,?,?)",
                (
                    screen_id,
                    playlist_id,
                    window_id,
                    layout_id,
                    summary,
                    "open",
                    time.time(),
                    user["username"],
                ),
            )
            sid = cur.lastrowid
            conn.commit()
        except Exception:
            if conn.in_transaction:
                conn.rollback()
            raise
    write_history("publish_shadow", sid, "create", summary, user["username"])
    return {"id": sid, "path": "shadow", "status": "open"}


@router.post("/shadow/{shadow_id}/promote")
def promote_shadow(shadow_id: int, authorization: str | None = Header(default=None)):
    """乙路径升正：原子落正式区。"""
    user = current_user(authorization)
    require_writer(user)
    with connect() as conn:
        sh = conn.execute("SELECT * FROM publish_shadows WHERE id=?", (shadow_id,)).fetchone()
        if not sh:
            raise HTTPException(404, "影子不存在")
        if sh["status"] != "open":
            raise HTTPException(409, "影子不可升正")
        screen_id = sh["screen_id"]
    lock_key = f"publish:{screen_id}"
    acquire(lock_key, user["username"])
    try:
        with connect(isolation_level=None) as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                sh = conn.execute("SELECT * FROM publish_shadows WHERE id=?", (shadow_id,)).fetchone()
                if not sh or sh["status"] != "open":
                    raise HTTPException(409, "影子不可升正")
                screen, _, _ = _load_refs(conn, sh["screen_id"], sh["playlist_id"], sh["window_id"])
                assert_screen_code_unique(conn, screen, user["username"])
                prev = conn.execute(
                    "SELECT version FROM publications WHERE screen_id=? AND official=1",
                    (sh["screen_id"],),
                ).fetchone()
                version = (prev["version"] + 1) if prev else 1
                conn.execute("DELETE FROM publications WHERE screen_id=? AND official=1", (sh["screen_id"],))
                cur = conn.execute(
                    "INSERT INTO publications(screen_id,playlist_id,window_id,layout_id,version,summary,status,official,published_at,published_by) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        sh["screen_id"],
                        sh["playlist_id"],
                        sh["window_id"],
                        sh["layout_id"],
                        version,
                        sh["summary"],
                        "published",
                        1,
                        time.time(),
                        user["username"],
                    ),
                )
                pid = cur.lastrowid
                conn.execute(
                    "UPDATE publish_shadows SET status='promoted' WHERE id=?",
                    (shadow_id,),
                )
                conn.commit()
            except Exception:
                if conn.in_transaction:
                    conn.rollback()
                raise
        write_history("publication", pid, "promote_shadow", f"升正影子 {shadow_id}", user["username"])
        write_audit(user["username"], "publish.promote", {"shadow_id": shadow_id, "id": pid})
        return {"id": pid, "version": version, "path": "shadow_promote"}
    finally:
        release(lock_key, user["username"])
