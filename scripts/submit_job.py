#!/usr/bin/env python3
"""Submit a 3D modeling job to the local gizmodel FIFO service and download artifacts.

Uses only Python 3 stdlib so GitHub Actions CI and any local agent can call it
directly with `/usr/bin/env python3` (no virtualenv required).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


def api_request(url: str, method: str = "GET", payload: dict | None = None, token: str = "") -> dict:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def download_file(url: str, dst: Path, token: str = "") -> None:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    req = urllib.request.Request(url, headers=headers)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(req, timeout=120) as resp:
        dst.write_bytes(resp.read())


def main() -> None:
    parser = argparse.ArgumentParser(description="Submit a 3D generation job to gizmodel service")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--image", type=Path, help="Local input image path")
    src.add_argument("--image-url", help="Remote HTTP(S) image URL")
    parser.add_argument("--name", default="", help="Optional asset slug name")
    parser.add_argument("--pipeline", default="triposg+hy2.1", choices=["triposg+hy2.1", "hunyuan2.1", "triposg-shape"])
    parser.add_argument("--retopo-target", type=int, default=10000)
    parser.add_argument("--bake-size", type=int, default=1024)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--steps", type=int, default=50)
    parser.add_argument("--skip-eval", action="store_true")
    parser.add_argument("--source", default="cli")
    parser.add_argument("--server", default=os.environ.get("GIZMODEL_URL", "http://127.0.0.1:18765"))
    parser.add_argument("--token", default=os.environ.get("GIZMODEL_API_TOKEN", ""))
    parser.add_argument("--out-dir", required=True, type=Path, help="Directory to download outputs into")
    parser.add_argument("--poll-interval", type=float, default=5.0)
    parser.add_argument("--timeout", type=float, default=1800.0)
    args = parser.parse_args()

    base = args.server.rstrip("/")

    # 1) Health check
    try:
        health = api_request(f"{base}/api/health", token=args.token)
        print(f"[gizmodel-cli] Service OK ({base}) — queue={health.get('queue_depth')}, active={health.get('active_job')}", flush=True)
    except Exception as e:
        print(f"ERROR: gizmodel service unreachable at {base}: {e}", file=sys.stderr)
        sys.exit(2)

    # 2) Submit job
    payload: dict = {
        "name": args.name or (args.image.stem if args.image else "remote-asset"),
        "pipeline": args.pipeline,
        "retopo_target": args.retopo_target,
        "bake_size": args.bake_size,
        "seed": args.seed,
        "steps": args.steps,
        "skip_eval": args.skip_eval,
        "source": args.source,
    }
    if args.image:
        if not args.image.is_file():
            print(f"ERROR: input image not found: {args.image}", file=sys.stderr)
            sys.exit(2)
        payload["image_b64"] = base64.b64encode(args.image.read_bytes()).decode("ascii")
    else:
        payload["image_url"] = args.image_url

    job = api_request(f"{base}/api/jobs", method="POST", payload=payload, token=args.token)
    job_id = job["id"]
    print(f"[gizmodel-cli] Submitted job {job_id} (pipeline={args.pipeline})", flush=True)

    # 3) Poll until done
    t0 = time.monotonic()
    last_stage = None
    while True:
        if time.monotonic() - t0 > args.timeout:
            print(f"ERROR: Job {job_id} timed out after {args.timeout}s", file=sys.stderr)
            sys.exit(4)
        cur = api_request(f"{base}/api/jobs/{job_id}", token=args.token)
        st = cur["status"]
        stage = cur.get("stage")
        if stage != last_stage:
            print(f"[gizmodel-cli] {job_id}: status={st}, stage={stage} ({time.monotonic() - t0:.0f}s)", flush=True)
            last_stage = stage
        if st in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(args.poll_interval)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "job.json").write_text(json.dumps(cur, indent=2, ensure_ascii=False), encoding="utf-8")

    # Always pull job log
    try:
        download_file(f"{base}/api/jobs/{job_id}/log", args.out_dir / "job.log", token=args.token)
    except Exception:
        pass

    if cur["status"] != "succeeded":
        print(f"ERROR: Job {job_id} ended with status={cur['status']}: {cur.get('error')}", file=sys.stderr)
        sys.exit(1)

    # 4) Download all artifacts
    artifacts = cur.get("artifacts", {})
    for rel, url_path in artifacts.items():
        if rel == "job.log":
            continue
        dst = args.out_dir / rel
        download_file(f"{base}{url_path}", dst, token=args.token)

    ev = cur.get("eval_summary") or {}
    summary = [
        f"## gizmodel 3D Generation Result (`{cur['name']}`)",
        "",
        f"- **Job ID**: `{job_id}`",
        f"- **Pipeline**: `{cur['pipeline']}`",
        f"- **Total Duration**: `{cur.get('duration_s')}s`",
        f"- **Raw Mesh**: `{ev.get('raw_tris', '—')}` tris (`{ev.get('raw_mb', '—')} MB`)",
        f"- **Low-Poly Baked Mesh**: `{ev.get('retopo_tris', '—')}` tris (`{ev.get('retopo_mb', '—')} MB`, baked in `{ev.get('retopo_bake_s', '—')}s`)",
        f"- **Interactive Preview**: open `showcase.html` from the downloaded artifact (or `http://127.0.0.1:18765/api/jobs/{job_id}/files/showcase.html` on the runner host)",
        "",
        "### Downloaded Artifacts",
        "",
    ] + [f"- `{rel}`" for rel in sorted(artifacts.keys())]

    summary_path = args.out_dir / "summary.md"
    summary_path.write_text("\n".join(summary) + "\n", encoding="utf-8")
    print(f"[gizmodel-cli] Completed {job_id} in {cur.get('duration_s')}s -> {args.out_dir}", flush=True)


if __name__ == "__main__":
    main()
