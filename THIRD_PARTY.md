# 代码、模型和素材许可

[MIT](LICENSE) 适用于 gizmodel 自有代码。它不重新授权外部项目、模型权重、用户输入、示例图片或渲染结果。发布前请按用途核对具体版本和资产来源。

| 组件 | 用途与授权 |
| --- | --- |
| [Sculta 0.6.0](https://github.com/wrong-nebula/sculta/tree/v0.6.0) | MIT。安装器下载 macOS arm64 二进制并校验摘要。[许可副本](tools/pbr/LICENSE-Sculta) |
| [Hullyeah 0.4.0](https://github.com/wrong-nebula/hullyeah/tree/v0.4.0) | 可选 MIT 或 Apache-2.0。本项目以 MIT 集成核心库。分发包含其代码的工具时附带[声明](tools/pbr/LICENSE-Hullyeah)和项目许可。 |
| [TripoSG](https://github.com/VAST-AI-Research/TripoSG) | 代码为 MIT。请另查[权重说明](https://huggingface.co/VAST-AI/TripoSG)。 |
| [RMBG-1.4](https://huggingface.co/briaai/RMBG-1.4) | TripoSG 的背景移除模型，非商业授权涉及使用限制，商业用途请向上游确认授权。 |
| [Hunyuan3D-2.1](https://github.com/Tencent-Hunyuan/Hunyuan3D-2.1/blob/main/LICENSE) 和 [MLX 移植](https://github.com/dgrauet/Hunyuan3D-2.1-mlx/blob/main/LICENSE) | 腾讯混元 3D 2.1 社区许可，含地域限制。协议不适用于欧盟、英国和韩国。 |
| [Three.js](https://github.com/mrdoob/three.js/blob/dev/LICENSE) | MIT。单件与批量交互式展厅通过 CDN 加载。静态说明站不使用 Three.js。 |
| [Blender](https://www.blender.org/about/license/) | 历史对照工具，发行版为 GPL-3.0-or-later。默认建模和烘焙不使用 Blender。历史脚本需要在相应 Blender 环境中执行。 |

安装脚本会按需获取第三方 Python 包和模型代码。请核对使用环境的完整依赖清单，尤其是在打包分发运行环境时。工具的许可、素材权利、权重许可和输出使用条件需要分别判断。生成服务仅用于本机，公开文档无需安装或运行这些工具。
