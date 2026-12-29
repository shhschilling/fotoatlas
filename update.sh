#!/usr/bin/env bash
# Run ./update.sh --help for options and examples.
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
find_python_with_pillow() {
  local cand
  for cand in \
    "${FOTOATLAS_PYTHON:-}" \
    "$DIR/.venv/bin/python" "$DIR/.venv/Scripts/python.exe" \
    "$DIR/venv/bin/python" "$DIR/venv/Scripts/python.exe" \
    "$(command -v python3 2>/dev/null || true)" \
    "$(command -v python 2>/dev/null || true)" \
    "$HOME/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/bin/python3" \
    "$HOME"/.dsh/dsh-runtimes/*/dependencies/python/bin/python3 \
    "/opt/homebrew/bin/python3" "/usr/local/bin/python3"; do
    [ -n "$cand" ] && [ -x "$cand" ] || continue
    if "$cand" -c 'import PIL' >/dev/null 2>&1; then
      printf '%s\n' "$cand"
      return 0
    fi
  done
  return 1
}

PY="$(find_python_with_pillow || true)"
if [ -z "${PY:-}" ]; then
  echo "Photo Atlas: no Python with Pillow found." >&2
  echo "Install it with: pip install -r \"$DIR/requirements.txt\"" >&2
  exit 1
fi

exec "$PY" -u "$DIR/update.py" "$@"
