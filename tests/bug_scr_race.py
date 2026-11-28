"""争用失败测 — 双路并发抢「屏幕编码创建互斥」只准单成。

夹具：真实 uvicorn + 两个独立 HTTP 连接，用 duel_screen_code_pack 同步发令。
正确性口径（争用）：双路同编码创建**至多一路成功**；败方不落正式屏幕册、
不留成功句，只留痕；正式屏幕册该编码恰一行。
当前缺陷：创建口无互斥，双路齐成 → 本测见红。
"""
from __future__ import annotations

import sqlite3
import sys
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from duel_screen_code_pack import PACK_VERSION, duel  # noqa: E402


def _q(db_path, sql: str, params=()):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _token(base_url: str) -> str:
    req = urllib.request.Request(
        f"{base_url}/api/auth/login",
        data=b'{"username":"writer","password":"writer123"}',
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        import json as _json
        return _json.loads(resp.read())["token"]


def test_双路并发抢屏幕编码创建互斥双成即红(live_server, fresh_db):
    token = _token(live_server)
    result = duel(live_server, token, "scr_duel_probe")

    assert result["pack"] == PACK_VERSION
    lanes = [result["lane1"], result["lane2"]]
    wins = [lane for lane in lanes if lane["status"] == 200]
    losses = [lane for lane in lanes if lane["status"] != 200]

    assert len(wins) == 1, (
        "双路并发抢同一屏幕编码必须恰好一路成功，"
        f"实际成功 {len(wins)} 路: {lanes}"
    )
    for loser in losses:
        assert loser["status"] == 409, (
            f"败方须以 409 拒写，实际 {loser['status']}: {loser['body']}"
        )
        assert "version" not in loser["body"] and "path" not in loser["body"], (
            f"败方不得返回成功句: {loser['body']}"
        )

    rows = _q(fresh_db, "SELECT * FROM screens WHERE code='scr_duel_probe'")
    assert len(rows) == 1, f"正式屏幕册该编码必须恰一行，实际 {len(rows)} 行"

    conflicts = _q(
        fresh_db,
        "SELECT * FROM change_history WHERE entity_kind='screen' AND action='code_conflict'",
    )
    assert conflicts, "争用败方必须只留痕（code_conflict）"


def test_双路并发多轮仍只单成(live_server, fresh_db):
    token = _token(live_server)
    for rnd in range(4):
        code = f"scr_duel_r{rnd}"
        result = duel(live_server, token, code)
        wins = [result[k] for k in ("lane1", "lane2") if result[k]["status"] == 200]
        assert len(wins) == 1, f"第 {rnd} 轮出现 {len(wins)} 路成功: {result}"
        rows = _q(fresh_db, "SELECT * FROM screens WHERE code=?", (code,))
        assert len(rows) == 1, f"第 {rnd} 轮正式屏幕册该编码 {len(rows)} 行"
