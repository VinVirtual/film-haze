#!/usr/bin/env bash
# Says what is missing and how to fix it. Changes nothing.
set -uo pipefail
here="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
bad=0
ok()   { printf 'ok       %s\n' "$1"; }
miss() { printf 'MISSING  %s\n         fix: %s\n' "$1" "$2"; bad=1; }
note() { printf 'note     %s\n' "$1"; }

py="${FILM_HAZE_PYTHON:-}"
if [ -z "$py" ]; then
  if [ -x "$here/.venv/bin/python" ]; then py="$here/.venv/bin/python"; else py=python3; fi
fi
install="python3 -m venv '$here/.venv' && '$here/.venv/bin/pip' install -r '$here/requirements.txt'   (or: uv venv '$here/.venv' && uv pip install --python '$here/.venv' -r '$here/requirements.txt')"

if ! command -v "$py" >/dev/null 2>&1; then
  miss "Python 3.10 or newer" "install Python, then: $install"
elif ! "$py" -I -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
  miss "Python 3.10 or newer ($("$py" --version 2>&1) found)" "install a newer Python, then: $install"
else
  ok "$("$py" --version 2>&1) ($py)"
  for m in numpy PIL OpenEXR imageio_ffmpeg; do
    if "$py" -I -c "import $m" >/dev/null 2>&1; then ok "Python package $m"; else miss "Python package $m" "$install"; fi
  done
  if "$py" -I -c 'from PIL import features; import sys; sys.exit(not features.check("freetype2"))' >/dev/null 2>&1; then
    ok "Pillow can draw labels"
  else
    miss "Pillow with FreeType" "$install"
  fi
  if "$py" -I -c 'import imageio_ffmpeg, subprocess; subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-version"], check=True, stdout=subprocess.DEVNULL)' >/dev/null 2>&1; then
    ok "ffmpeg runs"
  else
    miss "a working ffmpeg" "$install"
  fi
  "$py" -I -c 'import pytest' >/dev/null 2>&1 || note "pytest is not installed. Only 'film-haze test' needs it"
fi
if command -v "${BLENDER:-blender}" >/dev/null 2>&1; then
  ok "Blender (${BLENDER:-$(command -v blender)})"
else
  note "Blender not found. Only 'film-haze passes' needs it. Set BLENDER to its path if it is installed somewhere else"
fi
[ "$bad" = 0 ] && echo "Ready." || echo "Fix the lines marked MISSING, then run this again."
exit "$bad"
