#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

REPO_DIR="third_party/trellis-mac"
mkdir -p third_party

if [ ! -d "$REPO_DIR" ]; then
    echo "Cloning shivampkumar/trellis-mac..."
    git clone --depth 1 https://github.com/shivampkumar/trellis-mac.git "$REPO_DIR"
else
    echo "third_party/trellis-mac already exists — skipping clone"
fi

# Check whether Metal Toolchain is available
if ! xcrun -sdk macosx metal --version &>/dev/null; then
    echo "WARNING: Xcode MetalToolchain not found."
    echo "  To enable fast Metal baking, run: xcodebuild -downloadComponent MetalToolchain"
    echo "  Proceeding with SKIP_METAL=1 (pure-PyTorch/KDTree fallback)."
    export SKIP_METAL=1
fi

bash "$REPO_DIR/setup.sh"

echo "TRELLIS.2 (trellis-mac) setup complete."
echo "Python: $ROOT_DIR/$REPO_DIR/.venv/bin/python"
