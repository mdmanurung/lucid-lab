"""The bundled Mycelium's real helpers in disposable projects; MYCELIUM_UPSTREAM names another copy.

These checks exercise file interfaces, not native host dispatch or model behavior.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = Path(os.environ.get('MYCELIUM_UPSTREAM') or ROOT)
PACK = ROOT / 'plans/sc-conventions-revised/network/conventions/single-cell-analysis'


class MyceliumInterfaces(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)
        (self.project / '.living').mkdir()

    def run_script(self, script, *args):
        result = subprocess.run([sys.executable, str(script)] + [str(a) for a in args],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    @unittest.skipUnless(PACK.is_dir(), 'local-only: the reviewed convention pack under plans/ is gitignored, so CI and a fresh clone skip this')
    def test_install_revised_pack_and_dependency(self):
        guidance = self.project / 'MYCELIUM.md'
        guidance.write_text('# Project\n\n### Domain (opt-in)\nNo domain conventions installed yet.\n')
        for name, network in [('bioinformatics', UPSTREAM / 'network/conventions'),
                              ('single-cell-analysis', PACK.parent)]:
            with self.subTest(pack=name):
                self.run_script(UPSTREAM / 'skills/core/scripts/install_convention.py',
                                '--name', name, '--network-dir', network, '--target-dir', self.project)
                source = network / name
                dest = self.project / '.living/conventions' / name
                files = {p.relative_to(source): p.read_bytes() for p in source.rglob('*') if p.is_file()}
                self.assertEqual(files, {p.relative_to(dest): p.read_bytes() for p in dest.rglob('*') if p.is_file()})
                self.assertIn(name, (self.project / '.living/conventions/ACTIVE_CONVENTIONS.yaml').read_text())
                self.assertIn(name, guidance.read_text())
        self.assertFalse((dest / 'ROADMAP.md').exists())
        self.assertFalse((dest / 'prototypes').exists())

    def test_new_analysis_reads_upstream_template(self):
        pointer = self.project / '.mycelium/plugin-root'
        pointer.parent.mkdir()
        pointer.write_text(str(UPSTREAM.resolve()) + '\n')
        output = self.run_script(ROOT / 'skills/new-analysis/scripts/new_analysis.py',
                                 '--templates=' + str(ROOT / 'skills/new-analysis/templates'),
                                 '--dest=' + str(self.project / 'analysis/compat-probe'))
        self.assertIn("Mycelium's template at", output)
        self.assertTrue((self.project / 'analysis/compat-probe/COMPAT_PROBE.md').is_file())

    def test_idea_uses_upstream_updater_without_losing_duplicate_titles(self):
        idea = self.project / 'idea.txt'
        idea.write_text('Compatibility test duplicate title\nVerbatim | body.')
        for _ in range(2):
            self.run_script(ROOT / 'skills/ideas/scripts/capture.py', '--plugin-root', ROOT,
                            '--root', self.project, '--helper', UPSTREAM / 'skills/core/scripts/upsert_table_row.py',
                            '--python', sys.executable, '--text-file', idea)
        registry = (self.project / 'todo/TODO_REGISTRY.md').read_text()
        files = [p for p in (self.project / 'todo').glob('*.md') if p.name != 'TODO_REGISTRY.md']
        self.assertEqual(len(files), 2)
        for path in files:
            self.assertEqual(registry.count('[{}]({})'.format(path.name, path.name)), 1)
            self.assertIn(idea.read_text(), path.read_text())

    def test_verify_consumes_actual_upstream_lineage_manifest(self):
        output = self.project / 'output.txt'
        output.write_text('synthetic output')
        ts = '2026-10-21T12:00:00Z'
        events = self.project / 'events.jsonl'
        events.write_text(json.dumps({'ts': ts, 'script': 'analysis/a/01_fit.R',
                                      'bash_cmd': 'Rscript analysis/a/01_fit.R', 'bash_exit': 0,
                                      'io_detection': 'static', 'outputs': [{'path': str(output)}]}) + '\n')
        manifest = self.project / '.living/log/data-lineage/compat.json'
        self.run_script(UPSTREAM / 'skills/core/scripts/extract_data_lineage.py',
                        '--events-file', events, '--output', manifest,
                        '--session-id', 'compat-session', '--repo-root', self.project)
        sys.path.insert(0, str(ROOT / 'skills/verify/scripts'))
        import verify
        stamp = verify.parse_iso(ts)
        actions = verify.lineage_actions(str(self.project), stamp - 1, stamp + 1)
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]['session'], 'compat-session')
        self.assertEqual(actions[0]['exit'], 0)
        self.assertEqual(actions[0]['io'], 'static')
        self.assertEqual(actions[0]['files'][0]['sha256'], hashlib.sha256(output.read_bytes()).hexdigest())

    def _load_e2e_harness(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('e2e_harness', str(ROOT / 'tests/e2e/harness.py'))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_hooks_keep_approval_and_reflection_independent(self):
        e2e_harness = self._load_e2e_harness()
        for host in ('codex', 'claude'):
            for parallel in (False, True):
                with self.subTest(host=host, parallel=parallel):
                    project = e2e_harness.Project.fresh(r=False)
                    try:
                        self.check_hook_lifecycle(project, host, parallel)
                    finally:
                        project.close()

    def check_hook_lifecycle(self, project, host, parallel):
        root = Path(project.root)
        py3_shim = Path(project.bin) / 'python3'
        if not py3_shim.exists():
            py3_shim.symlink_to(sys.executable)
        env = {k: v for k, v in os.environ.items() if not k.startswith(('MYCELIUM_', 'MX_'))
               and k not in ('CLAUDE_PROJECT_DIR', 'PLUGIN_ROOT')}
        env.update(PATH=project.bin + os.pathsep + env['PATH'],
                   MYCELIUM_KNOWLEDGE_DIR=str(root / '.knowledge'), PYTHONDONTWRITEBYTECODE='1')
        if host == 'claude':
            env['CLAUDE_PROJECT_DIR'] = str(root)
        session = 'synthetic-coexistence'

        def hook(plugin, action, **payload):
            if plugin == 'mycelium':
                command = (['bash', str(UPSTREAM / 'hooks/mycelium-codex-dispatch.sh'), action]
                           if host == 'codex' else ['bash', str(UPSTREAM / 'skills/core/hooks' / action)])
            else:
                command = ['sh', str(ROOT / 'hooks/py.sh'), '--hook', str(ROOT / 'hooks/gate_run.py')]
                command += ['--host', 'codex', action] if host == 'codex' else [action]
            event = dict(payload, cwd=str(root), session_id=session)
            runtime = dict(env, PLUGIN_ROOT=str(UPSTREAM if plugin == 'mycelium' else ROOT),
                           MYCELIUM_PLUGIN_ROOT=str(UPSTREAM))
            result = subprocess.run(command, cwd=root, env=runtime, input=json.dumps(event),
                                    capture_output=True, text=True, timeout=45)
            self.assertEqual(result.returncode, 0, result.stderr)
            value = json.loads(result.stdout) if result.stdout.strip() else None
            self.assertNotIn('gate error', str(value))
            return value

        def snapshot(folder):
            return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob('*') if p.is_file()}

        hook('mycelium', 'mycelium-health.sh', source='startup')
        script = 'analysis/vaccine-response/scripts/01_select_samples.py'
        bash = dict(tool_name='Bash', tool_input={'command': 'python3 ' + script}, tool_use_id='run-1')
        upstream_before = snapshot(root / '.mycelium')
        denied = hook('extra', 'tool', **bash)
        self.assertEqual(denied['hookSpecificOutput']['permissionDecision'], 'deny')
        plan = '## Plan\n| 1 | run `' + script + '` | repo | check |\n\nPlan status: READY'
        notice = hook('extra', 'stop', last_assistant_message=plan)
        digest = notice['systemMessage'].split('approve plan ')[1][:8]
        hook('extra', 'prompt', prompt='approve plan ' + digest)
        self.assertIsNone(hook('extra', 'tool', **bash))
        self.assertEqual(snapshot(root / '.mycelium'), upstream_before)
        run = subprocess.run(['python3', script], cwd=root, env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(run.returncode, 0, run.stderr)
        payload = dict(bash, hook_event_name='PostToolUse',
                       tool_response={'exit_code': 0, 'stdout': run.stdout, 'stderr': run.stderr})
        if host == 'claude':
            payload['tool_response'] = dict(stdout=run.stdout, stderr=run.stderr,
                                            interrupted=False, isImage=False)
        callbacks = [('mycelium', 'mycelium-post-action.sh'), ('extra', 'post'),
                     ('mycelium', 'mycelium-data-tracker.sh')]
        if parallel:
            with ThreadPoolExecutor(max_workers=3) as pool:
                futures = [pool.submit(hook, plugin, action, **payload) for plugin, action in callbacks]
                for future in futures:
                    future.result()
        else:
            for plugin, action in callbacks:
                hook(plugin, action, **payload)
        receipts = project.receipts()
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0]['exit_status'], 0)
        self.assertEqual(receipts[0]['plans'], [digest])
        extra_before = snapshot(root / '.lucid-lab')
        blocked = hook('mycelium', 'mycelium-stop-check.sh', hook_event_name='Stop')
        self.assertEqual(blocked['decision'], 'block')
        self.assertIn('.living/', blocked['reason'])
        manifests = list((root / '.living/log/data-lineage').glob('*.json'))
        self.assertEqual(len(manifests), 1)
        actions = json.loads(manifests[0].read_text())['actions']
        self.assertEqual(len(actions), 1)
        self.assertTrue(actions[0]['script'].endswith(script))
        self.assertEqual(snapshot(root / '.lucid-lab'), extra_before)
        with (root / '.living/learnings.md').open('a') as handle:
            handle.write('\n### Synthetic coexistence check\nSample selection completed; no scientific finding.\n')
        private = root / '.mycelium/run' / host / session
        (private / 'last-session.md').write_text(
            '# Synthetic handoff\n\n## What was worked on\nRan sample selection.\n\n'
            '## Key decisions made\nUsed fixture plan.\n### Locked decisions\nSynthetic test only.\n\n'
            '## Blockers & surprises\nNone.\n### Dead ends — do not redo\nNone.\n\n'
            '## Current state\nOutput written; no scientific finding.\n\n## Next steps\nFinish lifecycle.\n')
        accepted = hook('mycelium', 'mycelium-stop-check.sh', hook_event_name='Stop')
        self.assertNotEqual((accepted or {}).get('decision'), 'block')
        self.assertTrue((root / '.mycelium/last-session.md').is_file())
        self.assertEqual(snapshot(root / '.lucid-lab'), extra_before)

    def test_mycelium_hooks_silent_under_native_explore_all_entrypoints(self):
        sys.path.insert(0, str(ROOT / 'hooks'))
        import antigravity
        import mode
        import runtime
        from unittest import mock

        e2e_harness = self._load_e2e_harness()
        project = e2e_harness.Project.fresh(r=False)
        self.addCleanup(project.close)
        root = Path(project.root)
        py3_shim = Path(project.bin) / 'python3'
        if not py3_shim.exists():
            py3_shim.symlink_to(sys.executable)
        base_env = {k: v for k, v in os.environ.items() if not k.startswith(('MYCELIUM_', 'MX_'))
                    and k not in ('CLAUDE_PROJECT_DIR', 'PLUGIN_ROOT')}
        base_env.update(
            PATH=project.bin + os.pathsep + base_env['PATH'],
            MYCELIUM_KNOWLEDGE_DIR=str(root / '.knowledge'),
            PYTHONDONTWRITEBYTECODE='1',
            PLUGIN_ROOT=str(UPSTREAM),
            MYCELIUM_PLUGIN_ROOT=str(UPSTREAM),
            CLAUDE_PROJECT_DIR=str(root),
            LUCID_LAB_PYTHON=sys.executable,
        )
        sid = '11111111-aaaa-bbbb-cccc-222222222222'
        script = 'analysis/vaccine-response/scripts/01_select_samples.py'
        post_ev = {
            'cwd': str(root),
            'session_id': sid,
            'hook_event_name': 'PostToolUse',
            'tool_name': 'Bash',
            'tool_input': {'command': 'python3 ' + script},
            'tool_response': {'exit_code': 0, 'stdout': 'ok\n', 'stderr': ''},
        }
        stop_ev = {'cwd': str(root), 'session_id': sid, 'hook_event_name': 'Stop'}

        # Enter native `mode explore` for `sid`.
        mode.set_mode(str(root), 'explore', session_id=sid)
        mycelium_dir = root / '.mycelium'
        if mycelium_dir.exists():
            import shutil
            shutil.rmtree(mycelium_dir)

        # (a) Claude shell hooks: post-action and stop-check stay silent and create no .mycelium/ state.
        for hook_name, payload in (('mycelium-post-action.sh', post_ev), ('mycelium-stop-check.sh', stop_ev)):
            res = subprocess.run(
                ['bash', str(UPSTREAM / 'skills/core/hooks' / hook_name)],
                cwd=root, env=base_env, input=json.dumps(payload),
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(res.stdout.strip(), '', (hook_name, res.stdout))
        self.assertFalse(mycelium_dir.exists())

        # (b) Codex dispatcher: post-action and stop-check stay silent.
        for hook_name, payload in (('mycelium-post-action.sh', dict(post_ev, thread_id=sid)),
                                   ('mycelium-stop-check.sh', dict(stop_ev, thread_id=sid))):
            res = subprocess.run(
                ['bash', str(UPSTREAM / 'hooks/mycelium-codex-dispatch.sh'), hook_name],
                cwd=root, env=base_env, input=json.dumps(payload),
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(res.stdout.strip(), '', (hook_name, res.stdout))
        self.assertFalse(mycelium_dir.exists())

        # (c) Antigravity `dispatch_event`: PreInvocation, PreToolUse, PostToolUse, Stop all skip Mycelium.
        home = tempfile.mkdtemp(prefix='ll-ag-mycelium-')
        self.addCleanup(lambda: __import__('shutil').rmtree(home, True))
        art_dir = os.path.join(home, '.gemini', 'antigravity-cli', 'brain', sid)
        os.makedirs(art_dir, exist_ok=True)
        ag_base = {
            'conversationId': sid,
            'cwd': str(root),
            'workspacePaths': [str(root)],
            'artifactDirectoryPath': art_dir,
            'transcriptPath': os.path.join(art_dir, 'transcript.jsonl'),
        }
        with mock.patch.dict(os.environ, {'HOME': home}), \
                mock.patch.object(antigravity, 'forward_mycelium_hook', return_value={'decision': 'deny', 'reason': 'boom'}) as mock_fwd:
            self.assertEqual(antigravity.dispatch_event('PreInvocation', dict(ag_base, invocationNum=1)), {})
            self.assertEqual(
                antigravity.dispatch_event('PreToolUse', dict(ag_base, stepIdx=1, toolCall={'id': 't1', 'name': 'run_command', 'args': {'CommandLine': 'python3 ' + script}})),
                {'decision': 'allow'},
            )
            self.assertEqual(
                antigravity.dispatch_event('PostToolUse', dict(ag_base, stepIdx=1, toolCall={'id': 't1', 'name': 'run_command', 'args': {'CommandLine': 'python3 ' + script}})),
                {},
            )
            self.assertEqual(
                antigravity.dispatch_event('Stop', dict(ag_base, terminationReason='NO_TOOL_CALL', last_assistant_message='done')),
                {},
            )
            mock_fwd.assert_not_called()

        # (d) Unified `runtime.run_lifecycle`: living hooks stay completely silent in native explore.
        with mock.patch.dict(os.environ, base_env, clear=False):
            self.assertEqual(runtime.run_lifecycle('post', post_ev, host='claude'), {})
            self.assertEqual(runtime.run_lifecycle('stop', stop_ev, host='claude'), {})
        self.assertFalse(mycelium_dir.exists())

        # Control: switch back to `mode mindful` -> ALL 4 entrypoints fire Mycelium again!
        mode.set_mode(str(root), 'mindful', session_id=sid)

        # Claude & runtime control: post-action opens cycle, stop-check blocks on `.living/`.
        with mock.patch.dict(os.environ, base_env, clear=False):
            runtime.run_lifecycle('post', post_ev, host='claude')
            stop_rt = runtime.run_lifecycle('stop', stop_ev, host='claude')
        self.assertEqual(stop_rt.get('decision'), 'block')
        self.assertIn('.living/', stop_rt.get('reason', ''))

        # Claude shell hook direct control:
        claude_stop = subprocess.run(
            ['bash', str(UPSTREAM / 'skills/core/hooks/mycelium-stop-check.sh')],
            cwd=root, env=base_env, input=json.dumps(stop_ev),
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(claude_stop.returncode, 0, claude_stop.stderr)
        self.assertEqual(json.loads(claude_stop.stdout).get('decision'), 'block')

        # Codex dispatcher control:
        codex_post = subprocess.run(
            ['bash', str(UPSTREAM / 'hooks/mycelium-codex-dispatch.sh'), 'mycelium-post-action.sh'],
            cwd=root, env=base_env, input=json.dumps(dict(post_ev, thread_id='codex-ctrl')),
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(codex_post.returncode, 0, codex_post.stderr)
        codex_stop = subprocess.run(
            ['bash', str(UPSTREAM / 'hooks/mycelium-codex-dispatch.sh'), 'mycelium-stop-check.sh'],
            cwd=root, env=base_env, input=json.dumps(dict(stop_ev, thread_id='codex-ctrl')),
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(codex_stop.returncode, 0, codex_stop.stderr)
        self.assertEqual(json.loads(codex_stop.stdout).get('decision'), 'block')

        # Antigravity control: `dispatch_event("Stop", ...)` forwards to Mycelium in mindful mode.
        with mock.patch.dict(os.environ, {'HOME': home}), \
                mock.patch.object(antigravity, 'forward_mycelium_hook', return_value={'decision': 'continue', 'reason': 'reflect .living/'}) as mock_fwd:
            ag_stop = antigravity.dispatch_event('Stop', dict(ag_base, terminationReason='NO_TOOL_CALL', last_assistant_message='done'))
            self.assertEqual(mock_fwd.call_count, 1)
            self.assertEqual(ag_stop.get('decision'), 'continue')


if __name__ == '__main__':
    unittest.main()
