#!/bin/bash
set -e
cd "$(dirname "$0")"

# Include Homebrew and common user bin paths for agy/codex/python
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$HOME/.agy/bin:$PATH"

PY_BIN=""
for cand in \
  "$HOME/miniforge3/bin/python3" \
  "$HOME/miniconda3/bin/python3" \
  "$HOME/anaconda3/bin/python3" \
  "/opt/homebrew/anaconda3/bin/python3" \
  "$(command -v python3 2>/dev/null || true)"; do
  if [ -n "$cand" ] && [ -x "$cand" ]; then
    if "$cand" -c "import PyQt5" >/dev/null 2>&1; then
      PY_BIN="$cand"
      break
    elif [ -z "$PY_BIN" ]; then
      PY_BIN="$cand"
    fi
  fi
done

if [ -z "$PY_BIN" ]; then
  echo "[PyCode Reader] 未找到 python3，请先安装 Python / Miniforge 并执行 pip install -r requirements.txt"
  read -r -p "按回车退出..."
  exit 1
fi

echo "Using Python: $PY_BIN"
exec "$PY_BIN" "$(pwd)/app.py" "$@"
