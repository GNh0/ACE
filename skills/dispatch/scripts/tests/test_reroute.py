import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import dispatch as D  # noqa: E402


def row(used):
    if used is None:
        return {'status': 'unknown'}
    return {'status': 'ok', 'windows': [{'window': '5h', 'used_percent': used}]}


def plan(*pieces, **kw):
    return dict(kw, pieces=[dict(p) for p in pieces])


class AutoReroute(unittest.TestCase):
    def run_it(self, p, rows, me='claude', exhausted=False):
        with mock.patch.object(D, 'claude_credit_exhausted', return_value=exhausted):
            return D.auto_reroute(p, me, usage_rows=rows)

    def test_full_antigravity_piece_moves_to_host_with_most_headroom(self):
        p = plan({'id': 'a', 'host': 'agy', 'via': 'orca', 'tier': 2, 'model': 'gemini-4-neon-high'})
        lines = self.run_it(p, [row(37), row(13), row(100)])
        self.assertEqual(p['pieces'][0]['host'], 'codex')
        self.assertEqual(p['pieces'][0]['via'], 'cli')
        self.assertNotIn('model', p['pieces'][0])
        self.assertIn('agy → codex', lines[0])

    def test_claude_self_piece_moves_when_credit_is_exhausted(self):
        p = plan({'id': 'c', 'host': 'claude', 'tier': 2})
        self.run_it(p, [row(10), row(50), row(20)], exhausted=True)
        self.assertEqual(p['pieces'][0]['host'], 'agy')
        self.assertEqual(p['pieces'][0]['via'], 'orca')

    def test_allow_self_keeps_claude_piece(self):
        p = plan({'id': 'c', 'host': 'claude', 'tier': 2}, allow_self=True)
        self.assertEqual(self.run_it(p, [row(10), row(50), row(20)], exhausted=True), [])
        self.assertEqual(p['pieces'][0]['host'], 'claude')

    def test_fixed_or_explicit_billing_pieces_stay(self):
        p = plan({'id': 'x', 'host': 'agy', 'tier': 2, 'host_fixed': True},
                 {'id': 'y', 'host': 'agy', 'tier': 2, 'billing': 'sub'})
        self.assertEqual(self.run_it(p, [row(10), row(10), row(100)]), [])
        self.assertEqual([q['host'] for q in p['pieces']], ['agy', 'agy'])

    def test_unknown_usage_moves_only_tier_one_and_two(self):
        p = plan({'id': 'hi', 'host': 'codex', 'tier': 1}, {'id': 'lo', 'host': 'codex', 'tier': 4})
        self.run_it(p, [row(10), row(None), row(30)])
        self.assertEqual([q['host'] for q in p['pieces']], ['agy', 'codex'])

    def test_no_target_leaves_piece_and_says_so(self):
        p = plan({'id': 'a', 'host': 'agy', 'tier': 3})
        lines = self.run_it(p, [row(90), row(95), row(100)])
        self.assertEqual(p['pieces'][0]['host'], 'agy')
        self.assertIn('그대로', lines[0])


if __name__ == '__main__':
    unittest.main()


class OpenAIQuota(unittest.TestCase):
    def test_codex_quota_messages_mark_the_api_exhausted(self):
        for msg in ('Quota exceeded. Check your plan and billing details.', 'insufficient_quota',
                    'You exceeded your current quota'):
            self.assertTrue(D.OPENAI_LOW.search(msg), msg)
