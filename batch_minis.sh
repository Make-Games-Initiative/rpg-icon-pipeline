#!/bin/bash
# Batch run: 4 miniature icons, shared magenta/purple palette.
# Continues on per-prompt failure; prints a summary at the end.
cd "$(dirname "$0")"
PY=.venv/bin/python
COLOR=", magenta and purple color scheme, deep violet stone, glowing magenta light, rich purple atmosphere"
TRIS=20000
# Dense miniature dioramas OOM Trellis at the 1536/4096 defaults on 24GB.
# 1024 voxels + 2048 texture is ample for a 256x256 icon.
TRES=1024
TTEX=2048

declare -a OK FAIL

run() {
  local name="$1"; local subject="$2"
  echo "######## $name ########"
  if $PY run.py --prompt "a detailed miniature model of ${subject}${COLOR}" --name "$name" \
       --tris $TRIS --trellis-resolution $TRES --trellis-texture-size $TTEX; then
    OK+=("$name")
  else
    FAIL+=("$name")
    echo "!!!! $name FAILED — continuing !!!!"
  fi
}

run biolab    "a science biology laboratory with test tubes, beakers and equipment racks"
run courtyard "a small courtyard park with benches, trees and a central fountain"
run theatre   "a theatre stage front with open curtains and a proscenium arch"
run gear      "a single large mechanical gear cog wheel with thick teeth"

echo "######## SUMMARY ########"
echo "OK:     ${OK[*]:-none}"
echo "FAILED: ${FAIL[*]:-none}"
