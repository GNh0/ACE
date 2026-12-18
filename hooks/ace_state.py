"""ACE work-state save/restore and the session-start context for Claude Code and Codex (ideas from ECC pre:compact / session:start, MIT).

  python -B ace_state.py PreCompact|SessionStart [--host claude|codex]

PreCompact: before the conversation is summarized, writes ~/.claude/ace/state/<folder key>.md with what a summary
  tends to lose: the user's recent requests (verbatim, shortened), files written or edited (newest first), SPs
  created/altered and SQL files touched, and DB definition hashes read in the session.
SessionStart: when that file exists for the same folder and is younger than 3 days, adds it as context (after a
  compaction and in a new session), so the work continues from the user's words, not from the summary alone.
Prints nothing otherwise; never blocks; ACE_HOOK=off turns it off.
"""
import datetime
import hashlib
import json
import os
import re
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import ace_apply_gate  # noqa: E402
import ace_hosts  # noqa: E402
import ace_hints  # noqa: E402

STATE_DIR = os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'state')
MAX_AGE = datetime.timedelta(days=3)
# The definition hash in a SQL result: an `H` or `DBHASH` column (sql verify-report.md), 16-64 hex digits.
HASH = re.compile(r'\\*"(?:H|DBHASH)\\*"\s*:\s*\\*"([0-9A-Fa-f]{16,64})(?![0-9A-Fa-f])')
# The procedure the hash query reads: OBJECT_ID('…') or the canonical `WHERE A.NAME = '…'`.
HASH_OBJECT = re.compile(r"OBJECT_ID\s*\(\s*N?'([^']+)'|\bNAME\s*=\s*N?'([^']+)'", re.I)


def key_of(cwd):
    return hashlib.sha1(os.path.normcase(os.path.abspath(cwd or '.')).encode('utf-8')).hexdigest()[:12]


def user_texts(records):
    return [t for d in records if (t := ace_hosts.user_message(d).strip())]


def tool_uses(records):
    for d in records:
        if d.get('type') == 'assistant' and isinstance(d.get('message'), dict):
            for x in d['message'].get('content') or []:
                if isinstance(x, dict) and x.get('type') == 'tool_use' and isinstance(x.get('input'), dict):
                    yield x.get('name') or '', x['input'], x.get('id')
        elif d.get('type') == 'response_item' and isinstance(d.get('payload'), dict):
            call = ace_hosts._codex_call(d['payload'])
            if call:
                yield call[0], {'text': call[1]}, None


def results_by_id(records):
    res = {}
    for d in records:
        c = d.get('message', {}).get('content') if d.get('type') == 'user' and isinstance(d.get('message'), dict) else None
        for x in c if isinstance(c, list) else []:
            if isinstance(x, dict) and x.get('type') == 'tool_result':
                res[x.get('tool_use_id')] = json.dumps(x.get('content'), ensure_ascii=False)
    return res


def build(records, cwd):
    users = user_texts(records)
    files, procs, hashes = [], [], []
    res = results_by_id(records)
    for name, inp, tid in tool_uses(records):
        p = inp.get('file_path') or ''
        if name in ('Write', 'Edit', 'MultiEdit') and p:
            files.append(p)
        for f in ace_hosts.patches_in(inp.get('text', '')) if 'text' in inp else []:
            if f.get('path'):
                files.append(f['path'])
        if ace_hosts.SQL_TOOLS.search(name) or ace_hosts.SHELL_SQL.search(json.dumps(inp)):
            q = ' '.join(ace_hosts.strings(inp))
            procs += sorted(ace_apply_gate.targets(q))
            if re.search(r'HASHBYTES', q, re.I):
                objs = [a or b for a, b in HASH_OBJECT.findall(q)]
                hs = HASH.findall(res.get(tid, ''))
                if objs and hs:
                    hashes.append('%s = %s' % (objs[0], hs[-1].upper()))
    return render(cwd, users, files, procs, hashes)


def render(cwd, users, files, procs, hashes=(), host=''):
    """The work-state file every host writes (Claude Code and Codex at PreCompact, Antigravity at Stop)."""
    uniq = lambda xs: list(dict.fromkeys(reversed(xs)))  # newest first, no repeats
    stamp = datetime.datetime.now().strftime('%Y-%m-%d %H:%M') + (', ' + host if host else '')
    lines = ['# ACE work state (%s)' % stamp, '', 'Folder: %s' % cwd, '',
             '## Recent user requests (newest last)', '']
    lines += ['- ' + ' '.join(u.split())[:300] for u in users[-8:]] or ['- None']
    lines += ['', '## Written or edited files (newest first)', ''] + (['- ' + f for f in uniq(files)[:25]] or ['- None'])
    lines += ['', '## SPs created or updated in the database', ''] + (['- ' + p for p in uniq(procs)[:15]] or ['- None'])
    latest = {}
    for h in reversed(hashes):  # 같은 SP는 마지막으로 본 해시 하나만
        latest.setdefault(h.split(' = ')[0].lower(), h)
    lines += ['', '## Last observed SP definition hashes', ''] + (['- ' + h for h in list(latest.values())[:15]] or ['- None'])
    lines += ['', 'Check the live definition hash again before applying a change.']
    return '\n'.join(lines) + '\n'


LESSONS_DIR = os.environ.get('ACE_LESSONS_DIR') or os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'lessons')
LESSON_LIMIT = 10


def lessons_notice():
    """compound.md Promotion: more than 10 local entries -> propose a cleanup at the end of an answer, once."""
    crowded = []
    try:
        names = sorted(n for n in os.listdir(LESSONS_DIR) if n.lower().endswith('.md'))
    except OSError:
        return ''
    for name in names:
        try:
            with open(os.path.join(LESSONS_DIR, name), encoding='utf-8-sig') as f:
                count = sum(1 for line in f if line.startswith(('## ', '### ')))  # one heading per entry
        except (OSError, UnicodeError):
            continue
        if count > LESSON_LIMIT:
            crowded.append('%s (%d)' % (name, count))
    if not crowded:
        return ''
    return ('\nLocal lessons over %d entries: %s. Propose a cleanup at the end of one answer (work compound.md '
            'Promotion); do nothing until the user asks.' % (LESSON_LIMIT, ', '.join(crowded)))


def bootstrap(cwd):
    path = os.path.join(STATE_DIR, key_of(cwd) + '.md')
    try:
        age = datetime.datetime.now() - datetime.datetime.fromtimestamp(os.path.getmtime(path))
    except OSError:
        return ace_hints.bootstrap_text()
    if age <= MAX_AGE:
        return ace_hints.bootstrap_text() + '\nRead %s only when resuming that work.' % path
    return ace_hints.bootstrap_text()


def main(argv):
    event = next((a for a in argv if a in ('PreCompact', 'SessionStart')), '')
    try:
        data = json.loads(sys.stdin.buffer.read().decode('utf-8-sig', 'replace') or '{}')
        if not isinstance(data, dict) or os.environ.get('ACE_HOOK', '').strip().lower() == 'off':
            return 0
        event = event or str(data.get('hook_event_name') or '')
        cwd = data.get('cwd') or os.getcwd()
        path = os.path.join(STATE_DIR, key_of(cwd) + '.md')
        if event == 'PreCompact':
            import ace_skill_gate
            ace_skill_gate.reset(data.get('session_id') or os.path.expanduser(str(data.get('transcript_path') or '')))
            tp = os.path.expanduser(str(data.get('transcript_path') or ''))
            if tp and os.path.isfile(tp):
                os.makedirs(STATE_DIR, exist_ok=True)
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(build(ace_hosts.read_jsonl(tp), cwd))
        elif event == 'SessionStart':
            context = bootstrap(cwd) + lessons_notice()
            out = {'hookSpecificOutput': {'hookEventName': 'SessionStart', 'additionalContext': context}}
            sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode('utf-8'))
    except Exception:
        return 0
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
