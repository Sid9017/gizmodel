#!/usr/bin/env python3
"""Run VAST-AI/TripoSG (1.5B Rectified Flow) on Apple Silicon MPS and record metrics."""

from __future__ import annotations

import argparse
import json
import os
import resource
import sys
import time
from pathlib import Path

os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")

ROOT = Path(__file__).resolve().parent.parent
_RT_ENV = os.environ.get("GIZMODEL_RUNTIME_DIR")
RUNTIME = Path(_RT_ENV).expanduser().resolve() if _RT_ENV else ROOT
TRIPOSG_REPO = (
    RUNTIME / "third_party" / "TripoSG"
    if (RUNTIME / "third_party" / "TripoSG").exists()
    else ROOT / "third_party" / "TripoSG"
)
sys.path.insert(0, str(TRIPOSG_REPO))
sys.path.insert(0, str(TRIPOSG_REPO / "scripts"))

import numpy as np
import torch
import trimesh
from huggingface_hub import snapshot_download
from PIL import Image


def peak_rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024)


def prepare_image_device(
    image_path: Path,
    rmbg_net: torch.nn.Module,
    device: str,
    padding_ratio: float = 0.1,
) -> Image.Image:
    """Device-agnostic equivalent of TripoSG scripts/image_process.py (runs on MPS/CPU)."""
    import cv2
    import torch.nn.functional as F
    from skimage.measure import label
    from skimage.morphology import remove_small_objects

    img_pil = Image.open(image_path).convert("RGB")
    rgb = np.array(img_pil, dtype=np.uint8)
    h0, w0 = rgb.shape[:2]

    rgb_t = torch.from_numpy(rgb).to(device=device, dtype=torch.float32).permute(2, 0, 1) / 255.0
    rgb_1024 = F.interpolate(rgb_t.unsqueeze(0), size=(1024, 1024), mode="bilinear", align_corners=False)
    # BriaRMBG expects [-0.5, 0.5] normalized input
    rmbg_in = rgb_1024 - 0.5
    with torch.no_grad():
        preds = rmbg_net(rmbg_in)
        pred = preds[0][0] if isinstance(preds, (list, tuple)) else preds
    alpha_t = F.interpolate(pred, size=(h0, w0), mode="bilinear", align_corners=False).squeeze(0).squeeze(0)
    ma, mi = alpha_t.max(), alpha_t.min()
    alpha_t = (alpha_t - mi) / (ma - mi + 1e-8)

    alpha_u8 = (alpha_t * 255.0).clamp(0, 255).to(torch.uint8).cpu().numpy()
    _, alpha_bin = cv2.threshold(alpha_u8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    labeled = label(alpha_bin)
    cleaned = remove_small_objects(labeled, min_size=200) > 0
    if not np.any(cleaned):
        cleaned = np.any(rgb < 245, axis=-1)

    ys, xs = np.where(cleaned)
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1

    # Composite foreground on pure white
    alpha_f = cleaned.astype(np.float32)[:, :, None]
    comp = (rgb.astype(np.float32) * alpha_f + 255.0 * (1.0 - alpha_f)).astype(np.uint8)
    crop = Image.fromarray(comp[y0:y1, x0:x1])

    cw, ch = crop.size
    side = int(max(cw, ch) * (1.0 + 2.0 * padding_ratio))
    canvas = Image.new("RGB", (side, side), (255, 255, 255))
    canvas.paste(crop, ((side - cw) // 2, (side - ch) // 2))
    return canvas


def main() -> None:
    parser = argparse.ArgumentParser(description="Run TripoSG 1.5B shape generation on Apple Silicon MPS")
    parser.add_argument("--image", required=True, type=Path, help="Input reference image")
    parser.add_argument("--out-dir", required=True, type=Path, help="Output directory")
    parser.add_argument("--steps", type=int, default=50, help="Rectified Flow inference steps")
    parser.add_argument("--guidance", type=float, default=7.0, help="CFG guidance scale")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    parser.add_argument("--dtype", default="float16", choices=["float16", "bfloat16", "float32"])
    parser.add_argument("--faces", type=int, default=-1, help="Optional pymeshlab simplification target (-1 = raw)")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    dtype_map = {
        "float16": torch.float16,
        "bfloat16": torch.bfloat16,
        "float32": torch.float32,
    }
    dtype = dtype_map[args.dtype]

    weights_root = RUNTIME / "weights" if (RUNTIME / "weights").exists() else ROOT / "weights"
    triposg_dir = weights_root / "TripoSG"
    rmbg_dir = weights_root / "RMBG-1.4"

    t_total = time.perf_counter()
    t0 = time.perf_counter()
    snapshot_download(repo_id="VAST-AI/TripoSG", local_dir=str(triposg_dir))
    snapshot_download(repo_id="briaai/RMBG-1.4", local_dir=str(rmbg_dir))
    dl_s = round(time.perf_counter() - t0, 2)

    from triposg.pipelines.pipeline_triposg import TripoSGPipeline
    from briarmbg import BriaRMBG

    t0 = time.perf_counter()
    rmbg_net = BriaRMBG.from_pretrained(str(rmbg_dir)).to(device)
    rmbg_net.eval()
    pipe = TripoSGPipeline.from_pretrained(str(triposg_dir)).to(device, dtype)
    load_s = round(time.perf_counter() - t0, 2)
    print(f"[TripoSG] Loaded on {device} ({args.dtype}) in {load_s}s (sync {dl_s}s)", flush=True)

    t0 = time.perf_counter()
    img_pil = prepare_image_device(args.image, rmbg_net=rmbg_net, device=device)
    img_pil.save(args.out_dir / "input_prep.png")

    with torch.no_grad():
        generator = torch.Generator(device=device).manual_seed(args.seed)
        outputs = pipe(
            image=img_pil,
            generator=generator,
            num_inference_steps=args.steps,
            guidance_scale=args.guidance,
            use_flash_decoder=False,
        ).samples[0]

    verts = np.asarray(outputs[0], dtype=np.float32)
    faces = np.ascontiguousarray(outputs[1])
    mesh = trimesh.Trimesh(verts, faces)

    if args.faces > 0 and len(mesh.faces) > args.faces:
        import pymeshlab
        ms = pymeshlab.MeshSet()
        ms.add_mesh(pymeshlab.Mesh(vertex_matrix=mesh.vertices, face_matrix=mesh.faces))
        ms.meshing_merge_close_vertices()
        ms.meshing_decimation_quadric_edge_collapse(targetfacenum=args.faces)
        m = ms.current_mesh()
        mesh = trimesh.Trimesh(vertices=m.vertex_matrix(), faces=m.face_matrix())

    gen_s = round(time.perf_counter() - t0, 2)
    shape_glb = args.out_dir / "shape.glb"
    mesh.export(str(shape_glb))

    mps_alloc_mb = 0.0
    if device == "mps" and hasattr(torch.mps, "current_allocated_memory"):
        mps_alloc_mb = round(torch.mps.current_allocated_memory() / (1024 * 1024), 1)

    metrics = {
        "model": "triposg-1.5b-mps",
        "weights": "VAST-AI/TripoSG",
        "input_image": str(args.image),
        "config": {
            "device": device,
            "dtype": args.dtype,
            "steps": args.steps,
            "guidance": args.guidance,
            "seed": args.seed,
            "faces": args.faces,
        },
        "timings_s": {
            "weights_sync": dl_s,
            "shape_load": load_s,
            "shape_gen": gen_s,
            "total": round(time.perf_counter() - t_total, 2),
        },
        "memory_mb": {
            "stage1_rss_peak": round(peak_rss_mb(), 1),
            "stage1_mps_alloc": mps_alloc_mb,
            "overall_rss_peak": round(peak_rss_mb(), 1),
        },
        "stage1_mesh": {
            "vertices": int(len(mesh.vertices)),
            "faces": int(len(mesh.faces)),
        },
        "outputs": {
            "shape_glb": str(shape_glb),
            "shape_glb_mb": round(shape_glb.stat().st_size / (1024 * 1024), 2),
        },
    }
    metrics_path = args.out_dir / "metrics.json"
    metrics_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(
        f"[TripoSG] Generated in {gen_s}s ({len(mesh.vertices)} verts, {len(mesh.faces)} faces, "
        f"RSS peak {metrics['memory_mb']['overall_rss_peak']} MB) -> {shape_glb}",
        flush=True,
    )


if __name__ == "__main__":
    main()
