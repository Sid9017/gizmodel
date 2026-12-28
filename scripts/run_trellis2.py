#!/usr/bin/env python3
"""Run TRELLIS.2 (trellis-mac port) and record timing & memory metrics."""

from __future__ import annotations

import argparse
import json
import os
import resource
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRELLIS_REPO = ROOT / "third_party" / "trellis-mac"


def check_hf_gated_access() -> list[str]:
    """Verify HuggingFace gated repos required by TRELLIS.2 are accessible."""
    tok_path = Path.home() / ".cache" / "huggingface" / "token"
    tok = os.environ.get("HF_TOKEN") or (tok_path.read_text().strip() if tok_path.exists() else "")
    missing: list[str] = []
    for repo in ("facebook/dinov3-vitl16-pretrain-lvd1689m", "briaai/RMBG-2.0"):
        req = urllib.request.Request(
            f"https://huggingface.co/{repo}/resolve/main/config.json",
            headers={"Authorization": f"Bearer {tok}"} if tok else {},
            method="HEAD",
        )
        try:
            with urllib.request.urlopen(req, timeout=10):
                pass
        except Exception:
            missing.append(repo)
    return missing


def main() -> None:
    parser = argparse.ArgumentParser(description="Run TRELLIS.2 Mac benchmark")
    parser.add_argument("--image", required=True, type=Path, help="Input reference image")
    parser.add_argument("--out-dir", required=True, type=Path, help="Output directory")
    parser.add_argument("--pipeline-type", default="512", choices=["512", "1024", "1024_cascade"])
    parser.add_argument("--texture-size", type=int, default=1024, choices=[512, 1024, 2048])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--steps", type=int, default=None)
    parser.add_argument("--no-texture", action="store_true")
    parser.add_argument("--skip-gated-check", action="store_true")
    args = parser.parse_args()

    venv_py = TRELLIS_REPO / ".venv" / "bin" / "python"
    gen_py = TRELLIS_REPO / "generate.py"
    if not venv_py.exists() or not gen_py.exists():
        print("ERROR: trellis-mac not installed yet. Run: bash scripts/setup_trellis2.sh", file=sys.stderr)
        sys.exit(2)

    if not args.skip_gated_check:
        blocked = check_hf_gated_access()
        if blocked:
            print("ERROR: HuggingFace gated model access required before running TRELLIS.2:", file=sys.stderr)
            for repo in blocked:
                print(f"  - https://huggingface.co/{repo}", file=sys.stderr)
            print("Accept/request access on those pages with your logged-in HF account, then retry.", file=sys.stderr)
            sys.exit(3)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    out_prefix = args.out_dir / "textured"
    cmd = [
        str(venv_py),
        str(gen_py),
        str(args.image.resolve()),
        "--output",
        str(out_prefix.resolve()),
        "--pipeline-type",
        args.pipeline_type,
        "--texture-size",
        str(args.texture_size),
        "--seed",
        str(args.seed),
    ]
    if args.steps is not None:
        cmd += ["--steps", str(args.steps)]
    if args.no_texture:
        cmd.append("--no-texture")

    env = os.environ.copy()
    env.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
    # Extends macOS GPU watchdog timeout for long SLat decoder kernels
    env.setdefault("MTL_CAPTURE_ENABLED", "1")

    t0 = time.perf_counter()
    proc = subprocess.run(cmd, cwd=str(TRELLIS_REPO), env=env, check=False)
    elapsed = round(time.perf_counter() - t0, 2)
    child_rss_mb = round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / (1024 * 1024), 1)

    glb_candidates = sorted(args.out_dir.glob("*.glb"))
    metrics = {
        "model": f"trellis2-{args.pipeline_type}",
        "input_image": str(args.image),
        "returncode": proc.returncode,
        "config": {
            "pipeline_type": args.pipeline_type,
            "texture_size": args.texture_size,
            "seed": args.seed,
            "steps": args.steps,
            "no_texture": args.no_texture,
        },
        "timings_s": {"total": elapsed},
        "memory_mb": {"child_rss_peak": child_rss_mb},
        "outputs": {
            "glb": str(glb_candidates[0]) if glb_candidates else None,
            "glb_mb": round(glb_candidates[0].stat().st_size / (1024 * 1024), 2) if glb_candidates else None,
        },
    }
    metrics_path = args.out_dir / "metrics.json"
    metrics_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    if proc.returncode != 0:
        sys.exit(proc.returncode)
    print(f"[TRELLIS.2] Done in {elapsed}s (peak RSS {child_rss_mb} MB) -> {metrics_path}", flush=True)


if __name__ == "__main__":
    main()
