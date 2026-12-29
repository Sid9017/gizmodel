# gizmodel

[English](README.md) · **简体中文**

在 Apple Silicon Mac 上把参考图、现有 GLB 或 Sculta 脚本变成适合游戏的静态低模。默认后处理由 **Sculta 0.6.0** 和带本地 PBR 补丁的 **Hullyeah 0.4.0** 完成，无需安装 Blender。

[中文官网](https://sid9017.github.io/gizmodel/zh.html) · [离线页面](docs/zh.html) · [PBR 工具](tools/pbr/README.md) · [使用许可](THIRD_PARTY.md) · [贡献指南](CONTRIBUTING.md)

| 从哪里开始 | 本机流程 | 产物 |
| --- | --- | --- |
| [Sculta 示例](examples/beacon.sculta) | 脚本建模 → 合并分件与材质 | 分件原件、静态 GLB |
| 已有带贴图的 GLB | 减面 → 分块展 UV → 烘焙 → 检查 | 低模、质检图、JSON |
| 参考图片 | TripoSG 或混元生成几何 → 混元绘制材质 → 默认后处理 | 高低模、评测和展厅 |

仓库提供本地工作流、示例源文件和实验记录。模型权重、生成的 GLB 和任务日志保存在用户机器上。文档站是纯静态页面，无需连接建模服务。

## 本地运行要求

当前安装器仅支持运行 macOS 的 Apple Silicon Mac（arm64）。Sculta 和 Hullyeah 使用 CPU，图片建模通过 MPS 或 MLX 使用 Metal。无需独立显卡、CUDA 或 Blender。

下表是配置建议。实测机器为 M2 Ultra，配备 64 GB 统一内存。各流程的最低内存需求尚未验证。

| 使用场景 | 统一内存 | 可用磁盘空间 |
| --- | --- | --- |
| 已有 GLB 后处理 | 8–16 GB | 5 GB |
| 图片生成带贴图模型 | 32 GB+ | 40 GB+ |
| Sculta 脚本建模 | 8 GB | 3 GB |

在 56 个任务中，材质生成阶段的 MLX 内存分配峰值约为 15.3 GiB。16 GB 机型留给系统和其他应用的空间很少。内存有限时，建议先试信号灯示例或处理已有 GLB，两者均无需下载 AI 权重。

测试机上，完整安装的 Python 环境、工具、源码和缓存权重共占约 23.4 GiB。请为开发工具、下载缓存和生成的资产另留空间。长期批量建模建议预留 100 GB。

## 快速开始

先安装 Xcode 命令行工具、[uv](https://docs.astral.sh/uv/) 和[稳定版 Rust](https://rustup.rs/)。安装脚本会通过 uv 配置 Python 3.12。请从仓库根目录运行以下命令，首次安装需要联网。

### 用一个信号灯验证安装

无需 AI 权重。安装器使用 Python 3.12 环境，校验 Sculta 二进制、Hullyeah 源码并执行核心与补图测试。

```bash
bash scripts/setup_postprocess.sh
```

```bash
bash scripts/build_scene.sh examples/beacon.sculta outputs/beacon
```

打开 `outputs/beacon/source.glb` 和 `outputs/beacon/baked.glb` 比较分件版和材质合并版。重新运行时使用不同的输出目录。`scripts/build_scene.sh` 只接受可信的本地脚本。

### 处理已有高模

先按上面的步骤安装后处理工具，再把带贴图的静态模型放在仓库根目录，命名为 `textured.glb`。模型需使用内嵌 PNG 和 `TEXCOORD_0`。处理已有高模无需启动服务。

```bash
~/.local/gizmodel-runtime/venv-hunyuan/bin/python scripts/eval_native.py --glb textured.glb --out-dir outputs/demo --retopo-target 6000 --bake-size 1024
```

`outputs/demo/retopo_decimate_6000.glb` 是合并后的静态低模。文件名记录预算，实际面数见 `eval_metrics.json`。脚本保留高模作为材质来源，Sculta 仅产生目标几何。CPU 预览用于快速检查颜色和轮廓，最终材质以支持 glTF PBR 的查看器为准。

### 从图片生成

先核对 [模型权重与素材的授权](THIRD_PARTY.md)。完整安装会在用户目录中安装模型代码、Python 环境、原生工具和 macOS LaunchAgent，并启动仅供本机访问的单槽队列。已有本机任务时请等任务完成再升级。

```bash
bash scripts/install_service.sh
```

打开 [本机队列](http://127.0.0.1:18765)，或通过 Python 标准库客户端提交任务。首次生成可能需要下载权重，并按上游要求完成授权。

```bash
python3 scripts/submit_job.py --image inputs/02_character_fox_knight.png --name fox --retopo-target 6000 --out-dir outputs/fox
```

| 参数 | 作用 |
| --- | --- |
| `--pipeline triposg+hy2.1` | 默认，MPS 几何与 MLX 材质 |
| `--pipeline hunyuan2.1` | 纯 MLX 路线 |
| `--pipeline triposg-shape` | 白模与 CPU 预览，跳过减面烘焙 |
| `--skip-eval` | 只生成原始模型，跳过所有后处理 |
| `--retopo-target` | 三角面预算，默认 10000，接受 1 至 100000。极低预算可能导致几何失败 |
| `--bake-size` | 图集边长，默认 1024，可选 2048 |

### 批量运行

```bash
python3 scripts/run_batch.py --manifest batches/sample.yaml --out-dir outputs/batch --strict
```

也可将 `--manifest batches/sample.yaml` 换为 `--input-dir inputs`。为新一批任务选择新目录。`--skip-existing` 适合输入图片和清单未变的断点续跑，它不会校验图片内容。`--strict` 让任意一项失败时返回非零状态。

- `glb_lowpoly/` 收集低模，`glb_40k/` 收集高模或白模。
- `assets/` 按名称保存任务记录、评测图、日志和模型。
- `batch_report.json` 和 `batch_summary.md` 记录每件资产的结果。
- `batch_showcase.html` 是交互式查看器，Three.js 依赖通过 CDN 加载。离线时可以直接查看 PNG 和 GLB。

## 结果与限制

对 21 个带贴图的 AI 高模，在相同机位和灯光下比较输出与原高模的正面渲染。RGB 平均绝对差取逐件中位数，越低越接近。独立流程的后处理时间中位数为 409.4 ms，含减面、展 UV、1K 烘焙和导出，不含图片生成高模、编译与渲染。

| 流程 | 颜色误差 | 低模与 UV |
| --- | ---: | --- |
| Blender 5.1 基准 | 4.92 | Blender |
| Hullyeah 上游版 | 37.86 | 与基准共用 |
| Hullyeah 本地补丁 | 5.41 | 与基准共用 |
| Sculta + Hullyeah 本地补丁 | 5.60 | 独立生成 |

- 下载完整仓库后，可在本地打开[交互页面](docs/zh.html)或查看[实测数据](docs/measurements.js)。早期三种参考图的生成对比见[历史报告](results/REPORT.md)和[复现方法](experiments/blender/README.md)。
- 仅处理可信的静态几何。网格合并会丢失部件层级。暂不支持骨骼、动画、多套 UV、外部纹理、JPEG 或 KTX2。目标引擎需支持 `KHR_materials_emissive_strength` 才能还原高亮发光。
- 原始 AI 网格可能不水密，Sculta 使用非严格模式并保留诊断。请查阅 `sculta.log` 和 `eval_metrics.json`。没有执行 QuadriFlow。烘焙版法线取自几何，未转移源法线图。评测数据不代表实际游戏帧率。

## 本机维护

默认运行目录为 `~/.local/gizmodel-runtime/`。可在安装和运行前设置 `GIZMODEL_RUNTIME_DIR` 改变位置，命令中的 Python 路径也需对应调整。`SCULTA_ARCHIVE` 和 `HULLYEAH_ARCHIVE` 接受官方固定版本的本地 tar.gz 包。首次创建 Python 环境仍需安装依赖。

- `GET /api/health` 显示运行环境、工具状态和队列。`GET /api/jobs` 列出最近任务。
- `POST /api/jobs` 接受 JSON 或表单。`GET /api/jobs/<id>` 返回进度和产物链接。用 `GIZMODEL_URL` 指定本地客户端地址。
- 服务允许读取本机文件和获取 URL，只应在可信的本机环境使用。不要将端口或运行目录暴露到公网。静态说明站只需发布 `docs/`。
- 安装器会注册登录时启动的 LaunchAgent。等队列清空后，可用以下命令停止服务。历史模型仍保存在运行目录。

```bash
launchctl bootout "gui/$(id -u)/dev.gizmodel.service"
```

## 贡献与许可

欢迎提交可复现的测试、贴图处理改进和平台适配。请阅读 [贡献指南](CONTRIBUTING.md)。自有代码使用 [MIT](LICENSE)。第三方程序、模型权重和展示素材分别适用其授权条件，详见 [第三方声明](THIRD_PARTY.md)。
