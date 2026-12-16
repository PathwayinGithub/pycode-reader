"""macOS global hotkey, foreground app/window inspection, drag detection, and Cmd+C capture."""

from __future__ import annotations

import math
import os
import subprocess
import time
from dataclasses import dataclass
from typing import Callable, Dict, Optional, Set, Tuple

from PyQt5.QtCore import QObject, QTimer, pyqtSignal
from PyQt5.QtWidgets import QApplication


ALLOWED_HOVER_APPS_MAC: Set[str] = {
    "antigravity",
    "codex",
    "code",
    "visual studio code",
    "visual studio code - insiders",
    "cursor",
    "windsurf",
    "pycharm",
    "intellij idea",
    "matlab",
    "sublime text",
    "terminal",
    "iterm2",
    "warp",
    "google chrome",
    "safari",
    "microsoft edge",
    "firefox",
    "arc",
    "zotero",
    "preview",
    "skim",
    "pdf expert",
    "adobe acrobat",
    "microsoft word",
    "wpsoffice",
    "obsidian",
    "typora",
    "notion",
    "electron",
}

SPECIAL_KEY_MAP: Dict[str, str] = {
    "SPACE": "<space>",
    "TAB": "<tab>",
    "RETURN": "<enter>",
    "ENTER": "<enter>",
    "ESC": "<esc>",
    "ESCAPE": "<esc>",
    "BACKSPACE": "<backspace>",
    "DELETE": "<delete>",
    "UP": "<up>",
    "DOWN": "<down>",
    "LEFT": "<left>",
    "RIGHT": "<right>",
}
for _i in range(1, 13):
    SPECIAL_KEY_MAP[f"F{_i}"] = f"<f{_i}>"


@dataclass
class CapturedSelection:
    text: str
    window_title: str
    captured_fresh: bool
    cursor_x: int = 0
    cursor_y: int = 0


def _to_pynput_hotkey(hotkey_str: str) -> str:
    tokens = [t.strip().upper() for t in hotkey_str.split("+") if t.strip()]
    if not tokens:
        raise ValueError("快捷键不能为空")
    parts = []
    main_key = None
    for tok in tokens:
        if tok in ("ALT", "OPT", "OPTION", "MENU"):
            parts.append("<alt>")
        elif tok in ("CTRL", "CONTROL"):
            parts.append("<ctrl>")
        elif tok == "SHIFT":
            parts.append("<shift>")
        elif tok in ("CMD", "COMMAND", "WIN", "META", "SUPER"):
            parts.append("<cmd>")
        elif tok in SPECIAL_KEY_MAP:
            main_key = SPECIAL_KEY_MAP[tok]
        elif len(tok) == 1 and ("A" <= tok <= "Z" or "0" <= tok <= "9"):
            main_key = tok.lower()
        else:
            raise ValueError(f"不支持的按键: {tok}")
    if not main_key:
        raise ValueError(f"快捷键缺少主键: {hotkey_str}")
    parts.append(main_key)
    return "+".join(parts)


def _get_pasteboard_change_count() -> Optional[int]:
    try:
        from AppKit import NSPasteboard

        return int(NSPasteboard.generalPasteboard().changeCount())
    except Exception:
        return None


def get_cursor_pos() -> Tuple[int, int]:
    try:
        from PyQt5.QtGui import QCursor

        pt = QCursor.pos()
        return int(pt.x()), int(pt.y())
    except Exception:
        return 200, 200


def get_foreground_app_info() -> Tuple[int, str, str]:
    """Return (pid, app_name_lower, combined_window_title) on macOS."""
    try:
        from AppKit import NSWorkspace

        front = NSWorkspace.sharedWorkspace().frontmostApplication()
        if front is not None:
            pid = int(front.processIdentifier())
            app_name = str(front.localizedName() or "")
            win_title = ""
            try:
                import Quartz

                options = (
                    Quartz.kCGWindowListOptionOnScreenOnly
                    | Quartz.kCGWindowListExcludeDesktopElements
                )
                wins = Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or []
                for w in wins:
                    if int(w.get("kCGWindowOwnerPID", -1)) == pid and int(w.get("kCGWindowLayer", 0)) == 0:
                        name = str(w.get("kCGWindowName") or "").strip()
                        if name:
                            win_title = name
                            break
            except Exception:
                pass
            combined = f"{win_title} - {app_name}".strip(" -") if win_title else app_name
            return pid, app_name.lower(), combined
    except Exception:
        pass

    # Fallback using osascript if PyObjC is not installed
    try:
        script = (
            'tell application "System Events"\n'
            'set frontApp to first application process whose frontmost is true\n'
            'set appName to name of frontApp\n'
            'set appPid to unix id of frontApp\n'
            'set winTitle to ""\n'
            'try\n'
            'set winTitle to name of front window of frontApp\n'
            'end try\n'
            'return (appPid as text) & "|||" & appName & "|||" & winTitle\n'
            'end tell'
        )
        res = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=1.0,
        )
        if res.returncode == 0 and "|||" in res.stdout:
            pid_s, app_name, win_title = res.stdout.strip().split("|||", 2)
            pid = int(pid_s)
            combined = f"{win_title} - {app_name}".strip(" -") if win_title else app_name
            return pid, app_name.lower(), combined
    except Exception:
        pass

    return 0, "", ""


def focus_pid(pid: int) -> bool:
    if not pid:
        return False
    try:
        from AppKit import NSApplicationActivateIgnoringOtherApps, NSRunningApplication

        app = NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid))
        if app is not None:
            return bool(app.activateWithOptions_(NSApplicationActivateIgnoringOtherApps))
    except Exception:
        pass
    try:
        subprocess.run(
            [
                "osascript",
                "-e",
                f'tell application "System Events" to set frontmost of (first process whose unix id is {int(pid)}) to true',
            ],
            capture_output=True,
            timeout=1.0,
        )
        return True
    except Exception:
        return False


def _send_cmd_c() -> bool:
    try:
        from pynput.keyboard import Controller, Key

        kb = Controller()
        with kb.pressed(Key.cmd):
            kb.tap("c")
        return True
    except Exception:
        pass
    try:
        res = subprocess.run(
            ["osascript", "-e", 'tell application "System Events" to keystroke "c" using {command down}'],
            capture_output=True,
            timeout=1.2,
        )
        return res.returncode == 0
    except Exception:
        return False


class MacGlobalInputManager(QObject):
    """Cross-platform compatible input manager for macOS."""

    hotkey_triggered = pyqtSignal()
    double_copy_triggered = pyqtSignal(str, str, int, int)  # text, window_title, cx, cy
    drag_selection_detected = pyqtSignal(int, int, int, str)  # cx, cy, target_pid, win_title
    external_mouse_down = pyqtSignal(int, int)  # cx, cy

    _raw_hotkey = pyqtSignal()
    _raw_drag = pyqtSignal(int, int, int, str)
    _raw_mouse_down = pyqtSignal(int, int)

    def __init__(self, hwnd: int = 0, own_hwnd_check: Optional[Callable[[int], bool]] = None) -> None:
        super().__init__()
        self.own_pid = os.getpid()
        self.own_hwnd_check = own_hwnd_check or (lambda h: False)

        self._hotkey_listener = None
        self._mouse_listener = None
        self._double_copy_enabled = False
        self._double_copy_window_ms = 450
        self._hover_enabled = False
        self._hover_apps_only = True
        self._ignore_clipboard_until = 0.0
        self._last_copy_ts = 0.0
        self._last_copy_text = ""
        self._last_change_count = _get_pasteboard_change_count()
        self._last_cb_text = ""

        # Drag state for pynput mouse thread
        self._down_pos = (0, 0)
        self._down_ts = 0.0
        self._down_pid = 0
        self._is_down = False

        self._raw_hotkey.connect(self.hotkey_triggered.emit)
        self._raw_drag.connect(self.drag_selection_detected.emit)
        self._raw_mouse_down.connect(self.external_mouse_down.emit)

        self._cb_timer = QTimer(self)
        self._cb_timer.setInterval(130)
        self._cb_timer.timeout.connect(self._poll_clipboard)

    def install_clipboard_listener(self, enabled: bool, window_ms: int = 450) -> None:
        self._double_copy_enabled = enabled
        self._double_copy_window_ms = max(200, min(1400, int(window_ms)))
        self._last_change_count = _get_pasteboard_change_count()
        cb = QApplication.clipboard()
        self._last_cb_text = cb.text() if cb is not None else ""
        if enabled and not self._cb_timer.isActive():
            self._cb_timer.start()
        elif not enabled and self._cb_timer.isActive():
            self._cb_timer.stop()

    def _poll_clipboard(self) -> None:
        if not self._double_copy_enabled:
            return
        now = time.monotonic()
        if now < self._ignore_clipboard_until:
            return

        cc = _get_pasteboard_change_count()
        cb = QApplication.clipboard()
        text = cb.text() if cb is not None else ""

        if cc is not None:
            if cc == self._last_change_count:
                return
            self._last_change_count = cc
        else:
            if not text or text == self._last_cb_text:
                return
        self._last_cb_text = text

        if not text or not text.strip():
            return
        pid, _, win_title = get_foreground_app_info()
        if pid == self.own_pid:
            return

        delta_ms = (now - self._last_copy_ts) * 1000.0
        if (
            self._last_copy_ts > 0
            and delta_ms <= self._double_copy_window_ms
            and text == self._last_copy_text
        ):
            self._last_copy_ts = 0.0
            cx, cy = get_cursor_pos()
            self.double_copy_triggered.emit(text, win_title, cx, cy)
        else:
            self._last_copy_ts = now
            self._last_copy_text = text

    def configure_hover_detector(self, enabled: bool, apps_only: bool = True) -> None:
        self._hover_enabled = enabled
        self._hover_apps_only = apps_only
        if enabled and self._mouse_listener is None:
            self._start_mouse_listener()
        elif not enabled and self._mouse_listener is not None:
            self._stop_mouse_listener()

    def _start_mouse_listener(self) -> None:
        try:
            from pynput import mouse

            def on_click(x, y, button, pressed):
                if button != mouse.Button.left:
                    return
                now = time.monotonic()
                ix, iy = int(x), int(y)
                if pressed:
                    self._is_down = True
                    self._down_pos = (ix, iy)
                    self._down_ts = now
                    pid, _, _ = get_foreground_app_info()
                    self._down_pid = pid
                    if pid != self.own_pid:
                        self._raw_mouse_down.emit(ix, iy)
                else:
                    if not self._is_down:
                        return
                    self._is_down = False
                    if not self._hover_enabled:
                        return
                    elapsed = now - self._down_ts
                    dist = math.hypot(ix - self._down_pos[0], iy - self._down_pos[1])
                    if elapsed < 0.09 or elapsed > 6.5 or dist < 18:
                        return
                    # Skip macOS global menu bar area
                    if self._down_pos[1] <= 32:
                        return
                    pid, app_name, win_title = get_foreground_app_info()
                    if not pid or pid == self.own_pid:
                        return
                    if self._down_pid and pid != self._down_pid:
                        return
                    if self._hover_apps_only and app_name:
                        if app_name not in ALLOWED_HOVER_APPS_MAC:
                            return
                    self._raw_drag.emit(ix, iy, pid, win_title)

            listener = mouse.Listener(on_click=on_click)
            listener.daemon = True
            listener.start()
            self._mouse_listener = listener
        except Exception:
            self._mouse_listener = None

    def _stop_mouse_listener(self) -> None:
        if self._mouse_listener is not None:
            try:
                self._mouse_listener.stop()
            except Exception:
                pass
            self._mouse_listener = None

    def register_hotkey(self, hotkey_str: str) -> Tuple[bool, str]:
        self.unregister_hotkey()
        try:
            combo = _to_pynput_hotkey(hotkey_str)
        except ValueError as exc:
            return False, str(exc)

        try:
            from pynput import keyboard

            def on_trigger():
                self._raw_hotkey.emit()

            hk = keyboard.GlobalHotKeys({combo: on_trigger})
            hk.daemon = True
            hk.start()
            self._hotkey_listener = hk
            return True, ""
        except ImportError:
            return False, "macOS 全局快捷键需要安装 `pynput`（仍可使用双击 Cmd+C 触发）"
        except Exception as exc:
            return (
                False,
                f"快捷键 `{hotkey_str}` 注册失败（请在 系统设置 → 隐私与安全性 → 辅助功能 中授权终端/Python，或使用双击 Cmd+C）：{exc}",
            )

    def unregister_hotkey(self) -> None:
        if self._hotkey_listener is not None:
            try:
                self._hotkey_listener.stop()
            except Exception:
                pass
            self._hotkey_listener = None

    def shutdown(self) -> None:
        self._cb_timer.stop()
        self.unregister_hotkey()
        self._stop_mouse_listener()

    def suppress_clipboard_events(self, duration_s: float = 0.6) -> None:
        self._ignore_clipboard_until = time.monotonic() + duration_s

    def capture_selection_via_copy(self, target_hwnd: int = 0) -> CapturedSelection:
        """Focus target app if needed, send Cmd+C, read selection, and restore previous clipboard text."""
        cx, cy = get_cursor_pos()
        if target_hwnd:
            cur_pid, _, _ = get_foreground_app_info()
            if cur_pid != target_hwnd:
                focus_pid(target_hwnd)
                time.sleep(0.08)
                QApplication.processEvents()

        _, _, win_title = get_foreground_app_info()
        cb = QApplication.clipboard()
        prev_text = cb.text() if cb is not None else ""
        cc_before = _get_pasteboard_change_count()

        self.suppress_clipboard_events(1.0)
        # Brief delay so user releases hotkey modifiers before Cmd+C
        time.sleep(0.03 if target_hwnd else 0.22)
        _send_cmd_c()

        deadline = time.monotonic() + 0.50
        changed = False
        while time.monotonic() < deadline:
            QApplication.processEvents()
            cc_now = _get_pasteboard_change_count()
            if cc_before is not None and cc_now is not None:
                if cc_now != cc_before:
                    changed = True
                    break
            elif cb is not None and cb.text() != prev_text and cb.text().strip():
                changed = True
                break
            time.sleep(0.02)

        if changed:
            time.sleep(0.04)
            QApplication.processEvents()
            new_text = cb.text() if cb is not None else ""
            if prev_text and prev_text != new_text and cb is not None:
                self.suppress_clipboard_events(0.6)
                cb.setText(prev_text)
                self._last_change_count = _get_pasteboard_change_count()
                self._last_cb_text = prev_text
            return CapturedSelection(
                text=new_text,
                window_title=win_title,
                captured_fresh=bool(new_text.strip()),
                cursor_x=cx,
                cursor_y=cy,
            )

        return CapturedSelection(
            text="",
            window_title=win_title,
            captured_fresh=False,
            cursor_x=cx,
            cursor_y=cy,
        )
