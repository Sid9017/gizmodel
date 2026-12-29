# 参与 gizmodel

欢迎改进烘焙、平台支持、复现文档和评测。请使用最小可复现样本，说明操作系统、芯片、工具版本、命令和预期结果。只使用可以公开展示的素材，提交前去除本机路径和日志中的凭证。

## 本地检查

从仓库根目录运行。安装器会编译带补丁的核心库并运行上游与 PBR 回归测试。

```bash
bash scripts/setup_postprocess.sh
```

```bash
~/.local/gizmodel-runtime/venv-hunyuan/bin/python -m unittest discover -s tests
```

```bash
bash scripts/build_scene.sh examples/beacon.sculta outputs/check
```

更新补丁时，请固定上游版本、核对源码摘要与许可。比较烘焙质量时保持源高模、目标几何、UV、灯光和相机一致。比较独立流程时，单列实际三角面数、处理时间及其覆盖的步骤。

## 文档站

英文首页 `docs/index.html` 和中文页 `docs/zh.html` 可直接打开。请同时更新中英文内容和动态界面文案，检查两个语言版本中的运行命令一致。`docs/measurements.js` 只记录实验标签、几何和质量指标，渲染图位于 `docs/assets/`。本地调试时只提供 `docs/` 目录，避免暴露工作目录。

```bash
python3 -m http.server 8080 --bind 127.0.0.1 --directory docs
```

页面只用静态文件，可将 `docs/` 内容作为网站根目录发布，不需要构建或云端 GPU。若仓库已公开且启用了 GitHub Pages，可在 Settings → Pages 选择从分支发布，目录选择 `/docs`。发布前核对模型和展示素材授权，并确认没有私人机器注册为公开仓库的自托管执行器。

请勿提交权重、生成的 GLB、任务目录、下载缓存和二进制文件。新增自动检查应使用小型测试夹具，在本机执行模型生产流程。
