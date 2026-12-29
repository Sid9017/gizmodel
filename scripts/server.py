#!/usr/bin/env python3
"""Persistent single-slot FIFO 3D modeling service for Apple Silicon (M2 Ultra).

Serializes local web and CLI jobs on the same Metal device.

Endpoints:
  GET  /                         Live web dashboard + job submission form
  GET  /api/health               Health, runtime readiness, queue depth, active job
  GET  /api/jobs                 List recent jobs (newest first)
  POST /api/jobs                 Submit a job (JSON or multipart/form-data)
  GET  /api/jobs/<id>            Job status, timings, metrics, artifact URLs
  GET  /api/jobs/<id>/log        Plaintext job log
  GET  /api/jobs/<id>/files/<p>  Download any artifact inside jobs/<id>/
  DELETE /api/jobs/<id>          Cancel a queued job or delete a finished job
"""

from __future__ import annotations

import base64
import email.parser
import email.policy
import hmac
import io
import json
import mimetypes
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from PIL import Image

import eval_native

RUNTIME_DIR = Path(os.environ.get("GIZMODEL_RUNTIME_DIR", str(Path.home() / ".local" / "gizmodel-runtime"))).expanduser().resolve()
SCRIPTS_DIR = Path(os.environ.get("GIZMODEL_SCRIPTS_DIR", str(Path(__file__).resolve().parent))).expanduser().resolve()
JOBS_DIR = RUNTIME_DIR / "jobs"
HOST = os.environ.get("GIZMODEL_HOST", "127.0.0.1")
PORT = int(os.environ.get("GIZMODEL_PORT", "18765"))
API_TOKEN = os.environ.get("GIZMODEL_API_TOKEN", "").strip()
SCULTA_BIN, PBR_BIN = eval_native.tools(RUNTIME_DIR)
MAX_UPLOAD_BYTES = 50 * 1024 * 1024

VALID_PIPELINES = ("triposg+hy2.1", "hunyuan2.1", "triposg-shape")
JOB_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{4,80}$")
SLUG_RE = re.compile(r"[^a-zA-Z0-9_-]+")


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_job_id(name: str = "") -> str:
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    short = uuid.uuid4().hex[:6]
    slug = SLUG_RE.sub("-", name.strip()).strip("-")[:28].lower() if name else ""
    return f"{ts}-{slug}-{short}" if slug else f"{ts}-{short}"


def img_to_data_uri(path: Path, max_dim: int = 512, quality: int = 88) -> str:
    if not path.exists():
        return ""
    im = Image.open(path).convert("RGB")
    im.thumbnail((max_dim, max_dim), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=quality, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def build_job_showcase_html(job_dir: Path, job: dict[str, Any]) -> Path:
    """Build a standalone interactive 3D showcase HTML for a single completed job."""
    job_id = job["id"]
    pipeline = job["pipeline"]
    eval_dir = job_dir / "eval"
    metrics = json.loads((job_dir / "metrics.json").read_text()) if (job_dir / "metrics.json").exists() else {}
    ev = json.loads((eval_dir / "eval_metrics.json").read_text()) if (eval_dir / "eval_metrics.json").exists() else {}

    textured_glb = job_dir / "textured.glb"
    shape_glb = job_dir / "shape.glb"
    lp_candidates = sorted(eval_dir.glob("retopo_decimate_*.glb")) if eval_dir.exists() else []
    lp_glb = lp_candidates[0] if lp_candidates else None
    primary_glb = textured_glb if textured_glb.exists() else shape_glb

    renders = []
    for label, fname in [
        ("Raw Front 3/4", "raw_front_3q.png"),
        ("Raw Right", "raw_right.png"),
        ("Raw Back 3/4", "raw_back_3q.png"),
        ("Raw Left 3/4", "raw_left_3q.png"),
        ("Raw Wireframe", "raw_wireframe.png"),
        ("Low-Poly Front", "retopo_front_3q.png"),
        ("Low-Poly Back", "retopo_back_3q.png"),
        ("Low-Poly Wire", "retopo_wireframe.png"),
    ]:
        p = eval_dir / fname
        if p.exists():
            renders.append({"label": label, "src": img_to_data_uri(p, max_dim=512, quality=90)})

    embed_glb = lp_glb if (lp_glb and lp_glb.exists()) else primary_glb
    embed_b64 = ""
    if embed_glb and embed_glb.exists() and embed_glb.stat().st_size <= 20 * 1024 * 1024:
        embed_b64 = base64.b64encode(embed_glb.read_bytes()).decode("ascii")

    payload = {
        "job_id": job_id,
        "name": job.get("name") or job_id,
        "pipeline": pipeline,
        "created_at": job.get("created_at"),
        "duration_s": job.get("duration_s"),
        "input_img": img_to_data_uri(job_dir / "input.png", max_dim=512, quality=90),
        "renders": renders,
        "raw_url": f"/api/jobs/{job_id}/files/{primary_glb.name}" if primary_glb and primary_glb.exists() else "",
        "lp_url": f"/api/jobs/{job_id}/files/eval/{lp_glb.name}" if lp_glb and lp_glb.exists() else "",
        "embed_b64": embed_b64,
        "metrics": metrics,
        "eval_raw": ev.get("raw", {}),
        "eval_retopo": ev.get("retopo_decimate", {}),
    }
    p_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>gizmodel · {job_id}</title>
<style>
  :root {{ --bg:#0c0f15; --panel:#141923; --panel2:#1a2130; --bd:#273144; --txt:#eef2f8; --muted:#93a1b8; --acc:#e5a95c; --ok:#4fd19b; }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--bg); color:var(--txt); font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","PingFang SC",sans-serif; }}
  .wrap {{ max-width:1260px; margin:0 auto; padding:22px 20px 56px; }}
  header {{ display:flex; justify-content:space-between; align-items:flex-end; flex-wrap:wrap; gap:12px; border-bottom:1px solid var(--bd); padding-bottom:14px; margin-bottom:18px; }}
  h1 {{ margin:0; font-size:21px; }}
  .sub {{ color:var(--muted); font-size:13px; margin-top:4px; }}
  .grid {{ display:grid; grid-template-columns:1fr 340px; gap:16px; }}
  @media(max-width:960px){{ .grid{{ grid-template-columns:1fr; }} }}
  .card {{ background:var(--panel); border:1px solid var(--bd); border-radius:14px; overflow:hidden; }}
  .bar {{ display:flex; flex-wrap:wrap; justify-content:space-between; gap:8px; padding:10px 12px; background:var(--panel2); border-bottom:1px solid var(--bd); }}
  .btns {{ display:flex; flex-wrap:wrap; gap:6px; }}
  .btn {{ border:1px solid var(--bd); background:var(--panel); color:var(--muted); padding:5px 10px; border-radius:8px; font-size:12.5px; cursor:pointer; }}
  .btn.active {{ border-color:var(--acc); color:var(--acc); background:rgba(229,169,92,0.14); }}
  .btn:disabled {{ opacity:0.38; cursor:not-allowed; }}
  .stage {{ position:relative; height:520px; background:radial-gradient(circle at 50% 42%, #242c3c 0%, #111620 68%, #0a0d13 100%); }}
  canvas {{ width:100%; height:100%; display:block; cursor:grab; }}
  .hud {{ position:absolute; left:12px; top:12px; background:rgba(12,15,21,0.75); border:1px solid rgba(255,255,255,0.08); border-radius:8px; padding:6px 10px; font-size:12px; color:var(--muted); }}
  .side {{ padding:16px; display:flex; flex-direction:column; gap:12px; }}
  .ref {{ width:100%; max-height:220px; object-fit:contain; background:#fff; border-radius:10px; border:1px solid var(--bd); }}
  .kv {{ display:grid; grid-template-columns:1fr 1fr; gap:8px; }}
  .kv div {{ background:var(--panel2); border:1px solid var(--bd); border-radius:9px; padding:8px 10px; }}
  .kv span {{ display:block; font-size:11.5px; color:var(--muted); }}
  .kv strong {{ font-size:14.5px; }}
  .gallery {{ display:grid; grid-template-columns:repeat(4,1fr); gap:10px; margin-top:18px; }}
  @media(max-width:860px){{ .gallery{{ grid-template-columns:repeat(2,1fr); }} }}
  .shot {{ background:var(--panel); border:1px solid var(--bd); border-radius:10px; overflow:hidden; }}
  .shot img {{ width:100%; aspect-ratio:1/1; object-fit:cover; display:block; }}
  .shot div {{ padding:6px 8px; font-size:12px; color:var(--muted); text-align:center; }}
</style>
<script type="importmap">
{{ "imports": {{ "three": "https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js", "three/addons/": "https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/" }} }}
</script>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>gizmodel · {job.get("name") or job_id}</h1>
      <div class="sub">Job <code>{job_id}</code> · Pipeline <code>{pipeline}</code> · Total {job.get("duration_s", "—")}s</div>
    </div>
    <div class="btns" id="dl-links"></div>
  </header>
  <div class="grid">
    <div class="card">
      <div class="bar">
        <div class="btns">
          <button class="btn active" id="v-raw">原始成品 GLB</button>
          <button class="btn" id="v-lp">低模烘焙 GLB</button>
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
<script id="d" type="application/json">{p_json}</script>
<script type="module">
import * as THREE from 'three';
import {{ OrbitControls }} from 'three/addons/controls/OrbitControls.js';
import {{ GLTFLoader }} from 'three/addons/loaders/GLTFLoader.js';
import {{ RoomEnvironment }} from 'three/addons/environments/RoomEnvironment.js';

const D = JSON.parse(document.getElementById('d').textContent);
const IS_HTTP = location.protocol === 'http:' || location.protocol === 'https:';
let mode = (IS_HTTP && D.raw_url) ? 'raw' : 'lp';
let wire = false, clay = false;

const side = document.getElementById('side');
const raw = D.eval_raw || {{}}, lp = D.eval_retopo || {{}};
side.innerHTML = `
  ${{D.input_img ? `<img class="ref" src="${{D.input_img}}" alt="input"/>` : ''}}
  <div class="kv">
    <div><span>总耗时</span><strong>${{D.duration_s ?? '—'}}s</strong></div>
    <div><span>Pipeline</span><strong>${{D.pipeline}}</strong></div>
    <div><span>原始面数</span><strong>${{(raw.triangulated_faces || 0).toLocaleString()}}</strong></div>
    <div><span>原始大小</span><strong>${{raw.glb_size_mb ?? '—'}} MB</strong></div>
    <div><span>低模面数</span><strong>${{(lp.triangulated_faces || 0).toLocaleString()}}</strong></div>
    <div><span>低模大小</span><strong>${{lp.glb_size_mb ?? '—'}} MB</strong></div>
    ${{lp.hullyeah ? `<div><span>后处理</span><strong>Sculta + Hullyeah</strong></div><div><span>烘焙分辨率</span><strong>${{lp.bake_size}} px</strong></div>` : ''}}
  </div>`;

document.getElementById('gal').innerHTML = (D.renders || []).map(r =>
  `<div class="shot"><img src="${{r.src}}" alt="${{r.label}}"/><div>${{r.label}}</div></div>`
).join('');

const dl = document.getElementById('dl-links');
if (IS_HTTP) {{
  if (D.raw_url) dl.innerHTML += `<a class="btn" href="${{D.raw_url}}" download>下载原始 GLB</a>`;
  if (D.lp_url) dl.innerHTML += `<a class="btn" href="${{D.lp_url}}" download>下载低模 GLB</a>`;
}}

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

async function loadModel() {{
  document.getElementById('hud').textContent = '加载中...';
  let gltf;
  if (IS_HTTP && (mode === 'raw' ? D.raw_url : D.lp_url)) {{
    gltf = await loader.loadAsync(mode === 'raw' ? D.raw_url : D.lp_url);
  }} else if (D.embed_b64) {{
    const bin = atob(D.embed_b64); const u8 = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
    gltf = await new Promise((res, rej) => loader.parse(u8.buffer, '', res, rej));
  }} else {{
    document.getElementById('hud').textContent = '无可用 GLB'; return;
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
  document.getElementById('hud').textContent = `${{mode === 'raw' ? '原始成品' : '低模烘焙'}} · ${{Math.round(tris).toLocaleString()}} tris`;
}}

const bRaw = document.getElementById('v-raw'), bLp = document.getElementById('v-lp');
if (!IS_HTTP || !D.raw_url) bRaw.disabled = true;
if (!D.lp_url && !D.embed_b64) bLp.disabled = true;
bRaw.classList.toggle('active', mode === 'raw'); bLp.classList.toggle('active', mode === 'lp');
bRaw.onclick = () => {{ mode = 'raw'; bRaw.classList.add('active'); bLp.classList.remove('active'); loadModel(); }};
bLp.onclick = () => {{ mode = 'lp'; bLp.classList.add('active'); bRaw.classList.remove('active'); loadModel(); }};
document.getElementById('b-rot').onclick = e => {{ ctrl.autoRotate = !ctrl.autoRotate; e.currentTarget.classList.toggle('active', ctrl.autoRotate); }};
document.getElementById('b-wire').onclick = e => {{ wire = !wire; e.currentTarget.classList.toggle('active', wire); applyModes(); }};
document.getElementById('b-clay').onclick = e => {{ clay = !clay; e.currentTarget.classList.toggle('active', clay); applyModes(); }};
loadModel();
</script>
</body>
</html>"""
    out = job_dir / "showcase.html"
    out.write_text(html, encoding="utf-8")
    return out


class JobManager:
    def __init__(self) -> None:
        JOBS_DIR.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._queue: queue.Queue[str] = queue.Queue()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._active_job_id: str | None = None
        self._load_existing_jobs()
        self._worker = threading.Thread(target=self._worker_loop, name="gpu-fifo-worker", daemon=True)
        self._worker.start()

    def _job_file(self, job_id: str) -> Path:
        return JOBS_DIR / job_id / "job.json"

    def _save_job(self, job: dict[str, Any]) -> None:
        p = self._job_file(job["id"])
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(job, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)

    def _load_existing_jobs(self) -> None:
        queued_to_resume: list[tuple[str, str]] = []
        for jf in sorted(JOBS_DIR.glob("*/job.json")):
            try:
                job = json.loads(jf.read_text(encoding="utf-8"))
                jid = job["id"]
                if job.get("status") == "running":
                    job["status"] = "failed"
                    job["error"] = "Interrupted by service restart"
                    job["finished_at"] = utc_now()
                    self._save_job(job)
                elif job.get("status") == "queued":
                    queued_to_resume.append((job.get("created_at", ""), jid))
                self._jobs[jid] = job
            except Exception:
                continue
        for _, jid in sorted(queued_to_resume):
            self._queue.put(jid)

    def runtime_status(self) -> dict[str, Any]:
        hy_py = RUNTIME_DIR / "venv-hunyuan" / "bin" / "python"
        tsg_py = RUNTIME_DIR / "venv-triposg" / "bin" / "python"
        return {
            "runtime_dir": str(RUNTIME_DIR),
            "scripts_dir": str(SCRIPTS_DIR),
            "hunyuan_ready": hy_py.exists() and (RUNTIME_DIR / "third_party" / "Hunyuan3D-2.1-mlx").exists(),
            "triposg_ready": tsg_py.exists() and (RUNTIME_DIR / "third_party" / "TripoSG").exists(),
            "postprocessor": eval_native.BACKEND,
            "sculta_ready": SCULTA_BIN.is_file() and os.access(SCULTA_BIN, os.X_OK),
            "hullyeah_ready": PBR_BIN.is_file() and os.access(PBR_BIN, os.X_OK),
        }

    def health(self) -> dict[str, Any]:
        with self._lock:
            queued = sum(1 for j in self._jobs.values() if j.get("status") == "queued")
            active = self._jobs.get(self._active_job_id) if self._active_job_id else None
        return {
            "status": "ok",
            "service": "gizmodel",
            "host": HOST,
            "port": PORT,
            "queue_depth": queued,
            "active_job": {
                "id": active["id"],
                "name": active.get("name"),
                "pipeline": active.get("pipeline"),
                "stage": active.get("stage"),
                "started_at": active.get("started_at"),
            } if active else None,
            "pipelines": list(VALID_PIPELINES),
            "runtime": self.runtime_status(),
        }

    def list_jobs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            items = sorted(self._jobs.values(), key=lambda j: j.get("created_at", ""), reverse=True)
            return [dict(j) for j in items[:limit]]

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            j = self._jobs.get(job_id)
            return dict(j) if j else None

    def submit(self, img_bytes: bytes, params: dict[str, Any]) -> dict[str, Any]:
        pipeline = str(params.get("pipeline", "triposg+hy2.1"))
        if pipeline not in VALID_PIPELINES:
            raise ValueError(f"Unsupported pipeline '{pipeline}'. Must be one of {VALID_PIPELINES}")

        target = int(params.get("retopo_target", 10000))
        size = int(params.get("bake_size", 1024))
        eval_native.validate(target, size)

        # Validate image bytes with Pillow and normalize to PNG
        try:
            im = Image.open(io.BytesIO(img_bytes))
            im.load()
        except Exception as e:
            raise ValueError(f"Invalid input image: {e}") from e

        name = str(params.get("name", "")).strip()
        job_id = make_job_id(name)
        job_dir = JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        input_png = job_dir / "input.png"
        im.save(input_png, format="PNG")

        job: dict[str, Any] = {
            "id": job_id,
            "name": name or job_id,
            "source": str(params.get("source", "api")),
            "pipeline": pipeline,
            "retopo_target": target,
            "bake_size": size,
            "seed": int(params.get("seed", 42)),
            "steps": int(params.get("steps", 50)),
            "skip_eval": bool(params.get("skip_eval", False)),
            "keep_raw_shape": bool(params.get("keep_raw_shape", False)),
            "status": "queued",
            "stage": "queued",
            "created_at": utc_now(),
            "started_at": None,
            "finished_at": None,
            "duration_s": None,
            "error": None,
            "artifacts": {},
            "metrics": None,
            "eval_summary": None,
        }
        with self._lock:
            self._jobs[job_id] = job
            self._save_job(job)
        self._queue.put(job_id)
        return dict(job)

    def delete_or_cancel(self, job_id: str) -> tuple[bool, str]:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return False, "not_found"
            if job["status"] == "running":
                return False, "cannot_delete_running_job"
            if job["status"] == "queued":
                job["status"] = "cancelled"
                job["stage"] = "cancelled"
                job["finished_at"] = utc_now()
                self._save_job(job)
                return True, "cancelled"
            self._jobs.pop(job_id, None)
        shutil.rmtree(JOBS_DIR / job_id, ignore_errors=True)
        return True, "deleted"

    def _update(self, job_id: str, **fields: Any) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return
            job.update(fields)
            self._save_job(job)

    def _run_step(self, cmd: list[str], log_file: Path, env: dict[str, str]) -> None:
        with log_file.open("a", encoding="utf-8") as lf:
            lf.write(f"\n=== [{utc_now()}] RUN: {' '.join(cmd)} ===\n")
            lf.flush()
            proc = subprocess.run(cmd, stdout=lf, stderr=subprocess.STDOUT, env=env, cwd=str(RUNTIME_DIR))
            if proc.returncode != 0:
                raise RuntimeError(f"Step exited with code {proc.returncode}: {' '.join(cmd[:3])}")

    def _worker_loop(self) -> None:
        while True:
            job_id = self._queue.get()
            try:
                job = self.get_job(job_id)
                if not job or job.get("status") != "queued":
                    continue
                self._execute_job(job)
            except Exception as e:
                print(f"[Worker] Unexpected error on {job_id}: {e}", file=sys.stderr, flush=True)
            finally:
                with self._lock:
                    if self._active_job_id == job_id:
                        self._active_job_id = None
                self._queue.task_done()

    def _execute_job(self, job: dict[str, Any]) -> None:
        job_id = job["id"]
        job_dir = JOBS_DIR / job_id
        log_file = job_dir / "job.log"
        input_png = job_dir / "input.png"

        with self._lock:
            self._active_job_id = job_id
        t0 = time.perf_counter()
        self._update(job_id, status="running", stage="starting", started_at=utc_now())

        env = os.environ.copy()
        env["GIZMODEL_RUNTIME_DIR"] = str(RUNTIME_DIR)
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTORCH_ENABLE_MPS_FALLBACK"] = "1"

        hy_py = str(RUNTIME_DIR / "venv-hunyuan" / "bin" / "python")
        tsg_py = str(RUNTIME_DIR / "venv-triposg" / "bin" / "python")
        pipeline = job["pipeline"]

        try:
            if not job.get("skip_eval") and pipeline != "triposg-shape":
                for tool in (SCULTA_BIN, PBR_BIN):
                    if not tool.is_file() or not os.access(tool, os.X_OK):
                        raise RuntimeError(f"Missing {tool.name}; rerun scripts/install_service.sh")
            if pipeline == "triposg+hy2.1":
                self._update(job_id, stage="triposg_shape")
                self._run_step(
                    [
                        tsg_py, str(SCRIPTS_DIR / "run_triposg.py"),
                        "--image", str(input_png),
                        "--out-dir", str(job_dir),
                        "--steps", str(job["steps"]),
                        "--seed", str(job["seed"]),
                        "--dtype", "float16",
                    ],
                    log_file, env,
                )
                self._update(job_id, stage="hunyuan_pbr_paint")
                self._run_step(
                    [
                        hy_py, str(SCRIPTS_DIR / "run_hunyuan.py"),
                        "--image", str(input_png),
                        "--out-dir", str(job_dir),
                        "--existing-mesh", str(job_dir / "shape.glb"),
                        "--seed", str(job["seed"]),
                    ],
                    log_file, env,
                )
                target_glb = job_dir / "textured.glb"
                if not job.get("keep_raw_shape") and (job_dir / "shape.glb").exists() and target_glb.exists():
                    (job_dir / "shape.glb").unlink(missing_ok=True)
            elif pipeline == "hunyuan2.1":
                self._update(job_id, stage="hunyuan_shape_and_paint")
                self._run_step(
                    [
                        hy_py, str(SCRIPTS_DIR / "run_hunyuan.py"),
                        "--image", str(input_png),
                        "--out-dir", str(job_dir),
                        "--steps", str(job["steps"]),
                        "--seed", str(job["seed"]),
                    ],
                    log_file, env,
                )
                target_glb = job_dir / "textured.glb"
                if not job.get("keep_raw_shape") and (job_dir / "shape.glb").exists() and target_glb.exists():
                    (job_dir / "shape.glb").unlink(missing_ok=True)
            elif pipeline == "triposg-shape":
                self._update(job_id, stage="triposg_shape")
                self._run_step(
                    [
                        tsg_py, str(SCRIPTS_DIR / "run_triposg.py"),
                        "--image", str(input_png),
                        "--out-dir", str(job_dir),
                        "--steps", str(job["steps"]),
                        "--seed", str(job["seed"]),
                        "--dtype", "float16",
                    ],
                    log_file, env,
                )
                target_glb = job_dir / "shape.glb"
            else:
                raise ValueError(f"Unknown pipeline: {pipeline}")

            if not target_glb.is_file():
                raise RuntimeError(f"Generation did not produce {target_glb.name}")
            if not job.get("skip_eval"):
                stage = "mesh_preview" if pipeline == "triposg-shape" else "sculta_hullyeah"
                self._update(job_id, stage=stage)
                cmd = [
                    hy_py, str(SCRIPTS_DIR / "eval_native.py"),
                    "--glb", str(target_glb),
                    "--out-dir", str(job_dir / "eval"),
                    "--retopo-target", str(job["retopo_target"]),
                    "--bake-size", str(job["bake_size"]),
                ]
                if pipeline == "triposg-shape":
                    cmd.append("--skip-retopo")
                self._run_step(cmd, log_file, env)

            # Remove heavy OBJ intermediates (keep GLBs + renders + metrics)
            for ext in ("textured.obj", "textured.mtl"):
                (job_dir / ext).unlink(missing_ok=True)
            for jpg in job_dir.glob("textured*.jpg"):
                jpg.unlink(missing_ok=True)

            duration_s = round(time.perf_counter() - t0, 2)
            metrics = json.loads((job_dir / "metrics.json").read_text()) if (job_dir / "metrics.json").exists() else None
            ev_path = job_dir / "eval" / "eval_metrics.json"
            ev = json.loads(ev_path.read_text()) if ev_path.exists() else {}

            self._update(job_id, stage="building_showcase", duration_s=duration_s)
            cur = self.get_job(job_id) or job
            cur["duration_s"] = duration_s
            build_job_showcase_html(job_dir, cur)

            # Collect artifact index
            artifacts: dict[str, str] = {}
            for p in sorted(job_dir.rglob("*")):
                if p.is_file() and p.name != "job.json":
                    rel = p.relative_to(job_dir).as_posix()
                    artifacts[rel] = f"/api/jobs/{job_id}/files/{rel}"

            eval_summary = {
                "backend": ev.get("backend"),
                "renderer": ev.get("renderer"),
                "bake_size": ev.get("retopo_decimate", {}).get("bake_size"),
                "bake_s": ev.get("retopo_decimate", {}).get("hullyeah", {}).get("bake_s"),
                "raw_tris": ev.get("raw", {}).get("triangulated_faces"),
                "raw_mb": ev.get("raw", {}).get("glb_size_mb"),
                "retopo_tris": ev.get("retopo_decimate", {}).get("triangulated_faces"),
                "retopo_mb": ev.get("retopo_decimate", {}).get("glb_size_mb"),
                "retopo_bake_s": ev.get("retopo_decimate", {}).get("retopo_bake_s"),
                "quadriflow_status": ev.get("retopo_quadriflow", {}).get("status"),
            } if ev else None

            self._update(
                job_id,
                status="succeeded",
                stage="done",
                finished_at=utc_now(),
                duration_s=duration_s,
                metrics=metrics,
                eval_summary=eval_summary,
                artifacts=artifacts,
            )
        except Exception as e:
            duration_s = round(time.perf_counter() - t0, 2)
            with log_file.open("a", encoding="utf-8") as lf:
                lf.write(f"\n[ERROR] {e}\n")
            self._update(
                job_id,
                status="failed",
                stage="failed",
                finished_at=utc_now(),
                duration_s=duration_s,
                error=str(e),
            )


MANAGER: JobManager | None = None


DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>gizmodel · M2 Ultra 本地 3D 建模队列服务</title>
<style>
  :root { --bg:#0c0f15; --panel:#141923; --panel2:#1a2130; --bd:#273144; --txt:#eef2f8; --muted:#93a1b8; --acc:#e5a95c; --ok:#4fd19b; --err:#f26b6b; --blue:#6ba8ff; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--txt); font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","PingFang SC",sans-serif; }
  .wrap { max-width:1240px; margin:0 auto; padding:24px 20px 60px; }
  header { display:flex; justify-content:space-between; align-items:flex-end; flex-wrap:wrap; gap:14px; border-bottom:1px solid var(--bd); padding-bottom:14px; margin-bottom:20px; }
  h1 { margin:0 0 4px; font-size:22px; }
  .sub { color:var(--muted); font-size:13px; }
  .pill { display:inline-flex; align-items:center; gap:6px; padding:5px 11px; border-radius:999px; background:var(--panel2); border:1px solid var(--bd); font-size:12px; color:var(--muted); }
  .dot { width:8px; height:8px; border-radius:50%; background:var(--ok); }
  .dot.busy { background:var(--acc); }
  .grid { display:grid; grid-template-columns:360px 1fr; gap:18px; align-items:start; }
  @media(max-width:920px){ .grid{ grid-template-columns:1fr; } }
  .card { background:var(--panel); border:1px solid var(--bd); border-radius:14px; padding:16px; }
  .card h2 { margin:0 0 12px; font-size:15.5px; }
  label { display:block; font-size:12px; color:var(--muted); margin:10px 0 4px; }
  input, select { width:100%; padding:8px 10px; border-radius:8px; border:1px solid var(--bd); background:var(--panel2); color:var(--txt); font-size:13px; }
  button.primary { margin-top:14px; width:100%; padding:10px; border-radius:9px; border:none; background:var(--acc); color:#111; font-weight:650; font-size:13.5px; cursor:pointer; }
  button.primary:disabled { opacity:0.5; cursor:not-allowed; }
  table { width:100%; border-collapse:collapse; font-size:13px; }
  th, td { padding:10px 8px; border-bottom:1px solid var(--bd); text-align:left; vertical-align:middle; }
  th { color:var(--muted); font-size:12px; font-weight:600; }
  tr:last-child td { border-bottom:none; }
  .st { display:inline-block; padding:2px 8px; border-radius:999px; font-size:11.5px; font-weight:600; }
  .st.queued { background:rgba(107,168,255,0.15); color:var(--blue); }
  .st.running { background:rgba(229,169,92,0.18); color:var(--acc); }
  .st.succeeded { background:rgba(79,209,155,0.15); color:var(--ok); }
  .st.failed, .st.cancelled { background:rgba(242,107,107,0.15); color:var(--err); }
  .links a { color:var(--acc); text-decoration:none; margin-right:8px; font-size:12px; }
  .links a:hover { text-decoration:underline; }
  .msg { margin-top:8px; font-size:12.5px; color:var(--muted); }
  .thumb { width:44px; height:44px; border-radius:6px; object-fit:cover; background:#fff; border:1px solid var(--bd); }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>gizmodel · Apple M2 Ultra 3D 建模服务</h1>
      <div class="sub">网页和命令行共用本机队列，按提交顺序处理</div>
    </div>
    <div id="health-pill" class="pill"><span class="dot"></span>连接中...</div>
  </header>
  <div class="grid">
    <div class="card">
      <h2>提交新建模任务</h2>
      <form id="f">
        <label>参考图片 (PNG / JPG)</label>
        <input type="file" name="image" accept="image/*" required />
        <label>资产名称（可选）</label>
        <input type="text" name="name" placeholder="例如: magic-sword" />
        <label>建模管线</label>
        <select name="pipeline">
          <option value="triposg+hy2.1" selected>TripoSG 1.5B (MPS) + HY2.1 Paint (MLX)（推荐）</option>
          <option value="hunyuan2.1">Hunyuan3D-2.1 (纯 MLX)</option>
          <option value="triposg-shape">TripoSG 1.5B 仅白模（快速）</option>
        </select>
        <label>低模烘焙目标面数 (Tris)</label>
        <input type="number" name="retopo_target" value="10000" min="1000" max="100000" step="1000" />
        <button class="primary" type="submit" id="sub-btn">加入 GPU 队列生成 3D</button>
        <div class="msg" id="msg"></div>
      </form>
    </div>
    <div class="card">
      <h2>任务队列与历史产物</h2>
      <table>
        <thead><tr><th>预览</th><th>任务 / 来源</th><th>管线</th><th>状态</th><th>耗时 / 体积</th><th>产物</th></tr></thead>
        <tbody id="rows"><tr><td colspan="6" style="color:var(--muted)">加载中...</td></tr></tbody>
      </table>
    </div>
  </div>
</div>
<script>
async function refresh() {
  const [h, j] = await Promise.all([
    fetch('/api/health').then(r => r.json()),
    fetch('/api/jobs').then(r => r.json()),
  ]);
  const hp = document.getElementById('health-pill');
  if (!h.runtime.sculta_ready || !h.runtime.hullyeah_ready) {
    hp.textContent = 'Sculta / Hullyeah 未就绪';
  } else if (h.active_job) {
    hp.innerHTML = `<span class="dot busy"></span>运行中: ${h.active_job.name} (${h.active_job.stage}) · 排队 ${h.queue_depth}`;
  } else {
    hp.innerHTML = `<span class="dot"></span>GPU 空闲 · Sculta + Hullyeah · 排队 ${h.queue_depth}`;
  }
  const rows = document.getElementById('rows');
  if (!j.jobs.length) {
    rows.innerHTML = '<tr><td colspan="6" style="color:var(--muted)">暂无任务，可在左侧上传参考图或通过 submit_job.py 提交。</td></tr>';
    return;
  }
  rows.innerHTML = j.jobs.map(x => {
    const a = x.artifacts || {};
    const thumb = a['eval/raw_front_3q.png'] || a['input.png'] || '';
    const ev = x.eval_summary || {};
    const meta = x.duration_s ? `${x.duration_s}s` + (ev.retopo_mb ? ` · ${ev.retopo_tris ?? "低模"} tris · ${ev.retopo_mb}MB` : (ev.raw_mb ? ` · ${ev.raw_mb}MB` : '')) : (x.stage || '—');
    const links = [];
    if (a['showcase.html']) links.push(`<a href="${a['showcase.html']}" target="_blank">3D 展厅</a>`);
    if (a['textured.glb']) links.push(`<a href="${a['textured.glb']}" download>原始 GLB</a>`);
    const lpKey = Object.keys(a).find(k => k.startsWith('eval/retopo_decimate_') && k.endsWith('.glb'));
    if (lpKey) links.push(`<a href="${a[lpKey]}" download>低模 GLB</a>`);
    if (a['shape.glb']) links.push(`<a href="${a['shape.glb']}" download>白模 GLB</a>`);
    links.push(`<a href="/api/jobs/${x.id}/log" target="_blank">日志</a>`);
    return `<tr>
      <td>${thumb ? `<img class="thumb" src="${thumb}" />` : ''}</td>
      <td><strong>${x.name}</strong><br/><span style="font-size:11.5px;color:var(--muted)">${x.id} · ${x.source}</span></td>
      <td><code>${x.pipeline}</code></td>
      <td><span class="st ${x.status}">${x.status}</span><div style="font-size:11px;color:var(--muted)">${x.stage || ''}</div></td>
      <td>${meta}</td>
      <td class="links">${links.join('')}</td>
    </tr>`;
  }).join('');
}

document.getElementById('f').addEventListener('submit', async (e) => {
  e.preventDefault();
  const btn = document.getElementById('sub-btn');
  const msg = document.getElementById('msg');
  btn.disabled = true; msg.textContent = '正在上传并排队...';
  try {
    const fd = new FormData(e.target);
    fd.append('source', 'web');
    const res = await fetch('/api/jobs', { method: 'POST', body: fd });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || res.statusText);
    msg.textContent = `已入队：${data.id}`;
    e.target.reset();
    refresh();
  } catch (err) {
    msg.textContent = `提交失败：${err.message}`;
  } finally {
    btn.disabled = false;
  }
});

refresh();
setInterval(refresh, 4000);
</script>
</body>
</html>
"""


def parse_multipart(content_type: str, body: bytes) -> tuple[dict[str, str], dict[str, bytes]]:
    raw = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8") + body
    msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(raw)
    fields: dict[str, str] = {}
    files: dict[str, bytes] = {}
    if msg.is_multipart():
        for part in msg.iter_parts():
            disp = part.get_content_disposition()
            if disp != "form-data":
                continue
            name = part.get_param("name", header="content-disposition")
            filename = part.get_param("filename", header="content-disposition")
            payload = part.get_payload(decode=True) or b""
            if filename:
                files[name] = payload
            elif name:
                fields[name] = payload.decode("utf-8", errors="replace")
    return fields, files


def fetch_image_url(url: str) -> bytes:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("image_url must use http:// or https://")
    req = urllib.request.Request(url, headers={"User-Agent": "gizmodel-service/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise ValueError("Remote image exceeds 50 MB limit")
        return data


class GizmodelHandler(BaseHTTPRequestHandler):
    server_version = "gizmodel/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stdout.write(f"[{utc_now()}] {self.address_string()} - {fmt % args}\n")
        sys.stdout.flush()

    def _send_json(self, status: int, obj: Any) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _check_auth(self) -> bool:
        if not API_TOKEN:
            return True
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer ") and hmac.compare_digest(auth[7:].strip(), API_TOKEN):
            return True
        self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Unauthorized"})
        return False

    def do_GET(self) -> None:
        assert MANAGER is not None
        path = urllib.parse.urlparse(self.path).path

        if path == "/":
            body = DASHBOARD_HTML.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/api/health":
            self._send_json(HTTPStatus.OK, MANAGER.health())
            return

        if path == "/api/jobs":
            self._send_json(HTTPStatus.OK, {"jobs": MANAGER.list_jobs()})
            return

        m = re.match(r"^/api/jobs/([^/]+)$", path)
        if m:
            jid = m.group(1)
            job = MANAGER.get_job(jid)
            if not job:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Job not found"})
                return
            self._send_json(HTTPStatus.OK, job)
            return

        m = re.match(r"^/api/jobs/([^/]+)/log$", path)
        if m:
            jid = m.group(1)
            if not JOB_ID_RE.match(jid):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid job id"})
                return
            log_path = JOBS_DIR / jid / "job.log"
            text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else "(no log yet)\n"
            body = text.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        m = re.match(r"^/api/jobs/([^/]+)/files/(.+)$", path)
        if m:
            jid, rel = m.group(1), urllib.parse.unquote(m.group(2))
            if not JOB_ID_RE.match(jid):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid job id"})
                return
            base = (JOBS_DIR / jid).resolve()
            target = (base / rel).resolve()
            if not target.is_relative_to(base) or not target.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Artifact not found"})
                return
            ctype, _ = mimetypes.guess_type(str(target))
            if target.suffix == ".glb":
                ctype = "model/gltf-binary"
            ctype = ctype or "application/octet-stream"
            data = target.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:
        assert MANAGER is not None
        if not self._check_auth():
            return
        path = urllib.parse.urlparse(self.path).path
        if path != "/api/jobs":
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return

        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > MAX_UPLOAD_BYTES:
            self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Payload empty or > 50 MB"})
            return

        body = self.rfile.read(length)
        ctype = self.headers.get("Content-Type", "")
        try:
            if ctype.startswith("multipart/form-data"):
                fields, files = parse_multipart(ctype, body)
                img_bytes = files.get("image")
                if not img_bytes and fields.get("image_url"):
                    img_bytes = fetch_image_url(fields["image_url"])
                if not img_bytes:
                    raise ValueError("Missing 'image' file or 'image_url'")
                params: dict[str, Any] = dict(fields)
            else:
                params = json.loads(body.decode("utf-8"))
                if params.get("image_b64"):
                    img_bytes = base64.b64decode(params["image_b64"])
                elif params.get("image_path"):
                    p = Path(params["image_path"]).expanduser().resolve()
                    if not p.is_file():
                        raise ValueError(f"image_path not found: {p}")
                    img_bytes = p.read_bytes()
                elif params.get("image_url"):
                    img_bytes = fetch_image_url(params["image_url"])
                else:
                    raise ValueError("Provide one of: image_b64, image_path, image_url")

            job = MANAGER.submit(img_bytes, params)
            self._send_json(HTTPStatus.ACCEPTED, job)
        except ValueError as e:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(e)})
        except Exception as e:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(e)})

    def do_DELETE(self) -> None:
        assert MANAGER is not None
        if not self._check_auth():
            return
        path = urllib.parse.urlparse(self.path).path
        m = re.match(r"^/api/jobs/([^/]+)$", path)
        if not m:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return
        ok, reason = MANAGER.delete_or_cancel(m.group(1))
        if not ok:
            status = HTTPStatus.NOT_FOUND if reason == "not_found" else HTTPStatus.CONFLICT
            self._send_json(status, {"error": reason})
            return
        self._send_json(HTTPStatus.OK, {"status": reason, "id": m.group(1)})


def main() -> None:
    global MANAGER
    MANAGER = JobManager()
    httpd = ThreadingHTTPServer((HOST, PORT), GizmodelHandler)
    print(f"[gizmodel-server] Listening on http://{HOST}:{PORT} (runtime={RUNTIME_DIR})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("[gizmodel-server] Shutting down...", flush=True)
        httpd.shutdown()


if __name__ == "__main__":
    main()
