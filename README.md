# PyCode Reader — 双模式划词精读助手（Windows + macOS）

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
- **全局快捷键**：Windows 默认 **`Alt+Q`**；macOS 默认 **`Ctrl+Alt+Q`**（`Control + Option + Q`，避免误触发 Option 输入特殊字符）。
- **快速双击复制**：Windows 连续两次 **`Ctrl+C`** / macOS 连续两次 **`Cmd+C`** 即可直接弹出卡片并恢复原剪贴板。
- **有道式失焦收起 + `📌` 钉住**：未钉住时点回原窗口或按 `Esc` 自动收起；点亮 **`📌`** 固定对照阅读或继续追问；点 **`⤢`** 可展开绑定项目/绑定文献/历史记录。

---

## 安装与启动

### 1. Windows 安装与启动
```powershell
git clone https://github.com/PathwayinGithub/pycode-reader.git
cd pycode-reader
pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```
- 登录任一订阅 CLI：`agy`（`irm https://antigravity.google/cli/install.ps1 | iex` 后运行 `agy login`）或 `codex`（或直接在弹窗 **⚙ 设置** 填写 API Key）。
- 双击 `start_tool.bat`（或运行 `python app.py`）启动。

### 2. macOS 安装与启动
```bash
git clone https://github.com/PathwayinGithub/pycode-reader.git
cd pycode-reader
pip3 install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
```
- 登录任一订阅 CLI：
  - `agy`：`curl -fsSL https://antigravity.google/cli/install.sh | sh` 后运行 `agy login`
  - 或 `codex`：`npm install -g @openai/codex` 后运行 `codex login`
- 启动：在终端运行 `python3 app.py`，或直接双击 `start_mac.command`（首次双击若提示未授权，右键 `start_mac.command` → 打开，或运行 `chmod +x start_mac.command`）。
- **macOS 权限提示（重要）**：
  - **无需额外权限即可用**：连续按两次 **`Cmd+C`** 触发弹窗。
  - **若需使用“全局快捷键 / 鼠标划词浮标 / 自动模拟 Cmd+C”**：请在 **系统设置 → 隐私与安全性 → 辅助功能（Accessibility）** 中勾选你启动本工具的终端（如 Terminal / iTerm2 / Warp）或 Python。
  - **若需读取其他应用的窗口标题文件名**：可在 **隐私与安全性 → 屏幕录制** 中按需勾选（不勾选也完全正常使用，代码会自动在绑定项目目录内匹配片段）。

首次运行会在本地自动生成 `config.json` 与 `reader_data.db`（已加入 `.gitignore`，不会上传个人路径、密钥或历史记录）。
