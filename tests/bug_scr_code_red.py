"""失败测甲 — 屏幕创建口跳过「编码唯一」。

夹具：已有同编码再创建屏幕（正式屏幕册已有 scr_lobby_main，再发起第二笔同码创建）。

正确性口径（甲路径）：
  · 同编码第二笔**整笔拒写**；
  · 正式屏幕册**零增**，原行零改。
当前缺陷：创建口跳过唯一约束，第二笔仍写入正式屏幕册 → 本测见红。
"""
from __future__ import annotations

import sqlite3

import pytest

EXISTING = "scr_lobby_main"


def _q(db_path, sql: str, params=()):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


@pytest.fixture()
def 已有同编码再创建屏幕(fresh_db):
    """夹具「已有同编码再创建屏幕」。

    前提：正式屏幕册恰有一行 scr_lobby_main；
    载荷：第二笔同编码创建请求（不同标题/备注，便于识别是否被写入）。
    """
    rows = _q(fresh_db, "SELECT * FROM screens WHERE code=?", (EXISTING,))
    assert len(rows) == 1, "夹具前提：正式屏幕册应恰有一行同编码"
    payload = {
        "code": EXISTING,
        "title": "大堂主屏（重码第二笔）",
        "zone_code": "lobby_a",
        "resolution": "1920x1080",
        "status": "offline",
        "note": "second-write",
    }
    return {"db_path": fresh_db, "before": rows[0], "payload": payload}


def test_同编码第二笔整笔拒写且正式屏幕册零增(api, writer_headers, 已有同编码再创建屏幕):
    fx = 已有同编码再创建屏幕
    r = api.post("/api/screens", headers=writer_headers, json=fx["payload"])

    assert r.status_code == 409, (
        f"同编码第二笔必须整笔拒写（409），实际 {r.status_code}: {r.text}"
    )
    after = _q(fx["db_path"], "SELECT * FROM screens WHERE code=?", (EXISTING,))
    assert len(after) == 1, f"正式屏幕册零增，实际 {len(after)} 行"
    assert after[0] == fx["before"], "被拒的第二笔不得改动原屏幕行"


def test_顺序重码第二笔同样拒写(api, writer_headers, fresh_db):
    payload = {
        "code": "scr_seq_probe",
        "title": "顺序重码探针",
        "zone_code": "lobby_a",
        "resolution": "1920x1080",
        "status": "offline",
    }
    first = api.post("/api/screens", headers=writer_headers, json=payload)
    assert first.status_code == 200, first.text

    second = api.post("/api/screens", headers=writer_headers, json=payload)
    assert second.status_code == 409, (
        f"顺序重码第二笔必须拒写，实际 {second.status_code}: {second.text}"
    )
    rows = _q(fresh_db, "SELECT * FROM screens WHERE code=?", ("scr_seq_probe",))
    assert len(rows) == 1


def test_同编码拒写只留拒写留痕不留成功痕迹(api, writer_headers, 已有同编码再创建屏幕):
    fx = 已有同编码再创建屏幕
    r = api.post("/api/screens", headers=writer_headers, json=fx["payload"])
    assert r.status_code == 409, r.text

    traces = _q(
        fx["db_path"],
        "SELECT * FROM change_history WHERE entity_kind='screen' AND action='code_conflict'",
    )
    assert traces, "败方/拒写路径必须在变更历史留痕"

    success = _q(
        fx["db_path"],
        "SELECT * FROM change_history WHERE entity_kind='screen' AND action='create' "
        "AND detail LIKE ?",
        (f"%{EXISTING}%",),
    )
    assert success == [], "被拒的第二笔不得留下 create 成功痕迹"


def test_全新编码创建不受影响(api, writer_headers, fresh_db):
    r = api.post(
        "/api/screens",
        headers=writer_headers,
        json={
            "code": "scr_new_probe",
            "title": "全新屏幕探针",
            "zone_code": "lobby_a",
            "resolution": "1920x1080",
            "status": "offline",
        },
    )
    assert r.status_code == 200, r.text
    rows = _q(fresh_db, "SELECT * FROM screens WHERE code=?", ("scr_new_probe",))
    assert len(rows) == 1
