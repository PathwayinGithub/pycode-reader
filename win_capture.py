"""Windows global hotkey, foreground window/process inspection, drag detection, and Ctrl+C capture."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

from PyQt5.QtCore import QAbstractNativeEventFilter, QObject, QTimer, pyqtSignal
from PyQt5.QtWidgets import QApplication


user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WM_HOTKEY = 0x0312
WM_CLIPBOARDUPDATE = 0x031D

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002

VK_LBUTTON = 0x01
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_C = 0x43

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

ALLOWED_HOVER_APPS = {
    "antigravity.exe",
    "codex.exe",
    "code.exe",
    "code - insiders.exe",
    "cursor.exe",
    "windsurf.exe",
    "pycharm64.exe",
    "pycharm.exe",
    "idea64.exe",
    "matlab.exe",
    "sublime_text.exe",
    "notepad++.exe",
    "windowsterminal.exe",
    "wt.exe",
    "chrome.exe",
    "msedge.exe",
    "firefox.exe",
    "electron.exe",
    "zotero.exe",
    "sumatrapdf.exe",
    "acrobat.exe",
    "acrord32.exe",
    "foxitpdfreader.exe",
    "foxitreader.exe",
    "cajviewer.exe",
    "winword.exe",
    "wps.exe",
    "obsidian.exe",
    "typora.exe",
    "notion.exe",
}


ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("ki", KEYBDINPUT),
        ("mi", MOUSEINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("_union",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("_union", _INPUT_UNION),
    ]


user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wintypes.BOOL
user32.AddClipboardFormatListener.argtypes = [wintypes.HWND]
user32.AddClipboardFormatListener.restype = wintypes.BOOL
user32.RemoveClipboardFormatListener.argtypes = [wintypes.HWND]
user32.RemoveClipboardFormatListener.restype = wintypes.BOOL
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL


SPECIAL_VK_MAP: Dict[str, int] = {
    "SPACE": 0x20,
    "TAB": 0x09,
    "RETURN": 0x0D,
    "ENTER": 0x0D,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "BACKSPACE": 0x08,
    "DELETE": 0x2E,
    "INSERT": 0x2D,
    "HOME": 0x24,
    "END": 0x23,
    "PGUP": 0x21,
    "PGDN": 0x22,
    "UP": 0x26,
    "DOWN": 0x28,
    "LEFT": 0x25,
    "RIGHT": 0x27,
    "`": 0xC0,
    "TILDE": 0xC0,
    "-": 0xBD,
    "=": 0xBB,
    "[": 0xDB,
    "]": 0xDD,
    ";": 0xBA,
    "'": 0xDE,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
    "\\": 0xDC,
}
for _i in range(1, 13):
    SPECIAL_VK_MAP[f"F{_i}"] = 0x6F + _i


def parse_hotkey(hotkey_str: str) -> Tuple[int, int]:
    """Parse hotkey string like 'Alt+Q' or 'Ctrl+Shift+E' into (modifiers, vk)."""
    tokens = [t.strip().upper() for t in hotkey_str.split("+") if t.strip()]
    if not tokens:
        raise ValueError("快捷键不能为空")

    mods = MOD_NOREPEAT
    vk: Optional[int] = None
    for tok in tokens:
        if tok in ("ALT", "MENU"):
            mods |= MOD_ALT
        elif tok in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif tok == "SHIFT":
            mods |= MOD_SHIFT
        elif tok in ("WIN", "META", "SUPER"):
            mods |= MOD_WIN
        else:
            if tok in SPECIAL_VK_MAP:
                vk = SPECIAL_VK_MAP[tok]
            elif len(tok) == 1 and ("A" <= tok <= "Z" or "0" <= tok <= "9"):
                vk = ord(tok)
            else:
                raise ValueError(f"不支持的按键: {tok}")

    if vk is None:
        raise ValueError(f"快捷键缺少主键: {hotkey_str}")
    return mods, vk


def get_window_title(hwnd: int) -> str:
    if not hwnd:
        return ""
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def get_foreground_window_info() -> Tuple[int, str]:
    hwnd = int(user32.GetForegroundWindow() or 0)
    return hwnd, get_window_title(hwnd)


def get_window_rect(hwnd: int) -> Optional[Tuple[int, int, int, int]]:
    if not hwnd:
        return None
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return rect.left, rect.top, rect.right, rect.bottom


def get_cursor_pos() -> Tuple[int, int]:
    pt = wintypes.POINT()
    if user32.GetCursorPos(ctypes.byref(pt)):
        return int(pt.x), int(pt.y)
    return 100, 100


def get_process_name(hwnd: int) -> str:
    if not hwnd:
        return ""
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not hproc:
        return ""
    try:
        buf_len = wintypes.DWORD(512)
        buf = ctypes.create_unicode_buffer(512)
        if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(buf_len)):
            return Path(buf.value).name.lower()
    finally:
        kernel32.CloseHandle(hproc)
    return ""


def focus_window(hwnd: int) -> bool:
    if not hwnd:
        return False
    return bool(user32.SetForegroundWindow(hwnd))


def _is_key_down(vk: int) -> bool:
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def _wait_modifiers_released(timeout_s: float = 0.35) -> None:
    """Wait briefly until user releases hotkey modifiers so Ctrl+C is clean."""
    deadline = time.monotonic() + timeout_s
    watch = (VK_MENU, VK_SHIFT, VK_LWIN, VK_RWIN)
    while time.monotonic() < deadline:
        if not any(_is_key_down(vk) for vk in watch):
            break
        time.sleep(0.015)

    releases = []
    for vk in (VK_MENU, VK_SHIFT, VK_CONTROL):
        if _is_key_down(vk):
            continue
        inp = INPUT(type=INPUT_KEYBOARD)
        inp.ki = KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)
        releases.append(inp)
    if releases:
        arr = (INPUT * len(releases))(*releases)
        user32.SendInput(len(releases), arr, ctypes.sizeof(INPUT))


def _send_ctrl_c() -> None:
    seq = [
        (VK_CONTROL, 0),
        (VK_C, 0),
        (VK_C, KEYEVENTF_KEYUP),
        (VK_CONTROL, KEYEVENTF_KEYUP),
    ]
    inputs = (INPUT * len(seq))()
    for idx, (vk, flags) in enumerate(seq):
        inputs[idx].type = INPUT_KEYBOARD
        inputs[idx].ki = KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0)
    user32.SendInput(len(seq), inputs, ctypes.sizeof(INPUT))


@dataclass
class CapturedSelection:
    text: str
    window_title: str
    captured_fresh: bool
    cursor_x: int = 0
    cursor_y: int = 0


class WinGlobalInputManager(QObject):
    """Manages Win32 RegisterHotKey, double-Ctrl+C trigger, and safe drag-selection detection."""

    hotkey_triggered = pyqtSignal()
    double_copy_triggered = pyqtSignal(str, str, int, int)  # text, window_title, cx, cy
    drag_selection_detected = pyqtSignal(int, int, int, str)  # cx, cy, fg_hwnd, fg_title
    external_mouse_down = pyqtSignal(int, int)  # cx, cy

    def __init__(self, hwnd: int, own_hwnd_check: Callable[[int], bool]) -> None:
        super().__init__()
        self.hwnd = int(hwnd)
        self.own_hwnd_check = own_hwnd_check
        self.hotkey_id = 1001
        self._registered_hotkey = False
        self._clipboard_listener_installed = False
        self._double_copy_enabled = False
        self._double_copy_window_ms = 450
        self._hover_enabled = False
        self._hover_apps_only = True
        self._ignore_clipboard_until = 0.0
        self._last_copy_ts = 0.0
        self._last_copy_text = ""
        self._last_seq_num = int(user32.GetClipboardSequenceNumber())

        # Safe non-hook LBUTTON drag tracking state
        self._lbutton_was_down = False
        self._down_pos = (0, 0)
        self._down_ts = 0.0
        self._down_hwnd = 0

        self._drag_timer = QTimer(self)
        self._drag_timer.setInterval(35)
        self._drag_timer.timeout.connect(self._poll_mouse_drag)

        self._filter = _WinNativeEventFilter(self)
        app = QApplication.instance()
        if app is not None:
            app.installNativeEventFilter(self._filter)

    def install_clipboard_listener(self, enabled: bool, window_ms: int = 450) -> None:
        self._double_copy_enabled = enabled
        self._double_copy_window_ms = max(200, min(1200, int(window_ms)))
        if enabled and not self._clipboard_listener_installed:
            ok = user32.AddClipboardFormatListener(self.hwnd)
            self._clipboard_listener_installed = bool(ok)
        elif not enabled and self._clipboard_listener_installed:
            user32.RemoveClipboardFormatListener(self.hwnd)
            self._clipboard_listener_installed = False

    def configure_hover_detector(self, enabled: bool, apps_only: bool = True) -> None:
        self._hover_enabled = enabled
        self._hover_apps_only = apps_only
        self._lbutton_was_down = _is_key_down(VK_LBUTTON)
        if enabled and not self._drag_timer.isActive():
            self._drag_timer.start()
        elif not enabled and self._drag_timer.isActive():
            self._drag_timer.stop()

    def _poll_mouse_drag(self) -> None:
        is_down = _is_key_down(VK_LBUTTON)
        now = time.monotonic()

        if is_down and not self._lbutton_was_down:
            self._lbutton_was_down = True
            self._down_pos = get_cursor_pos()
            self._down_ts = now
            fg_hwnd, _ = get_foreground_window_info()
            self._down_hwnd = fg_hwnd
            if not (fg_hwnd and self.own_hwnd_check(fg_hwnd)):
                self.external_mouse_down.emit(self._down_pos[0], self._down_pos[1])
            return

        if not is_down and self._lbutton_was_down:
            self._lbutton_was_down = False
            if not self._hover_enabled:
                return
            up_pos = get_cursor_pos()
            elapsed = now - self._down_ts
            dist = math.hypot(up_pos[0] - self._down_pos[0], up_pos[1] - self._down_pos[1])
            if elapsed < 0.09 or elapsed > 6.5 or dist < 18:
                return

            fg_hwnd, fg_title = get_foreground_window_info()
            if not fg_hwnd or self.own_hwnd_check(fg_hwnd):
                return
            if self._down_hwnd and fg_hwnd != self._down_hwnd:
                return

            # Skip titlebar / tabbar / edge resize drags
            rect = get_window_rect(fg_hwnd)
            if rect:
                left, top, right, bottom = rect
                dx, dy = self._down_pos
                if dy <= top + 46:
                    return
                if dx <= left + 8 or dx >= right - 8 or dy >= bottom - 8:
                    return

            if self._hover_apps_only:
                proc_name = get_process_name(fg_hwnd)
                if proc_name and proc_name not in ALLOWED_HOVER_APPS:
                    return

            self.drag_selection_detected.emit(up_pos[0], up_pos[1], fg_hwnd, fg_title)

    def register_hotkey(self, hotkey_str: str) -> Tuple[bool, str]:
        self.unregister_hotkey()
        try:
            mods, vk = parse_hotkey(hotkey_str)
        except ValueError as exc:
            return False, str(exc)
        ok = bool(user32.RegisterHotKey(self.hwnd, self.hotkey_id, mods, vk))
        if not ok:
            err = ctypes.get_last_error()
            return False, f"快捷键 `{hotkey_str}` 注册失败（可能已被其他程序占用，WinErr={err}）"
        self._registered_hotkey = True
        return True, ""

    def unregister_hotkey(self) -> None:
        if self._registered_hotkey:
            user32.UnregisterHotKey(self.hwnd, self.hotkey_id)
            self._registered_hotkey = False

    def shutdown(self) -> None:
        self._drag_timer.stop()
        self.unregister_hotkey()
        if self._clipboard_listener_installed:
            user32.RemoveClipboardFormatListener(self.hwnd)
            self._clipboard_listener_installed = False

    def suppress_clipboard_events(self, duration_s: float = 0.5) -> None:
        self._ignore_clipboard_until = time.monotonic() + duration_s

    def on_clipboard_update(self) -> None:
        if not self._double_copy_enabled:
            return
        now = time.monotonic()
        if now < self._ignore_clipboard_until:
            return
        fg_hwnd, fg_title = get_foreground_window_info()
        if fg_hwnd and self.own_hwnd_check(fg_hwnd):
            return

        seq = int(user32.GetClipboardSequenceNumber())
        if seq == self._last_seq_num:
            return
        self._last_seq_num = seq

        cb = QApplication.clipboard()
        text = cb.text() if cb is not None else ""
        if not text or not text.strip():
            return

        delta_ms = (now - self._last_copy_ts) * 1000.0
        if (
            self._last_copy_ts > 0
            and delta_ms <= self._double_copy_window_ms
            and text == self._last_copy_text
        ):
            self._last_copy_ts = 0.0
            cx, cy = get_cursor_pos()
            self.double_copy_triggered.emit(text, fg_title, cx, cy)
        else:
            self._last_copy_ts = now
            self._last_copy_text = text

    def capture_selection_via_copy(self, target_hwnd: int = 0) -> CapturedSelection:
        """Send Ctrl+C to active/target window, read selection, and restore previous clipboard text."""
        cx, cy = get_cursor_pos()
        if target_hwnd:
            cur_fg, _ = get_foreground_window_info()
            if cur_fg != target_hwnd:
                focus_window(target_hwnd)
                time.sleep(0.05)
                QApplication.processEvents()

        _, fg_title = get_foreground_window_info()
        cb = QApplication.clipboard()
        prev_text = cb.text() if cb is not None else ""
        seq_before = int(user32.GetClipboardSequenceNumber())

        self.suppress_clipboard_events(0.9)
        _wait_modifiers_released(0.32)
        _send_ctrl_c()

        deadline = time.monotonic() + 0.42
        seq_changed = False
        while time.monotonic() < deadline:
            QApplication.processEvents()
            if int(user32.GetClipboardSequenceNumber()) != seq_before:
                seq_changed = True
                break
            time.sleep(0.015)

        if seq_changed:
            time.sleep(0.03)
            QApplication.processEvents()
            new_text = cb.text() if cb is not None else ""
            if prev_text and prev_text != new_text and cb is not None:
                self.suppress_clipboard_events(0.5)
                cb.setText(prev_text)
                self._last_seq_num = int(user32.GetClipboardSequenceNumber())
            return CapturedSelection(
                text=new_text,
                window_title=fg_title,
                captured_fresh=bool(new_text.strip()),
                cursor_x=cx,
                cursor_y=cy,
            )

        return CapturedSelection(
            text="",
            window_title=fg_title,
            captured_fresh=False,
            cursor_x=cx,
            cursor_y=cy,
        )


class _WinNativeEventFilter(QAbstractNativeEventFilter):
    def __init__(self, manager: WinGlobalInputManager) -> None:
        super().__init__()
        self.manager = manager

    def nativeEventFilter(self, event_type, message):
        if event_type in (b"windows_generic_MSG", "windows_generic_MSG"):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and int(msg.wParam) == self.manager.hotkey_id:
                    self.manager.hotkey_triggered.emit()
                    return True, 0
                if msg.message == WM_CLIPBOARDUPDATE:
                    self.manager.on_clipboard_update()
            except Exception:
                pass
        return False, 0
