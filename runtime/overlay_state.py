#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WorkBuddy 版悬浮条状态服务（移植自 dsh-whaley/lib/runtime.js 的 overlay 端点）

原版 runtime.js 依赖 DSH 的 Cordis webServer / agents / sessionController。
这里把那两个端点独立出来，用本地 HTTP 服务 + state.json 对接原版悬浮条
companion/WorkBuddyOverlay.cs，不再依赖 DSH 任何运行时。

协议（与原版逐字段一致）：
  GET  /api/voice-pilot/overlay/state    Header: X-Voice-Pilot-Token
  POST /api/voice-pilot/overlay/action   {"action":"interrupt"} 或 {"action":"answer",...}
  POST /api/voice-pilot/overlay/update   更新状态（供 MCP 侧调用）
"""
import argparse
import hmac
import http.server
import json
import os
import secrets
import sys
import threading
import time
import urllib.request
from urllib.parse import urlparse

HOME = os.path.expanduser("~")
STATE_DIR = os.environ.get("WBDESK_STATE_DIR", os.path.join(HOME, ".workbuddy", "desktop-mcp"))
OVERLAY_CFG = os.path.join(STATE_DIR, "overlay.json")
STATE_FILE = os.path.join(STATE_DIR, "state.json")
STOP_FLAG = os.path.join(STATE_DIR, "stop.flag")
ANSWER_FILE = os.path.join(STATE_DIR, "answer.json")
DEFAULT_STATE = {
    "ok": True, "active": False, "connecting": False,
    "statusLabel": "待机", "text": "", "partialText": "",
    "turnStatus": "", "aiText": "", "canInterrupt": False,
    "question": None,
}


def atomic_write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            out = dict(DEFAULT_STATE)
            out.update(data)
            out["ok"] = True
            return out
    except (OSError, ValueError):
        pass
    return dict(DEFAULT_STATE)


def write_state(patch):
    cur = read_state()
    cur.update(patch)
    cur["ok"] = True
    atomic_write(STATE_FILE, json.dumps(cur, ensure_ascii=False))
    return cur


def make_handler(token):
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            sys.stderr.write("[overlay_state] %s %s\n" % (self.command, self.path))

        def _authorized(self):
            supplied = self.headers.get("X-Voice-Pilot-Token", "")
            return hmac.compare_digest(supplied, token)

        def _send(self, code, obj):
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self, limit=100000):
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0 or length > limit:
                raise ValueError("请求体长度异常")
            return json.loads(self.rfile.read(length).decode("utf-8"))

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/api/voice-pilot/ping":
                return self._send(200, {"ok": True, "version": "workbuddy-1"})
            if path != "/api/voice-pilot/overlay/state":
                return self._send(404, {"ok": False, "error": "not found"})
            if not self._authorized():
                return self._send(403, {"ok": False})
            return self._send(200, read_state())

        def do_POST(self):
            path = urlparse(self.path).path
            if not self._authorized():
                return self._send(403, {"ok": False, "error": "forbidden"})
            try:
                body = self._read_json()
            except (ValueError, UnicodeDecodeError) as e:
                return self._send(400, {"ok": False, "error": str(e)})
            if path == "/api/voice-pilot/overlay/action":
                action = body.get("action")
                if action == "interrupt":
                    atomic_write(STOP_FLAG, "")
                    write_state({"statusLabel": "已请求停止", "canInterrupt": False, "turnStatus": "done"})
                    return self._send(200, {"ok": True})
                if action == "answer":
                    atomic_write(ANSWER_FILE, json.dumps(body, ensure_ascii=False))
                    write_state({"question": None, "statusLabel": "已答复"})
                    return self._send(200, {"ok": True})
                return self._send(400, {"ok": False, "error": "unknown action"})
            if path == "/api/voice-pilot/overlay/update":
                allowed = ("active", "connecting", "statusLabel", "text", "partialText",
                           "turnStatus", "aiText", "canInterrupt", "question")
                patch = {k: body[k] for k in allowed if k in body}
                write_state(patch)
                return self._send(200, {"ok": True})
            return self._send(404, {"ok": False, "error": "not found"})

    return Handler


def main():
    global STATE_DIR, OVERLAY_CFG, STATE_FILE, STOP_FLAG, ANSWER_FILE
    ap = argparse.ArgumentParser(description="WorkBuddy 悬浮条状态服务")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=0, help="0 表示自动分配空闲端口")
    ap.add_argument("--state-dir", default=STATE_DIR)
    args = ap.parse_args()

    STATE_DIR = os.path.abspath(args.state_dir)
    OVERLAY_CFG = os.path.join(STATE_DIR, "overlay.json")
    STATE_FILE = os.path.join(STATE_DIR, "state.json")
    STOP_FLAG = os.path.join(STATE_DIR, "stop.flag")
    ANSWER_FILE = os.path.join(STATE_DIR, "answer.json")
    os.makedirs(STATE_DIR, exist_ok=True)

    # 先清掉上次残留的配置，避免悬浮条读到已失效的旧端口
    try:
        os.remove(OVERLAY_CFG)
    except OSError:
        pass

    token = secrets.token_hex(24)
    server = http.server.ThreadingHTTPServer((args.host, args.port), make_handler(token))
    port = server.server_address[1]
    base_url = "http://%s:%d" % (args.host, port)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(base_url + "/api/voice-pilot/ping", timeout=2) as resp:
            if not json.loads(resp.read().decode("utf-8")).get("ok"):
                raise RuntimeError("自检返回异常")
    except Exception as e:
        server.shutdown()
        server.server_close()
        raise RuntimeError("状态服务自检失败: %s" % e)

    atomic_write(OVERLAY_CFG, json.dumps({"baseUrl": base_url, "token": token}, ensure_ascii=False))
    write_state({"statusLabel": "待机", "active": True, "turnStatus": "waiting", "canInterrupt": True})
    sys.stderr.write("[overlay_state] %s  overlay.json=%s\n" % (base_url, OVERLAY_CFG))
    try:
        thread.join()
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        server.server_close()
        try:
            os.remove(OVERLAY_CFG)
        except OSError:
            pass
        write_state({"statusLabel": "已退出", "active": False, "canInterrupt": False})
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        sys.stderr.write("[overlay_state] 启动失败: %s\n" % e)
        sys.exit(2)
