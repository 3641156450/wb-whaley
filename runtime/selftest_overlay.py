#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""overlay_state.py 端到端自测：鉴权、状态读写、停止与答复动作。"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, "overlay_state.py")
STATE = os.path.join(os.environ.get("TEMP", HERE), "wbd_overlay_selftest")


def request(base, path, token=None, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(base + path, data=data, method="POST" if data else "GET")
    req.add_header("Content-Type", "application/json; charset=utf-8")
    if token:
        req.add_header("X-Voice-Pilot-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def main():
    for name in ("overlay.json", "state.json", "stop.flag", "answer.json"):
        try:
            os.remove(os.path.join(STATE, name))
        except OSError:
            pass
    proc = subprocess.Popen([sys.executable, SERVER, "--port", "0", "--state-dir", STATE],
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        cfg = None
        for _ in range(40):
            p = os.path.join(STATE, "overlay.json")
            if os.path.exists(p):
                try:
                    cfg = json.load(open(p, encoding="utf-8"))
                    break
                except (OSError, ValueError):
                    pass
            time.sleep(0.1)
        assert cfg, "overlay.json 未生成: " + proc.stderr.read()
        base, token = cfg["baseUrl"], cfg["token"]
        print("overlay.json OK", base)

        code, r = request(base, "/api/voice-pilot/overlay/state")
        assert code == 403, code
        print("auth reject OK", code)

        code, r = request(base, "/api/voice-pilot/overlay/state", token)
        assert code == 200 and r["ok"] is True and r["statusLabel"] == "待机", r
        print("state GET OK", r["statusLabel"])

        code, r = request(base, "/api/voice-pilot/overlay/update", token,
                          {"statusLabel": "正在执行 click", "turnStatus": "running", "canInterrupt": True,
                           "text": "打开设置", "aiText": "已定位按钮"})
        assert code == 200 and r["ok"], r
        code, st = request(base, "/api/voice-pilot/overlay/state", token)
        assert st["statusLabel"] == "正在执行 click" and st["text"] == "打开设置", st
        print("state UPDATE OK", st["statusLabel"], st["turnStatus"])

        code, r = request(base, "/api/voice-pilot/overlay/action", token, {"action": "interrupt"})
        assert code == 200 and os.path.exists(os.path.join(STATE, "stop.flag")), r
        code, st = request(base, "/api/voice-pilot/overlay/state", token)
        assert st["statusLabel"] == "已请求停止" and st["canInterrupt"] is False and st["turnStatus"] == "done", st
        print("interrupt action OK (stop.flag written, overlay state synced)")
        os.remove(os.path.join(STATE, "stop.flag"))

        code, r = request(base, "/api/voice-pilot/overlay/action", token,
                          {"action": "answer", "choice": "approve"})
        assert code == 200 and os.path.exists(os.path.join(STATE, "answer.json")), r
        print("answer action OK")
        proc.terminate()
        proc.wait(timeout=3)
        print("exit OK")
    finally:
        if proc.poll() is None:
            proc.kill()


if __name__ == "__main__":
    main()
