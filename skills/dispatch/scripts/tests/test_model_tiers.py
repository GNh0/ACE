import argparse
import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
if SCRIPTS not in sys.path:
    sys.path.insert(0, SCRIPTS)

import dispatch as D  # noqa: E402
import model_tiers as MT  # noqa: E402

FAKE_CODEX_CACHE = {'models': [
    {'slug': 'gpt-9.1-nova', 'description': 'Fast, go-to model for coding and everyday work.', 'visibility': 'list',
     'priority': 1, 'upgrade': None},
    {'slug': 'gpt-9.1-orion', 'description': 'Our most capable model for complex coding and professional work.',
     'visibility': 'list', 'priority': 2, 'upgrade': None},
    {'slug': 'gpt-9-pico', 'description': 'Fast and affordable model for easier tasks.', 'visibility': 'list',
     'priority': 3, 'upgrade': None},
    {'slug': 'gpt-9-lens', 'description': 'Efficient model that excels at visual understanding and computer use.',
     'visibility': 'list', 'priority': 4, 'upgrade': None},
    {'slug': 'gpt-9-nova', 'description': 'Previous generation model for coding and everyday work.',
     'visibility': 'list', 'priority': 5, 'upgrade': None},
    {'slug': 'gpt-8-old', 'description': 'Coding model.', 'visibility': 'list', 'priority': 6, 'upgrade': 'gpt-8-mid'},
    {'slug': 'gpt-8-mid', 'description': 'Coding model.', 'visibility': 'list', 'priority': 7,
     'upgrade': {'slug': 'gpt-9.1-nova'}},
    {'slug': 'codex-auto-review', 'description': 'Automatic approval review model.', 'visibility': 'hide',
     'priority': 8, 'upgrade': None},
]}
FAKE_AGY = {'gemini-7-quartz-high', 'gemini-7-quartz-low', 'gemini-7-quartz-medium', 'gemini-7-slate-high',
            'gemini-7-slate-medium', 'gemini-7-slate-low', 'gemini-7-mica-medium', 'gemini-7-mica-low',
            'gemini-7-feld-high', 'gemini-pro-orchestrator', 'claude-opus-9-high'}
FAKE_CLAUDE = {'opus', 'sonnet', 'haiku', 'fable', 'claude-fable-9-1', 'claude-opus-9-0', 'claude-opus-8-9',
               'claude-sonnet-9-0', 'claude-haiku-9-0'}
FAKE_LEADERBOARD = {'tier': 'free', 'pagination': {'page': 1, 'has_more': False}, 'data': [
    {'slug': 'gpt-9-1-orion', 'name': 'GPT-9.1 Orion (max)',
     'evaluations': {'artificial_analysis_intelligence_index': 60.0, 'artificial_analysis_coding_index': None},
     'pricing': {'price_1m_input_tokens': 10, 'price_1m_output_tokens': 50}},
    {'slug': 'gpt-9-1-orion-low', 'name': 'GPT-9.1 Orion (low)',
     'evaluations': {'artificial_analysis_intelligence_index': 40.0}, 'pricing': {}},
    {'slug': 'gpt-9-1-nova', 'name': 'GPT-9.1 Nova',
     'evaluations': {'artificial_analysis_intelligence_index': 51.0}, 'pricing': {'price_1m_output_tokens': 10}},
    {'slug': 'gemini-7-quartz', 'name': 'Gemini 7 Quartz',
     'evaluations': {'artificial_analysis_intelligence_index': 58.0}, 'pricing': {'price_1m_output_tokens': 12}},
    {'slug': 'gemini-7-mica', 'name': 'Gemini 7 Mica',
     'evaluations': {'artificial_analysis_intelligence_index': 30.0}, 'pricing': {'price_1m_output_tokens': 1}},
    {'slug': 'gemini-7-feld', 'name': 'Gemini 7 Feld', 'evaluations': {}, 'pricing': {'price_1m_output_tokens': 4}},
    {'slug': 'claude-opus-9-0', 'name': 'Claude Opus 9.0 (max)',
     'evaluations': {'artificial_analysis_intelligence_index': 59.0}, 'pricing': {'price_1m_output_tokens': 20}},
]}
DEFAULTS = {'agy': {'1': 'gemini-7-quartz-high', '2': 'gemini-7-slate-high', '3': 'gemini-7-mica-medium',
                    '4': 'gemini-7-mica-low'},
            'claude': {'1': 'claude-opus-9-0:high', '2': 'claude-opus-9-0', '3': 'claude-sonnet-9-0',
                       '4': 'claude-haiku-9-0'},
            'codex': {'1': 'gpt-9.1-orion:high', '2': 'gpt-9.1-nova:high', '3': 'gpt-9.1-nova:medium',
                      '4': 'gpt-9.1-nova:low'}}


def lists(codex=True):
    ids = {m['slug'] for m in FAKE_CODEX_CACHE['models']} if codex else None
    return {'codex': ids, 'agy': set(FAKE_AGY), 'claude': set(FAKE_CLAUDE)}


class TestCandidates(unittest.TestCase):
    def test_codex_cache_excludes_hidden_superseded_specialised_and_follows_upgrade(self):
        cur, excl = MT.candidates('codex', None, FAKE_CODEX_CACHE)
        self.assertEqual(set(cur), {'gpt-9.1-nova', 'gpt-9.1-orion', 'gpt-9-pico'})
        self.assertEqual(excl['codex-auto-review'], 'hidden')
        self.assertEqual(excl['gpt-9-lens'], 'specialised')
        self.assertTrue(excl['gpt-9-nova'].startswith('superseded'))
        self.assertEqual(excl['gpt-8-old'], 'superseded by gpt-9.1-nova')  # old -> mid -> nova
        self.assertEqual(MT.follow_upgrade(MT.codex_entries(FAKE_CODEX_CACHE), 'gpt-8-old'), 'gpt-9.1-nova')
        self.assertEqual(cur['gpt-9.1-orion']['hint_band'], 1)
        self.assertEqual(cur['gpt-9.1-nova']['hint_band'], 2)
        self.assertEqual(cur['gpt-9-pico']['hint_band'], 4)

    def test_claude_aliases_older_versions_and_agy_variants(self):
        cur, excl = MT.candidates('claude', FAKE_CLAUDE)
        self.assertNotIn('opus', cur)
        self.assertEqual(excl['claude-opus-8-9'], 'superseded by claude-opus-9-0')
        self.assertEqual(cur['claude-fable-9-1']['hint_band'], 1)
        self.assertEqual(cur['claude-haiku-9-0']['hint_band'], 4)
        cur, excl = MT.candidates('agy', FAKE_AGY)
        self.assertEqual(cur['gemini-7-quartz']['variants']['low'], 'gemini-7-quartz-low')
        self.assertEqual(excl['gemini-pro-orchestrator'], 'specialised')
        self.assertEqual(excl['claude-opus-9-high'], 'served by the claude host')


class TestCompute(unittest.TestCase):
    def test_leaderboard_bands_price_fallback_and_slots(self):
        rows = MT.parse_leaderboard(FAKE_LEADERBOARD)
        self.assertEqual(MT.match_row(rows, 'gpt-9.1-orion')['intelligence'], 60.0)  # best variant kept
        doc = MT.compute(lists(), rows, {}, DEFAULTS, 'fake', FAKE_CODEX_CACHE)
        cx = doc['hosts']['codex']['models']
        self.assertEqual(cx['gpt-9.1-orion']['tier'], 1)
        self.assertEqual(cx['gpt-9.1-nova']['tier'], 2)  # 51/60 = .85
        self.assertTrue(cx['gpt-9.1-nova']['basis'].startswith('leaderboard'))
        ag = doc['hosts']['agy']['models']
        self.assertEqual(ag['gemini-7-quartz']['tier'], 1)  # 58/60
        self.assertEqual(ag['gemini-7-mica']['tier'], 4)  # 30/60
        self.assertEqual(ag['gemini-7-feld']['tier'], 4)  # price 4 / 50 = .08
        self.assertTrue(ag['gemini-7-feld']['basis'].startswith('price'))
        self.assertEqual(ag['gemini-7-slate']['tier'], 2)  # no score, no price: configured tier of its family
        self.assertEqual(doc['hosts']['agy']['slots'], {'1': 'gemini-7-quartz-high', '2': 'gemini-7-slate-high',
                                                        '3': 'gemini-7-slate-medium', '4': 'gemini-7-mica-low'})
        self.assertEqual(doc['hosts']['codex']['slots']['1'], 'gpt-9.1-orion:high')
        self.assertEqual(doc['hosts']['codex']['slots']['2'], 'gpt-9.1-nova:high')
        self.assertEqual(doc['hosts']['claude']['models']['claude-opus-9-0']['tier'], 1)

    def test_no_leaderboard_uses_host_hints_and_reports_unmapped(self):
        doc = MT.compute(lists(), {}, {}, {'agy': {'1': 'gemini-7-quartz-high'}}, 'none', FAKE_CODEX_CACHE)
        self.assertEqual(doc['hosts']['claude']['slots'], {'1': 'claude-fable-9-1:high', '2': 'claude-opus-9-0',
                                                           '3': 'claude-sonnet-9-0', '4': 'claude-haiku-9-0'})
        self.assertEqual(doc['hosts']['codex']['slots'], {'1': 'gpt-9.1-orion:high', '2': 'gpt-9.1-nova:high',
                                                          '3': 'gpt-9.1-nova:medium', '4': 'gpt-9-pico:low'})
        self.assertEqual(doc['hosts']['agy']['unmapped'], ['gemini-7-feld', 'gemini-7-mica', 'gemini-7-slate'])

    def test_unreadable_host_keeps_previous(self):
        prev = MT.compute(lists(), {}, {}, DEFAULTS, 'none', FAKE_CODEX_CACHE)
        doc = MT.compute(lists(codex=False), {}, {}, DEFAULTS, 'none', None, prev)
        self.assertEqual(doc['hosts']['codex']['slots'], prev['hosts']['codex']['slots'])
        self.assertIn('kept', doc['hosts']['codex']['note'])


class TestUpkeep(unittest.TestCase):
    def test_map_pinned_and_apply_slots(self):
        cfg, err = MT.map_model({}, 'agy', 'gemini-7-feld-high', 3, 'release notes: mid model')
        self.assertIsNone(err)
        e = cfg['agy']['models']['gemini-7-feld']
        self.assertEqual((e['tier'], e['pinned']), (3, False))
        self.assertTrue(e['date'] and e['source'])
        self.assertIsNotNone(MT.map_model(cfg, 'agy', 'gemini-7-feld', 2, '')[1])  # --why required
        cfg['agy']['models']['gemini-7-feld']['pinned'] = True
        cfg, err = MT.map_model(cfg, 'agy', 'gemini-7-feld', 1, 'agent guess')
        self.assertIn('pinned', err)
        self.assertEqual(cfg['agy']['models']['gemini-7-feld']['tier'], 3)
        doc = MT.compute(lists(), {}, cfg, DEFAULTS, 'none', FAKE_CODEX_CACHE)
        self.assertEqual(doc['hosts']['agy']['models']['gemini-7-feld']['tier'], 3)
        cfg['codex'] = {'1': {'model': 'gpt-9.1-nova:xhigh', 'pinned': True}, '2': 'old-model'}
        cfg, changes = MT.apply_slots(cfg, doc)
        self.assertEqual(cfg['codex']['1'], {'model': 'gpt-9.1-nova:xhigh', 'pinned': True})
        self.assertEqual(cfg['codex']['2'], 'gpt-9.1-nova:high')
        self.assertTrue(any('codex T2' in c for c in changes))
        self.assertEqual(MT.slot_specs(cfg['codex'])['1'], 'gpt-9.1-nova:xhigh')

    def test_upkeep_line_stale_unmapped_and_quiet(self):
        self.assertIn('no tier file', MT.upkeep_line(None, {}))
        doc = MT.compute(lists(), MT.parse_leaderboard(FAKE_LEADERBOARD), {}, DEFAULTS, 'fake', FAKE_CODEX_CACHE)
        self.assertEqual(MT.upkeep_line(doc, {'agy': set(FAKE_AGY), 'codex': lists()['codex']}), '')
        line = MT.upkeep_line(doc, {'agy': set(FAKE_AGY) | {'gemini-8-onyx-high'}})
        self.assertIn('unmapped gemini-8-onyx-high', line)
        self.assertIn('models --refresh', line)
        old = dict(doc, updated_at=time.time() - 9 * 86400)
        self.assertIn('9 days old', MT.upkeep_line(old, {}))
        self.assertEqual(line.count('\n'), 0)

    def test_nearest_same_tier_and_successor(self):
        doc = MT.compute(lists(), MT.parse_leaderboard(FAKE_LEADERBOARD), {}, DEFAULTS, 'fake', FAKE_CODEX_CACHE)
        listed = {'gemini-7-slate-high', 'gemini-7-mica-low', 'gemini-7-mica-medium'}
        self.assertEqual(MT.nearest(doc, 'agy', 1, listed, 'gemini-7-quartz-high'), 'gemini-7-slate-high')
        self.assertEqual(MT.nearest(doc, 'codex', 2, None, 'gpt-8-old'), 'gpt-9.1-nova:high')

    def test_validate_swaps_missing_configured_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            tiers = os.path.join(tmp, 'tiers.json')
            MT.write_json(tiers, MT.compute(lists(), MT.parse_leaderboard(FAKE_LEADERBOARD), {}, DEFAULTS, 'fake',
                                            FAKE_CODEX_CACHE))
            mcfg = os.path.join(tmp, 'models.json')
            MT.write_json(mcfg, {'agy': {'1': 'gemini-7-quartz-high'}})
            listed = {'gemini-7-slate-high', 'gemini-7-mica-low'}
            with mock.patch.dict(os.environ, {'ACE_MODEL_TIERS': tiers, 'ACE_MODELS_JSON': mcfg,
                                              'ORCA_CLI_COMMAND': 'orca'}), \
                    mock.patch.object(D, 'host_models', return_value=listed), mock.patch.object(os, 'getcwd',
                                                                                              return_value=tmp):
                plan = {'pieces': [{'id': 'p', 'host': 'agy', 'tier': 1, 'dir': tmp, 'read_only': True,
                                    'prompt': 'x'}]}
                warns = []
                self.assertEqual(D.validate(plan, 'claude', warnings=warns), [])
                self.assertEqual(plan['pieces'][0]['model'], 'gemini-7-slate-high')
                self.assertTrue(any('nearest tier 1' in w for w in warns), warns)


class TestOutcomes(unittest.TestCase):
    def ledger(self):
        rows = []
        for i in range(4):
            rows.append({'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'task': 't%d' % i, 'id': 'a', 'host': 'codex',
                         'model': 'gpt-9.1-nova', 'status': 'done', 'out': 'o%d/a' % i, 'tokens': {'total': 100},
                         'cost_usd': None, 'read_only': False})
            rows.append({'type': 'review', 'out': 'o%d/a' % i, 'id': 'a', 'review': '통과'})
            rows.append({'at': time.strftime('%Y-%m-%d %H:%M:%S'), 'task': 't%d' % i, 'id': 'b', 'host': 'claude',
                         'model': 'claude-opus-9-0', 'status': 'scope-violation' if i < 2 else 'done',
                         'out': 'o%d/b' % i, 'tokens': {'total': 50}, 'cost_usd': 0.5, 'read_only': False})
            rows.append({'type': 'review', 'out': 'o%d/b' % i, 'id': 'b', 'review': '반려 (scope)' if i < 2 else
                         '수정 후 통과'})
        rows.append(dict(rows[2], at=time.strftime('%Y-%m-%d %H:%M:%S'), followup=True, out='o9/b'))
        return rows

    def test_stats_counts_reviews_rework_tokens_cost(self):
        st = MT.stats(self.ledger())
        cx = st[('codex', 'gpt-9.1-nova', 'edit')]
        self.assertEqual((cx['runs'], cx['done'], cx['pass'], cx['tokens']), (4, 4, 4, 400))
        cl = st[('claude', 'claude-opus-9-0', 'edit')]
        self.assertEqual((cl['runs'], cl['scope'], cl['rejected'], cl['pass_fixed'], cl['rework']), (5, 3, 2, 2, 1))
        self.assertAlmostEqual(cl['cost'], 2.5)
        self.assertEqual(MT.record_score(cx), 1.0)
        self.assertLess(MT.record_score(cl), 0.5)
        table = MT.stats_table(st)
        self.assertIn('| codex | gpt-9.1-nova | edit | 4 | 4 |', table)

    def test_routing_note_prefers_better_record_within_tier(self):
        doc = MT.compute(lists(), MT.parse_leaderboard(FAKE_LEADERBOARD), {}, DEFAULTS, 'fake', FAKE_CODEX_CACHE)
        doc['hosts']['codex']['slots']['2'] = 'gpt-9.1-nova:high'
        doc['hosts']['claude']['slots']['2'] = 'claude-opus-9-0'
        notes = MT.routing_notes([{'id': 'p', 'host': 'claude', 'model': 'claude-opus-9-0', 'tier': 2}],
                                 MT.stats(self.ledger()), doc)
        self.assertEqual(len(notes), 1)
        self.assertIn('codex/gpt-9.1-nova', notes[0])
        self.assertEqual(MT.routing_notes([{'id': 'p', 'host': 'codex', 'model': 'gpt-9.1-nova', 'tier': 2}],
                                          MT.stats(self.ledger()), doc), [])

    def test_review_appends_ledger_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = [{'id': 'a', 'task': 't', 'host': 'codex', 'model': 'm', 'out': os.path.join(tmp, 'a'),
                    'review': 'pending', 'tier': 2, 'via': 'cli', 'effort': None, 'billing': 'sub', 'status': 'done',
                    'changed': [], 'outside_scope': [], 'tokens': {}, 'duration_s': 1, 'error': '', 'dir': tmp,
                    'files': []}]
            os.makedirs(os.path.join(tmp, 'a'))
            with open(os.path.join(tmp, 'results.json'), 'w', encoding='utf-8') as f:
                json.dump(res, f)
            led = os.path.join(tmp, 'ledger.jsonl')
            with mock.patch.object(D, 'LEDGER', led), mock.patch.object(D, 'LOG_DIR', tmp), \
                    mock.patch.object(D, 'whoami', return_value='claude'), redirect_stdout(io.StringIO()):
                D.cmd_review(argparse.Namespace(out=tmp, id='a', status='통과'))
            with open(led, encoding='utf-8') as f:
                row = json.loads(f.readline())
            self.assertEqual((row['type'], row['review'], row['out']), ('review', '통과', res[0]['out']))


class TestBillingAndCommands(unittest.TestCase):
    def test_planned_billing_route(self):
        self.assertEqual(D.planned_billing({'_billing': 'credit', 'host': 'claude'}), '크레딧')
        self.assertEqual(D.planned_billing({'_billing': 'credit', 'host': 'codex'}), 'OpenAI API')
        self.assertEqual(D.planned_billing({'_billing': 'sub', 'host': 'agy'}), '구독')
        self.assertEqual(D.planned_billing({'_billing': 'sub', 'host': 'claude', '_fallback': '크레딧 소진'}),
                         '구독(크레딧 소진)')

    def test_dry_run_prints_route_and_upkeep_not_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan = os.path.join(tmp, 'plan.json')
            with open(plan, 'w', encoding='utf-8') as f:
                json.dump({'task': 't', 'pieces': [{'id': 'p', 'host': 'codex', 'tier': 2, 'dir': tmp,
                                                    'files': ['a.py'], 'prompt': 'x'}]}, f)
            env = {'ACE_MODEL_TIERS': os.path.join(tmp, 'none.json'), 'ACE_MODELS_JSON': os.path.join(tmp, 'm.json')}
            env_drop = {k: '' for k in ('ACE_DISPATCH_CHILD', 'CREDIT_FIRST_CHILD')}
            buf = io.StringIO()
            with mock.patch.dict(os.environ, dict(env, **env_drop)), \
                    mock.patch.object(D, 'host_models', return_value={'gpt-6.2-sol', 'gpt-6.2-astra'}), \
                    mock.patch.object(D, 'billing_of', return_value='credit'), \
                    mock.patch.object(D, 'whoami', return_value='claude'), \
                    mock.patch.object(D, 'LEDGER', os.path.join(tmp, 'ledger.jsonl')), \
                    mock.patch.object(D.U, 'find_codex', return_value='codex'), redirect_stdout(buf):
                rc = D.cmd_run(argparse.Namespace(plan=plan, out=None, parallel=1, dry_run=True))
            out = buf.getvalue()
            self.assertEqual(rc, 0, out)
            self.assertIn('p [T2, OpenAI API, cli]', out)
            self.assertNotIn('과금 미확인', out)
            self.assertEqual(sum(1 for x in out.splitlines() if x.startswith('MODELS:')), 1)

    def test_models_refresh_and_map_commands_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            cx = os.path.join(tmp, 'codex')
            os.makedirs(cx)
            MT.write_json(os.path.join(cx, 'models_cache.json'), FAKE_CODEX_CACHE)
            lb = os.path.join(tmp, 'lb.json')
            MT.write_json(lb, FAKE_LEADERBOARD)
            tiers, mcfg = os.path.join(tmp, 'tiers.json'), os.path.join(tmp, 'models.json')
            MT.write_json(mcfg, {'claude': {'1': {'model': 'claude-opus-9-0:high', 'pinned': True}}})

            def fake_hm(h, table=None):
                return {'agy': set(FAKE_AGY), 'claude': set(FAKE_CLAUDE)}.get(h)
            with mock.patch.dict(os.environ, {'ACE_MODEL_TIERS': tiers, 'ACE_MODELS_JSON': mcfg, 'CODEX_HOME': cx}), \
                    mock.patch.object(D, 'host_models', side_effect=fake_hm), \
                    mock.patch.object(D, 'DEFAULT_TIER_MODELS', DEFAULTS), redirect_stdout(io.StringIO()) as buf:
                self.assertEqual(D.main(['models', '--refresh', '--leaderboard-file', lb]), 0)
                doc = MT.read_json(tiers)
                self.assertEqual(doc['source'], 'file %s' % lb)
                self.assertEqual(doc['hosts']['codex']['slots']['1'], 'gpt-9.1-orion:high')
                cfg = MT.read_json(mcfg)
                self.assertEqual(cfg['claude']['1'], {'model': 'claude-opus-9-0:high', 'pinned': True})
                self.assertEqual(cfg['codex']['1'], 'gpt-9.1-orion:high')
                self.assertEqual(D.main(['models', '--map', 'agy', 'gemini-7-slate-high', '3', '--why', 'docs']), 0)
                self.assertEqual(MT.read_json(tiers)['hosts']['agy']['models']['gemini-7-slate']['tier'], 3)
                self.assertEqual(MT.read_json(tiers)['source'], 'file %s' % lb)  # --map reuses stored scores
                self.assertEqual(D.main(['models', '--map', 'agy', 'x', '3']), 2)  # no --why
                self.assertEqual(D.main(['models', '--stats']), 0)
            self.assertIn('| 호스트 | T1 |', buf.getvalue())

    def test_fetch_leaderboard_paginates_with_key_header(self):
        pages = [dict(FAKE_LEADERBOARD, pagination={'has_more': True}, data=FAKE_LEADERBOARD['data'][:3]),
                 dict(FAKE_LEADERBOARD, data=FAKE_LEADERBOARD['data'][3:])]
        seen = []

        class Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def opener(req, timeout=None):
            seen.append((req.full_url, req.get_header('X-api-key')))
            return Resp(json.dumps(pages[len(seen) - 1]).encode('utf-8'))
        rows = MT.fetch_leaderboard('k', opener=opener)
        self.assertEqual([u for u, _ in seen], [MT.AA_URL + '?page=1', MT.AA_URL + '?page=2'])
        self.assertEqual({k for _, k in seen}, {'k'})
        self.assertIn('claude-opus-9-0', rows)


if __name__ == '__main__':
    unittest.main()
