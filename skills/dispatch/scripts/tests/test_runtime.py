"""DB hub contracts without a running service, client settings or database."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'dbhub' / 'scripts'))
import dbhub as hub  # noqa: E402


class HubTests(unittest.TestCase):
    def test_disabled_ensure_responses(self):
        for host in ('claude', 'codex', 'antigravity'):
            with self.subTest(host=host):
                output = subprocess.check_output([sys.executable, '-B', hub.__file__, 'ensure', '--host', host],
                                                 env=dict(os.environ, ACE_HOOK='off'))
                self.assertEqual(output, b'{}' if host == 'antigravity' else b'')

    def test_sync_and_discover_fake_configs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cx, cl, ag, conf = (root / name for name in ('config.toml', 'claude.json', 'agy.json', 'connections.json'))
            legacy = {'command': 'npx', 'args': ['mssql-mcp'], 'env': {'DB_SERVER': 'example'}}
            other = {'command': 'unrelated'}
            cl.write_text(json.dumps({'mcpServers': {'mssql_DEV': legacy, 'other': other}}), encoding='utf-8')
            ag.write_text(json.dumps({'mcpServers': {'legacy': legacy, 'mssql_STALE': {}, 'other': other}}), encoding='utf-8')
            cx.write_text('model = "example"\n[mcp_servers.mssql_DEV]\nenabled = false\n'
                          'command = "mssql-mcp"\n[mcp_servers.mssql_DEV.env]\nDB_SERVER = "example"\n'
                          '[mcp_servers.mssql_DEV.tools.query]\napproval_mode = "approve"\n'
                          '[mcp_servers.other]\ncommand = "unrelated"\n', encoding='utf-8')
            conf.write_text(json.dumps({'port': 9876, 'connections': {'DEV': {}, 'NEW A': {}, 'OFF': {'enabled': False}}}),
                            encoding='utf-8')
            paths = (cl, cx, ag)
            original = [p.read_bytes() for p in paths]
            with patch.multiple(hub, RT=tmp, CONF=str(conf), CLAUDE=str(cl), CODEX=str(cx), AGY=str(ag)), \
                    patch.object(hub, 'out') as emit:
                found = hub.discover()
                self.assertEqual([(label, name) for label, name, _ in found],
                                 [('claude', 'mssql_DEV'), ('codex', 'mssql_DEV'), ('antigravity', 'legacy')])
                conns = {}
                self.assertEqual(hub.merge(conns, found), [('DEV', 'claude', 'mssql_DEV')])
                self.assertEqual(conns['DEV']['server'], 'example')
                self.assertEqual(hub.cmd_sync(['--dry']), 0)
                self.assertEqual([p.read_bytes() for p in paths], original)
                self.assertEqual(emit.call_args.args, ('(dry run: no changes)',))
                emit.reset_mock()
                self.assertEqual(hub.cmd_sync([]), 0)
                self.assertEqual([c.args[0] for c in emit.call_args_list],
                                 ['claude: synced 2 connections', 'codex: synced 2 connections (kept 1 per-tool settings)',
                                  'antigravity: synced 2 connections (removed: legacy, mssql_STALE)'])
                for path, field in ((cl, 'url'), (ag, 'serverUrl')):
                    servers = json.loads(path.read_text(encoding='utf-8'))['mcpServers']
                    self.assertEqual(set(servers), {'other', 'mssql_DEV', 'mssql_NEW A'})
                    self.assertEqual(servers['other'], other)
                    self.assertEqual(servers['mssql_DEV'][field], 'http://127.0.0.1:9876/mcp/DEV')
                    self.assertEqual(servers['mssql_NEW A'][field], 'http://127.0.0.1:9876/mcp/NEW%20A')
                text = cx.read_text(encoding='utf-8')
                self.assertIn('[mcp_servers.mssql_DEV]\nurl = "http://127.0.0.1:9876/mcp/DEV"\nenabled = false', text)
                self.assertIn('[mcp_servers.mssql_DEV.tools.query]\napproval_mode = "approve"', text)
                self.assertIn('[mcp_servers.other]\ncommand = "unrelated"', text)
                self.assertIn('/mcp/NEW%20A', text)
                self.assertNotIn('mssql_OFF', text)
                self.assertNotIn('DB_SERVER', text)
                self.assertEqual(len(list((root / 'backup').iterdir())), 3)

    def test_deploy_code_copies_and_patches_only_when_changed(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(hub, 'RT', tmp):
            pkg = Path(tmp) / 'node_modules' / 'mssql-mcp' / 'dist' / 'src'
            (pkg / 'db').mkdir(parents=True)
            (pkg / 'config.js').write_text('original', encoding='utf-8')
            (pkg / 'db' / 'connection.js').write_text('original', encoding='utf-8')
            self.assertTrue(hub.deploy_code())
            for name in ('hub.mjs', 'diag.mjs', 'package.json'):
                self.assertEqual((Path(tmp) / name).read_bytes(), (Path(hub.SRC) / name).read_bytes())
            vendor = Path(tmp) / 'vendor' / 'mssql-mcp' / 'dist' / 'src'
            for path in (Path('config.js'), Path('db/connection.js')):
                self.assertEqual((vendor / path).read_bytes(), (Path(hub.SRC) / 'patch' / path.name).read_bytes())
                self.assertEqual((pkg / path).read_text(encoding='utf-8'), 'original')
            self.assertFalse(hub.deploy_code())

    def test_role_validation_and_protection(self):
        with tempfile.TemporaryDirectory() as tmp:
            conf = Path(tmp) / 'connections.json'
            cfg = Path(tmp) / 'ace.json'
            conf.write_text(json.dumps({'connections': {'DEV': {}, 'NEW A': {'server': 'example'}}}), encoding='utf-8')
            cfg.write_text('{}', encoding='utf-8')
            with patch.multiple(hub, RT=tmp, CONF=str(conf), ACE_CFG=str(cfg)), patch.object(hub, 'out') as emit:
                self.assertEqual(hub.main(['protect']), 1)
                self.assertEqual(emit.call_args.args, ('Usage: protect NAME [NAME ...]',))
                self.assertEqual(hub.main(['direct', 'NOPE']), 1)
                self.assertEqual(emit.call_args.args, ('Unknown connections: NOPE',))
                self.assertEqual(hub.main(['unprotect', 'NOPE']), 0)
                self.assertEqual(hub.main(['protect', 'DEV']), 0)
                self.assertEqual(hub.main(['direct', 'DEV']), 1)
                self.assertIn('Refused: protected', emit.call_args.args[0])
                self.assertEqual(hub.main(['direct', 'NEW A']), 0)
                self.assertEqual(hub.protected(), ['DEV'])
                self.assertEqual(hub.direct(), ['NEW A'])
                self.assertEqual(hub.main(['undirect', 'NEW A']), 0)
                self.assertEqual(hub.direct(), [])

    def test_check_fix_mixed_results(self):
        replies = {'OK': iter([(True, 'OK')]), 'FIX': iter([(False, 'FIX bad'), (True, 'FIX ok')]),
                   'BAD': iter([(False, 'BAD bad')])}
        with patch.object(hub, 'load_conf', return_value={'port': 9876, 'connections': dict.fromkeys(replies, {})}), \
                patch.object(hub, 'running', return_value=True), patch.object(hub, 'start') as start, \
                patch.object(hub, 'check_one', side_effect=lambda name, port: next(replies[name])) as check, \
                patch.object(hub, 'diagnose', side_effect=[True, False]) as diag, \
                patch.object(hub.time, 'sleep') as sleep, patch.object(hub, 'out') as emit:
            self.assertEqual(hub.cmd_check(['--fix']), 1)
            self.assertEqual([c.args[0] for c in emit.call_args_list], ['OK', 'FIX bad', 'BAD bad', 'FIX ok', '2/3 OK'])
            self.assertEqual([c.args for c in diag.call_args_list], [('FIX',), ('BAD',)])
            self.assertTrue(all(c.kwargs == {'apply_fix': True} for c in diag.call_args_list))
            self.assertEqual(check.call_count, 4)
            self.assertTrue(all(c.args[1] == 9876 for c in check.call_args_list))
            sleep.assert_called_once_with(1.0)
            start.assert_not_called()

    def test_direct_instructions(self):
        with patch.object(hub, 'load_conf', return_value={'connections': {'DEV': {}}}), \
                patch.object(hub, 'read_json', return_value={}), patch.object(hub, 'set_direct') as save, \
                patch.object(hub, 'out') as emit:
            self.assertEqual(hub.main(['direct', 'DEV']), 0)
            save.assert_called_once_with(['DEV'])
            self.assertIn('apply requested DB changes directly', hub.__doc__)
            self.assertIn('text-only requests stay text only', emit.call_args.args[0])

    def test_diagnosis_fields_and_retry(self):
        conn = {'tls': {}, 'server': 'example'}
        hub.apply_fields(conn, ['--encrypt', 'off', '--trust-cert', 'on', '--legacy-tls', 'off'])
        self.assertEqual(conn, dict(server='example', encrypt=False, trustServerCertificate=True))
        with patch.object(hub, 'diagnose', return_value=True) as diag, patch.object(hub.time, 'sleep'), \
                patch.object(hub, 'out'), patch.object(hub, 'check_one', return_value=(True, 'OK')) as check:
            self.assertTrue(hub.diagnose_retry('DEV', 8765, False, 0.8))
            diag.assert_called_once_with('DEV', apply_fix=False)
            check.assert_called_once_with('DEV', 8765)
