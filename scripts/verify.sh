#!/usr/bin/env bash
# ローカル検証スクリプト: py_compile → pyflakes → 最低限のimport確認 をまとめて実行する。
#
# shared/ は単体では動作しない共通モジュール集（各Botが絶対パス経由でimportする前提）
# のため、pytestは対象外。代わりに「各モジュールが単体でimportできるか」を確認する。
#
# 使い方:
#   cd shared && bash scripts/verify.sh
#
# 終了コード: いずれかのステップが失敗したら非0で終了する。
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

echo "======================================"
echo "[1/3] py_compile"
echo "======================================"
mapfile -d '' PYFILES < <(find . \
  -name "*.py" \
  -not -path "*/__pycache__/*" \
  -not -path "*/.venv*/*" \
  -print0)
python3 -m py_compile "${PYFILES[@]}"
echo "OK: ${#PYFILES[@]} files"
echo

echo "======================================"
echo "[2/3] pyflakes"
echo "======================================"
LINT_VENV="${AQUARIUM_LINT_VENV:-$HOME/.cache/aquarium-lint-venv}"
if python3 -m pyflakes --version >/dev/null 2>&1; then
  PYFLAKES=(python3 -m pyflakes)
else
  if [ ! -x "$LINT_VENV/bin/pyflakes" ]; then
    echo "pyflakesが見つからないため $LINT_VENV に一度だけセットアップします（システムのPython環境は変更しません）"
    python3 -m venv "$LINT_VENV"
    "$LINT_VENV/bin/pip" install --quiet pyflakes
  fi
  PYFLAKES=("$LINT_VENV/bin/pyflakes")
fi
"${PYFLAKES[@]}" "${PYFILES[@]}" || true
echo "(pyflakesは警告があっても続行します。'undefined name' が出ていないか目視確認してください)"
echo

echo "======================================"
echo "[3/3] 最低限のimport確認"
echo "======================================"
# 各モジュールが単体でimportできるかを確認する（本番Botの起動はしない）。
# bot_base.py / management_log_aq.py は discord.py / python-dotenv に依存するため、
# それらが未インストールの環境ではこのステップはスキップ扱いにする。
python3 - "$PWD" <<'PYEOF'
import importlib
import sys

shared_dir = sys.argv[1] if len(sys.argv) > 1 else "."
sys.path.insert(0, shared_dir)

modules = [
    "jst_datetime",
    "db_utility",
    "embed_builder",
    "management_log_aq",
    "bot_base",
]

failures = []
for name in modules:
    try:
        importlib.import_module(name)
        print(f"OK: import {name}")
    except ModuleNotFoundError as e:
        print(f"SKIP: import {name} -> 依存パッケージ未インストール ({e})")
    except Exception as e:
        print(f"NG: import {name} -> {type(e).__name__}: {e}")
        failures.append(name)

if failures:
    print(f"\n失敗したモジュール: {failures}")
    sys.exit(1)
PYEOF

echo
echo "======================================"
echo "全て完了しました"
echo "======================================"
