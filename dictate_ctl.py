#!/usr/bin/env python3
"""Ultra-lightweight CLI controller invoked by KDE Plasma global shortcuts."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SERVER_URL = "http://127.0.0.1:8795"


def _req(method: str, path: str, body: dict | None = None, timeout: float = 3.0) -> dict:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(f"{SERVER_URL}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _is_server_up() -> bool:
    try:
        _req("GET", "/api/health", timeout=0.6)
        return True
    except Exception:
        return False


def _ensure_server() -> None:
    if _is_server_up():
        return
    subprocess.Popen(
        [str(BASE_DIR / "scripts" / "start_server.sh")],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    for _ in range(30):
        time.sleep(0.2)
        if _is_server_up():
            return
    raise RuntimeError("Daemon başlatılamadı.")


def _ensure_popup_visible(command: str = "show") -> None:
    res = _req("POST", "/api/popup/command", {"command": command})
    if res.get("clients", 0) == 0:
        subprocess.Popen(
            [str(BASE_DIR / "scripts" / "run_popup.sh")],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Dictate Agent shortcut controller")
    parser.add_argument("action", choices=["toggle", "popup", "continue", "copy", "status"])
    args = parser.parse_args()

    _ensure_server()

    if args.action == "status":
        print(json.dumps(_req("GET", "/api/health"), indent=2, ensure_ascii=False))
        return 0

    if args.action == "popup":
        _ensure_popup_visible("toggle")
        return 0

    if args.action == "toggle":
        _ensure_popup_visible("show")
        res = _req("POST", "/api/dictate/toggle", timeout=120.0)
        print(json.dumps(res, ensure_ascii=False))
        return 0

    if args.action == "continue":
        _ensure_popup_visible("show")
        health = _req("GET", "/api/health")
        sid = health.get("active_session_id")
        q = f"?session_id={sid}" if sid else ""
        res = _req("POST", f"/api/dictate/start{q}")
        print(json.dumps(res, ensure_ascii=False))
        return 0

    if args.action == "copy":
        res = _req("POST", "/api/clipboard/copy", {})
        print(json.dumps(res, ensure_ascii=False))
        return 0

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except urllib.error.HTTPError as exc:
        print(f"HTTP Error {exc.code}: {exc.read().decode('utf-8', errors='replace')}", file=sys.stderr)
        sys.exit(1)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
