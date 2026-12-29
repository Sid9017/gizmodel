# 从源 GLB 转移 PBR 材质

`gizmodel-pbr` 是独立的静态模型处理工具。默认建模服务和 CI 仍沿用原流程。工具从原始高模读取贴图，低模只提供几何和可选的 UV。生成 GLB 无需 Blender、模型权重或 GPU。

## 构建和测试

需要 Python 3、Rust 2021 工具链和 `patch`。测试额外需要 Pillow。以下命令从 `tools/pbr` 目录执行。

```bash
python3 -I build.py --output ./gizmodel-pbr --test
```

构建程序下载 Hullyeah v0.4.0 的固定提交 `ca18b4f8c5a0f328724ec8fa9ba53ecd50718eca`。也可用 `--archive /path/to/hullyeah-0.4.0.tar.gz` 指定 GitHub 源码包离线构建。构建程序校验核心库源文件摘要，在临时目录应用 `hullyeah.patch`，然后用 `rustc` 编译。更新上游版本时需重新核对摘要和补丁。分发包含核心库的二进制时请附带 [MIT 声明](LICENSE-Hullyeah)。

## 运行

两份 GLB 坐标系和尺寸相同时，用 `pair`。目标已有 UV 时保留它，否则调用 Hullyeah 展开。请使用没有重叠的烘焙 UV。

```bash
./gizmodel-pbr pair textured.glb low.glb baked.glb
```

若低模已由 gizmodel 的 `eval_blender.py` 居中、落地并缩放到最长边为 2，使用 `normalized-low` 只变换高模。此模式适合控制变量实验。

```bash
./gizmodel-pbr normalized-low textured.glb geometry.glb shared-uv.glb
```

从 AI 高模走独立流程时，先用 Sculta 0.6.0 减面。示例假设 `textured.glb` 就在当前目录。`--no-strict` 允许非水密网格导出，仍需查看几何警告。

```bash
printf 'model = load("textured.glb") | decimate(faces=6000)\n' | sculta eval --no-strict --allow-import-dir . --out low.glb -
```

接着用 `sculta` 以高模边界为准同时变换两份几何，焊接低模，分批展 UV 并烘焙。焊接可能移除重合面或退化面。

```bash
./gizmodel-pbr sculta textured.glb low.glb independent.glb
```

对于使用分件颜色、金属度、粗糙度和自发光常量的无贴图 Sculta 场景，用 `assembly` 合成一张图集。各零件会被合并，原始层级不保留。

```bash
./gizmodel-pbr assembly steam-tower-source.glb steam-tower-baked.glb
```

所有模式拒绝覆盖已有输出。标准输出包含实际三角面数和准备、烘焙、总耗时（秒），不含外部 Sculta 进程。

## 支持范围

- 输入面向可信的静态 GLB。使用嵌入式 PNG、`TEXCOORD_0`、未变换 UV 和 Hullyeah 默认的重复双线性采样。不支持外置图片、JPEG、KTX2、自定义采样器语义、骨骼或动画。
- Hullyeah 对每个目标纹素只投射一次。用命中三角形的重心坐标恢复源 UV。粗糙度和金属度从线性 G/B 采样并乘各自的材质系数。输出 ORM 的 R 为重新计算的 AO。即使源只有一份材质，导出也绑定 ORM。
- 自发光在采样后转换到线性空间，乘颜色和强度。使用统一的强度缩放，输出 sRGB PNG 及 `KHR_materials_emissive_strength`。目标引擎需要支持该扩展才能正确显示超过 1 的强度。
- 输出默认使用 1024×1024 图集，在模式参数前加入 `--bake-size 2048` 可生成 2K 图集、16 采样和 FastSdf。法线由高模几何生成，未转移已有的切线法线贴图。不会迁移透射、透明度或自定义着色器。
- 根据目标网格大小，按空间或完整零件分块展开 UV，兼顾运行时间和保留硬边。图集分块可能增加接缝。模型单位、原点和朝向必须匹配所选模式。
