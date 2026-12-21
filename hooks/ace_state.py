"""Save compacted work state and supply session context (ECC pre:compact / session:start, MIT)."""
import sys
import ace_io

ace_io.exit_if_off(__name__)

import json
import re
import os
import datetime

STATE_DIR = os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'state')
MAX_AGE = datetime.timedelta(days=3)
# The definition hash in a SQL result: an `H` or `DBHASH` column (sql verify.md), 16-64 hex digits.
HASH = re.compile(r'\\*"(?:H|DBHASH)\\*"\s*:\s*\\*"([0-9A-Fa-f]{16,64})(?![0-9A-Fa-f])')
# The procedure the hash query reads: OBJECT_ID('…') or the canonical `WHERE A.NAME = '…'`.
HASH_OBJECT = re.compile(r"OBJECT_ID\s*\(\s*N?'([^']+)'|\bNAME\s*=\s*N?'([^']+)'", re.I)


def key_of(cwd):
    import hashlib
    return hashlib.sha1(os.path.normcase(os.path.abspath(cwd or '.')).encode('utf-8')).hexdigest()[:12]


def build(records, cwd):
    import ace_hosts
    users = [t for d in records if (t := ace_hosts.user_message(d).strip())]
    files, procs, hashes = [], [], []
    calls, res = [], {}
    for c in ace_hosts.events(records):
        if isinstance(c, ace_hosts.Call):
            calls.append(c)
        elif not c.codex:
            res[c.id] = json.dumps(c.raw, ensure_ascii=False)
    for c in calls:
        name, inp, tid = (c.name, {'text': c.text}, None) if c.codex else (c.name, c.inp, c.id)
        p = inp.get('file_path') or ''
        if name in ('Write', 'Edit', 'MultiEdit') and p:
            files.append(p)
        for f in ace_hosts.patches_in(inp.get('text', '')) if 'text' in inp else []:
            if f.get('path'):
                files.append(f['path'])
        if ace_hosts.SQL_TOOLS.search(name) or ace_hosts.SHELL_SQL.search(json.dumps(inp)):
            q = ' '.join(ace_hosts.strings(inp))
            import ace_apply_gate
            procs += sorted(ace_apply_gate.targets(q))
            if re.search(r'HASHBYTES', q, re.I):
                objs = [a or b for a, b in HASH_OBJECT.findall(q)]
                hs = HASH.findall(res.get(tid, ''))
                if objs and hs:
                    hashes.append('%s = %s' % (objs[0], hs[-1].upper()))
    return render(cwd, users, files, procs, hashes)


def render(cwd, users, files, procs, hashes=(), host=''):
    uniq = lambda xs: list(dict.fromkeys(reversed(xs)))  # newest first, no repeats
    stamp = datetime.datetime.now().strftime('%Y-%m-%d %H:%M') + (', ' + host if host else '')
    latest = {}
    for h in reversed(hashes):  # 같은 SP는 마지막으로 본 해시 하나만
        latest.setdefault(h.split(' = ')[0].lower(), h)
    sections = [
        ('Recent user requests (newest last)', [' '.join(u.split())[:300] for u in users[-8:]]),
        ('Attempted file edits (newest first; verify outcomes)', uniq(files)[:25]),
        ('Attempted procedure changes (verify outcomes)', uniq(procs)[:15]),
        ('Last observed SP definition hashes', list(latest.values())[:15]),
    ]
    lines = ['# ACE work state (%s)' % stamp, '', 'Folder: %s' % cwd]
    for heading, rows in sections:
        lines += ['', '## ' + heading, ''] + ['- ' + x for x in rows or ['None']]
    lines += ['', 'Check the live definition hash again before applying a change.']
    return '\n'.join(lines) + '\n'


def bootstrap(cwd):
    import ace_hints
    text = ace_hints.bootstrap_text()
    if cwd:
        path = os.path.join(STATE_DIR, key_of(cwd) + '.md')
        try:
            if datetime.datetime.now() - datetime.datetime.fromtimestamp(os.path.getmtime(path)) <= MAX_AGE:
                text += '\nRead %s only when resuming that work.' % path
        except OSError:
            pass
    return text


def main(argv):
    event = next((a for a in argv if a in ('PreCompact', 'SessionStart')), '')
    try:
        data = ace_io.event()
        event = event or str(data.get('hook_event_name') or '')
        cwd = data.get('cwd') or os.getcwd()
        if event == 'PreCompact':
            import ace_hosts
            import ace_skill_gate
            ace_skill_gate.reset(data.get('session_id') or os.path.expanduser(str(data.get('transcript_path') or '')))
            tp = os.path.expanduser(str(data.get('transcript_path') or ''))
            if tp and os.path.isfile(tp):
                os.makedirs(STATE_DIR, exist_ok=True)
                path = os.path.join(STATE_DIR, key_of(cwd) + '.md')
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(build(ace_hosts.read_jsonl(tp), cwd))
        elif event == 'SessionStart':
            ace_io.context(event, bootstrap(cwd))
    except Exception:
        return 0
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
