"""ACE PreToolUse gate for Claude Code, Codex and Antigravity (idea from ECC gateguard, MIT). Prints nothing when fine.

  python -B ace_apply_gate.py [--host claude|codex|antigravity|auto]

Stops the first attempt in a turn to CREATE/ALTER a real stored procedure (not a #temp proc) unless the
current DB definition was checked first: an earlier query in this turn read its hash or definition
(HASHBYTES / OBJECT_DEFINITION / sp_helptext / sql_modules naming the SP), or the apply batch itself is
guarded (HASHBYTES compared in an IF that RETURNs, RAISERRORs or THROWs). The user edits the same SPs from
other tools, so an unchecked ALTER can overwrite their work. A second attempt for the same SP in the same
turn passes, so the gate never deadlocks. Blocks with exit code 2 + stderr (understood by Claude Code and Codex; Antigravity uses its adapter).
ACE_HOOK=off turns it off; never blocks on its own errors.
"""
import hashlib
import json
import os
import re
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import ace_hosts  # noqa: E402
from ace_db_guard import sql_calls  # noqa: E402

APPLY = re.compile(r'\b(?:CREATE|ALTER)\s+(?:OR\s+ALTER\s+)?PROC(?:EDURE)?\s+(?!#)([\w\[\]\.]+)', re.I)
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


def checked_before(name, queries):
    return any(READ_DEF.search(q) and re.search(re.escape(name), q, re.I) for q in queries)


def guarded(q):
    return bool(re.search(r'HASHBYTES', q, re.I) and GUARD.search(q))


def marker(transcript, name, turn_key):
    key = hashlib.sha1(('%s|%s|%s' % (transcript, name, turn_key)).encode('utf-8')).hexdigest()[:16]
    return os.path.join(tempfile.gettempdir(), 'ace-apply-gate', key)


def decide(data, host):
    names = pending_targets(data)
    if not names:
        return None
    path = os.path.expanduser(str(data.get('transcript_path') or ''))
    records = ace_hosts.read_jsonl(path) if path and os.path.isfile(path) else []
    if host == 'auto':
        host = ace_hosts.detect_host(records) if records else 'claude'
    turn = (ace_hosts.codex_turn if host == 'codex' else ace_hosts.claude_turn)(records, data) if records else None
    queries = turn.db if turn else []
    todo = [n for n in sorted(names) if not checked_before(n, queries)]
    if not todo:
        return None
    turn_key = data.get('turn_id') or len(records)
    first = first_attempts(todo, lambda n: marker(path, n, turn_key if host == 'codex' else _claude_turn_start(records)))
    return message(first) if first else None


def message(first):
    return ('[ACE] Before applying %s, read the current definition hash and compare it to the source used for this '
            'edit. If it changed elsewhere, read and merge the current definition first. A guarded batch can '
            'also compare the expected hash and return on a mismatch.' % ', '.join(first))


def pending_targets(data):
    return set().union(*(targets(q) for q, _, _ in sql_calls(data) if isinstance(q, str) and not guarded(q)))


def first_attempts(todo, key_of):
    first = []
    for n in todo:
        m = key_of(n)
        if not os.path.exists(m):
            os.makedirs(os.path.dirname(m), exist_ok=True)
            open(m, 'w').close()
            first.append(n)
    return first


def decide_antigravity(event):
    """Antigravity: this turn's earlier SQL comes from the state ace_stop_check's PostToolUse keeps."""
    import ace_antigravity
    state = ace_antigravity.current_request(event, ace_antigravity.load(event))
    names = pending_targets(ace_antigravity.ag_guard_event(event))
    if not names:
        return None
    todo = [n for n in sorted(names) if not checked_before(n, state.get('db') or [])]
    conv = str(event.get('conversationId') or '')
    first = first_attempts(todo, lambda n: marker(conv, n, state.get('turn', '')))
    return message(first) if first else None


def _claude_turn_start(records):
    """Index of the last real user message: one gate per SP per user turn."""
    idx = 0
    for i, d in enumerate(records):
        if d.get('type') == 'user' and isinstance(d.get('message'), dict) and ace_hosts._claude_real_user(d):
            idx = i
    return idx


def main(argv):
    host = argv[argv.index('--host') + 1] if '--host' in argv[:-1] else 'auto'
    reason = None
    try:
        data = json.loads(sys.stdin.buffer.read().decode('utf-8-sig', 'replace') or '{}')
        if isinstance(data, dict) and os.environ.get('ACE_HOOK', '').strip().lower() != 'off':
            reason = decide_antigravity(data) if host == 'antigravity' else decide(data, host)
    except Exception:
        reason = None
    if host == 'antigravity':  # a block is {"decision": "deny"}; a pass is "ask" (normal permission flow)
        import ace_antigravity
        sys.stdout.write(ace_antigravity.ag_answer(reason))
        return 0
    if reason:
        sys.stderr.buffer.write(reason.encode('utf-8'))
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
