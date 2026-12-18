"""ACE PreToolUse skill gate for Claude Code, Codex and Antigravity. Prints nothing when fine.

  python -B ace_skill_gate.py [--host claude|codex|antigravity|auto]

A SQL, C# or PowerBuilder change needs the ACE skills loaded in this session first: work plus the language skill (sql, csharp, pb).
A compaction drops the skill text, so skills read before the last compaction do not count.
A change is a fact of the tool call, never the user's words: a written .sql/.cs/PowerBuilder source file (edit tool,
patch or shell write) or a SQL batch that writes (the DB guard's classifier). The 2026-12-04 CPsys chat changed SPs
on the DB and two screens over days without one ACE skill: it began as a question, the edits came as short replies,
and the Stop checks skip small code-behind edits and DB-side changes. This gate has no small-change exception: it
asks once per session even for a small code-behind edit.

The first such attempt per session and missing skill is stopped with the skills to load; a later attempt passes, so
a missed detection never deadlocks. Files inside an ACE plugin folder (ACE development) pass. Blocks with exit code 2
+ stderr (Claude Code, Codex); Antigravity uses ace_ag_pretool.py. ACE_HOOK=off turns it off; its own errors pass.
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

LANG = {'.sql': 'sql', '.cs': 'csharp'}
PB_SOURCE = re.compile(r'\.sr[wudfmasjqp]$', re.I)  # PowerBuilder exported objects (window, user object, DataWindow…)
SHELL_PATH = re.compile(r'[^\s\'"`<>|;]+\.(?:cs|sql|sr[wudfmasjqp])\b', re.I)
# ace_hosts.SHELL_WRITE with PowerBuilder export extensions too (same as PB_SOURCE); only this gate reads PB writes
SHELL_WRITE = re.compile(r'(?:' + ace_hosts.WRITE_VERBS + r')[^\n;|]*\.(?:cs|sql|sr[wudfmasjqp])\b'
                         r'|(?<![0-9])>>?\s*["\']?[^\s&|"\'>]*\.(?:cs|sql|sr[wudfmasjqp])\b', re.I)
WRITE_TOOL = re.compile(r'^(?:Write|Edit|MultiEdit|NotebookEdit)$|write_to_file|replace_file_content|write_file|edit_file', re.I)
MARKER_DIR = os.path.join(tempfile.gettempdir(), 'ace-skill-gate')
WORKER_ENV = ('ACE_DISPATCH_CHILD',)


def lang_of(path):
    ext = os.path.splitext(path)[1].lower()
    return LANG.get(ext) or ('pb' if PB_SOURCE.search(path) else None)


def in_ace(path):
    """ACE's own folder: comply goldens and test fixtures are ACE development, not a target project."""
    d = os.path.dirname(os.path.abspath(path))
    for _ in range(12):
        if ace_hosts.ace_root(d):
            return True
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return False


def changed_paths(name, inp, cwd):
    """Source files this tool call writes: edit tools, patches, and shell writes to .cs/.sql/PowerBuilder sources."""
    paths = []
    if isinstance(inp, dict):
        if WRITE_TOOL.search(name):
            paths += [inp[k] for k in ('file_path', 'TargetFile', 'Path', 'path') if isinstance(inp.get(k), str)]
    text = ' '.join(ace_hosts.strings(inp))
    paths += [f['path'] for f in ace_hosts.patches_in(text) if f.get('path')]
    for m in SHELL_WRITE.finditer(text):
        paths += SHELL_PATH.findall(m.group(0))
    out = []
    for p in paths:
        full = ace_hosts.source_path(p, cwd) if cwd else p
        if lang_of(full) and not in_ace(full):
            out.append(full)
    return out


def needed(data):
    """The ACE skills this tool call needs, from the call alone."""
    name = str(data.get('tool_name') or '')
    inp = data.get('tool_input')
    cwd = data.get('cwd')
    langs = {lang_of(p) for p in changed_paths(name, inp, cwd)}
    try:
        from ace_db_guard import sql_calls, sql_effect
        for query, _, _ in sql_calls(data):
            if isinstance(query, str) and sql_effect(query) == 'write':
                langs.add('sql')
    except Exception:
        pass
    langs.discard(None)
    return ({'work'} | langs) if langs else set()


SKILLS = ('work', 'sql', 'csharp', 'pb', 'erp')


def compacted(d):
    """A compaction record: the skill text read before it is no longer in the conversation."""
    return (d.get('type') == 'system' and d.get('subtype') == 'compact_boundary') or d.get('type') == 'compacted'


def session_skills(records, cwd):
    """ACE skills loaded in this session since its last compaction (Skill tool, or a SKILL.md / reference read)."""
    last = max((i for i, d in enumerate(records) if compacted(d)), default=-1)
    records = records[last + 1:]
    found = set()
    entries = [d for d in records if d.get('type') == 'assistant' and isinstance(d.get('message'), dict)]
    for name, inp in ace_hosts._claude_uses(entries):
        skill = str(inp.get('skill', '')).lower() if name == 'Skill' else ''
        if skill.startswith(('ace:', 'ace/')):
            found.add(skill[4:])
        found |= ace_hosts.skills_in(' '.join(ace_hosts.strings(inp)), cwd)
    for d in records:
        p = d.get('payload')
        if d.get('type') == 'response_item' and isinstance(p, dict):
            call = ace_hosts._codex_call(p)
            if call:
                found |= ace_hosts.skills_in(call[1], cwd)
    return found


def marker(session, skill, kind):
    key = hashlib.sha1(('%s|%s|%s' % (session, skill, kind)).encode('utf-8')).hexdigest()[:16]
    return os.path.join(MARKER_DIR, key)


def prune(now=None):
    import time
    limit = (now or time.time()) - 2 * 86400
    try:
        for name in os.listdir(MARKER_DIR):
            path = os.path.join(MARKER_DIR, name)
            if os.path.getmtime(path) < limit:
                os.remove(path)
    except OSError:
        pass


def reset(session):
    """Forget what this session loaded and was asked: called when its conversation is compacted."""
    for skill in SKILLS:
        for kind in ('loaded', 'asked'):
            try:
                os.remove(marker(session, skill, kind))
            except OSError:
                pass


def touch(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, 'w').close()


def gate(session, need, loaded_of):
    """Block once per session and missing skill; `loaded_of()` is read only when some skill is not yet known loaded."""
    todo = [s for s in sorted(need) if not os.path.exists(marker(session, s, 'loaded'))]
    if not todo:
        return None
    loaded = loaded_of()
    for s in todo:
        if s in loaded:
            touch(marker(session, s, 'loaded'))
    missing = [s for s in todo if s not in loaded and not os.path.exists(marker(session, s, 'asked'))]
    if not missing:
        return None
    prune()
    for s in missing:
        touch(marker(session, s, 'asked'))
    return message(missing)


def message(missing):
    names = ', '.join(missing)
    tools = ', '.join('`ace:%s`' % s for s in missing)
    return ('[ACE] Load the ACE skills before this SQL, C# or PowerBuilder change: %s (Claude Code: Skill %s; Codex '
            'and Antigravity: read skills/<name>/SKILL.md of the installed ACE). Read their lessons and the task reference, write the '
            'work contract, then retry the change.' % (names, tools))


def decide(data, host):
    if any(os.environ.get(k) for k in WORKER_ENV):
        return None  # a dispatch worker reads the ACE folder its brief names
    need = needed(data)
    if not need:
        return None
    path = os.path.expanduser(str(data.get('transcript_path') or ''))
    if not path or not os.path.isfile(path):
        return None
    session = data.get('session_id') or path
    return gate(session, need, lambda: session_skills(ace_hosts.read_jsonl(path), data.get('cwd')))


def decide_antigravity(event):
    import ace_antigravity
    data = ace_antigravity.ag_guard_event(event)
    need = needed(data)
    conv = str(event.get('conversationId') or '')
    if not need or not conv:
        return None
    return gate(conv, need, lambda: set(ace_antigravity.load(event).get('skills') or []))


def main(argv):
    host = argv[argv.index('--host') + 1] if '--host' in argv[:-1] else 'auto'
    reason = None
    try:
        data = json.loads(sys.stdin.buffer.read().decode('utf-8-sig', 'replace') or '{}')
        if isinstance(data, dict) and os.environ.get('ACE_HOOK', '').strip().lower() != 'off':
            reason = decide_antigravity(data) if host == 'antigravity' else decide(data, host)
    except Exception:
        reason = None
    if reason:
        sys.stderr.buffer.write(reason.encode('utf-8'))
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
