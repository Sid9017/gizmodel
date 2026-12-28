# gizmodel

本地 3D 生成模型（对标 Tripo 商业管线）实验仓库，运行于 Apple Silicon（实测环境：Apple M2 Ultra 60-core GPU / 64 GB Unified Memory / Blender 5.1.0）。

## 实验路线

1. **Hunyuan3D-2.1 (Apple MLX)**：通过 [`dgrauet/Hunyuan3D-2.1-mlx`](https://github.com/dgrauet/Hunyuan3D-2.1-mlx) 原生 MLX 跑通 Stage 1（图像 → 白模）+ Stage 2（多视角 PBR 贴图烘焙）。
2. **TRELLIS.2 (4B, O-Voxel)**：通过 [`shivampkumar/trellis-mac`](https://github.com/shivampkumar/trellis-mac) 在 PyTorch MPS / Metal 上运行微软 TRELLIS.2（支持开放表面、镂空、原生 PBR）。
3. **Blender 5.1 自动化评测与低模重拓扑**：无头测量几何质量（面数、水密性、边界/非流形边、贴图分辨率）、Cycles Metal 四视角棚拍 + 线框渲染，以及自动减面/重拓扑 + PBR 贴图烘焙（模拟对标 Tripo P2.0 的游戏低模工作流）。

## 目录结构

```text
inputs/                 # 3 张标准测试参考图（硬表面、角色、镂空薄片）
scripts/
  setup_hunyuan.sh      # 配置 .venv-hunyuan 与 third_party/Hunyuan3D-2.1-mlx
  setup_trellis2.sh     # 配置 third_party/trellis-mac（自动复用 ~/.cache/huggingface 权重）
  run_hunyuan.py        # 运行 Hunyuan3D-2.1 MLX 并记录耗时/峰值内存
  run_trellis2.py       # 运行 TRELLIS.2 并记录耗时/峰值内存
  eval_blender.py       # Blender 5.1 几何体检 + 4 视角渲染 + 10K 低模烘焙 + QuadriFlow 测试
  make_report.py        # 汇总对比图与 results/REPORT.md
results/                # 横向对比图、summary.json、REPORT.md（纳入 git）
outputs/                # 原始 GLB 与中间产物（已 gitignore）
third_party/            # 上游代码仓库（已 gitignore）
```

## 快速复现

```bash
# 1. 安装环境
bash scripts/setup_hunyuan.sh
bash scripts/setup_trellis2.sh

# 2. 运行 Hunyuan3D-2.1 (MLX)
.venv-hunyuan/bin/python scripts/run_hunyuan.py \
  --image inputs/01_hard_surface_chest.png \
  --out-dir outputs/hunyuan/01_hard_surface_chest

# 3. 运行 TRELLIS.2（需先在 HuggingFace 同意 dinov3 与 RMBG-2.0 的 gated 协议）
python3 scripts/run_trellis2.py \
  --image inputs/01_hard_surface_chest.png \
  --out-dir outputs/trellis2/01_hard_surface_chest \
  --pipeline-type 512 --texture-size 1024

# 4. Blender 体检、渲染与 10K 低模重拓扑烘焙
blender -b --python scripts/eval_blender.py -- \
  --glb outputs/hunyuan/01_hard_surface_chest/textured.glb \
  --out-dir outputs/hunyuan/01_hard_surface_chest/eval \
  --retopo-target 10000

# 5. 生成汇总报告与横向对比图
.venv-hunyuan/bin/python scripts/make_report.py
```

详细实测结果见 [results/REPORT.md](results/REPORT.md)。
