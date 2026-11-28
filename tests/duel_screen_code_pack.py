"""双请求争用脚本 duel_screen_code_pack。

两路并发同时抢「屏幕编码创建互斥」：同一编码、同一时刻、两个独立 HTTP 连接。
脚本只负责发令与收卷，不做裁决；裁决留给失败测（bug_scr_race.py）。

用法（独立命令行，便于人工复现争用）：
    python tests/duel_screen_code_pack.py --base-url http://127.0.0.1:8000 \
        --token tok-writer-writer --code scr_duel_probe
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import urllib.error
import urllib.request

PACK_VERSION = "duel_screen_code_pack/v1"


def _fire(base_url: str, token: str, payload: dict, barrier: threading.Barrier, slot: dict, tag: str) -> None:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/api/screens",
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        },
    )
    try:
        barrier.wait(timeout=10)
    except threading.BrokenBarrierError:
        slot[tag] = {"status": None, "body": {"detail": "起跑线破损"}}
        return
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            slot[tag] = {"status": resp.status, "body": json.loads(resp.read() or b"{}")}
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            parsed = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            parsed = {"raw": raw.decode("utf-8", "replace")}
        slot[tag] = {"status": exc.code, "body": parsed}
    except Exception as exc:  # 网络层失败也算一路结果
        slot[tag] = {"status": None, "body": {"detail": f"{type(exc).__name__}: {exc}"}}


def duel(base_url: str, token: str, code: str, title: str = "争用探针屏幕") -> dict:
    """同时发出两笔同编码创建，返回两路结果与包版本。"""
    payload = {
        "code": code,
        "title": title,
        "zone_code": "lobby_a",
        "resolution": "1920x1080",
        "status": "offline",
        "note": "duel",
    }
    barrier = threading.Barrier(2)
    slot: dict = {}
    threads = [
        threading.Thread(target=_fire, args=(base_url, token, payload, barrier, slot, f"lane{i + 1}"))
        for i in range(2)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    slot["pack"] = PACK_VERSION
    slot["code"] = code
    return slot


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="屏幕编码创建互斥·双路争用")
    ap.add_argument("--base-url", default="http://127.0.0.1:8000")
    ap.add_argument("--token", required=True)
    ap.add_argument("--code", default="scr_duel_probe")
    args = ap.parse_args(argv)
    result = duel(args.base_url, args.token, args.code)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    wins = [k for k in ("lane1", "lane2") if result.get(k, {}).get("status") == 200]
    return 0 if len(wins) <= 1 else 3


if __name__ == "__main__":
    sys.exit(main())
