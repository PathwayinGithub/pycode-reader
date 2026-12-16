"""Local Python AST + inspect context extractor for fast code reading."""

from __future__ import annotations

import ast
import builtins
import hashlib
import importlib
import inspect
import keyword
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    ".venv",
    "venv",
    "env",
    ".conda",
    "dist",
    "build",
    ".idea",
    ".vscode",
}

COMMON_ALIAS_MODULES: Dict[str, str] = {
    "np": "numpy",
    "pd": "pandas",
    "plt": "matplotlib.pyplot",
    "mpl": "matplotlib",
    "sns": "seaborn",
    "sp": "scipy",
    "stats": "scipy.stats",
    "torch": "torch",
    "nn": "torch.nn",
    "F": "torch.nn.functional",
    "tf": "tensorflow",
    "sk": "sklearn",
    "cv2": "cv2",
    "os": "os",
    "sys": "sys",
    "re": "re",
    "json": "json",
    "math": "math",
    "time": "time",
    "dt": "datetime",
    "Path": "pathlib.Path",
    "tqdm": "tqdm",
}

SAFE_INSPECT_ROOTS = {
    "builtins",
    "math",
    "statistics",
    "random",
    "itertools",
    "functools",
    "collections",
    "operator",
    "pathlib",
    "os",
    "sys",
    "re",
    "json",
    "csv",
    "pickle",
    "datetime",
    "time",
    "typing",
    "dataclasses",
    "enum",
    "argparse",
    "logging",
    "copy",
    "io",
    "glob",
    "shutil",
    "subprocess",
    "sqlite3",
    "hashlib",
    "warnings",
    "contextlib",
    "numpy",
    "scipy",
    "pandas",
    "matplotlib",
    "seaborn",
    "torch",
    "sklearn",
    "statsmodels",
    "h5py",
    "tqdm",
    "yaml",
}


@dataclass
class SymbolTrace:
    name: str
    resolved_target: str = ""
    kind: str = "variable"  # variable | function | class | module_attr | builtin | unknown
    type_hint: str = ""
    definitions: List[Tuple[int, str]] = field(default_factory=list)
    upstream_uses: List[Tuple[int, str]] = field(default_factory=list)
    downstream_uses: List[Tuple[int, str]] = field(default_factory=list)
    project_callsites: List[str] = field(default_factory=list)
    local_project_def: str = ""
    library_doc: str = ""


@dataclass
class FileCandidate:
    path: str
    score: int
    start_line: int
    end_line: int
    reason: str


@dataclass
class CodeContext:
    selected_text: str
    selection_kind: str  # symbol | call_or_attr | block | term | passage
    scene_mode: str = "code"  # code | paper
    code_lang: str = "python"  # python | matlab | text
    window_title: str = ""
    file_path: str = ""
    file_hash: str = ""
    start_line: int = 0
    end_line: int = 0
    enclosing_scope: str = ""
    enclosing_signature: str = ""
    enclosing_docstring: str = ""
    imports_summary: List[str] = field(default_factory=list)
    nearby_code: str = ""
    symbols: List[SymbolTrace] = field(default_factory=list)
    syntax_notes: List[str] = field(default_factory=list)
    candidate_files: List[FileCandidate] = field(default_factory=list)
    paper_title_hint: str = ""
    paper_abstract: str = ""
    paper_match_page: int = 0
    paper_surrounding: str = ""
    paper_recent_snippets: List[str] = field(default_factory=list)

    def to_static_markdown(self) -> str:
        """Render instant local analysis before/alongside LLM output."""
        if self.scene_mode == "paper":
            return self._paper_static_markdown()

        parts: List[str] = []
        ext_hint = ".m" if self.code_lang == "matlab" else ".py"
        loc = Path(self.file_path).name if self.file_path else f"未匹配到具体 {ext_hint} 文件（仅片段解析）"
        if self.file_path and self.start_line > 0:
            loc = f"`{self.file_path}` (L{self.start_line}-L{self.end_line})"
        elif self.file_path:
            loc = f"`{self.file_path}`"

        kind_label = {
            "symbol": "变量/标识符",
            "call_or_attr": "函数/方法/属性表达式",
            "block": "代码语句/代码块",
        }.get(self.selection_kind, self.selection_kind)
        lang_label = "MATLAB" if self.code_lang == "matlab" else "Python"

        parts.append(f"**定位**: {loc} · **语言**: {lang_label} · **类型**: {kind_label}")
        if self.enclosing_scope:
            parts.append(f"**所在作用域**: `{self.enclosing_scope}`")
        if self.syntax_notes:
            parts.append("**语法特征**: " + "；".join(self.syntax_notes))

        fence = "matlab" if self.code_lang == "matlab" else "python"
        for sym in self.symbols:
            header = f"#### `{sym.name}`"
            if sym.resolved_target and sym.resolved_target != sym.name:
                header += f" → `{sym.resolved_target}`"
            if sym.type_hint:
                header += f"  (`{sym.type_hint}`)"
            parts.append(header)

            if sym.definitions:
                defs = "\n".join(f"- L{ln}: `{txt}`" for ln, txt in sym.definitions[:4])
                parts.append("**定义 / 赋值位置**\n" + defs)
            if sym.upstream_uses:
                ups = "\n".join(f"- L{ln}: `{txt}`" for ln, txt in sym.upstream_uses[:4])
                parts.append("**上游引用**\n" + ups)
            if sym.downstream_uses:
                downs = "\n".join(f"- L{ln}: `{txt}`" for ln, txt in sym.downstream_uses[:4])
                parts.append("**下游去向**\n" + downs)
            if sym.project_callsites:
                calls_md = "\n".join(f"```python\n{cs}\n```" for cs in sym.project_callsites[:3])
                parts.append("**项目内调用点与传入参数线索**\n" + calls_md)
            if sym.local_project_def:
                parts.append(f"**项目内源码定义**\n```{fence}\n" + sym.local_project_def + "\n```")
            if sym.library_doc:
                parts.append("**Python / 库签名与文档**\n```text\n" + sym.library_doc + "\n```")

        return "\n\n".join(parts)

    def _paper_static_markdown(self) -> str:
        parts: List[str] = []
        kind_label = "学术术语 / 关键词" if self.selection_kind == "term" else "学术句子 / 段落"
        loc = f"`{Path(self.file_path).name}`" if self.file_path else "当前阅读窗口"
        if self.paper_match_page > 0:
            loc += f" (P.{self.paper_match_page})"
        parts.append(f"**文献来源**: {loc} · **类型**: {kind_label}")
        if self.window_title:
            parts.append(f"**窗口标题**: {self.window_title}")
        if self.paper_surrounding:
            parts.append("**匹配到的文献上下文**\n> " + self.paper_surrounding.replace("\n", "\n> "))
        elif self.paper_recent_snippets:
            parts.append(
                "**同窗口近期已读前文记忆**\n"
                + "\n\n".join(f"- {s[:240]}..." if len(s) > 240 else f"- {s}" for s in self.paper_recent_snippets[-3:])
            )
        if self.paper_abstract:
            parts.append("**文献首页 / 摘要线索**\n> " + self.paper_abstract[:500].replace("\n", "\n> "))
        return "\n\n".join(parts)

    def to_prompt_context(self) -> str:
        """Build compact, high-signal context string for lightweight LLM."""
        if self.scene_mode == "paper":
            sections: List[str] = []
            if self.file_path:
                page_info = f" (匹配第 {self.paper_match_page} 页)" if self.paper_match_page > 0 else ""
                sections.append(f"绑定文献: {Path(self.file_path).name}{page_info}")
            if self.window_title:
                sections.append(f"阅读窗口标题: {self.window_title}")
            if self.paper_abstract:
                sections.append(f"文献首页/摘要参考:\n{self.paper_abstract}")
            if self.paper_surrounding:
                sections.append(f"该段落在原文中的前后文:\n{self.paper_surrounding}")
            if self.paper_recent_snippets:
                joined = "\n---\n".join(self.paper_recent_snippets[-4:])
                sections.append(f"同窗口近期已读片段（前文滑窗上下文）:\n{joined}")
            return "\n\n".join(sections)

        sections = []
        if self.file_path:
            sections.append(f"文件: {self.file_path} (语言={self.code_lang}, 第 {self.start_line}-{self.end_line} 行)")
        elif self.window_title:
            sections.append(f"前台窗口标题: {self.window_title} (语言={self.code_lang})")

        if self.enclosing_scope:
            scope_text = f"所在作用域: {self.enclosing_scope}"
            if self.enclosing_signature:
                scope_text += f"\n作用域签名: {self.enclosing_signature}"
            if self.enclosing_docstring:
                scope_text += f"\n作用域文档: {self.enclosing_docstring}"
            sections.append(scope_text)

        if self.imports_summary:
            sections.append("相关导入:\n" + "\n".join(self.imports_summary[:25]))

        fence = "matlab" if self.code_lang == "matlab" else "python"
        if self.nearby_code:
            sections.append(f"周围代码 (带行号, >>> 标记选中行):\n```{fence}\n" + self.nearby_code + "\n```")

        for sym in self.symbols:
            lines: List[str] = [f"[符号] {sym.name} (类型分类={sym.kind})"]
            if sym.resolved_target:
                lines.append(f"解析目标: {sym.resolved_target}")
            if sym.type_hint:
                lines.append(f"类型线索: {sym.type_hint}")
            if sym.definitions:
                lines.append("定义/赋值:\n" + "\n".join(f"  L{ln}: {txt}" for ln, txt in sym.definitions[:5]))
            if sym.upstream_uses:
                lines.append("上游使用:\n" + "\n".join(f"  L{ln}: {txt}" for ln, txt in sym.upstream_uses[:5]))
            if sym.downstream_uses:
                lines.append("下游使用:\n" + "\n".join(f"  L{ln}: {txt}" for ln, txt in sym.downstream_uses[:5]))
            if sym.project_callsites:
                lines.append("项目内调用处（含前文实参构造）:\n" + "\n---\n".join(sym.project_callsites[:4]))
            if sym.local_project_def:
                lines.append("项目内目标源码:\n" + sym.local_project_def)
            if sym.library_doc:
                lines.append("Python官方/库inspect文档:\n" + sym.library_doc)
            sections.append("\n".join(lines))

        if self.syntax_notes:
            sections.append("检测到的语法特征: " + "; ".join(self.syntax_notes))

        return "\n\n".join(sections)

    def digest_summary(self) -> str:
        if self.scene_mode == "paper":
            name = Path(self.file_path).name if self.file_path else (self.window_title[:24] or "literature")
            return f"{name}:P{self.paper_match_page}" if self.paper_match_page > 0 else f"文献:{name}"
        name = Path(self.file_path).name if self.file_path else "snippet"
        if self.start_line > 0:
            return f"{name}:L{self.start_line}-{self.end_line}"
        return name


def classify_selection(text: str) -> str:
    s = text.strip()
    if not s:
        return "block"
    if "\n" not in s and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", s):
        return "symbol"
    if "\n" not in s and re.fullmatch(
        r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+(?:\([^)]*\))?",
        s,
    ):
        return "call_or_attr"
    if "\n" not in s and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*\([^)]*\)", s):
        return "call_or_attr"
    return "block"


def extract_py_filename_hints(window_title: str) -> List[str]:
    if not window_title:
        return []
    matches = re.findall(r"([A-Za-z0-9_.\-\\/: ]+\.(?:py|m))\b", window_title, flags=re.IGNORECASE)
    hints: List[str] = []
    for m in matches:
        cleaned = m.strip().lstrip("●•* ").strip()
        if cleaned:
            hints.append(cleaned)
    return hints


def detect_code_language(selected_text: str, window_title: str = "", file_path: str = "") -> str:
    if file_path:
        ext = Path(file_path).suffix.lower()
        if ext == ".m":
            return "matlab"
        if ext == ".py":
            return "python"

    for h in extract_py_filename_hints(window_title):
        ext = Path(h).suffix.lower()
        if ext == ".m":
            return "matlab"
        if ext == ".py":
            return "python"

    s = selected_text
    if "matlab" in (window_title or "").lower():
        return "matlab"
    if re.search(r"^\s*(?:def |class |import |from \S+ import |elif |with )", s, flags=re.M):
        return "python"
    if re.search(
        r"^\s*function\b|^\s*%|~=|\b(?:elseif|nargin|nargout|varargin|varargout|fprintf|sprintf|numel|squeeze|permute|cellfun|arrayfun|nanmean|nanstd)\b",
        s,
        flags=re.M,
    ):
        return "matlab"
    if re.search(r"^\s*end\s*;?\s*$", s, flags=re.M):
        return "matlab"
    return "python"


def iter_project_py_files(project_dir: Path, max_files: int = 800) -> List[Path]:
    if not project_dir.exists() or not project_dir.is_dir():
        return []
    found: List[Path] = []
    for root, dirs, files in os.walk(project_dir):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for fname in files:
            if fname.endswith((".py", ".m")):
                fpath = Path(root) / fname
                try:
                    if fpath.stat().st_size > 1_000_000:
                        continue
                except OSError:
                    continue
                found.append(fpath)
                if len(found) >= max_files:
                    return found
    return found


def _find_text_lines(lines: Sequence[str], snippet: str) -> Optional[Tuple[int, int]]:
    s = snippet.strip("\r\n")
    if not s.strip():
        return None
    full_text = "\n".join(lines)
    idx = full_text.find(s)
    if idx != -1:
        start_line = full_text[:idx].count("\n") + 1
        end_line = start_line + s.count("\n")
        return start_line, end_line

    # Fallback: stripped per-line matching for partial indentation selections
    snip_lines = [ln.strip() for ln in s.splitlines() if ln.strip()]
    if not snip_lines:
        return None
    if len(snip_lines) == 1:
        target = snip_lines[0]
        for i, line in enumerate(lines, start=1):
            if target in line:
                return i, i
        return None

    first = snip_lines[0]
    for i in range(len(lines) - len(snip_lines) + 1):
        if first in lines[i]:
            ok = True
            for offset, expected in enumerate(snip_lines[1:], start=1):
                if expected not in lines[i + offset]:
                    ok = False
                    break
            if ok:
                return i + 1, i + len(snip_lines)
    return None


def locate_file_candidates(
    selected_text: str,
    project_dir: str,
    window_title: str = "",
    pinned_file: str = "",
) -> List[FileCandidate]:
    """Find best matching .py files and line ranges for the selected text."""
    candidates: List[FileCandidate] = []
    seen_paths = set()
    title_hints = extract_py_filename_hints(window_title)
    hint_basenames = {Path(h).name.lower() for h in title_hints}

    pool: List[Tuple[Path, int, str]] = []

    if pinned_file:
        p = Path(pinned_file)
        if p.exists() and p.is_file():
            pool.append((p, 40, "已固定当前文件"))
            seen_paths.add(str(p.resolve()).lower())

    for h in title_hints:
        hp = Path(h)
        if hp.is_absolute() and hp.exists() and hp.is_file():
            key = str(hp.resolve()).lower()
            if key not in seen_paths:
                pool.append((hp, 80, "窗口标题绝对路径匹配"))
                seen_paths.add(key)

    if project_dir:
        proj = Path(project_dir)
        for p in iter_project_py_files(proj):
            key = str(p.resolve()).lower()
            if key in seen_paths:
                continue
            base_score = 50 if p.name.lower() in hint_basenames else 0
            reason = "窗口标题文件名匹配" if base_score else "项目目录扫描"
            pool.append((p, base_score, reason))
            seen_paths.add(key)

    preferred_lang = detect_code_language(selected_text, window_title, pinned_file)
    sel_clean = selected_text.strip()
    is_ident = bool(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", sel_clean))

    for path, base_score, reason in pool:
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        lines = text.splitlines()
        loc = _find_text_lines(lines, selected_text)
        ext = path.suffix.lower()
        lang_bonus = 15 if ((preferred_lang == "matlab" and ext == ".m") or (preferred_lang == "python" and ext == ".py")) else 0
        if loc is None:
            if base_score >= 40:
                candidates.append(
                    FileCandidate(
                        path=str(path),
                        score=base_score + lang_bonus,
                        start_line=1,
                        end_line=1,
                        reason=reason + "（未定位到精确行）",
                    )
                )
            continue

        score = base_score + lang_bonus + 60
        if is_ident:
            # Boost files where the symbol is actually defined
            def_pat = re.compile(rf"^\s*(?:async\s+)?(?:def|class)\s+{re.escape(sel_clean)}\b", re.M)
            m_def_pat = re.compile(rf"^\s*function\b[^%\n]*\b{re.escape(sel_clean)}\b", re.M)
            if def_pat.search(text) or m_def_pat.search(text):
                score += 25
        else:
            # Multi-token / multi-line exact snippet match is very specific
            score += min(40, len(sel_clean) // 2)

        candidates.append(
            FileCandidate(
                path=str(path),
                score=score,
                start_line=loc[0],
                end_line=loc[1],
                reason=reason,
            )
        )

    candidates.sort(key=lambda c: c.score, reverse=True)
    return candidates[:10]


def _extract_imports(tree: ast.AST) -> Tuple[Dict[str, str], List[str]]:
    alias_map: Dict[str, str] = {}
    summary: List[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                asname = alias.asname or alias.name.split(".")[0]
                alias_map[asname] = alias.name
                if alias.asname:
                    summary.append(f"import {alias.name} as {alias.asname}")
                else:
                    summary.append(f"import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            mod = ("." * (node.level or 0)) + (node.module or "")
            names_str = []
            for alias in node.names:
                asname = alias.asname or alias.name
                full = f"{mod}.{alias.name}" if mod else alias.name
                alias_map[asname] = full
                names_str.append(
                    f"{alias.name} as {alias.asname}" if alias.asname else alias.name
                )
            summary.append(f"from {mod} import {', '.join(names_str)}")
    return alias_map, summary


def _find_enclosing_node(
    tree: ast.AST, target_line: int
) -> Optional[ast.AST]:
    best: Optional[ast.AST] = None
    best_span = 10**9
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            start = getattr(node, "lineno", 0)
            end = getattr(node, "end_lineno", start)
            if start <= target_line <= end:
                span = end - start
                if span < best_span:
                    best_span = span
                    best = node
    return best


def _format_func_signature(node: ast.AST, lines: Sequence[str]) -> str:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        args = ast.unparse(node.args) if hasattr(ast, "unparse") else "..."
        prefix = "async def " if isinstance(node, ast.AsyncFunctionDef) else "def "
        ret = f" -> {ast.unparse(node.returns)}" if node.returns and hasattr(ast, "unparse") else ""
        return f"{prefix}{node.name}({args}){ret}"
    if isinstance(node, ast.ClassDef):
        bases = ", ".join(ast.unparse(b) for b in node.bases) if node.bases and hasattr(ast, "unparse") else ""
        return f"class {node.name}({bases})" if bases else f"class {node.name}"
    start = getattr(node, "lineno", 1)
    return lines[start - 1].strip() if 1 <= start <= len(lines) else ""


def _collect_syntax_notes(selected_text: str) -> List[str]:
    notes: List[str] = []
    s = selected_text.strip()
    try:
        tree = ast.parse(s)
    except SyntaxError:
        try:
            tree = ast.parse(f"(\n{s}\n)")
        except SyntaxError:
            tree = None

    if tree is not None:
        node_types = {type(n) for n in ast.walk(tree)}
        if ast.ListComp in node_types:
            notes.append("列表推导式 (List Comprehension)")
        if ast.DictComp in node_types:
            notes.append("字典推导式 (Dict Comprehension)")
        if ast.SetComp in node_types:
            notes.append("集合推导式 (Set Comprehension)")
        if ast.GeneratorExp in node_types:
            notes.append("生成器表达式 (Generator Expression)")
        if ast.Lambda in node_types:
            notes.append("匿名函数 (lambda)")
        if ast.With in node_types or ast.AsyncWith in node_types:
            notes.append("上下文管理器 (with)")
        if ast.Yield in node_types or ast.YieldFrom in node_types:
            notes.append("生成器产出 (yield)")
        if ast.Await in node_types:
            notes.append("异步等待 (await)")
        if ast.Slice in node_types:
            notes.append("切片索引 (slice)")
        if any(isinstance(n, ast.Starred) for n in ast.walk(tree)):
            notes.append("星号解包 (*args / **kwargs)")
        if any(isinstance(n, ast.NamedExpr) for n in ast.walk(tree)):
            notes.append("海象运算符 (:=)")

    if "@" in s and not s.startswith("@"):
        notes.append("矩阵乘法运算符 (@) 或装饰器")
    if s.startswith("@"):
        notes.append("装饰器 (@decorator)")
    return notes


def _extract_primary_symbols(selected_text: str) -> List[str]:
    """Extract ordered key identifiers / dotted calls from the selection."""
    ordered: List[str] = []
    seen = set()
    skip_words = set(keyword.kwlist) | {
        "True",
        "False",
        "None",
        "self",
        "cls",
        "function",
        "end",
        "elseif",
        "otherwise",
        "switch",
        "case",
        "parfor",
        "spmd",
    }

    # Strip quoted string literals so ".tmp" or text inside strings isn't parsed as symbols
    cleaned = re.sub(r'"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"[^"\n]*"|\'[^\'\n]*\'', " ", selected_text)

    def add(sym: str) -> None:
        sym = sym.strip(".")
        if not sym or sym in seen:
            return
        if sym in skip_words:
            return
        seen.add(sym)
        ordered.append(sym)

    # 1. Prioritize defined function/class names and their parameters
    for m in re.finditer(r"^\s*(?:async\s+)?(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]*)\s*(?:\(([^)]*)\))?", cleaned, flags=re.M):
        add(m.group(1))
        if m.group(2):
            for p_ident in re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", m.group(2)):
                add(p_ident)

    for m in re.finditer(r"^\s*function\s+(?:(?:\[[^\]]*\]|[A-Za-z_]\w*)\s*=\s*)?([A-Za-z_]\w*)\s*(?:\(([^)]*)\))?", cleaned, flags=re.M):
        add(m.group(1))
        if m.group(2):
            for p_ident in re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", m.group(2)):
                add(p_ident)

    # 2. Assignment LHS targets
    for m in re.finditer(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?::[^=]+)?=(?!=)", cleaned, flags=re.M):
        add(m.group(1))

    # 3. Dotted calls/attributes (e.g. torch.save, np.mean, path.with_suffix)
    for m in re.finditer(r"\b[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+\b", cleaned):
        expr = m.group(0)
        add(expr)
        root = expr.split(".")[0]
        add(root)

    # 4. Remaining standalone identifiers (ignore bare attribute names directly after '.')
    for m in re.finditer(r"(?<!\.)\b[A-Za-z_][A-Za-z0-9_]*\b", cleaned):
        add(m.group(0))

    return ordered[:8]


def _find_project_callsites(
    sym: str,
    current_file: str,
    sel_start: int,
    sel_end: int,
    project_dir: str,
    max_sites: int = 4,
) -> List[str]:
    """Find where a function/class is called in current file and project_dir, including 2 preceding lines."""
    if not sym or "." in sym or not re.fullmatch(r"[A-Za-z_]\w*", sym):
        return []
    call_pat = re.compile(rf"\b{re.escape(sym)}\s*\(")
    def_pat = re.compile(rf"^\s*(?:async\s+)?(?:def|class|function)\b.*\b{re.escape(sym)}\b")
    results: List[str] = []

    search_files: List[Path] = []
    seen = set()
    if current_file and Path(current_file).exists():
        p = Path(current_file)
        search_files.append(p)
        seen.add(str(p.resolve()).lower())
    if project_dir:
        for p in iter_project_py_files(Path(project_dir), max_files=400):
            key = str(p.resolve()).lower()
            if key not in seen:
                search_files.append(p)
                seen.add(key)

    cur_resolved = str(Path(current_file).resolve()).lower() if current_file and Path(current_file).exists() else ""
    for fpath in search_files:
        try:
            lines = fpath.read_text(encoding="utf-8", errors="ignore").splitlines()
        except Exception:
            continue
        is_cur = str(fpath.resolve()).lower() == cur_resolved
        for ln, line in enumerate(lines, start=1):
            if is_cur and sel_start > 0 and sel_start <= ln <= sel_end:
                continue
            if def_pat.match(line):
                continue
            if call_pat.search(line):
                w_start = max(1, ln - 2)
                w_end = min(len(lines), ln + 1)
                block = "\n".join(f"  L{i}: {lines[i - 1]}" for i in range(w_start, w_end + 1))
                results.append(f"# {fpath.name}:L{ln}\n{block}")
                if len(results) >= max_sites:
                    return results
    return results


def _infer_type_from_expr(expr: Optional[ast.AST], alias_map: Dict[str, str]) -> str:
    if expr is None:
        return ""
    if isinstance(expr, ast.Constant):
        return type(expr.value).__name__
    if isinstance(expr, ast.List):
        return "list"
    if isinstance(expr, ast.Dict):
        return "dict"
    if isinstance(expr, ast.Set):
        return "set"
    if isinstance(expr, ast.Tuple):
        return "tuple"
    if isinstance(expr, ast.Call):
        try:
            func_name = ast.unparse(expr.func)
        except Exception:
            func_name = ""
        if func_name:
            head = func_name.split(".")[0]
            if head in alias_map:
                func_name = alias_map[head] + func_name[len(head):]
            return f"result of {func_name}(...)"
    return ""


def _analyze_symbol_in_file(
    sym: str,
    tree: ast.AST,
    lines: Sequence[str],
    target_line: int,
    alias_map: Dict[str, str],
) -> SymbolTrace:
    trace = SymbolTrace(name=sym)
    parts = sym.split(".")
    base_name = parts[0]

    # Resolve alias mapping
    if base_name in alias_map:
        mapped = alias_map[base_name]
        trace.resolved_target = mapped + ("." + ".".join(parts[1:]) if len(parts) > 1 else "")
        trace.kind = "module_attr"
    elif len(parts) == 1 and hasattr(builtins, base_name):
        trace.resolved_target = f"builtins.{base_name}"
        trace.kind = "builtin"
    elif base_name in COMMON_ALIAS_MODULES:
        mapped = COMMON_ALIAS_MODULES[base_name]
        trace.resolved_target = mapped + ("." + ".".join(parts[1:]) if len(parts) > 1 else "")
        trace.kind = "module_attr"

    # Walk AST for definitions and usages of base_name (or exact self.attr)
    search_attr = parts[1] if len(parts) >= 2 and base_name in {"self", "cls"} else None
    def_lines = set()
    use_lines: List[int] = []

    for node in ast.walk(tree):
        ln = getattr(node, "lineno", 0)
        if ln <= 0:
            continue

        if not search_attr:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == sym:
                trace.kind = "function"
                trace.definitions.append((ln, lines[ln - 1].strip()))
                def_lines.add(ln)
            elif isinstance(node, ast.ClassDef) and node.name == sym:
                trace.kind = "class"
                trace.definitions.append((ln, lines[ln - 1].strip()))
                def_lines.add(ln)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                all_args = list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs)
                if node.args.vararg:
                    all_args.append(node.args.vararg)
                if node.args.kwarg:
                    all_args.append(node.args.kwarg)
                for a in all_args:
                    if a.arg == sym:
                        aln = getattr(a, "lineno", ln)
                        trace.definitions.append((aln, f"参数 `{sym}` in `{node.name}(...)`"))
                        def_lines.add(aln)
                        if a.annotation and hasattr(ast, "unparse"):
                            trace.type_hint = ast.unparse(a.annotation)
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id == sym:
                        trace.definitions.append((ln, lines[ln - 1].strip()))
                        def_lines.add(ln)
                        if not trace.type_hint:
                            trace.type_hint = _infer_type_from_expr(node.value, alias_map)
            elif isinstance(node, ast.AnnAssign):
                if isinstance(node.target, ast.Name) and node.target.id == sym:
                    trace.definitions.append((ln, lines[ln - 1].strip()))
                    def_lines.add(ln)
                    if hasattr(ast, "unparse"):
                        trace.type_hint = ast.unparse(node.annotation)
            elif isinstance(node, ast.Name) and node.id == base_name:
                use_lines.append(ln)
        else:
            # Handle self.attr definitions and usages
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if (
                        isinstance(t, ast.Attribute)
                        and isinstance(t.value, ast.Name)
                        and t.value.id == base_name
                        and t.attr == search_attr
                    ):
                        trace.definitions.append((ln, lines[ln - 1].strip()))
                        def_lines.add(ln)
                        if not trace.type_hint:
                            trace.type_hint = _infer_type_from_expr(node.value, alias_map)
            elif isinstance(node, ast.AnnAssign):
                t = node.target
                if (
                    isinstance(t, ast.Attribute)
                    and isinstance(t.value, ast.Name)
                    and t.value.id == base_name
                    and t.attr == search_attr
                ):
                    trace.definitions.append((ln, lines[ln - 1].strip()))
                    def_lines.add(ln)
                    if hasattr(ast, "unparse"):
                        trace.type_hint = ast.unparse(node.annotation)
            elif (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == base_name
                and node.attr == search_attr
            ):
                use_lines.append(ln)

    trace.definitions = sorted(set(trace.definitions), key=lambda x: x[0])[:6]

    unique_uses = sorted(set(ln for ln in use_lines if ln not in def_lines))
    if target_line > 0:
        ups = [ln for ln in unique_uses if ln < target_line]
        downs = [ln for ln in unique_uses if ln > target_line]
        # Nearest upstream and nearest downstream first
        ups = sorted(ups[-5:])
        downs = downs[:5]
    else:
        ups = unique_uses[:5]
        downs = []

    trace.upstream_uses = [(ln, lines[ln - 1].strip()) for ln in ups if 1 <= ln <= len(lines)]
    trace.downstream_uses = [(ln, lines[ln - 1].strip()) for ln in downs if 1 <= ln <= len(lines)]
    return trace


def _resolve_local_project_def(
    resolved_target: str,
    current_file: str,
    project_dir: str,
) -> str:
    """If resolved_target points to a local module in project_dir, extract definition snippet."""
    if not resolved_target or not current_file:
        return ""
    cur_path = Path(current_file)
    parts = resolved_target.split(".")

    candidate_files: List[Path] = []
    # Relative import like .utils.foo or ..models.Bar
    if resolved_target.startswith("."):
        dot_count = len(resolved_target) - len(resolved_target.lstrip("."))
        rest = resolved_target.lstrip(".").split(".")
        base_dir = cur_path.parent
        for _ in range(dot_count - 1):
            base_dir = base_dir.parent
        if len(rest) >= 2:
            mod_path = base_dir.joinpath(*rest[:-1]).with_suffix(".py")
            candidate_files.append(mod_path)
            candidate_files.append(base_dir.joinpath(*rest) / "__init__.py")
    elif project_dir:
        proj = Path(project_dir)
        for split_idx in range(len(parts), 0, -1):
            sub = proj.joinpath(*parts[:split_idx]).with_suffix(".py")
            candidate_files.append(sub)
            candidate_files.append(proj.joinpath(*parts[:split_idx]) / "__init__.py")

    symbol_name = parts[-1]
    for fpath in candidate_files:
        if not fpath.exists() or not fpath.is_file():
            continue
        try:
            src = fpath.read_text(encoding="utf-8", errors="ignore")
            tree = ast.parse(src)
        except Exception:
            continue
        lines = src.splitlines()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == symbol_name:
                start = getattr(node, "lineno", 1)
                end = min(getattr(node, "end_lineno", start + 25), start + 24)
                snippet = "\n".join(f"{ln:4d} | {lines[ln - 1]}" for ln in range(start, end + 1))
                return f"# 来源: {fpath}\n{snippet}"
    return ""


def _lookup_library_doc(resolved_target: str) -> str:
    """Safely inspect signature and docstring for standard/scientific Python objects."""
    if not resolved_target or resolved_target.startswith("."):
        return ""
    parts = resolved_target.split(".")
    root = parts[0]
    if root not in SAFE_INSPECT_ROOTS:
        return ""

    try:
        if root == "builtins" and len(parts) == 2:
            obj = getattr(builtins, parts[1], None)
        else:
            obj = importlib.import_module(root)
            for idx, attr in enumerate(parts[1:], start=1):
                if hasattr(obj, attr):
                    obj = getattr(obj, attr)
                else:
                    submod_name = ".".join(parts[: idx + 1])
                    try:
                        obj = importlib.import_module(submod_name)
                    except Exception:
                        return ""
        if obj is None:
            return ""
        sig_str = ""
        try:
            sig_str = f"{resolved_target}{inspect.signature(obj)}"
        except Exception:
            sig_str = resolved_target
        doc = inspect.getdoc(obj) or ""
        doc_lines = [ln for ln in doc.splitlines()][:16]
        doc_excerpt = "\n".join(doc_lines)
        if len(doc.splitlines()) > 16:
            doc_excerpt += "\n..."
        return f"{sig_str}\n\n{doc_excerpt}".strip()
    except Exception:
        return ""


def _collect_matlab_syntax_notes(selected_text: str) -> List[str]:
    notes: List[str] = []
    s = selected_text.strip()
    if "{" in s and "}" in s:
        notes.append("元胞数组 (Cell Array `{}`)")
    if "~=" in s:
        notes.append("不等于运算符 (`~=`)")
    if re.search(r"(?:^|[,\[\s\(])~(?=[,\s\)\]])", s):
        notes.append("忽略输出占位符 (`~`)")
    if "@(" in s:
        notes.append("匿名函数句柄 (`@(x)...`)")
    elif re.search(r"@[A-Za-z_][A-Za-z0-9_]*", s):
        notes.append("函数句柄 (`@func`)")
    if ":" in s:
        notes.append("冒号切片 / 展平 (`:` / `end`)")
    if ".'" in s:
        notes.append("非共轭转置 (`.'`)")
    elif re.search(r"[A-Za-z0-9_\)\}\]]'", s):
        notes.append("共轭转置 (`'`)")
    return notes


def _find_matlab_enclosing_function(lines: Sequence[str], target_line: int) -> Tuple[str, str, str]:
    """Find nearest preceding MATLAB `function` header and its comment block."""
    if target_line <= 0 or not lines:
        return "", "", ""
    func_re = re.compile(r"^\s*function\s+(?:(?:\[[^\]]*\]|[A-Za-z_]\w*)\s*=\s*)?([A-Za-z_]\w*)\s*(\([^)]*\))?")
    for ln in range(min(target_line, len(lines)), 0, -1):
        line_str = lines[ln - 1]
        m = func_re.match(line_str)
        if m:
            fname = m.group(1)
            sig = line_str.strip()
            doc_lines: List[str] = []
            for dln in range(ln + 1, min(len(lines) + 1, ln + 12)):
                stripped = lines[dln - 1].strip()
                if stripped.startswith("%"):
                    doc_lines.append(stripped.lstrip("% ").strip())
                else:
                    break
            return fname, sig, "\n".join(doc_lines)
    return "", "", ""


def _analyze_matlab_symbol_in_file(
    sym: str,
    lines: Sequence[str],
    target_line: int,
    project_dir: str,
) -> SymbolTrace:
    trace = SymbolTrace(name=sym)
    parts = sym.split(".")
    base_name = parts[0]

    def_lines = set()
    use_lines: List[int] = []

    assign_re = re.compile(rf"^\s*(?:\[[^\]]*\b{re.escape(sym)}\b[^\]]*\]|{re.escape(sym)})\s*=(?!=)")
    func_param_re = re.compile(rf"^\s*function\b[^%\n]*\b{re.escape(base_name)}\b")
    word_re = re.compile(rf"\b{re.escape(base_name)}\b")

    for ln, raw_line in enumerate(lines, start=1):
        code_part = raw_line.split("%", 1)[0]
        if not code_part.strip():
            continue
        if func_param_re.match(code_part):
            trace.definitions.append((ln, raw_line.strip()))
            def_lines.add(ln)
            if re.match(rf"^\s*function\s+(?:(?:\[[^\]]*\]|[A-Za-z_]\w*)\s*=\s*)?{re.escape(base_name)}\b", code_part):
                trace.kind = "function"
        elif assign_re.match(code_part):
            trace.definitions.append((ln, raw_line.strip()))
            def_lines.add(ln)
        elif word_re.search(code_part):
            use_lines.append(ln)

    trace.definitions = trace.definitions[:6]
    unique_uses = [ln for ln in use_lines if ln not in def_lines]
    if target_line > 0:
        ups = sorted([ln for ln in unique_uses if ln < target_line][-5:])
        downs = [ln for ln in unique_uses if ln > target_line][:5]
    else:
        ups = unique_uses[:5]
        downs = []

    trace.upstream_uses = [(ln, lines[ln - 1].strip()) for ln in ups]
    trace.downstream_uses = [(ln, lines[ln - 1].strip()) for ln in downs]

    # Resolve <base_name>.m inside project_dir
    if project_dir and re.fullmatch(r"[A-Za-z_]\w*", base_name):
        proj = Path(project_dir)
        for mfile in iter_project_py_files(proj):
            if mfile.suffix.lower() == ".m" and mfile.stem == base_name:
                try:
                    mlines = mfile.read_text(encoding="utf-8", errors="ignore").splitlines()
                    snippet = "\n".join(f"{i:4d} | {mlines[i - 1]}" for i in range(1, min(len(mlines), 22) + 1))
                    trace.kind = "function"
                    trace.local_project_def = f"% 来源: {mfile}\n{snippet}"
                except Exception:
                    pass
                break

    return trace


def build_code_context(
    selected_text: str,
    project_dir: str = "",
    window_title: str = "",
    pinned_file: str = "",
    override_file: str = "",
    lines_before: int = 35,
    lines_after: int = 20,
) -> CodeContext:
    """Build complete local Python AST / MATLAB context for the user selection."""
    selection_kind = classify_selection(selected_text)

    candidates = locate_file_candidates(
        selected_text=selected_text,
        project_dir=project_dir,
        window_title=window_title,
        pinned_file=pinned_file,
    )

    chosen_path = override_file or (candidates[0].path if candidates else "")
    code_lang = detect_code_language(selected_text, window_title, chosen_path)
    syntax_notes = (
        _collect_matlab_syntax_notes(selected_text)
        if code_lang == "matlab"
        else _collect_syntax_notes(selected_text)
    )

    start_line = 0
    end_line = 0
    file_hash = ""
    enclosing_scope = ""
    enclosing_signature = ""
    enclosing_docstring = ""
    imports_summary: List[str] = []
    alias_map: Dict[str, str] = {}
    nearby_code = ""
    tree: Optional[ast.AST] = None
    lines: List[str] = []

    if chosen_path and Path(chosen_path).exists():
        p = Path(chosen_path)
        raw = p.read_text(encoding="utf-8", errors="ignore")
        file_hash = hashlib.sha1(raw.encode("utf-8", errors="ignore")).hexdigest()[:16]
        lines = raw.splitlines()
        loc = _find_text_lines(lines, selected_text)
        if loc:
            start_line, end_line = loc
        elif candidates and candidates[0].path == chosen_path:
            start_line, end_line = candidates[0].start_line, candidates[0].end_line

        if start_line > 0:
            win_start = max(1, start_line - lines_before)
            win_end = min(len(lines), end_line + lines_after)
            numbered = []
            for ln in range(win_start, win_end + 1):
                marker = ">>>" if start_line <= ln <= end_line else "   "
                numbered.append(f"{marker} {ln:4d} | {lines[ln - 1]}")
            nearby_code = "\n".join(numbered)

        if code_lang == "matlab":
            if start_line > 0:
                enclosing_scope, enclosing_signature, enclosing_docstring = _find_matlab_enclosing_function(
                    lines, start_line
                )
        else:
            try:
                tree = ast.parse(raw)
            except SyntaxError:
                tree = None

            if tree is not None:
                alias_map, imports_summary = _extract_imports(tree)
                if start_line > 0:
                    enc = _find_enclosing_node(tree, start_line)
                    if enc is not None:
                        enclosing_scope = getattr(enc, "name", "")
                        enclosing_signature = _format_func_signature(enc, lines)
                        doc = ast.get_docstring(enc) or ""
                        if doc:
                            enclosing_docstring = "\n".join(doc.splitlines()[:8])

    primary_symbols = _extract_primary_symbols(selected_text)
    symbol_traces: List[SymbolTrace] = []
    for sym in primary_symbols:
        if code_lang == "matlab":
            tr = _analyze_matlab_symbol_in_file(sym, lines, start_line, project_dir)
        else:
            if tree is not None:
                tr = _analyze_symbol_in_file(sym, tree, lines, start_line, alias_map)
            else:
                tr = SymbolTrace(name=sym)
                head = sym.split(".")[0]
                if head in COMMON_ALIAS_MODULES:
                    rest = sym[len(head):]
                    tr.resolved_target = COMMON_ALIAS_MODULES[head] + rest
                    tr.kind = "module_attr"
                elif "." not in sym and hasattr(builtins, sym):
                    tr.resolved_target = f"builtins.{sym}"
                    tr.kind = "builtin"

            if tr.resolved_target:
                tr.local_project_def = _resolve_local_project_def(
                    tr.resolved_target, chosen_path, project_dir
                )
                if not tr.local_project_def:
                    tr.library_doc = _lookup_library_doc(tr.resolved_target)

        if tr.kind in ("function", "class") and not tr.resolved_target:
            tr.project_callsites = _find_project_callsites(
                sym, chosen_path, start_line, end_line, project_dir
            )

        if (
            sym == selected_text.strip()
            or tr.definitions
            or tr.upstream_uses
            or tr.downstream_uses
            or tr.project_callsites
            or tr.local_project_def
            or tr.library_doc
            or tr.resolved_target
        ):
            symbol_traces.append(tr)

    return CodeContext(
        selected_text=selected_text,
        selection_kind=selection_kind,
        scene_mode="code",
        code_lang=code_lang,
        window_title=window_title,
        file_path=chosen_path,
        file_hash=file_hash,
        start_line=start_line,
        end_line=end_line,
        enclosing_scope=enclosing_scope,
        enclosing_signature=enclosing_signature,
        enclosing_docstring=enclosing_docstring,
        imports_summary=imports_summary,
        nearby_code=nearby_code,
        symbols=symbol_traces[:7],
        syntax_notes=syntax_notes,
        candidate_files=candidates,
    )


_PAPER_PAGE_CACHE: Dict[Tuple[str, float], Tuple[str, List[str]]] = {}


def _load_paper_pages(paper_path: Path) -> Tuple[str, List[str]]:
    """Load and cache text pages from PDF/Markdown/Text literature file."""
    stat = paper_path.stat()
    cache_key = (str(paper_path.resolve()), stat.st_mtime)
    if cache_key in _PAPER_PAGE_CACHE:
        return _PAPER_PAGE_CACHE[cache_key]

    ext = paper_path.suffix.lower()
    pages: List[str] = []
    if ext == ".pdf":
        try:
            import pymupdf

            with pymupdf.open(str(paper_path)) as doc:
                for page in doc:
                    pages.append(page.get_text("text") or "")
        except Exception:
            try:
                import pdfplumber

                with pdfplumber.open(str(paper_path)) as pdf:
                    for page in pdf.pages:
                        pages.append(page.extract_text() or "")
            except Exception:
                pages = []
    else:
        raw = paper_path.read_text(encoding="utf-8", errors="ignore")
        # Split long markdown/txt into ~3000-char pseudo-pages for clean matching
        chunk_size = 3000
        pages = [raw[i : i + chunk_size] for i in range(0, len(raw), chunk_size)] or [raw]

    full_hash = hashlib.sha1("\n".join(pages[:5]).encode("utf-8", errors="ignore")).hexdigest()[:16]
    if len(_PAPER_PAGE_CACHE) > 8:
        _PAPER_PAGE_CACHE.clear()
    _PAPER_PAGE_CACHE[cache_key] = (full_hash, pages)
    return full_hash, pages


def _normalize_paper_text(text: str, keep_hyphen: bool = False) -> str:
    # Join PDF line-wrap hyphenations and collapse whitespace for robust matching
    rep = "-" if keep_hyphen else ""
    t = re.sub(r"-\s*\n\s*", rep, text)
    t = re.sub(r"\s+", " ", t)
    return t.strip()


def classify_paper_selection(selected_text: str) -> str:
    s = _normalize_paper_text(selected_text, keep_hyphen=True)
    words = s.split()
    if len(s) <= 48 and len(words) <= 5 and not any(ch in s for ch in ".?!。？！;；"):
        return "term"
    return "passage"


def build_paper_context(
    selected_text: str,
    paper_file: str = "",
    window_title: str = "",
    recent_snippets: Optional[Sequence[str]] = None,
) -> CodeContext:
    """Build literature reading context from bound PDF/text file and rolling window memory."""
    sel_kind = classify_paper_selection(selected_text)
    sel_keep = _normalize_paper_text(selected_text, keep_hyphen=True).lower()
    sel_join = _normalize_paper_text(selected_text, keep_hyphen=False).lower()

    file_hash = ""
    paper_abstract = ""
    match_page = 0
    surrounding = ""
    chosen_file = ""

    if paper_file and Path(paper_file).exists() and Path(paper_file).is_file():
        p = Path(paper_file)
        chosen_file = str(p)
        try:
            file_hash, pages = _load_paper_pages(p)
            if pages:
                first_norm = _normalize_paper_text(pages[0], keep_hyphen=True)
                paper_abstract = first_norm[:1100]
                probe_pairs = [
                    (sel_keep, True),
                    (sel_join, False),
                ]
                if len(sel_keep) > 45:
                    probe_pairs.append((sel_keep[:45], True))
                if len(sel_join) > 45:
                    probe_pairs.append((sel_join[:45], False))

                for probe, kh in probe_pairs:
                    if not probe:
                        continue
                    found = False
                    for page_idx, raw_page in enumerate(pages, start=1):
                        norm_page = _normalize_paper_text(raw_page, keep_hyphen=kh)
                        pos = norm_page.lower().find(probe)
                        if pos != -1:
                            match_page = page_idx
                            start_c = max(0, pos - 850)
                            end_c = min(len(norm_page), pos + len(probe) + 650)
                            surrounding = norm_page[start_c:end_c]
                            found = True
                            break
                    if found:
                        break
        except Exception:
            pass

    cleaned_recent = [
        _normalize_paper_text(sn, keep_hyphen=True)
        for sn in (recent_snippets or [])
        if sn.strip() and _normalize_paper_text(sn, keep_hyphen=True).lower() != sel_keep
    ]

    return CodeContext(
        selected_text=selected_text,
        selection_kind=sel_kind,
        scene_mode="paper",
        code_lang="text",
        window_title=window_title,
        file_path=chosen_file,
        file_hash=file_hash,
        start_line=match_page,
        end_line=match_page,
        paper_abstract=paper_abstract,
        paper_match_page=match_page,
        paper_surrounding=surrounding,
        paper_recent_snippets=cleaned_recent[-4:],
    )
