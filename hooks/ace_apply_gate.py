"""Check SP definitions once per procedure and turn (ECC gateguard, MIT)."""
import sys
import ace_io

if __name__ == '__main__' and ace_io.disabled():
    raise SystemExit(ace_io.decision(None, ace_io.host(sys.argv) == 'antigravity'))

import os
import re
import ace_hosts
from ace_db_guard import sql_calls, tokens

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
        parts = tokens(query, strict=False)
        if not any(READ_DEF.fullmatch(v.strip('[]"')) for k, v in parts if k in ('word', 'identifier')):
            continue
        for kind, value in parts:
            if kind == 'string':
                value = value[value.index("'") + 1:-1]  # also N'dbo.[SP_NAME]'
            if kind in ('string', 'identifier', 'word'):
                yield short(value.strip('"'))


def check(names, runs, session, turn):
    todo = sorted(names.difference(checked_names(runs)))
    if todo:
        first = first_attempts(todo, lambda n: marker(session, n, turn))
        if first:
            return message(first)


def guarded(q):
    return bool(re.search(r'HASHBYTES', q, re.I) and GUARD.search(q))


MARKER_DIR = None
MARKER_DAYS = 1


def marker(*parts):
    return ace_io.marker(ace_io.marker_dir(MARKER_DIR, 'ace-apply-gate'), *parts)


def decide(data, host):
    names = pending_targets(data)
    if not names:
        return None
    path = os.path.expanduser(str(data.get('transcript_path') or ''))
    records = ace_io.transcript(data, path) if path and os.path.isfile(path) else []
    if host == 'auto':
        host = ace_hosts.detect_host(records) if records else 'claude'
    build = ace_hosts.codex_turn if host == 'codex' else ace_hosts.claude_turn
    runs = build(records, data, db_only=True).db_runs if records else []
    key = data.get('turn_id') if host == 'codex' else None
    return check(names, runs, path, key or _turn_start(records))


def message(first):
    return '[ACE] Missing definition check for %s. Compare hashes per sql/references/verify.md.' % ', '.join(first)


def pending_targets(data):
    return set().union(*(targets(q) for q, _, _ in sql_calls(data) if isinstance(q, str) and not guarded(q)))


def first_attempts(todo, key_of):
    ace_io.prune(ace_io.marker_dir(MARKER_DIR, 'ace-apply-gate'), MARKER_DAYS)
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
