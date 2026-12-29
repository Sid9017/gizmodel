#!/usr/bin/env bash
# Local-only assembly pipeline for a trusted Sculta script.
set -euo pipefail
if [[ $# -ne 2 || ! -f "$1" ]]; then
    printf 'Usage: bash scripts/build_scene.sh source.sculta output-folder\n' >&2
    exit 2
fi
RT="${GIZMODEL_RUNTIME_DIR:-$HOME/.local/gizmodel-runtime}"
if [[ -e "$2/source.glb" || -e "$2/baked.glb" ]]; then
    printf 'Output already exists. Choose another destination.\n' >&2
    exit 1
fi
mkdir -p "$2"
"$RT/bin/sculta" eval --scene --strict --out "$2/source.glb" "$1"
"$RT/bin/gizmodel-pbr" assembly "$2/source.glb" "$2/baked.glb"
