import importlib.util
import io
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('swarm_plugin', ROOT / '__init__.py')
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


class SwarmTests(unittest.TestCase):
    def test_real_swarm_and_both_entrypoints(self):
        from argparse import ArgumentParser
        parser = ArgumentParser()
        plugin.setup_cli(parser)
        output = io.StringIO()
        with redirect_stdout(output):
            plugin.run_cli(parser.parse_args(['swarm-demo']))
        text = output.getvalue()
        self.assertIn('LOCAL SWARM DEMONSTRATION', text)
        self.assertRegex(text, r'Worker alpha commit: [0-9a-f]{40}')
        self.assertRegex(text, r'Worker beta commit: [0-9a-f]{40}')
        self.assertRegex(text, r'Combined commit: [0-9a-f]{40}')
        self.assertIn('PASS: independent combined-tree check', text)
        result = subprocess.run([sys.executable, '-I', str(ROOT / '__init__.py'), 'swarm-demo'],
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('PASS: independent combined-tree check', result.stdout)

    def test_workers_overlap_and_use_scrubbed_environments(self):
        import threading
        import os
        barrier = threading.Barrier(2, timeout=10)
        real = plugin.subprocess.run
        seen = []
        def observe(args, **kwargs):
            self.assertNotIn('SECRET_FOR_TEST', kwargs['env'])
            self.assertNotIn('GIT_CONFIG_KEY_0', kwargs['env'])
            if any(str(x).endswith('swarm_worker.py') for x in args):
                seen.append(kwargs['cwd'])
                barrier.wait()
            return real(args, **kwargs)
        with patch.dict(os.environ, {'SECRET_FOR_TEST': 'secret', 'GIT_CONFIG_KEY_0': 'bad'}), \
             patch.object(plugin.subprocess, 'run', side_effect=observe), redirect_stdout(io.StringIO()):
            plugin.swarm_demo()
        self.assertEqual(len(set(seen)), 2)

    def test_combination_conflict_never_reports_success(self):
        real = plugin.subprocess.run
        def conflict(args, **kwargs):
            if 'cherry-pick' in args:
                raise subprocess.CalledProcessError(1, args)
            return real(args, **kwargs)
        output = io.StringIO()
        with patch.object(plugin.subprocess, 'run', side_effect=conflict), redirect_stdout(output):
            with self.assertRaises(RuntimeError):
                plugin.swarm_demo()
        self.assertNotIn('PASS', output.getvalue())

    def test_fixed_workers_commit_code_files(self):
        real = plugin.subprocess.run
        added = []
        def observe(args, **kwargs):
            if 'add' in args and '--' in args:
                added.append(args[-1])
            return real(args, **kwargs)
        with patch.object(plugin.subprocess, 'run', side_effect=observe), redirect_stdout(io.StringIO()):
            plugin.swarm_demo()
        self.assertCountEqual(added, ['alpha.py', 'beta.py'])

    def test_worker_failure_never_reports_success(self):
        real = plugin.subprocess.run
        def fail_worker(args, **kwargs):
            if any(str(x).endswith('swarm_worker.py') for x in args):
                raise subprocess.CalledProcessError(1, args)
            return real(args, **kwargs)
        output = io.StringIO()
        with patch.object(plugin.subprocess, 'run', side_effect=fail_worker), redirect_stdout(output):
            with self.assertRaises(RuntimeError):
                plugin.swarm_demo()
        self.assertNotIn('PASS', output.getvalue())

    def test_checker_rejects_real_wrong_worker_content(self):
        real = plugin.subprocess.run
        def corrupt(args, **kwargs):
            result = real(args, **kwargs)
            if any(str(x).endswith('swarm_worker.py') for x in args) and args[-1] == 'alpha':
                (kwargs['cwd'] / 'alpha.py').write_text('wrong\n')
            return result
        output = io.StringIO()
        with patch.object(plugin.subprocess, 'run', side_effect=corrupt), redirect_stdout(output):
            with self.assertRaises(RuntimeError):
                plugin.swarm_demo()
        self.assertNotIn('PASS', output.getvalue())

    def test_checker_failure_never_reports_success(self):
        real = plugin.subprocess.run
        def fail_checker(args, **kwargs):
            if any(str(x).endswith('swarm_check.py') for x in args):
                raise subprocess.CalledProcessError(1, args)
            return real(args, **kwargs)
        output = io.StringIO()
        with patch.object(plugin.subprocess, 'run', side_effect=fail_checker), redirect_stdout(output):
            with self.assertRaises(RuntimeError):
                plugin.swarm_demo()
        self.assertNotIn('PASS', output.getvalue())
