#!/usr/bin/env python3
"""Build an interactive 3D HTML showcase for TripoSG 1.5B (MPS) + Hunyuan3D-2.1 Paint (MLX) results.

Generates outputs/triposg_showcase.html:
- Over HTTP (e.g. http://127.0.0.1:8765/outputs/triposg_showcase.html):
  loads 40K Raw PBR GLB, 10K Retopo PBR GLB, and Hunyuan3D-2.1 40K PBR GLB live via fetch.
- Over file:// (opened straight from disk):
  automatically falls back to embedded base64 10K Retopo PBR GLBs + embedded studio renders.
"""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT_HTML = ROOT / "outputs" / "triposg_showcase.html"

CASES = [
    {
        "id": "01_hard_surface_chest",
        "short": "01 硬表面宝箱",
        "title": "蒸汽朋克宝箱（Hard-Surface Prop）",
        "badge": "硬表面 · PBR 金属/木纹/皮革",
        "note": "TripoSG 大平面与背面黄铜边条笔直顺滑，搭配 Hunyuan3D-2.1 2K PBR 贴图后金属反光与皮革磨损质感极佳；Blender 10K 低模烘焙仅 2.4s，体积从 11.0 MB 压至 3.2 MB。",
    },
    {
        "id": "02_character_fox_knight",
        "short": "02 狐狸骑士角色",
        "title": "A-Pose 狐狸骑士（Stylized Character）",
        "badge": "风格化角色 · 360° 姿态还原",
        "note": "本组 TripoSG 表现明显胜过纯 Hunyuan3D-2.1：尾巴自然侧后卷翘、头身比例与披风下摆高度贴合原图，且总耗时仅 243.7s（快了约 1 分钟）。",
    },
    {
        "id": "03_hollow_filigree_lantern",
        "short": "03 镂空雕花提灯",
        "title": "雕花鸟笼提灯（Hollow Filigree）",
        "badge": "镂空薄壁 · 悬空内部结构",
        "note": "对传统 SDF 模型最难的镂空压力测试：TripoSG 512³ 网格成功还原细金属栅栏、顶部拱肋与内部悬空琥珀晶体，通透度显著优于 Hunyuan3D-2.1，总耗时 253.0s。",
    },
]


def img_to_data_uri(path: Path, max_dim: int = 640, quality: int = 88) -> str:
    if not path.exists():
        return ""
    im = Image.open(path).convert("RGB")
    im.thumbnail((max_dim, max_dim), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=quality, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def file_to_b64(path: Path) -> str:
    if not path.exists():
        return ""
    return base64.b64encode(path.read_bytes()).decode("ascii")


def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def build_payload() -> list[dict]:
    items = []
    for c in CASES:
        cid = c["id"]
        tsg_dir = ROOT / "outputs" / "triposg" / cid
        hy_dir = ROOT / "outputs" / "hunyuan" / cid
        tsg_m = load_json(tsg_dir / "metrics.json")
        tsg_ev = load_json(tsg_dir / "eval" / "eval_metrics.json")
        hy_m = load_json(hy_dir / "metrics.json")
        hy_ev = load_json(hy_dir / "eval" / "eval_metrics.json")

        tsg_raw = tsg_ev.get("raw", {})
        tsg_lp = tsg_ev.get("retopo_decimate", {})
        hy_raw = hy_ev.get("raw", {})

        renders = []
        for label, fname in [
            ("Raw Front 3/4 (40K)", "raw_front_3q.png"),
            ("Raw Right (40K)", "raw_right.png"),
            ("Raw Back 3/4 (40K)", "raw_back_3q.png"),
            ("Raw Left 3/4 (40K)", "raw_left_3q.png"),
            ("Raw Wireframe (40K)", "raw_wireframe.png"),
            ("10K Low-Poly Front", "retopo_front_3q.png"),
            ("10K Low-Poly Back", "retopo_back_3q.png"),
            ("10K Wireframe", "retopo_wireframe.png"),
        ]:
            p = tsg_dir / "eval" / fname
            if p.exists():
                renders.append({"label": label, "src": img_to_data_uri(p, max_dim=512, quality=90)})

        items.append({
            **c,
            "input_img": img_to_data_uri(ROOT / "inputs" / f"{cid}.png", max_dim=640, quality=90),
            "compare_sheet": img_to_data_uri(ROOT / "results" / f"compare_{cid}.png", max_dim=1800, quality=88),
            "renders": renders,
            "glb_urls": {
                "tsg_raw": f"/outputs/triposg/{cid}/textured.glb",
                "tsg_10k": f"/outputs/triposg/{cid}/eval/retopo_decimate_10000.glb",
                "hy_raw": f"/outputs/hunyuan/{cid}/textured.glb",
            },
            # Embedded 10K GLB so file:// offline viewing still renders live interactive 3D
            "glb_10k_b64": file_to_b64(tsg_dir / "eval" / "retopo_decimate_10000.glb"),
            "stats": {
                "total_s": tsg_m.get("timings_s", {}).get("total"),
                "shape_s": tsg_m.get("timings_s", {}).get("shape_gen"),
                "paint_s": tsg_m.get("timings_s", {}).get("paint_gen"),
                "retopo_s": tsg_lp.get("retopo_bake_s"),
                "stage1_faces": tsg_m.get("stage1_mesh", {}).get("faces"),
                "stage1_rss_gb": round(tsg_m.get("memory_mb", {}).get("stage1_rss_peak", 0) / 1024, 1),
                "paint_mlx_gb": round(tsg_m.get("memory_mb", {}).get("stage2_mlx_peak", 0) / 1024, 1),
                "raw_tris": tsg_raw.get("triangulated_faces"),
                "raw_mb": tsg_raw.get("glb_size_mb"),
                "raw_edges": f"{tsg_raw.get('boundary_edges', 0)} / {tsg_raw.get('non_manifold_edges', 0)}",
                "lp_tris": tsg_lp.get("triangulated_faces"),
                "lp_mb": tsg_lp.get("glb_size_mb"),
                "hy_total_s": hy_m.get("timings_s", {}).get("total"),
                "hy_raw_mb": hy_raw.get("glb_size_mb"),
                "hy_edges": f"{hy_raw.get('boundary_edges', 0)} / {hy_raw.get('non_manifold_edges', 0)}",
            },
        })
    return items


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>TripoSG 1.5B (MPS) + Hunyuan3D-2.1 Paint (MLX) — 本地 3D 建模实测展厅</title>
<style>
  :root {
    --bg: #0c0f15;
    --panel: #141923;
    --panel-2: #1a2130;
    --border: #273144;
    --text: #eef2f8;
    --muted: #93a1b8;
    --accent: #e5a95c;
    --accent-soft: rgba(229, 169, 92, 0.14);
    --green: #4fd19b;
    --blue: #6ba8ff;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "PingFang SC", "Helvetica Neue", sans-serif;
    line-height: 1.55;
  }
  .wrap { max-width: 1380px; margin: 0 auto; padding: 24px 24px 64px; }
  header {
    display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between;
    gap: 16px; margin-bottom: 20px; border-bottom: 1px solid var(--border); padding-bottom: 16px;
  }
  header h1 { margin: 0 0 6px; font-size: 24px; font-weight: 650; letter-spacing: -0.01em; }
  header .sub { color: var(--muted); font-size: 13.5px; }
  .pill-row { display: flex; flex-wrap: wrap; gap: 8px; }
  .pill {
    font-size: 12px; padding: 4px 10px; border-radius: 999px;
    background: var(--panel-2); border: 1px solid var(--border); color: var(--muted);
  }
  .pill strong { color: var(--text); font-weight: 600; }

  /* Case Tabs */
  .tabs { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-bottom: 18px; }
  .tab {
    display: flex; align-items: center; gap: 12px; padding: 10px 14px;
    background: var(--panel); border: 1px solid var(--border); border-radius: 12px;
    cursor: pointer; transition: all 0.16s ease; text-align: left; color: var(--text);
  }
  .tab:hover { border-color: #3d4d6b; background: var(--panel-2); }
  .tab.active { border-color: var(--accent); background: linear-gradient(135deg, rgba(229,169,92,0.14), rgba(20,25,35,0.96)); }
  .tab img { width: 52px; height: 52px; border-radius: 8px; object-fit: cover; background: #fff; flex-shrink: 0; }
  .tab .t-name { font-size: 14.5px; font-weight: 600; }
  .tab .t-meta { font-size: 12px; color: var(--muted); margin-top: 2px; }

  /* Main 3D Stage Grid */
  .stage-grid { display: grid; grid-template-columns: 1fr 370px; gap: 16px; margin-bottom: 24px; }
  @media (max-width: 1024px) { .stage-grid { grid-template-columns: 1fr; } .tabs { grid-template-columns: 1fr; } }

  .viewer-card {
    background: var(--panel); border: 1px solid var(--border); border-radius: 14px;
    overflow: hidden; display: flex; flex-direction: column;
  }
  .toolbar {
    display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
    gap: 10px; padding: 10px 14px; background: var(--panel-2); border-bottom: 1px solid var(--border);
  }
  .btn-group { display: flex; flex-wrap: wrap; gap: 6px; }
  .btn {
    border: 1px solid var(--border); background: var(--panel); color: var(--muted);
    padding: 6px 11px; border-radius: 8px; font-size: 12.5px; cursor: pointer;
    transition: all 0.14s ease; font-weight: 500;
  }
  .btn:hover { color: var(--text); border-color: #465778; }
  .btn.active { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); }
  .btn:disabled { opacity: 0.4; cursor: not-allowed; }

  .canvas-wrap {
    position: relative; height: 540px; width: 100%;
    background: radial-gradient(circle at 50% 42%, #242c3c 0%, #111620 68%, #0a0d13 100%);
  }
  #three-canvas { width: 100%; height: 100%; display: block; cursor: grab; }
  #three-canvas:active { cursor: grabbing; }
  .hud-tl, .hud-bl {
    position: absolute; left: 14px; pointer-events: none;
    background: rgba(12, 15, 21, 0.72); backdrop-filter: blur(8px);
    border: 1px solid rgba(255,255,255,0.08); border-radius: 8px; padding: 7px 11px;
    font-size: 12px; color: var(--muted);
  }
  .hud-tl { top: 14px; }
  .hud-tl strong { color: var(--text); }
  .hud-bl { bottom: 14px; font-size: 11.5px; }
  .loader {
    position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
    background: rgba(12, 15, 21, 0.55); backdrop-filter: blur(4px);
    font-size: 14px; color: var(--accent); font-weight: 500; transition: opacity 0.2s;
  }
  .loader.hidden { opacity: 0; pointer-events: none; }

  /* Side Inspector */
  .side-card {
    background: var(--panel); border: 1px solid var(--border); border-radius: 14px;
    padding: 16px; display: flex; flex-direction: column; gap: 14px;
  }
  .ref-box { display: flex; gap: 12px; align-items: center; }
  .ref-box img {
    width: 112px; height: 112px; border-radius: 10px; background: #fff;
    object-fit: contain; border: 1px solid var(--border); cursor: zoom-in;
  }
  .badge {
    display: inline-block; font-size: 11.5px; padding: 2px 8px; border-radius: 6px;
    background: var(--accent-soft); color: var(--accent); margin-bottom: 6px;
  }
  .side-card h2 { margin: 0 0 4px; font-size: 17px; }
  .note { margin: 0; font-size: 13px; color: var(--muted); }

  .kv-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .kv {
    background: var(--panel-2); border: 1px solid var(--border); border-radius: 10px;
    padding: 9px 11px;
  }
  .kv .k { font-size: 11.5px; color: var(--muted); }
  .kv .v { font-size: 15px; font-weight: 650; color: var(--text); margin-top: 2px; }
  .kv .v.accent { color: var(--accent); }
  .kv .v.green { color: var(--green); }

  .pipeline-bar {
    background: var(--panel-2); border: 1px solid var(--border); border-radius: 10px; padding: 11px 12px;
    font-size: 12.5px; color: var(--muted);
  }
  .pipeline-bar .step { display: flex; justify-content: space-between; margin: 4px 0; }
  .pipeline-bar strong { color: var(--text); }

  /* Render Gallery */
  .section-title {
    display: flex; align-items: baseline; justify-content: space-between; gap: 12px;
    margin: 28px 0 12px;
  }
  .section-title h3 { margin: 0; font-size: 16.5px; font-weight: 600; }
  .section-title span { font-size: 12.5px; color: var(--muted); }

  .gallery { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; }
  @media (max-width: 900px) { .gallery { grid-template-columns: repeat(2, 1fr); } }
  .shot {
    background: var(--panel); border: 1px solid var(--border); border-radius: 12px;
    overflow: hidden; cursor: zoom-in; transition: transform 0.14s ease, border-color 0.14s ease;
  }
  .shot:hover { transform: translateY(-2px); border-color: #465778; }
  .shot img { width: 100%; aspect-ratio: 1 / 1; object-fit: cover; display: block; background: #b4b7bc; }
  .shot .cap { padding: 8px 10px; font-size: 12px; color: var(--muted); text-align: center; }

  .compare-box {
    background: var(--panel); border: 1px solid var(--border); border-radius: 12px;
    padding: 12px; cursor: zoom-in;
  }
  .compare-box img { width: 100%; height: auto; border-radius: 8px; display: block; }

  /* Summary Table */
  table {
    width: 100%; border-collapse: collapse; background: var(--panel);
    border: 1px solid var(--border); border-radius: 12px; overflow: hidden; font-size: 13px;
  }
  th, td { padding: 10px 12px; border-bottom: 1px solid var(--border); text-align: left; }
  th { background: var(--panel-2); color: var(--muted); font-weight: 600; font-size: 12px; }
  tr:last-child td { border-bottom: none; }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  .tag-win { color: var(--green); font-weight: 600; }

  /* Lightbox */
  .lightbox {
    position: fixed; inset: 0; background: rgba(6, 8, 12, 0.92); backdrop-filter: blur(6px);
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    padding: 24px; z-index: 1000; opacity: 0; pointer-events: none; transition: opacity 0.16s;
  }
  .lightbox.open { opacity: 1; pointer-events: auto; }
  .lightbox img { max-width: 94vw; max-height: 86vh; border-radius: 10px; box-shadow: 0 20px 60px rgba(0,0,0,0.6); }
  .lightbox .lb-cap { margin-top: 12px; color: var(--muted); font-size: 13px; }
</style>
<script type="importmap">
{
  "imports": {
    "three": "https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js",
    "three/addons/": "https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/"
  }
}
</script>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>TripoSG 1.5B (MPS) + Hunyuan3D-2.1 Paint (MLX) — 本地 3D 实测展厅</h1>
      <div class="sub">100% Apple Silicon 本地生成（无 CUDA、无云端积分），支持实时 360° 交互查看 PBR 材质、线框与低模对比</div>
    </div>
    <div class="pill-row">
      <div class="pill">硬件 <strong>Apple M2 Ultra · 64 GB</strong></div>
      <div class="pill">几何 <strong>TripoSG 1.5B (MPS · 512³)</strong></div>
      <div class="pill">贴图 <strong>Hunyuan3D-2.1 Paint (MLX · 2K PBR)</strong></div>
      <div class="pill">烘焙 <strong>Blender 5.1 Cycles Metal</strong></div>
    </div>
  </header>

  <div class="tabs" id="case-tabs"></div>

  <div class="stage-grid">
    <div class="viewer-card">
      <div class="toolbar">
        <div class="btn-group" id="variant-btns">
          <button class="btn active" data-variant="tsg_raw">TripoSG + HY2.1 · 40K PBR</button>
          <button class="btn" data-variant="tsg_10k">TripoSG + HY2.1 · 10K 低模</button>
          <button class="btn" data-variant="hy_raw">对照组：Hunyuan3D-2.1 · 40K</button>
        </div>
        <div class="btn-group">
          <button class="btn active" id="btn-rotate">自动旋转</button>
          <button class="btn" id="btn-wire">线框叠加</button>
          <button class="btn" id="btn-clay">白模 Clay</button>
          <button class="btn" id="btn-reset">重置视角</button>
        </div>
      </div>
      <div class="canvas-wrap">
        <canvas id="three-canvas"></canvas>
        <div class="hud-tl" id="hud-info">加载中...</div>
        <div class="hud-bl">左键拖拽旋转 · 滚轮缩放 · 右键平移</div>
        <div class="loader" id="loader">正在加载 3D PBR 模型...</div>
      </div>
    </div>

    <div class="side-card" id="side-panel"></div>
  </div>

  <div class="section-title">
    <h3>Blender 5.1 Cycles 多视角棚拍与线框图（TripoSG + HY2.1-Paint）</h3>
    <span>点击任意图片可放大查看细节</span>
  </div>
  <div class="gallery" id="render-gallery"></div>

  <div class="section-title">
    <h3>双模型同屏横向对比（上：Hunyuan3D-2.1 MLX · 下：TripoSG 1.5B + HY2.1-Paint）</h3>
    <span>点击放大全图</span>
  </div>
  <div class="compare-box" id="compare-box"></div>

  <div class="section-title">
    <h3>三组测试案例量化汇总</h3>
    <span>全部在 M2 Ultra 64 GB 热缓存下实测</span>
  </div>
  <div id="summary-table"></div>
</div>

<div class="lightbox" id="lightbox">
  <img id="lb-img" src="" alt="" />
  <div class="lb-cap" id="lb-cap"></div>
</div>

<script id="showcase-data" type="application/json">__PAYLOAD_JSON__</script>
<script type="module">
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';

const DATA = JSON.parse(document.getElementById('showcase-data').textContent);
const IS_HTTP = location.protocol === 'http:' || location.protocol === 'https:';

let activeIdx = 0;
let activeVariant = IS_HTTP ? 'tsg_raw' : 'tsg_10k';
let autoRotate = true;
let wireOn = false;
let clayOn = false;

// --- Three.js Setup ---
const canvas = document.getElementById('three-canvas');
const wrap = canvas.parentElement;
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.1;
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;

const scene = new THREE.Scene();
const pmrem = new THREE.PMREMGenerator(renderer);
scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;

const camera = new THREE.PerspectiveCamera(38, 1, 0.05, 100);
camera.position.set(1.65, 1.05, 2.75);

const controls = new OrbitControls(camera, canvas);
controls.enableDamping = true;
controls.dampingFactor = 0.07;
controls.autoRotate = autoRotate;
controls.autoRotateSpeed = 1.6;
controls.minDistance = 0.8;
controls.maxDistance = 12;

// Studio lights
const keyLight = new THREE.DirectionalLight(0xfff6ea, 1.5);
keyLight.position.set(3.5, 4.5, 3.5);
keyLight.castShadow = true;
keyLight.shadow.mapSize.set(1024, 1024);
scene.add(keyLight);

const fillLight = new THREE.DirectionalLight(0xcfe0ff, 0.65);
fillLight.position.set(-4.0, 2.2, 2.0);
scene.add(fillLight);

const rimLight = new THREE.DirectionalLight(0xffffff, 0.9);
rimLight.position.set(0.5, 3.5, -4.0);
scene.add(rimLight);

// Ground shadow catcher
const floor = new THREE.Mesh(
  new THREE.CircleGeometry(3.2, 64),
  new THREE.ShadowMaterial({ opacity: 0.28 })
);
floor.rotation.x = -Math.PI / 2;
floor.position.y = -0.002;
floor.receiveShadow = true;
scene.add(floor);

// Subtle studio turntable ring
const ring = new THREE.Mesh(
  new THREE.RingGeometry(1.18, 1.21, 96),
  new THREE.MeshBasicMaterial({ color: 0x3b4863, side: THREE.DoubleSide, transparent: true, opacity: 0.45 })
);
ring.rotation.x = -Math.PI / 2;
ring.position.y = -0.001;
scene.add(ring);

const loader = new GLTFLoader();
const clayMaterial = new THREE.MeshStandardMaterial({ color: 0xcbd0d8, roughness: 0.52, metalness: 0.05 });
let currentRoot = null;
const origMaterials = new Map();
const glbCache = new Map();
let loadSeq = 0;

function resize() {
  const w = wrap.clientWidth;
  const h = wrap.clientHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
window.addEventListener('resize', resize);
resize();

function animate() {
  requestAnimationFrame(animate);
  controls.update();
  renderer.render(scene, camera);
}
animate();

function b64ToArrayBuffer(b64) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes.buffer;
}

function applyMaterialModes() {
  if (!currentRoot) return;
  currentRoot.traverse((obj) => {
    if (!obj.isMesh) return;
    const orig = origMaterials.get(obj);
    if (clayOn) {
      clayMaterial.wireframe = wireOn;
      obj.material = clayMaterial;
    } else if (orig) {
      obj.material = orig;
      const mats = Array.isArray(orig) ? orig : [orig];
      mats.forEach((m) => { if ('wireframe' in m) m.wireframe = wireOn; });
    }
  });
}

function mountModel(gltf, labelText) {
  if (currentRoot) {
    scene.remove(currentRoot);
    origMaterials.clear();
  }
  const root = gltf.scene.clone(true);
  const box = new THREE.Box3().setFromObject(root);
  const size = box.getSize(new THREE.Vector3());
  const maxDim = Math.max(size.x, size.y, size.z, 1e-5);
  const scale = 1.9 / maxDim;
  root.scale.setScalar(scale);

  box.setFromObject(root);
  const center = box.getCenter(new THREE.Vector3());
  root.position.x -= center.x;
  root.position.z -= center.z;
  root.position.y -= box.min.y;

  let tris = 0;
  root.traverse((obj) => {
    if (obj.isMesh) {
      obj.castShadow = true;
      obj.receiveShadow = true;
      origMaterials.set(obj, obj.material);
      const geo = obj.geometry;
      tris += geo.index ? geo.index.count / 3 : (geo.attributes.position ? geo.attributes.position.count / 3 : 0);
    }
  });

  scene.add(root);
  currentRoot = root;
  applyMaterialModes();

  box.setFromObject(root);
  const c2 = box.getCenter(new THREE.Vector3());
  controls.target.copy(c2);
  controls.update();

  document.getElementById('hud-info').innerHTML =
    `<strong>${labelText}</strong> · ${Math.round(tris).toLocaleString()} tris`;
}

async function loadActiveModel() {
  const seq = ++loadSeq;
  const item = DATA[activeIdx];
  const loaderEl = document.getElementById('loader');
  loaderEl.classList.remove('hidden');

  const variantLabels = {
    tsg_raw: `${item.short} · TripoSG 1.5B + HY2.1-Paint (40K PBR · ${item.stats.raw_mb} MB)`,
    tsg_10k: `${item.short} · TripoSG 1.5B + HY2.1-Paint (10K 烘焙低模 · ${item.stats.lp_mb} MB)`,
    hy_raw: `${item.short} · 对照组 Hunyuan3D-2.1 MLX (40K PBR · ${item.stats.hy_raw_mb} MB)`,
  };
  const cacheKey = `${item.id}:${activeVariant}`;

  try {
    if (glbCache.has(cacheKey)) {
      if (seq === loadSeq) {
        mountModel(glbCache.get(cacheKey), variantLabels[activeVariant]);
        loaderEl.classList.add('hidden');
      }
      return;
    }

    let gltf;
    if (IS_HTTP) {
      const url = item.glb_urls[activeVariant];
      gltf = await loader.loadAsync(url);
    } else {
      const buf = b64ToArrayBuffer(item.glb_10k_b64);
      gltf = await new Promise((resolve, reject) => loader.parse(buf, '', resolve, reject));
    }
    glbCache.set(cacheKey, gltf);
    if (seq === loadSeq) {
      mountModel(gltf, variantLabels[activeVariant]);
      loaderEl.classList.add('hidden');
    }
  } catch (err) {
    console.error(err);
    document.getElementById('hud-info').textContent = `加载失败：${err.message || err}`;
    loaderEl.classList.add('hidden');
  }
}

// --- UI Rendering ---
const lb = document.getElementById('lightbox');
const lbImg = document.getElementById('lb-img');
const lbCap = document.getElementById('lb-cap');
function openLightbox(src, cap) {
  lbImg.src = src;
  lbCap.textContent = cap || '';
  lb.classList.add('open');
}
lb.addEventListener('click', () => lb.classList.remove('open'));
window.addEventListener('keydown', (e) => { if (e.key === 'Escape') lb.classList.remove('open'); });

function renderTabs() {
  const el = document.getElementById('case-tabs');
  el.innerHTML = DATA.map((d, i) => `
    <button class="tab ${i === activeIdx ? 'active' : ''}" data-idx="${i}">
      <img src="${d.input_img}" alt="${d.short}" />
      <div>
        <div class="t-name">${d.short}</div>
        <div class="t-meta">${d.stats.total_s}s · 10K 低模 ${d.stats.lp_mb} MB</div>
      </div>
    </button>
  `).join('');
  el.querySelectorAll('.tab').forEach((btn) => {
    btn.addEventListener('click', () => {
      activeIdx = Number(btn.dataset.idx);
      renderAll();
    });
  });
}

function renderSidePanel() {
  const d = DATA[activeIdx];
  const s = d.stats;
  const el = document.getElementById('side-panel');
  el.innerHTML = `
    <div class="ref-box">
      <img id="ref-img" src="${d.input_img}" alt="参考输入图" title="点击放大输入原图" />
      <div>
        <span class="badge">${d.badge}</span>
        <h2>${d.title}</h2>
      </div>
    </div>
    <p class="note">${d.note}</p>
    <div class="kv-grid">
      <div class="kv"><div class="k">端到端总耗时</div><div class="v accent">${s.total_s}s</div></div>
      <div class="kv"><div class="k">对比纯 Hunyuan3D</div><div class="v ${s.total_s < s.hy_total_s ? 'green' : ''}">${s.hy_total_s}s</div></div>
      <div class="kv"><div class="k">原始 512³ 白模</div><div class="v">${(s.stage1_faces / 1e6).toFixed(2)}M 面</div></div>
      <div class="kv"><div class="k">峰值内存 (S1 / S2)</div><div class="v">${s.stage1_rss_gb} / ${s.paint_mlx_gb} GB</div></div>
      <div class="kv"><div class="k">40K PBR 成品</div><div class="v">${s.raw_mb} MB</div></div>
      <div class="kv"><div class="k">10K 低模烘焙 (${s.retopo_s}s)</div><div class="v green">${s.lp_mb} MB</div></div>
    </div>
    <div class="pipeline-bar">
      <div class="step"><span>Stage 1 · TripoSG 1.5B (MPS)</span><strong>${s.shape_s}s（扩散 1.4s）</strong></div>
      <div class="step"><span>Stage 2 · HY2.1 Paint (MLX 2K)</span><strong>${s.paint_s}s</strong></div>
      <div class="step"><span>Stage 3 · Blender 10K + 4-Map 烘焙</span><strong>${s.retopo_s}s</strong></div>
      <div class="step"><span>40K 边界 / 非流形边</span><strong>${s.raw_edges}</strong></div>
    </div>
  `;
  document.getElementById('ref-img').addEventListener('click', () => openLightbox(d.input_img, `${d.title} — 原始输入参考图`));
}

function renderGallery() {
  const d = DATA[activeIdx];
  const el = document.getElementById('render-gallery');
  el.innerHTML = d.renders.map((r) => `
    <div class="shot" data-src="${r.src}" data-cap="${d.short} · ${r.label}">
      <img src="${r.src}" alt="${r.label}" loading="lazy" />
      <div class="cap">${r.label}</div>
    </div>
  `).join('');
  el.querySelectorAll('.shot').forEach((card) => {
    card.addEventListener('click', () => openLightbox(card.dataset.src, card.dataset.cap));
  });

  const cbox = document.getElementById('compare-box');
  cbox.innerHTML = `<img src="${d.compare_sheet}" alt="双模型对比图" />`;
  cbox.onclick = () => openLightbox(d.compare_sheet, `${d.title} — Hunyuan3D-2.1 vs TripoSG 1.5B + HY2.1-Paint`);
}

function renderSummaryTable() {
  const rows = DATA.map((d) => {
    const s = d.stats;
    const faster = s.total_s < s.hy_total_s ? `<span class="tag-win">${s.total_s}s</span>` : `${s.total_s}s`;
    return `
      <tr>
        <td><strong>${d.short}</strong></td>
        <td class="num">${faster}</td>
        <td class="num">${s.hy_total_s}s</td>
        <td class="num">${(s.stage1_faces / 1e6).toFixed(2)}M</td>
        <td class="num">${s.raw_mb} MB</td>
        <td class="num"><span class="tag-win">${s.lp_mb} MB</span> (${s.lp_tris.toLocaleString()} tris)</td>
        <td class="num">${s.raw_edges}</td>
      </tr>
    `;
  }).join('');
  document.getElementById('summary-table').innerHTML = `
    <table>
      <thead>
        <tr>
          <th>测试案例</th>
          <th class="num">TripoSG + HY2.1 耗时</th>
          <th class="num">纯 HY2.1 耗时</th>
          <th class="num">TripoSG 原始白模</th>
          <th class="num">40K PBR 体积</th>
          <th class="num">10K 低模烘焙体积</th>
          <th class="num">40K 边界/非流形边</th>
        </tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

// Toolbar bindings
document.querySelectorAll('#variant-btns .btn').forEach((btn) => {
  if (!IS_HTTP && btn.dataset.variant !== 'tsg_10k') {
    btn.disabled = true;
    btn.title = 'file:// 离线打开仅内嵌 10K 低模；通过本地 HTTP 服务打开可实时切换 40K 原模与对照组';
  }
  btn.classList.toggle('active', btn.dataset.variant === activeVariant);
  btn.addEventListener('click', () => {
    if (btn.disabled) return;
    activeVariant = btn.dataset.variant;
    document.querySelectorAll('#variant-btns .btn').forEach((b) => b.classList.toggle('active', b === btn));
    loadActiveModel();
  });
});

document.getElementById('btn-rotate').addEventListener('click', (e) => {
  autoRotate = !autoRotate;
  controls.autoRotate = autoRotate;
  e.currentTarget.classList.toggle('active', autoRotate);
});
document.getElementById('btn-wire').addEventListener('click', (e) => {
  wireOn = !wireOn;
  e.currentTarget.classList.toggle('active', wireOn);
  applyMaterialModes();
});
document.getElementById('btn-clay').addEventListener('click', (e) => {
  clayOn = !clayOn;
  e.currentTarget.classList.toggle('active', clayOn);
  applyMaterialModes();
});
document.getElementById('btn-reset').addEventListener('click', () => {
  camera.position.set(1.65, 1.05, 2.75);
  controls.update();
});

function renderAll() {
  renderTabs();
  renderSidePanel();
  renderGallery();
  loadActiveModel();
}

renderSummaryTable();
renderAll();
</script>
</body>
</html>
"""


def main() -> None:
    payload = build_payload()
    payload_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    html = HTML_TEMPLATE.replace("__PAYLOAD_JSON__", payload_json)
    OUT_HTML.parent.mkdir(parents=True, exist_ok=True)
    OUT_HTML.write_text(html, encoding="utf-8")
    size_mb = OUT_HTML.stat().st_size / (1024 * 1024)
    print(f"[Showcase] Built {OUT_HTML} ({size_mb:.2f} MB)")


if __name__ == "__main__":
    main()
