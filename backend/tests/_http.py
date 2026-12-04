"""共享核验工具：标准库 HTTP 调用，不引入额外依赖。

运行前先启动后端（默认 http://127.0.0.1:8000），可用 WORKBENCH_BASE 覆盖地址。
建议用独立数据库启动：WORKBENCH_DB=runtime/check.sqlite3 ./run.sh
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("WORKBENCH_BASE", "http://127.0.0.1:8000") + "/api"
PASS: list[str] = []
FAIL: list[str] = []


def call(method: str, path: str, body=None, raw: bool = False):
    safe_path = urllib.parse.quote(path, safe="/?&=:")
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    req = urllib.request.Request(
        BASE + safe_path, data=data, method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req) as resp:
            payload = resp.read()
            return resp.status, (payload if raw else json.loads(payload.decode()))
    except urllib.error.HTTPError as exc:
        payload = exc.read()
        return exc.code, (payload if raw else json.loads(payload.decode()))


def action(module: str, entry_id: int, act: str):
    return call("POST", f"/{module}/{entry_id}/actions", {"action": act})


def create(module: str, values: dict):
    return call("POST", f"/{module}", {"values": values})


def check(name: str, cond: bool, detail="") -> None:
    (PASS if cond else FAIL).append(name)
    print(("  ✓ " if cond else "  ✗ ") + name + ("" if cond else f" -> {detail}"))


def report() -> None:
    print(f"\n通过 {len(PASS)} 项，失败 {len(FAIL)} 项")
    if FAIL:
        print("失败项：", FAIL)
        raise SystemExit(1)
    print("全部核验通过")
