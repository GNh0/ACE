import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import dispatch as D  # noqa: E402


def row(used):
    if used is None:
        return {'status': 'unknown'}
    return {'status': 'ok', 'windows': [{'window': '5h', 'used_percent': used}]}


class AutoReroute(unittest.TestCase):
    def test_routing(self):
        agy = dict(id='a', host='agy', tier=2)
        cases = [
            ('most room', [dict(agy, via='orca', model='gemini-4-neon-high')], [37, 13, 100], ['codex']),
            ('fixed', [dict(agy, id='x', host_fixed=True)], [10, 10, 100], ['agy']),
            ('unknown', [dict(id='hi', host='codex', tier=1), dict(id='lo', host='codex', tier=4)],
             [10, None, 30], ['agy', 'codex']),
            ('no target', [dict(agy, tier=3)], [90, 95, 100], ['agy']),
        ]
        for name, pieces, used, expected in cases:
            with self.subTest(name=name):
                lines = D.auto_reroute({'pieces': pieces}, 'claude', usage_rows=list(map(row, used)))
                self.assertEqual([p['host'] for p in pieces], expected)
                if name == 'most room':
                    self.assertEqual(pieces[0]['via'], 'cli')
                    self.assertNotIn('model', pieces[0])
                    self.assertIn('agy → codex', lines[0])
                elif name == 'fixed':
                    self.assertEqual(lines, [])
                elif name == 'no target':
                    self.assertIn('그대로', lines[0])


if __name__ == '__main__':
    unittest.main()
