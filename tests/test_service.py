"""Local workflow regression tests, no AI model downloads or network required."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import eval_native
import server
import run_batch


class ServiceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        sculta, pbr = eval_native.tools(self.root)
        env = patch.multiple(server, JOBS_DIR=self.root / 'jobs', RUNTIME_DIR=self.root,
                             SCULTA_BIN=sculta, PBR_BIN=pbr)
        env.start()
        self.addCleanup(env.stop)
        with patch.object(server.threading.Thread, 'start'):
            self.manager = server.JobManager()
        self.image = (ROOT / 'inputs/02_character_fox_knight.png').read_bytes()

    def simulate(self, cmd, log, env):
        out = Path(cmd[cmd.index('--out-dir') + 1])
        out.mkdir(exist_ok=True)
        if 'eval_native.py' in cmd[1]:
            self.assertTrue(Path(cmd[cmd.index('--glb') + 1]).is_file())
            (out / 'eval_metrics.json').write_text(json.dumps({
                'backend': 'sculta+hullyeah', 'raw': {'triangulated_faces': 40000},
                'retopo_decimate': {'triangulated_faces': 5998, 'bake_size': 2048}
                if '--skip-retopo' not in cmd else {},
            }))
        else:
            filename = 'shape.glb' if 'run_triposg' in cmd[1] else 'textured.glb'
            (out / filename).write_bytes(b'test fixture')

    def job(self, **params):
        job = self.manager.submit(self.image, params)
        with patch.object(self.manager, '_run_step', side_effect=self.simulate) as run:
            self.manager._execute_job(job)
        return self.manager.get_job(job['id']), [c.args[0] for c in run.call_args_list]

    def test_two_colored_pipelines(self):
        for executable in eval_native.tools(self.root):
            executable.parent.mkdir(exist_ok=True)
            executable.touch(mode=0o755)
        for pipeline in ('triposg+hy2.1', 'hunyuan2.1'):
            with self.subTest(pipeline=pipeline):
                job, commands = self.job(pipeline=pipeline, bake_size=2048, retopo_target=6000)
                self.assertEqual(job['status'], 'succeeded', job['error'])
                self.assertEqual(job['eval_summary']['backend'], eval_native.BACKEND)
                self.assertEqual(commands[-1][-4:], ['--retopo-target','6000','--bake-size','2048'])
                self.assertEqual(Path(commands[-1][1]).name, 'eval_native.py')
                self.assertIn('showcase.html', job['artifacts'])

    def test_missing_tools_fail_before_loading_weights(self):
        job, commands = self.job()
        self.assertEqual(commands, [])
        self.assertEqual(job['status'], 'failed')
        self.assertIn('sculta', job['error'])

    def test_shape_only_and_skip(self):
        job, commands = self.job(pipeline='triposg-shape')
        self.assertEqual(job['status'], 'succeeded')
        self.assertIn('--skip-retopo', commands[-1])
        self.assertIn('shape.glb', job['artifacts'])
        job, commands = self.job(skip_eval=True)
        self.assertEqual(job['status'], 'succeeded')
        self.assertEqual(len(commands), 2)
        self.assertIsNone(job['eval_summary'])

    def test_invalid_budget_or_size_never_queued(self):
        for opts in [{'retopo_target': -1}, {'bake_size': 4096}]:
            with self.assertRaises(ValueError):
                self.manager.submit(self.image, opts)
        self.assertFalse(self.manager.list_jobs())

    def test_batch_cache_uses_requested_model(self):
        out = self.root / 'batch'
        asset = out / 'assets/fox'
        (asset / 'eval').mkdir(parents=True)
        (asset / 'textured.glb').write_bytes(b'high')
        for n in (10000, 6000):
            (asset / 'eval' / f'retopo_decimate_{n}.glb').write_bytes(str(n).encode())
        (asset / 'job.json').write_text(json.dumps({
            'id': 'fixture', 'status':'succeeded', 'pipeline':'triposg+hy2.1',
            'retopo_target':6000, 'seed':42, 'bake_size':1024,
            'eval_summary':{'backend':'sculta+hullyeah'},
        }))
        manifest = self.root / 'batch.json'
        manifest.write_text(json.dumps({'assets':[{'name':'fox','image':'fox.png','retopo_target':6000}]}))
        with patch.object(sys,'argv',['run_batch','--manifest',str(manifest),'--out-dir',str(out),'--skip-existing']), \
                patch.object(run_batch.subprocess,'run',side_effect=AssertionError('unexpected submission')):
            run_batch.main()
        self.assertEqual((out/'glb_lowpoly/fox.glb').read_bytes(), b'6000')
