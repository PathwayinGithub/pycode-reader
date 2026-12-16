"""LLM backend adapters (agy CLI, codex CLI, OpenAI-compatible API, Gemini API)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Dict, Generator, List, Optional, Tuple

import requests

from py_context import CodeContext
from storage import AppConfig


CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CLI_WORK_DIR = Path(__file__).resolve().parent / "_cli_scratch"

AGY_SUGGESTED_MODELS = [
    "gemini-4-hydrogen-low",
    "gemini-4-hydrogen-medium",
    "gemini-4-hydrogen-high",
    "gemini-4-carbon-low",
    "gemini-4-neon-low",
]

CODEX_SUGGESTED_MODELS = [
    "gpt-5.6-luna",
    "gpt-6-luna",
    "gpt-5.6-sol",
    "gpt-6-sol",
]


def _ensure_cli_workdir() -> str:
    CLI_WORK_DIR.mkdir(parents=True, exist_ok=True)
    return str(CLI_WORK_DIR)


def _build_cli_env(extra_bin_dir: Optional[str] = None) -> Dict[str, str]:
    """Ensure GUI-launched subprocesses can find agy/codex/node on macOS and Windows."""
    env = os.environ.copy()
    if sys.platform != "win32":
        home = Path.home()
        extra_paths = [
            "/opt/homebrew/bin",
            "/usr/local/bin",
            str(home / ".local" / "bin"),
            str(home / ".agy" / "bin"),
            str(home / ".npm-global" / "bin"),
        ]
        if extra_bin_dir:
            extra_paths.insert(0, extra_bin_dir)
        cur_path = env.get("PATH", "")
        parts = [p for p in cur_path.split(os.pathsep) if p]
        for ep in reversed(extra_paths):
            if ep not in parts and Path(ep).exists():
                parts.insert(0, ep)
        env["PATH"] = os.pathsep.join(parts)
    return env


def find_agy_executable(configured_path: str = "") -> Optional[str]:
    if configured_path and Path(configured_path).exists():
        return str(Path(configured_path))
    in_path = shutil.which("agy") or shutil.which("agy.exe")
    if in_path:
        return in_path
    home = Path.home()
    if sys.platform == "win32":
        candidates = [
            home / "AppData" / "Local" / "agy" / "bin" / "agy.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe",
        ]
    else:
        candidates = [
            home / ".local" / "bin" / "agy",
            home / ".agy" / "bin" / "agy",
            Path("/opt/homebrew/bin/agy"),
            Path("/usr/local/bin/agy"),
            Path("/Applications/Antigravity.app/Contents/Resources/app/bin/agy"),
            Path("/Applications/Antigravity.app/Contents/Resources/bin/agy"),
        ]
    for c in candidates:
        if c.exists() and c.is_file():
            return str(c)
    return None


def find_codex_executable(configured_path: str = "") -> Optional[str]:
    if configured_path and Path(configured_path).exists():
        return str(Path(configured_path))
    in_path = shutil.which("codex") or shutil.which("codex.exe")
    if in_path:
        return in_path
    home = Path.home()
    if sys.platform == "win32":
        candidates = [
            home / ".codex" / "plugins" / ".plugin-appserver" / "codex.exe",
            home / ".codex" / ".sandbox-bin" / "codex.exe",
        ]
    else:
        candidates = [
            Path("/opt/homebrew/bin/codex"),
            Path("/usr/local/bin/codex"),
            home / ".npm-global" / "bin" / "codex",
            home / ".local" / "bin" / "codex",
            Path("/Applications/Codex.app/Contents/Resources/codex"),
        ]
        nvm_dir = home / ".nvm" / "versions" / "node"
        if nvm_dir.exists():
            for node_ver in sorted(nvm_dir.iterdir(), reverse=True):
                candidates.append(node_ver / "bin" / "codex")
    for c in candidates:
        if c.exists() and c.is_file():
            return str(c)
    return None


def get_active_model_name(cfg: AppConfig) -> str:
    if cfg.backend == "agy_cli":
        return cfg.agy_model
    if cfg.backend == "codex_cli":
        return cfg.codex_model
    if cfg.backend == "openai_api":
        return cfg.openai_model
    if cfg.backend == "gemini_api":
        return cfg.gemini_model
    return cfg.agy_model


def _build_paper_explain_prompt(ctx: CodeContext, language: str = "zh") -> Tuple[str, str]:
    context_text = ctx.to_prompt_context()
    if len(context_text) > 10500:
        context_text = context_text[:10500] + "\n...[上下文过长已截断]"

    sel_text = ctx.selected_text.strip()
    if len(sel_text) > 3000:
        sel_text = sel_text[:3000] + "\n...[选区过长已截断]"

    if language == "en":
        system_msg = (
            "You are a concise academic literature reading assistant. Do NOT use any tools, do NOT read/write files, "
            "and do NOT run commands—use only the excerpt and document context provided."
        )
        if ctx.selection_kind == "term":
            user_msg = f"""Explain the selected academic term/phrase in context so the reader understands both its background and its role in this paper.

Selected term:
> {sel_text}

Literature context:
{context_text or "(No surrounding document excerpt bound; explain using domain knowledge and window title if any.)"}

Reply concisely in Markdown:
### 1. Definition & Domain
### 2. What It Is & How It Functions (Background)
### 3. Role in This Paper's Context"""
        else:
            user_msg = f"""Translate and break down the selected academic excerpt in context.

Selected passage:
> {sel_text}

Literature context:
{context_text or "(No surrounding document excerpt bound.)"}

Reply concisely in Markdown:
### 1. Plain Academic Summary / Translation
### 2. Logical Role in Context
### 3. Key Terms & Concepts (What each key noun/method is and what function it serves)"""
        return system_msg, user_msg

    system_msg = (
        "你是一个专业的科研文献精读助手。"
        "禁止调用任何外部工具、禁止读写文件或执行命令——仅依据提示词中给出的选中文本、文献上下文和前文记忆回答。"
        "翻译要忠实学术表达，名词解释要讲清“是什么、起什么功能、为什么出现在这里”；没有看到的文献细节不要臆测。"
    )
    if ctx.selection_kind == "term":
        user_msg = f"""用户正在精读科研文献，请结合上下文解释下面选中的**关键词 / 专业名词 / 缩写**（帮助理解背景和文献含义）。

选中的词或短语:
> {sel_text}

文献上下文（含绑定全文匹配页 / 摘要 / 同窗口已读前文）:
{context_text or "（暂未绑定本地文献文件，请结合学科背景与窗口标题作答）"}

请用简洁清晰的中文 Markdown 按以下结构回答：
### 1. 学术译名与所属领域
- 给出准确的中文学术译名（如为缩写请还原英文全称）。

### 2. 它是什么 & 起什么功能（背景补齐）
- 讲清楚它本质上是什么（结构、分子、脑区、细胞类型、算法、指标或实验方法）、**核心起什么功能/作用**。

### 3. 在当前文献上下文中的作用
- 结合上方给出的前文/页面上下文，说明作者在这里提到它想证明什么、承接或解释了什么现象（若无上下文仅说明常见研究语境）。"""
    else:
        user_msg = f"""用户正在精读科研文献，请结合上下文对下面选中的**句子或段落**做学术翻译并拆解关键名词。

选中的文献段落:
> {sel_text}

文献上下文（含绑定全文匹配页 / 摘要 / 同窗口已读前文）:
{context_text or "（暂未绑定本地文献文件，请结合段落本身与窗口标题作答）"}

请用简洁清晰的中文 Markdown 按以下结构回答：
### 1. 学术中文翻译
- 通顺、忠实、符合科研习惯的中文翻译（核心英文专业词可在首次出现时用括号保留英文原词）。

### 2. 段落核心意思与上下文联系
- 一两句话点明这段在论证什么、与前后文的逻辑关系（因果、转折、实验设计还是结论推演）。

### 3. 关键词 / 关键名词精讲
- 挑出这段中最影响理解的 **3～6 个关键专业名词、机制、指标或方法**，逐条说明：
  - **名词**：它是什么 + 在系统/实验中**起什么功能** + 在本段里的具体含义。"""

    return system_msg, user_msg


def build_explain_prompt(ctx: CodeContext, language: str = "zh") -> Tuple[str, str]:
    """Return (system_instruction, user_prompt) tailored for Python/MATLAB code or literature reading."""
    if ctx.scene_mode == "paper":
        return _build_paper_explain_prompt(ctx, language)

    context_text = ctx.to_prompt_context()
    if len(context_text) > 10500:
        context_text = context_text[:10500] + "\n...[上下文过长已截断]"

    sel_text = ctx.selected_text.strip()
    if len(sel_text) > 2500:
        sel_text = sel_text[:2500] + "\n...[选区过长已截断]"

    lang_display = "MATLAB" if ctx.code_lang == "matlab" else "Python"
    fence = "matlab" if ctx.code_lang == "matlab" else "python"

    if language == "en":
        system_msg = (
            f"You are a concise {lang_display} code-reading tutor. Do NOT use any tools, do NOT read/write files, "
            "and do NOT run commands—all available context is already included in the prompt. "
            "Never invent unseen files or variable behavior; state clearly if something cannot be inferred."
        )
        user_msg = f"""Explain the selected {lang_display} target ({ctx.selection_kind}) for someone reading this codebase and learning {lang_display} idioms.

Selected code / symbol:
```{fence}
{sel_text}
```

Extracted project context:
{context_text}

Reply concisely in Markdown using these sections:
### 1. What It Does Here (In One Sentence)
### 2. Context & Data Flow
- Role inside the enclosing function/script, upstream inputs, downstream effects, and inferred data type/shape (only cite what is visible).
### 3. {lang_display} / Library Usage Guide
- Explain the key functions, methods, or syntax used here (signature, key parameters, return value, and general usage).
### 4. Pitfalls / Tips (optional, skip if trivial)"""
    else:
        guide_detail = (
            "拆解这里用到的关键 MATLAB 内置/工具箱函数或语法（如矩阵维度、冒号切片、`cell {}`、`struct`、`~` 忽略输出、`@` 函数句柄等）**通用是什么意思**。"
            if ctx.code_lang == "matlab"
            else "拆解这里用到的关键函数、方法或 Python 语法（如切片、推导式、装饰器、广播、`with`、生成器等）**通用是什么意思**。"
        )
        system_msg = (
            f"你是一个简洁高效的 {lang_display} 代码阅读与学习助手。"
            "禁止调用任何外部工具、禁止读写文件或执行命令——所有可用上下文已经附在提示词中。"
            "严格基于给定代码与本地上下文信息解释；没有看到的内容不要臆测，不确定请明说。"
        )
        user_msg = f"""请结合上下文，为正在读项目代码并学习 {lang_display} 写法的用户解释下面选中的内容（识别类型: `{ctx.selection_kind}`）。

选中的代码 / 变量 / 函数:
```{fence}
{sel_text}
```

自动提取的项目上下文与符号/文档信息:
{context_text}

请用简洁清晰的中文 Markdown 按以下结构回答（不要废话和客套）：
### 1. 一句话作用
直接说清楚这段代码 / 这个变量 / 这个函数**在这里**核心在干嘛。

### 2. 结合上下文的文字走读与关键字流向
- **文字走读**：用一段通俗连贯的大白话，按执行顺序把代码内部操作串起来讲清楚（例如：函数读取了哪些参数 → 先把什么转换成什么中间变量 → 调用了什么关键操作 → 最后返回或替换了什么；如果选中的是单个变量，就说明它代表什么、是怎么算出来的）。
- **关键字流向**：逐条列出这里最关键的变量、参数或函数本身，说清楚**它是什么、上游从哪来 / 在哪里调用了该函数及传入了什么、下游又流向了哪里**（严格结合上方提取的赋值行、调用点和实参名；如果当前上下文中没看到外部调用点，请如实写“当前上下文未见外部调用处”，不要编造）：
  - **`<关键字1>`**：...
  - **`<关键字2>`**：...

### 3. {lang_display} / 库函数用法精讲
- {guide_detail}
- 写明常用参数、返回值形式，以及一个简短好懂的通用示例。

### 4. 注意事项 / 易错点（如无明显坑可省略）"""

    return system_msg, user_msg


def build_followup_prompt(
    ctx: CodeContext,
    previous_answer: str,
    history_qa: List[Tuple[str, str]],
    question: str,
    language: str = "zh",
) -> Tuple[str, str]:
    context_text = ctx.to_prompt_context()
    if len(context_text) > 7000:
        context_text = context_text[:7000] + "\n...[已截断]"
    prev_short = previous_answer[:3500]

    qa_lines = []
    for q, a in history_qa[-4:]:
        qa_lines.append(f"Q: {q}\nA: {a[:1200]}")
    qa_block = "\n\n".join(qa_lines)

    if ctx.scene_mode == "paper":
        sel_block = f"> {ctx.selected_text[:1500]}"
        if language == "en":
            system_msg = "You are a concise academic literature reading assistant. Answer directly without using tools."
            user_msg = (
                f"Original excerpt:\n{sel_block}\n\n"
                f"Literature context:\n{context_text}\n\n"
                f"Initial explanation:\n{prev_short}\n\n"
                + (f"Previous follow-ups:\n{qa_block}\n\n" if qa_block else "")
                + f"User's new question: {question}\n\nReply concisely and accurately in Markdown."
            )
        else:
            system_msg = "你是专业的科研文献精读助手。不要调用任何工具，直接紧扣文献上下文回答追问。"
            user_msg = (
                f"原始选中文献内容:\n{sel_block}\n\n"
                f"文献上下文:\n{context_text}\n\n"
                f"之前的翻译与解释:\n{prev_short}\n\n"
                + (f"历史追问:\n{qa_block}\n\n" if qa_block else "")
                + f"用户新追问: {question}\n\n请紧扣文献上下文与学科背景，用简洁中文 Markdown 直接回答。"
            )
        return system_msg, user_msg

    fence = "matlab" if ctx.code_lang == "matlab" else "python"
    lang_display = "MATLAB" if ctx.code_lang == "matlab" else "Python"
    if language == "en":
        system_msg = f"You are a concise {lang_display} code-reading tutor. Answer directly without using tools."
        user_msg = (
            f"Original selection:\n```{fence}\n{ctx.selected_text[:1500]}\n```\n\n"
            f"Context:\n{context_text}\n\n"
            f"Initial explanation:\n{prev_short}\n\n"
            + (f"Previous follow-ups:\n{qa_block}\n\n" if qa_block else "")
            + f"User's new question: {question}\n\nReply concisely and accurately in Markdown."
        )
    else:
        system_msg = f"你是简洁高效的 {lang_display} 代码阅读助手。不要调用任何工具，直接回答用户追问。"
        user_msg = (
            f"原始选中内容:\n```{fence}\n{ctx.selected_text[:1500]}\n```\n\n"
            f"代码上下文:\n{context_text}\n\n"
            f"之前的解释:\n{prev_short}\n\n"
            + (f"历史追问:\n{qa_block}\n\n" if qa_block else "")
            + f"用户新追问: {question}\n\n请紧扣上述代码和上下文，用简洁中文 Markdown 直接回答。"
        )
    return system_msg, user_msg


def _terminate_proc(proc: Optional[subprocess.Popen]) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except Exception:
                proc.kill()
    except Exception:
        pass


def stream_explain(
    cfg: AppConfig,
    system_msg: str,
    user_msg: str,
    cancel_event: Optional[threading.Event] = None,
) -> Generator[Tuple[str, str], None, None]:
    """
    Yield streaming events:
      ("delta", chunk_str)
      ("replace", full_text_str)
      ("error", error_msg)
    """
    backend = cfg.backend
    if backend == "agy_cli":
        yield from _stream_agy_cli(cfg, system_msg, user_msg, cancel_event)
    elif backend == "codex_cli":
        yield from _stream_codex_cli(cfg, system_msg, user_msg, cancel_event)
    elif backend == "openai_api":
        yield from _stream_openai_api(cfg, system_msg, user_msg, cancel_event)
    elif backend == "gemini_api":
        yield from _stream_gemini_api(cfg, system_msg, user_msg, cancel_event)
    else:
        yield ("error", f"未知后端: {backend}")


def _stream_agy_cli(
    cfg: AppConfig,
    system_msg: str,
    user_msg: str,
    cancel_event: Optional[threading.Event],
) -> Generator[Tuple[str, str], None, None]:
    exe = find_agy_executable(cfg.agy_path)
    if not exe:
        install_cmd = (
            "`irm https://antigravity.google/cli/install.ps1 | iex`"
            if sys.platform == "win32"
            else "`curl -fsSL https://antigravity.google/cli/install.sh | sh`"
        )
        yield (
            "error",
            f"未找到 `agy` CLI。请在设置中指定路径，或先在终端运行：\n{install_cmd}",
        )
        return

    combined_prompt = f"{system_msg}\n\n{user_msg}"
    cmd = [
        exe,
        f"--print={combined_prompt}",
        "--model",
        cfg.agy_model or "gemini-4-hydrogen-low",
        "--effort",
        cfg.agy_effort or "low",
        "--disable-slash-commands",
        "--output-format",
        "stream-json",
    ]

    proc: Optional[subprocess.Popen] = None
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=_ensure_cli_workdir(),
            env=_build_cli_env(str(Path(exe).parent)),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=CREATE_NO_WINDOW,
        )
        got_delta = False
        final_response = ""
        had_error_step = False

        assert proc.stdout is not None
        for raw_line in proc.stdout:
            if cancel_event and cancel_event.is_set():
                _terminate_proc(proc)
                return
            line = raw_line.strip()
            if not line or not line.startswith("{"):
                continue
            try:
                evt = json.loads(line)
            except json.JSONDecodeError:
                continue

            ev_type = evt.get("event")
            if ev_type == "step_update":
                su = evt.get("step_update", {})
                stype = su.get("step_type")
                if stype == "agent_response":
                    delta = su.get("text_delta", "")
                    if delta:
                        got_delta = True
                        yield ("delta", delta)
                elif stype == "error_message":
                    had_error_step = True
                    msg = su.get("error_message") or su.get("message") or ""
                    if msg:
                        yield ("error", f"agy CLI 返回错误: {msg}")
            elif ev_type == "result":
                res = evt.get("result", {})
                status = res.get("status", "")
                resp = res.get("response", "")
                if resp:
                    final_response = resp
                if status and status != "SUCCESS":
                    err_txt = res.get("error") or status
                    yield ("error", f"agy CLI 执行失败 ({status}): {err_txt}")

        ret = proc.wait(timeout=5)
        stderr_text = proc.stderr.read().strip() if proc.stderr else ""
        if cancel_event and cancel_event.is_set():
            return
        if not got_delta and final_response:
            yield ("replace", final_response)
        elif not got_delta and not final_response:
            if had_error_step or ret != 0:
                detail = stderr_text or "请检查网络/代理或执行 `agy login --status` 确认登录状态。"
                yield ("error", f"agy CLI 未返回文本 (exit={ret})。\n{detail}")
    except Exception as exc:
        _terminate_proc(proc)
        yield ("error", f"调用 agy CLI 出错: {exc}")


def _stream_codex_cli(
    cfg: AppConfig,
    system_msg: str,
    user_msg: str,
    cancel_event: Optional[threading.Event],
) -> Generator[Tuple[str, str], None, None]:
    exe = find_codex_executable(cfg.codex_path)
    if not exe:
        yield (
            "error",
            "未找到 `codex` CLI。请在设置中指定路径，或先安装 Codex CLI（例如 `npm install -g @openai/codex`）。",
        )
        return

    combined_prompt = f"{system_msg}\n\n{user_msg}"
    effort = cfg.codex_effort or "low"
    cmd = [
        exe,
        "exec",
        "-m",
        cfg.codex_model or "gpt-5.6-luna",
        "-c",
        f'model_reasoning_effort="{effort}"',
        "-s",
        "read-only",
        "--skip-git-repo-check",
        "--json",
        "-",
    ]

    proc: Optional[subprocess.Popen] = None
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=_ensure_cli_workdir(),
            env=_build_cli_env(str(Path(exe).parent)),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=CREATE_NO_WINDOW,
        )
        assert proc.stdin is not None
        proc.stdin.write(combined_prompt)
        proc.stdin.close()

        accumulated = ""
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            if cancel_event and cancel_event.is_set():
                _terminate_proc(proc)
                return
            line = raw_line.strip()
            if not line or not line.startswith("{"):
                continue
            try:
                evt = json.loads(line)
            except json.JSONDecodeError:
                continue

            etype = evt.get("type", "")
            if etype in ("item.agent_message.delta", "agent_message.delta"):
                delta = evt.get("delta", "")
                if delta:
                    accumulated += delta
                    yield ("delta", delta)
            elif etype == "item.completed":
                item = evt.get("item", {})
                if item.get("type") == "agent_message":
                    txt = item.get("text", "")
                    if txt:
                        accumulated = txt
                        yield ("replace", txt)
            elif etype in ("error", "turn.failed"):
                err = evt.get("error", {})
                msg = err.get("message") if isinstance(err, dict) else str(evt.get("message") or evt)
                yield ("error", f"codex CLI 返回错误: {msg}")

        ret = proc.wait(timeout=5)
        stderr_text = proc.stderr.read().strip() if proc.stderr else ""
        if cancel_event and cancel_event.is_set():
            return
        if not accumulated and ret != 0:
            yield ("error", f"codex CLI 执行失败 (exit={ret})。\n{stderr_text}")
    except Exception as exc:
        _terminate_proc(proc)
        yield ("error", f"调用 codex CLI 出错: {exc}")


def _stream_openai_api(
    cfg: AppConfig,
    system_msg: str,
    user_msg: str,
    cancel_event: Optional[threading.Event],
) -> Generator[Tuple[str, str], None, None]:
    if not cfg.openai_api_key.strip():
        yield ("error", "未配置 OpenAI 兼容 API Key，请在设置中填写。")
        return
    base = cfg.openai_base_url.rstrip("/")
    url = f"{base}/chat/completions"
    headers = {
        "Authorization": f"Bearer {cfg.openai_api_key.strip()}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": cfg.openai_model or "gpt-5.6-luna",
        "stream": True,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": system_msg},
            {"role": "user", "content": user_msg},
        ],
    }
    try:
        with requests.post(url, headers=headers, json=payload, stream=True, timeout=45) as resp:
            if resp.status_code >= 400:
                yield ("error", f"OpenAI API 错误 HTTP {resp.status_code}: {resp.text[:400]}")
                return
            for line in resp.iter_lines(decode_unicode=True):
                if cancel_event and cancel_event.is_set():
                    return
                if not line or not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                choices = obj.get("choices") or []
                if choices:
                    delta = (choices[0].get("delta") or {}).get("content") or ""
                    if delta:
                        yield ("delta", delta)
    except Exception as exc:
        yield ("error", f"请求 OpenAI API 失败: {exc}")


def _stream_gemini_api(
    cfg: AppConfig,
    system_msg: str,
    user_msg: str,
    cancel_event: Optional[threading.Event],
) -> Generator[Tuple[str, str], None, None]:
    if not cfg.gemini_api_key.strip():
        yield ("error", "未配置 Gemini API Key，请在设置中填写。")
        return
    model = cfg.gemini_model or "gemini-4-hydrogen"
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}"
        f":streamGenerateContent?alt=sse&key={cfg.gemini_api_key.strip()}"
    )
    payload = {
        "systemInstruction": {"parts": [{"text": system_msg}]},
        "contents": [{"role": "user", "parts": [{"text": user_msg}]}],
        "generationConfig": {"temperature": 0.2},
    }
    try:
        with requests.post(url, json=payload, stream=True, timeout=45) as resp:
            if resp.status_code >= 400:
                yield ("error", f"Gemini API 错误 HTTP {resp.status_code}: {resp.text[:400]}")
                return
            for line in resp.iter_lines(decode_unicode=True):
                if cancel_event and cancel_event.is_set():
                    return
                if not line or not line.startswith("data:"):
                    continue
                try:
                    obj = json.loads(line[5:].strip())
                except json.JSONDecodeError:
                    continue
                for cand in obj.get("candidates") or []:
                    parts = (cand.get("content") or {}).get("parts") or []
                    for part in parts:
                        txt = part.get("text") or ""
                        if txt:
                            yield ("delta", txt)
    except Exception as exc:
        yield ("error", f"请求 Gemini API 失败: {exc}")
