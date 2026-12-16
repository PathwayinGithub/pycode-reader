"""Main entry point for PyCode Reader (Youdao-style popup, hover badge, tray app, global hotkey)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PyQt5.QtNetwork import QLocalServer, QLocalSocket
from PyQt5.QtWidgets import QAction, QApplication, QMenu, QSystemTrayIcon, QWidget

from storage import AppConfig, ReaderStorage
from ui_panel import COPY_KEY_LABEL, HoverBadgeWidget, ReaderPanel

if sys.platform == "win32":
    from win_capture import WinGlobalInputManager as PlatformInputManager
elif sys.platform == "darwin":
    from mac_capture import MacGlobalInputManager as PlatformInputManager
else:
    from mac_capture import MacGlobalInputManager as PlatformInputManager


INSTANCE_SERVER_NAME = "PyCodeReader_SingleInstance_v1"


def create_app_icon() -> QIcon:
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor("#161b22"))
    painter.setPen(QColor("#58a6ff"))
    painter.drawRoundedRect(3, 3, 58, 58, 14, 14)

    font = QFont("Menlo" if sys.platform == "darwin" else "Consolas", 23, QFont.Bold)
    painter.setFont(font)
    painter.setPen(QColor("#79c0ff"))
    painter.drawText(pix.rect(), Qt.AlignCenter, "Py?")
    painter.end()
    return QIcon(pix)


def notify_existing_instance() -> bool:
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE_SERVER_NAME)
    if sock.waitForConnected(250):
        sock.write(b"SHOW")
        sock.flush()
        sock.waitForBytesWritten(250)
        sock.disconnectFromServer()
        return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="PyCode Reader sidecar assistant")
    parser.add_argument("--minimized", action="store_true", help="Start hidden in system tray")
    parser.add_argument("--project", type=str, default="", help="Initial project directory to bind")
    args = parser.parse_args()

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    if notify_existing_instance():
        return 0

    icon = create_app_icon()
    app.setWindowIcon(icon)

    cfg = AppConfig.load()
    if args.project and Path(args.project).is_dir():
        cfg.add_recent_project(args.project)
        cfg.save()

    storage = ReaderStorage()
    panel = ReaderPanel(cfg, storage)
    hover_badge = HoverBadgeWidget()
    hover_badge.set_scene_mode(cfg.scene_mode)

    # Dedicated hidden message window so HWND never changes when panel toggles flags
    msg_win = QWidget()
    msg_hwnd = int(msg_win.winId())

    def is_own_hwnd(h: int) -> bool:
        if panel.isVisible() and int(panel.winId()) == int(h):
            return True
        if hover_badge.isVisible() and int(hover_badge.winId()) == int(h):
            return True
        return False

    input_mgr = PlatformInputManager(hwnd=msg_hwnd, own_hwnd_check=is_own_hwnd)

    def apply_input_settings() -> None:
        ok, err = input_mgr.register_hotkey(cfg.hotkey)
        if not ok:
            panel.lbl_status.setText(f"⚠️ {err}")
        input_mgr.install_clipboard_listener(
            cfg.double_copy_trigger,
            cfg.double_copy_window_ms,
        )
        input_mgr.configure_hover_detector(
            cfg.hover_badge_enabled,
            cfg.hover_apps_only,
        )

    def handle_hotkey() -> None:
        hover_badge.hide()
        captured = input_mgr.capture_selection_via_copy()
        anchor = (captured.cursor_x, captured.cursor_y)
        if captured.captured_fresh:
            panel.explain_selection(
                captured.text,
                window_title=captured.window_title,
                anchor_pos=anchor,
            )
        else:
            panel.notify_capture_empty(captured.window_title, anchor_pos=anchor)

    def handle_double_copy(text: str, win_title: str, cx: int, cy: int) -> None:
        hover_badge.hide()
        panel.explain_selection(text, window_title=win_title, anchor_pos=(cx, cy))

    def handle_drag_detected(cx: int, cy: int, fg_hwnd: int, fg_title: str) -> None:
        if panel.isVisible() and panel.geometry().contains(cx, cy):
            return
        hover_badge.show_near(cx, cy, fg_hwnd, fg_title)

    def handle_external_mouse_down(cx: int, cy: int) -> None:
        if hover_badge.isVisible() and not hover_badge.geometry().contains(cx, cy):
            hover_badge.hide()

    def handle_hover_badge_clicked(target_hwnd: int, win_title: str, cx: int, cy: int) -> None:
        captured = input_mgr.capture_selection_via_copy(target_hwnd=target_hwnd)
        if captured.captured_fresh:
            panel.explain_selection(
                captured.text,
                window_title=captured.window_title or win_title,
                anchor_pos=(cx, cy),
            )
        else:
            panel.notify_capture_empty(win_title, anchor_pos=(cx, cy))

    input_mgr.hotkey_triggered.connect(handle_hotkey)
    input_mgr.double_copy_triggered.connect(handle_double_copy)
    input_mgr.drag_selection_detected.connect(handle_drag_detected)
    input_mgr.external_mouse_down.connect(handle_external_mouse_down)
    hover_badge.triggered.connect(handle_hover_badge_clicked)
    panel.config_updated.connect(apply_input_settings)

    # Single-instance listener
    QLocalServer.removeServer(INSTANCE_SERVER_NAME)
    server = QLocalServer()
    server.listen(INSTANCE_SERVER_NAME)

    def on_new_conn() -> None:
        conn = server.nextPendingConnection()
        if conn:
            conn.waitForReadyRead(200)
            conn.close()
            panel.show_and_focus()

    server.newConnection.connect(on_new_conn)

    # System tray icon
    tray = QSystemTrayIcon(icon, app)
    tray.setToolTip(f"PyCode Reader (划词浮标 / {cfg.hotkey})")
    tray_menu = QMenu()

    act_show = QAction("显示弹窗", tray_menu)
    act_show.triggered.connect(lambda: panel.show_and_focus())
    tray_menu.addAction(act_show)

    tray_menu.addSeparator()
    act_mode_code = QAction("模式：代码精读 (Python / MATLAB)", tray_menu)
    act_mode_code.setCheckable(True)
    act_mode_paper = QAction("模式：文献精读 (学术翻译 + 术语)", tray_menu)
    act_mode_paper.setCheckable(True)

    def sync_tray_scene(mode: str) -> None:
        hover_badge.set_scene_mode(mode)
        act_mode_code.setChecked(mode != "paper")
        act_mode_paper.setChecked(mode == "paper")

    act_mode_code.triggered.connect(lambda: panel.set_scene_mode("code", rerun_current=False))
    act_mode_paper.triggered.connect(lambda: panel.set_scene_mode("paper", rerun_current=False))
    tray_menu.addAction(act_mode_code)
    tray_menu.addAction(act_mode_paper)
    sync_tray_scene(cfg.scene_mode)
    panel.scene_mode_changed.connect(sync_tray_scene)
    tray_menu.addSeparator()

    act_hover = QAction("启用鼠标划词浮标", tray_menu)
    act_hover.setCheckable(True)
    act_hover.setChecked(cfg.hover_badge_enabled)

    def toggle_hover_from_tray() -> None:
        cfg.hover_badge_enabled = act_hover.isChecked()
        cfg.save()
        apply_input_settings()

    act_hover.triggered.connect(toggle_hover_from_tray)
    tray_menu.addAction(act_hover)

    act_clip = QAction("解释当前剪贴板代码", tray_menu)
    act_clip.triggered.connect(lambda: (panel.show_and_focus(), panel._explain_current_clipboard()))
    tray_menu.addAction(act_clip)

    act_settings = QAction("设置...", tray_menu)
    act_settings.triggered.connect(lambda: (panel.show_and_focus(), panel.open_settings()))
    tray_menu.addAction(act_settings)

    tray_menu.addSeparator()
    act_quit = QAction("退出 PyCode Reader", tray_menu)

    def do_quit() -> None:
        panel.save_geometry_to_config()
        hover_badge.hide()
        input_mgr.shutdown()
        server.close()
        tray.hide()
        app.quit()

    act_quit.triggered.connect(do_quit)
    tray_menu.addAction(act_quit)

    panel.config_updated.connect(lambda: act_hover.setChecked(cfg.hover_badge_enabled))
    apply_input_settings()

    tray.setContextMenu(tray_menu)
    tray.activated.connect(
        lambda reason: panel.show_and_focus()
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick)
        else None
    )
    tray.show()

    if not args.minimized:
        panel.show_and_focus()
    else:
        tray.showMessage(
            "PyCode Reader 已在后台运行",
            f"鼠标划词后点击浮标，或按 {cfg.hotkey} / 双击 {COPY_KEY_LABEL} 即可弹出解释卡片。",
            QSystemTrayIcon.Information,
            2500,
        )

    ret = app.exec_()
    input_mgr.shutdown()
    return ret


if __name__ == "__main__":
    raise SystemExit(main())
