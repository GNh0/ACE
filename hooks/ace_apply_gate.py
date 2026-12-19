"""Check SP definitions once per procedure and turn (ECC gateguard, MIT)."""
import sys
import ace_io

ace_io.exit_if_off(__name__, 'gate')

import os
import re
import ace_hosts
from ace_db_guard import batches, sql_calls, tokens, unquote

APPLY = re.compile(r'\b(?:ALTER|CREATE\s+OR\s+ALTER|DROP)\s+PROC(?:EDURE)?\s+(?:IF\s+EXISTS\s+)?(?!#)([\w\[\]\.]+)',
                   re.I)
DYNAMIC = re.compile(r"N?'ALTER'", re.I)
OBJ = re.compile(r"OBJECT_ID\s*\(\s*N?'([^']+)'", re.I)
READ_DEF = re.compile(r'HASHBYTES|OBJECT_DEFINITION|sp_helptext|sql_modules', re.I)
GUARD = re.compile(r'\bIF\b[^;]*?<>[\s\S]{0,400}?\b(RETURN|RAISERROR|THROW)\b', re.I)


def short(name):
    return name.replace('[', '').replace(']', '').split('.')[-1].lower()


def targets(q):
    """SP names this batch creates or alters (empty when it does not apply a real SP)."""
    names = {short(m.group(1)) for m in APPLY.finditer(q)}
    if not names and DYNAMIC.search(q) and re.search(r'\bEXEC(UTE)?\s*\(', q, re.I):
        names = {short(n) for n in OBJ.findall(q)}
    return {n for n in names if n and not n.startswith('#')}


def checked_names(runs):
    # SQL comments and substrings of longer identifiers are not definition checks.
    for run in runs:
        query = run.get('query') or ''
        if run.get('ok') is not True or not READ_DEF.search(query):
            continue
        try:
            parts = [token for batch in batches(tokens(query, strict=False)) for token in batch]
        except ValueError:
            continue
        if not any(READ_DEF.fullmatch(v.strip('[]"')) for k, v in parts if k in ('word', 'identifier')):
            continue
        for kind, value in parts:
            if kind == 'string':
                value = unquote(value).strip()
            if kind in ('string', 'identifier', 'word'):
                yield short(value.strip('"'))


def check(names, runs, session, turn):
    todo = sorted(names.difference(checked_names(runs)))
    if todo:
        first = first_attempts(todo, lambda n: marker(session, n, turn))
        if first:
            return message(first)


MARKER_DIR = None


def folder():
    return ace_io.marker_dir(MARKER_DIR, 'ace-apply-gate')


def marker(*parts):
    return ace_io.marker(folder(), *parts)


def decide(data, host):
    names = pending_targets(data)
    if not names:
        return None
    path = os.path.expanduser(str(data.get('transcript_path') or ''))
    records = []
    cache = data if isinstance(data, ace_io.Event) else ace_io.Event(data)
    turn_id = data.get('turn_id')
    if path and os.path.isfile(path):
        # Codex may anchor the turn before the last user message. Require its task boundary.
        tail = cache.records or []
        complete = host == 'claude' or (host == 'codex' and turn_id and data.get('cwd') and any(
            d.get('type') == 'event_msg' and isinstance(d.get('payload'), dict)
            and d['payload'].get('type') == 'task_started' and d['payload'].get('turn_id') == turn_id for d in tail))
        records = tail if complete and cache.turn_pos is not None else ace_io.transcript(cache, path)
    if host == 'auto':
        host = ace_hosts.detect_host(records) if records else 'claude'
    build = ace_hosts.codex_turn if host == 'codex' else ace_hosts.claude_turn
    runs = build(records, data, db_only=True).db_runs if records else []
    key = turn_id if host == 'codex' else None
    if not key:
        key = 'byte:%d' % cache.turn_pos if cache.turn_pos is not None else _turn_start(records)
    return check(names, runs, path, key)


def message(first):
    return '[ACE] Missing definition check for %s. Compare hashes per sql/references/verify.md.' % ', '.join(first)


def pending_targets(data):
    return {n for q, _, _ in sql_calls(data) if isinstance(q, str)
            and not (re.search(r'HASHBYTES', q, re.I) and GUARD.search(q)) for n in targets(q)}


def first_attempts(todo, key_of):
    ace_io.prune(folder(), 1)
    first = []
    for n in todo:
        m = key_of(n)
        if not os.path.exists(m):
            ace_io.touch(m)
            first.append(n)
    return first


def decide_antigravity(event, data=None):
    """Antigravity: this turn's earlier SQL comes from the state ace_stop_check's PostToolUse keeps."""
    import ace_antigravity
    names = pending_targets(data or ace_antigravity.ag_guard_event(event))
    if not names:
        return None
    state = ace_antigravity.current_request(event, ace_antigravity.load(event))
    return check(names, state.get('db_runs') or [], str(event.get('conversationId') or ''), state.get('turn', ''))


def _turn_start(records):
    """Index of the last real user message (Claude or Codex record): one gate per SP per user turn."""
    idx = 0
    for i, d in enumerate(records):
        if ace_hosts.user_message(d).strip():
            idx = i
    return idx


def main(argv):
    return ace_io.gate_main(argv, decide, decide_antigravity, ag_json=True)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
