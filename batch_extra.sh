#!/bin/bash
# Batch run: backpack + treasure map miniature icons, shared magenta/purple palette.
# Same recipe as batch_minis.sh. Continues on per-prompt failure.
cd "$(dirname "$0")"
PY=.venv/bin/python
COLOR=", magenta and purple color scheme, deep violet stone, glowing magenta light, rich purple atmosphere"
TRIS=20000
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

run backpack    "an adventurer's leather backpack with straps, buckles and a rolled bedroll on top"
run treasuremap "a rolled-out treasure map parchment with a red X mark, dotted trail and curled edges"

echo "######## SUMMARY ########"
echo "OK:     ${OK[*]:-none}"
echo "FAILED: ${FAIL[*]:-none}"
