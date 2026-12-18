"""Model tiers for ACE dispatch: objective scores, host model lists, agent upkeep and outcome evidence.

Pure functions plus small file helpers; dispatch.py gathers the host lists (local commands, no model turn) and
calls in here. Nothing here starts a model turn. Network: only `fetch_leaderboard` (one `models --refresh`).

Evidence per model, strongest first (references/models.md):
  1. agent/user mapping in models.json "models" (`models --map`, with why/source/date; pinned never overwritten)
  2. leaderboard score: Artificial Analysis free API (coding index when published, else intelligence index)
  3. host hint: Codex models_cache.json description, Claude CLI alias rank (fable > opus > sonnet > haiku)
  4. token price from the leaderboard (output price) when the model has no score
  5. configured slots: models.json slots, then the built-in defaults (a family keeps the tier it was configured for)
  otherwise the model is "unmapped" and `run` asks the orchestrator to map it.
Only current general-purpose models are ranked: hidden, superseded (codex `upgrade`, "previous generation"/"legacy",
an older version of the same family) and specialised (visual, computer use, review, orchestrator) models are excluded.
"""
import json
import os
import re
import time
import urllib.request

HOME = os.path.expanduser('~')
TIERS_FILE = os.path.join(HOME, '.claude', 'ace', 'model-tiers.json')
MODELS_CFG = os.path.join(HOME, '.claude', 'ace', 'models.json')
STALE_DAYS = 7
SLOTS = ('1', '2', '3', '4')
AA_URL = 'https://artificialanalysis.ai/api/v2/language/models/free'
AA_SOURCE = 'Artificial Analysis free API (%s), attribution https://artificialanalysis.ai/' % AA_URL
AA_KEY_VARS = ('AA_API_KEY', 'ACE_AA_API_KEY')
BAND_RATIO = (0.93, 0.80, 0.65)  # score / best current score: >= .93 tier 1, >= .80 tier 2, >= .65 tier 3, else 4
PRICE_RATIO = (0.60, 0.30, 0.10)  # output price / highest current output price (weak evidence)
EFFORTS = ('minimal', 'low', 'medium', 'high', 'xhigh', 'max', 'ultra')
VARIANT_TOKENS = set(EFFORTS) | {'reasoning', 'thinking', 'preview', 'latest'}
SLOT_EFFORT = {  # effort used when a model fills a tier slot
    'codex': {'1': 'high', '2': 'high', '3': 'medium', '4': 'low'},
    'claude': {'1': 'high', '2': None, '3': None, '4': None},
    'agy': {'1': 'high', '2': 'high', '3': 'medium', '4': 'low'},  # Antigravity ids carry the effort
}
CLAUDE_ALIAS_RANK = ('fable', 'opus', 'sonnet', 'haiku')  # Claude CLI aliases, strongest first
SPECIAL_RE = re.compile(r'visual|computer[- ]use|image|audio|speech|voice|embedding|transcri|realtime|'
                        r'auto[- ]review|approval review|orchestrator|moderation', re.I)
SUPERSEDED_RE = re.compile(r'previous generation|legacy|deprecated', re.I)
TOP_RE = re.compile(r'most capable|frontier|flagship|most intelligent', re.I)
SMALL_RE = re.compile(r'affordable|easier tasks|simpler tasks|lightweight|cheapest|\bmini\b|\bnano\b', re.I)


def today():
    return time.strftime('%Y-%m-%d')


def tiers_path():
    return os.environ.get('ACE_MODEL_TIERS') or TIERS_FILE


def models_cfg_path():
    return os.environ.get('ACE_MODELS_JSON') or MODELS_CFG


def read_json(path, default=None):
    try:
        with open(path, encoding='utf-8-sig') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ---------------------------------------------------------------- names

def split_effort(model_id):
    """'gemini-4-carbon-high' -> ('gemini-4-carbon', 'high'); ids without an effort suffix -> (id, None)."""
    parts = model_id.split('-')
    if len(parts) > 1 and parts[-1].lower() in EFFORTS:
        return '-'.join(parts[:-1]), parts[-1].lower()
    return model_id, None


def family_version(base):
    """'gpt-6.2-sol' -> ('gpt-sol', (6, 2)); 'claude-opus-5-5' -> ('claude-opus', (5, 5))."""
    fam, ver = [], []
    for tok in re.split(r'[-_]', base.lower()):
        if re.fullmatch(r'\d+(\.\d+)*', tok):
            ver += [int(x) for x in tok.split('.')]
        elif tok:
            fam.append(tok)
    return '-'.join(fam), tuple(ver)


def norm_key(name):
    """Leaderboard/host name -> comparable key: lower case, dots and spaces to '-', variant suffixes removed."""
    s = re.sub(r'\(.*?\)', '', str(name or '').lower())
    s = re.sub(r'[^a-z0-9]+', '-', s.replace('.', '-')).strip('-')
    toks = s.split('-')
    while len(toks) > 1 and toks[-1] in VARIANT_TOKENS:
        toks.pop()
    return '-'.join(toks)


# ---------------------------------------------------------------- leaderboard

def parse_leaderboard(data):
    """Rows {key, name, coding, intelligence, price_in, price_out} from an Artificial Analysis response (or a list)."""
    items = data.get('data') if isinstance(data, dict) else data
    rows = {}
    for it in items or []:
        if not isinstance(it, dict):
            continue
        ev = it.get('evaluations') or {}
        pr = it.get('pricing') or {}
        row = {'name': it.get('name') or it.get('slug'),
               'coding': ev.get('artificial_analysis_coding_index'),
               'intelligence': ev.get('artificial_analysis_intelligence_index'),
               'price_in': pr.get('price_1m_input_tokens'), 'price_out': pr.get('price_1m_output_tokens')}
        for k in {norm_key(it.get('slug')), norm_key(it.get('name'))} - {''}:
            old = rows.get(k)
            if old is None or (_score(row) or -1) > (_score(old) or -1):  # several variants: keep the best one
                rows[k] = row
    return rows


def _score(row):
    """Coding index when the source publishes it, else the intelligence index."""
    if not row:
        return None
    for k in ('coding', 'intelligence'):
        v = row.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
    return None


def fetch_leaderboard(key, opener=None, max_pages=5, timeout=30):
    """Read the Artificial Analysis free language-model list (key in x-api-key). Returns parsed rows."""
    opener = opener or urllib.request.urlopen
    items, page = [], 1
    while page <= max_pages:
        req = urllib.request.Request('%s?page=%d' % (AA_URL, page),
                                     headers={'x-api-key': key, 'User-Agent': 'ace-dispatch-model-tiers'})
        with opener(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode('utf-8'))
        items += data.get('data') or []
        if not (data.get('pagination') or {}).get('has_more'):
            break
        page += 1
    return parse_leaderboard({'data': items})


def aa_key():
    for k in AA_KEY_VARS:
        if os.environ.get(k):
            return os.environ[k]
    return None


def match_row(rows, model_base):
    """Leaderboard row for a host model base id: same key, or the same tokens in another order."""
    k = norm_key(model_base)
    if k in rows:
        return rows[k]
    toks = sorted(k.split('-'))
    for rk, row in rows.items():
        if sorted(rk.split('-')) == toks:
            return row
    return None


# ---------------------------------------------------------------- host candidates

def codex_entries(cache):
    """[{id, description, priority, hidden, upgrade}] from ~/.codex/models_cache.json data."""
    out = []
    for m in (cache or {}).get('models') or []:
        if isinstance(m, dict) and m.get('slug'):
            up = m.get('upgrade')
            if isinstance(up, dict):
                up = up.get('slug') or up.get('model')
            out.append({'id': m['slug'], 'description': m.get('description') or '',
                        'priority': m.get('priority'), 'hidden': (m.get('visibility') or 'list') != 'list',
                        'upgrade': up if isinstance(up, str) and up else None})
    return out


def follow_upgrade(entries, model_id):
    """Follow the codex `upgrade` successor chain to the current model (cycle-safe)."""
    by = {e['id']: e for e in entries}
    seen, cur = set(), model_id
    while cur in by and by[cur].get('upgrade') and cur not in seen:
        seen.add(cur)
        cur = by[cur]['upgrade']
    return cur


def candidates(host, ids, codex_cache=None):
    """Classify a host's listed models. Returns (current, excluded): current maps base id -> info
    {variants: {effort: id}, family, version, hint_band, priority, description}; excluded maps id -> reason."""
    current, excluded = {}, {}
    entries = codex_entries(codex_cache) if host == 'codex' else [{'id': i} for i in sorted(ids or [])]
    if host == 'codex' and ids is not None:
        entries = [e for e in entries if e['id'] in ids] or entries
    for e in entries:
        mid = e['id']
        if host == 'claude' and mid in CLAUDE_ALIAS_RANK:
            continue  # aliases resolve to the claude-* ids listed beside them
        desc = e.get('description') or ''
        base, effort = split_effort(mid) if host == 'agy' else (mid, None)
        if e.get('hidden'):
            excluded[mid] = 'hidden'
        elif e.get('upgrade'):
            excluded[mid] = 'superseded by %s' % follow_upgrade(entries, mid)
        elif SPECIAL_RE.search(mid) or SPECIAL_RE.search(desc):
            excluded[mid] = 'specialised'
        elif SUPERSEDED_RE.search(desc):
            excluded[mid] = 'superseded (%s)' % desc.strip().rstrip('.')
        elif host == 'agy' and mid.startswith('claude-'):
            excluded[mid] = 'served by the claude host'
        if mid in excluded:
            continue
        fam, ver = family_version(base)
        info = current.setdefault(base, {'variants': {}, 'family': fam, 'version': ver, 'description': desc,
                                         'priority': e.get('priority')})
        info['variants'][effort or ''] = mid
        if host == 'codex':
            info['hint_band'] = 1 if TOP_RE.search(desc) else 4 if SMALL_RE.search(desc) else 2 if desc else None
        elif host == 'claude':
            alias = next((a for a in CLAUDE_ALIAS_RANK if a in fam.split('-')), None)
            if alias:
                info['hint_band'] = CLAUDE_ALIAS_RANK.index(alias) + 1
                info['alias'] = alias
    newest = {}
    for base, info in current.items():  # an older version of the same family is superseded
        if info['version'] and info['version'] > newest.get(info['family'], ((), None))[0]:
            newest[info['family']] = (info['version'], base)
    for base in list(current):
        info = current[base]
        top = newest.get(info['family'])
        if info['version'] and top and top[1] != base:
            for mid in info['variants'].values():
                excluded[mid] = 'superseded by %s' % top[1]
            del current[base]
    return current, excluded


# ---------------------------------------------------------------- scoring and slots

def _band(ratio, cuts):
    for i, c in enumerate(cuts):
        if ratio >= c:
            return i + 1
    return 4


def slot_specs(cfg_host):
    """{'1': 'model[:effort]'} from a models.json host block (strings or {"model": ..., "pinned": true})."""
    out = {}
    for k, v in (cfg_host or {}).items():
        if k in SLOTS:
            m = v.get('model') if isinstance(v, dict) else v
            if isinstance(m, str) and m.strip():
                out[k] = m.strip()
    return out


def compute(host_lists, rows, cfg, defaults, source, codex_cache=None, previous=None):
    """The tier document: per host, every current model with tier/score/basis, excluded and unmapped models,
    and the slot -> model[:effort] assignment. host_lists: {host: set of ids or None (unreadable)}."""
    rows = rows or {}
    doc = {'updated': today(), 'updated_at': int(time.time()), 'source': source,
           'bands': {'score_ratio': BAND_RATIO, 'price_ratio': PRICE_RATIO}, 'scores': rows, 'hosts': {}}
    found = {}
    for h, ids in host_lists.items():
        if ids is None:
            if previous and h in (previous.get('hosts') or {}):
                doc['hosts'][h] = dict(previous['hosts'][h], note='host list unreadable; kept %s' % previous.get('updated'))
            continue
        found[h] = candidates(h, ids, codex_cache if h == 'codex' else None)
    scored = {(h, b): _score(match_row(rows, b)) for h, (cur, _) in found.items() for b in cur}
    best = max([s for s in scored.values() if s] or [0])
    prices = {(h, b): (match_row(rows, b) or {}).get('price_out') for h, (cur, _) in found.items() for b in cur}
    top_price = max([p for p in prices.values() if isinstance(p, (int, float))] or [0])
    for h, (cur, excl) in found.items():
        maps = ((cfg or {}).get(h) or {}).get('models') or {}
        conf = {}
        for spec in list(slot_specs((defaults or {}).get(h)).items()) + list(slot_specs((cfg or {}).get(h)).items()):
            k, v = spec
            base = split_effort(v.split(':', 1)[0])[0] if h == 'agy' else v.split(':', 1)[0]
            fam = family_version(base)[0]
            conf[fam] = min(conf.get(fam, 9), int(k))
        models, unmapped = {}, []
        for base, info in cur.items():
            mapped = maps.get(base) or next((maps[v] for v in info['variants'].values() if v in maps), None)
            score = scored.get((h, base))
            price = prices.get((h, base))
            if isinstance(mapped, dict) and mapped.get('tier') in (1, 2, 3, 4):
                tier, basis = mapped['tier'], 'mapped: %s' % (mapped.get('why') or mapped.get('source') or '')
            elif score:
                tier, basis = _band(score / best, BAND_RATIO), 'leaderboard %.1f / best %.1f' % (score, best)
            elif info.get('hint_band'):
                tier = info['hint_band']
                basis = ('claude alias %s' % info['alias']) if h == 'claude' else 'codex cache: %s' % info['description']
            elif isinstance(price, (int, float)) and top_price:
                tier, basis = _band(price / top_price, PRICE_RATIO), 'price $%s/1M out' % price
            elif info['family'] in conf:
                tier, basis = conf[info['family']], 'configured tier of family %s' % info['family']
            else:
                unmapped.append(base)
                continue
            models[base] = {'tier': tier, 'score': score, 'basis': basis, 'variants': info['variants'],
                            'priority': info.get('priority')}
        doc['hosts'][h] = {'models': models, 'excluded': excl, 'unmapped': sorted(unmapped),
                           'slots': assign_slots(h, models)}
    return doc


def _variant(h, info, effort):
    """The listed id for a slot effort: Antigravity picks the effort variant (nearest one listed)."""
    var = info['variants']
    if h != 'agy':
        return next(iter(var.values())), effort
    if effort in var:
        return var[effort], None
    if '' in var:
        return var[''], None
    order = [e for e in EFFORTS if e in var]
    want = EFFORTS.index(effort) if effort in EFFORTS else 2
    pick = min(order, key=lambda e: (abs(EFFORTS.index(e) - want), -EFFORTS.index(e)))
    return var[pick], None


def _rank(models, tier):
    """Models ordered for a tier slot: same tier first, then nearest (stronger before weaker), best score."""
    def key(item):
        base, m = item
        d = m['tier'] - tier
        return (abs(d), 0 if d <= 0 else 1, -(m.get('score') or 0), m.get('priority') or 99, base)
    return sorted(models.items(), key=key)


def assign_slots(h, models):
    slots = {}
    for t in SLOTS:
        ranked = _rank(models, int(t))
        if not ranked:
            continue
        mid, eff = _variant(h, ranked[0][1], SLOT_EFFORT.get(h, {}).get(t))
        slots[t] = mid + (':' + eff if eff else '')
    return slots


def apply_slots(cfg, doc):
    """Write the computed slots into models.json data; pinned slots and model mappings are kept. Returns changes."""
    cfg = cfg if isinstance(cfg, dict) else {}
    changes = []
    for h, hd in (doc.get('hosts') or {}).items():
        block = cfg.setdefault(h, {})
        for t, spec in (hd.get('slots') or {}).items():
            cur = block.get(t)
            if isinstance(cur, dict) and cur.get('pinned'):
                continue
            if cur != spec:
                changes.append('%s T%s: %s -> %s' % (h, t, cur or '-', spec))
                block[t] = spec
    cfg['_updated'] = {'date': doc.get('updated'), 'source': doc.get('source'),
                       'by': 'dispatch.py models --refresh (pinned slots and "models" mappings kept)'}
    return cfg, changes


def map_model(cfg, host, model, tier, why, source='agent (dispatch.py models --map)'):
    """Record a model -> tier mapping with its evidence. Refuses to overwrite a pinned entry. Returns (cfg, error)."""
    if tier not in (1, 2, 3, 4):
        return cfg, 'tier must be 1-4'
    if not (why or '').strip():
        return cfg, '--why "<evidence>" is required'
    cfg = cfg if isinstance(cfg, dict) else {}
    maps = cfg.setdefault(host, {}).setdefault('models', {})
    key = split_effort(model)[0] if host == 'agy' else model
    old = maps.get(key)
    if isinstance(old, dict) and old.get('pinned'):
        return cfg, '%s %s is pinned by the user (tier %s); not overwritten' % (host, key, old.get('tier'))
    maps[key] = {'tier': tier, 'why': why.strip(), 'source': source, 'date': today(), 'pinned': False}
    return cfg, None


# ---------------------------------------------------------------- upkeep

def upkeep_line(doc, listed, now=None):
    """One line telling the orchestrator to refresh, or '' when the tier file is fresh and every listed model is known."""
    now = now or time.time()
    if not doc:
        return 'MODELS: no tier file (%s): run `dispatch.py models --refresh`.' % tiers_path()
    reasons = []
    age = (now - (doc.get('updated_at') or 0)) / 86400
    if age > STALE_DAYS:
        reasons.append('tier file is %d days old' % age)
    for h, ids in sorted((listed or {}).items()):
        hd = (doc.get('hosts') or {}).get(h)
        if ids is None or hd is None:
            continue
        known = set(hd.get('excluded') or {}) | set(CLAUDE_ALIAS_RANK)
        for base, m in (hd.get('models') or {}).items():
            known |= {base} | set((m.get('variants') or {}).values())
        new = sorted(i for i in ids if i not in known and (split_effort(i)[0] if h == 'agy' else i) not in known)
        if new:
            reasons.append('%s lists unmapped %s' % (h, ', '.join(new[:4]) + (' …' if len(new) > 4 else '')))
        elif hd.get('unmapped'):
            reasons.append('%s has unmapped %s' % (h, ', '.join(hd['unmapped'][:4])))
    if not reasons:
        return ''
    return ('MODELS: %s: run `dispatch.py models --refresh`, then `models --map <host> <model> <tier> --why "<evidence>"` '
            'for what stays unmapped.' % '; '.join(reasons))


def nearest(doc, host, tier, listed, configured=None):
    """A listed model for `tier` when the configured one is not listed: the codex upgrade successor first, then the
    best model of the same tier, then the nearest tier. Returns 'model[:effort]' or None."""
    hd = ((doc or {}).get('hosts') or {}).get(host) or {}
    models = {b: m for b, m in (hd.get('models') or {}).items()
              if listed is None or any(v in listed for v in (m.get('variants') or {}).values())}
    if configured:
        reason = (hd.get('excluded') or {}).get(configured) or ''
        succ = reason[len('superseded by '):] if reason.startswith('superseded by ') else None
        if succ and succ in models:
            models = {succ: models[succ]}
    ranked = _rank(models, tier)
    if not ranked:
        return None
    mid, eff = _variant(host, ranked[0][1], SLOT_EFFORT.get(host, {}).get(str(tier)))
    if listed is not None and mid not in listed:
        mid = next((v for v in ranked[0][1]['variants'].values() if v in listed), mid)
    return mid + (':' + eff if eff else '')


# ---------------------------------------------------------------- outcome evidence

PASS = ('통과',)
PASS_FIXED = ('수정 후 통과',)


def piece_kind(row):
    return row.get('kind') or ('read-only' if row.get('read_only') else 'edit')


def ledger_rows(path, days=90, now=None):
    now = now or time.time()
    rows = []
    try:
        with open(path, encoding='utf-8') as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                try:
                    at = time.mktime(time.strptime(r.get('at') or '', '%Y-%m-%d %H:%M:%S'))
                except ValueError:
                    at = now
                if now - at <= days * 86400:
                    rows.append(r)
    except OSError:
        pass
    return rows


def stats(rows):
    """Per (host, model, kind): runs, done, scope-violation, error, review counts, rework, tokens, cost."""
    reviews = {}
    for r in rows:
        if r.get('type') == 'review':
            reviews[(r.get('out'), r.get('id'))] = r.get('review') or ''
    seen, out = {}, {}
    for r in rows:
        if r.get('type') == 'review':
            continue
        key = (r.get('host'), r.get('model'), piece_kind(r))
        s = out.setdefault(key, {'runs': 0, 'done': 0, 'scope': 0, 'error': 0, 'pass': 0, 'pass_fixed': 0,
                                 'rejected': 0, 'pending': 0, 'rework': 0, 'tokens': 0, 'cost': 0.0})
        s['runs'] += 1
        st = r.get('status')
        if st == 'done':
            s['done'] += 1
        elif st == 'scope-violation' and r.get('scope_v'):  # older rows flagged any change in the folder: not evidence
            s['scope'] += 1
        elif st in ('error', 'timeout'):
            s['error'] += 1
        rv = reviews.get((r.get('out'), r.get('id')), r.get('review') or 'pending')
        if rv.startswith(PASS_FIXED):
            s['pass_fixed'] += 1
        elif rv.startswith(PASS):
            s['pass'] += 1
        elif rv.startswith('반려'):
            s['rejected'] += 1
        else:
            s['pending'] += 1
        tid = (r.get('task'), r.get('id'))
        if r.get('followup') or tid in seen:
            s['rework'] += 1
        seen[tid] = True
        s['tokens'] += int(((r.get('tokens') or {}).get('total')) or 0)
        c = r.get('cost_usd')
        s['cost'] += float(c) if isinstance(c, (int, float)) else 0.0
    return out


def record_score(s):
    """Recent record of one host/model/kind, or None with fewer than 3 reviewed runs:
    (통과 + 0.5 × 수정 후 통과) / reviewed, minus 0.1 per rework and 0.2 per scope-violation or error per run."""
    reviewed = s['pass'] + s['pass_fixed'] + s['rejected']
    if reviewed < 3:
        return None
    base = (s['pass'] + 0.5 * s['pass_fixed']) / reviewed
    return round(base - (0.1 * s['rework'] + 0.2 * (s['scope'] + s['error'])) / max(1, s['runs']), 2)


def stats_table(st):
    lines = ['| 호스트 | 모델 | 조각 종류 | 실행 | done | 범위 위반 | 오류 | 통과 | 수정 후 통과 | 반려 | 미검사 | 재작업 | 토큰 | 비용 | 기록 점수 |',
             '| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |']
    for (h, m, k), s in sorted(st.items(), key=lambda x: tuple(str(v) for v in x[0])):
        sc = record_score(s)
        lines.append('| %s | %s | %s | %d | %d | %d | %d | %d | %d | %d | %d | %d | %s | $%.2f | %s |' % (
            h, m or '(기본)', k, s['runs'], s['done'], s['scope'], s['error'], s['pass'], s['pass_fixed'],
            s['rejected'], s['pending'], s['rework'], f"{s['tokens']:,}", s['cost'], '-' if sc is None else sc))
    return '\n'.join(lines)


def routing_notes(pieces, st, doc):
    """Within a piece's tier, name a host/model with a clearly better recent record for the same kind (>= 0.15)."""
    notes = []
    for p in pieces:
        kind = piece_kind(p)
        mine = record_score(st.get((p.get('host'), p.get('model'), kind)) or {'pass': 0, 'pass_fixed': 0,
                                                                                 'rejected': 0})
        best = None
        for h, hd in ((doc or {}).get('hosts') or {}).items():
            spec = (hd.get('slots') or {}).get(str(p.get('tier')))
            if not spec or h == p.get('host'):
                continue
            m = spec.split(':', 1)[0]
            sc = record_score(st.get((h, m, kind)) or {'pass': 0, 'pass_fixed': 0, 'rejected': 0})
            if sc is not None and (best is None or sc > best[0]):
                best = (sc, h, m)
        if best and (mine is None and best[0] >= 0.8 or mine is not None and best[0] - mine >= 0.15):
            notes.append('ROUTING: %s (%s T%s %s): %s/%s has the better recent record (%.2f vs %s); prefer it '
                         'unless kind or headroom rules it out.' % (p.get('id'), p.get('host'), p.get('tier'), kind,
                                                                    best[1], best[2], best[0],
                                                                    '-' if mine is None else '%.2f' % mine))
    return notes


def tier_table(doc):
    lines = ['| 호스트 | T1 | T2 | T3 | T4 | 미매핑 |', '| --- | --- | --- | --- | --- | --- |']
    for h in sorted((doc or {}).get('hosts') or {}):
        hd = doc['hosts'][h]
        sl = hd.get('slots') or {}
        lines.append('| %s | %s | %s | %s | %s | %s |' % (h, sl.get('1', '-'), sl.get('2', '-'), sl.get('3', '-'),
                                                         sl.get('4', '-'), ', '.join(hd.get('unmapped') or []) or '-'))
    lines += ['', '| 호스트 | 모델 | 티어 | 근거 |', '| --- | --- | --- | --- |']
    for h in sorted((doc or {}).get('hosts') or {}):
        for b, m in sorted(doc['hosts'][h].get('models', {}).items(), key=lambda x: (x[1]['tier'], x[0])):
            lines.append('| %s | %s | T%d | %s |' % (h, b, m['tier'], m['basis']))
    return '\n'.join(lines)
