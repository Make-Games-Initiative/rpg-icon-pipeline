#!/bin/bash
# Re-render the accepted icon set with the gentler grade + higher tris
# that fixed the backpack splotchiness. Non-destructive: writes *_v2.png.
# Per-icon angle preserved (biolab needs azimuth 315; rest use default 45).
cd "$(dirname "$0")"
PY=.venv/bin/python
SAT=1.1
CON=1.05
TRIS=60000

declare -a OK FAIL
rg() {
  local name="$1"; shift
  echo "######## $name ########"
  if $PY 04_render.py --in "meshes/${name}.glb" --out "icons/${name}_v2.png" \
       --tris $TRIS --color-ref "masked/${name}.png" \
       --saturation $SAT --contrast $CON "$@"; then
    OK+=("$name")
  else
    FAIL+=("$name"); echo "!!!! $name FAILED !!!!"
  fi
}

rg arena
rg biolab --azimuth 315
rg courtyard
rg gear
rg key
rg theatre
rg treasuremap

echo "######## SUMMARY ########"
echo "OK:     ${OK[*]:-none}"
echo "FAILED: ${FAIL[*]:-none}"
