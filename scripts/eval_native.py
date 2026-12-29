#!/usr/bin/env python3
"""Sculta decimation, Hullyeah PBR transfer and headless quality previews."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from time import perf_counter

BACKEND = 'sculta+hullyeah'


def tools(runtime: Path) -> tuple[Path, Path]:
    return runtime / 'bin' / 'sculta', runtime / 'bin' / 'gizmodel-pbr'


def validate(target: int, size: int) -> None:
    if not 1 <= target <= 100000:
        raise ValueError('retopo_target must be between 1 and 100000')
    if not 64 <= size <= 2048:
        raise ValueError('bake_size must be between 64 and 2048')


def _run(command, **kwargs):
    try:
        return subprocess.run(command, text=True, stdout=subprocess.PIPE, check=True,
                              timeout=180, **kwargs).stdout
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f'{command[0]} failed ({exc.returncode}): {exc.stdout[-1000:]}') from exc


def bake(glb: Path, out: Path, target: int, size: int, runtime: Path) -> tuple[Path, dict]:
    validate(target, size)
    sculta, pbr = tools(runtime)
    start = perf_counter()
    # Keep intermediate files private and the DSL independent of user paths.
    with tempfile.TemporaryDirectory(dir=out) as temp:
        work = Path(temp)
        shutil.copyfile(glb, work / 'source.glb')
        log = _run([sculta, 'eval', '--no-strict', '--allow-import-dir', work,
                    '--out', 'low.glb', '-'], cwd=work, stderr=subprocess.STDOUT,
                   input=f'model = load("source.glb") | decimate(faces={target})\n')
        # Generated scans are often non-manifold. Keep the diagnostics and
        # require a real mesh, even when Sculta returned success in non-strict mode.
        (out / 'sculta.log').write_text(log, encoding='utf-8')
        if not (work / 'low.glb').is_file():
            raise RuntimeError(f'Sculta did not export a mesh: {log[-500:]}')
        reduced = perf_counter()
        stats = json.loads(_run([pbr, '--bake-size', str(size), 'sculta', 'source.glb',
                                 'low.glb', 'baked.glb'], cwd=work))
        if not 0 < stats['triangles'] <= target:
            raise RuntimeError(f"Sculta missed triangle budget: {stats['triangles']} > {target}")
        result = out / f'retopo_decimate_{target}.glb'
        (work / 'baked.glb').replace(result)
    return result, {'target_tris': target, 'bake_size': size,
                    'sculta_s': round(reduced - start, 4), 'hullyeah': stats,
                    'retopo_bake_s': round(perf_counter() - start, 4)}


def evaluate(glb, out, target, size, runtime, skip_retopo=False, render_size=640):
    from mesh_preview import inspect_glb

    out.mkdir(parents=True, exist_ok=True)
    report = {'glb': str(glb), 'backend': BACKEND, 'renderer': 'cpu',
              'retopo_quadriflow': {'status': 'not_applicable'}}
    if not skip_retopo:
        low, stats = bake(glb, out, target, size, runtime)
        info = inspect_glb(low, out, 'retopo', render_size)
        maps = {t['name']: (t['width'], t['height']) for t in info['textures']}
        required = ('baseColorTexture', 'metallicRoughnessTexture', 'normalTexture')
        if not info['has_uv'] or any(maps.get(k) != (size, size) for k in required):
            raise RuntimeError(f'Incomplete baked PBR textures: {maps}')
        report['retopo_decimate'] = dict(info, **stats, glb=str(low))
    report['raw'] = inspect_glb(glb, out, 'raw', render_size)
    (out / 'eval_metrics.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--glb', type=Path, required=True)
    parser.add_argument('--out-dir', type=Path, required=True)
    parser.add_argument('--retopo-target', type=int, default=10000)
    parser.add_argument('--bake-size', type=int, default=1024)
    parser.add_argument('--skip-retopo', action='store_true')
    parser.add_argument('--runtime-dir', type=Path, default=os.environ.get(
        'GIZMODEL_RUNTIME_DIR', Path.home() / '.local/gizmodel-runtime'))
    args = parser.parse_args()
    report = evaluate(args.glb.resolve(), args.out_dir.resolve(), args.retopo_target,
                      args.bake_size, args.runtime_dir.resolve(), args.skip_retopo)
    print(f"{BACKEND} completed: {report['raw']['triangulated_faces']} input triangles")


if __name__ == '__main__':
    main()
