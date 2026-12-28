#!/usr/bin/env python3
"""Aggregate model metrics and Blender eval metrics into visual comparison sheets and REPORT.md."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
CASES = [
    ("01_hard_surface_chest", "硬表面道具：蒸汽朋克宝箱"),
    ("02_character_fox_knight", "风格化角色：A-Pose 狐狸骑士"),
    ("03_hollow_filigree_lantern", "薄片/镂空拓扑：雕花鸟笼提灯"),
]
MODELS = [
    ("hunyuan", "Hunyuan3D-2.1 (MLX)"),
    ("triposg", "TripoSG 1.5B (MPS) + HY2.1-Paint (MLX)"),
    ("trellis2", "TRELLIS.2 (Mac)"),
]


def load_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for p in (
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/SFNS.ttf",
        "/Library/Fonts/Arial.ttf",
    ):
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def make_case_sheet(case_id: str, input_img: Path, out_dir: Path, results_dir: Path) -> Path | None:
    """Create a grid sheet: Input + each model's raw 4 views + wireframe + retopo front & wireframe."""
    tile = 320
    header_h = 34
    pad = 8

    rows: list[tuple[str, list[tuple[str, Path]]]] = []
    for model_key, model_label in MODELS:
        eval_dir = out_dir / model_key / case_id / "eval"
        if not (eval_dir / "eval_metrics.json").exists():
            continue
        items = [
            ("Input", input_img),
            ("Raw Front 3/4", eval_dir / "raw_front_3q.png"),
            ("Raw Right", eval_dir / "raw_right.png"),
            ("Raw Back 3/4", eval_dir / "raw_back_3q.png"),
            ("Raw Wireframe", eval_dir / "raw_wireframe.png"),
        ]
        if (eval_dir / "retopo_front_3q.png").exists():
            items += [
                ("Decimate 10K", eval_dir / "retopo_front_3q.png"),
                ("Decimate Wire", eval_dir / "retopo_wireframe.png"),
            ]
        if (eval_dir / "quad_front_3q.png").exists():
            items += [
                ("QuadriFlow 5K", eval_dir / "quad_front_3q.png"),
                ("Quad Wire", eval_dir / "quad_wireframe.png"),
            ]
        rows.append((model_label, items))

    if not rows:
        return None

    cols = max(len(items) for _, items in rows)
    width = pad + cols * (tile + pad)
    row_h = header_h + tile + 26 + pad
    height = pad + len(rows) * row_h

    canvas = Image.new("RGB", (width, height), (245, 246, 248))
    draw = ImageDraw.Draw(canvas)
    title_font = load_font(18)
    label_font = load_font(14)

    for r_idx, (row_title, items) in enumerate(rows):
        y0 = pad + r_idx * row_h
        draw.text((pad, y0 + 6), f"{case_id}  |  {row_title}", fill=(25, 30, 40), font=title_font)
        for c_idx, (cap, img_path) in enumerate(items):
            x = pad + c_idx * (tile + pad)
            y = y0 + header_h
            if img_path.exists():
                im = Image.open(img_path).convert("RGB")
                im.thumbnail((tile, tile), Image.LANCZOS)
                bg = Image.new("RGB", (tile, tile), (255, 255, 255))
                bg.paste(im, ((tile - im.width) // 2, (tile - im.height) // 2))
                canvas.paste(bg, (x, y))
            else:
                draw.rectangle([x, y, x + tile, y + tile], outline=(200, 200, 205), fill=(235, 235, 240))
            draw.text((x + 6, y + tile + 4), cap, fill=(60, 65, 75), font=label_font)

    out_path = results_dir / f"compare_{case_id}.png"
    canvas.save(out_path)
    return out_path


def fmt_num(v, suffix="") -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.1f}{suffix}"
    if isinstance(v, int):
        return f"{v:,}{suffix}"
    return f"{v}{suffix}"


def main() -> None:
    parser = argparse.ArgumentParser(description="Build comparison sheets & REPORT.md")
    parser.add_argument("--outputs-dir", type=Path, default=ROOT / "outputs")
    parser.add_argument("--results-dir", type=Path, default=ROOT / "results")
    args = parser.parse_args()

    args.results_dir.mkdir(parents=True, exist_ok=True)
    summary_records = []

    lines = [
        "# Local 3D Generation Benchmark Report (Apple M2 Ultra, 64 GB)",
        "",
        "测试环境：Apple M2 Ultra (60-core GPU, Metal 4) / 64 GB Unified Memory / Blender 5.1.0 (Cycles Metal)。",
        "",
        "## 1. 量化汇总表",
        "",
        "| Case | Model | 总耗时 (s) | 峰值内存 (MLX / RSS) | 原始面数 (Tris) | 几何水密 | 边界/非流形边 | 贴图分辨率 | GLB 大小 | 10K 低模烘焙 | 10K 低模大小 | QuadriFlow 纯四边面 |",
        "| :--- | :--- | ---: | :---: | ---: | :---: | :---: | :--- | ---: | ---: | ---: | :--- |",
    ]

    for case_id, case_title in CASES:
        input_img = ROOT / "inputs" / f"{case_id}.png"
        sheet = make_case_sheet(case_id, input_img, args.outputs_dir, args.results_dir)
        for model_key, model_label in MODELS:
            run_dir = args.outputs_dir / model_key / case_id
            m = load_json(run_dir / "metrics.json")
            ev = load_json(run_dir / "eval" / "eval_metrics.json")
            if not m and not ev:
                continue

            total_s = m["timings_s"].get("total") if m else None
            mem_dict = m.get("memory_mb", {}) if m else {}
            mlx_peak = max(
                filter(None, [mem_dict.get("stage1_mlx_peak"), mem_dict.get("stage2_mlx_peak")]),
                default=None,
            )
            rss_peak = (
                mem_dict.get("overall_rss_peak")
                or mem_dict.get("child_rss_peak")
                or mem_dict.get("stage2_rss_peak")
                or mem_dict.get("stage1_rss_peak")
            )
            if mlx_peak and rss_peak:
                mem_str = f"{mlx_peak/1024:.1f} GB / {rss_peak/1024:.1f} GB"
            elif rss_peak:
                mem_str = f"— / {rss_peak/1024:.1f} GB"
            else:
                mem_str = "—"
            raw = ev.get("raw", {}) if ev else {}
            retopo = ev.get("retopo_decimate", {}) if ev else {}
            qflow = ev.get("retopo_quadriflow") or ev.get("quadriflow_probe") or {}

            tex_str = ", ".join(f"{t['width']}x{t['height']}" for t in raw.get("textures", [])) or "无"
            watertight = "是" if raw.get("is_watertight") else "否"
            edges_str = f"{raw.get('boundary_edges', '—')} / {raw.get('non_manifold_edges', '—')}"
            if qflow.get("status") == "ok":
                qf_str = f"OK ({qflow.get('quads_raw', 0):,} quads, {qflow.get('elapsed_s', 0)}s)"
            elif qflow.get("status") == "skipped_nonmanifold":
                qf_str = f"SKIP (non-manifold, {qflow.get('elapsed_s', 0)}s)"
            elif qflow:
                qf_str = f"FAIL ({qflow.get('error', qflow.get('status', ''))[:32]})"
            else:
                qf_str = "—"

            retopo_str = (
                f"{retopo.get('triangulated_faces', 0):,} tris / {retopo.get('retopo_bake_s', 0)}s"
                if retopo else "—"
            )

            lines.append(
                f"| `{case_id}` | {model_label} | {fmt_num(total_s, 's')} | {mem_str} | "
                f"{fmt_num(raw.get('triangulated_faces'))} | {watertight} | {edges_str} | {tex_str} | "
                f"{fmt_num(raw.get('glb_size_mb'), ' MB')} | {retopo_str} | "
                f"{fmt_num(retopo.get('glb_size_mb'), ' MB')} | {qf_str} |"
            )

            summary_records.append({
                "case_id": case_id,
                "case_title": case_title,
                "model": model_key,
                "model_label": model_label,
                "generation_metrics": m,
                "blender_eval": ev,
                "sheet": str(sheet.relative_to(ROOT)) if sheet else None,
            })

    lines += ["", "## 2. 多视角渲染与线框对比图", ""]
    for case_id, case_title in CASES:
        sheet = args.results_dir / f"compare_{case_id}.png"
        if sheet.exists():
            lines += [
                f"### {case_title} (`{case_id}`)",
                "",
                f"![{case_id}](./{sheet.name})",
                "",
            ]

    (args.results_dir / "summary.json").write_text(json.dumps(summary_records, indent=2), encoding="utf-8")
    (args.results_dir / "REPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[Report] Written {args.results_dir / 'REPORT.md'}", flush=True)


if __name__ == "__main__":
    main()
