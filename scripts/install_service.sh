#!/usr/bin/env bash
# Install/upgrade the persistent gizmodel runtime (~/.local/gizmodel-runtime)
# and register the macOS LaunchAgent (dev.gizmodel.service) on 127.0.0.1:18765.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUNTIME_DIR="${GIZMODEL_RUNTIME_DIR:-$HOME/.local/gizmodel-runtime}"
PLIST_PATH="$HOME/Library/LaunchAgents/dev.gizmodel.service.plist"
HOST="${GIZMODEL_HOST:-127.0.0.1}"
PORT="${GIZMODEL_PORT:-18765}"

echo "=== Installing gizmodel persistent runtime into $RUNTIME_DIR ==="
mkdir -p "$RUNTIME_DIR/scripts" "$RUNTIME_DIR/third_party" "$RUNTIME_DIR/weights" "$RUNTIME_DIR/jobs" "$RUNTIME_DIR/logs"

# Abort before modifying the runtime if a local job would be interrupted.
check_idle() {
    if launchctl print "gui/$(id -u)/dev.gizmodel.service" >/dev/null 2>&1; then
        curl -fsS --max-time 4 "http://$HOST:$PORT/api/health" | python3 -c '
import json,sys
h=json.load(sys.stdin)
if h.get("active_job") or h.get("queue_depth"):
    sys.exit("The local queue is busy. Retry when all jobs have finished.")'
    fi
}
check_idle

# 2. Populate third_party repos (reuse local checkout if already cloned)
if [ ! -d "$RUNTIME_DIR/third_party/Hunyuan3D-2.1-mlx" ]; then
    if [ -d "$REPO_ROOT/third_party/Hunyuan3D-2.1-mlx" ]; then
        echo "Copying Hunyuan3D-2.1-mlx into runtime..."
        cp -R "$REPO_ROOT/third_party/Hunyuan3D-2.1-mlx" "$RUNTIME_DIR/third_party/Hunyuan3D-2.1-mlx"
    else
        git clone --depth 1 https://github.com/dgrauet/Hunyuan3D-2.1-mlx.git "$RUNTIME_DIR/third_party/Hunyuan3D-2.1-mlx"
    fi
fi

if [ ! -d "$RUNTIME_DIR/third_party/TripoSG" ]; then
    if [ -d "$REPO_ROOT/third_party/TripoSG" ]; then
        echo "Copying TripoSG into runtime..."
        cp -R "$REPO_ROOT/third_party/TripoSG" "$RUNTIME_DIR/third_party/TripoSG"
    else
        git clone --depth 1 https://github.com/VAST-AI-Research/TripoSG.git "$RUNTIME_DIR/third_party/TripoSG"
    fi
fi

# Ensure Apple Silicon MPS compatibility patches are present on runtime TripoSG
python3 - "$RUNTIME_DIR" <<'PY'
import sys
from pathlib import Path

rt = Path(sys.argv[1])
inf = rt / "third_party/TripoSG/triposg/inference_utils.py"
txt = inf.read_text(encoding="utf-8")
if "device='cuda'" in txt:
    inf.write_text(txt.replace("device='cuda'", "device=edge_coords.device"), encoding="utf-8")
vae = rt / "third_party/TripoSG/triposg/models/autoencoders/autoencoder_kl_triposg.py"
vtxt = vae.read_text(encoding="utf-8")
if 'device_type="cuda"' in vtxt:
    vae.write_text(vtxt.replace('device_type="cuda"', 'device_type=queries.device.type'), encoding="utf-8")
PY

# 3. Reuse already-downloaded TripoSG & RMBG-1.4 weights (move or copy once, zero re-download)
for w in TripoSG RMBG-1.4; do
    if [ ! -d "$RUNTIME_DIR/weights/$w" ] && [ -d "$REPO_ROOT/weights/$w" ]; then
        echo "Linking/moving cached weights/$w into runtime..."
        mv "$REPO_ROOT/weights/$w" "$RUNTIME_DIR/weights/$w"
        ln -s "$RUNTIME_DIR/weights/$w" "$REPO_ROOT/weights/$w"
    fi
done

# 4. Create persistent virtual environments (uses uv wheel cache, fast & decoupled)
if [ ! -d "$RUNTIME_DIR/venv-hunyuan" ]; then
    echo "Creating persistent venv-hunyuan..."
    uv venv "$RUNTIME_DIR/venv-hunyuan" --python python3.12
fi
if ! "$RUNTIME_DIR/venv-hunyuan/bin/python" -I -c 'import mlx.core, safetensors, xatlas, omegaconf, rembg, pymeshlab' 2>/dev/null; then
    uv pip install --python "$RUNTIME_DIR/venv-hunyuan/bin/python" \
        mlx mlx-arsenal safetensors Pillow trimesh fast-simplification scikit-image PyMCubes scipy \
        huggingface_hub xatlas opencv-python-headless pymeshlab omegaconf rembg onnxruntime
fi

if [ ! -d "$RUNTIME_DIR/venv-triposg" ]; then
    echo "Creating persistent venv-triposg..."
    uv venv "$RUNTIME_DIR/venv-triposg" --python python3.12
    uv pip install --python "$RUNTIME_DIR/venv-triposg/bin/python" \
        torch torchvision "diffusers>=0.30.0,<0.33.0" "transformers>=4.44.0,<5.0.0" "huggingface_hub>=0.25.0,<1.0.0" \
        accelerate einops safetensors opencv-python-headless trimesh \
        omegaconf scikit-image numpy peft jaxtyping typeguard pymeshlab Pillow
fi

# Install versioned local tools before switching the server entrypoint.
GIZMODEL_RUNTIME_DIR="$RUNTIME_DIR" bash "$REPO_ROOT/scripts/setup_postprocess.sh"
check_idle
cp "$REPO_ROOT/scripts/"{submit_job,run_batch,run_hunyuan,run_triposg,server}.py "$RUNTIME_DIR/scripts/"

# 5. Install macOS LaunchAgent (Interactive ProcessType preserves full Metal GPU speed)
mkdir -p "$HOME/Library/LaunchAgents"
candidate="$(mktemp "$RUNTIME_DIR/.service.XXXXXXXX")"
trap 'rm -f "$candidate"' EXIT
cat > "$candidate" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>dev.gizmodel.service</string>
  <key>ProgramArguments</key>
  <array>
    <string>$RUNTIME_DIR/venv-hunyuan/bin/python</string>
    <string>$RUNTIME_DIR/scripts/server.py</string>
  </array>
  <key>WorkingDirectory</key><string>$RUNTIME_DIR</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
    <key>GIZMODEL_RUNTIME_DIR</key><string>$RUNTIME_DIR</string>
    <key>GIZMODEL_SCRIPTS_DIR</key><string>$RUNTIME_DIR/scripts</string>
    <key>GIZMODEL_HOST</key><string>$HOST</string>
    <key>GIZMODEL_PORT</key><string>$PORT</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key>
  <dict><key>SuccessfulExit</key><false/></dict>
  <key>ProcessType</key><string>Interactive</string>
  <key>StandardOutPath</key><string>$RUNTIME_DIR/logs/server.log</string>
  <key>StandardErrorPath</key><string>$RUNTIME_DIR/logs/server.log</string>
</dict>
</plist>
EOF

domain="gui/$(id -u)"
service="$domain/dev.gizmodel.service"
plutil -lint "$candidate" >/dev/null
check_idle
if cmp -s "$candidate" "$PLIST_PATH" && launchctl print "$service" >/dev/null 2>&1; then
    launchctl kickstart -k "$service"
else
    if launchctl print "$service" >/dev/null 2>&1; then
        launchctl bootout "$service"
    fi
    install -m 644 "$candidate" "$PLIST_PATH"
    # bootout can return before launchd has retired the old registration.
    for attempt in 1 2 3 4 5; do
        if launchctl bootstrap "$domain" "$PLIST_PATH"; then break; fi
        if [[ "$attempt" == 5 ]]; then exit 1; fi
        sleep 1
    done
fi

echo "Waiting for service on http://$HOST:$PORT/api/health ..."
for _ in $(seq 1 20); do
    if curl -fsS "http://$HOST:$PORT/api/health" >/dev/null 2>&1; then
        echo
        curl -sS "http://$HOST:$PORT/api/health" | python3 -m json.tool
        echo "=== dev.gizmodel.service is LIVE ==="
        exit 0
    fi
    sleep 0.5
done

echo "ERROR: Service failed to respond. Recent log:" >&2
tail -n 40 "$RUNTIME_DIR/logs/server.log" >&2 || true
exit 1
