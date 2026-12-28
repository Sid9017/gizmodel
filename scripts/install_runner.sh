#!/usr/bin/env bash
# Install and register a single-slot GitHub Actions Self-Hosted Runner (macOS ARM64)
# for a PRIVATE repository as a macOS user LaunchAgent.
set -euo pipefail

REPO="${1:-Sid9017/gizmodel}"
RUNNER_DIR="${GIZMODEL_RUNNER_DIR:-$HOME/.local/actions-runner-gizmodel}"
RUNNER_NAME="${GIZMODEL_RUNNER_NAME:-$(scutil --get LocalHostName 2>/dev/null || hostname -s)-m2-ultra}"
LABELS="${GIZMODEL_RUNNER_LABELS:-self-hosted,macOS,ARM64,m2-ultra,gizmodel}"
GH_CMD="${GH_CMD:-gh}"

# Prefer workbench wb gh wrapper if available
if [ -x "/Users/grezlu/github/workdb/.local/bin/wb" ]; then
    GH_BIN=("/Users/grezlu/github/workdb/.local/bin/wb" "gh")
else
    GH_BIN=("$GH_CMD")
fi

# Security guardrail: never attach a personal dev Mac runner to a public repo
VIS="$("${GH_BIN[@]}" repo view "$REPO" --json visibility --jq '.visibility')"
if [ "$VIS" != "PRIVATE" ] && [ "${ALLOW_PUBLIC:-0}" != "1" ]; then
    echo "REFUSED: $REPO is $VIS. Self-hosted runners on a dev machine should only be attached to PRIVATE repos." >&2
    exit 1
fi
echo "Verified $REPO is $VIS."

mkdir -p "$RUNNER_DIR"
cd "$RUNNER_DIR"

if [ ! -x "$RUNNER_DIR/config.sh" ]; then
    echo "Fetching latest actions/runner osx-arm64 release..."
    DL_URL="$("${GH_BIN[@]}" api repos/actions/runner/releases/latest --jq '.assets[] | select(.name | test("osx-arm64.*\\.tar\\.gz$")) | .browser_download_url')"
    TAR_FILE="$RUNNER_DIR/actions-runner.tar.gz"
    curl -fsSL -o "$TAR_FILE" "$DL_URL"
    tar xzf "$TAR_FILE" -C "$RUNNER_DIR"
    rm -f "$TAR_FILE"
fi

# Mint short-lived registration token (never printed)
REG_TOKEN="$("${GH_BIN[@]}" api -X POST "repos/$REPO/actions/runners/registration-token" --jq '.token')"

# Stop existing service cleanly if re-configuring
if [ -x "$RUNNER_DIR/svc.sh" ] && [ -f "$RUNNER_DIR/.service" ]; then
    ./svc.sh stop 2>/dev/null || true
    ./svc.sh uninstall 2>/dev/null || true
fi

./config.sh \
    --unattended \
    --url "https://github.com/$REPO" \
    --token "$REG_TOKEN" \
    --name "$RUNNER_NAME" \
    --labels "$LABELS" \
    --work "_work" \
    --replace
unset REG_TOKEN

./svc.sh install
# Ensure PATH in the generated LaunchAgent includes Homebrew (/opt/homebrew/bin) for python3/blender
SVC_PLIST="$(cat "$RUNNER_DIR/.service")"
if [ -f "$SVC_PLIST" ]; then
    python3 - "$SVC_PLIST" <<'PY'
import plistlib, sys
from pathlib import Path

p = Path(sys.argv[1])
with p.open("rb") as f:
    data = plistlib.load(f)
data["ProcessType"] = "Interactive"
env = data.setdefault("EnvironmentVariables", {})
cur_path = env.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin")
if "/opt/homebrew/bin" not in cur_path:
    env["PATH"] = f"/opt/homebrew/bin:/usr/local/bin:{cur_path}"
with p.open("wb") as f:
    plistlib.dump(data, f)
print(f"Updated runner plist: {p}")
PY
fi

./svc.sh start
sleep 2
./svc.sh status
echo "=== GitHub Actions Self-Hosted Runner registered for $REPO ($RUNNER_NAME) ==="
