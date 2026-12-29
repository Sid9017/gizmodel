# gizmodel

**English** · [简体中文](README.zh-CN.md)

gizmodel turns reference images, existing GLB files, and Sculta scripts into low-poly static game assets on Apple Silicon Macs. The default pipeline uses **Sculta 0.6.0** and **Hullyeah 0.4.0** with a local PBR patch. No Blender installation is required.

[Project website](https://sid9017.github.io/gizmodel/) · [Offline site](docs/index.html) · [PBR tool](tools/pbr/README.md) · [Third-party licenses](THIRD_PARTY.md) · [Contributing](CONTRIBUTING.md)

| Input | Local workflow | Output |
| --- | --- | --- |
| [Sculta example](examples/beacon.sculta) | Build the parts from a script, then merge their geometry and materials | Original assembly and a baked static GLB |
| Textured GLB | Simplify the mesh, unwrap UVs in batches, bake textures, and inspect the result | Low-poly GLB, preview images, and JSON metrics |
| Reference image | Generate geometry with TripoSG or Hunyuan3D, paint it with Hunyuan3D, then run the default pipeline | High- and low-poly models, metrics, and an interactive viewer |

This repository contains local workflows, example source files, and benchmark results. Model weights, generated GLBs, and job logs stay on your machine. The documentation site is static and works independently of the local modeling service.

## System requirements

The installer requires an Apple Silicon Mac running macOS (arm64). Sculta and Hullyeah run on the CPU. Image generation uses Metal through MPS or MLX. No discrete GPU, CUDA, or Blender installation is required.

These are planning estimates. We tested on an M2 Ultra with 64 GB of unified memory. The minimum memory for each workflow is still unverified.

| Workflow | Unified memory | Free disk space |
| --- | --- | --- |
| Process a textured GLB | 8–16 GB | 5 GB |
| Generate a textured model from an image | 32 GB+ | 40 GB+ |
| Build from a Sculta script | 8 GB | 3 GB |

MLX peak allocation during texture generation was about 15.3 GiB across 56 jobs. A 16 GB Mac has little headroom for macOS and other apps. On a smaller machine, try the beacon example or an existing GLB first. Neither requires AI weights.

The full setup used about 23.4 GiB for Python environments, tools, source code, and cached weights on the test Mac. Allow extra space for developer tools, download caches, and generated assets. For large batches, consider reserving 100 GB.

## Quick start

Install the Xcode Command Line Tools, [uv](https://docs.astral.sh/uv/), and [stable Rust](https://rustup.rs/). The installer uses uv to set up Python 3.12. Run the commands below from the repository root. The first installation requires internet access.

### Check the installation with a signal beacon

This example needs no AI model weights. The installer sets up Python 3.12, verifies the Sculta binary and Hullyeah source, and runs the core and PBR regression tests.

```bash
bash scripts/setup_postprocess.sh
```

```bash
bash scripts/build_scene.sh examples/beacon.sculta outputs/beacon
```

Open `outputs/beacon/source.glb` to inspect the individual parts and `outputs/beacon/baked.glb` to see the merged result. Choose a new output directory for each run. Only run `scripts/build_scene.sh` with trusted local scripts.

### Process an existing high-poly model

Run the post-processing installer above, then save your textured static model as `textured.glb` in the repository root. Use embedded PNG textures and `TEXCOORD_0`. This workflow runs without starting the local service.

```bash
~/.local/gizmodel-runtime/venv-hunyuan/bin/python scripts/eval_native.py --glb textured.glb --out-dir outputs/demo --retopo-target 6000 --bake-size 1024
```

The merged low-poly asset is `outputs/demo/retopo_decimate_6000.glb`. The filename reflects the requested triangle budget. Check `eval_metrics.json` for the actual count.

Sculta produces the target geometry. The baker samples materials from the original high-poly mesh. Use the CPU previews to check color and silhouette, then inspect the final materials in a viewer that supports glTF PBR.

### Generate a model from an image

Review the [licenses for model weights and input assets](THIRD_PARTY.md) first. The full installer sets up the model code, Python environments, native tools, and a macOS LaunchAgent in your home directory. It starts a local queue that processes one job at a time. Let pending jobs finish before upgrading.

```bash
bash scripts/install_service.sh
```

Open the [local queue](http://127.0.0.1:18765) or submit a job with the Python standard-library client. The first run may need to download weights. Some upstream models require authorization.

```bash
python3 scripts/submit_job.py --image inputs/02_character_fox_knight.png --name fox --retopo-target 6000 --out-dir outputs/fox
```

| Option | Behavior |
| --- | --- |
| `--pipeline triposg+hy2.1` | Default. Generate geometry with TripoSG on MPS and paint materials with Hunyuan3D on MLX. |
| `--pipeline hunyuan2.1` | Run both stages on MLX. |
| `--pipeline triposg-shape` | Produce an untextured mesh and CPU previews. Skip mesh reduction and baking. |
| `--skip-eval` | Return the original model and skip all post-processing. |
| `--retopo-target` | Triangle budget. Defaults to 10,000 and accepts 1 to 100,000. Very low budgets can cause mesh processing to fail. |
| `--bake-size` | Texture atlas side length in pixels. Defaults to 1024. Use 2048 for 2K textures. |

### Run a batch

```bash
python3 scripts/run_batch.py --manifest batches/sample.yaml --out-dir outputs/batch --strict
```

To process a folder, replace `--manifest batches/sample.yaml` with `--input-dir inputs`. Use a fresh output directory for each new batch. Use `--skip-existing` to resume a batch when the manifest and input images are unchanged. It does not check image contents. With `--strict`, any failed asset produces a nonzero exit status.

- `glb_lowpoly/` contains the reduced meshes. `glb_40k/` contains the original high-poly or untextured meshes.
- `assets/` groups job records, previews, logs, and models by asset name.
- `batch_report.json` and `batch_summary.md` record the result for each asset.
- `batch_showcase.html` is an interactive viewer that loads Three.js from a CDN. You can open the PNGs and GLBs directly offline.

## Results and limitations

We compared front views of 21 textured AI models against their high-poly originals under identical cameras and lighting. Each score is the median of the per-model mean absolute RGB errors. Lower values indicate a closer match.

The independent pipeline took **409.4 ms** at the median for mesh reduction, UV unwrapping, 1K baking, and export. This excludes generation of the high-poly model from an image, compilation, and evaluation renders.

| Pipeline | Color error | Low-poly mesh and UVs |
| --- | ---: | --- |
| Blender 5.1 baseline | 4.92 | Blender |
| Stock Hullyeah | 37.86 | Shared with the baseline |
| Patched Hullyeah | 5.41 | Shared with the baseline |
| Sculta + patched Hullyeah | 5.60 | Generated independently |

- Download the repository and open the [interactive gallery](docs/index.html) locally, or inspect the [benchmark data](docs/measurements.js). For the earlier three-image generation study, see the [historical report](results/REPORT.md) and [reproduction instructions](experiments/blender/README.md).
- Use trusted static geometry only. Merging meshes removes the part hierarchy. The pipeline does not support rigging, animation, multiple UV sets, external textures, JPEG textures, or KTX2. The target engine must support `KHR_materials_emissive_strength` to reproduce emission strengths above one.
- AI-generated meshes may have open boundaries. Sculta runs in non-strict mode and records diagnostics in `sculta.log` and `eval_metrics.json`. The default pipeline skips QuadriFlow. It bakes normals from geometry and does not transfer the source normal map. These benchmarks do not measure runtime frame rates.

## Manage the local service

The default runtime directory is `~/.local/gizmodel-runtime/`. To use another location, set `GIZMODEL_RUNTIME_DIR` before installation and execution, then adjust the Python path in the commands above. `SCULTA_ARCHIVE` and `HULLYEAH_ARCHIVE` accept local `.tar.gz` files for the pinned upstream releases. The initial Python environment still needs its dependencies installed.

- `GET /api/health` reports runtime, tool, and queue status. `GET /api/jobs` lists recent jobs.
- `POST /api/jobs` accepts JSON or form data. `GET /api/jobs/<id>` returns progress and artifact links. Set `GIZMODEL_URL` to point the client at your local service.
- The service can read local files and fetch URLs. Run it only in a trusted local environment. Keep the service port and runtime directory off the public internet. Only the `docs/` directory is needed to publish the static site.
- The installer registers a LaunchAgent that starts at login. Wait for the queue to empty, then run the following command to stop the service. Existing models stay in the runtime directory.

```bash
launchctl bootout "gui/$(id -u)/dev.gizmodel.service"
```

## Contributing and licensing

We welcome reproducible tests, texture-processing improvements, and support for additional platforms. See the [contributing guide](CONTRIBUTING.md). Original gizmodel code is available under the [MIT License](LICENSE). Third-party tools, model weights, and gallery assets have separate terms. See the [third-party notices](THIRD_PARTY.md).
