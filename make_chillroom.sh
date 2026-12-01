#!/bin/bash
# Chill Room icon: cozy lounge corner. Same recipe + gentle final grade
# (matches the regraded set: sat x1.1 / contrast x1.05, 60k tris).
cd "$(dirname "$0")"
PY=.venv/bin/python
COLOR=", magenta and purple color scheme, deep violet stone, glowing magenta light, rich purple atmosphere"
NAME=chillroom
SUBJECT="a cozy lounge corner with an overstuffed armchair, a tall floor lamp, a small round rug and a side table with a steaming mug"

# Stages 1-3 (image -> mask -> mesh). Stage 4 here uses harsh defaults; we
# overwrite it next with the gentle grade.
$PY run.py --prompt "a detailed miniature model of ${SUBJECT}${COLOR}" --name "$NAME" \
  --tris 60000 --trellis-resolution 1024 --trellis-texture-size 2048
RC=$?
if [ $RC -ne 0 ]; then echo "PIPELINE FAILED rc=$RC"; exit $RC; fi

# Gentle final grade, overwriting the stage-4 output.
$PY 04_render.py --in "meshes/${NAME}.glb" --out "icons/${NAME}.png" \
  --tris 60000 --color-ref "masked/${NAME}.png" --saturation 1.1 --contrast 1.05
echo "DONE: icons/${NAME}.png"
