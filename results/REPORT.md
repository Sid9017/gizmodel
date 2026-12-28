# Local 3D Generation Benchmark Report (Apple M2 Ultra, 64 GB)

测试环境：Apple M2 Ultra (60-core GPU, Metal 4) / 64 GB Unified Memory / Blender 5.1.0 (Cycles Metal)。

## 1. 量化汇总表

| Case | Model | 总耗时 (s) | 峰值内存 (MLX / RSS) | 原始面数 (Tris) | 几何水密 | 边界/非流形边 | 贴图分辨率 | GLB 大小 | 10K 低模烘焙 | 10K 低模大小 | QuadriFlow 纯四边面 |
| :--- | :--- | ---: | :---: | ---: | :---: | :---: | :--- | ---: | ---: | ---: | :--- |
| `01_hard_surface_chest` | Hunyuan3D-2.1 (MLX) | 309.8s | 15.3 GB / 12.6 GB | 40,000 | 否 | 34 / 30 | 2048x2048, 2048x2048 | 11.0 MB | 9,996 tris / 2.43s | 3.2 MB | OK (4,867 quads, 3.49s) |
| `01_hard_surface_chest` | TripoSG 1.5B (MPS) + HY2.1-Paint (MLX) | 326.2s | 15.3 GB / 13.3 GB | 40,000 | 否 | 101 / 55 | 2048x2048, 2048x2048 | 11.0 MB | 9,992 tris / 2.42s | 3.2 MB | SKIP (non-manifold, 0.37s) |
| `02_character_fox_knight` | Hunyuan3D-2.1 (MLX) | 309.6s | 15.3 GB / 12.5 GB | 40,000 | 否 | 44 / 21 | 2048x2048, 2048x2048 | 8.3 MB | 9,997 tris / 2.34s | 2.7 MB | SKIP (non-manifold, 0.33s) |
| `02_character_fox_knight` | TripoSG 1.5B (MPS) + HY2.1-Paint (MLX) | 243.7s | 15.3 GB / 12.6 GB | 40,000 | 否 | 44 / 25 | 2048x2048, 2048x2048 | 8.0 MB | 9,998 tris / 2.28s | 2.7 MB | SKIP (non-manifold, 0.31s) |
| `03_hollow_filigree_lantern` | Hunyuan3D-2.1 (MLX) | 313.4s | 15.3 GB / 12.3 GB | 40,000 | 否 | 37 / 68 | 2048x2048, 2048x2048 | 11.0 MB | 9,999 tris / 2.39s | 2.9 MB | SKIP (non-manifold, 0.36s) |
| `03_hollow_filigree_lantern` | TripoSG 1.5B (MPS) + HY2.1-Paint (MLX) | 253.0s | 15.3 GB / 12.6 GB | 40,000 | 否 | 132 / 228 | 2048x2048, 2048x2048 | 10.7 MB | 9,992 tris / 2.37s | 2.6 MB | SKIP (non-manifold, 0.37s) |

## 2. 多视角渲染与线框对比图

### 硬表面道具：蒸汽朋克宝箱 (`01_hard_surface_chest`)

![01_hard_surface_chest](./compare_01_hard_surface_chest.png)

### 风格化角色：A-Pose 狐狸骑士 (`02_character_fox_knight`)

![02_character_fox_knight](./compare_02_character_fox_knight.png)

### 薄片/镂空拓扑：雕花鸟笼提灯 (`03_hollow_filigree_lantern`)

![03_hollow_filigree_lantern](./compare_03_hollow_filigree_lantern.png)

