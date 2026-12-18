"""DB hub contracts without a running service, client settings or database."""
import os
from pathlib import Path
import subprocess
import sys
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
