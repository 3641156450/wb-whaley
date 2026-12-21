#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""desktop_mcp.py 端到端自测：协议握手、工具清单、截图、停止闸、接管闸、输入校验。"""
import base64
import ctypes
import io
import json
import os
import subprocess
import sys
import time
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, "desktop_mcp.py")


def main():
    state = os.path.join(os.environ.get("TEMP", HERE), "wbd_desktop_selftest")
    env = dict(os.environ, WBDESK_LOG_LEVEL="WARN", WBDESK_STATE_DIR=state)
    proc = subprocess.Popen(
        [sys.executable, SERVER], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, encoding="utf-8", env=env, bufsize=1,
    )

    def call(obj):
        proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
        proc.stdin.flush()
        line = proc.stdout.readline()
        return json.loads(line) if line.strip() else None

    try:
        r = call({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        assert r["result"]["serverInfo"]["name"] == "workbuddy-desktop", r
        print("initialize OK", r["result"]["protocolVersion"])

        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        proc.stdin.flush()

        r = call({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tools = [t["name"] for t in r["result"]["tools"]]
        assert len(tools) == 10, tools
        print("tools/list OK", len(tools), ",".join(tools))

        r = call({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                  "params": {"name": "desktop_info", "arguments": {}}})
        info = json.loads(r["result"]["content"][0]["text"])
        print("desktop_info OK", info["screen"], "fg:", info["foreground_title"][:40])

        r = call({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                  "params": {"name": "screenshot", "arguments": {"save": True}}})
        assert not r["result"].get("isError"), r
        meta = json.loads(r["result"]["content"][0]["text"])
        img = Image.open(io.BytesIO(base64.b64decode(r["result"]["content"][1]["data"])))
        assert img.width <= 1280
        print("screenshot OK", img.size, meta["bytes"], "bytes, saved:", bool(meta["saved"]))

        r = call({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                  "params": {"name": "window_list", "arguments": {"filter": ""}}})
        wins = json.loads(r["result"]["content"][0]["text"])
        print("window_list OK", len(wins), "windows")

        flag = os.path.join(state, "stop.flag")
        open(flag, "w").close()
        r = call({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                  "params": {"name": "click", "arguments": {"x": 10, "y": 10}}})
        assert "stopped" in r["result"]["content"][0]["text"], r
        assert not os.path.exists(flag), "停止标记应被消费一次后自动清除"
        st = json.load(open(os.path.join(state, "state.json"), encoding="utf-8"))
        assert st["statusLabel"] == "已停止" and st["canInterrupt"] is False, st
        print("stop gate OK (consumed once, overlay state synced)")

        class PT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        u = ctypes.windll.user32
        old = PT()
        u.GetCursorPos(ctypes.byref(old))
        r = call({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                  "params": {"name": "mouse_move", "arguments": {"x": old.x, "y": old.y}}})
        assert "result" in r and "moved" in r["result"]["content"][0]["text"], r
        st = json.load(open(os.path.join(state, "state.json"), encoding="utf-8"))
        assert st["turnStatus"] == "waiting" and st["canInterrupt"] is True, st
        print("interrupt ring armed after action OK")
        u.SetCursorPos(old.x + 60, old.y + 40)
        time.sleep(0.8)
        r = call({"jsonrpc": "2.0", "id": 8, "method": "tools/call",
                  "params": {"name": "mouse_move", "arguments": {"x": 10, "y": 10}}})
        assert "user_takeover" in r["result"]["content"][0]["text"], r
        print("takeover gate OK")
        u.SetCursorPos(old.x, old.y)

        r = call({"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                  "params": {"name": "click", "arguments": {"x": 9999, "y": 9999}}})
        assert r["result"]["isError"] is True, r
        r = call({"jsonrpc": "2.0", "id": 10, "method": "tools/call",
                  "params": {"name": "scroll", "arguments": {"amount": 1, "x": 9999, "y": 9999}}})
        assert r["result"]["isError"] is True, r
        print("input validation OK (including scroll coords)")
        proc.stdin.close()
        code = proc.wait(timeout=5)
        print("exit code", code, "| stderr:", proc.stderr.read().strip()[:200])
        assert code == 0
    finally:
        if proc.poll() is None:
            proc.kill()


if __name__ == "__main__":
    main()
