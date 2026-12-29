# 历史对照实验 · Blender 5.1

这里保留早期基准以便复现，当前默认流程请看[项目说明](../../README.md)。以下命令从仓库根目录运行。

本地 3D 生成模型（对标 Tripo 商业管线）实验仓库，实测环境：**Apple M2 Ultra (60-core GPU, Metal 4) / 64 GB Unified Memory / Blender 5.1.0 (Cycles Metal)**。

## 已验证实验路线

1. **Hunyuan3D-2.1 (纯 Apple MLX)**：通过 [`dgrauet/Hunyuan3D-2.1-mlx`](https://github.com/dgrauet/Hunyuan3D-2.1-mlx) 原生 MLX 跑通 Stage 1（图像 → 白模）+ Stage 2（6 视角 2K PBR 贴图烘焙），零 PyTorch、零 CUDA。
2. **TripoSG 1.5B (PyTorch MPS) + Hunyuan3D-2.1 PBR Paint (MLX)**：通过 [`VAST-AI-Research/TripoSG`](https://github.com/VAST-AI-Research/TripoSG)（Tripo 官方开源 1.5B Rectified Flow 几何模型，MIT，免审核）在 MPS 上生成 512³ 高精白模，再直接接入 Hunyuan3D-2.1 MLX Stage 2 烘焙 2K PBR 材质（两者默认坐标系完全一致，无需旋转对齐）。
3. **TRELLIS.2 (4B, O-Voxel)**：已配齐 [`shivampkumar/trellis-mac`](https://github.com/shivampkumar/trellis-mac) 安装与封装脚本（`scripts/setup_trellis2.sh` / `scripts/run_trellis2.py`），但运行时依赖 HuggingFace gated 仓库 `facebook/dinov3-vitl16-pretrain-lvd1689m` 与 `briaai/RMBG-2.0`，需使用获批访问权限的 HF 账号方可运行。
4. **Blender 5.1 自动化评测与低模重拓扑**：无头测量几何质量（焊缝前后拓扑、水密性、边界/非流形边、贴图分辨率）、Cycles Metal 四视角棚拍 + 线框渲染、自动 `Decimate 10K + EMIT 通道 4-map PBR 烘焙`（BaseColor/Normal/Roughness/Metallic），以及 `Voxel Remesh + QuadriFlow 5K` 纯四边面探测。

## 实测核心结论（3 组标准测试图横向对比）

完整量化表与双模型同屏对比图见 [results/REPORT.md](../../results/REPORT.md)：

- **速度与内存（M2 Ultra 64 GB）**
  - `Hunyuan3D-2.1 (MLX)`：3 个案例极其稳定，总耗时 **310–313s（~5m 10s）**，Stage 1 峰值 8.1 GB / Stage 2 峰值 15.3 GB（进程 RSS ~12.6 GB）。
  - `TripoSG 1.5B (MPS) + HY2.1-Paint (MLX)`：总耗时 **244–326s（4m 04s – 5m 26s）**；TripoSG 50 步扩散本身仅需 **1.4 秒**，瓶颈在 512³ SDF 网格解码（95–177s），峰值内存仅 **~6.1 GB**。
- **造型质量对比（TripoSG vs Hunyuan3D-2.1）**
  - **硬表面宝箱**（[compare_01_hard_surface_chest.png](../../results/compare_01_hard_surface_chest.png)）：`TripoSG` 大平面与背面金属条更笔直顺滑；`Hunyuan3D-2.1` 前锁纯几何微浮雕更深，贴 2K PBR 后两者均接近商用高模水准。
  - **风格化角色狐狸骑士**（[compare_02_character_fox_knight.png](../../results/compare_02_character_fox_knight.png)）：`TripoSG` 胜出——尾巴自然侧后卷翘、头身比例与披风更贴合原图（`Hunyuan3D-2.1` 尾巴向正后方直伸偏硬），且快了约 1 分钟。
  - **镂空雕花鸟笼提灯**（[compare_03_hollow_filigree_lantern.png](../../results/compare_03_hollow_filigree_lantern.png)）：`TripoSG` 明显胜出——细栏杆更均匀通透、粘连大幅减少，内部镂空与悬空晶体清晰可见（代价是细杆减面后非流形边略多）。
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
experiments/blender/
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
blender -b --python-exit-code 1 --python experiments/blender/eval_blender.py -- \
  --glb outputs/triposg/01_hard_surface_chest/textured.glb \
  --out-dir outputs/triposg/01_hard_surface_chest/eval \
  --retopo-target 10000

# 5. 生成汇总报告与横向对比图
.venv-hunyuan/bin/python experiments/blender/make_report.py
```
