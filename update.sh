#!/usr/bin/env bash
# Photo Atlas updater.
#
#   ./update.sh                 update maps (snapshot, scan, previews, build)
#   ./update.sh --backup        also create a backup sync plan (dry run)
#   ./update.sh --apply-plan P  also apply an existing backup plan P
#
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONFIG="${FOTOATLAS_CONFIG:-$DIR/config.json}"
WORKERS=2
BACKUP=0
APPLY_PLAN=""

usage() {
  sed -n '2,6p' "$DIR/update.sh" | sed 's/^# \{0,1\}//'
}

while [ "$#" -gt 0 ]; do
  case "$1" in
    --config|-c)
      CONFIG="$2"; shift 2 ;;
    --workers|-w)
      WORKERS="$2"; shift 2 ;;
    --backup)
      BACKUP=1; shift ;;
    --apply-plan)
      APPLY_PLAN="$2"; shift 2 ;;
    --help|-h)
      usage; exit 0 ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2 ;;
  esac
done

if [ ! -f "$CONFIG" ]; then
  echo "Photo Atlas: config not found: $CONFIG" >&2
  echo "Copy config.example.json to config.json and edit it first." >&2
  exit 1
fi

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

export PYTHONUNBUFFERED=1
cd "$DIR"

echo "Photo Atlas: updating maps (config: $CONFIG)"
"$PY" -m fotoatlas -c "$CONFIG" update --workers "$WORKERS"

if [ "$BACKUP" -eq 1 ]; then
  echo "Photo Atlas: creating backup sync plan"
  "$PY" -m fotoatlas -c "$CONFIG" sync
fi

if [ -n "$APPLY_PLAN" ]; then
  echo "Photo Atlas: applying backup plan: $APPLY_PLAN"
  "$PY" -m fotoatlas -c "$CONFIG" sync --apply "$APPLY_PLAN"
fi

echo "Photo Atlas: done"
