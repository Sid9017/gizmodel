#!/usr/bin/env python3
"""Batch 3D asset generator for gizmodel (local FIFO service).

Supports:
  1. Manifest file (.yaml or .json) with per-asset overrides
  2. Image directory (--input-dir) auto-discovering all PNG/JPG/WEBP files

Outputs a cleanly structured batch directory:
  <out-dir>/
    glb_lowpoly/<name>.glb      # Ready-to-import game low-poly GLBs (all in one folder)
    glb_40k/<name>.glb          # 40K PBR GLBs (or raw shape GLBs for triposg-shape)
    assets/<name>/...           # Per-asset renders, metrics, logs, showcase.html
    batch_showcase.html         # Unified interactive 3D HTML viewer for the whole batch
    batch_summary.md            # Markdown table
    batch_report.json           # Machine-readable batch report
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
SLUG_RE = re.compile(r"[^a-zA-Z0-9._-]+")
MAX_EMBED_TOTAL_BYTES = 45 * 1024 * 1024


def slugify(name: str) -> str:
    s = SLUG_RE.sub("-", name.strip()).strip("-")
    return s or "asset"


def _parse_simple_yaml(text: str) -> dict[str, Any]:
    """Minimal fallback parser for gizmodel batch YAML when PyYAML is not installed."""
    root: dict[str, Any] = {}
    section: str | None = None
    cur_item: dict[str, Any] | None = None

    def coerce(val: str) -> Any:
        v = val.strip()
        if (v.startswith('"') and v.endswith('"')) or (v.startswith("'") and v.endswith("'")):
            return v[1:-1]
        if v.lower() == "true":
            return True
        if v.lower() == "false":
            return False
        if re.fullmatch(r"-?\d+", v):
            return int(v)
        return v

    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        stripped = line.strip()

        if indent == 0 and stripped.endswith(":"):
            key = stripped[:-1].strip()
            section = key
            cur_item = None
            root[key] = [] if key == "assets" else {}
            continue

        if section == "defaults" and ":" in stripped:
            k, v = stripped.split(":", 1)
            root["defaults"][k.strip()] = coerce(v)
        elif section == "assets":
            if stripped.startswith("- "):
                cur_item = {}
                root["assets"].append(cur_item)
                rest = stripped[2:].strip()
                if ":" in rest:
                    k, v = rest.split(":", 1)
                    cur_item[k.strip()] = coerce(v)
            elif cur_item is not None and ":" in stripped:
                k, v = stripped.split(":", 1)
                cur_item[k.strip()] = coerce(v)
        elif indent == 0 and ":" in stripped:
            k, v = stripped.split(":", 1)
            root[k.strip()] = coerce(v)
    return root


def load_manifest(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        data = json.loads(text)
    else:
        try:
            import yaml  # type: ignore
            data = yaml.safe_load(text) or {}
        except ImportError:
            data = _parse_simple_yaml(text)
    defaults = dict(data.get("defaults") or {})
    assets = list(data.get("assets") or [])
    return defaults, assets


def discover_dir(input_dir: Path) -> list[dict[str, Any]]:
    if not input_dir.is_dir():
        raise FileNotFoundError(f"Input directory not found: {input_dir}")
    assets = []
    for p in sorted(input_dir.iterdir()):
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            assets.append({"name": slugify(p.stem), "image": str(p)})
    return assets


def img_to_data_uri(path: Path) -> str:
    if not path.is_file():
        return ""
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def build_batch_showcase_html(out_dir: Path, batch_name: str, records: list[dict[str, Any]]) -> Path:
    """Build a unified interactive 3D HTML showcase across all succeeded assets in a batch."""
    items = []
    embed_budget = MAX_EMBED_TOTAL_BYTES

    for rec in records:
        if rec["status"] != "succeeded":
            continue
        name = rec["name"]
        asset_dir = out_dir / "assets" / name
        eval_dir = asset_dir / "eval"

        raw_rel = rec.get("glb_40k_rel") or ""
        lp_rel = rec.get("glb_lowpoly_rel") or ""

        embed_b64 = ""
        embed_src = (out_dir / lp_rel) if lp_rel else ((out_dir / raw_rel) if raw_rel else None)
        if embed_src and embed_src.is_file():
            sz = embed_src.stat().st_size
            if sz <= embed_budget:
                embed_b64 = base64.b64encode(embed_src.read_bytes()).decode("ascii")
                embed_budget -= sz

        renders = []
        for label, fname in [
            ("Raw Front 3/4", "raw_front_3q.png"),
            ("Raw Right", "raw_right.png"),
            ("Raw Back 3/4", "raw_back_3q.png"),
            ("Raw Wireframe", "raw_wireframe.png"),
            ("Low-Poly Front", "retopo_front_3q.png"),
            ("Low-Poly Wire", "retopo_wireframe.png"),
        ]:
            rp = eval_dir / fname
            if rp.is_file():
                renders.append({"label": label, "src": img_to_data_uri(rp)})

        thumb_path = (eval_dir / "raw_front_3q.png") if (eval_dir / "raw_front_3q.png").is_file() else (asset_dir / "input.png")
        items.append({
            "name": name,
            "pipeline": rec["pipeline"],
            "duration_s": rec.get("duration_s"),
            "raw_tris": rec.get("raw_tris"),
            "raw_mb": rec.get("raw_mb"),
            "retopo_tris": rec.get("retopo_tris"),
            "retopo_mb": rec.get("retopo_mb"),
            "thumb": img_to_data_uri(thumb_path),
            "input_img": img_to_data_uri(asset_dir / "input.png"),
            "raw_rel": raw_rel,
            "lp_rel": lp_rel,
            "embed_b64": embed_b64,
            "renders": renders,
        })

    payload_json = json.dumps({"batch_name": batch_name, "items": items}, ensure_ascii=False).replace("</", "<\\/")

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>gizmodel Batch Showcase · {batch_name}</title>
<style>
  :root {{ --bg:#0c0f15; --panel:#141923; --panel2:#1a2130; --bd:#273144; --txt:#eef2f8; --muted:#93a1b8; --acc:#e5a95c; --ok:#4fd19b; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--txt); font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","PingFang SC",sans-serif; }}
  .wrap {{ max-width:1360px; margin:0 auto; padding:22px 20px 60px; }}
  header {{ display:flex; justify-content:space-between; align-items:flex-end; flex-wrap:wrap; gap:12px; border-bottom:1px solid var(--bd); padding-bottom:14px; margin-bottom:18px; }}
  h1 {{ margin:0; font-size:22px; }}
  .sub {{ color:var(--muted); font-size:13px; margin-top:4px; }}
  .tabs {{ display:grid; grid-template-columns:repeat(auto-fill, minmax(210px, 1fr)); gap:10px; margin-bottom:16px; }}
  .tab {{ display:flex; align-items:center; gap:10px; padding:8px 10px; border-radius:11px; background:var(--panel); border:1px solid var(--bd); color:var(--txt); cursor:pointer; text-align:left; }}
  .tab:hover {{ border-color:#445575; background:var(--panel2); }}
  .tab.active {{ border-color:var(--acc); background:linear-gradient(135deg, rgba(229,169,92,0.14), rgba(20,25,35,0.96)); }}
  .tab img {{ width:46px; height:46px; border-radius:7px; object-fit:cover; background:#fff; flex-shrink:0; }}
  .tab .n {{ font-size:13.5px; font-weight:600; word-break:break-all; }}
  .tab .m {{ font-size:11.5px; color:var(--muted); }}
  .grid {{ display:grid; grid-template-columns:1fr 330px; gap:16px; }}
  @media(max-width:960px){{ .grid{{ grid-template-columns:1fr; }} }}
  .card {{ background:var(--panel); border:1px solid var(--bd); border-radius:14px; overflow:hidden; }}
  .bar {{ display:flex; flex-wrap:wrap; justify-content:space-between; gap:8px; padding:10px 12px; background:var(--panel2); border-bottom:1px solid var(--bd); }}
  .btns {{ display:flex; flex-wrap:wrap; gap:6px; }}
  .btn {{ border:1px solid var(--bd); background:var(--panel); color:var(--muted); padding:5px 10px; border-radius:8px; font-size:12.5px; cursor:pointer; text-decoration:none; }}
  .btn.active {{ border-color:var(--acc); color:var(--acc); background:rgba(229,169,92,0.14); }}
  .btn:disabled {{ opacity:0.35; cursor:not-allowed; }}
  .stage {{ position:relative; height:520px; background:radial-gradient(circle at 50% 42%, #242c3c 0%, #111620 68%, #0a0d13 100%); }}
  canvas {{ width:100%; height:100%; display:block; cursor:grab; }}
  .hud {{ position:absolute; left:12px; top:12px; background:rgba(12,15,21,0.78); border:1px solid rgba(255,255,255,0.08); border-radius:8px; padding:6px 10px; font-size:12px; color:var(--muted); }}
  .side {{ padding:16px; display:flex; flex-direction:column; gap:12px; }}
  .ref {{ width:100%; max-height:210px; object-fit:contain; background:#fff; border-radius:10px; border:1px solid var(--bd); }}
  .kv {{ display:grid; grid-template-columns:1fr 1fr; gap:8px; }}
  .kv div {{ background:var(--panel2); border:1px solid var(--bd); border-radius:9px; padding:8px 10px; }}
  .kv span {{ display:block; font-size:11.5px; color:var(--muted); }}
  .kv strong {{ font-size:14px; }}
  .gallery {{ display:grid; grid-template-columns:repeat(6,1fr); gap:10px; margin-top:16px; }}
  @media(max-width:960px){{ .gallery{{ grid-template-columns:repeat(3,1fr); }} }}
  .shot {{ background:var(--panel); border:1px solid var(--bd); border-radius:10px; overflow:hidden; }}
  .shot img {{ width:100%; aspect-ratio:1/1; object-fit:cover; display:block; }}
  .shot div {{ padding:6px; font-size:11.5px; color:var(--muted); text-align:center; }}
</style>
<script type="importmap">
{{ "imports": {{ "three": "https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js", "three/addons/": "https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/" }} }}
</script>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>gizmodel 批量建模验收展厅 · {batch_name}</h1>
      <div class="sub">共 {len(items)} 个成功模型 · 支持一键切换 360° 3D 预览、低模/原模切换、线框与白模检查</div>
    </div>
  </header>
  <div class="tabs" id="tabs"></div>
  <div class="grid">
    <div class="card">
      <div class="bar">
        <div class="btns">
          <button class="btn" id="v-lp">低模烘焙 GLB</button>
          <button class="btn" id="v-raw">原始成品 GLB</button>
        </div>
        <div class="btns">
          <button class="btn active" id="b-rot">自动旋转</button>
          <button class="btn" id="b-wire">线框</button>
          <button class="btn" id="b-clay">白模</button>
        </div>
      </div>
      <div class="stage">
        <canvas id="c"></canvas>
        <div class="hud" id="hud">加载中...</div>
      </div>
    </div>
    <div class="card side" id="side"></div>
  </div>
  <div class="gallery" id="gal"></div>
</div>
<script id="d" type="application/json">{payload_json}</script>
<script type="module">
import * as THREE from 'three';
import {{ OrbitControls }} from 'three/addons/controls/OrbitControls.js';
import {{ GLTFLoader }} from 'three/addons/loaders/GLTFLoader.js';
import {{ RoomEnvironment }} from 'three/addons/environments/RoomEnvironment.js';

const DATA = JSON.parse(document.getElementById('d').textContent).items;
const IS_HTTP = location.protocol === 'http:' || location.protocol === 'https:';
let idx = 0, mode = IS_HTTP ? 'raw' : 'lp', wire = false, clay = false;

const canvas = document.getElementById('c');
const renderer = new THREE.WebGLRenderer({{ canvas, antialias:true, alpha:true }});
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.outputColorSpace = THREE.SRGBColorSpace;
const scene = new THREE.Scene();
scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
const cam = new THREE.PerspectiveCamera(38, 1, 0.05, 100);
cam.position.set(1.6, 1.0, 2.7);
const ctrl = new OrbitControls(cam, canvas);
ctrl.enableDamping = true; ctrl.autoRotate = true; ctrl.autoRotateSpeed = 1.6;
const kL = new THREE.DirectionalLight(0xfff6ea, 1.4); kL.position.set(3,4,3); scene.add(kL);
scene.add(new THREE.DirectionalLight(0xcfe0ff, 0.6).translateX(-3).translateY(2));

const resize = () => {{
  const w = canvas.parentElement.clientWidth, h = canvas.parentElement.clientHeight;
  renderer.setSize(w, h, false); cam.aspect = w / h; cam.updateProjectionMatrix();
}};
addEventListener('resize', resize); resize();
(function loop(){{ requestAnimationFrame(loop); ctrl.update(); renderer.render(scene, cam); }})();

const loader = new GLTFLoader();
const clayMat = new THREE.MeshStandardMaterial({{ color:0xcbd0d8, roughness:0.52 }});
let root = null; const orig = new Map();

function applyModes() {{
  if (!root) return;
  root.traverse(o => {{
    if (!o.isMesh) return;
    if (clay) {{ clayMat.wireframe = wire; o.material = clayMat; }}
    else {{
      const m = orig.get(o); o.material = m;
      (Array.isArray(m) ? m : [m]).forEach(x => {{ if ('wireframe' in x) x.wireframe = wire; }});
    }}
  }});
}}

async function loadCurrent() {{
  if (!DATA.length) {{ document.getElementById('hud').textContent = '无成功生成的模型'; return; }}
  const it = DATA[idx];
  const bRaw = document.getElementById('v-raw'), bLp = document.getElementById('v-lp');
  bRaw.disabled = !IS_HTTP || !it.raw_rel;
  bLp.disabled = !it.lp_rel && !it.embed_b64;
  if (mode === 'raw' && bRaw.disabled) mode = 'lp';
  bRaw.classList.toggle('active', mode === 'raw');
  bLp.classList.toggle('active', mode === 'lp');

  document.getElementById('hud').textContent = '加载中...';
  let gltf;
  if (IS_HTTP && (mode === 'raw' ? it.raw_rel : it.lp_rel)) {{
    gltf = await loader.loadAsync(mode === 'raw' ? it.raw_rel : it.lp_rel);
  }} else if (it.embed_b64) {{
    const bin = atob(it.embed_b64); const u8 = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
    gltf = await new Promise((res, rej) => loader.parse(u8.buffer, '', res, rej));
  }} else {{
    document.getElementById('hud').textContent = '请通过本地 HTTP 服务打开以加载外部 GLB'; return;
  }}

  if (root) {{ scene.remove(root); orig.clear(); }}
  root = gltf.scene;
  const b = new THREE.Box3().setFromObject(root);
  const sz = b.getSize(new THREE.Vector3());
  root.scale.setScalar(1.9 / Math.max(sz.x, sz.y, sz.z, 1e-5));
  b.setFromObject(root);
  const ctr = b.getCenter(new THREE.Vector3());
  root.position.set(-ctr.x, -b.min.y, -ctr.z);
  let tris = 0;
  root.traverse(o => {{
    if (o.isMesh) {{
      orig.set(o, o.material);
      const g = o.geometry;
      tris += g.index ? g.index.count / 3 : g.attributes.position.count / 3;
    }}
  }});
  scene.add(root); applyModes();
  b.setFromObject(root); ctrl.target.copy(b.getCenter(new THREE.Vector3())); ctrl.update();
  document.getElementById('hud').textContent = `${{it.name}} · ${{mode === 'raw' ? '原始成品' : '低模烘焙'}} · ${{Math.round(tris).toLocaleString()}} tris`;
}}

function renderUI() {{
  document.getElementById('tabs').innerHTML = DATA.map((it, i) => `
    <button class="tab ${{i === idx ? 'active' : ''}}" data-i="${{i}}">
      ${{it.thumb ? `<img src="${{it.thumb}}" />` : ''}}
      <div><div class="n">${{it.name}}</div><div class="m">${{it.duration_s ?? '—'}}s · ${{it.retopo_mb ?? it.raw_mb ?? '—'}} MB</div></div>
    </button>
  `).join('');
  document.querySelectorAll('.tab').forEach(b => b.onclick = () => {{ idx = Number(b.dataset.i); renderUI(); }});
  if (!DATA.length) return;
  const it = DATA[idx];
  document.getElementById('side').innerHTML = `
    ${{it.input_img ? `<img class="ref" src="${{it.input_img}}" alt="input"/>` : ''}}
    <div class="kv">
      <div><span>资产名</span><strong>${{it.name}}</strong></div>
      <div><span>管线</span><strong>${{it.pipeline}}</strong></div>
      <div><span>总耗时</span><strong>${{it.duration_s ?? '—'}}s</strong></div>
      <div><span>低模大小</span><strong>${{it.retopo_mb ?? '—'}} MB</strong></div>
      <div><span>原始面数</span><strong>${{(it.raw_tris || 0).toLocaleString()}}</strong></div>
      <div><span>低模面数</span><strong>${{(it.retopo_tris || 0).toLocaleString()}}</strong></div>
    </div>
    <div class="btns">
      ${{it.lp_rel ? `<a class="btn" href="${{it.lp_rel}}" download>下载低模 GLB</a>` : ''}}
      ${{it.raw_rel ? `<a class="btn" href="${{it.raw_rel}}" download>下载原始 GLB</a>` : ''}}
    </div>`;
  document.getElementById('gal').innerHTML = (it.renders || []).map(r =>
    `<div class="shot"><img src="${{r.src}}" /><div>${{r.label}}</div></div>`
  ).join('');
  loadCurrent();
}}

document.getElementById('v-raw').onclick = () => {{ mode = 'raw'; loadCurrent(); }};
document.getElementById('v-lp').onclick = () => {{ mode = 'lp'; loadCurrent(); }};
document.getElementById('b-rot').onclick = e => {{ ctrl.autoRotate = !ctrl.autoRotate; e.currentTarget.classList.toggle('active', ctrl.autoRotate); }};
document.getElementById('b-wire').onclick = e => {{ wire = !wire; e.currentTarget.classList.toggle('active', wire); applyModes(); }};
document.getElementById('b-clay').onclick = e => {{ clay = !clay; e.currentTarget.classList.toggle('active', clay); applyModes(); }};
renderUI();
</script>
</body>
</html>"""
    out_path = out_dir / "batch_showcase.html"
    out_path.write_text(html, encoding="utf-8")
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a batch of 3D modeling jobs via local gizmodel FIFO service")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--manifest", type=Path, help="YAML or JSON batch manifest")
    src.add_argument("--input-dir", type=Path, help="Directory of reference images (PNG/JPG/WEBP)")
    parser.add_argument("--out-dir", required=True, type=Path, help="Batch output directory")
    parser.add_argument("--batch-name", default="batch", help="Label for showcase & report")
    parser.add_argument("--pipeline", default=None, choices=["triposg+hy2.1", "hunyuan2.1", "triposg-shape"])
    parser.add_argument("--retopo-target", type=int, default=None)
    parser.add_argument("--bake-size", type=int, default=None)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--source", default="batch-cli")
    parser.add_argument("--server", default=os.environ.get("GIZMODEL_URL", "http://127.0.0.1:18765"))
    parser.add_argument("--skip-existing", action="store_true", help="Skip assets whose output GLB already exists")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if any single asset fails")
    args = parser.parse_args()

    defaults: dict[str, Any] = {
        "pipeline": "triposg+hy2.1",
        "retopo_target": 10000,
        "bake_size": 1024,
        "seed": 42,
    }
    base_dir = Path.cwd()
    if args.manifest:
        m_defaults, assets = load_manifest(args.manifest)
        defaults.update(m_defaults)
        base_dir = args.manifest.resolve().parent
    else:
        assets = discover_dir(args.input_dir)

    if args.pipeline is not None:
        defaults["pipeline"] = args.pipeline
    if args.retopo_target is not None:
        defaults["retopo_target"] = args.retopo_target
    if args.bake_size is not None:
        defaults["bake_size"] = args.bake_size
    if args.seed is not None:
        defaults["seed"] = args.seed

    if not assets:
        print("ERROR: No assets found to generate.", file=sys.stderr)
        sys.exit(2)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    glb_lp_dir = args.out_dir / "glb_lowpoly"
    glb_40k_dir = args.out_dir / "glb_40k"
    glb_lp_dir.mkdir(parents=True, exist_ok=True)
    glb_40k_dir.mkdir(parents=True, exist_ok=True)

    t_batch = time.perf_counter()
    records: list[dict[str, Any]] = []
    seen_names: set[str] = set()

    for idx, raw_item in enumerate(assets, 1):
        raw_name = str(raw_item.get("name") or "")
        if not raw_name:
            if raw_item.get("image"):
                raw_name = Path(str(raw_item["image"])).stem
            else:
                raw_name = f"asset-{idx:02d}"
        name = slugify(raw_name)
        if name in seen_names:
            name = f"{name}-{idx:02d}"
        seen_names.add(name)

        pipeline = str(raw_item.get("pipeline", defaults["pipeline"]))
        retopo_target = int(raw_item.get("retopo_target", defaults["retopo_target"]))
        bake_size = int(raw_item.get("bake_size", defaults["bake_size"]))
        seed = int(raw_item.get("seed", defaults["seed"]))

        asset_out = args.out_dir / "assets" / name
        expected_primary = asset_out / ("shape.glb" if pipeline == "triposg-shape" else "textured.glb")

        print(f"\n=== [{idx}/{len(assets)}] {name} (pipeline={pipeline}, retopo={retopo_target}) ===", flush=True)

        rec: dict[str, Any] = {
            "name": name,
            "pipeline": pipeline,
            "retopo_target": retopo_target,
            "seed": seed,
            "status": "failed",
        }

        expected_low = asset_out / 'eval' / f'retopo_decimate_{retopo_target}.glb'
        shape_only = pipeline == 'triposg-shape'
        job_file = asset_out / 'job.json'
        cached = json.loads(job_file.read_text()) if args.skip_existing and job_file.exists() else {}
        reusable = (cached.get('status') == 'succeeded' and cached.get('pipeline') == pipeline
                    and cached.get('seed') == seed and expected_primary.is_file()
                    and (shape_only or (expected_low.is_file() and cached.get('bake_size') == bake_size
                         and cached.get('retopo_target') == retopo_target
                         and (cached.get('eval_summary') or {}).get('backend') == 'sculta+hullyeah')))
        if args.skip_existing and reusable:
            print(f"[batch] Skipping {name} — already exists at {expected_primary}", flush=True)
            rc = 0
        else:
            cmd = [
                sys.executable,
                str(SCRIPTS_DIR / "submit_job.py"),
                "--name", name,
                "--pipeline", pipeline,
                "--retopo-target", str(retopo_target),
                "--bake-size", str(bake_size),
                "--seed", str(seed),
                "--source", args.source,
                "--server", args.server,
                "--out-dir", str(asset_out),
            ]
            if raw_item.get("image_url"):
                cmd += ["--image-url", str(raw_item["image_url"])]
            elif raw_item.get("image"):
                img_p = Path(str(raw_item["image"]))
                if not img_p.is_absolute():
                    # Resolve relative to CWD first (repo root), then relative to manifest dir
                    if not img_p.exists() and (base_dir / img_p).exists():
                        img_p = base_dir / img_p
                cmd += ["--image", str(img_p)]
            else:
                rec["error"] = "Missing 'image' or 'image_url'"
                records.append(rec)
                continue

            proc = subprocess.run(cmd, check=False)
            rc = proc.returncode

        if rc == 0 and expected_primary.is_file() and (shape_only or expected_low.is_file()):
            rec["status"] = "succeeded"
            job_meta = json.loads((asset_out / "job.json").read_text()) if (asset_out / "job.json").exists() else {}
            ev = (job_meta.get("eval_summary") or {})
            rec["job_id"] = job_meta.get("id")
            rec["duration_s"] = job_meta.get("duration_s")
            rec["raw_tris"] = ev.get("raw_tris")
            rec["raw_mb"] = ev.get("raw_mb") or round(expected_primary.stat().st_size / (1024 * 1024), 2)
            rec["backend"] = ev.get("backend")
            rec["retopo_tris"] = ev.get("retopo_tris")
            rec["retopo_mb"] = ev.get("retopo_mb")

            dst_40k = glb_40k_dir / f"{name}.glb"
            shutil.copy2(expected_primary, dst_40k)
            rec["glb_40k_rel"] = dst_40k.relative_to(args.out_dir).as_posix()

            if not shape_only:
                dst_lp = glb_lp_dir / f"{name}.glb"
                shutil.copy2(expected_low, dst_lp)
                rec["glb_lowpoly_rel"] = dst_lp.relative_to(args.out_dir).as_posix()
        else:
            rec["status"] = "failed"
            rec["error"] = f"submit_job exited with code {rc}" if rc else "Missing GLB output"

        records.append(rec)

    total_s = round(time.perf_counter() - t_batch, 1)
    ok_count = sum(1 for r in records if r["status"] == "succeeded")
    fail_count = len(records) - ok_count

    showcase = build_batch_showcase_html(args.out_dir, args.batch_name, records)

    md_lines = [
        f"## gizmodel Batch 3D Generation (`{args.batch_name}`)",
        "",
        f"- **Succeeded**: `{ok_count}/{len(records)}` · **Failed**: `{fail_count}` · **Total Wall Time**: `{total_s}s`",
        f"- **Ready-to-import folders**: `glb_lowpoly/` (game low-poly) · `glb_40k/` (full 40K PBR)",
        f"- **Unified Interactive 3D Showcase**: `batch_showcase.html`",
        "",
        "| Asset | Pipeline | Status | Duration | Raw GLB | Low-Poly GLB |",
        "| :--- | :--- | :---: | ---: | ---: | ---: |",
    ]
    for r in records:
        raw_s = f"{r.get('raw_tris') or '—'} tris / {r.get('raw_mb') or '—'} MB" if r["status"] == "succeeded" else "—"
        lp_s = f"{r.get('retopo_tris') or '—'} tris / {r.get('retopo_mb') or '—'} MB" if r.get("retopo_mb") else "—"
        md_lines.append(
            f"| `{r['name']}` | `{r['pipeline']}` | {r['status']} | {r.get('duration_s') or '—'}s | {raw_s} | {lp_s} |"
        )

    (args.out_dir / "batch_summary.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    (args.out_dir / "batch_report.json").write_text(
        json.dumps(
            {
                "batch_name": args.batch_name,
                "total_s": total_s,
                "succeeded": ok_count,
                "failed": fail_count,
                "showcase": showcase.name,
                "records": records,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"\n[batch] Done: {ok_count}/{len(records)} succeeded in {total_s}s -> {args.out_dir}", flush=True)

    if ok_count == 0 or (args.strict and fail_count > 0):
        sys.exit(1)


if __name__ == "__main__":
    main()
