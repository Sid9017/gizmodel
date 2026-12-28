# gizmodel

本地 3D 生成模型（对标 Tripo 商业管线）实验仓库，实测环境：**Apple M2 Ultra (60-core GPU, Metal 4) / 64 GB Unified Memory / Blender 5.1.0 (Cycles Metal)**。

## 已验证实验路线

1. **Hunyuan3D-2.1 (纯 Apple MLX)**：通过 [`dgrauet/Hunyuan3D-2.1-mlx`](https://github.com/dgrauet/Hunyuan3D-2.1-mlx) 原生 MLX 跑通 Stage 1（图像 → 白模）+ Stage 2（6 视角 2K PBR 贴图烘焙），零 PyTorch、零 CUDA。
2. **TripoSG 1.5B (PyTorch MPS) + Hunyuan3D-2.1 PBR Paint (MLX)**：通过 [`VAST-AI-Research/TripoSG`](https://github.com/VAST-AI-Research/TripoSG)（Tripo 官方开源 1.5B Rectified Flow 几何模型，MIT，免审核）在 MPS 上生成 512³ 高精白模，再直接接入 Hunyuan3D-2.1 MLX Stage 2 烘焙 2K PBR 材质（两者默认坐标系完全一致，无需旋转对齐）。
3. **TRELLIS.2 (4B, O-Voxel)**：已配齐 [`shivampkumar/trellis-mac`](https://github.com/shivampkumar/trellis-mac) 安装与封装脚本（`scripts/setup_trellis2.sh` / `scripts/run_trellis2.py`），但运行时依赖 HuggingFace gated 仓库 `facebook/dinov3-vitl16-pretrain-lvd1689m` 与 `briaai/RMBG-2.0`，需使用获批访问权限的 HF 账号方可运行。
4. **Blender 5.1 自动化评测与低模重拓扑**：无头测量几何质量（焊缝前后拓扑、水密性、边界/非流形边、贴图分辨率）、Cycles Metal 四视角棚拍 + 线框渲染、自动 `Decimate 10K + EMIT 通道 4-map PBR 烘焙`（BaseColor/Normal/Roughness/Metallic），以及 `Voxel Remesh + QuadriFlow 5K` 纯四边面探测。

## 实测核心结论（3 组标准测试图横向对比）

完整量化表与双模型同屏对比图见 [results/REPORT.md](results/REPORT.md)：

- **速度与内存（M2 Ultra 64 GB）**
  - `Hunyuan3D-2.1 (MLX)`：3 个案例极其稳定，总耗时 **310–313s（~5m 10s）**，Stage 1 峰值 8.1 GB / Stage 2 峰值 15.3 GB（进程 RSS ~12.6 GB）。
  - `TripoSG 1.5B (MPS) + HY2.1-Paint (MLX)`：总耗时 **244–326s（4m 04s – 5m 26s）**；TripoSG 50 步扩散本身仅需 **1.4 秒**，瓶颈在 512³ SDF 网格解码（95–177s），峰值内存仅 **~6.1 GB**。
- **造型质量对比（TripoSG vs Hunyuan3D-2.1）**
  - **硬表面宝箱**（[compare_01_hard_surface_chest.png](results/compare_01_hard_surface_chest.png)）：`TripoSG` 大平面与背面金属条更笔直顺滑；`Hunyuan3D-2.1` 前锁纯几何微浮雕更深，贴 2K PBR 后两者均接近商用高模水准。
  - **风格化角色狐狸骑士**（[compare_02_character_fox_knight.png](results/compare_02_character_fox_knight.png)）：`TripoSG` 胜出——尾巴自然侧后卷翘、头身比例与披风更贴合原图（`Hunyuan3D-2.1` 尾巴向正后方直伸偏硬），且快了约 1 分钟。
  - **镂空雕花鸟笼提灯**（[compare_03_hollow_filigree_lantern.png](results/compare_03_hollow_filigree_lantern.png)）：`TripoSG` 明显胜出——细栏杆更均匀通透、粘连大幅减少，内部镂空与悬空晶体清晰可见（代价是细杆减面后非流形边略多）。
- **游戏低模化与 Tripo P2.0 的差距**
  - **静态低模道具**：`焊接 UV 缝 → Decimate 10K → Cycles EMIT PBR 烘焙` 全部 6/6 成功，仅耗时 **2.3–2.4 秒**，体积从 8–11 MB 压至 **2.6–3.2 MB**，视觉几乎无损。
  - **原生四边面拓扑（对标 Tripo P2.0）**：仍是本地最大短板。Blender `QuadriFlow` 仅在简单闭合硬表面（Hunyuan3D 宝箱）上跑出 4,867 纯四边面（且为均匀体素流场而非语义布线），角色与镂空模型均因薄壁非流形失败跳过。

## 目录结构

```text
inputs/                 # 3 张标准测试参考图（硬表面、角色、镂空薄片）
scripts/
  setup_hunyuan.sh      # 配置 .venv-hunyuan 与 third_party/Hunyuan3D-2.1-mlx
  setup_triposg.sh      # 配置 .venv-triposg 与 third_party/TripoSG（含 MPS 兼容补丁）
  setup_trellis2.sh     # 配置 third_party/trellis-mac（需 HF gated 权限）
  run_hunyuan.py        # 运行 Hunyuan3D-2.1 MLX（支持 --existing-mesh 仅跑 Stage 2 PBR 贴图）
  run_triposg.py        # 运行 TripoSG 1.5B (MPS) 并记录耗时/峰值内存
  run_trellis2.py       # 运行 TRELLIS.2 并记录耗时/峰值内存
  eval_blender.py       # Blender 5.1 几何体检 + 4 视角渲染 + 10K 低模烘焙 + QuadriFlow 测试
  make_report.py        # 汇总对比图与 results/REPORT.md
results/                # 横向对比图、summary.json、REPORT.md（纳入 git）
outputs/                # 原始 GLB 与中间产物（已 gitignore）
third_party/            # 上游代码仓库（已 gitignore）
weights/                # 本地权重目录（已 gitignore）
```

## 快速复现

```bash
# 1. 安装环境
bash scripts/setup_hunyuan.sh
bash scripts/setup_triposg.sh

# 2. 路线 A：Hunyuan3D-2.1 (MLX) 端到端
.venv-hunyuan/bin/python scripts/run_hunyuan.py \
  --image inputs/01_hard_surface_chest.png \
  --out-dir outputs/hunyuan/01_hard_surface_chest

# 3. 路线 B：TripoSG 1.5B (MPS) 几何 + Hunyuan3D-2.1 (MLX) PBR 贴图
.venv-triposg/bin/python scripts/run_triposg.py \
  --image inputs/01_hard_surface_chest.png \
  --out-dir outputs/triposg/01_hard_surface_chest --dtype float16
.venv-hunyuan/bin/python scripts/run_hunyuan.py \
  --image inputs/01_hard_surface_chest.png \
  --out-dir outputs/triposg/01_hard_surface_chest \
  --existing-mesh outputs/triposg/01_hard_surface_chest/shape.glb

# 4. Blender 体检、渲染与 10K 低模重拓扑烘焙
blender -b --python-exit-code 1 --python scripts/eval_blender.py -- \
  --glb outputs/triposg/01_hard_surface_chest/textured.glb \
  --out-dir outputs/triposg/01_hard_surface_chest/eval \
  --retopo-target 10000

# 5. 生成汇总报告与横向对比图
.venv-hunyuan/bin/python scripts/make_report.py
```

## 持续建模服务与 GitHub Actions CI（形态 B）

本机作为 7×24 M2 Ultra 建模节点运行两层常驻 `LaunchAgent`（均开启 `ProcessType=Interactive` 保证 60 核 Metal GPU 全速）：

1. **本机单槽 FIFO 建模服务（`dev.gizmodel.service`，`http://127.0.0.1:18765`）**
   - 持久化运行时目录：`~/.local/gizmodel-runtime/`（与临时 worktree 解耦，缓存权重与双虚拟环境，零冷启动）。
   - 提供 Web 仪表盘（支持网页上传参考图、查看队列与一键打开单任务 3D 展厅）与 REST API（`POST /api/jobs`、`GET /api/jobs/<id>`）。
   - 严格单槽 FIFO 串行消费 Metal GPU，每阶段独立子进程隔离释放显存，避免本机 Agent 与 CI 任务互相抢卡。
2. **GitHub Actions Self-Hosted Runner（`~/.local/actions-runner-gizmodel/`）**
   - 挂载到私有仓库 `Sid9017/gizmodel`（标签：`self-hosted,macOS,ARM64,m2-ultra,gizmodel`）。
   - CI workflow [`.github/workflows/generate-3d.yml`](.github/workflows/generate-3d.yml) 通过 `scripts/submit_job.py` 向同一本机队列提交任务，自动产出并上传 40K PBR GLB、10K 低模 GLB、Cycles 多视角质检图与独立 3D `showcase.html` Artifact。

### 安装与运维

```bash
# 安装/更新持久化运行时与 LaunchAgent 服务
bash scripts/install_service.sh

# 注册/重启 GitHub Self-Hosted Runner（内置安全护栏：拒绝挂到 Public 仓）
bash scripts/install_runner.sh Sid9017/gizmodel

# 本地命令行直接提交一个建模任务并拉回产物
python3 scripts/submit_job.py \
  --image inputs/01_hard_surface_chest.png \
  --pipeline triposg+hy2.1 \
  --name my-chest \
  --out-dir ./my_output

# 通过 GitHub Actions CI 远程触发单资产建模（支持连发排队，不会丢单）
gh workflow run generate-3d.yml -R Sid9017/gizmodel \
  -f image_path=inputs/02_character_fox_knight.png \
  -f pipeline=triposg+hy2.1 \
  -f name=ci-fox-knight

# 通过 GitHub Actions CI 按清单批量建模（打包全部 GLB + 统一 3D 验收展厅）
gh workflow run batch-generate-3d.yml -R Sid9017/gizmodel \
  -f manifest_path=batches/sample.yaml \
  -f batch_name=my-batch

# 或直接对一个图片文件夹批量建模（本机或 CI 均支持）
python3 scripts/run_batch.py \
  --input-dir inputs \
  --out-dir ./batch_out \
  --batch-name local-batch
```

### 批量输出结构（`batch_artifact` / `--out-dir`）

```text
batch_out/
├── glb_lowpoly/<name>.glb     # 游戏低模合集（~10K tris + 4 通道 PBR，直接拖进引擎）
├── glb_40k/<name>.glb         # 40K 原始高精 PBR 合集
├── batch_showcase.html        # 多资产统一 3D 交互验收展厅（双击即可离线查看）
├── batch_summary.md           # 量化汇总表（同步显示在 GitHub Actions Summary）
├── batch_report.json          # 机器可读批量报告
└── assets/<name>/             # 单资产完整渲染图、体检 JSON 与日志
```


