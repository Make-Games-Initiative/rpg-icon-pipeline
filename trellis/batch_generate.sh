#!/bin/bash
#
# Batch 3D Model Generator for TRELLIS.2
# Generates multiple models per image using separate Python processes.
#
# Usage:
#   ./batch_generate.sh /path/to/images [options]
#
# Defaults to the "max" quality preset: 1536 cascade, 50 sampling steps per
# stage, 1M-face decimation, 4096px lossless PBR textures, tight remesh
# projection and refined UV charts. Use -q fast/balanced to trade quality
# for throughput. Any explicit flag overrides the preset.
#

set -e

# Activate conda environment
CONDA_BASE=$(conda info --base 2>/dev/null || echo "$HOME/miniconda3")
source "${CONDA_BASE}/etc/profile.d/conda.sh"
conda activate trellis2

# Defaults
NUM_MODELS=10
QUALITY="max"
TIMEOUT_MINUTES=20
DRY_RUN=false
OUTPUT_DIR=""

# Empty = "not set on the command line", filled in from the quality preset below
RESOLUTION=""
STEPS=""
GUIDANCE=""
TEXTURE_GUIDANCE=""
DECIMATION=""
TEXTURE_SIZE=""
REMESH_PROJECT=""
UV_REFINE=""
UV_GLOBAL=""
TEXTURE_FORMAT=""

# Script directory
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON_SCRIPT="${SCRIPT_DIR}/generate_single.py"

usage() {
    echo "Usage: $0 INPUT_DIR [options]"
    echo ""
    echo "Options:"
    echo "  -o, --output DIR         Output directory (default: INPUT_DIR/output)"
    echo "  -n, --num-models N       Models per image (default: 10)"
    echo "  -q, --quality PRESET     max | balanced | fast (default: max)"
    echo "  --timeout MINUTES        Per-model wall-clock limit, then skip (default: 20)"
    echo "  -r, --resolution RES     Resolution: 512, 1024, 1536"
    echo "  -s, --steps N            Sampling steps per stage"
    echo "  -g, --guidance FLOAT     Shape guidance strength"
    echo "  -d, --decimation N       Decimation target faces"
    echo "  -t, --texture-size N     Texture resolution"
    echo "  --texture-guidance FLOAT Texture guidance strength"
    echo "  --texture-format FMT     png (lossless) or webp (smaller)"
    echo "  --remesh-project FLOAT   Remesh projection 0-1 (0 = smoother, 0.9 = tighter fit)"
    echo "  --uv-refine N            UV chart refine iterations"
    echo "  --uv-global N            UV chart global iterations"
    echo "  --dry-run                Show what would be done without executing"
    echo "  -h, --help               Show this help"
    echo ""
    echo "Presets (max is the default; any explicit flag overrides the preset):"
    echo "                 res    steps  decim     tex   fmt   remesh  uv"
    echo "  max            1536   50     1000000   4096  png   0.9     4/3"
    echo "  balanced       1536   24     500000    4096  webp  0.0     1/1"
    echo "  fast           1024   12     300000    2048  webp  0.0     0/1"
    exit 1
}

# Parse arguments
INPUT_DIR=""
while [[ $# -gt 0 ]]; do
    case $1 in
        -o|--output)
            OUTPUT_DIR="$2"
            shift 2
            ;;
        -n|--num-models)
            NUM_MODELS="$2"
            shift 2
            ;;
        -q|--quality)
            QUALITY="$2"
            shift 2
            ;;
        --timeout)
            TIMEOUT_MINUTES="$2"
            shift 2
            ;;
        -r|--resolution)
            RESOLUTION="$2"
            shift 2
            ;;
        -s|--steps)
            STEPS="$2"
            shift 2
            ;;
        -g|--guidance)
            GUIDANCE="$2"
            shift 2
            ;;
        --texture-guidance)
            TEXTURE_GUIDANCE="$2"
            shift 2
            ;;
        -d|--decimation)
            DECIMATION="$2"
            shift 2
            ;;
        -t|--texture-size)
            TEXTURE_SIZE="$2"
            shift 2
            ;;
        --remesh-project)
            REMESH_PROJECT="$2"
            shift 2
            ;;
        --texture-format)
            TEXTURE_FORMAT="$2"
            shift 2
            ;;
        --uv-refine)
            UV_REFINE="$2"
            shift 2
            ;;
        --uv-global)
            UV_GLOBAL="$2"
            shift 2
            ;;
        --dry-run)
            DRY_RUN=true
            shift
            ;;
        -h|--help)
            usage
            ;;
        -*)
            echo "Unknown option: $1"
            usage
            ;;
        *)
            if [[ -z "$INPUT_DIR" ]]; then
                INPUT_DIR="$1"
            else
                echo "Unexpected argument: $1"
                usage
            fi
            shift
            ;;
    esac
done

# Apply quality preset to anything not set explicitly on the command line
case "$QUALITY" in
    max)
        # Everything pinned to the highest setting the pipeline/UI exposes:
        # 1536 cascade, 50 steps (app slider max), 1M-face decimation (app max),
        # 4096px textures (app max) kept lossless, vertices projected back onto
        # the original surface, and extra UV clustering passes for a clean bake.
        : "${RESOLUTION:=1536}"      ; : "${STEPS:=50}"
        : "${DECIMATION:=1000000}"   ; : "${TEXTURE_SIZE:=4096}"
        : "${TEXTURE_FORMAT:=png}"   ; : "${REMESH_PROJECT:=0.9}"
        : "${UV_REFINE:=4}"          ; : "${UV_GLOBAL:=3}"
        ;;
    balanced)
        : "${RESOLUTION:=1536}"      ; : "${STEPS:=24}"
        : "${DECIMATION:=500000}"    ; : "${TEXTURE_SIZE:=4096}"
        : "${TEXTURE_FORMAT:=webp}"  ; : "${REMESH_PROJECT:=0}"
        : "${UV_REFINE:=1}"          ; : "${UV_GLOBAL:=1}"
        ;;
    fast)
        : "${RESOLUTION:=1024}"      ; : "${STEPS:=12}"
        : "${DECIMATION:=300000}"    ; : "${TEXTURE_SIZE:=2048}"
        : "${TEXTURE_FORMAT:=webp}"  ; : "${REMESH_PROJECT:=0}"
        : "${UV_REFINE:=0}"          ; : "${UV_GLOBAL:=1}"
        ;;
    *)
        echo "Error: Unknown quality preset: $QUALITY (expected max, balanced or fast)"
        usage
        ;;
esac

# Guidance is not a "more is better" knob - CFG past the tuned value degrades
# output - so every preset uses the reference values.
: "${GUIDANCE:=7.5}"
: "${TEXTURE_GUIDANCE:=1.0}"

# Validate input
if [[ -z "$INPUT_DIR" ]]; then
    echo "Error: Input directory required"
    usage
fi

if [[ ! -d "$INPUT_DIR" ]]; then
    echo "Error: Input directory does not exist: $INPUT_DIR"
    exit 1
fi

if [[ ! -f "$PYTHON_SCRIPT" ]]; then
    echo "Error: Python script not found: $PYTHON_SCRIPT"
    exit 1
fi

# Set output directory
if [[ -z "$OUTPUT_DIR" ]]; then
    OUTPUT_DIR="${INPUT_DIR}/output"
fi

# Create output directory
mkdir -p "$OUTPUT_DIR"

# Find all images
IMAGE_EXTENSIONS="png jpg jpeg webp bmp tiff tif PNG JPG JPEG WEBP BMP TIFF TIF"
IMAGES=()
for ext in $IMAGE_EXTENSIONS; do
    while IFS= read -r -d '' file; do
        IMAGES+=("$file")
    done < <(find "$INPUT_DIR" -maxdepth 1 -type f -name "*.$ext" -print0 2>/dev/null)
done

# Remove duplicates and sort
IFS=$'\n' IMAGES=($(sort -u <<< "${IMAGES[*]}")); unset IFS

if [[ ${#IMAGES[@]} -eq 0 ]]; then
    echo "No images found in $INPUT_DIR"
    exit 1
fi

# Print configuration
echo "=============================================="
echo "TRELLIS.2 Batch Generator"
echo "=============================================="
echo "Input directory:  $INPUT_DIR"
echo "Output directory: $OUTPUT_DIR"
echo "Images found:     ${#IMAGES[@]}"
echo "Models per image: $NUM_MODELS"
echo "Quality preset:   $QUALITY"
echo "Resolution:       $RESOLUTION"
echo "Steps:            $STEPS"
echo "Guidance:         $GUIDANCE"
echo "Texture guidance: $TEXTURE_GUIDANCE"
echo "Decimation:       $DECIMATION"
echo "Texture size:     $TEXTURE_SIZE"
echo "Texture format:   $TEXTURE_FORMAT"
echo "Remesh project:   $REMESH_PROJECT"
echo "UV refine/global: $UV_REFINE/$UV_GLOBAL"
echo "Timeout/model:    ${TIMEOUT_MINUTES}m"
echo "=============================================="
echo ""

TOTAL_MODELS=$((${#IMAGES[@]} * NUM_MODELS))
CURRENT=0
FAILED=0
SUCCEEDED=0
TIMED_OUT=0

# Breadth-first: complete one model for every image before starting the next round
for i in $(seq 1 $NUM_MODELS); do
    echo "=============================================="
    echo "Round $i/$NUM_MODELS"
    echo "=============================================="

    for img in "${IMAGES[@]}"; do
        BASENAME=$(basename "$img")
        NAME="${BASENAME%.*}"

        # Create subfolder for this image
        IMAGE_OUTPUT_DIR="${OUTPUT_DIR}/${NAME}"
        mkdir -p "$IMAGE_OUTPUT_DIR"

        CURRENT=$((CURRENT + 1))
        SEED=$RANDOM$RANDOM  # Combine two $RANDOM for larger range
        OUTPUT_FILE="${IMAGE_OUTPUT_DIR}/${i}_seed${SEED}.glb"

        echo "  [$CURRENT/$TOTAL_MODELS] $BASENAME -> $NAME/ model $i/$NUM_MODELS (seed: $SEED)..."

        if $DRY_RUN; then
            echo "  [DRY RUN] Would run: python $PYTHON_SCRIPT \"$img\" \"$OUTPUT_FILE\" --seed $SEED ..."
            continue
        fi

        # Run Python script under a wall-clock limit. A wedged CUDA process can
        # ignore SIGTERM, so -k escalates to SIGKILL 30s later.
        START_TS=$SECONDS
        set +e
        timeout -k 30 "${TIMEOUT_MINUTES}m" python "$PYTHON_SCRIPT" \
            "$img" \
            "$OUTPUT_FILE" \
            --seed "$SEED" \
            --resolution "$RESOLUTION" \
            --steps "$STEPS" \
            --guidance "$GUIDANCE" \
            --texture-guidance "$TEXTURE_GUIDANCE" \
            --decimation "$DECIMATION" \
            --texture-size "$TEXTURE_SIZE" \
            --texture-format "$TEXTURE_FORMAT" \
            --remesh-project "$REMESH_PROJECT" \
            --uv-refine-iterations "$UV_REFINE" \
            --uv-global-iterations "$UV_GLOBAL"
        RC=$?
        set -e
        ELAPSED=$((SECONDS - START_TS))

        if [[ $RC -eq 0 ]]; then
            SUCCEEDED=$((SUCCEEDED + 1))
            echo "  ✓ Saved: ${NAME}/$(basename "$OUTPUT_FILE") (${ELAPSED}s)"
        elif [[ $RC -eq 124 || $RC -eq 137 ]]; then
            # 124 = killed by timeout, 137 = needed the SIGKILL escalation
            TIMED_OUT=$((TIMED_OUT + 1))
            rm -f "$OUTPUT_FILE"  # partial/no GLB, don't leave a truncated file behind
            echo "  ⏱ TIMEOUT after ${TIMEOUT_MINUTES}m - skipping model $i for $BASENAME"
        else
            FAILED=$((FAILED + 1))
            rm -f "$OUTPUT_FILE"  # export may have died mid-write
            echo "  ✗ Failed to generate model $i for $BASENAME (exit $RC, ${ELAPSED}s)"
        fi

        echo ""
    done
done

echo "=============================================="
echo "Done!"
echo "Succeeded: $SUCCEEDED"
echo "Timed out: $TIMED_OUT"
echo "Failed:    $FAILED"
echo "Output:    $OUTPUT_DIR"
echo "=============================================="
