#!/usr/bin/env bash
# Makes the whole example again: scene, colour frames, depth passes, finished frames, pictures.
# Usage: examples/harbour/make.sh WORK_FOLDER [FRAMES]     for example: make.sh /tmp/harbour 1-60
# Blender runs on the CPU. Set THREADS to change how many threads it uses (default 3).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
tool="$here/../../film-haze"
work="${1:?give a work folder}"
range="${2:-1-60}"
threads="${THREADS:-3}"
mkdir -p "$work"

"${BLENDER:-blender}" --background --factory-startup --python-exit-code 1 --python "$here/scene.py" -- \
  --out "$work/colour" --save "$work/harbour.blend" --frames "$range" --threads "$threads"
"$tool" passes "$work/harbour.blend" "$work/depth" --sky --scale 4 --samples 1 --threads "$threads" --frames "$range"
"$tool" run "$work/colour" "$work/depth" --look "$here/look.json" --out "$work/finished" --memory 4000
"$tool" compare "$work/colour" "$work/finished" --out "$work/before-after.mp4" --loops 2 --quality 20
"$tool" compare "$work/colour" "$work/finished" --out "$work/before-after.jpg" --stacked
"$tool" compare "$work/colour" "$work/finished" --out "$work/crops.png" --frame 8 --zoom 4 \
  --crop 0,255,150,80 --crop 200,215,150,80 --crop 300,70,150,70 --crop 60,440,150,80
"$tool" sheet "$work/finished" --out "$work/sheet.jpg" --columns 3
echo "Pictures are in $work"
