"""Apply-direct DBs: dbhub keeps the list consistent, and every host's session start carries it."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'hooks'), str(ROOT / 'skills' / 'dbhub' / 'scripts')]
import ace_hints as hints  # noqa: E402
import dbhub  # noqa: E402

CONNS = {'DEV_SALES': {'server': 'db1', 'port': 1433, 'database': 'SALES_DEV', 'user': 'u', 'password': 'x'},
         'LIVE_SALES': {'server': 'db1', 'port': 1433, 'database': 'SALES', 'user': 'u', 'password': 'x'},
         'LIVE_SALES_2': {'server': 'DB1', 'port': 1433, 'database': 'sales', 'user': 'u', 'password': 'x'}}


class DirectDbTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = Path(self.tmp.name)
        self.cfg, self.hub = d / 'config.json', d / 'hub'
        self.hub.mkdir()
        (self.hub / 'connections.json').write_text(json.dumps({'connections': CONNS}), encoding='utf-8')
        self.cfg.write_text(json.dumps({'protected_db': ['LIVE_SALES']}), encoding='utf-8')
        env = {'ACE_CONFIG': str(self.cfg), 'ACE_DBHUB_DIR': str(self.hub)}
        self.patches = [mock.patch.dict(os.environ, env), mock.patch.object(dbhub, 'ACE_CFG', str(self.cfg)),
                        mock.patch.object(dbhub, 'CONF', str(self.hub / 'connections.json')),
                        mock.patch.object(dbhub, 'backup', lambda *a: None),
                        mock.patch.object(dbhub, 'cmd_sync', lambda a: 0),
                        mock.patch.object(dbhub, 'test_and_report', lambda *a, **k: None)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def run_cmd(self, *argv):
        lines = []
        with mock.patch.object(dbhub, 'out', lambda msg='': lines.append(msg)):
            rc = dbhub.main(list(argv))
        return rc, '\n'.join(lines)

    def config(self):
        return json.loads(self.cfg.read_text(encoding='utf-8'))

    def test_direct_is_announced_at_session_start(self):
        self.assertEqual(hints.bootstrap_text(), hints.BOOTSTRAP)
        self.assertEqual(self.run_cmd('direct', 'DEV_SALES')[0], 0)
        text = hints.bootstrap_text()
        self.assertTrue(text.startswith(hints.BOOTSTRAP))
        self.assertIn('mssql_DEV_SALES', text)
        self.assertIn('Text-only requests stay text only', text)
        self.assertIn('hash check before ALTER', text)
        self.assertIn('write checks still roll back', text)  # same as work/references/db-modes.md
        self.assertEqual(hints.BOOTSTRAP.splitlines()[0],
                         '[ACE] Precedence: user instruction in this conversation > recorded corrections > '
                         'SQL layout and fixed SAVE rules (SQL only) > same-role target siblings > other ACE '
                         'rules and examples > general habits.')
        self.assertIn('erp only for framework projects in the local profile', text)
        self.assertNotIn('반영해', text)


    def test_a_protected_db_never_becomes_direct(self):
        rc, out = self.run_cmd('direct', 'LIVE_SALES_2')  # another name for the protected database
        self.assertEqual(rc, 1)
        self.assertIn('Refused', out)
        self.assertNotIn('direct_db', self.config())
        self.run_cmd('direct', 'DEV_SALES')
        self.run_cmd('protect', 'DEV_SALES')
        self.assertEqual(self.config()['direct_db'], [])
        cfg = self.config()  # a hand-edited config that lists a protected DB as direct is ignored
        cfg['direct_db'] = ['LIVE_SALES', 'GONE']
        self.cfg.write_text(json.dumps(cfg), encoding='utf-8')
        self.assertEqual(hints.bootstrap_text(), hints.BOOTSTRAP)

    def test_direct_hint_excludes_guard_prefixes_and_same_route_aliases(self):
        for protected in (['mssql_LIVE_SALES'], ['live_sales'], ['MSSQL_live_sales_2'], ['mssql_']):
            cfg = {'protected_db': protected, 'direct_db': list(CONNS)}
            self.cfg.write_text(json.dumps(cfg), encoding='utf-8')
            self.assertEqual(hints.direct_dbs(), [] if protected == ['mssql_'] else ['DEV_SALES'])

    def test_unrelated_missing_server_is_tolerated_only_for_hints(self):
        import ace_db_guard as guard
        registry = dict(CONNS, OLD={'database': 'OLD'}, BROKEN=None)
        (self.hub / 'connections.json').write_text(json.dumps({'connections': registry}), encoding='utf-8')
        self.cfg.write_text(json.dumps({'protected_db': ['LIVE_SALES'], 'direct_db': list(CONNS)}), encoding='utf-8')
        self.assertEqual(hints.direct_dbs(), ['DEV_SALES'])
        with mock.patch.object(guard, 'HUB_DIR', self.hub), mock.patch.object(guard, 'CONFIG', self.cfg):
            self.assertEqual(guard.decide({'tool_name': 'mcp__mssql_LIVE_SALES__run_sql',
                                          'tool_input': {'query': 'DELETE FROM SY100T'}}), guard.BAD_CONFIG)

    def test_rename_move_and_remove_keep_the_list_true(self):
        self.run_cmd('direct', 'DEV_SALES')
        self.run_cmd('rename', 'DEV_SALES', 'DEV_ORDERS')
        self.assertEqual(self.config()['direct_db'], ['DEV_ORDERS'])
        self.run_cmd('set', 'DEV_ORDERS', '--user', 'v')
        self.assertEqual(self.config()['direct_db'], ['DEV_ORDERS'])
        rc, out = self.run_cmd('set', 'DEV_ORDERS', '--database', 'ORDERS')
        self.assertEqual(self.config()['direct_db'], [])
        self.assertIn('no longer apply-direct', out)
        self.run_cmd('direct', 'DEV_ORDERS')
        self.run_cmd('remove', 'DEV_ORDERS')
        self.assertEqual(self.config()['direct_db'], [])
        self.assertEqual(self.run_cmd('undirect', 'DEV_ORDERS')[0], 0)

    def test_list_shows_the_role(self):
        self.run_cmd('direct', 'DEV_SALES')
        with mock.patch.object(dbhub, 'running', lambda *a: False):
            out = self.run_cmd('list')[1]
        lines = {l.split()[0]: l for l in out.splitlines() if l.startswith('mssql_')}
        self.assertIn('direct', lines['mssql_DEV_SALES'])
        self.assertIn('protected', lines['mssql_LIVE_SALES'])


if __name__ == '__main__':
    unittest.main()
