"""Ask once per missing skill per session, including small edits."""
import sys
import ace_io

if __name__ == '__main__' and ace_io.disabled():
    raise SystemExit(ace_io.decision(None, False))

import os
import re
import ace_hosts

LANG = {'.sql': 'sql', '.cs': 'csharp'}
PB_SOURCE = re.compile(r'\.sr[wudfmasjqp]$', re.I)  # PowerBuilder exported objects (window, user object, DataWindow…)
SHELL_PATH = re.compile(r'[^\s\'"`<>|;]+\.(?:cs|sql|sr[wudfmasjqp])\b', re.I)
# ace_hosts.SHELL_WRITE with PowerBuilder export extensions too (same as PB_SOURCE); only this gate reads PB writes
SHELL_WRITE = re.compile(r'(?:' + ace_hosts.WRITE_VERBS + r')[^\n;|]*\.(?:cs|sql|sr[wudfmasjqp])\b'
                         r'|(?<![0-9])>>?\s*["\']?[^\s&|"\'>]*\.(?:cs|sql|sr[wudfmasjqp])\b', re.I)
WRITE_TOOL = re.compile(r'^(?:Write|Edit|MultiEdit|NotebookEdit)$|write_to_file|replace_file_content|write_file|edit_file', re.I)
MARKER_DIR = None
WORKER_ENV = ('ACE_DISPATCH_CHILD',)


def lang_of(path):
    ext = os.path.splitext(path)[1].lower()
    return LANG.get(ext) or ('pb' if PB_SOURCE.search(path) else None)


def in_ace(path, roots):
    """ACE's own folder: comply goldens and test fixtures are ACE development, not a target project."""
    d = os.path.dirname(os.path.abspath(path))
    for _ in range(12):
        if d not in roots:
            roots[d] = ace_hosts.ace_root(d)
        if roots[d]:
            return True
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return False


def changed_paths(name, inp, cwd):
    paths = []
    if isinstance(inp, dict):
        if WRITE_TOOL.search(name):
            paths += [inp[k] for k in ('file_path', 'TargetFile', 'Path', 'path') if isinstance(inp.get(k), str)]
    text = ' '.join(ace_hosts.strings(inp))
    paths += [f['path'] for f in ace_hosts.patches_in(text) if f.get('path')]
    for m in SHELL_WRITE.finditer(text):
        paths += SHELL_PATH.findall(m.group(0))
    out, roots = [], {}
    for p in paths:
        full = ace_hosts.source_path(p, cwd) if cwd else p
        if lang_of(full) and not in_ace(full, roots):
            out.append(full)
    return out


def needed(data):
    name = str(data.get('tool_name') or '')
    inp = data.get('tool_input')
    cwd = data.get('cwd')
    langs = {lang_of(p) for p in changed_paths(name, inp, cwd)}
    if ace_hosts.may_query(name):
        try:
            from ace_db_guard import sql_calls, sql_effect
            for query, target, _ in sql_calls(data):
                if isinstance(query, str) and (getattr(target, 'effect', None) or sql_effect(query)) == 'write':
                    langs.add('sql')
        except Exception:
            pass
    langs.discard(None)
    return ({'work'} | langs) if langs else set()


SKILLS = ace_io.SKILLS


def compacted(d):
    """A compaction record: the skill text read before it is no longer in the conversation."""
    return (d.get('type') == 'system' and d.get('subtype') == 'compact_boundary') or d.get('type') == 'compacted'


def session_skills(records, cwd):
    """ACE skills loaded in this session since its last compaction (Skill tool, or a SKILL.md / reference read)."""
    last = max((i for i, d in enumerate(records) if compacted(d)), default=-1)
    found, roots = set(), {}
    for call in ace_hosts.events(records, last + 1, results=False):
        if isinstance(call, ace_hosts.Call):
            found |= ace_hosts.call_skills(call, cwd, roots)
    return found


def marker(*parts):
    return ace_io.marker(ace_io.marker_dir(MARKER_DIR, 'ace-skill-gate'), *parts)


def reset(session):
    """Forget what this session loaded and was asked: called when its conversation is compacted."""
    for skill in SKILLS:
        for kind in ('loaded', 'asked'):
            try:
                os.remove(marker(session, skill, kind))
            except OSError:
                pass


def gate(session, need, loaded_of):
    """Block once per session and missing skill; `loaded_of()` is read only when some skill is not yet known loaded."""
    todo = [s for s in sorted(need) if not os.path.exists(marker(session, s, 'loaded'))]
    if not todo:
        return None
    loaded = loaded_of()
    for s in todo:
        if s in loaded:
            ace_io.touch(marker(session, s, 'loaded'))
    missing = [s for s in todo if s not in loaded and not os.path.exists(marker(session, s, 'asked'))]
    if not missing:
        return None
    ace_io.prune(ace_io.marker_dir(MARKER_DIR, 'ace-skill-gate'), 2)
    for s in missing:
        ace_io.touch(marker(session, s, 'asked'))
    return message(missing)


def message(missing):
    return '[ACE] SQL, C# or PowerBuilder change: read missing skills/<name>/SKILL.md: ' + ', '.join(missing)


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
    return gate(session, need, lambda: session_skills(ace_io.transcript(data, path), data.get('cwd')))


def decide_antigravity(event, data=None):
    import ace_antigravity
    need = needed(data or ace_antigravity.ag_guard_event(event))
    conv = str(event.get('conversationId') or '')
    if not need or not conv:
        return None
    return gate(conv, need, lambda: set(ace_antigravity.load(event).get('skills') or []))


def main(argv):
    return ace_io.gate_main(argv, decide, decide_antigravity)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
