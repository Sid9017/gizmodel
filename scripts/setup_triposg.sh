#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

REPO_DIR="third_party/TripoSG"
VENV_DIR=".venv-triposg"

mkdir -p third_party

if [ ! -d "$REPO_DIR" ]; then
    echo "Cloning VAST-AI-Research/TripoSG..."
    git clone --depth 1 https://github.com/VAST-AI-Research/TripoSG.git "$REPO_DIR"
else
    echo "third_party/TripoSG already exists — skipping clone"
fi

if [ ! -d "$VENV_DIR" ]; then
    echo "Creating $VENV_DIR with Python 3.12..."
    uv venv "$VENV_DIR" --python python3.12
fi

echo "Installing TripoSG Apple Silicon (MPS) dependencies..."
uv pip install --python "$VENV_DIR/bin/python" \
    torch torchvision "diffusers>=0.30.0,<0.33.0" "transformers>=4.44.0,<5.0.0" accelerate einops \
    huggingface_hub safetensors opencv-python-headless trimesh \
    omegaconf scikit-image numpy peft jaxtyping typeguard pymeshlab Pillow

echo "Applying Apple Silicon MPS compatibility patches to third_party/TripoSG..."
python3 - <<'PY'
from pathlib import Path

inf = Path("third_party/TripoSG/triposg/inference_utils.py")
txt = inf.read_text(encoding="utf-8")
old = "expanded_tensor = torch.zeros(grid_size, grid_size, grid_size, device='cuda', dtype=torch.float16, requires_grad=False)"
new = "expanded_tensor = torch.zeros(grid_size, grid_size, grid_size, device=edge_coords.device, dtype=torch.float16, requires_grad=False)"
if old in txt:
    inf.write_text(txt.replace(old, new), encoding="utf-8")

vae = Path("third_party/TripoSG/triposg/models/autoencoders/autoencoder_kl_triposg.py")
vtxt = vae.read_text(encoding="utf-8")
vold = 'with torch.autocast(device_type="cuda", dtype=torch.float32):'
vnew = 'with torch.autocast(device_type=queries.device.type, dtype=torch.float32):'
if vold in vtxt:
    vae.write_text(vtxt.replace(vold, vnew), encoding="utf-8")
PY

echo "TripoSG setup complete."
echo "Python: $ROOT_DIR/$VENV_DIR/bin/python"
