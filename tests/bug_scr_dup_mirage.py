"""失败测乙 — 发布把双行屏幕当成单编码齐套（假绿）。

夹具：库中先存在同一屏幕编码的两行（模拟历史埋雷已造成的重复台账）。
正确性口径（乙路径/发布侧）：发布只挂单行；屏幕编码与发布外键须同事务跨表
联查账实；存在重码时整笔拒写，正式发布册零改，且败方不得拿到成功句。

当前缺陷：发布只按 screen_id 落库、不校验编码是否唯一 → 双行仍可上屏假绿。
本测见红。
"""
from __future__ import annotations

import sqlite3

import pytest

DUP_CODE = "scr_dupe_legacy"
ZONE_CODE = "lobby_a"


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _q(db_path, sql: str, params=()):
    conn = _connect(db_path)
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def _seed_legacy_duplicate(db_path: str) -> tuple[int, int]:
    """把同名编码写成两行：模拟修复前已发生的重码账实（历史遗留脏账）。

    不依赖具体护栏形态：若库上存在显式唯一索引则先摘除再写入；
    内联 UNIQUE 约束造出的自动索引无法摘除时，测试会在写入处明确报错。
    """
    conn = _connect(db_path)
    try:
        explicit = {
            r["name"]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='screens' "
                "AND sql IS NOT NULL"
            )
        }
        for name in explicit:
            conn.execute(f"DROP INDEX {name}")
        zone_id = conn.execute("SELECT id FROM zones WHERE code=?", (ZONE_CODE,)).fetchone()["id"]
        ids = []
        for title in ("重码屏幕·旧行A", "重码屏幕·旧行B"):
            cur = conn.execute(
                "INSERT INTO screens(code,title,zone_id,resolution,status,orientation,note) "
                "VALUES(?,?,?,?,?,?,?)",
                (DUP_CODE, title, zone_id, "1920x1080", "online", "landscape", "legacy"),
            )
            ids.append(cur.lastrowid)
        conn.commit()
        return ids[0], ids[1]
    finally:
        conn.close()


@pytest.fixture()
def 已有重码双行屏幕(fresh_db):
    a, b = _seed_legacy_duplicate(str(fresh_db))
    refs = {
        "playlist_id": _q(fresh_db, "SELECT id FROM playlists WHERE code='pl_lobby_day'")[0]["id"],
        "window_id": _q(fresh_db, "SELECT id FROM time_windows WHERE code='win_workday'")[0]["id"],
    }
    return {"db_path": fresh_db, "screen_ids": [a, b], **refs}


def _official_snapshot(db_path):
    return _q(db_path, "SELECT * FROM publications ORDER BY id")


def test_双行屏幕发布整笔拒写且正式发布册零改(api, writer_headers, 已有重码双行屏幕):
    fx = 已有重码双行屏幕
    before = _official_snapshot(fx["db_path"])

    r = api.post(
        "/api/publish/official",
        headers=writer_headers,
        json={
            "screen_id": fx["screen_ids"][0],
            "playlist_id": fx["playlist_id"],
            "window_id": fx["window_id"],
            "summary": "重码屏幕假绿探针",
        },
    )

    assert r.status_code == 409, (
        f"重码屏幕不得发布上屏（应 409），实际 {r.status_code}: {r.text}"
    )
    payload = r.json()
    for success_key in ("version", "path", "id"):
        assert success_key not in payload, f"败方不得返回成功字段 {success_key}: {payload}"

    assert _official_snapshot(fx["db_path"]) == before, "正式发布册必须零改"
    traces = _q(
        fx["db_path"],
        "SELECT * FROM change_history WHERE entity_kind='publication' AND action='code_conflict'",
    )
    assert traces, "发布侧冲突必须在变更历史留痕"


def test_双行屏幕升正影子同样拒写(fresh_db, api, writer_headers, 已有重码双行屏幕):
    fx = 已有重码双行屏幕
    conn = _connect(fx["db_path"])
    try:
        cur = conn.execute(
            "INSERT INTO publish_shadows(screen_id,playlist_id,window_id,layout_id,summary,"
            "status,created_at,created_by) VALUES(?,?,?,?,?,?,?,?)",
            (fx["screen_ids"][1], fx["playlist_id"], fx["window_id"], None,
             "重码影子草案", "open", 0.0, "writer"),
        )
        shadow_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()

    before = _official_snapshot(fx["db_path"])
    r = api.post(f"/api/publish/shadow/{shadow_id}/promote", headers=writer_headers, json={})
    assert r.status_code == 409, f"重码屏幕影子不得升正，实际 {r.status_code}: {r.text}"
    assert _official_snapshot(fx["db_path"]) == before
    shadow = _q(fx["db_path"], "SELECT status FROM publish_shadows WHERE id=?", (shadow_id,))
    assert shadow[0]["status"] == "open", "被拒的升正不得把影子标成 promoted"


def test_单行屏幕发布照常成功且只挂一行(api, writer_headers, fresh_db):
    sid = _q(fresh_db, "SELECT id FROM screens WHERE code='scr_lobby_side'")[0]["id"]
    pl = _q(fresh_db, "SELECT id FROM playlists WHERE code='pl_lift_loop'")[0]["id"]
    win = _q(fresh_db, "SELECT id FROM time_windows WHERE code='win_workday'")[0]["id"]

    r = api.post(
        "/api/publish/official",
        headers=writer_headers,
        json={"screen_id": sid, "playlist_id": pl, "window_id": win, "summary": "单行屏幕发布"},
    )
    assert r.status_code == 200, r.text

    rows = _q(
        fresh_db,
        "SELECT * FROM publications WHERE screen_id=? AND official=1",
        (sid,),
    )
    assert len(rows) == 1


def test_总览与分区页点名重码屏幕(api, writer_headers, 已有重码双行屏幕):
    """假灯须有异服务落点：创建/发布之外，总览与分区两处也必须看见账实不齐。"""
    fx = 已有重码双行屏幕
    dash = api.get("/api/dashboard", headers=writer_headers).json()
    assert dash["duplicate_screen_codes"] == 1, dash

    zones = api.get("/api/zones", headers=writer_headers).json()["items"]
    lobby = next(z for z in zones if z["code"] == ZONE_CODE)
    assert DUP_CODE in lobby["dup_screen_codes"], lobby
    assert lobby["screen_count"] == 4, "分区内：大堂主屏 + 大堂侧屏 + 两行重码"


def test_单行台账分区零重码(api, writer_headers, fresh_db):
    zones = api.get("/api/zones", headers=writer_headers).json()["items"]
    assert all(z["dup_screen_codes"] == [] for z in zones), zones
    assert api.get("/api/dashboard", headers=writer_headers).json()["duplicate_screen_codes"] == 0
