#!/bin/bash
set -uo pipefail

SOURCE_DIR="$(cd "$(dirname "$0")" && pwd)"
export FON_SOURCE_DIR="$SOURCE_DIR"

find_python() {
  local candidate
  for candidate in "${FON_PYTHON:-}" "$(command -v python3 2>/dev/null || true)" \
    /opt/homebrew/opt/python@3.12/bin/python3.12 /usr/local/opt/python@3.12/bin/python3.12; do
    [[ -n "$candidate" && -x "$candidate" ]] || continue
    if "$candidate" -c 'import sys; raise SystemExit(sys.version_info < (3, 11))' 2>/dev/null; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

PYTHON="$(find_python || true)"
if [[ -z "$PYTHON" ]]; then
  if ! command -v brew >/dev/null 2>&1; then
    printf '\nДля установки нужен Homebrew: https://brew.sh\nУстановите его и снова откройте «Install Fon.command».\n'
    read -r -p "Нажмите Enter, чтобы закрыть окно…" || true
    exit 1
  fi
  brew install python@3.12 || exit 1
  PYTHON="$(brew --prefix python@3.12)/bin/python3.12"
fi

"$PYTHON" "$SOURCE_DIR/installer/install_macos.py" "$@"
STATUS=$?
if [[ "${FON_INSTALL_CI:-0}" != "1" ]]; then
  printf '\n'
  read -r -p "Нажмите Enter, чтобы закрыть окно…" || true
fi
exit "$STATUS"
