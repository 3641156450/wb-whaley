#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WorkBuddy 桌面操控 MCP 服务（打字控屏版，无语音、零第三方依赖）

给 WorkBuddy 补上 Skydive / DSH 那层「看屏幕 + 点鼠标 + 敲键盘」的能力。
输入沿用 WorkBuddy 对话框打字，不采集麦克风，不常驻监听键鼠。

依赖：Python 3.8+ 与 Pillow（本机已有；没有就 pip install Pillow）
启动：python desktop_mcp.py
配置：全部走环境变量（WBDESK_STATE_DIR / WBDESK_STOP_FLAG / WBDESK_TAKEOVER_PX / WBDESK_MAX_SHOT_WIDTH 等）

退出码：0 正常结束 / 2 配置或环境错误 / 3 未捕获异常
"""
import base64
import ctypes
import io
import json
import os
import sys
import time
import traceback
from ctypes import wintypes

try:
    from PIL import Image
except ImportError:
    sys.stderr.write("[ERROR] 缺少 Pillow，请先执行: pip install Pillow\n")
    sys.exit(2)

if os.name != "nt":
    sys.stderr.write("[ERROR] 本服务仅支持 Windows（user32 / gdi32）\n")
    sys.exit(2)

# ---------- 配置外置 ----------
HOME = os.path.expanduser("~")
STATE_DIR = os.environ.get("WBDESK_STATE_DIR", os.path.join(HOME, ".workbuddy", "desktop-mcp"))
SHOT_DIR = os.environ.get("WBDESK_SHOT_DIR", os.path.join(STATE_DIR, "shots"))
LOG_FILE = os.environ.get("WBDESK_LOG_FILE", os.path.join(STATE_DIR, "mcp.log"))
STOP_FLAG = os.environ.get("WBDESK_STOP_FLAG", os.path.join(STATE_DIR, "stop.flag"))
TAKEOVER_PX = int(os.environ.get("WBDESK_TAKEOVER_PX", "12"))
TAKEOVER_IDLE_SEC = float(os.environ.get("WBDESK_TAKEOVER_IDLE_SEC", "0.6"))
MAX_SHOT_WIDTH = int(os.environ.get("WBDESK_MAX_SHOT_WIDTH", "1280"))
ACTION_DELAY = float(os.environ.get("WBDESK_ACTION_DELAY", "0.03"))
LEVELS = {"DEBUG": 10, "INFO": 20, "WARN": 30, "ERROR": 40}
LOG_LEVEL = LEVELS.get(os.environ.get("WBDESK_LOG_LEVEL", "INFO").upper(), 20)

os.makedirs(STATE_DIR, exist_ok=True)
os.makedirs(SHOT_DIR, exist_ok=True)


def log(level, msg):
    if LEVELS[level] < LOG_LEVEL:
        return
    line = "[%s] %s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), level, msg)
    sys.stderr.write(line)
    sys.stderr.flush()
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


# ---------- Win32 接口 ----------
user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32
user32.SetProcessDPIAware()

ULONG_PTR = ctypes.c_size_t
WHEEL_DELTA = 120
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
SW_RESTORE = 9
MAX_PATH = 260


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG), ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG), ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL


def screen_size():
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def send_input(*inputs):
    arr = (INPUT * len(inputs))(*inputs)
    sent = user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
    if sent != len(inputs):
        raise RuntimeError("SendInput 只送出 %d/%d 个事件" % (sent, len(inputs)))


def mouse_event(flags, dx=0, dy=0, data=0):
    inp = INPUT(type=INPUT_MOUSE)
    inp.u.mi = MOUSEINPUT(dx=int(dx), dy=int(dy), mouseData=int(data), dwFlags=int(flags), time=0, dwExtraInfo=0)
    send_input(inp)


def key_event(vk=0, scan=0, flags=0):
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.u.ki = KEYBDINPUT(wVk=int(vk), wScan=int(scan), dwFlags=int(flags), time=0, dwExtraInfo=0)
    send_input(inp)


def get_cursor_pos():
    pt = POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def move_absolute(x, y):
    w, h = screen_size()
    mx = round(x * 65535 / max(w - 1, 1))
    my = round(y * 65535 / max(h - 1, 1))
    mouse_event(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, mx, my)


# ---------- 用户接管与停止闸 ----------
_last_agent_pos = get_cursor_pos()
_last_agent_at = time.monotonic()


def note_agent_action():
    global _last_agent_pos, _last_agent_at
    _last_agent_pos = get_cursor_pos()
    _last_agent_at = time.monotonic()


STATE_FILE = os.path.join(STATE_DIR, "state.json")


def sync_overlay(patch):
    """把执行状态写进 state.json，悬浮条通过 overlay_state.py 轮询读取。"""
    try:
        cur = {}
        if os.path.exists(STATE_FILE):
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                cur = json.load(f)
        cur.update(patch)
        cur["ok"] = True
        atomic_write(STATE_FILE, json.dumps(cur, ensure_ascii=False).encode("utf-8"))
    except (OSError, ValueError) as e:
        log("WARN", "同步悬浮条状态失败: %s" % e)


def tool_report_state(args):
    allowed = ("active", "connecting", "statusLabel", "text", "partialText",
               "turnStatus", "aiText", "canInterrupt", "question")
    patch = {k: args[k] for k in allowed if k in args}
    sync_overlay(patch)
    return {"content": [{"type": "text", "text": "overlay state updated: %s" % json.dumps(patch, ensure_ascii=False)}]}


def check_gates(allow_takeover=True):
    if os.path.exists(STOP_FLAG):
        try:
            os.remove(STOP_FLAG)
        except OSError:
            pass
        return "stopped: 检测到停止标记，已拦住本次动作并自动清除标记，后续动作可继续执行"
    if allow_takeover and TAKEOVER_PX > 0:
        cur = get_cursor_pos()
        if time.monotonic() - _last_agent_at > TAKEOVER_IDLE_SEC:
            dist = max(abs(cur[0] - _last_agent_pos[0]), abs(cur[1] - _last_agent_pos[1]))
            if dist > TAKEOVER_PX:
                note_agent_action()
                return "user_takeover: 鼠标已被用户移动 %d px，控制权已交还给用户；本次动作未执行" % dist
    return None


# ---------- 剪贴板 ----------
def clipboard_read_text():
    for attempt in range(3):
        if user32.OpenClipboard(0):
            break
        time.sleep(0.05 * (attempt + 1))
    else:
        return None
    try:
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return None
        p = kernel32.GlobalLock(h)
        if not p:
            return None
        try:
            return ctypes.wstring_at(p)
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def clipboard_write_text(text):
    data = (text + "\0").encode("utf-16-le")
    for attempt in range(3):
        if user32.OpenClipboard(0):
            break
        time.sleep(0.05 * (attempt + 1))
    else:
        raise RuntimeError("剪贴板被其他程序占用，重试 3 次仍失败")
    try:
        user32.EmptyClipboard()
        h = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not h:
            raise RuntimeError("GlobalAlloc 失败")
        p = kernel32.GlobalLock(h)
        if not p:
            raise RuntimeError("GlobalLock 失败")
        ctypes.memmove(p, data, len(data))
        kernel32.GlobalUnlock(h)
        if not user32.SetClipboardData(CF_UNICODETEXT, h):
            raise RuntimeError("SetClipboardData 失败")
    finally:
        user32.CloseClipboard()


# ---------- 键盘映射 ----------
VK = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "shift": 0x10, "ctrl": 0x11,
    "alt": 0x12, "esc": 0x1B, "escape": 0x1B, "space": 0x20, "pageup": 0x21,
    "pagedown": 0x22, "end": 0x23, "home": 0x24, "left": 0x25, "up": 0x26,
    "right": 0x27, "down": 0x28, "printscreen": 0x2C, "insert": 0x2D, "delete": 0x2E,
    "win": 0x5B, "capslock": 0x14, "numlock": 0x90, "scrolllock": 0x91,
}
for _i in range(1, 13):
    VK["f%d" % _i] = 0x6F + _i
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    VK[_c.lower()] = ord(_c)
for _c in "0123456789":
    VK[_c] = ord(_c)
for _c, _vk in {
    ";": 0xBA, "=": 0xBB, ",": 0xBC, "-": 0xBD, ".": 0xBE, "/": 0xBF,
    "`": 0xC0, "[": 0xDB, "\\": 0xDC, "]": 0xDD, "'": 0xDE,
}.items():
    VK[_c] = _vk


def press_combo(combo):
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    if not parts:
        raise ValueError("按键组合为空")
    mods = [p for p in parts[:-1] if p in ("ctrl", "alt", "shift", "win")]
    main = parts[-1]
    if main not in VK:
        raise ValueError("不支持的按键: %s" % main)
    for m in mods:
        key_event(VK[m])
    time.sleep(ACTION_DELAY)
    key_event(VK[main])
    time.sleep(ACTION_DELAY)
    key_event(VK[main], flags=KEYEVENTF_KEYUP)
    for m in reversed(mods):
        key_event(VK[m], flags=KEYEVENTF_KEYUP)


def type_unicode(text):
    for ch in text:
        code = ord(ch)
        if code < 0x10000:
            key_event(0, code, KEYEVENTF_UNICODE)
            key_event(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)
        else:
            # 代理对：UTF-16 两个码元
            pair = ch.encode("utf-16-le")
            u1 = pair[0] | (pair[1] << 8)
            u2 = pair[2] | (pair[3] << 8)
            for u in (u1, u2):
                key_event(0, u, KEYEVENTF_UNICODE)
                key_event(0, u, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)
        time.sleep(0.008)


# ---------- 工具实现 ----------
def grab_image(region=None):
    w, h = screen_size()
    if region:
        x, y, rw, rh = region
        if x < 0 or y < 0 or rw <= 0 or rh <= 0 or x + rw > w or y + rh > h:
            raise ValueError("截图区域超出屏幕范围")
    else:
        x, y, rw, rh = 0, 0, w, h
    hdc = user32.GetDC(0)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, rw, rh)
    try:
        gdi32.SelectObject(mem, bmp)
        if not gdi32.BitBlt(mem, 0, 0, rw, rh, hdc, x, y, 0x00CC0020):
            raise RuntimeError("BitBlt 截图失败")
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = rw
        bmi.bmiHeader.biHeight = -rh
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0
        buf = ctypes.create_string_buffer(rw * rh * 4)
        got = gdi32.GetDIBits(mem, bmp, 0, rh, buf, ctypes.byref(bmi), 0)
        if got != rh:
            raise RuntimeError("GetDIBits 只读到 %d/%d 行" % (got, rh))
        return Image.frombuffer("RGB", (rw, rh), buf.raw, "raw", "BGRX", 0, 1).copy()
    finally:
        gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(0, hdc)


def atomic_write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def tool_screenshot(args):
    region = args.get("region")
    img = grab_image(tuple(region) if region else None)
    scale = float(args.get("scale", 1.0))
    if scale <= 0 or scale > 2:
        raise ValueError("scale 必须在 (0, 2] 范围")
    if img.width > MAX_SHOT_WIDTH:
        scale = min(scale, MAX_SHOT_WIDTH / img.width)
    if scale != 1.0:
        img = img.resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    png = buf.getvalue()
    saved = None
    if args.get("save", False):
        fname = "shot_%s.png" % time.strftime("%Y%m%d_%H%M%S")
        saved = os.path.join(SHOT_DIR, fname)
        atomic_write(saved, png)
    return {
        "content": [
            {"type": "text", "text": json.dumps({
                "size": [img.width, img.height], "full_screen": screen_size(),
                "saved": saved, "bytes": len(png),
            }, ensure_ascii=False)},
            {"type": "image", "data": base64.b64encode(png).decode("ascii"), "mimeType": "image/png"},
        ]
    }


def tool_desktop_info(args):
    hwnd = user32.GetForegroundWindow()
    buf = ctypes.create_unicode_buffer(MAX_PATH)
    user32.GetWindowTextW(hwnd, buf, MAX_PATH)
    return {"content": [{"type": "text", "text": json.dumps({
        "screen": list(screen_size()), "cursor": list(get_cursor_pos()),
        "foreground_title": buf.value, "stop_flag": os.path.exists(STOP_FLAG),
        "state_dir": STATE_DIR,
    }, ensure_ascii=False)}]}


def tool_mouse_move(args):
    x, y = int(args["x"]), int(args["y"])
    w, h = screen_size()
    if not (0 <= x < w and 0 <= y < h):
        raise ValueError("坐标超出屏幕 %dx%d" % (w, h))
    move_absolute(x, y)
    time.sleep(ACTION_DELAY)
    note_agent_action()
    return {"content": [{"type": "text", "text": "moved to %d,%d" % (x, y)}]}


def tool_click(args):
    x, y = int(args["x"]), int(args["y"])
    clicks = int(args.get("clicks", 1))
    button = str(args.get("button", "left")).lower()
    flags_map = {
        "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
        "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
        "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
    }
    if button not in flags_map:
        raise ValueError("button 只支持 left / right / middle")
    if clicks < 1 or clicks > 5:
        raise ValueError("clicks 必须在 1..5")
    down, up = flags_map[button]
    w, h = screen_size()
    if not (0 <= x < w and 0 <= y < h):
        raise ValueError("坐标超出屏幕 %dx%d" % (w, h))
    move_absolute(x, y)
    time.sleep(ACTION_DELAY)
    for _ in range(clicks):
        mouse_event(down)
        time.sleep(ACTION_DELAY)
        mouse_event(up)
        time.sleep(0.05)
    note_agent_action()
    return {"content": [{"type": "text", "text": "%s click x%d at %d,%d" % (button, clicks, x, y)}]}


def tool_scroll(args):
    amount = int(args["amount"])
    if amount == 0 or abs(amount) > 30:
        raise ValueError("amount 为滚轮格数，范围 -30..30 且非 0")
    if "x" in args and "y" in args:
        sx, sy = int(args["x"]), int(args["y"])
        w, h = screen_size()
        if not (0 <= sx < w and 0 <= sy < h):
            raise ValueError("坐标超出屏幕 %dx%d" % (w, h))
        move_absolute(sx, sy)
        time.sleep(ACTION_DELAY)
    notches = abs(amount)
    direction = WHEEL_DELTA if amount > 0 else -WHEEL_DELTA
    for _ in range(notches):
        mouse_event(MOUSEEVENTF_WHEEL, data=direction)
        time.sleep(0.02)
    note_agent_action()
    return {"content": [{"type": "text", "text": "scrolled %d notches" % amount}]}


def tool_type_text(args):
    text = str(args["text"])
    if not text:
        raise ValueError("text 不能为空")
    method = str(args.get("method", "clipboard")).lower()
    if method not in ("clipboard", "unicode"):
        raise ValueError("method 只支持 clipboard / unicode")
    if method == "clipboard":
        old = clipboard_read_text()
        clipboard_write_text(text)
        try:
            press_combo("ctrl+v")
            time.sleep(max(0.15, min(0.6, len(text) / 500.0)))
        finally:
            if old is not None:
                try:
                    clipboard_write_text(old)
                except RuntimeError:
                    log("WARN", "剪贴板恢复失败，保留已粘贴文本")
    else:
        type_unicode(text)
    note_agent_action()
    return {"content": [{"type": "text", "text": "typed %d chars via %s" % (len(text), method)}]}


def tool_key(args):
    combo = str(args["key"])
    press_combo(combo)
    note_agent_action()
    return {"content": [{"type": "text", "text": "pressed %s" % combo}]}


def tool_window_list(args):
    kw = str(args.get("filter", "")).lower()
    items = []

    @WNDENUMPROC
    def cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(MAX_PATH)
        user32.GetWindowTextW(hwnd, buf, MAX_PATH)
        title = buf.value
        if title and (not kw or kw in title.lower()):
            r = RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            items.append({"title": title, "hwnd": int(hwnd),
                          "rect": [r.left, r.top, r.right - r.left, r.bottom - r.top]})
        return True

    user32.EnumWindows(cb, 0)
    return {"content": [{"type": "text", "text": json.dumps(items, ensure_ascii=False)}]}


def tool_window_focus(args):
    kw = str(args["title"]).lower()
    found = []

    @WNDENUMPROC
    def cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        buf = ctypes.create_unicode_buffer(MAX_PATH)
        user32.GetWindowTextW(hwnd, buf, MAX_PATH)
        if kw in buf.value.lower():
            found.append((hwnd, buf.value))
        return True

    user32.EnumWindows(cb, 0)
    if not found:
        raise ValueError("没有找到标题包含「%s」的窗口" % args["title"])
    hwnd, title = found[0]
    user32.ShowWindow(hwnd, SW_RESTORE)
    user32.SetForegroundWindow(hwnd)
    note_agent_action()
    return {"content": [{"type": "text", "text": "focused: %s" % title}]}


TOOLS = [
    {"name": "desktop_info", "description": "查看屏幕尺寸、鼠标位置和当前前台窗口标题；不触发接管检测。",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "screenshot", "description": "截取当前桌面（或指定区域），返回 PNG 图片给模型看。操作前后用来确认画面。",
     "inputSchema": {"type": "object", "properties": {
         "region": {"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4,
                    "description": "可选 [x, y, width, height]，不填则全屏"},
         "scale": {"type": "number", "description": "缩放倍率，默认自动压到宽 1280 以内", "default": 1.0},
         "save": {"type": "boolean", "description": "是否同时落盘存档", "default": False},
     }}},
    {"name": "mouse_move", "description": "把鼠标移到屏幕绝对坐标 (x, y)。",
     "inputSchema": {"type": "object", "required": ["x", "y"], "properties": {
         "x": {"type": "integer"}, "y": {"type": "integer"}}}},
    {"name": "click", "description": "在 (x, y) 点击鼠标，可指定左右键与连击次数。",
     "inputSchema": {"type": "object", "required": ["x", "y"], "properties": {
         "x": {"type": "integer"}, "y": {"type": "integer"},
         "button": {"type": "string", "enum": ["left", "right", "middle"], "default": "left"},
         "clicks": {"type": "integer", "minimum": 1, "maximum": 5, "default": 1}}}},
    {"name": "scroll", "description": "滚动鼠标滚轮，正数向上、负数向下；可选先移动到 (x, y)。",
     "inputSchema": {"type": "object", "required": ["amount"], "properties": {
         "amount": {"type": "integer", "description": "滚轮格数，正上负下"},
         "x": {"type": "integer"}, "y": {"type": "integer"}}}},
    {"name": "type_text", "description": "在当前焦点输入文字，支持中文。默认剪贴板粘贴并自动恢复原剪贴板；unicode 模式不碰剪贴板。",
     "inputSchema": {"type": "object", "required": ["text"], "properties": {
         "text": {"type": "string"},
         "method": {"type": "string", "enum": ["clipboard", "unicode"], "default": "clipboard"}}}},
    {"name": "key", "description": "按单键或组合键，例如 enter、esc、ctrl+c、alt+tab、f5。",
     "inputSchema": {"type": "object", "required": ["key"], "properties": {"key": {"type": "string"}}}},
    {"name": "window_list", "description": "列出可见窗口标题和位置，可按标题关键字过滤。",
     "inputSchema": {"type": "object", "properties": {"filter": {"type": "string"}}}},
    {"name": "window_focus", "description": "按标题子串激活窗口。",
     "inputSchema": {"type": "object", "required": ["title"], "properties": {"title": {"type": "string"}}}},
    {"name": "report_state", "description": "向置顶悬浮条同步当前状态：用户打字内容、执行状态、AI 回复摘要、是否可以点停止。",
     "inputSchema": {"type": "object", "properties": {
         "statusLabel": {"type": "string"}, "text": {"type": "string"},
         "aiText": {"type": "string"}, "turnStatus": {"type": "string", "enum": ["waiting", "running", "done", ""]},
         "canInterrupt": {"type": "boolean"}, "active": {"type": "boolean"},
     }}},
]

ACTION_TOOLS = {"mouse_move", "click", "scroll", "type_text", "key", "window_focus"}
HANDLERS = {
    "desktop_info": tool_desktop_info, "screenshot": tool_screenshot,
    "mouse_move": tool_mouse_move, "click": tool_click, "scroll": tool_scroll,
    "type_text": tool_type_text, "key": tool_key,
    "window_list": tool_window_list, "window_focus": tool_window_focus,
    "report_state": tool_report_state,
}


def rpc_result(rid, result):
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def rpc_error(rid, code, message):
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def handle(msg):
    rid = msg.get("id")
    method = msg.get("method")
    params = msg.get("params") or {}
    if method == "initialize":
        return rpc_result(rid, {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "workbuddy-desktop", "version": "1.0.0"},
        })
    if method == "notifications/initialized" or method.startswith("notifications/"):
        return None
    if method == "ping":
        return rpc_result(rid, {})
    if method == "tools/list":
        return rpc_result(rid, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if name not in HANDLERS:
            return rpc_error(rid, -32602, "未知工具: %s" % name)
        if name in ACTION_TOOLS:
            gate = check_gates()
            if gate:
                log("INFO", "闸口拦截 %s: %s" % (name, gate))
                if gate.startswith("stopped:"):
                    sync_overlay({"statusLabel": "已停止", "turnStatus": "done", "canInterrupt": False})
                return rpc_result(rid, {"content": [{"type": "text", "text": gate}], "isError": False})
        if name in ACTION_TOOLS:
            sync_overlay({"statusLabel": "正在执行 %s" % name, "turnStatus": "running", "canInterrupt": True})
        try:
            log("DEBUG", "执行 %s %s" % (name, {k: v for k, v in args.items() if k != "text"}))
            res = HANDLERS[name](args)
            if name in ACTION_TOOLS:
                # 动作之间让停止圆环保持可点，点一次写 stop.flag 拦住下一轮动作
                sync_overlay({"statusLabel": "就绪", "turnStatus": "waiting", "canInterrupt": True, "text": ""})
            return rpc_result(rid, res)
        except Exception as e:
            log("ERROR", "%s 失败: %s" % (name, e))
            if name in ACTION_TOOLS:
                sync_overlay({"statusLabel": "%s 失败" % name, "turnStatus": "waiting", "canInterrupt": True})
            return rpc_result(rid, {"content": [{"type": "text", "text": "%s 失败: %s" % (name, e)}], "isError": True})
    return rpc_error(rid, -32601, "不支持的方法: %s" % method)


def main():
    log("INFO", "desktop-mcp 启动，屏幕 %dx%d，状态目录 %s" % (screen_size()[0], screen_size()[1], STATE_DIR))
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as e:
            log("WARN", "非法 JSON 输入: %s" % e)
            sys.stdout.write(json.dumps(rpc_error(None, -32700, "解析失败"), ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue
        try:
            resp = handle(msg)
        except Exception:
            log("ERROR", "未捕获异常:\n%s" % traceback.format_exc())
            resp = rpc_error(msg.get("id"), -32603, "内部错误，详见 %s" % LOG_FILE)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    log("INFO", "desktop-mcp 正常退出")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
    except Exception:
        sys.stderr.write(traceback.format_exc())
        sys.exit(3)
