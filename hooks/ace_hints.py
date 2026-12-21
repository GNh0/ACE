"""Shared ACE bootstrap and conditional context hints. These hooks never block."""
import sys
import ace_io

ace_io.exit_if_off(__name__)

import json
import re
import os

BOOTSTRAP = (
    '[ACE] Precedence: user instruction in this conversation > recorded corrections > SQL layout and fixed SAVE rules '
    '(SQL only) > same-role target siblings > other ACE rules and examples > general habits.\n'
    'Reply to the user in Korean.\n'
    'Use work before any change or data-fix text; sql, csharp or pb by language; erp only for framework projects '
    'in the local profile.'
)
DIRECT = ('[ACE] Apply-direct: %s (work/references/db-modes.md). Text-only requests stay text only. '
          'For requested runs: no apply question, no search for a test DB; hash check before ALTER; write checks still roll back.')


def direct_dbs():
    try:
        ace = os.path.join(os.path.expanduser('~'), '.claude', 'ace')
        with open(os.environ.get('ACE_CONFIG') or os.path.join(ace, 'config.json'), encoding='utf-8-sig') as f:
            cfg = json.load(f)
        direct = cfg.get('direct_db')
        if not isinstance(direct, (list, dict)) or not direct:
            return []
        import ace_db_guard as guard
        keys = guard.protected_keys(cfg)
        conns, aliases = guard.registry(os.environ.get('ACE_DBHUB_DIR') or os.path.join(ace, 'dbhub'), strict=False)
        return [n for n in direct if isinstance(n, str) and n in conns and n.casefold() in aliases
                and not any(guard.protected_hits(keys, guard.Target(alias=n), (), aliases))]
    except Exception:
        return []


def bootstrap_text():
    names = direct_dbs()
    return BOOTSTRAP + ('\n' + DIRECT % ', '.join('mssql_' + n for n in names) if names else '')


WRITE_TOOLS = {'Write', 'Edit', 'MultiEdit', 'NotebookEdit'}
TAIL_BYTES = 3 * 1024 * 1024
LESSON = '[ACE] If this corrects the last result, follow work/SKILL.md#when-corrected.'
SHORT_REPLY = 200  # characters: a reaction to the last result, not a new task description
FAILED = re.compile(r'"?(?:exit_code|exitCode)"?\s*[:=]\s*[1-9]|verification failed|failed to apply|^error:', re.I | re.M)
PATCH_OK = re.compile(r'\bSuccess\. (?:Updated|Added|Deleted)|\bApplied patch\b', re.I)
SHELL_OK = re.compile(r'"?(?:exit_code|exitCode)"?\s*[:=]\s*0\b|Process exited with code 0\b', re.I)


def text_of(data):
    p = data.get('prompt') or data.get('user_prompt') or data.get('message') or ''
    if isinstance(p, list):
        p = ' '.join(x.get('text', '') for x in p if isinstance(x, dict))
    return str(p)


def tail_records(path, strict=False, cache=None):
    with open(path, 'rb') as f:
        size = f.seek(0, 2)
        start = max(0, size - TAIL_BYTES)
        if start:
            f.seek(start - 1)
            if f.read(1) != b'\n':
                if not f.readline(TAIL_BYTES).endswith(b'\n'):
                    return []
        else:
            f.seek(0)
        offset = f.tell()
        data = f.read(TAIL_BYTES)
    from io import BytesIO
    rows = ace_io.records(BytesIO(data), strict, cache, offset)
    if cache is not None:
        # The approval window excludes sidechains. The advisory gates need all session records.
        cache.offset, cache.records = offset, rows
    return [row for row in rows if not row.get('isSidechain')]


def agent_wrote_before(data):
    """Require both an edit (or SQL) call and a successful matching result in the previous turn."""
    if '_previous_edit' in data:
        return data['_previous_edit'] is True
    path = os.path.expanduser(str(data.get('transcript_path') or ''))
    if not path or not os.path.isfile(path):
        return False
    import ace_hosts as H
    recs = tail_records(path)
    boundaries = [(i, t) for i, d in enumerate(recs) if (t := H.user_message(d))]
    end = len(recs)
    if boundaries and boundaries[-1][1].strip() == text_of(data).strip():
        i = boundaries[-1][0]
        if not any(d.get('type') == 'assistant' or (d.get('type') == 'response_item'
                   and not H.user_message(d)) for d in recs[i + 1:]):
            end = i
            boundaries.pop()
    begin = boundaries[-1][0] + 1 if boundaries else 0
    window = recs[begin:end]
    codex = H.detect_host(recs) == 'codex'
    calls = {}
    for c in H.events(window, hint=not codex):
        if c.codex != codex or not c.id:
            continue
        if isinstance(c, H.Call):
            if codex:
                if c.name == 'apply_patch' or H.PATCH.search(c.text):
                    calls[c.id] = PATCH_OK
                elif H.SHELL_EDIT.search(c.text):
                    calls[c.id] = SHELL_OK
                elif H.SQL_TOOLS.search(c.name) or H.SHELL_SQL.search(c.text):
                    calls[c.id] = 'db'
            else:
                command = c.inp.get('command', '')
                shell = c.name in ('Bash', 'PowerShell')
                if c.name in WRITE_TOOLS or shell and H.SHELL_EDIT.search(command):
                    calls[c.id] = 'edit' if c.name in WRITE_TOOLS else 'shell'
                elif H.SQL_TOOLS.search(c.name) or shell and H.SHELL_SQL.search(command):
                    calls[c.id] = 'db'
        elif not c.error and c.id in calls:
            check = calls[c.id]
            if check == 'db':
                if H.result_ok(c.text):
                    return True
            elif not FAILED.search(c.text):
                if check == 'edit':
                    return True
                patterns = (SHELL_OK, PATCH_OK) if check == 'shell' else (check,)
                if any(rx.search(c.text) for rx in patterns):
                    return True
    return False


def correction(data, t):
    """A short reaction triggers a conditional hint, never a judgment about user intent."""
    if os.environ.get('ACE_DISPATCH_CHILD'):
        return False
    import ace_hosts as H
    if len(H.unquoted(t).strip()) > SHORT_REPLY:
        return False
    try:
        return bool(agent_wrote_before(data))
    except (OSError, ValueError, TypeError, AttributeError, ImportError):
        return False


def prompt_hint(data, host='claude'):
    if not data.get('transcript_path') and not data.get('_previous_edit'):
        return None
    import ace_hosts as H
    t = text_of(data)
    if not t.strip() or H.NOT_USER.match(t):
        return None
    return LESSON if correction(data, t) else None


def tool_hint(data):
    name = str(data.get('tool_name') or '')
    if 'sql' not in name.lower():
        return None
    response = json.dumps(data.get('error') or data.get('tool_response') or data.get('tool_output') or '', ensure_ascii=False)
    if not re.search(r'No active database connection|connect_database first', response, re.I):
        return None
    return ("[ACE] SQL: no active connection. Call the target MCP server's connect_database, retry once, "
            "then run dbhub.py diagnose <connection> if it still fails.")


def main(argv):
    event = next((a for a in argv if a in ('UserPromptSubmit', 'PostToolUse', 'PostToolUseFailure')), '')
    try:
        data = ace_io.event(strict=True, empty=True)
        event = event or str(data.get('hook_event_name') or '')
        hint = prompt_hint(data, ace_io.host(argv, 'claude')) if event == 'UserPromptSubmit' else tool_hint(data)
    except Exception:
        return 0
    if hint:
        ace_io.context(event, hint)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
