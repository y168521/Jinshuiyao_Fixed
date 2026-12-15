#!/bin/sh
# 金水谣 · commit-msg hook（JS-20261215-23）：提交信息必须关联已闭环且合规的 CR 台账
# 规范源：tools/commit-msg-hook-wrapper.sh（install_hooks.py 复制到 .git/hooks/commit-msg）
_to_win() {
  case "$1" in
    /?/*)
      _d=${1#/}; _drv=${_d%%/*}; _rest=${_d#*/}
      printf '%s' "${_drv}:/${_rest}"
      ;;
    *) printf '%s' "$1" ;;
  esac
}
ROOT=$(git rev-parse --show-toplevel 2>/dev/null)
if [ -z "$ROOT" ]; then
  ROOT=$(pwd)
fi
ROOT=$(_to_win "$ROOT")
PY=""
for CAND in \
  "E:/Python314/python.exe" \
  "E:/Project_Env/jinshuiyao_env/Scripts/python.exe" \
  "D:/Project_Env/jinshuiyao_env/Scripts/python.exe" \
  "C:/Python314/python.exe" \
  "$LOCALAPPDATA/Jinshuiyao/venv/Scripts/python.exe"; do
  if [ -f "$CAND" ]; then PY="$CAND"; break; fi
done
if [ -z "$PY" ]; then
  PY=$(command -v python 2>/dev/null || command -v python3 2>/dev/null)
fi
if [ -z "$PY" ]; then
  echo "[commit-msg] FAIL 找不到 python，无法校验 CR（不等于通过）" >&2
  exit 1
fi
"$PY" "$ROOT/tools/check_commit_msg.py" "$1"
