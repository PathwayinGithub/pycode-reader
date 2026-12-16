"""PyQt5 Youdao-style hover badge, frameless cursor popup card, expandable workspace, and settings."""

from __future__ import annotations

import html
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import markdown as md_lib
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import PythonLexer, TextLexer, get_lexer_by_name

from PyQt5.QtCore import QEvent, QPoint, Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QDragEnterEvent, QDropEvent, QFont, QKeySequence, QMouseEvent
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QShortcut,
    QSizeGrip,
    QSlider,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from llm_backends import (
    AGY_SUGGESTED_MODELS,
    CODEX_SUGGESTED_MODELS,
    build_explain_prompt,
    build_followup_prompt,
    find_agy_executable,
    find_codex_executable,
    get_active_model_name,
    stream_explain,
)
from py_context import CodeContext, build_code_context, build_paper_context
from storage import AppConfig, ReaderStorage


IS_MAC = sys.platform == "darwin"
COPY_KEY_LABEL = "Cmd+C" if IS_MAC else "Ctrl+C"
UI_FONT_STACK = '"PingFang SC", "Microsoft YaHei UI", "Helvetica Neue", "Segoe UI", sans-serif'
MONO_FONT_STACK = 'Menlo, Monaco, Consolas, "Cascadia Code", monospace'

_PYGMENTS_FORMATTER = HtmlFormatter(noclasses=True, style="monokai", nowrap=False)
_CODE_BLOCK_RE = re.compile(
    r'<pre><code(?:\s+class="language-([^"]*)")?>(.*?)</code></pre>',
    flags=re.DOTALL,
)

DARK_QSS = """
QWidget {
    color: #e6edf3;
    font-family: __UI_FONT_STACK__;
    font-size: 13px;
}
QFrame#PopupCard {
    background-color: #0d1117;
    border: 1px solid #30363d;
    border-radius: 10px;
}
QDialog {
    background-color: #0d1117;
}
QWidget#TitleBar {
    background-color: #161b22;
    border-top-left-radius: 10px;
    border-top-right-radius: 10px;
    border-bottom: 1px solid #262c36;
}
QLineEdit, QPlainTextEdit, QComboBox, QListWidget {
    background-color: #161b22;
    color: #e6edf3;
    border: 1px solid #30363d;
    border-radius: 6px;
    padding: 4px 8px;
    selection-background-color: #1f6feb;
}
QComboBox::drop-down {
    border: none;
    width: 18px;
}
QPushButton {
    background-color: #21262d;
    color: #e6edf3;
    border: 1px solid #30363d;
    border-radius: 6px;
    padding: 4px 9px;
}
QPushButton:hover {
    background-color: #30363d;
    border-color: #8b949e;
}
QPushButton:pressed {
    background-color: #161b22;
}
QPushButton:checked {
    background-color: #1f6feb;
    border-color: #58a6ff;
    color: #ffffff;
}
QPushButton#IconBtn {
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 2px 6px;
    font-size: 13px;
}
QPushButton#IconBtn:hover {
    background-color: #30363d;
}
QPushButton#IconBtn:checked {
    background-color: #1f6feb;
    border-color: #58a6ff;
    color: #ffffff;
}
QPushButton#PrimaryBtn {
    background-color: #238636;
    border-color: #2ea043;
    color: #ffffff;
    font-weight: bold;
}
QPushButton#PrimaryBtn:hover {
    background-color: #2ea043;
}
QPushButton#DangerBtn {
    background-color: #8e2323;
    border-color: #b62324;
    color: #ffffff;
}
QTabWidget::pane {
    border: 1px solid #30363d;
    border-radius: 6px;
    background-color: #0d1117;
    top: -1px;
}
QTabBar::tab {
    background-color: #161b22;
    color: #8b949e;
    border: 1px solid #30363d;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 5px 12px;
    margin-right: 3px;
}
QTabBar::tab:selected {
    background-color: #0d1117;
    color: #58a6ff;
    font-weight: bold;
}
QTextBrowser {
    background-color: #0d1117;
    color: #e6edf3;
    border: none;
    padding: 4px;
}
QGroupBox {
    border: 1px solid #30363d;
    border-radius: 6px;
    margin-top: 10px;
    padding-top: 10px;
    font-weight: bold;
    color: #79c0ff;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}
QScrollBar:vertical {
    background: #0d1117;
    width: 7px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background: #30363d;
    border-radius: 3px;
    min-height: 20px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0;
}
""".replace("__UI_FONT_STACK__", UI_FONT_STACK)


def _highlight_code_html(code_text: str, lang: str = "python") -> str:
    try:
        lexer = get_lexer_by_name(lang) if lang else PythonLexer()
    except Exception:
        lexer = TextLexer()
    highlighted = highlight(code_text, lexer, _PYGMENTS_FORMATTER)
    highlighted = highlighted.replace(
        '<div class="highlight"',
        '<div style="background:#161b22;border:1px solid #30363d;border-radius:6px;padding:6px 9px;margin:4px 0;overflow-x:auto;"',
    )
    highlighted = highlighted.replace(
        "<pre>",
        f'<pre style="margin:0;font-family:{MONO_FONT_STACK};font-size:12px;line-height:1.42;white-space:pre-wrap;">',
    )
    return highlighted


def render_markdown_body(md_text: str) -> str:
    if not md_text:
        return ""
    raw_html = md_lib.markdown(
        md_text,
        extensions=["fenced_code", "tables", "sane_lists"],
    )

    def _repl(match: re.Match) -> str:
        lang = (match.group(1) or "python").strip()
        code_raw = html.unescape(match.group(2))
        return _highlight_code_html(code_raw.rstrip("\n"), lang)

    return _CODE_BLOCK_RE.sub(_repl, raw_html)


def wrap_html_document(body_html: str) -> str:
    return f"""
    <html>
    <head>
    <style>
        body {{
            color: #e6edf3;
            font-family: {UI_FONT_STACK};
            font-size: 13px;
            line-height: 1.58;
        }}
        h1, h2, h3, h4 {{
            color: #79c0ff;
            margin-top: 10px;
            margin-bottom: 4px;
        }}
        h3 {{ font-size: 13.8px; border-bottom: 1px solid #21262d; padding-bottom: 2px; }}
        h4 {{ font-size: 13px; color: #a5d6ff; }}
        p {{ margin: 4px 0; }}
        ul, ol {{ margin: 3px 0 6px 16px; padding-left: 5px; }}
        li {{ margin: 2px 0; }}
        code {{
            background-color: #1f242c;
            color: #79c0ff;
            padding: 1px 4px;
            border-radius: 4px;
            font-family: {MONO_FONT_STACK};
            font-size: 12px;
        }}
        blockquote {{
            border-left: 3px solid #388bfd;
            margin: 5px 0;
            padding: 3px 8px;
            background-color: #161b22;
            color: #adbac7;
        }}
        table {{
            border-collapse: collapse;
            margin: 6px 0;
            width: 100%;
        }}
        th, td {{
            border: 1px solid #30363d;
            padding: 4px 6px;
            text-align: left;
        }}
        th {{ background-color: #161b22; color: #79c0ff; }}
        hr {{ border: none; border-top: 1px solid #30363d; margin: 8px 0; }}
        strong {{ color: #f0f6fc; }}
        a {{ color: #58a6ff; text-decoration: none; }}
    </style>
    </head>
    <body>{body_html}</body>
    </html>
    """


def render_markdown_html(md_text: str) -> str:
    if not md_text:
        return ""
    return wrap_html_document(render_markdown_body(md_text))


def clamp_pos_to_screen(x: int, y: int, width: int, height: int) -> Tuple[int, int]:
    """Place popup smoothly near cursor while keeping it completely inside monitor bounds."""
    screen = QApplication.screenAt(QPoint(x, y)) or QApplication.primaryScreen()
    if not screen:
        return x + 12, y + 16
    geo = screen.availableGeometry()
    px = x + 12
    py = y + 18
    if px + width > geo.right() - 8:
        px = max(geo.left() + 8, x - width - 12)
    if py + height > geo.bottom() - 8:
        py = max(geo.top() + 8, y - height - 14)
    px = max(geo.left() + 8, min(px, geo.right() - width - 8))
    py = max(geo.top() + 8, min(py, geo.bottom() - height - 8))
    return px, py


def _render_paper_quote_html(text: str) -> str:
    safe = html.escape(text.strip()).replace("\n", "<br>")
    return (
        f"<div style='color:#d2dce6;font-family:{UI_FONT_STACK};"
        "font-size:12.5px;line-height:1.48;padding:3px 6px;'>"
        f"{safe}</div>"
    )


class HoverBadgeWidget(QWidget):
    """Tiny non-activating floating button shown beside cursor after drag-selecting text."""

    triggered = pyqtSignal(int, str, int, int)  # target_hwnd/pid, window_title, cx, cy

    def __init__(self) -> None:
        super().__init__()
        self._target_hwnd = 0
        self._window_title = ""
        self._anchor_x = 0
        self._anchor_y = 0
        self._scene_mode = "code"

        base_flag = Qt.ToolTip if IS_MAC else Qt.Tool
        self.setWindowFlags(
            base_flag
            | Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.btn = QPushButton("Py/M 释")
        self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.setFocusPolicy(Qt.NoFocus)
        self._apply_style()
        self.btn.clicked.connect(self._on_clicked)
        lay.addWidget(self.btn)
        self.adjustSize()

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

    def _apply_style(self) -> None:
        if self._scene_mode == "paper":
            self.btn.setText("文献 译")
            border = "#2ea043"
            fg = "#7ee787"
            hover_bg = "#238636"
        else:
            self.btn.setText("Py/M 释")
            border = "#388bfd"
            fg = "#79c0ff"
            hover_bg = "#1f6feb"
        self.btn.setStyleSheet(
            f"""
            QPushButton {{
                background-color: #161b22;
                color: {fg};
                border: 1.5px solid {border};
                border-radius: 13px;
                padding: 4px 10px;
                font-family: {UI_FONT_STACK};
                font-size: 12px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {hover_bg};
                color: #ffffff;
                border-color: {fg};
            }}
            """
        )
        self.adjustSize()

    def set_scene_mode(self, mode: str) -> None:
        self._scene_mode = "paper" if mode == "paper" else "code"
        self._apply_style()

    def show_near(self, cx: int, cy: int, target_hwnd: int, window_title: str) -> None:
        self._target_hwnd = target_hwnd
        self._window_title = window_title
        self._anchor_x = cx
        self._anchor_y = cy
        self.adjustSize()
        px, py = clamp_pos_to_screen(cx, cy, self.width(), self.height())
        self.move(px, py)
        self.show()
        self.raise_()
        self._hide_timer.start(3600)

    def enterEvent(self, event) -> None:
        self._hide_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hide_timer.start(1400)
        super().leaveEvent(event)

    def _on_clicked(self) -> None:
        self._hide_timer.stop()
        self.hide()
        self.triggered.emit(
            self._target_hwnd,
            self._window_title,
            self._anchor_x,
            self._anchor_y,
        )


class ExplainWorker(QThread):
    delta_received = pyqtSignal(str)
    replace_received = pyqtSignal(str)
    error_received = pyqtSignal(str)
    finished_ok = pyqtSignal(str, float)

    def __init__(
        self,
        cfg: AppConfig,
        system_msg: str,
        user_msg: str,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        import threading

        self.cfg = cfg
        self.system_msg = system_msg
        self.user_msg = user_msg
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        t0 = time.monotonic()
        full_text = ""
        had_error = False
        for kind, payload in stream_explain(
            self.cfg, self.system_msg, self.user_msg, self.cancel_event
        ):
            if self.cancel_event.is_set():
                return
            if kind == "delta":
                full_text += payload
                self.delta_received.emit(payload)
            elif kind == "replace":
                full_text = payload
                self.replace_received.emit(payload)
            elif kind == "error":
                had_error = True
                self.error_received.emit(payload)
        if not self.cancel_event.is_set() and not had_error:
            self.finished_ok.emit(full_text, time.monotonic() - t0)


class SettingsDialog(QDialog):
    def __init__(self, cfg: AppConfig, storage: ReaderStorage, parent: QWidget) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self.storage = storage
        self._test_worker: Optional[ExplainWorker] = None
        self.setWindowTitle("PyCode Reader 设置")
        self.setMinimumWidth(520)
        self.setStyleSheet(DARK_QSS)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        grp_ui = QGroupBox("划词触发与弹窗行为")
        form_ui = QFormLayout(grp_ui)

        self.cmb_scene_default = QComboBox()
        self.cmb_scene_default.addItem("代码精读 (Python / MATLAB)", "code")
        self.cmb_scene_default.addItem("文献精读 (学术翻译 + 术语背景)", "paper")
        idx_sc = self.cmb_scene_default.findData(self.cfg.scene_mode)
        if idx_sc >= 0:
            self.cmb_scene_default.setCurrentIndex(idx_sc)
        form_ui.addRow("当前场景模式:", self.cmb_scene_default)

        self.ed_hotkey = QLineEdit(self.cfg.hotkey)
        self.ed_hotkey.setPlaceholderText(
            "例如: Ctrl+Alt+Q, Cmd+Shift+E, F9" if IS_MAC else "例如: Alt+Q, Ctrl+Alt+E, F9"
        )
        form_ui.addRow("全局划词快捷键:", self.ed_hotkey)

        self.chk_hover_badge = QCheckBox("鼠标拖选后自动弹出划词浮标（有道式划词）")
        self.chk_hover_badge.setChecked(self.cfg.hover_badge_enabled)
        form_ui.addRow("", self.chk_hover_badge)

        self.chk_hover_apps_only = QCheckBox("仅在开发/阅读应用（Antigravity/Codex/VS Code/浏览器/PDF等）显示浮标")
        self.chk_hover_apps_only.setChecked(self.cfg.hover_apps_only)
        form_ui.addRow("", self.chk_hover_apps_only)

        self.chk_double_copy = QCheckBox(f"启用“快速双击 {COPY_KEY_LABEL}”触发弹窗")
        self.chk_double_copy.setChecked(self.cfg.double_copy_trigger)
        form_ui.addRow("", self.chk_double_copy)

        self.chk_popup_mode = QCheckBox("默认以有道式精简弹出窗形态显示（失焦自动隐藏，📌可钉住）")
        self.chk_popup_mode.setChecked(self.cfg.popup_mode)
        form_ui.addRow("", self.chk_popup_mode)

        self.chk_on_top = QCheckBox("弹窗始终置顶")
        self.chk_on_top.setChecked(self.cfg.always_on_top)
        form_ui.addRow("", self.chk_on_top)

        self.chk_cache = QCheckBox("启用本地 SQLite 解释缓存（相同代码/位置秒开）")
        self.chk_cache.setChecked(self.cfg.enable_cache)
        form_ui.addRow("", self.chk_cache)

        self.cmb_lang = QComboBox()
        self.cmb_lang.addItem("中文解释 (zh)", "zh")
        self.cmb_lang.addItem("English (en)", "en")
        idx_lang = self.cmb_lang.findData(self.cfg.language)
        if idx_lang >= 0:
            self.cmb_lang.setCurrentIndex(idx_lang)
        form_ui.addRow("解释语言:", self.cmb_lang)

        op_row = QHBoxLayout()
        self.slider_opacity = QSlider(Qt.Horizontal)
        self.slider_opacity.setRange(75, 100)
        self.slider_opacity.setValue(int(self.cfg.window_opacity * 100))
        self.lbl_opacity = QLabel(f"{self.slider_opacity.value()}%")
        self.slider_opacity.valueChanged.connect(
            lambda v: self.lbl_opacity.setText(f"{v}%")
        )
        op_row.addWidget(self.slider_opacity)
        op_row.addWidget(self.lbl_opacity)
        form_ui.addRow("窗口不透明度:", op_row)

        layout.addWidget(grp_ui)

        grp_llm = QGroupBox("轻量模型后端配置")
        form_llm = QFormLayout(grp_llm)

        self.cmb_backend = QComboBox()
        self.cmb_backend.addItem("Antigravity CLI (agy · Gemini 4 Hydrogen)", "agy_cli")
        self.cmb_backend.addItem("Codex CLI (codex · GPT-Luna)", "codex_cli")
        self.cmb_backend.addItem("OpenAI 兼容 API (中转 / Ollama / OpenAI)", "openai_api")
        self.cmb_backend.addItem("Google Gemini API (直连 Key)", "gemini_api")
        idx_bk = self.cmb_backend.findData(self.cfg.backend)
        if idx_bk >= 0:
            self.cmb_backend.setCurrentIndex(idx_bk)
        form_llm.addRow("当前启用后端:", self.cmb_backend)

        agy_detected = find_agy_executable(self.cfg.agy_path) or "未检测到"
        self.ed_agy_path = QLineEdit(self.cfg.agy_path)
        self.ed_agy_path.setPlaceholderText(f"留空自动检测 ({agy_detected})")
        form_llm.addRow("agy CLI 路径:", self.ed_agy_path)

        self.cmb_agy_model = QComboBox()
        self.cmb_agy_model.setEditable(True)
        self.cmb_agy_model.addItems(AGY_SUGGESTED_MODELS)
        self.cmb_agy_model.setCurrentText(self.cfg.agy_model)
        form_llm.addRow("agy 模型:", self.cmb_agy_model)

        self.cmb_agy_effort = QComboBox()
        self.cmb_agy_effort.addItems(["none", "low", "medium", "high"])
        self.cmb_agy_effort.setCurrentText(self.cfg.agy_effort)
        form_llm.addRow("agy 推理深度:", self.cmb_agy_effort)

        codex_detected = find_codex_executable(self.cfg.codex_path) or "未检测到"
        self.ed_codex_path = QLineEdit(self.cfg.codex_path)
        self.ed_codex_path.setPlaceholderText(f"留空自动检测 ({codex_detected})")
        form_llm.addRow("codex CLI 路径:", self.ed_codex_path)

        self.cmb_codex_model = QComboBox()
        self.cmb_codex_model.setEditable(True)
        self.cmb_codex_model.addItems(CODEX_SUGGESTED_MODELS)
        self.cmb_codex_model.setCurrentText(self.cfg.codex_model)
        form_llm.addRow("codex 模型:", self.cmb_codex_model)

        self.cmb_codex_effort = QComboBox()
        self.cmb_codex_effort.addItems(["low", "medium", "high"])
        self.cmb_codex_effort.setCurrentText(self.cfg.codex_effort)
        form_llm.addRow("codex 推理深度:", self.cmb_codex_effort)

        self.ed_openai_url = QLineEdit(self.cfg.openai_base_url)
        form_llm.addRow("OpenAI Base URL:", self.ed_openai_url)
        self.ed_openai_key = QLineEdit(self.cfg.openai_api_key)
        self.ed_openai_key.setEchoMode(QLineEdit.Password)
        form_llm.addRow("OpenAI API Key:", self.ed_openai_key)
        self.ed_openai_model = QLineEdit(self.cfg.openai_model)
        form_llm.addRow("OpenAI 模型:", self.ed_openai_model)

        self.ed_gemini_key = QLineEdit(self.cfg.gemini_api_key)
        self.ed_gemini_key.setEchoMode(QLineEdit.Password)
        form_llm.addRow("Gemini API Key:", self.ed_gemini_key)
        self.ed_gemini_model = QLineEdit(self.cfg.gemini_model)
        form_llm.addRow("Gemini 模型:", self.ed_gemini_model)

        layout.addWidget(grp_llm)

        action_row = QHBoxLayout()
        self.btn_test = QPushButton("测试当前后端连通性")
        self.btn_test.clicked.connect(self._test_backend)
        self.btn_clear_cache = QPushButton("清空本地缓存")
        self.btn_clear_cache.clicked.connect(self._clear_cache)
        self.lbl_test_status = QLabel("")
        self.lbl_test_status.setWordWrap(True)
        action_row.addWidget(self.btn_test)
        action_row.addWidget(self.btn_clear_cache)
        action_row.addWidget(self.lbl_test_status, 1)
        layout.addLayout(action_row)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def apply_to_config(self, target_cfg: AppConfig) -> None:
        target_cfg.scene_mode = str(self.cmb_scene_default.currentData() or "code")
        target_cfg.hotkey = self.ed_hotkey.text().strip() or "Alt+Q"
        target_cfg.hover_badge_enabled = self.chk_hover_badge.isChecked()
        target_cfg.hover_apps_only = self.chk_hover_apps_only.isChecked()
        target_cfg.double_copy_trigger = self.chk_double_copy.isChecked()
        target_cfg.popup_mode = self.chk_popup_mode.isChecked()
        target_cfg.always_on_top = self.chk_on_top.isChecked()
        target_cfg.enable_cache = self.chk_cache.isChecked()
        target_cfg.language = str(self.cmb_lang.currentData() or "zh")
        target_cfg.window_opacity = self.slider_opacity.value() / 100.0
        target_cfg.backend = str(self.cmb_backend.currentData() or "agy_cli")
        target_cfg.agy_path = self.ed_agy_path.text().strip()
        target_cfg.agy_model = self.cmb_agy_model.currentText().strip() or "gemini-4-hydrogen-low"
        target_cfg.agy_effort = self.cmb_agy_effort.currentText().strip() or "low"
        target_cfg.codex_path = self.ed_codex_path.text().strip()
        target_cfg.codex_model = self.cmb_codex_model.currentText().strip() or "gpt-5.6-luna"
        target_cfg.codex_effort = self.cmb_codex_effort.currentText().strip() or "low"
        target_cfg.openai_base_url = self.ed_openai_url.text().strip() or "https://api.openai.com/v1"
        target_cfg.openai_api_key = self.ed_openai_key.text().strip()
        target_cfg.openai_model = self.ed_openai_model.text().strip() or "gpt-5.6-luna"
        target_cfg.gemini_api_key = self.ed_gemini_key.text().strip()
        target_cfg.gemini_model = self.ed_gemini_model.text().strip() or "gemini-4-hydrogen"

    def _clear_cache(self) -> None:
        removed = self.storage.clear_cache()
        self.lbl_test_status.setText(f"已清理 {removed} 条缓存记录。")

    def _test_backend(self) -> None:
        if self._test_worker and self._test_worker.isRunning():
            return
        tmp_cfg = AppConfig(**vars(self.cfg))
        self.apply_to_config(tmp_cfg)
        self.btn_test.setEnabled(False)
        self.lbl_test_status.setText("正在测试连接...")
        self._test_buf = ""
        self._test_worker = ExplainWorker(
            tmp_cfg,
            "Reply briefly without using tools.",
            "用一句话说明 Python 中 `zip()` 的作用。",
            self,
        )
        self._test_worker.delta_received.connect(lambda d: setattr(self, "_test_buf", self._test_buf + d))
        self._test_worker.replace_received.connect(lambda t: setattr(self, "_test_buf", t))
        self._test_worker.error_received.connect(self._on_test_err)
        self._test_worker.finished_ok.connect(self._on_test_ok)
        self._test_worker.start()

    def _on_test_err(self, err: str) -> None:
        self.btn_test.setEnabled(True)
        self.lbl_test_status.setText(f"❌ 失败: {err[:140]}")

    def _on_test_ok(self, txt: str, elapsed: float) -> None:
        self.btn_test.setEnabled(True)
        preview = (txt or self._test_buf).strip().replace("\n", " ")[:90]
        self.lbl_test_status.setText(f"✅ 成功 ({elapsed:.1f}s): {preview}")


class _DraggableTitleBar(QWidget):
    """Frameless title bar allowing smooth window dragging."""

    def __init__(self, target_window: QWidget) -> None:
        super().__init__(target_window)
        self.setObjectName("TitleBar")
        self._target = target_window
        self._drag_offset: Optional[QPoint] = None

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_offset = event.globalPos() - self._target.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and (event.buttons() & Qt.LeftButton):
            self._target.move(event.globalPos() - self._drag_offset)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)


class ReaderPanel(QWidget):
    """Youdao-style floating popup card supporting Code (Python/MATLAB) and Literature reading."""

    config_updated = pyqtSignal()
    scene_mode_changed = pyqtSignal(str)

    def __init__(self, cfg: AppConfig, storage: ReaderStorage) -> None:
        super().__init__()
        self.cfg = cfg
        self.storage = storage
        self.current_ctx: Optional[CodeContext] = None
        self.current_answer_md: str = ""
        self.followup_history: List[Tuple[str, str]] = []
        self._worker: Optional[ExplainWorker] = None
        self._followup_worker: Optional[ExplainWorker] = None
        self._pending_render = False
        self._active_cache_key: str = ""
        self._expanded_mode: bool = not cfg.popup_mode
        self._last_show_ts: float = 0.0
        self._modal_open: bool = False
        self._paper_window_memory: Dict[str, List[str]] = {}
        self._active_scroll_anchor: str = ""
        self._user_scrolled: bool = False

        self._render_timer = QTimer(self)
        self._render_timer.setInterval(45)
        self._render_timer.timeout.connect(self._flush_stream_render)

        self._init_window_flags()
        self.setWindowTitle("PyCode Reader")
        self.setAcceptDrops(True)
        self.setStyleSheet(DARK_QSS)
        self._build_ui()
        self._sync_scene_ui()
        self._apply_mode_layout(initial=True)
        self._refresh_project_combo()
        self._refresh_paper_combo()
        self._refresh_backend_combo()
        self._refresh_history_list()

        esc = QShortcut(QKeySequence("Escape"), self)
        esc.activated.connect(self.hide)

    def _init_window_flags(self) -> None:
        base_flag = Qt.Window if IS_MAC else Qt.Tool
        flags = base_flag | Qt.FramelessWindowHint
        if self.cfg.always_on_top or not self.cfg.popup_pinned:
            flags |= Qt.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowOpacity(self.cfg.window_opacity)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.card = QFrame()
        self.card.setObjectName("PopupCard")
        outer.addWidget(self.card)

        root = QVBoxLayout(self.card)
        root.setContentsMargins(0, 0, 0, 6)
        root.setSpacing(0)

        # 1. Slim draggable title bar
        self.title_bar = _DraggableTitleBar(self)
        self.title_bar.setFixedHeight(38)
        hdr = QHBoxLayout(self.title_bar)
        hdr.setContentsMargins(8, 4, 8, 4)
        hdr.setSpacing(4)

        self.btn_mode_code = QPushButton("代码")
        self.btn_mode_code.setCheckable(True)
        self.btn_mode_code.setToolTip("代码精读模式（Python / MATLAB）")
        self.btn_mode_code.setStyleSheet(
            "QPushButton{padding:2px 7px;font-size:11.5px;border-top-right-radius:0;border-bottom-right-radius:0;}"
            "QPushButton:checked{background-color:#1f6feb;border-color:#58a6ff;color:#fff;font-weight:bold;}"
        )
        self.btn_mode_code.clicked.connect(lambda: self.set_scene_mode("code", rerun_current=True))
        hdr.addWidget(self.btn_mode_code)

        self.btn_mode_paper = QPushButton("文献")
        self.btn_mode_paper.setCheckable(True)
        self.btn_mode_paper.setToolTip("文献精读模式（学术翻译 + 关键名词与功能背景）")
        self.btn_mode_paper.setStyleSheet(
            "QPushButton{padding:2px 7px;font-size:11.5px;border-top-left-radius:0;border-bottom-left-radius:0;margin-left:-1px;}"
            "QPushButton:checked{background-color:#238636;border-color:#2ea043;color:#fff;font-weight:bold;}"
        )
        self.btn_mode_paper.clicked.connect(lambda: self.set_scene_mode("paper", rerun_current=True))
        hdr.addWidget(self.btn_mode_paper)

        self.lbl_selection_meta = QLabel("未绑定项目")
        self.lbl_selection_meta.setStyleSheet("color: #c9d1d9; font-size: 12px; font-weight: bold;")
        hdr.addWidget(self.lbl_selection_meta, 1)

        self.cmb_quick_backend = QComboBox()
        self.cmb_quick_backend.setMaximumWidth(150)
        self.cmb_quick_backend.setStyleSheet("font-size: 11.5px; padding: 2px 5px;")
        self.cmb_quick_backend.currentIndexChanged.connect(self._on_quick_backend_changed)
        hdr.addWidget(self.cmb_quick_backend)

        self.btn_pin_popup = QPushButton("📌")
        self.btn_pin_popup.setObjectName("IconBtn")
        self.btn_pin_popup.setCheckable(True)
        self.btn_pin_popup.setChecked(self.cfg.popup_pinned)
        self.btn_pin_popup.setToolTip("钉住弹窗（点亮后点击外部不自动收起，并固定当前位置）")
        self.btn_pin_popup.clicked.connect(self._toggle_pin_popup)
        hdr.addWidget(self.btn_pin_popup)

        self.btn_expand = QPushButton("⤢")
        self.btn_expand.setObjectName("IconBtn")
        self.btn_expand.setCheckable(True)
        self.btn_expand.setChecked(self._expanded_mode)
        self.btn_expand.setToolTip("展开/收起完整工具栏（绑定项目、候选文件、AST详情页、历史记录）")
        self.btn_expand.clicked.connect(self._toggle_expand_mode)
        hdr.addWidget(self.btn_expand)

        self.btn_settings = QPushButton("⚙")
        self.btn_settings.setObjectName("IconBtn")
        self.btn_settings.setToolTip("设置")
        self.btn_settings.clicked.connect(self.open_settings)
        hdr.addWidget(self.btn_settings)

        self.btn_hide = QPushButton("✕")
        self.btn_hide.setObjectName("IconBtn")
        self.btn_hide.setToolTip("关闭弹窗 (Esc)")
        self.btn_hide.clicked.connect(self.hide)
        hdr.addWidget(self.btn_hide)

        root.addWidget(self.title_bar)

        # Body container with clean padding
        body = QVBoxLayout()
        body.setContentsMargins(10, 8, 10, 2)
        body.setSpacing(6)
        root.addLayout(body, 1)

        # 2. Expandable workspace bar (code project row vs paper binding row + manual input)
        self.workspace_bar = QWidget()
        ws_lay = QVBoxLayout(self.workspace_bar)
        ws_lay.setContentsMargins(0, 0, 0, 0)
        ws_lay.setSpacing(5)

        self.code_ws_widget = QWidget()
        ctx_row1 = QHBoxLayout(self.code_ws_widget)
        ctx_row1.setContentsMargins(0, 0, 0, 0)
        ctx_row1.setSpacing(5)
        self.btn_pick_project = QPushButton("📂 项目")
        self.btn_pick_project.setToolTip("选择当前阅读的 Python/MATLAB 项目目录（也支持直接拖拽文件夹或 .py/.m 文件）")
        self.btn_pick_project.clicked.connect(self._pick_project_dir)
        ctx_row1.addWidget(self.btn_pick_project)

        self.cmb_project = QComboBox()
        self.cmb_project.currentIndexChanged.connect(self._on_project_changed)
        ctx_row1.addWidget(self.cmb_project, 1)

        self.cmb_file = QComboBox()
        self.cmb_file.currentIndexChanged.connect(self._on_candidate_file_changed)
        ctx_row1.addWidget(self.cmb_file, 1)

        self.btn_pin_file = QPushButton("锁文件")
        self.btn_pin_file.setCheckable(True)
        self.btn_pin_file.setChecked(bool(self.cfg.pinned_file))
        self.btn_pin_file.clicked.connect(self._toggle_pin_file)
        ctx_row1.addWidget(self.btn_pin_file)
        ws_lay.addWidget(self.code_ws_widget)

        self.paper_ws_widget = QWidget()
        paper_row = QHBoxLayout(self.paper_ws_widget)
        paper_row.setContentsMargins(0, 0, 0, 0)
        paper_row.setSpacing(5)
        self.btn_pick_paper = QPushButton("📄 绑定文献")
        self.btn_pick_paper.setToolTip("选择本地 PDF / Markdown / TXT 文献以提取所在页上下文（也可直接拖入 PDF）")
        self.btn_pick_paper.clicked.connect(self._pick_paper_file)
        paper_row.addWidget(self.btn_pick_paper)

        self.cmb_paper = QComboBox()
        self.cmb_paper.currentIndexChanged.connect(self._on_paper_changed)
        paper_row.addWidget(self.cmb_paper, 1)

        self.btn_clear_paper_mem = QPushButton("清空前文记忆")
        self.btn_clear_paper_mem.setToolTip("清除同窗口已读段落记忆（切换到新文章时可用）")
        self.btn_clear_paper_mem.clicked.connect(self._clear_paper_memory)
        paper_row.addWidget(self.btn_clear_paper_mem)
        ws_lay.addWidget(self.paper_ws_widget)

        ws_row2 = QHBoxLayout()
        ws_row2.setSpacing(5)
        self.btn_manual_edit = QPushButton("✏️ 手动粘贴/编辑代码")
        self.btn_manual_edit.setCheckable(True)
        self.btn_manual_edit.clicked.connect(self._toggle_manual_editor)
        ws_row2.addWidget(self.btn_manual_edit)

        self.btn_capture_btn = QPushButton("解释当前剪贴板")
        self.btn_capture_btn.clicked.connect(self._explain_current_clipboard)
        ws_row2.addWidget(self.btn_capture_btn)
        ws_row2.addStretch(1)
        ws_lay.addLayout(ws_row2)

        self.manual_container = QWidget()
        man_lay = QVBoxLayout(self.manual_container)
        man_lay.setContentsMargins(0, 0, 0, 0)
        man_lay.setSpacing(4)
        self.txt_manual = QPlainTextEdit()
        self.txt_manual.setPlaceholderText("在此粘贴或编辑要解释的 Python 代码、变量名或函数名...")
        self.txt_manual.setMaximumHeight(95)
        self.txt_manual.setFont(QFont("Menlo" if IS_MAC else "Consolas", 11 if IS_MAC else 10))
        man_btn_row = QHBoxLayout()
        btn_run_manual = QPushButton("解释此代码")
        btn_run_manual.setObjectName("PrimaryBtn")
        btn_run_manual.clicked.connect(self._run_manual_explain)
        man_btn_row.addStretch(1)
        man_btn_row.addWidget(btn_run_manual)
        man_lay.addWidget(self.txt_manual)
        man_lay.addLayout(man_btn_row)
        self.manual_container.hide()
        ws_lay.addWidget(self.manual_container)

        body.addWidget(self.workspace_bar)

        # 3. Compact selected snippet preview
        self.preview_browser = QTextBrowser()
        self.preview_browser.setMaximumHeight(78)
        self.preview_browser.setMinimumHeight(34)
        self.preview_browser.setStyleSheet(
            "QTextBrowser { background-color: #161b22; border: 1px solid #30363d; border-radius: 6px; padding: 3px; }"
        )
        body.addWidget(self.preview_browser)

        # 4. Main tabs (tab bar hidden in compact Youdao popup mode!)
        self.tabs = QTabWidget()

        tab_ai = QWidget()
        ai_lay = QVBoxLayout(tab_ai)
        ai_lay.setContentsMargins(2, 4, 2, 2)
        ai_lay.setSpacing(5)

        # Clickable inline AST summary pill (expands inline AST card right inside popup)
        self.btn_static_banner = QPushButton("")
        self.btn_static_banner.setCheckable(True)
        self.btn_static_banner.setStyleSheet(
            """
            QPushButton {
                background-color: #161b22;
                border: 1px solid #263244;
                border-radius: 5px;
                color: #9ecbff;
                padding: 4px 8px;
                font-size: 11.5px;
                text-align: left;
            }
            QPushButton:hover {
                border-color: #388bfd;
            }
            QPushButton:checked {
                background-color: #1b2838;
                border-color: #388bfd;
                color: #cfe8ff;
            }
            """
        )
        self.btn_static_banner.clicked.connect(self._toggle_inline_ast)
        self.btn_static_banner.hide()
        ai_lay.addWidget(self.btn_static_banner)

        self.inline_ast_browser = QTextBrowser()
        self.inline_ast_browser.setMaximumHeight(165)
        self.inline_ast_browser.setStyleSheet(
            "QTextBrowser { background-color: #131922; border: 1px solid #263244; border-radius: 6px; padding: 4px; }"
        )
        self.inline_ast_browser.hide()
        ai_lay.addWidget(self.inline_ast_browser)

        self.answer_browser = QTextBrowser()
        self.answer_browser.setOpenExternalLinks(True)
        self.answer_browser.verticalScrollBar().actionTriggered.connect(self._on_user_scrolled)
        ai_lay.addWidget(self.answer_browser, 1)

        # Status + compact tools row
        status_row = QHBoxLayout()
        status_row.setSpacing(5)
        self.lbl_status = QLabel("就绪")
        self.lbl_status.setStyleSheet("color: #8b949e; font-size: 11.5px;")
        status_row.addWidget(self.lbl_status, 1)

        self.btn_stop = QPushButton("停止")
        self.btn_stop.setObjectName("DangerBtn")
        self.btn_stop.hide()
        self.btn_stop.clicked.connect(self.stop_generation)
        status_row.addWidget(self.btn_stop)

        self.btn_regen = QPushButton("重跑")
        self.btn_regen.setToolTip("忽略缓存重新生成解释")
        self.btn_regen.clicked.connect(self._regenerate_explain)
        status_row.addWidget(self.btn_regen)

        self.btn_copy_ans = QPushButton("复制")
        self.btn_copy_ans.clicked.connect(self._copy_answer)
        status_row.addWidget(self.btn_copy_ans)

        ai_lay.addLayout(status_row)

        # Follow-up bar + resize grip
        follow_row = QHBoxLayout()
        follow_row.setSpacing(5)
        self.ed_followup = QLineEdit()
        self.ed_followup.setPlaceholderText("继续追问（回车发送）...")
        self.ed_followup.returnPressed.connect(self._send_followup)
        self.btn_followup = QPushButton("追问")
        self.btn_followup.setObjectName("PrimaryBtn")
        self.btn_followup.clicked.connect(self._send_followup)
        self.size_grip = QSizeGrip(self)
        self.size_grip.setFixedSize(14, 14)
        follow_row.addWidget(self.ed_followup, 1)
        follow_row.addWidget(self.btn_followup)
        follow_row.addWidget(self.size_grip, 0, Qt.AlignBottom | Qt.AlignRight)
        ai_lay.addLayout(follow_row)

        self.tabs.addTab(tab_ai, "AI 解释")

        tab_ast = QWidget()
        ast_lay = QVBoxLayout(tab_ast)
        ast_lay.setContentsMargins(4, 4, 4, 4)
        self.ast_browser = QTextBrowser()
        ast_lay.addWidget(self.ast_browser)
        self.tabs.addTab(tab_ast, "本地上下文 / 签名")

        tab_hist = QWidget()
        hist_lay = QVBoxLayout(tab_hist)
        hist_lay.setContentsMargins(4, 4, 4, 4)
        hist_lay.setSpacing(5)
        self.ed_hist_search = QLineEdit()
        self.ed_hist_search.setPlaceholderText("搜索历史代码 / 文件 / 解释...")
        self.ed_hist_search.textChanged.connect(self._refresh_history_list)
        hist_lay.addWidget(self.ed_hist_search)
        self.lst_history = QListWidget()
        self.lst_history.itemClicked.connect(self._on_history_clicked)
        hist_lay.addWidget(self.lst_history, 1)
        self.tabs.addTab(tab_hist, "历史记录")

        body.addWidget(self.tabs, 1)

        self._render_welcome_screen()

    def _render_welcome_screen(self) -> None:
        if self.cfg.scene_mode == "paper":
            paper_tip = (
                f"当前绑定文献：`{Path(self.cfg.paper_file).name}`"
                if self.cfg.paper_file
                else "提示：点右上角 **`⤢`** 可绑定本地 PDF / MD 文献（也可直接把 PDF 拖到弹窗上），未绑定时会自动记忆同窗口已读段落作为上下文。"
            )
            self.answer_browser.setHtml(
                render_markdown_html(
                    "### 文献精读模式已就绪\n"
                    f"- {paper_tip}\n"
                    "- 选中**英文段落**：给出学术中文翻译 + 上下文逻辑 + 关键专业名词（是什么 & 起什么功能）。\n"
                    "- 选中**单个关键词/缩写**：讲清译名、原理/功能背景及在文中的作用。\n"
                    "- 鼠标拖选后点击 **`文献 译`** 浮标，或按 **`" + self.cfg.hotkey + f"`** / **双击 `{COPY_KEY_LABEL}`** 呼出。"
                )
            )
        else:
            proj_tip = (
                f"当前绑定项目：`{Path(self.cfg.project_dir).name}`"
                if self.cfg.project_dir
                else "提示：点右上角 **`⤢`** 可绑定 Python / MATLAB 项目目录，也可直接把项目文件夹或 `.py`/`.m` 文件拖到弹窗上。"
            )
            self.answer_browser.setHtml(
                render_markdown_html(
                    "### 代码精读模式（Python / MATLAB）已就绪\n"
                    f"- {proj_tip}\n"
                    f"- **鼠标拖选代码**后点击出现的 **`Py/M 释`** 浮标，或按 **`{self.cfg.hotkey}`** / **双击 `{COPY_KEY_LABEL}`**，即可在鼠标旁弹出卡片。\n"
                    "- **未钉住**时点击外部自动收起；点击右上角 **`📌`** 可钉住继续阅读或追问。"
                )
            )

    def _sync_scene_ui(self) -> None:
        is_paper = self.cfg.scene_mode == "paper"
        self.btn_mode_code.blockSignals(True)
        self.btn_mode_paper.blockSignals(True)
        self.btn_mode_code.setChecked(not is_paper)
        self.btn_mode_paper.setChecked(is_paper)
        self.btn_mode_code.blockSignals(False)
        self.btn_mode_paper.blockSignals(False)
        self.code_ws_widget.setVisible(not is_paper)
        self.paper_ws_widget.setVisible(is_paper)
        self.btn_manual_edit.setText("✏️ 手动粘贴文献段落" if is_paper else "✏️ 手动粘贴/编辑代码")
        self.txt_manual.setPlaceholderText(
            "在此粘贴需要翻译与术语拆解的英文段落或关键词..."
            if is_paper
            else "在此粘贴或编辑要解释的 Python / MATLAB 代码、变量名或函数名..."
        )
        if not self.current_ctx:
            if is_paper:
                name = Path(self.cfg.paper_file).name if self.cfg.paper_file else "未绑定文献"
            else:
                name = Path(self.cfg.project_dir).name if self.cfg.project_dir else "未绑定项目"
            self.lbl_selection_meta.setText(name)

    def set_scene_mode(self, mode: str, rerun_current: bool = False) -> None:
        mode_norm = "paper" if mode == "paper" else "code"
        if mode_norm == self.cfg.scene_mode:
            self._sync_scene_ui()
            return
        self.cfg.scene_mode = mode_norm
        self.cfg.save()
        self._sync_scene_ui()
        self.scene_mode_changed.emit(mode_norm)
        if rerun_current and self.current_ctx and not (self._worker and self._worker.isRunning()):
            self.explain_selection(
                self.current_ctx.selected_text,
                window_title=self.current_ctx.window_title,
            )
        elif not self.current_ctx:
            self._render_welcome_screen()

    def _apply_mode_layout(self, initial: bool = False) -> None:
        is_exp = self._expanded_mode
        self.workspace_bar.setVisible(is_exp)
        self.tabs.tabBar().setVisible(is_exp)
        if not is_exp:
            self.tabs.setCurrentIndex(0)
            self.preview_browser.setMaximumHeight(68)
            self.tabs.setStyleSheet("QTabWidget::pane { border: none; }")
            w = max(360, self.cfg.popup_width)
            h = max(320, self.cfg.popup_height)
        else:
            self.preview_browser.setMaximumHeight(105)
            self.tabs.setStyleSheet("")
            w = max(460, self.cfg.window_width)
            h = max(520, self.cfg.window_height)

        self.resize(w, h)
        if initial:
            if self.cfg.window_x >= 0 and self.cfg.window_y >= 0 and (self.cfg.popup_pinned or is_exp):
                self.move(self.cfg.window_x, self.cfg.window_y)
            else:
                screen = QApplication.primaryScreen()
                if screen:
                    geo = screen.availableGeometry()
                    self.move(geo.right() - w - 20, geo.top() + 56)

    def _toggle_expand_mode(self) -> None:
        self._save_current_size()
        self._expanded_mode = self.btn_expand.isChecked()
        self.cfg.popup_mode = not self._expanded_mode
        self.cfg.save()
        self._apply_mode_layout(initial=False)

    def _toggle_pin_popup(self) -> None:
        self.cfg.popup_pinned = self.btn_pin_popup.isChecked()
        self.cfg.save()
        self.lbl_status.setText(
            "📌 已钉住弹窗（点击外部不隐藏）" if self.cfg.popup_pinned else "已取消钉住（点击外部自动收起）"
        )

    def _toggle_inline_ast(self) -> None:
        self.inline_ast_browser.setVisible(self.btn_static_banner.isChecked())

    def _save_current_size(self) -> None:
        if self._expanded_mode:
            self.cfg.window_width = self.width()
            self.cfg.window_height = self.height()
        else:
            self.cfg.popup_width = self.width()
            self.cfg.popup_height = self.height()
        self.cfg.window_x = self.x()
        self.cfg.window_y = self.y()
        self.cfg.save()

    def changeEvent(self, event: QEvent) -> None:
        if event.type() == QEvent.ActivationChange:
            if not self.isActiveWindow() and self.isVisible():
                if not self.cfg.popup_pinned and not self._modal_open:
                    if time.monotonic() - self._last_show_ts > 0.45:
                        QTimer.singleShot(130, self._maybe_auto_hide)
        super().changeEvent(event)

    def _maybe_auto_hide(self) -> None:
        if not self.isVisible() or self.cfg.popup_pinned or self._modal_open:
            return
        if time.monotonic() - self._last_show_ts <= 0.45:
            return
        if QApplication.activePopupWidget() is not None or QApplication.activeModalWidget() is not None:
            return
        if QApplication.activeWindow() is None:
            self.save_geometry_to_config()
            self.hide()

    def save_geometry_to_config(self) -> None:
        self._save_current_size()

    def _refresh_backend_combo(self) -> None:
        self.cmb_quick_backend.blockSignals(True)
        self.cmb_quick_backend.clear()
        items = [
            (f"agy · {self.cfg.agy_model}", "agy_cli"),
            (f"codex · {self.cfg.codex_model}", "codex_cli"),
            (f"OpenAI · {self.cfg.openai_model}", "openai_api"),
            (f"Gemini · {self.cfg.gemini_model}", "gemini_api"),
        ]
        for label, key in items:
            self.cmb_quick_backend.addItem(label, key)
        idx = self.cmb_quick_backend.findData(self.cfg.backend)
        if idx >= 0:
            self.cmb_quick_backend.setCurrentIndex(idx)
        self.cmb_quick_backend.blockSignals(False)

    def _on_quick_backend_changed(self) -> None:
        bk = self.cmb_quick_backend.currentData()
        if bk and bk != self.cfg.backend:
            self.cfg.backend = str(bk)
            self.cfg.save()

    def _refresh_project_combo(self) -> None:
        self.cmb_project.blockSignals(True)
        self.cmb_project.clear()
        self.cmb_project.addItem("（未绑定项目目录）", "")
        for p in self.cfg.recent_projects:
            name = Path(p).name or p
            self.cmb_project.addItem(f"{name} ({p})", p)
        if self.cfg.project_dir:
            idx = self.cmb_project.findData(self.cfg.project_dir)
            if idx >= 0:
                self.cmb_project.setCurrentIndex(idx)
            else:
                self.cmb_project.addItem(self.cfg.project_dir, self.cfg.project_dir)
                self.cmb_project.setCurrentIndex(self.cmb_project.count() - 1)
        self.cmb_project.blockSignals(False)

    def _on_project_changed(self) -> None:
        path = str(self.cmb_project.currentData() or "")
        self.cfg.project_dir = path
        if self.cfg.pinned_file and path:
            try:
                Path(self.cfg.pinned_file).resolve().relative_to(Path(path).resolve())
            except Exception:
                self.cfg.pinned_file = ""
                self.btn_pin_file.setChecked(False)
        self.cfg.save()

    def _pick_project_dir(self) -> None:
        start = self.cfg.project_dir or str(Path.home())
        self._modal_open = True
        try:
            chosen = QFileDialog.getExistingDirectory(self, "选择正在阅读的 Python / MATLAB 项目目录", start)
        finally:
            self._modal_open = False
        if chosen:
            self.cfg.add_recent_project(chosen)
            self.cfg.save()
            self._refresh_project_combo()
            self.lbl_status.setText(f"📂 已绑定项目: {Path(chosen).name}")

    def _refresh_paper_combo(self) -> None:
        self.cmb_paper.blockSignals(True)
        self.cmb_paper.clear()
        self.cmb_paper.addItem("（未绑定本地文献 · 仅使用前文滑窗记忆）", "")
        for p in self.cfg.recent_papers:
            name = Path(p).name or p
            self.cmb_paper.addItem(f"{name} ({p})", p)
        if self.cfg.paper_file:
            idx = self.cmb_paper.findData(self.cfg.paper_file)
            if idx >= 0:
                self.cmb_paper.setCurrentIndex(idx)
            else:
                self.cmb_paper.addItem(Path(self.cfg.paper_file).name, self.cfg.paper_file)
                self.cmb_paper.setCurrentIndex(self.cmb_paper.count() - 1)
        self.cmb_paper.blockSignals(False)

    def _on_paper_changed(self) -> None:
        path = str(self.cmb_paper.currentData() or "")
        self.cfg.paper_file = path
        self.cfg.save()

    def _pick_paper_file(self) -> None:
        start = str(Path(self.cfg.paper_file).parent) if self.cfg.paper_file else str(Path.home())
        self._modal_open = True
        try:
            chosen, _ = QFileDialog.getOpenFileName(
                self,
                "选择正在精读的文献文件",
                start,
                "文献文件 (*.pdf *.md *.txt *.tex);;All Files (*.*)",
            )
        finally:
            self._modal_open = False
        if chosen:
            self.cfg.add_recent_paper(chosen)
            self.cfg.save()
            self._refresh_paper_combo()
            self.lbl_status.setText(f"📄 已绑定文献: {Path(chosen).name}")

    def _clear_paper_memory(self) -> None:
        self._paper_window_memory.clear()
        self.lbl_status.setText("🧹 已清空前文滑窗记忆")

    def _toggle_pin_file(self) -> None:
        if self.btn_pin_file.isChecked():
            cur = str(self.cmb_file.currentData() or "")
            if cur and Path(cur).exists():
                self.cfg.pinned_file = cur
                self.lbl_status.setText(f"🔒 已锁定文件: {Path(cur).name}")
            else:
                self.btn_pin_file.setChecked(False)
                self.cfg.pinned_file = ""
        else:
            self.cfg.pinned_file = ""
            self.lbl_status.setText("已取消锁定，恢复自动匹配")
        self.cfg.save()

    def _toggle_manual_editor(self) -> None:
        vis = self.btn_manual_edit.isChecked()
        self.manual_container.setVisible(vis)
        if vis and self.current_ctx:
            self.txt_manual.setPlainText(self.current_ctx.selected_text)
            self.txt_manual.setFocus()

    def _run_manual_explain(self) -> None:
        txt = self.txt_manual.toPlainText().strip()
        if txt:
            self.explain_selection(txt, window_title="手动输入")

    def _explain_current_clipboard(self) -> None:
        cb = QApplication.clipboard()
        txt = cb.text() if cb is not None else ""
        if not txt or not txt.strip():
            self._expanded_mode = True
            self.btn_expand.setChecked(True)
            self._apply_mode_layout()
            self.btn_manual_edit.setChecked(True)
            self.manual_container.setVisible(True)
            self.lbl_status.setText("剪贴板为空，请直接粘贴代码")
            self.txt_manual.setFocus()
            return
        self.explain_selection(txt, window_title="剪贴板内容")

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        urls = event.mimeData().urls()
        if not urls:
            return
        path = Path(urls[0].toLocalFile())
        if path.is_dir():
            self.cfg.add_recent_project(str(path))
            self.cfg.pinned_file = ""
            self.btn_pin_file.setChecked(False)
            self.cfg.save()
            self._refresh_project_combo()
            self.set_scene_mode("code", rerun_current=False)
            self.lbl_selection_meta.setText(f"项目: {path.name}")
            self.lbl_status.setText(f"📂 已绑定代码项目: {path.name}")
        elif path.is_file() and path.suffix.lower() in (".py", ".m"):
            if not self.cfg.project_dir:
                self.cfg.add_recent_project(str(path.parent))
                self._refresh_project_combo()
            self.cfg.pinned_file = str(path)
            self.btn_pin_file.setChecked(True)
            self.cfg.save()
            self.set_scene_mode("code", rerun_current=False)
            self.lbl_selection_meta.setText(f"锁定: {path.name}")
            self.lbl_status.setText(f"🔒 已锁定文件: {path.name}")
        elif path.is_file() and path.suffix.lower() in (".pdf", ".md", ".txt", ".tex"):
            self.cfg.add_recent_paper(str(path))
            self.cfg.save()
            self._refresh_paper_combo()
            self.set_scene_mode("paper", rerun_current=False)
            self.lbl_selection_meta.setText(f"文献: {path.name}")
            self.lbl_status.setText(f"📄 已绑定文献: {path.name}")

    def show_and_focus(self, anchor_pos: Optional[Tuple[int, int]] = None) -> None:
        self._last_show_ts = time.monotonic()
        if anchor_pos is not None and not self.cfg.popup_pinned and not self._expanded_mode:
            px, py = clamp_pos_to_screen(anchor_pos[0], anchor_pos[1], self.width(), self.height())
            self.move(px, py)
        self.show()
        self.setWindowState((self.windowState() & ~Qt.WindowMinimized) | Qt.WindowActive)
        self.raise_()
        self.activateWindow()

    def notify_capture_empty(self, window_title: str, anchor_pos: Optional[Tuple[int, int]] = None) -> None:
        self._expanded_mode = True
        self.btn_expand.setChecked(True)
        self._apply_mode_layout()
        self.show_and_focus(anchor_pos)
        self.lbl_selection_meta.setText(window_title[:28] or "未检测到选区")
        self.lbl_status.setText(f"未抓到选中文本，可双击 {COPY_KEY_LABEL} 或在此粘贴代码")
        self.btn_manual_edit.setChecked(True)
        self.manual_container.setVisible(True)
        self.txt_manual.setFocus()

    def explain_selection(
        self,
        selected_text: str,
        window_title: str = "",
        override_file: str = "",
        force_refresh: bool = False,
        anchor_pos: Optional[Tuple[int, int]] = None,
    ) -> None:
        text = selected_text.strip("\r\n")
        if not text.strip():
            self.notify_capture_empty(window_title, anchor_pos=anchor_pos)
            return

        self.stop_generation()
        self.show_and_focus(anchor_pos=anchor_pos)
        self.followup_history.clear()
        self._active_scroll_anchor = ""
        self._user_scrolled = False
        self.tabs.setCurrentIndex(0)

        if self.cfg.scene_mode == "paper":
            mem_key = (self.cfg.paper_file or window_title or "default").lower()
            recent_list = self._paper_window_memory.get(mem_key, [])
            ctx = build_paper_context(
                selected_text=text,
                paper_file=self.cfg.paper_file,
                window_title=window_title,
                recent_snippets=recent_list,
            )
            if len(text.strip()) >= 24:
                updated = [s for s in recent_list if s != text]
                updated.append(text)
                self._paper_window_memory[mem_key] = updated[-4:]
        else:
            ctx = build_code_context(
                selected_text=text,
                project_dir=self.cfg.project_dir,
                window_title=window_title,
                pinned_file=self.cfg.pinned_file,
                override_file=override_file,
                lines_before=self.cfg.context_lines_before,
                lines_after=self.cfg.context_lines_after,
            )
        self.current_ctx = ctx

        self.cmb_file.blockSignals(True)
        self.cmb_file.clear()
        if ctx.scene_mode == "code":
            if ctx.candidate_files:
                for cand in ctx.candidate_files:
                    fname = Path(cand.path).name
                    self.cmb_file.addItem(f"{fname} (L{cand.start_line})", cand.path)
                if ctx.file_path:
                    idx = self.cmb_file.findData(ctx.file_path)
                    if idx >= 0:
                        self.cmb_file.setCurrentIndex(idx)
            elif ctx.file_path:
                self.cmb_file.addItem(Path(ctx.file_path).name, ctx.file_path)
            else:
                self.cmb_file.addItem("（未匹配到项目 .py/.m）", "")
        self.cmb_file.blockSignals(False)

        static_html = render_markdown_html(ctx.to_static_markdown())
        if ctx.scene_mode == "paper":
            self.preview_browser.setHtml(_render_paper_quote_html(text))
        else:
            self.preview_browser.setHtml(_highlight_code_html(text, ctx.code_lang))
        self.ast_browser.setHtml(static_html)
        self.inline_ast_browser.setHtml(static_html)
        self.btn_static_banner.setChecked(False)
        self.inline_ast_browser.hide()

        if ctx.scene_mode == "paper":
            if ctx.file_path:
                loc = Path(ctx.file_path).name
                if ctx.paper_match_page > 0:
                    loc += f":P{ctx.paper_match_page}"
                self.lbl_selection_meta.setText(loc)
            else:
                kind_str = "学术术语" if ctx.selection_kind == "term" else "学术段落"
                self.lbl_selection_meta.setText(f"文献 · {kind_str}")
        else:
            if ctx.file_path:
                loc = Path(ctx.file_path).name
                if ctx.start_line > 0:
                    loc += f":L{ctx.start_line}"
                self.lbl_selection_meta.setText(loc)
            elif self.cfg.project_dir:
                self.lbl_selection_meta.setText(f"{Path(self.cfg.project_dir).name} · {ctx.code_lang}")
            else:
                self.lbl_selection_meta.setText(f"{ctx.code_lang} · {ctx.selection_kind}")

        banner_bits: List[str] = []
        if ctx.scene_mode == "paper":
            if ctx.paper_surrounding:
                banner_bits.append(f"已匹配原文第 {ctx.paper_match_page} 页前后文")
            elif ctx.paper_recent_snippets:
                banner_bits.append(f"已带入 {len(ctx.paper_recent_snippets)} 条前文记忆")
            if ctx.paper_abstract:
                banner_bits.append("已提取首页摘要线索")
            if banner_bits:
                self.btn_static_banner.setText("📖 " + " · ".join(banner_bits) + "  ▾ 点此查看文献上下文")
                self.btn_static_banner.show()
            else:
                self.btn_static_banner.hide()
        else:
            if ctx.enclosing_scope:
                banner_bits.append(f"{ctx.enclosing_scope}()")
            def_count = sum(len(s.definitions) for s in ctx.symbols)
            up_count = sum(len(s.upstream_uses) for s in ctx.symbols)
            down_count = sum(len(s.downstream_uses) for s in ctx.symbols)
            doc_count = sum(1 for s in ctx.symbols if s.library_doc or s.local_project_def)
            if def_count or up_count or down_count:
                banner_bits.append(f"定义{def_count}/上{up_count}/下{down_count}")
            if doc_count:
                banner_bits.append(f"库文档{doc_count}")
            if banner_bits:
                self.btn_static_banner.setText("🔍 " + " · ".join(banner_bits) + "  ▾ 点此查看定义与签名")
                self.btn_static_banner.show()
            else:
                self.btn_static_banner.hide()

        model_name = get_active_model_name(self.cfg)
        self._active_cache_key = self.storage.make_cache_key(
            selected_text=text,
            file_path=ctx.file_path,
            start_line=ctx.start_line,
            file_hash=ctx.file_hash,
            backend=self.cfg.backend,
            model=model_name,
            language=self.cfg.language,
            scene_mode=self.cfg.scene_mode,
        )

        if self.cfg.enable_cache and not force_refresh:
            cached = self.storage.get_cache(self._active_cache_key)
            if cached:
                self.current_answer_md = cached
                self.answer_browser.setHtml(render_markdown_html(cached))
                self.lbl_status.setText(f"⚡ 缓存 ({model_name})")
                return

        sys_msg, user_msg = build_explain_prompt(ctx, self.cfg.language)
        self.current_answer_md = ""
        self.answer_browser.setHtml(
            render_markdown_html(f"*正在调用 `{model_name}` 解析上下文...*")
        )
        self.lbl_status.setText(f"🤖 {model_name} 生成中...")
        self.btn_stop.show()

        self._worker = ExplainWorker(self.cfg, sys_msg, user_msg, self)
        self._worker.delta_received.connect(self._on_delta)
        self._worker.replace_received.connect(self._on_replace)
        self._worker.error_received.connect(self._on_error)
        self._worker.finished_ok.connect(self._on_finished)
        self._render_timer.start()
        self._worker.start()

    def _on_candidate_file_changed(self) -> None:
        if not self.current_ctx:
            return
        new_path = str(self.cmb_file.currentData() or "")
        if new_path and new_path != self.current_ctx.file_path:
            self.explain_selection(
                self.current_ctx.selected_text,
                window_title=self.current_ctx.window_title,
                override_file=new_path,
            )

    def stop_generation(self) -> None:
        self._render_timer.stop()
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(500)
        if self._followup_worker and self._followup_worker.isRunning():
            self._followup_worker.cancel()
            self._followup_worker.wait(500)
        self.btn_stop.hide()

    def _on_delta(self, chunk: str) -> None:
        self.current_answer_md += chunk
        self._pending_render = True

    def _on_replace(self, full_text: str) -> None:
        self.current_answer_md = full_text
        self._pending_render = True

    def _on_user_scrolled(self, _action: int = 0) -> None:
        self._user_scrolled = True

    def _flush_stream_render(self) -> None:
        if not self._pending_render:
            return
        self._pending_render = False
        self._render_conversation(preserve_or_anchor=True)

    def _render_conversation(self, preserve_or_anchor: bool = True) -> None:
        sb = self.answer_browser.verticalScrollBar()
        old_val = sb.value()
        self.answer_browser.setHtml(self._compose_conversation_html())
        if not preserve_or_anchor:
            return
        if self._user_scrolled:
            sb.setValue(min(old_val, sb.maximum()))
        elif self._active_scroll_anchor:
            self.answer_browser.scrollToAnchor(self._active_scroll_anchor)
            if sb.value() > 8:
                sb.setValue(sb.value() - 4)

    def _compose_conversation_html(self) -> str:
        chunks: List[str] = [render_markdown_body(self.current_answer_md)]
        if self.followup_history:
            accent = "#2ea043" if self.cfg.scene_mode == "paper" else "#388bfd"
            card_bg = "#15231d" if self.cfg.scene_mode == "paper" else "#162030"
            card_border = "#285a3c" if self.cfg.scene_mode == "paper" else "#2a476e"
            badge_fg = "#7ee787" if self.cfg.scene_mode == "paper" else "#79c0ff"
            for idx, (q, a) in enumerate(self.followup_history, start=1):
                q_html = html.escape(q).replace("\n", "<br>")
                ans_html = render_markdown_body(a)
                chunks.append(
                    f"""
                    <hr style="border:none;border-top:1px solid #30363d;margin:14px 0 10px 0;">
                    <p style="margin:0;padding:0;line-height:1px;"><a name="followup_{idx}">&#8203;</a></p>
                    <table width="100%" cellspacing="0" cellpadding="0"
                           style="background-color:{card_bg};border:1px solid {card_border};margin:2px 0 8px 0;">
                        <tr>
                            <td width="4" bgcolor="{accent}" style="padding:0;border:none;"></td>
                            <td bgcolor="{card_bg}" style="padding:7px 10px;border:none;">
                                <div style="color:{badge_fg};font-size:11px;font-weight:bold;margin-bottom:2px;">追问 #{idx}</div>
                                <div style="color:#f0f6fc;font-size:13px;font-weight:bold;line-height:1.45;">{q_html}</div>
                            </td>
                        </tr>
                    </table>
                    {ans_html}
                    """
                )
        return wrap_html_document("\n".join(chunks))

    def _compose_full_markdown(self) -> str:
        text = self.current_answer_md
        if self.followup_history:
            extra = []
            for idx, (q, a) in enumerate(self.followup_history, start=1):
                extra.append(f"\n\n---\n\n### 追问 #{idx}：{q}\n\n{a}")
            text += "".join(extra)
        return text

    def _on_error(self, err: str) -> None:
        self._render_timer.stop()
        self.btn_stop.hide()
        self.lbl_status.setText("❌ 生成出错")
        self.answer_browser.setHtml(
            render_markdown_html(f"### 调用模型出错\n\n> {err}\n\n可切换顶部模型或在 **⚙ 设置** 中检查配置。")
        )

    def _on_finished(self, full_text: str, elapsed: float) -> None:
        self._render_timer.stop()
        self.btn_stop.hide()
        if full_text:
            self.current_answer_md = full_text
        self._render_conversation(preserve_or_anchor=True)
        model_name = get_active_model_name(self.cfg)
        self.lbl_status.setText(f"✅ {elapsed:.1f}s ({model_name})")

        if self.current_ctx and self.current_answer_md.strip():
            if self.cfg.enable_cache and self._active_cache_key:
                self.storage.set_cache(
                    self._active_cache_key,
                    self.cfg.backend,
                    model_name,
                    self.current_ctx.selected_text,
                    self.current_ctx.file_path,
                    self.current_ctx.start_line,
                    self.current_answer_md,
                )
            self.storage.add_history(
                selected_text=self.current_ctx.selected_text,
                selection_kind=self.current_ctx.selection_kind,
                file_path=self.current_ctx.file_path,
                start_line=self.current_ctx.start_line,
                end_line=self.current_ctx.end_line,
                backend=self.cfg.backend,
                model=model_name,
                answer_md=self.current_answer_md,
                static_summary=self.current_ctx.to_static_markdown(),
                context_digest=self.current_ctx.digest_summary(),
            )
            self._refresh_history_list()

    def _regenerate_explain(self) -> None:
        if self.current_ctx:
            self.explain_selection(
                self.current_ctx.selected_text,
                window_title=self.current_ctx.window_title,
                override_file=self.current_ctx.file_path,
                force_refresh=True,
            )

    def _copy_answer(self) -> None:
        cb = QApplication.clipboard()
        if cb and self.current_answer_md:
            cb.setText(self._compose_full_markdown())
            self.lbl_status.setText("📋 已复制")

    def _send_followup(self) -> None:
        q = self.ed_followup.text().strip()
        if not q or not self.current_ctx:
            return
        if self._worker and self._worker.isRunning():
            return
        if self._followup_worker and self._followup_worker.isRunning():
            return

        self.ed_followup.clear()
        self.followup_history.append((q, "*思考中...*"))
        self._active_scroll_anchor = f"followup_{len(self.followup_history)}"
        self._user_scrolled = False
        self._render_conversation(preserve_or_anchor=True)

        sys_msg, user_msg = build_followup_prompt(
            self.current_ctx,
            self.current_answer_md,
            self.followup_history[:-1],
            q,
            self.cfg.language,
        )
        self.lbl_status.setText("🤖 正在回答追问...")
        self.btn_stop.show()
        self._followup_buf = ""

        self._followup_worker = ExplainWorker(self.cfg, sys_msg, user_msg, self)

        def on_f_delta(d: str) -> None:
            self._followup_buf += d
            self.followup_history[-1] = (q, self._followup_buf)
            self._pending_render = True

        def on_f_replace(t: str) -> None:
            self._followup_buf = t
            self.followup_history[-1] = (q, self._followup_buf)
            self._pending_render = True

        def on_f_err(err: str) -> None:
            self._render_timer.stop()
            self.btn_stop.hide()
            self.followup_history[-1] = (q, f"> ❌ 追问出错: {err}")
            self._render_conversation(preserve_or_anchor=True)
            self.lbl_status.setText("❌ 追问出错")

        def on_f_ok(full_txt: str, elapsed: float) -> None:
            self._render_timer.stop()
            self.btn_stop.hide()
            ans = full_txt or self._followup_buf
            self.followup_history[-1] = (q, ans)
            self._render_conversation(preserve_or_anchor=True)
            self.lbl_status.setText(f"✅ {elapsed:.1f}s")

        self._followup_worker.delta_received.connect(on_f_delta)
        self._followup_worker.replace_received.connect(on_f_replace)
        self._followup_worker.error_received.connect(on_f_err)
        self._followup_worker.finished_ok.connect(on_f_ok)
        self._render_timer.start()
        self._followup_worker.start()

    def _refresh_history_list(self) -> None:
        query = self.ed_hist_search.text() if hasattr(self, "ed_hist_search") else ""
        entries = self.storage.list_history(limit=60, search=query)
        self.lst_history.clear()
        for entry in entries:
            snippet_one = entry.selected_text.strip().replace("\n", " ")[:44]
            ts_str = time.strftime("%m-%d %H:%M", time.localtime(entry.created_at))
            label = f"[{ts_str}] {snippet_one} — {entry.context_digest} ({entry.model})"
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, entry.id)
            self.lst_history.addItem(item)

    def _on_history_clicked(self, item: QListWidgetItem) -> None:
        entry_id = item.data(Qt.UserRole)
        if not entry_id:
            return
        entry = self.storage.get_history_entry(int(entry_id))
        if not entry:
            return
        self.followup_history.clear()
        self.current_answer_md = entry.answer_md
        if entry.selection_kind in ("term", "passage") or entry.context_digest.startswith("文献:") or ".pdf:" in entry.context_digest.lower():
            self.preview_browser.setHtml(_render_paper_quote_html(entry.selected_text))
        elif ".m:" in entry.context_digest.lower():
            self.preview_browser.setHtml(_highlight_code_html(entry.selected_text, "matlab"))
        else:
            self.preview_browser.setHtml(_highlight_code_html(entry.selected_text, "python"))
        self.answer_browser.setHtml(render_markdown_html(entry.answer_md))
        static_html = render_markdown_html(entry.static_summary or "（无静态上下文快照）")
        self.ast_browser.setHtml(static_html)
        self.inline_ast_browser.setHtml(static_html)
        self.lbl_selection_meta.setText(entry.context_digest)
        self.lbl_status.setText(f"📜 历史记录 ({entry.model})")
        self.btn_static_banner.hide()
        self.tabs.setCurrentIndex(0)

    def open_settings(self) -> None:
        self._modal_open = True
        try:
            dlg = SettingsDialog(self.cfg, self.storage, self)
            if dlg.exec_() == QDialog.Accepted:
                dlg.apply_to_config(self.cfg)
                self.cfg.save()
                self._refresh_backend_combo()
                self._sync_scene_ui()
                self._expanded_mode = not self.cfg.popup_mode
                self.btn_expand.setChecked(self._expanded_mode)
                self._init_window_flags()
                self._apply_mode_layout(initial=False)
                self.show_and_focus()
                self.scene_mode_changed.emit(self.cfg.scene_mode)
                self.config_updated.emit()
        finally:
            self._modal_open = False

    def closeEvent(self, event) -> None:
        self.save_geometry_to_config()
        event.ignore()
        self.hide()
