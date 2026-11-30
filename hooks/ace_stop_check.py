"""ACE Stop/SubagentStop hook for Claude Code, Codex and Google Antigravity. Prints nothing when fine.

  python -B ace_stop_check.py [--host claude|codex|antigravity|auto] [<Antigravity event>]

sql (or erp) skill used in the session: blocks once if this turn wrote or applied an SP with neither execution
evidence (a SQL tool result without an error that ran the changed procedure; rolled back unless the DB mode keeps
data or applies) nor `실행 검증: 하지 않음 - <이유>`, or if a written SP fails check_sql.py. csharp (or erp) skill used:
blocks once if a written .cs fails check_designer.py (against the turn's original when it can be rebuilt, with
same-folder sibling .Designer.cs files). No ACE skill used: blocks once to load it (the language skill always; erp too
for a framework screen), except for a small code-behind change (SMALL_LINES changed lines per file, SMALL_FILES files
at most, no Designer file, no .sql, no caption/message text) on any host: then only check_designer.py runs.
The task type per object comes from the agent's `작업 유형:` lines first, then the user's words (negations honored).
Report checks (judge): a turn that changed .sql/.cs answers with the `| # | 지시` table (one-line change: `지시:` and
`작업 유형:`), and a "changed it" claim needs a write in the turn. Never blocks twice for one stop
(stop_hook_active), never on its own errors; ACE_HOOK=off turns it off. Host adapters: ace_hosts.py (Claude Code,
Codex), ace_antigravity.py.
"""
import difflib
import json
import os
import re
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import ace_antigravity  # noqa: E402
import ace_hints  # noqa: E402
import ace_hosts  # noqa: E402

PROC = re.compile(r'\b(CREATE|ALTER)\s+(OR\s+ALTER\s+)?PROC(EDURE)?\b', re.I)
REAL_PROC = re.compile(r'\b(CREATE|ALTER)\s+(OR\s+ALTER\s+)?PROC(EDURE)?\s+(?!#)[\w\[]', re.I)
SKIP_REASON = re.compile(r'실행\s*검증\s*:\s*하지\s*않음\s*[-–—:]\s*\S')
COPY_NAME = re.compile(r'orig|backup|bak|before|원본', re.I)  # comparison copies are not deliverables
FIXTURE_DIR = re.compile(r'[\\/]comply(?:_\w+)?[\\/]', re.I)  # comply scenario fixtures and graded runs
MAX_LINES = 15
SMALL_LINES = 15  # changed lines per file
SMALL_FILES = 3   # files per turn
# A changed line that touches what the user sees or the designer: never a "small" change. Captions, message boxes,
# user-visible (Korean) string text, resources and the designer method count; a column key such as dr["QTY"] does not.
CAPTION = re.compile(r'\.(Text|Caption|ToolTip|NullText|Hint)\s*\+?=(?!=)|Properties\.Items\.Add|ApplyResources'
                     r'|\bResources\b|\bInitializeComponent\b|\b(?:Xtra)?MessageBox\b'
                     r'|"[^"\n]*[\uac00-\ud7a3]|\'[^\'\n]*[\uac00-\ud7a3]')
DESIGNER_IN_FILE = re.compile(r'\bvoid\s+InitializeComponent\s*\(')
MULTILINE_SPAN = re.compile(r'"""[\s\S]*?"""|\$?@\$?"(?:""|[^"])*"')


def checker(skill='sql', module='check_sql'):
    """skills/<skill>/scripts/<module>.py next to this hook."""
    scripts = os.path.join(ROOT, 'skills', skill, 'scripts')
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    return __import__(module)


def used(turn, skill):
    """erp sits on top of sql and csharp, so a erp task gets both checks (split by file extension)."""
    return skill in turn.skills or 'erp' in turn.skills


def finding_list(fails):
    more = len(fails) - MAX_LINES
    return '\n'.join(fails[:MAX_LINES]) + ('\n- %d more' % more if more > 0 else '')


def fail_block(fails, script):
    return (script + ': fix the findings within the requested scope, then rerun it. A static pass does not prove '
            'behavior:\n' + finding_list(fails))


def deliverables(turn, ext):
    return [w for w in turn.writes if (w['path'] or '').lower().endswith(ext)
            and not COPY_NAME.search(os.path.basename(w['path'])) and not FIXTURE_DIR.search(w['path'])]


def failures(ck, path, results):
    return ['- %s: %s: %s' % (os.path.basename(path), item, ' / '.join(x for x in (ck.fmt_lines(ls, 8), note) if x))
            for st, item, ls, note in results if st == ck.FAIL]


def sql_caller(ck, turn, raw):
    if isinstance(turn.caller, str) and turn.caller.lower() in {'trn', 'plain'} | ck.SAVE_CALLS.keys():
        return turn.caller
    proc = ck.procedure(raw, ck.mask(raw))
    if not proc or not ck.SAVE_CALLS:
        return 'unknown'
    names = '|'.join(map(re.escape, ck.SAVE_CALLS))
    invocation = re.compile(r'\b(' + names + r')\s*\(\s*"(?:[A-Z0-9_]+\.)?' + re.escape(proc) + r'"\s*[,)]', re.I)
    paths = turn.caller_paths + [w['path'] for w in deliverables(turn, '.cs')]
    comments_or_literals = re.compile(r'//[^\n]*|/\*.*?\*/|@"(?:""|[^"])*"|"(?:\\.|[^"\\])*"', re.S)

    def code_only(path):
        return comments_or_literals.sub(lambda m: ' ' if m.group().startswith('/') else m.group(),
                                        ace_hosts.read_file(path) or '')

    modes = {ck.SAVE_CALLS[m.group(1).lower()] for path in list(dict.fromkeys(paths))[-32:]
             for m in invocation.finditer(code_only(path))}
    return next(iter(modes)) if len(modes) == 1 else 'unknown'


def sql_finding(ck, path, row):
    _, item, lines, note = row
    location = os.path.basename(path) + (':' + ','.join(str(n) for n in lines[:8]) if lines else '')
    return '- %s: %s%s' % (location, ck.item_label(item), ' / ' + note if note else '')


FORMAT_ONLY = re.compile(r'서식\s*만|줄\s*만\s*맞춰|들여쓰기|결과(?:가)?\s*바뀌면\s*안\s*(?:돼|되|됨)'
                         r'|\b(?:format.only|formatting only|preserve (?:behavior|results))\b', re.I)
REWRITE = re.compile(r'정리\s*해(?=$|[^가-힣]|줘|주세요)|우리\s*스타일로'
                     r'|다시\s*짜(?=$|[^가-힣]|줘|주세요)|재작성|새로\s*(?:작성|만들)'
                     r'|\b(?:rewrite|new (?:file|procedure|SP|screen)|copy.to.new)\b', re.I)
# "재작성하지 말고", "새로 만들지 말고", "정리는 하지 마": the negated words never decide the type.
NEGATED = re.compile(r'(?:재작성|새로\s*(?:작성|만들)|다시\s*짜|정리|우리\s*스타일로|rewrite)\s*(?:은|는|을|를|도)?\s*'
                     r'(?:하지|하진|지|진)\s*(?:말|마|않)|\b(?:do not|don.t|no)\s+rewrite\b', re.I)
# A narrow cleanup ("주석 정리", "안 쓰는 변수만 정리") or a new small element ("분기 하나 새로 만들어") is targeted.
NARROW = re.compile(r'(?:주석|변수|공백|빈\s*줄|using|import|안\s*쓰는\s*\S+|사용\s*안\s*하는\s*\S+|불필요한\s*\S+)\s*'
                    r'(?:만|을|를|도)?\s*정리'
                    r'|(?:분기|조건|컬럼|열|변수|함수|메서드|버튼|필드|파라미터|인자|항목|컨트롤|이벤트|칸)\s*'
                    r'(?:하나|한\s*개|\d+\s*개)?\s*(?:를|을|만)?\s*새로\s*(?:작성|만들|추가)', re.I)
# A requested change: "결과 바뀌면 안 돼" or "들여쓰기가 이상한데" next to it is a condition, not format-only.
CHANGE = re.compile(r'고쳐|고치|추가|바꿔|바꾸|수정|변경|넣어|넣고|빼|붙여|붙이|삭제|지워|반영|\b(?:fix|add|change|modify)\b',
                    re.I)
FORMAT_VERB = re.compile(r'(?:서식|들여쓰기|줄|정렬|공백)\s*(?:만)?\s*(?:을|를|이|가)?\s*(?:고쳐|바꿔|수정)', re.I)
NOT_NEW = re.compile(r'새로\s*(?:작성|만들)\S*?\s*(?:지|진)?\s*(?:말|마|않)|기존\s*(?:SP|프로시저|화면|폼|파일|객체)'
                     r'|\b(?:existing|already exists)\b', re.I)
NEW_WORDS = re.compile(r'(?:새|신규)\s*(?:조회\s*|저장\s*)?(?:SP|프로시저|화면|폼|파일)|새로\s*(?:작성|만들)'
                       r'|\bnew (?:file|procedure|SP|screen)\b', re.I)
SQL_KIND = re.compile(r'\bSP(?![A-Za-z0-9])|프로시저|쿼리|\.sql\b|\bprocedure\b', re.I)
CS_KIND = re.compile(r'화면|폼|디자이너|그리드|코드\s*비하인드|\.cs\b|\b(?:screen|form|designer|grid)\b', re.I)
TYPE_LABELS = (('format-only', re.compile(r'동작\s*보존\s*정리|서식\s*(?:만|정리)|format.only', re.I)),
               ('rewrite', re.compile(r'재작성|\brewrite\b', re.I)),
               ('targeted', re.compile(r'지정\s*수정|\btargeted\b', re.I)))
TYPE_LINE = re.compile(r'^[ \t>*-]*(?:\*\*)?작업\s*유형(?:\*\*)?\s*[:：]\s*(.*)$', re.M)
OBJECT_ROW = re.compile(r'^[ \t]*[-*·•]\s*(.+?)\s*(?:=|:|：|→)\s*(.+?)\s*$')
OBJECT_PAIR = re.compile(r'^\s*(.+?)\s*(?:=|:|：|→)\s*(.+?)\s*$')
PROC_NAME = re.compile(r'\b(?:CREATE|ALTER)\s+(?:OR\s+ALTER\s+)?PROC(?:EDURE)?\s+(?:\[?\w+\]?\s*\.\s*)?\[?(\w+)\]?', re.I)
STYLE = {'120자 이하', '탭 문자 없음', '리터럴·주석·[...] 밖 소문자 없음', 'LEFT/RIGHT/FULL JOIN에 OUTER',
         '선행 쉼표(줄 끝 쉼표 없음)', '오른쪽 맞춤 절(  FROM / WHERE) 없음', 'INSERT 열 목록을 한 줄로 쓰지 않음',
         'INSERT 열 목록에 한 칸짜리 줄 없음(마지막 줄 제외)', '테이블 변수·OPENXML WITH 열은 한 줄에 하나',
         '긴 값 때문에 벌어진 칸(20칸 이상 공백) 없음', 'ON은 JOIN 다음 줄', 'SELECT 열은 한 줄에 하나(선행 쉼표)',
         '테이블(FROM/JOIN·쓰기 대상)에 DBO. 스키마 없음'}


def type_label(text):
    found = {kind for kind, rx in TYPE_LABELS if rx.search(text)}
    return found.pop() if len(found) == 1 else None  # the copied template lists all three: no decision


def contract_types(texts):
    """{object or None: type} from the agent's `작업 유형:` lines (one type, `<object> = <type>, …`, or bullet rows
    below the line). Later answers override earlier ones."""
    out = {}
    for text in texts:
        for m in TYPE_LINE.finditer(text or ''):
            rows = [seg for seg in re.split(r'[,;，、]', m.group(1)) if seg.strip()]
            for line in text[m.end():].lstrip('\r\n').splitlines():
                row = OBJECT_ROW.match(line)
                if not row or not type_label(row.group(2)):
                    break
                rows.append(row.group(1) + '=' + row.group(2))
            for seg in rows:
                pair = OBJECT_PAIR.match(seg)
                kind = type_label(pair.group(2)) if pair else None
                if pair and kind and not type_label(pair.group(1)):
                    out[pair.group(1).strip(' `*"\'[]')] = kind
                elif type_label(seg):
                    out[None] = type_label(seg)
    return out


def object_names(write):
    path = write.get('path') or ''
    file = os.path.basename(path)
    names = {file, os.path.splitext(file)[0], re.sub(r'\.designer$', '', os.path.splitext(file)[0], flags=re.I)}
    if path.lower().endswith('.sql'):
        m = PROC_NAME.search(ace_hosts.read_file(path) or write.get('body') or '')
        if m:
            names.add(m.group(1))
    return {n for n in names if n}


def kind_of(write):
    return 'sql' if (write.get('path') or '').lower().endswith('.sql') else 'cs'


def contract_type(contract, write):
    """The agent's own type for this object: a row naming it, a row naming its kind (SP / 화면), else one for all."""
    names = object_names(write)
    for obj, kind in contract.items():
        if obj and any(re.search(r'(?<![A-Za-z0-9_])' + re.escape(n) + r'(?![A-Za-z0-9_])', obj, re.I) for n in names):
            return kind
    for obj, kind in contract.items():
        if obj and (SQL_KIND if kind_of(write) == 'sql' else CS_KIND).search(obj):
            return kind
    return contract.get(None)


def request_scope(request, write):
    """The clauses of the request about this object: those naming the file, else (mixed requests) those naming
    its kind, else the whole request."""
    names = object_names(write)
    rx = re.compile(r'(?<!\w)(?:' + '|'.join(map(re.escape, names)) + r')(?![A-Za-z0-9_])', re.I)
    clauses = re.split(r'[;\n,]|(?<=[.!?])\s+|(?<=하고)\s+(?=[`"\[]?[a-z0-9])', request, flags=re.I)
    named = [c for c in clauses if rx.search(c)]
    if not named:
        own, other = (SQL_KIND, CS_KIND) if kind_of(write) == 'sql' else (CS_KIND, SQL_KIND)
        mine = [c for c in clauses if own.search(c)]
        if mine and any(other.search(c) and not own.search(c) for c in clauses):
            named = mine
    return ace_hosts.unquoted(' '.join(named) if named else request)


def request_type(scope):
    scope = NEGATED.sub(' ', scope)
    if FORMAT_ONLY.search(scope) and not CHANGE.search(FORMAT_VERB.sub(' ', scope)):
        return 'format-only'
    return 'rewrite' if REWRITE.search(NARROW.sub(' ', scope)) else 'targeted'


def new_object(turn, write):
    """A file created this turn holds a new object unless it alters one, the user called it existing, or the agent
    read that object's definition from the DB this turn (an SP saved to a file to change one line)."""
    if not write.get('added'):
        return False
    request = turn.request or ''
    if NOT_NEW.search(request) and not NEW_WORDS.search(NEGATED.sub(' ', request)):
        return False
    text = ace_hosts.read_file(write.get('path') or '') or write.get('body') or ''
    if re.search(r'^\s*ALTER\s+PROC', text, re.I | re.M):
        return False
    m = PROC_NAME.search(text)
    if m:
        read = re.compile(r'(?:sp_helptext|OBJECT_DEFINITION|OBJECT_ID|sql_modules|sp_help)\b[^;]*?\b'
                          + re.escape(m.group(1)) + r'\b', re.I)
        if any(read.search(q) for q in turn.db):
            return False
    return True


def task_type(request, write, turn=None):
    """targeted / format-only / rewrite for one written object: the agent's `작업 유형:` wins, then the user's words
    about this object (negations honored), a created file holding a new object is a rewrite."""
    if turn is not None:
        kind = contract_type(contract_types(list(turn.answers) + list(turn.finals)), write)
        if kind:
            return kind
        if new_object(turn, write):
            return 'rewrite'
    elif write.get('added'):
        return 'rewrite'
    return request_type(request_scope(request, write))


def layout_lines(ck, raw, rule, lines):
    if rule in STYLE:
        return lines
    if rule in {'CONCAT( 없음(문자열은 +로 잇는다)', "N'…' 리터럴 없음"}:
        _, concat_semantic, _, unicode_semantic, _ = ck.string_findings(raw, ck.mask(raw))
        semantic = concat_semantic if rule.startswith('CONCAT') else unicode_semantic
        return [n for n in lines if n not in semantic]
    return []


DB_LINE = re.compile(r'^[ \t>*-]*(?:\*\*)?DB(?:\*\*)?\s*[:：]\s*(.+)$', re.M)
DB_LABELS = (('text', re.compile(r'텍스트\s*만|text only', re.I)), ('rollback', re.compile(r'롤백|rollback', re.I)),
             ('keep', re.compile(r'데이터\s*유지|keep test data', re.I)), ('apply', re.compile(r'반영|\bapply\b', re.I)))
KEEP_WORDS = re.compile(r'남겨|넣어\s*(?:놔|둬)|보고\s*싶|\bkeep\b', re.I)
APPLY_WORDS = re.compile(r'(?:반영|적용|실행)\s*(?:해|하고|하세요|부탁)', re.I)
RUN_NEGATED = re.compile(r'(?:반영|적용|실행|남기|넣)\S*\s*(?:은|는)?\s*(?:하지|지)\s*(?:말|마|않)|말고', re.I)
EXEC_NAME = re.compile(r'\bEXEC(?:UTE)?\s+(?:@\w+\s*=\s*)?(?:\[?\w+\]?\s*\.\s*){0,3}\[?([#\w]+)\]?', re.I)
DATA_WRITE = re.compile(r'\b(?:INSERT\s+(?:INTO\s+)?|UPDATE\s+|DELETE\s+(?:FROM\s+)?|MERGE\s+(?:INTO\s+)?)(?![#@])[\[\w]',
                        re.I)


def db_mode(turn):
    """text / rollback / keep / apply: the contract's `DB:` line, else the user's words; default rollback."""
    found = None
    for text in list(turn.answers) + list(turn.finals):
        for m in DB_LINE.finditer(text or ''):
            kinds = [kind for kind, rx in DB_LABELS if rx.search(m.group(1))]
            if len(kinds) == 1:
                found = kinds[0]
    if found:
        return found
    request = ace_hosts.unquoted(turn.request or '')
    if KEEP_WORDS.search(request):
        return 'keep'
    if APPLY_WORDS.search(request) and not RUN_NEGATED.search(request):
        return 'apply'
    return 'rollback'


def execution_evidence(turn, sp_files):
    """A SQL tool result without an error that executed a changed procedure (or a #temp copy named after it).
    Test-with-rollback mode also needs the ROLLBACK in that batch unless the procedure writes no table; keep-test-data
    and apply modes accept a committed run."""
    bodies = {}
    for w in sp_files:
        text = ace_hosts.read_file(w['path']) or w.get('body') or ''
        for m in PROC_NAME.finditer(text):
            bodies[m.group(1).upper()] = text
    for q in turn.db:
        for m in PROC_NAME.finditer(q):
            if not m.group(1).startswith('#'):
                bodies.setdefault(m.group(1).upper(), q)
    committed = db_mode(turn) in ('keep', 'apply')
    for run in getattr(turn, 'db_runs', []):
        q = run.get('query') or ''
        if run.get('ok') is not True or REAL_PROC.search(q):
            continue  # a failed or unseen result, or the apply itself, ran nothing
        for name in EXEC_NAME.findall(q):
            upper = name.upper()
            target = upper if upper in bodies else next(
                (n for n in bodies if upper.startswith('#') and n in upper), None)
            if target is None and not bodies and upper.lstrip('#') != 'SP_EXECUTESQL':
                target = upper  # the procedure name is unknown (unnamed write): any executed procedure
            if target is None:
                continue
            body = bodies.get(target, '')
            if committed or re.search(r'\bROLLBACK\b', q, re.I) or (body and not DATA_WRITE.search(body)):
                return True
    return False


def sql_reasons(turn):
    if not used(turn, 'sql'):
        return []
    sp_files = []
    for w in deliverables(turn, '.sql'):
        if not os.path.isfile(w['path']):  # a path only named in a command or a test string
            continue
        if PROC.search(w['body']) or PROC.search(ace_hosts.read_file(w['path']) or ''):
            sp_files.append(w)
    unnamed_sp = any(not w['path'] and PROC.search(w['body']) for w in turn.writes)
    applied = False
    for q in turn.db:
        # Real procedure apply (not a #temp procedure) or dynamic ALTER.
        if REAL_PROC.search(q) or (re.search(r"N?'ALTER'", q) and re.search(r'\bEXEC(UTE)?\s*\(', q, re.I)):
            applied = True
    if not (sp_files or applied or unnamed_sp):
        return []
    reasons = []
    if not execution_evidence(turn, sp_files) and not any(SKIP_REASON.search(t or '') for t in turn.finals):
        reasons.append('No SP execution verification was reported: no SQL tool result without an error ran the '
                       'changed procedure (a query text with EXCEPT or ROLLBACK is not a run). Run it per the DB '
                       'mode, or state `실행 검증: 하지 않음 - <이유>` in the user report.')
    fails, existing, unclassified = [], [], []
    try:
        ck = checker()
    except Exception:
        ck = None
    for w in sp_files if ck else []:
        p = w['path']
        try:
            raw = ck.read_sql(p)
            caller = sql_caller(ck, turn, raw)
            mode = task_type(turn.request, w, turn)
            # a created file that holds an existing object has no reliable original: only proven hunks block
            unknown = w.get('original') is None and (not w.get('added') or (mode != 'rewrite'
                                                                             and not new_object(turn, w)))
            changed = ace_hosts.hunk_lines(raw, w) if unknown else set()
            for row in ck.run_checks(raw, caller=caller, original=w.get('original'))[0]:
                status, item, lines, note = row
                if item.endswith(ck.PRE_EXISTING):
                    rule = item.removesuffix(ck.PRE_EXISTING)
                    if mode == 'rewrite':
                        fails.append(sql_finding(ck, p, (status, rule, lines, note)))
                        continue
                    layout = layout_lines(ck, raw, rule, lines) if mode == 'format-only' else []
                    if layout:
                        fails.append(sql_finding(ck, p, (status, rule, layout, note)))
                    other = [line for line in lines if line not in layout]
                    if other or not lines:
                        existing.append(sql_finding(ck, p, (status, item, other, note)))
                elif status == ck.FAIL:
                    if not unknown:
                        fails.append(sql_finding(ck, p, row))
                        continue
                    touched = [line for line in lines if line in changed]
                    untouched = [line for line in lines if line not in changed]
                    if touched:
                        fails.append(sql_finding(ck, p, (status, item, touched, note)))
                    if untouched or not lines:
                        unclassified.append(sql_finding(ck, p, (status, item, untouched, note)))
        except (OSError, ValueError):
            unclassified.append('- %s: the SQL file could not be checked.' % os.path.basename(p))
    if fails:
        reasons.append(fail_block(fails, 'check_sql.py'))
    if existing:
        turn.notes.append('Pre-existing SQL findings outside the requested changes:\n' + finding_list(existing))
    if unclassified:
        turn.notes.append('SQL findings with no reliable original; do not claim they were introduced by this edit:\n'
                          + finding_list(unclassified))
    return reasons


def changed_lines(w):
    """Changed (added + removed) lines of one write against the turn's original; None when unknown."""
    if w.get('added') or not w.get('path') or not os.path.isfile(w['path']):
        return None
    if w.get('original') is None:  # newer Claude Code: hunks only (ace_hosts patch_lines), else unknown
        return w.get('patch_lines')
    cur = ace_hosts.read_file(w['path'])
    if cur is None:
        return None
    cur = cur.replace('\r\n', '\n')
    diff = list(difflib.unified_diff(w['original'].splitlines(), cur.splitlines(), lineterm='', n=0))[2:]
    return [l[1:] for l in diff if l[:1] in '+-']


def in_multiline_string(text, lines):
    """A changed line that sits inside a verbatim or raw multi-line string (a caption or SQL text split over lines)."""
    inside = set()
    for m in MULTILINE_SPAN.finditer(text):
        if '\n' in m.group():  # the whole source lines the string spans
            first = text.rfind('\n', 0, m.start()) + 1
            last = text.find('\n', m.end())
            inside |= {l.strip() for l in text[first:last if last >= 0 else len(text)].split('\n') if l.strip()}
    return any(l.strip() in inside for l in lines if l.strip())


def small_change(files, turn=None):
    """A small code-behind edit (an event hookup, a condition): the rule documents add nothing there, the checker
    still runs. Designer code, SPs, captions/messages (the 2026-11-25 label case) and new files are never small.
    Same on every host: the size comes from the turn's original (Claude tool results, Codex and Antigravity rebuilt
    from patches or pre-edit snapshots); unknown size is never small. A turn at the write cap is never small."""
    if turn is not None and (len(turn.writes) >= ace_hosts.MAX_WRITES or getattr(turn, 'shell_writes', False)):
        return False  # a file changed through the shell is not in the turn's writes: its size is unknown
    if not files or len(files) > SMALL_FILES:  # the same small fix on a few screens; more is a real change
        return False
    for w in files:
        path = (w.get('path') or '').lower()
        if not path.endswith('.cs') or path.endswith('.designer.cs'):
            return False
        text = ace_hosts.read_file(w['path']) or ''
        if DESIGNER_IN_FILE.search(text):
            return False
        lines = changed_lines(w)
        if (lines is None or len(lines) > SMALL_LINES or any(CAPTION.search(l) for l in lines)
                or in_multiline_string(text, lines)):
            return False
    return True


MAX_SIBLINGS = 6


def designer_siblings(path):
    """Same-module (same folder) .Designer.cs files for check_designer.py --sibling, newest first; never the file
    itself or a backup copy."""
    if not (path or '').lower().endswith('.designer.cs'):
        return []
    folder = os.path.dirname(os.path.abspath(path))
    me = os.path.normcase(os.path.abspath(path))
    try:
        found = [os.path.join(folder, n) for n in os.listdir(folder)
                 if n.lower().endswith('.designer.cs') and not COPY_NAME.search(n)]
        found = [p for p in found if os.path.normcase(p) != me and os.path.isfile(p)]
        found.sort(key=os.path.getmtime, reverse=True)
    except OSError:
        return []
    return found[:MAX_SIBLINGS]


def csharp_reasons(turn, force=False):
    if not (force or used(turn, 'csharp')):
        return []
    fails, broken = [], []
    try:
        ck = checker('csharp', 'check_designer')
    except Exception:
        ck = None
    for w in deliverables(turn, '.cs'):
        if not os.path.isfile(w['path']):
            continue
        try:
            original = w['original']
            mode = task_type(turn.request, w, turn)
            kwargs = {'orig_text': None if mode == 'rewrite' else original}
            siblings = designer_siblings(w['path'])
            try:
                rows = ck.run(w['path'], siblings=siblings, **kwargs)[0] if siblings else None
            except TypeError:  # a checker without --sibling support
                rows = None
            if rows is None:
                rows = ck.run(w['path'], **kwargs)[0]
            if original is None and not w.get('added'):
                changed = ace_hosts.hunk_lines(ace_hosts.read_file(w['path']) or '', w)
                rows = [(st, item, touched, note) for st, item, lines, note in rows
                        if (touched := [line for line in lines if line in changed])]
            fails += failures(ck, w['path'], rows)
        except Exception:  # one file the checker cannot read never hides another file's failures
            broken.append(os.path.basename(w['path']))
    reasons = [fail_block(fails, 'check_designer.py')] if fails else []
    if force and broken:  # the skill check was skipped for this small change, so the checker must have run
        reasons.append('Could not run check_designer.py for the small edit (%s). Read csharp and verify the changes '
                       'against its rules before reporting.' % ', '.join(broken[:4]))
    return reasons


def framework_pattern():
    """Framework screens by the local profile (<profile>/profile.json base_forms, framework_markers,
    project_path_regex). No profile → no framework check: real names never ship in the repo."""
    d = os.environ.get('ACE_PROFILE_DIR') or os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'profile')
    try:
        with open(os.path.join(d, 'profile.json'), encoding='utf-8') as f:
            prof = json.load(f)
    except (OSError, ValueError):
        return None
    parts = [r':\s*' + re.escape(b) + r'\b' for b in prof.get('base_forms') or []]
    parts += [re.escape(m) for m in prof.get('framework_markers') or []]
    if prof.get('project_path_regex'):
        parts.append(prof['project_path_regex'])
    try:
        return re.compile('|'.join(parts), re.I) if parts else None
    except re.error:
        return None


FRAMEWORK = framework_pattern()
LANG = {'.sql': 'sql', '.cs': 'csharp'}


def doc_files(turn):
    """.sql/.cs deliverables that exist (a path only mentioned in a command or a test string is not an edit)."""
    return [w for ext in LANG for w in deliverables(turn, ext) if w['path'] and os.path.isfile(w['path'])]


def is_framework(files):
    """A framework screen or SP: the profile's path pattern for any file, base forms/markers in .cs content."""
    return bool(FRAMEWORK) and any(
        FRAMEWORK.search(w['path']) or (w['path'].lower().endswith('.cs')
                                        and FRAMEWORK.search((ace_hosts.read_file(w['path']) or '')[:20000]))
        for w in files)


def doc_reasons(turn, small=False):
    """An ACE skill was loaded but none of its rule documents were opened before files were written, or a framework
    screen was changed without the erp skill (a label change where only the csharp SKILL.md was read, 2026-11-25).
    Nothing for a small code-behind change (small_change): its checker runs instead."""
    files = doc_files(turn)
    if not files or small:
        return []
    fw = is_framework(files)
    langs = {LANG[os.path.splitext(w['path'])[1].lower()] for w in files}
    missing = (langs | ({'erp'} if fw else set())) - turn.skills  # erp never stands in for sql or csharp
    reasons = []
    if missing:  # every missing skill in one block, never one per stop
        reasons.append('SQL or C# changed without all required ACE skills (%s). Read %s, including lessons.md '
                       'and the task references, then review the changes against them.'
                       % (', '.join(os.path.basename(w['path']) for w in files[:4]), ', '.join(sorted(missing))))
    read = getattr(turn, 'docs_before_write', None)
    read = turn.docs if read is None else read
    unread = sorted(s for s in (langs | ({'erp'} & turn.skills)) if s in turn.skills and s not in read)
    if unread:
        reasons.append('The following ACE skills were selected without reading their rule files: %s. Read the '
                       'lessons and task references, then review the changes against them.' % ', '.join(unread))
    return reasons


def analyze(turn):
    """Reasons to block; empty when fine."""
    files = doc_files(turn)
    small = small_change(files, turn)
    return doc_reasons(turn, small) + sql_reasons(turn) + csharp_reasons(turn, force=small)


REPORT_TABLE = re.compile(r'^[ \t>]*\|\s*#\s*\|\s*(?:\*\*)?지시', re.M)
INSTRUCTION_LINE = re.compile(r'^[ \t>*-]*(?:\*\*)?지시(?:\*\*)?\s*[:：]\s*\S', re.M)
ONE_LINE = 2  # one replaced line = one removed + one added
CLAIM = re.compile(r'(?:수정|변경|반영|적용|추가|삭제|교체)\s*(?:했습니다|했어요|했다|하였습니다|완료|됐습니다|되었습니다|됐어요)'
                   r'|(?:고쳤|바꿨|넣었|뺐|지웠)(?:습니다|어요|다)')
EARLIER = re.compile(r'(?:이미|앞서|지난|아까|이전|전에|기존에|예전에|원래|어제|그때)\s*\S*\s*$')
DELEGATE = re.compile(r'^(?:Agent|Task|invoke_subagent|run_workflow|spawn_agent|SendMessage)$|subagent', re.I)
SHELL = {'bash', 'powershell', 'shell', 'exec', 'exec_command', 'run_command', 'terminal', 'shell_command', 'local_shell'}
DB_WRITE = re.compile(r'\b(?:INSERT|UPDATE|DELETE|MERGE|ALTER|CREATE|DROP|TRUNCATE|EXEC(?:UTE)?)\b', re.I)


def claims_change(final):
    """A sentence of the final answer that reports a change as done (not one made before this turn)."""
    for m in CLAIM.finditer(final):
        if not EARLIER.search(final[max(0, m.start() - 16):m.start()]):
            return True
    return False


def report_reasons(turn):
    """The report the user reads: (1) a turn that changed .sql/.cs answers with the per-instruction table, or for a
    one-line change the `지시:` and `작업 유형:` lines; (2) a "changed it" claim needs a write in this turn."""
    final = '\n'.join(t for t in turn.finals if t)
    reasons = []
    files = doc_files(turn)
    if files and not turn.subagent and not REPORT_TABLE.search(final):
        lines = changed_lines(files[0]) if len(files) == 1 else None
        everything = '\n'.join(t for t in list(turn.answers) + list(turn.finals) if t)
        one_line = lines is not None and len(lines) <= ONE_LINE
        if not (one_line and INSTRUCTION_LINE.search(everything) and TYPE_LINE.search(everything)):
            reasons.append('No per-instruction report: %s changed, but the final answer has no `| # | 지시 | 상태 | '
                           '위치·증거 |` table (a one-line change may give the `지시:` and `작업 유형:` lines instead). '
                           'Add it, one row per instruction with its evidence.'
                           % ', '.join(os.path.basename(w['path']) for w in files[:4]))
    acted = (turn.writes or turn.shell_writes
             or any(DELEGATE.search(name or '') or (name or '').lower().rsplit('.', 1)[-1] in SHELL
                    for name in turn.tools)
             or any(DB_WRITE.search(q) for q in turn.db))
    request = ace_hosts.unquoted(turn.request or '')
    asked = (ace_hints.EDITS.search(request) or APPLY_WORDS.search(request)) and not ace_hints.QUESTION.search(
        ace_hints.POLITE.sub('해', request))
    if asked and not acted and claims_change(ace_hosts.unquoted(final)):
        reasons.append('The final answer reports a change, but this turn wrote no file and ran no SQL write. Make the '
                       'change now, or report it as not done.')
    return reasons


def judge(turn):
    """Everything the Stop hook blocks on: file checks (analyze) and the report checks."""
    return analyze(turn) + report_reasons(turn)


def report_notes(turn):
    """Return non-blocking findings not already listed in the final report."""
    final = '\n'.join(t for t in turn.finals if t)
    missing = []
    for note in turn.notes:
        if not note.startswith('Pre-existing'):
            missing.append(note)
        elif any(row.split(': ', 1)[0][2:] not in final for row in note.splitlines() if ': ' in row and row.startswith('- ')):
            missing.append('Report these locations only. Do not edit these existing lines:\n' + note)
    return missing


def stop_hook(data, host):
    path = data.get('agent_transcript_path') or data.get('transcript_path')
    if not path or not os.path.isfile(os.path.expanduser(path)):
        return None
    records = ace_hosts.read_jsonl(os.path.expanduser(path))
    if host == 'auto':
        host = ace_hosts.detect_host(records)
    turn = (ace_hosts.codex_turn if host == 'codex' else ace_hosts.claude_turn)(records, data)
    turn.host = host
    turn.subagent = turn.subagent or bool(data.get('agent_transcript_path') or data.get('agent_id'))
    reasons = judge(turn)
    notes = report_notes(turn)
    if reasons:
        return {'decision': 'block', 'reason': '[ACE] ' + '\n\n'.join(reasons + notes)}
    return {'systemMessage': '[ACE] ' + '\n\n'.join(notes)} if notes else None


def main(argv):
    host = argv[argv.index('--host') + 1] if '--host' in argv[:-1] else 'auto'
    event = next((a for a in argv if a in ('PreInvocation', 'PreToolUse', 'PostToolUse', 'Stop')), 'Stop')
    out = None
    try:
        data = json.loads(sys.stdin.buffer.read().decode('utf-8-sig', 'replace') or '{}')
        if not isinstance(data, dict) or os.environ.get('ACE_HOOK', '').strip().lower() == 'off':
            pass
        elif host == 'antigravity':
            out = ace_antigravity.antigravity(event, data, judge, report_notes)
        elif not data.get('stop_hook_active'):
            out = stop_hook(data, host)
    except Exception:
        out = None
    if host == 'antigravity':  # this host always expects one JSON object
        out = out if isinstance(out, dict) else ({'decision': 'allow'} if event == 'PreToolUse' else {})
    if out is not None:
        sys.stdout.write(json.dumps(out))


if __name__ == '__main__':
    main(sys.argv[1:])
    sys.exit(0)
