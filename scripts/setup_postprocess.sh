#!/usr/bin/env bash
# Install the local GLB toolchain. No image-generation models or server needed.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RT="${GIZMODEL_RUNTIME_DIR:-$HOME/.local/gizmodel-runtime}"
PY="$RT/venv-hunyuan/bin/python"
if [[ "$(uname -s)-$(uname -m)" != Darwin-arm64 ]]; then
    printf 'The pinned Sculta package requires Apple Silicon macOS.\n' >&2
    exit 1
fi
for cmd in uv rustc patch; do
    command -v "$cmd" >/dev/null || { printf 'Missing %s\n' "$cmd" >&2; exit 1; }
done
mkdir -p "$RT/bin" "$RT/licenses" "$RT/scripts"
if [[ ! -x "$PY" ]]; then
    uv venv "$RT/venv-hunyuan" --python 3.12
fi
if ! "$PY" -I -c 'import numpy, PIL, trimesh, scipy, numba' 2>/dev/null; then
    uv pip install --python "$PY" numpy Pillow trimesh scipy numba
fi
stage="$(mktemp -d "$RT/.postprocess.XXXXXXXX")"
trap 'rm -rf "$stage"' EXIT
"$PY" -I - "$stage" "$RT/bin/sculta" <<'PY'
from pathlib import Path
import hashlib, os, sys, tarfile, urllib.request

stage, installed = map(Path, sys.argv[1:])
exe = stage / 'sculta'
sha = '9d3a1796c43e0d56e8df157be79c7b9866ed3837b4e74fb39481188a33edffae'
if installed.is_file() and hashlib.sha256(installed.read_bytes()).hexdigest() == sha:
    exe.write_bytes(installed.read_bytes())
else:
    local = os.environ.get('SCULTA_ARCHIVE')
    if local:
        archive = Path(local)
    else:
        archive = stage / 'sculta.tar.gz'
        url = 'https://github.com/wrong-nebula/sculta/releases/download/v0.6.0/sculta-macos-aarch64.tar.gz'
        with urllib.request.urlopen(url, timeout=90) as response:
            archive.write_bytes(response.read())
    if hashlib.sha256(archive.read_bytes()).hexdigest() != '11931dc683487fd4a494975b23c4d63b44dd5b50ab285766d333528525a4b148':
        raise SystemExit('Incorrect Sculta archive checksum')
    with tarfile.open(archive, 'r:gz') as tar:
        exe.write_bytes(tar.extractfile('sculta').read())
if hashlib.sha256(exe.read_bytes()).hexdigest() != sha:
    raise SystemExit('Incorrect Sculta executable checksum')
exe.chmod(0o755)
PY
args=(--output "$stage/gizmodel-pbr" --test)
if [[ -n "${HULLYEAH_ARCHIVE:-}" ]]; then args+=(--archive "$HULLYEAH_ARCHIVE"); fi
"$PY" -I "$ROOT/tools/pbr/build.py" "${args[@]}"
"$stage/sculta" --version
cp "$ROOT/tools/pbr/"LICENSE-* "$RT/licenses/"
cp "$ROOT/scripts/"{eval_native,mesh_preview}.py "$RT/scripts/"
mv -f "$stage/sculta" "$stage/gizmodel-pbr" "$RT/bin/"
printf 'Sculta + Hullyeah installed in %s/bin\n' "$RT"
