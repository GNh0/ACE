"""ACE PreToolUse gate for Claude Code, Codex and Antigravity (idea from ECC gateguard, MIT). Prints nothing when fine.

  python -B ace_apply_gate.py [--host claude|codex|antigravity|auto]

Stops attempts to CREATE/ALTER a real stored procedure (not a #temp proc) unless the
current DB definition was checked first: an earlier query in this turn read its hash or definition
(HASHBYTES / OBJECT_DEFINITION / sp_helptext / sql_modules naming the SP), or the apply batch itself is
guarded (HASHBYTES compared in an IF that RETURNs, RAISERRORs or THROWs). The user edits the same SPs from
other tools, so an unchecked ALTER can overwrite their work. Retrying does not waive the check.
Blocks with exit code 2 + stderr (understood by both hosts).
ACE_HOOK=off turns it off; never blocks on its own errors.
"""
import json
import os
import re
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import ace_hosts  # noqa: E402
from ace_db_guard import NAME, dynamic_sql, sql_calls, sql_effect, tokens  # noqa: E402

APPLY = re.compile(r'\b(?:CREATE|ALTER)\s+(?:OR\s+ALTER\s+)?PROC(?:EDURE)?\s+(' + NAME + ')', re.I)
OBJ = re.compile(r"(?:OBJECT_ID\s*\(\s*|\bEXEC(?:UTE)?\s+(?:(?:SYS|DBO)\s*\.\s*)?SP_HELPTEXT\s+)"
                 r"N?'([\w.\[\]]+)'", re.I)
READ_DEF = re.compile(r'HASHBYTES|OBJECT_DEFINITION|sp_helptext|sql_modules', re.I)
GUARD = re.compile(r"IF ISNULL \( HASHBYTES \( N?'SHA2_256' , OBJECT_DEFINITION \( OBJECT_ID "
                   r"\( N?'([\w.\[\]]+)' \) \) \) , 0x[0-9a-f]* \) < > 0x[0-9a-f]{64} "
                   r"(?:RETURN|THROW \d+ , N?'(?:''|[^'])*' , \d+) ; ", re.I)


def short(name):
    return name.split('.')[-1].strip(' []"').lower()


def targets(q):
    """SP names this batch creates or alters (empty when it does not apply a real SP)."""
    return {short(name) for name in qualified_targets(q)}


def qualified_targets(q):
    parts = tokens(q, strict=False)
    safe = ' '.join('?' if k == 'string' else v for k, v in parts)
    names = {m[1] for m in APPLY.finditer(safe)}
    for i, (kind, word) in enumerate(parts):
        if kind != 'word' or word.upper() not in ('EXEC', 'EXECUTE'):
            continue
        tail = parts[i:]
        end = next((i for i, p in enumerate(tail) if p == ('symbol', ';')), len(tail))
        nested = dynamic_sql(' '.join(v for _, v in tail[:end]))
        if nested:
            ddl = ' '.join('?' if k == 'string' else v for k, v in tokens(nested, strict=False))
            names.update(n[1] for n in APPLY.finditer(ddl))
    return {n for n in names if short(n) and not short(n).startswith('#')}


def checked_before(name, queries):
    for q in queries:
        try:
            if sql_effect(q) != 'read':
                continue
        except ValueError:
            continue
        part = tokens(q)
        source = ' '.join(v for _, v in part)
        safe = ' '.join('?' if k == 'string' else v for k, v in part)
        if READ_DEF.search(safe) and (any(short(obj) == name for obj in OBJ.findall(source)) or
                                      re.search(r'\b(?:sys\s*\.\s*)?sql_modules\b', source, re.I)
                                      and re.search(r"'\[?(?:\w+\.)?" + re.escape(name) + r"\]?'", source, re.I)):
            return True
    return False


def guarded(q):
    source = ' '.join(v for _, v in tokens(q, strict=False))
    match = GUARD.match(source)
    if not match:
        return False
    tail = source[match.end():].removesuffix(' ;')
    nested = dynamic_sql(tail)
    if not nested:
        return False

    def normalize(name):
        return re.sub(r'[\s\[\]"]', '', name).casefold()

    return {normalize(n) for n in qualified_targets(nested)} == {normalize(match[1])}


def decide(data, host):
    names = pending_targets(data)
    if not names:
        return None
    path = os.path.expanduser(str(data.get('transcript_path') or ''))
    records = ace_hosts.read_jsonl(path) if path and os.path.isfile(path) else []
    if host == 'auto':
        host = ace_hosts.detect_host(records) if records else 'claude'
    turn = (ace_hosts.codex_turn if host == 'codex' else ace_hosts.claude_turn)(records, data) if records else None
    queries = [r['query'] for r in getattr(turn, 'db_runs', ()) if r.get('ok') is True]
    todo = first_attempts([n for n in sorted(names) if not checked_before(n, queries)], None)
    return message(todo) if todo else None


def message(first):
    return ('[ACE] Before applying %s, read the current definition hash and compare it to the source used for this '
            'edit. If it changed elsewhere, read and merge the current definition first. A guarded batch can '
            'also compare the expected hash and return on a mismatch.' % ', '.join(first))


def pending_targets(data):
    return set().union(*(targets(q) for q, _, _ in sql_calls(data) if isinstance(q, str) and not guarded(q)))


def first_attempts(todo, key_of=None):
    """Retain compatibility with callers that supplied an attempt-marker callback."""
    return todo


def decide_antigravity(event):
    """Antigravity: this turn's earlier SQL comes from the state ace_stop_check's PostToolUse keeps."""
    import ace_antigravity
    state = ace_antigravity.current_request(event, ace_antigravity.load(event))
    names = pending_targets(ace_antigravity.ag_guard_event(event))
    if not names:
        return None
    runs = state.get('db_runs')
    queries = ([r['query'] for r in runs if r.get('ok') is True] if isinstance(runs, list)
               else state.get('db') or [])
    todo = [n for n in sorted(names) if not checked_before(n, queries)]
    todo = first_attempts(todo, None)
    return message(todo) if todo else None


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
