"""共享夹具：临时库、TestClient、真并发服务。

失败测（bug_scr_*.py）与冒烟测共用这里，避免各自复制夹具。
"""
from __future__ import annotations

import os
import socket
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

from app import app  # noqa: E402
from db import init_db  # noqa: E402


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    """每个用例一份干净的临时库；不改动 data/app.db（当班封存）。"""
    db_path = tmp_path / "app.db"
    monkeypatch.setattr("db.DB_PATH", db_path)
    monkeypatch.setattr("db.DATA", tmp_path)
    init_db()
    yield db_path


@pytest.fixture()
def api(fresh_db):
    with TestClient(app) as client:
        yield client


def login(client, username: str = "writer", password: str = "writer123") -> dict:
    r = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture()
def writer_headers(api):
    return login(api, "writer", "writer123")


@pytest.fixture()
def live_server(fresh_db):
    """真 uvicorn 服务：两个 HTTP 请求各自落在独立线程/连接上。"""
    import uvicorn

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    port = sock.getsockname()[1]

    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="error",
        lifespan="on",
        access_log=False,
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(
        target=server.run,
        kwargs={"sockets": [sock]},
        daemon=True,
    )
    thread.start()
    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.02)
    if not server.started:
        sock.close()
        raise RuntimeError("uvicorn 未能在 10s 内启动")
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()
