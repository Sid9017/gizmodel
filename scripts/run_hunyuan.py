#!/usr/bin/env python3
"""Run Hunyuan3D-2.1 (Apple MLX port) end-to-end and record timing & memory metrics."""

from __future__ import annotations

import argparse
import gc
import json
import os
import resource
import sys
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_RT_ENV = os.environ.get("GIZMODEL_RUNTIME_DIR")
RUNTIME = Path(_RT_ENV).expanduser().resolve() if _RT_ENV else ROOT
HY_REPO = (
    RUNTIME / "third_party" / "Hunyuan3D-2.1-mlx"
    if (RUNTIME / "third_party" / "Hunyuan3D-2.1-mlx").exists()
    else ROOT / "third_party" / "Hunyuan3D-2.1-mlx"
)
sys.path.insert(0, str(HY_REPO / "hy3dshape"))
sys.path.insert(0, str(HY_REPO / "hy3dpaint"))

# Pre-register hy3dshape subpackages so importing pipeline_mlx avoids executing
# hy3dshape/__init__.py (which eagerly imports the legacy PyTorch pipeline).
for _pkg_name, _rel in (
    ("hy3dshape", "hy3dshape/hy3dshape"),
    ("hy3dshape.models", "hy3dshape/hy3dshape/models"),
    ("hy3dshape.models.denoisers", "hy3dshape/hy3dshape/models/denoisers"),
    ("hy3dshape.models.autoencoders", "hy3dshape/hy3dshape/models/autoencoders"),
):
    _mod = types.ModuleType(_pkg_name)
    _mod.__path__ = [str(HY_REPO / _rel)]
    sys.modules[_pkg_name] = _mod

import mlx.core as mx
import numpy as np
from PIL import Image


def peak_rss_mb() -> float:
    # macOS ru_maxrss is in bytes
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024)


def prepare_input_image(src_path: Path, dst_path: Path, remove_bg: bool = False) -> Path:
    """Ensure clean centered object on pure white background with ~10% padding."""
    img = Image.open(src_path)
    if remove_bg:
        from rembg import remove
        img = remove(img.convert("RGBA"))

    if img.mode == "RGBA":
        alpha = np.array(img.split()[3])
        mask = alpha > 20
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[3])
        rgb = bg
    else:
        rgb = img.convert("RGB")
        arr = np.array(rgb)
        # Pixels not close to pure white are foreground
        mask = np.any(arr < 245, axis=-1)

    ys, xs = np.where(mask)
    if len(xs) > 0 and len(ys) > 0:
        x0, x1 = int(xs.min()), int(xs.max())
        y0, y1 = int(ys.min()), int(ys.max())
        crop = rgb.crop((x0, y0, x1 + 1, y1 + 1))
        side = int(max(crop.size) * 1.18)
        canvas = Image.new("RGB", (side, side), (255, 255, 255))
        canvas.paste(crop, ((side - crop.width) // 2, (side - crop.height) // 2))
        canvas = canvas.resize((1024, 1024), Image.LANCZOS)
        canvas.save(dst_path)
    else:
        rgb.resize((1024, 1024), Image.LANCZOS).save(dst_path)
    return dst_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Hunyuan3D-2.1 MLX benchmark")
    parser.add_argument("--image", required=True, type=Path, help="Input reference image")
    parser.add_argument("--out-dir", required=True, type=Path, help="Output directory")
    parser.add_argument("--steps", type=int, default=50, help="Shape diffusion steps")
    parser.add_argument("--guidance", type=float, default=7.5, help="Shape CFG scale")
    parser.add_argument("--octree-res", type=int, default=256, help="Marching cubes octree resolution")
    parser.add_argument("--views", type=int, default=6, help="Number of multiview paint cameras")
    parser.add_argument("--paint-res", type=int, default=512, help="Per-view paint diffusion resolution")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    parser.add_argument("--remove-bg", action="store_true", help="Run rembg before cropping")
    parser.add_argument("--shape-only", action="store_true", help="Skip Stage 2 PBR painting")
    parser.add_argument("--existing-mesh", type=Path, default=None, help="Skip Stage 1 and paint an existing shape GLB")
    parser.add_argument("--weights", default="dgrauet/hunyuan3d-2.1-mlx", help="HF repo or local dir")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    prep_img = prepare_input_image(args.image, args.out_dir / "input_prep.png", remove_bg=args.remove_bg)

    shape_glb = args.existing_mesh if args.existing_mesh else (args.out_dir / "shape.glb")
    textured_obj = args.out_dir / "textured.obj"
    textured_glb = args.out_dir / "textured.glb"

    existing_metrics_path = args.out_dir / "metrics.json"
    if args.existing_mesh and existing_metrics_path.exists():
        metrics: dict = json.loads(existing_metrics_path.read_text(encoding="utf-8"))
        metrics["model"] = f"{metrics.get('model', 'external')}+hy2.1-paint-mlx"
        metrics.setdefault("timings_s", {})
        metrics.setdefault("memory_mb", {})
        metrics.setdefault("outputs", {})
    else:
        metrics = {
            "model": "hunyuan3d-2.1-mlx",
            "weights": args.weights,
            "input_image": str(args.image),
            "config": {
                "steps": args.steps,
                "guidance": args.guidance,
                "octree_res": args.octree_res,
                "views": args.views,
                "paint_res": args.paint_res,
                "seed": args.seed,
                "shape_only": args.shape_only,
            },
            "timings_s": {},
            "memory_mb": {},
            "outputs": {},
        }

    t_total_start = time.perf_counter()

    # --- Stage 1: Shape Generation (skip when painting an external mesh) ---
    if not args.existing_mesh:
        mx.reset_peak_memory()
        t0 = time.perf_counter()
        from hy3dshape.pipeline_mlx import ShapePipeline

        shape_pipe = ShapePipeline.from_pretrained(args.weights)
        metrics["timings_s"]["shape_load"] = round(time.perf_counter() - t0, 2)
        print(f"[Hunyuan3D Stage 1] Loaded in {metrics['timings_s']['shape_load']}s", flush=True)

        t0 = time.perf_counter()
        mesh = shape_pipe(
            str(prep_img),
            num_inference_steps=args.steps,
            guidance_scale=args.guidance,
            octree_resolution=args.octree_res,
            seed=args.seed,
        )
        metrics["timings_s"]["shape_gen"] = round(time.perf_counter() - t0, 2)
        metrics["memory_mb"]["stage1_mlx_peak"] = round(mx.get_peak_memory() / (1024 * 1024), 1)
        metrics["memory_mb"]["stage1_rss_peak"] = round(peak_rss_mb(), 1)
        mesh.export(str(shape_glb))
        metrics["outputs"]["shape_glb"] = str(shape_glb)
        metrics["stage1_mesh"] = {"vertices": int(len(mesh.vertices)), "faces": int(len(mesh.faces))}
        print(
            f"[Hunyuan3D Stage 1] Generated in {metrics['timings_s']['shape_gen']}s "
            f"({len(mesh.vertices)} verts, {len(mesh.faces)} faces, "
            f"MLX peak {metrics['memory_mb']['stage1_mlx_peak']} MB)",
            flush=True,
        )

        # Free Stage 1 weights before loading Stage 2
        del shape_pipe, mesh
        gc.collect()
        mx.clear_cache()

    # --- Stage 2: PBR Texture Synthesis ---
    if not args.shape_only:
        mx.reset_peak_memory()
        t0 = time.perf_counter()
        from textureGenPipeline_mlx import Hunyuan3DPaintConfigMLX, Hunyuan3DPaintPipelineMLX

        cfg = Hunyuan3DPaintConfigMLX(max_num_view=args.views, resolution=args.paint_res)
        paint_pipe = Hunyuan3DPaintPipelineMLX(cfg)
        metrics["timings_s"]["paint_load"] = round(time.perf_counter() - t0, 2)
        print(f"[Hunyuan3D Stage 2] Loaded in {metrics['timings_s']['paint_load']}s", flush=True)

        t0 = time.perf_counter()
        paint_pipe(
            mesh_path=str(shape_glb),
            image_path=str(prep_img),
            output_mesh_path=str(textured_obj),
            use_remesh=True,
            save_glb=True,
        )
        metrics["timings_s"]["paint_gen"] = round(time.perf_counter() - t0, 2)
        metrics["memory_mb"]["stage2_mlx_peak"] = round(mx.get_peak_memory() / (1024 * 1024), 1)
        metrics["memory_mb"]["stage2_rss_peak"] = round(peak_rss_mb(), 1)
        if textured_glb.exists():
            metrics["outputs"]["textured_glb"] = str(textured_glb)
            metrics["outputs"]["textured_glb_mb"] = round(textured_glb.stat().st_size / (1024 * 1024), 2)
        print(
            f"[Hunyuan3D Stage 2] Textured in {metrics['timings_s']['paint_gen']}s "
            f"(MLX peak {metrics['memory_mb']['stage2_mlx_peak']} MB, "
            f"RSS peak {metrics['memory_mb']['stage2_rss_peak']} MB)",
            flush=True,
        )
        del paint_pipe
        gc.collect()
        mx.clear_cache()

    if args.existing_mesh:
        prev_shape = float(metrics["timings_s"].get("shape_gen", 0.0)) + float(metrics["timings_s"].get("shape_load", 0.0))
        metrics["timings_s"]["paint_stage_total"] = round(time.perf_counter() - t_total_start, 2)
        metrics["timings_s"]["total"] = round(prev_shape + metrics["timings_s"]["paint_stage_total"], 2)
        metrics["memory_mb"]["overall_rss_peak"] = round(
            max(float(metrics["memory_mb"].get("overall_rss_peak", 0.0)), peak_rss_mb()), 1
        )
    else:
        metrics["timings_s"]["total"] = round(time.perf_counter() - t_total_start, 2)
        metrics["memory_mb"]["overall_rss_peak"] = round(peak_rss_mb(), 1)
    metrics_path = args.out_dir / "metrics.json"
    metrics_path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(f"[Hunyuan3D] Done in {metrics['timings_s']['total']}s -> {metrics_path}", flush=True)


if __name__ == "__main__":
    main()
