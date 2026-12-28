#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

REPO_DIR="third_party/Hunyuan3D-2.1-mlx"
VENV_DIR=".venv-hunyuan"

mkdir -p third_party

if [ ! -d "$REPO_DIR" ]; then
    echo "Cloning dgrauet/Hunyuan3D-2.1-mlx..."
    git clone --depth 1 https://github.com/dgrauet/Hunyuan3D-2.1-mlx.git "$REPO_DIR"
else
    echo "third_party/Hunyuan3D-2.1-mlx already exists — skipping clone"
fi

if [ ! -d "$VENV_DIR" ]; then
    echo "Creating $VENV_DIR with Python 3.12..."
    uv venv "$VENV_DIR" --python python3.12
fi

echo "Installing Hunyuan3D-2.1-mlx dependencies..."
uv pip install --python "$VENV_DIR/bin/python" \
    mlx mlx-arsenal safetensors Pillow trimesh fast-simplification scikit-image PyMCubes scipy \
    huggingface_hub xatlas opencv-python-headless pymeshlab omegaconf rembg onnxruntime

echo "Hunyuan3D-2.1-mlx setup complete."
echo "Python: $ROOT_DIR/$VENV_DIR/bin/python"
