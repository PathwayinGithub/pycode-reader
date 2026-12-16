"""Configuration, SQLite explanation cache, and reading history storage."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


APP_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = APP_DIR / "config.json"
DEFAULT_DB_PATH = APP_DIR / "reader_data.db"


def default_hotkey() -> str:
    return "Ctrl+Alt+Q" if sys.platform == "darwin" else "Alt+Q"


@dataclass
class AppConfig:
    # Trigger settings
    hotkey: str = field(default_factory=default_hotkey)
    double_copy_trigger: bool = True
    double_copy_window_ms: int = 450
    hover_badge_enabled: bool = True
    hover_apps_only: bool = True

    # Active workspace context
    scene_mode: str = "code"  # "code" (Python/MATLAB) | "paper" (学术文献精读)
    project_dir: str = ""
    recent_projects: List[str] = field(default_factory=list)
    pinned_file: str = ""
    paper_file: str = ""
    recent_papers: List[str] = field(default_factory=list)

    # Backend & model settings
    # backend: "agy_cli" | "codex_cli" | "openai_api" | "gemini_api"
    backend: str = "agy_cli"

    # agy CLI settings
    agy_path: str = ""  # empty = auto-detect
    agy_model: str = "gemini-4-hydrogen-low"
    agy_effort: str = "low"

    # codex CLI settings
    codex_path: str = ""  # empty = auto-detect
    codex_model: str = "gpt-5.6-luna"
    codex_effort: str = "low"

    # OpenAI-compatible API settings (optional fallback)
    openai_base_url: str = "https://api.openai.com/v1"
    openai_api_key: str = ""
    openai_model: str = "gpt-5.6-luna"

    # Gemini API settings (optional fallback)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-4-hydrogen"

    # Context & UI preferences
    context_lines_before: int = 35
    context_lines_after: int = 20
    enable_cache: bool = True
    popup_mode: bool = True
    popup_pinned: bool = False
    always_on_top: bool = True
    window_opacity: float = 0.96
    popup_width: int = 450
    popup_height: int = 430
    window_width: int = 540
    window_height: int = 740
    window_x: int = -1
    window_y: int = -1
    language: str = "zh"  # zh | en

    @classmethod
    def load(cls, path: Path = DEFAULT_CONFIG_PATH) -> "AppConfig":
        if not path.exists():
            cfg = cls()
            cfg.save(path)
            return cfg
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return cls()
        valid_fields = {f.name for f in cls.__dataclass_fields__.values()}
        filtered = {k: v for k, v in raw.items() if k in valid_fields}
        return cls(**filtered)

    def save(self, path: Path = DEFAULT_CONFIG_PATH) -> None:
        path.write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def add_recent_project(self, directory: str, max_items: int = 12) -> None:
        if not directory:
            return
        norm = str(Path(directory).resolve())
        items = [p for p in self.recent_projects if p.lower() != norm.lower()]
        items.insert(0, norm)
        self.recent_projects = items[:max_items]
        self.project_dir = norm

    def add_recent_paper(self, file_path: str, max_items: int = 12) -> None:
        if not file_path:
            return
        norm = str(Path(file_path).resolve())
        items = [p for p in self.recent_papers if p.lower() != norm.lower()]
        items.insert(0, norm)
        self.recent_papers = items[:max_items]
        self.paper_file = norm


@dataclass
class HistoryEntry:
    id: int
    created_at: float
    selected_text: str
    selection_kind: str
    file_path: str
    start_line: int
    end_line: int
    backend: str
    model: str
    answer_md: str
    static_summary: str
    context_digest: str


class ReaderStorage:
    """SQLite storage for explanation cache and reading history."""

    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS cache (
                    cache_key TEXT PRIMARY KEY,
                    created_at REAL NOT NULL,
                    backend TEXT NOT NULL,
                    model TEXT NOT NULL,
                    selected_text TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    start_line INTEGER NOT NULL,
                    answer_md TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at REAL NOT NULL,
                    selected_text TEXT NOT NULL,
                    selection_kind TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    start_line INTEGER NOT NULL,
                    end_line INTEGER NOT NULL,
                    backend TEXT NOT NULL,
                    model TEXT NOT NULL,
                    answer_md TEXT NOT NULL,
                    static_summary TEXT NOT NULL,
                    context_digest TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_history_created ON history(created_at DESC)"
            )

    @staticmethod
    def make_cache_key(
        selected_text: str,
        file_path: str,
        start_line: int,
        file_hash: str,
        backend: str,
        model: str,
        language: str,
        scene_mode: str = "code",
    ) -> str:
        payload = json.dumps(
            {
                "mode": scene_mode,
                "sel": selected_text.strip(),
                "file": file_path.lower() if file_path else "",
                "line": start_line,
                "fhash": file_hash,
                "backend": backend,
                "model": model,
                "lang": language,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def get_cache(self, cache_key: str) -> Optional[str]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT answer_md FROM cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            return str(row["answer_md"]) if row else None

    def set_cache(
        self,
        cache_key: str,
        backend: str,
        model: str,
        selected_text: str,
        file_path: str,
        start_line: int,
        answer_md: str,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO cache
                (cache_key, created_at, backend, model, selected_text, file_path, start_line, answer_md)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cache_key,
                    time.time(),
                    backend,
                    model,
                    selected_text,
                    file_path,
                    start_line,
                    answer_md,
                ),
            )

    def clear_cache(self) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM cache")
            return cur.rowcount

    def add_history(
        self,
        selected_text: str,
        selection_kind: str,
        file_path: str,
        start_line: int,
        end_line: int,
        backend: str,
        model: str,
        answer_md: str,
        static_summary: str,
        context_digest: str,
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO history
                (created_at, selected_text, selection_kind, file_path, start_line, end_line,
                 backend, model, answer_md, static_summary, context_digest)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    time.time(),
                    selected_text,
                    selection_kind,
                    file_path,
                    start_line,
                    end_line,
                    backend,
                    model,
                    answer_md,
                    static_summary,
                    context_digest,
                ),
            )
            return int(cur.lastrowid)

    def list_history(self, limit: int = 60, search: str = "") -> List[HistoryEntry]:
        with self._connect() as conn:
            if search.strip():
                like = f"%{search.strip()}%"
                rows = conn.execute(
                    """
                    SELECT * FROM history
                    WHERE selected_text LIKE ? OR file_path LIKE ? OR answer_md LIKE ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (like, like, like, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM history ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [HistoryEntry(**dict(r)) for r in rows]

    def get_history_entry(self, entry_id: int) -> Optional[HistoryEntry]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM history WHERE id = ?",
                (entry_id,),
            ).fetchone()
            return HistoryEntry(**dict(row)) if row else None
