"""Shared ACE bootstrap and conditional context hints. These hooks never block."""
import json
import os
import re
import sys

sys.dont_write_bytecode = True
import ace_hosts as H

BOOTSTRAP = (
    '[ACE] Precedence: user instruction > same-role sibling files in the target project > ACE rules > general habits.\n'
    'Reply to the user in Korean.\n'
    'Start with work for edits; use sql for queries/SPs, csharp for WinForms/DevExpress, pb for PowerBuilder, '
    'and erp for business screens/SPs. Read the selected skill’s lessons and task reference before editing.\n'
    'Map every requested item to evidence; follow a same-role target sibling; change only what the task type covers.'
)
WRITE_TOOLS = {'Write', 'Edit', 'MultiEdit', 'NotebookEdit'}
DB_TOOL = re.compile(r'^mcp__.*(?:mssql|sql)', re.I)
DB_SHELL = re.compile(r'\b(?:sqlcmd|Invoke-Sqlcmd|osql)\b', re.I)
TAIL_BYTES = 3 * 1024 * 1024
LESSON = ('[ACE] Your previous turn changed files or data. If this message objects to that result, name what was '
          'wrong in one line, fix it, check the same issue across the task files, then record the lesson as directed '
          'by work.')
SHORT_REPLY = 200  # characters: a reaction to the last result, not a new task description
CREDIT = '[ACE credit] API credit is available for file work; read credit for one task or dispatch for separate pieces.'
SHELL_EDIT = re.compile(r'\bapply_patch\b|(?:Set-Content|Add-Content|Out-File|Copy-Item|Move-Item|New-Item|'
                        r'\bsed\s+-i|\btee\b|WriteAll(?:Text|Lines|Bytes))\s+[^;\n]+', re.I)
FAILED = re.compile(r'"?(?:exit_code|exitCode)"?\s*[:=]\s*[1-9]|verification failed|failed to apply|^error:', re.I | re.M)
PATCH_OK = re.compile(r'\bSuccess\. (?:Updated|Added|Deleted)|\bApplied patch\b', re.I)
SHELL_OK = re.compile(r'"?(?:exit_code|exitCode)"?\s*[:=]\s*0\b|Process exited with code 0\b', re.I)


def text_of(data):
    p = data.get('prompt') or data.get('user_prompt') or data.get('message') or ''
    if isinstance(p, list):
        p = ' '.join(x.get('text', '') for x in p if isinstance(x, dict))
    return str(p)


def user_words(t):
    t = H.unquoted(t)
    return t if len(t) <= 800 else t[:300] + '\n' + t[-200:]


def credit_hint():
    if any(os.environ.get(k) for k in ('CREDIT_FIRST_CHILD', 'ACE_DISPATCH_CHILD')):
        return None
    scripts = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'skills', 'credit', 'scripts')
    try:
        if scripts not in sys.path:
            sys.path.insert(0, scripts)
        import credit_run as c
        key = c.get_key()
        if key and c.route(key, c.load_state(), 'unchecked') == 'credit':
            return CREDIT
    except Exception:
        return None


def tail_records(path, strict=False):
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
        data = f.read(TAIL_BYTES)
    out = []
    for line in data.split(b'\n'):
        if not line.strip():
            continue
        try:
            d = json.loads(line)
        except (ValueError, UnicodeError):
            if strict:
                raise
            continue
        if isinstance(d, dict) and not d.get('isSidechain'):
            out.append(d)
        elif strict and not isinstance(d, dict):
            raise ValueError('expected a transcript record')
    return out


def agent_wrote_before(data):
    """Require both an edit (or SQL) call and a successful matching result in the previous turn."""
    if '_previous_edit' in data:
        return data['_previous_edit'] is True
    path = os.path.expanduser(str(data.get('transcript_path') or ''))
    if not path or not os.path.isfile(path):
        return False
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
    if H.detect_host(recs) == 'codex':
        payloads = [d['payload'] for d in window if d.get('type') == 'response_item'
                    and isinstance(d.get('payload'), dict)]
        calls = {}
        for p in payloads:
            tid = p.get('call_id')
            if not tid:
                continue
            call = H._codex_call(p)
            if call:
                name, text = call
                if name == 'apply_patch' or H.PATCH.search(text):
                    calls[tid] = PATCH_OK
                elif SHELL_EDIT.search(text):
                    calls[tid] = SHELL_OK
                elif DB_TOOL.search(name) or DB_SHELL.search(text):
                    calls[tid] = 'db'
            elif (tid in calls and p.get('type') in ('function_call_output', 'custom_tool_call_output')
                  and not p.get('is_error')):
                out = p.get('output')
                response = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
                if calls[tid] == 'db':
                    if H.result_ok(response):
                        return True
                elif calls[tid].search(response) and not FAILED.search(response):
                    return True
        return False
    calls = {}
    for d in window:
        msg = d.get('message')
        c = msg.get('content') if isinstance(msg, dict) else None
        for x in c if isinstance(c, list) else []:
            if not isinstance(x, dict):
                continue
            if d.get('type') == 'assistant' and x.get('type') == 'tool_use' and x.get('id'):
                name = x.get('name')
                command = (x.get('input') or {}).get('command', '')
                if name in WRITE_TOOLS or (name in ('Bash', 'PowerShell') and SHELL_EDIT.search(command)):
                    calls[x['id']] = name
                elif DB_TOOL.search(name or '') or (name in ('Bash', 'PowerShell') and DB_SHELL.search(command)):
                    calls[x['id']] = 'db'
            elif d.get('type') == 'user' and x.get('type') == 'tool_result' and not x.get('is_error'):
                name = calls.get(x.get('tool_use_id'))
                result = ' '.join(H.strings(x.get('content')))
                if name == 'db':
                    if H.result_ok(result):
                        return True
                elif name and not FAILED.search(result) and (name in WRITE_TOOLS or SHELL_OK.search(result)
                                                             or PATCH_OK.search(result)):
                    return True
    return False


def correction(data, t):
    """A short reply right after a turn that changed files or data. Whether it objects is the model's judgment: the
    words are never classified, and the hint is phrased as a condition."""
    if any(os.environ.get(k) for k in ('CREDIT_FIRST_CHILD', 'ACE_DISPATCH_CHILD')):
        return False
    if len(H.unquoted(t).strip()) > SHORT_REPLY:
        return False
    try:
        return bool(agent_wrote_before(data))
    except (OSError, ValueError, TypeError, AttributeError, ImportError):
        return False


def prompt_hint(data, host='claude'):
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
    return '[ACE] The SQL tool has no active connection. Connect on its MCP server before retrying.'


def main(argv):
    event = next((a for a in argv if a in ('UserPromptSubmit', 'PostToolUse', 'PostToolUseFailure')), '')
    host = argv[argv.index('--host') + 1] if '--host' in argv[:-1] else 'claude'
    try:
        data = json.loads(sys.stdin.buffer.read().decode('utf-8-sig') or '{}')
        if not isinstance(data, dict) or os.environ.get('ACE_HOOK', '').strip().lower() == 'off':
            return 0
        event = event or str(data.get('hook_event_name') or '')
        hint = prompt_hint(data, host) if event == 'UserPromptSubmit' else tool_hint(data)
    except Exception:
        return 0
    if hint:
        out = {'hookSpecificOutput': {'hookEventName': event, 'additionalContext': hint}}
        sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode('utf-8'))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
