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
    'Map every requested item to evidence; follow a same-role target sibling; make only the smallest requested change.'
)
# A protest that is a correction on its own: fires even when the previous answer only reported or ran SQL.
STRONG = re.compile(
    r'씨발|시발|ㅅㅂ|ㅆㅂ|병신|ㅂㅅ|좆|존나|뒤질|돌대가리|빡대가리|개같|개새|미친|썅|ㅡㅡ|'
    r'뭐\s*하냐|뭐\s*하는\s*(?:거|건|겁니까)|뭐\s*하니|뭐\s*하(?:세요|시는|십니까)|장난\s*(치|하냐|해)|너무하네|'
    r'말\s*(을\s*)?(안|못)\s*(듣|알아)|생각이란|라니깐|라니까|했잖|랬잖|드렸잖|묻잖|다\s*보라고')
# Words that are also ordinary task wording ("잘못된 행 조회해줘"): a correction only right after an edit or a DB run.
CONDITIONAL = re.compile(
    r'생각\s*좀|라고\s*했는데|하랬|하라고\s*했|말했는데|말했지|말씀\s*드렸는데|냐고|'
    r'하지\s*않았(나|어|냐)|아니라고|아니잖|틀렸|잘못\s*(했|됐|된|짰)|이상하게\s*(짜|했|되)|안\s*그렇냐|팔아먹|가져다\s*팔|'
    r'왜\s*(자꾸|또|계속)|왜\s*안\s*(하|해|함|했)|선호하는?\s*편이\s*아니|별로\s*안\s*좋아|싫어하')
WEAK = re.compile(r'그게\s*아니|하지\s*말라|하지\s*마|넣지\s*마|넣지마|쓰지\s*마|빼라고|빼야지|몇\s*번|확인하라고|'
                  r'왜\s*(이렇게|저렇게|그렇게)\s*(했|짰|만들|넣|썼|해\s*놨)|왜\s*[^?\n]*\?\?|라고\s*;;')
ONLY_MARKS = re.compile(r'^[\s?？;!.ㅡ~]*$')
WRITE_TOOLS = {'Write', 'Edit', 'MultiEdit', 'NotebookEdit'}
DB_TOOL = re.compile(r'^mcp__.*(?:mssql|sql)', re.I)
DB_SHELL = re.compile(r'\b(?:sqlcmd|Invoke-Sqlcmd|osql)\b', re.I)
TAIL_BYTES = 3 * 1024 * 1024
LESSON = ('[ACE] Correction: name what was wrong in one line, fix it now, check and fix the same issue across '
          'the task files, then record the lesson as directed by work.')
CREDIT = '[ACE credit] API credit is available for file work; read credit for one task or dispatch for separate pieces.'
FILES = re.compile(r'파일|소스|저장소|코드베이스|화면|디자이너|프로시저|\bSP(?![A-Za-z0-9])'
                   r'|\b\w+\.(?:cs|sql|py|md|json|toml|xml|ts|js)\b|\b(?:files?|repo|codebase)\b', re.I)
EDITS = re.compile(r'(?:수정|변경|작성|추가|삭제|정리|구현|이관|전환|변환|리팩터링)\s*(?:해|하고|하자|하세요|부탁)'
                   r'|고쳐|바꿔|만들어|넣어|빼\s*줘|옮겨|지워')
EDITS_EN = re.compile(r'\b(?:edit|modify|fix|update|write|create|remove)\b', re.I)
ANALYSIS = re.compile(r'분석|검토|리뷰|조사|확인|\b(?:analyze|review|inspect)\b', re.I)
TEXT_ONLY = re.compile(r'(?:(?:UPDATE|DELETE|INSERT|SELECT|ALTER)\s*문|쿼리|구문|스크립트|SQL)\s*(?:을|를|만)?'
                       r'\s*(?:줘|주세요|줄래|달라|짜\s*줘|보여|만들어\s*(?:줘|줄래))', re.I)
QUESTION = re.compile(r'[?？]|왜\s|어떻게|뭐[야지]|인가요|했어\s*$|했나요|줄래|'
                      r'^\s*(?:why|how|what|can|could|would|did|does|is|should)\b', re.I)
POLITE = re.compile(r'(?:해|고쳐|바꿔|만들어|넣어|빼)\s*(?:(?:줄래|주실래)요?|주실\s*수\s*있(?:나요|을까요)|주시겠어요'
                    r'|줄\s*수\s*있(?:어|나)요?|주세요)\s*[?？]?\s*$')
SCREEN_ID = r'(?<![A-Z0-9_])[A-Z]{2}\d{6}(?![A-Z0-9_])'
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


def screen_id():
    directory = os.environ.get('ACE_PROFILE_DIR') or os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'profile')
    try:
        with open(os.path.join(directory, 'profile.json'), encoding='utf-8-sig') as f:
            profile = json.load(f)
        return re.compile(profile.get('screen_id_regex') or SCREEN_ID, re.I)
    except (OSError, ValueError, AttributeError, TypeError, re.error):
        return re.compile(SCREEN_ID, re.I)


def looks_like_work(t):
    # An affirmative file-edit clause can be followed by a request for SQL text.
    t = re.sub(r'\x60([^\x60\n]+\.(?:cs|sql|py|md|json|toml|xml|ts|js))\x60', r'\1', t, flags=re.I)
    t = user_words(t)
    screen, previous = None, ''
    for clause in re.split(r'[\n,;!]|(?<=하고)\s+|\s+and\s+', t):
        intent = POLITE.sub('해', clause)
        before, previous = previous, clause
        if (QUESTION.search(intent) or TEXT_ONLY.search(clause)
                or re.search(r'하지\s*(?:마|말|않)|\b(?:do not|don.t)\b', clause, re.I)
                # a review or analysis changes no file ("review the update" names no edit)
                or not (EDITS.search(clause) or (EDITS_EN.search(clause) and not ANALYSIS.search(clause)))):
            continue
        target = clause + ' ' + before  # "여러 파일 검토하고 수정해줘": the files are named in the joined clause
        if FILES.search(target):
            return True
        screen = screen or screen_id()
        if screen.search(target):
            return True
    return False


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
    if any(os.environ.get(k) for k in ('CREDIT_FIRST_CHILD', 'ACE_DISPATCH_CHILD')):
        return False
    t = user_words(t)
    if (ONLY_MARKS.fullmatch(t) and re.search(r'\?\?|？？|;;', t)) or STRONG.search(t):
        return True  # a strong protest after any answer, even a report or a DB run with no file edit
    if not (CONDITIONAL.search(t) or WEAK.search(t)):
        return False
    try:
        return bool(agent_wrote_before(data))
    except (OSError, ValueError, TypeError, AttributeError, ImportError):
        return False


def prompt_hint(data, host='claude'):
    t = text_of(data)
    if not t.strip() or H.NOT_USER.match(t):
        return None
    if correction(data, t):
        return LESSON
    # The credit skill routes Claude Code tasks only; other hosts never get the hint.
    return credit_hint() if host == 'claude' and looks_like_work(t) else None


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
