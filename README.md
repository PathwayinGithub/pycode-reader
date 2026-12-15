# PyCode Reader — 双模式划词精读助手（代码精读 + 学术文献精读）

有道词典式弹出窗口，支持一键切换两大阅读场景，方便在 Antigravity / Codex / VS Code / MATLAB / PDF 阅读器中随时划词查询。

## 两大场景模式（弹窗顶栏一键切换）

1. **💻 代码精读（Python / MATLAB）**
   - 自动识别 `.py` 与 `.m` 脚本，绑定项目目录后自动定位文件与精确行号。
   - **Python**：基于 `ast` 与 `inspect` 提取所在函数/类、导入别名、变量定义与上下游流向、跨文件源码与官方库函数签名。
   - **MATLAB**：提取所在 `function` 签名与注释、变量赋值/上下游引用、项目内同名 `.m` 函数源码，并说明矩阵切片、元胞 `{}`、结构体、忽略输出 `~` 等语法用法。
2. **📖 文献精读（学术翻译 + 关键名词背景）**
   - **整句/段落**：输出学术中文翻译 + 段落逻辑与上下文联系 + 3～6 个关键专业名词（是什么 + 起什么功能 + 文中作用）。
   - **单个术语/缩写**：讲清学术译名、背景原理/功能角色以及在当前文献上下文中的意义。
   - **上下文获取**：可拖拽/绑定本地 `.pdf`（通过 `pymupdf` 匹配页码与前后文及首页摘要）或 `.md`/`.txt`；未绑定文件时自动记录同窗口近期已读段落作为滑窗上下文。

## 弹出窗与触发方式

- **鼠标划词浮标**：拖选内容后光标旁出现 **`Py/M 释`** 或 **`文献 译`** 小浮标（不抢焦点、3.6 秒自动消失）。
- **全局快捷键 `Alt+Q`** 或 **双击 `Ctrl+C`**：直接弹出卡片并恢复原剪贴板。
- **有道式失焦收起 + `📌` 钉住**：未钉住时点回原窗口或按 `Esc` 自动收起；点亮 **`📌`** 固定对照阅读或继续追问；点 **`⤢`** 可展开绑定项目/绑定文献/历史记录。

## 在新电脑安装与启动（Windows）

1. 克隆仓库并安装 Python 依赖（Python 3.9+ / Anaconda）：
   ```powershell
   git clone <你的 private 仓库地址>
   cd tool_read_pycode
   pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
   ```
2. 登录任一订阅 CLI（或直接在工具 **⚙ 设置** 中填写 OpenAI 兼容 / Gemini API Key）：
   - **Antigravity CLI (`agy`，默认)**：
     ```powershell
     irm https://antigravity.google/cli/install.ps1 | iex
     agy login
     ```
   - **Codex CLI (`codex`)**：安装 Codex 桌面端或 `npm install -g @openai/codex` 后执行 `codex login`。
3. 双击 `start_tool.bat`（或运行 `python app.py`）启动；关闭窗口会收缩到右下角系统托盘。首次运行会自动生成本地 `config.json` 与 `reader_data.db`（已加入 `.gitignore`，不会上传个人路径、密钥或历史记录）。
