"""ACE Stop/SubagentStop hook for Claude Code, Codex and Google Antigravity. Prints nothing when fine.

  python -B ace_stop_check.py [--host claude|codex|antigravity|auto] [<Antigravity event>]

sql (or erp) skill used in the session: blocks once if this turn wrote or applied an SP and a changed procedure has
no execution evidence of its own (a SQL tool result without an error that ran SCHEMA.NAME after the turn applied it to
that database, or a #temp copy created in the turn: rolled back in test mode; committed and read back on the same
database with rows and the same key in keep-test-data mode; committed or rolled back in apply mode) and no
`실행 검증: 하지 않음 - <이유>`, or if a written SP or standalone data-fix .sql (UTF-8, CP949 or UTF-16) fails
check_sql.py. csharp (or erp) skill used: blocks once if a written .cs fails check_designer.py (with the request
clauses that ask for that kind of change: size words for sizes, place words for parents and order; a size number the
request gives must be the one written; against the turn's original when it can be rebuilt, with same-folder sibling
.Designer.cs files). Skills missing: blocks once to load them (work and the language skill always; erp too for a
framework object unless it is .sql the user asked to keep format-only), except for a small code-behind change
(SMALL_LINES changed lines per file, SMALL_FILES files at most, no Designer file, no .sql, no caption/message text) on
any host: then only check_designer.py runs. The task type per object is the stricter of the agent's `작업 유형:` lines
and the user's words about that object (negations honored). Report checks (judge): a turn that changed .sql/.cs
answers with the `| # | 지시` table, one row per contract instruction (the largest `지시:` list of the turn; exempt: one
instruction over a small code-behind change or at most SMALL_LINES changed lines, which may give `지시:` and
`작업 유형:`), and a "changed it" claim needs a change that shows in the turn (a file that differs on disk, a writing
shell segment, a committed SQL write, a delegation that returned more than an id). Never blocks twice for one stop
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


def name_pattern(names):
    return re.compile(r'(?<!\w)(?:' + '|'.join(map(re.escape, sorted(names, key=len, reverse=True)))
                      + r')(?![A-Za-z0-9_])', re.I) if names else None


def request_scope(request, write, others=()):
    """The clauses of the request about this object: those naming the file; else, when other written objects are
    named, the clauses naming none of them ("A.sql은 정리하고 나머지 SP는 인자만"); else (mixed requests) those naming
    its kind; else the whole request."""
    names = object_names(write)
    rx = name_pattern(names)
    other = name_pattern({n for n in others if n not in names and len(n) > 1})
    clauses = re.split(r'[;\n,]|(?<=[.!?])\s+|(?<=하고)\s+|(?<=고)\s+(?=나머지|그\s*외|그\s*밖|다른)', request, flags=re.I)
    named = [c for c in clauses if rx.search(c)]
    if not named and other and any(other.search(c) for c in clauses):
        named = [c for c in clauses if c.strip() and not other.search(c)]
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


STRICTNESS = {'targeted': 0, 'format-only': 1, 'rewrite': 2}


def task_type(request, write, turn=None):
    """targeted / format-only / rewrite for one written object: the stricter of the agent's `작업 유형:` and the
    user's words about this object (negations honored; a created file holding a new object is a rewrite). The
    agent's line settles keyword guesses upward only: it never downgrades a rewrite the user asked for."""
    others = {n for w in getattr(turn, 'writes', ()) if w.get('path') != write.get('path')
              for n in object_names(w)} if turn is not None else ()
    user = request_type(request_scope(request or '', write, others))
    if turn is None:
        return 'rewrite' if write.get('added') else user
    if new_object(turn, write):
        user = 'rewrite'
    agent = contract_type(contract_types(list(turn.answers) + list(turn.finals)), write)
    return max((k for k in (agent, user) if k), key=STRICTNESS.get)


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


WRITE_TARGET = re.compile(r'\b(?:INSERT\s+(?:INTO\s+)?|UPDATE\s+|DELETE\s+(?:FROM\s+)?|MERGE\s+(?:INTO\s+)?)'
                          r'(?:\[?\w+\]?\s*\.\s*){0,2}\[?([A-Za-z_]\w*)\]?', re.I)
ROLLBACK = re.compile(r'\bROLLBACK\b', re.I)


def written_tables(body):
    """Tables a procedure writes (aliases of two letters or fewer and temp/variable tables are skipped)."""
    return {m.group(1).upper() for m in WRITE_TARGET.finditer(body or '') if len(m.group(1)) > 2}


PROC_QNAME = re.compile(r'\b(?:CREATE|ALTER)\s+(?:OR\s+ALTER\s+)?PROC(?:EDURE)?\s+(?:\[?(\w+)\]?\s*\.\s*)?\[?([#\w]+)\]?',
                        re.I)
EXEC_QNAME = re.compile(r'\bEXEC(?:UTE)?\s+(?:@\w+\s*=\s*)?((?:\[?\w*\]?\s*\.\s*){0,3})\[?([#\w]+)\]?', re.I)
TEMP_CREATE = re.compile(r'\bCREATE\s+PROC(?:EDURE)?\s+#', re.I)
BEGIN_TRAN = re.compile(r'\bBEGIN\s+TRAN(?:SACTION)?\b', re.I)
COMMIT = re.compile(r'\bCOMMIT\b', re.I)
LITERAL = re.compile(r"'(?:''|[^'])*'|(?<![\w.@#$])\d+(?:\.\d+)?(?![\w.])")


def proc_key(schema, name):
    """SCHEMA.NAME (dbo when not given); a #temp procedure keeps its own name."""
    return name.upper() if name.startswith('#') else ((schema or 'dbo') + '.' + name).upper()


def exec_target(quals, name, bodies):
    """The changed procedure an EXEC ran: a qualified call names its schema (ALPHA.SP_X is not BETA.SP_X); an
    unqualified call is the only changed procedure of that name, else the dbo one; a #temp copy contains its name."""
    name = name.upper()
    if name.startswith('#'):
        found = [k for k in bodies if k.split('.', 1)[-1] in name]
        longest = max((len(k.split('.', 1)[-1]) for k in found), default=0)
        found = [k for k in found if len(k.split('.', 1)[-1]) == longest]
        return found[0] if len(found) == 1 else None
    parts = [x.strip(' []') for x in quals.split('.')][:-1]
    schema = parts[-1].upper() if parts and parts[-1].strip() else ''
    if schema:
        return schema + '.' + name if schema + '.' + name in bodies else None
    found = [k for k in bodies if k.split('.', 1)[-1] == name]
    return found[0] if len(found) == 1 else ('DBO.' + name if 'DBO.' + name in bodies else None)


def same_db(a, b):
    return not a or not b or a == b


def literals(text):
    return {x.upper() for x in LITERAL.findall(text or '')}


def statement_after(q, pos):
    m = re.search(r';|\n|\b(?:EXEC(?:UTE)?|SELECT|ROLLBACK|COMMIT)\b', q[pos:], re.I)
    return q[pos:pos + m.start()] if m else q[pos:]


def committed(q, pos):
    """No ROLLBACK in the batch, and the EXEC is not inside a BEGIN TRAN that the batch never commits."""
    if ROLLBACK.search(q):
        return False
    begins = [m.start() for m in BEGIN_TRAN.finditer(q[:pos])]
    return not begins or bool(COMMIT.search(q[begins[-1]:]))


def reread(runs, i, start, tables, db='', keys=()):
    """A successful SELECT after the committed run (same batch after the EXEC, or a later call) on the same database
    that reads back a table the procedure writes, shows rows, and asks for the run's own key when both give one."""
    later = [(runs[i], (runs[i].get('query') or '')[start:])] + [
        (r, r.get('query') or '') for r in runs[i + 1:] if r.get('ok') is True]
    for run, q in later:
        if run.get('empty') is True or not same_db(db, run.get('db') or ''):
            continue
        select = re.search(r'\bSELECT\b', q, re.I)
        if not select or (tables and not any(re.search(r'(?<![\w#@])' + re.escape(t) + r'\b', q, re.I)
                                             for t in tables)):
            continue
        where = re.search(r'\bWHERE\b([^;]*)', q[select.start():], re.I)
        asked = literals(where.group(1)) if where else set()
        if keys and asked and not (set(keys) & asked):
            continue  # another key: the kept rows were not the ones read
        return True
    return False


def evidence_gaps(turn, sp_files):
    """Changed procedures without their own evidence: a SQL tool result without an error that executed that procedure
    (SCHEMA.NAME, or a #temp copy named after it and created in the turn). The run must see the changed definition:
    the real name counts after a successful apply of it to the same database in the turn, a #temp copy after its
    CREATE. A failed apply changed nothing and needs no run. Per DB mode, for a procedure that writes tables: rollback
    test needs the ROLLBACK in that batch; keep test data needs a committed run (no ROLLBACK, no BEGIN TRAN left
    open) and a later read of the kept rows (same database, rows shown, the run's key); apply accepts a committed or
    a rolled-back run (verification never forces a commit on the applied database). A procedure that writes no
    table needs only the run."""
    runs = list(getattr(turn, 'db_runs', [])) or [{'query': q, 'ok': None} for q in turn.db]
    bodies, required = {}, []
    for w in sp_files:
        text = ace_hosts.read_file(w['path']) or w.get('body') or ''
        for m in PROC_QNAME.finditer(text):
            if not m.group(2).startswith('#'):
                key = proc_key(m.group(1), m.group(2))
                bodies[key] = text
                required.append(key)
    deployed, temps = [], []  # (key, db, index) / (key, index)
    for i, run in enumerate(runs):
        q = run.get('query') or ''
        if not REAL_PROC.search(q) and not TEMP_CREATE.search(q):
            continue
        for m in PROC_QNAME.finditer(q):
            key = proc_key(m.group(1), m.group(2))
            if key.startswith('#'):
                if run.get('ok') is True:
                    temps.append((key, i))
            elif run.get('ok') is not False:  # a failed apply changed nothing
                bodies.setdefault(key, q)
                required.append(key)
                if run.get('ok') is True:
                    deployed.append((key, run.get('db') or '', i))
    required = list(dict.fromkeys(required))
    mode = db_mode(turn)
    done = set()
    for i, run in enumerate(runs):
        q = run.get('query') or ''
        if run.get('ok') is not True or REAL_PROC.search(q):
            continue  # a failed or unseen result, or the apply itself, ran nothing
        for m in EXEC_QNAME.finditer(q):
            upper = m.group(2).upper()
            if upper.lstrip('#') == 'SP_EXECUTESQL':
                continue
            target = exec_target(m.group(1), m.group(2), bodies)
            if target is None:
                if bodies:
                    continue
                target = upper  # the procedure name is unknown (unnamed write): any executed procedure
            elif upper.startswith('#'):
                if not any(k == upper and j < i for k, j in temps) and not re.search(
                        r'\bCREATE\s+PROC(?:EDURE)?\s+' + re.escape(upper) + r'(?!\w)', q[:m.start()], re.I):
                    continue  # a #temp copy not created in this turn may hold anything
            elif not any(k == target and j < i and same_db(d, run.get('db') or '') for k, d, j in deployed):
                continue  # the database still holds the old definition: this run did not test the change
            body = bodies.get(target, '')
            writes = not body or bool(DATA_WRITE.search(body))
            rolled = bool(ROLLBACK.search(q))
            keys = literals(statement_after(q, m.end()))
            if (not writes or mode == 'apply'
                    or (mode == 'keep' and committed(q, m.start())
                        and reread(runs, i, m.end(), written_tables(body), run.get('db') or '', keys))
                    or (mode not in ('keep', 'apply') and rolled)):
                done.add(target)
    if not required:
        return [] if done else ['the changed procedure']
    return [n for n in required if n not in done]


def execution_evidence(turn, sp_files):
    return not evidence_gaps(turn, sp_files)


def sql_reasons(turn):
    if not used(turn, 'sql'):
        return []
    sp_files, fix_files = [], []
    for w in deliverables(turn, '.sql'):
        if not os.path.isfile(w['path']):  # a path only named in a command or a test string
            continue
        text = ace_hosts.read_file(w['path']) or ''
        if PROC.search(w['body']) or PROC.search(text):
            sp_files.append(w)
        elif DATA_WRITE.search(text):  # a standalone data-fix script: the same SQL rules, no execution evidence
            fix_files.append(w)
    unnamed_sp = any(not w['path'] and PROC.search(w['body']) for w in turn.writes)
    applied = False
    for run in list(getattr(turn, 'db_runs', [])) or [{'query': q, 'ok': None} for q in turn.db]:
        q = run.get('query') or ''
        # Real procedure apply (not a #temp procedure) or dynamic ALTER; a failed one changed nothing.
        if run.get('ok') is not False and (REAL_PROC.search(q) or (
                re.search(r"N?'ALTER'", q) and re.search(r'\bEXEC(UTE)?\s*\(', q, re.I))):
            applied = True
    if not (sp_files or applied or unnamed_sp or fix_files):
        return []
    reasons = []
    gaps = evidence_gaps(turn, sp_files) if (sp_files or applied or unnamed_sp) else []
    if gaps and not any(SKIP_REASON.search(t or '') for t in turn.finals):
        mode = db_mode(turn)
        need = {'keep': 'a committed run (no ROLLBACK) followed by a SELECT that reads the kept rows back',
                'apply': 'a run without an error'}.get(mode, 'a run inside a transaction that ends with ROLLBACK')
        reasons.append('No SP execution verification was reported for %s: each changed procedure needs its own SQL '
                       'tool result without an error (a query text with EXCEPT or ROLLBACK, a read-only call or a '
                       'failed run is not a run). DB mode %s needs %s. Run it per the DB mode, or state '
                       '`실행 검증: 하지 않음 - <이유>` in the user report.' % (', '.join(gaps[:6]), mode, need))
    fails, existing, unclassified = [], [], []
    try:
        ck = checker()
    except Exception:
        ck = None
    for w in sp_files + fix_files if ck else []:
        p = w['path']
        try:
            raw = ck.read_sql(p)
            if '\x00' in raw:  # BOM-less UTF-16 read as UTF-8 by the checker: use this hook's decoding
                raw = (ace_hosts.read_file(p) or raw).replace('\r', '\n')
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


# The Designer checker exempts a control the request names from all keep-layout items. Each item gets only the
# clauses that ask for that kind of change: "txtQR의 TabIndex만 고쳐" exempts nothing, "txtQR 폭을 230으로" only its
# size, "txtQR를 pnlTop으로 옮겨" only its parent and order.
SIZE_WORDS = re.compile(r'폭|너비|넓|좁|길게|짧게|길이|크기|높이|사이즈|키워|키우|줄여|줄이|늘려|늘리|\b(?:size|width|height|wider|narrower|'
                        r'resize)\b', re.I)
PLACE_WORDS = re.compile(r'위치|이동|옮|배치|넣어|넣고|안에|안으로|밖으로|옆|아래|위에|위로|왼쪽|오른쪽|부모|그룹|패널|탭\s*페이지|순서'
                         r'|\b(?:move|location|parent|place|panel|group|inside|beside|below|above)\b', re.I)
SIZE_ITEM = 'Preserve existing control sizes'
PLACE_ITEMS = ('Preserve existing control parent containers', 'Preserve control order across group boundaries')
SIZE_LINE = re.compile(r'^\s*this\.(\w+)\.(?:Size\s*=\s*new\s+(?:System\.Drawing\.)?Size\s*\(\s*(\d+)\s*,\s*(\d+)\s*\)'
                       r'|(Width|Height)\s*=\s*(\d+))\s*;', re.M)
CLAUSES = re.compile(r'[\n;,.]|(?<=하고)\s+|(?<=고)\s+|(?<=며)\s+')


def request_part(request, words):
    return ', '.join(c for c in CLAUSES.split(request or '') if c.strip() and words.search(c))


def sizes(text):
    out = {}
    for m in SIZE_LINE.finditer(text or ''):
        values = out.setdefault(m.group(1), {})
        if m.group(2):
            values['Width'], values['Height'] = m.group(2), m.group(3)
        else:
            values[m.group(4)] = m.group(5)
    return out


def size_mismatches(path, original, request):
    """A control whose size the request sets to a number ("txtQR 폭을 230으로") but whose new size has another one."""
    if original is None:
        return []
    current = ace_hosts.read_file(path) or ''
    before, after = sizes(original), sizes(current)
    out = []
    for name, values in after.items():
        old = before.get(name, {})
        changed = {k: v for k, v in values.items() if old.get(k) != v}
        if not changed:
            continue
        rx = re.compile(r'(?<![A-Za-z0-9_])' + re.escape(name) + r'(?![A-Za-z0-9_])', re.I)
        asked = {n for c in CLAUSES.split(request or '') if rx.search(c) and SIZE_WORDS.search(c)
                 for n in re.findall(r'(?<![A-Za-z0-9_.])\d{2,4}(?![0-9.])', c)}
        if asked and not asked & set(changed.values()):
            out.append('- %s: %s size %s, but the request asked for %s' % (
                os.path.basename(path), name, '/'.join('%s=%s' % kv for kv in sorted(changed.items())),
                ', '.join(sorted(asked))))
    return out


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
            siblings = designer_siblings(w['path'])

            def run(orig, request):
                try:
                    return ck.run(w['path'], siblings=siblings, orig_text=orig, request=request)[0]
                except TypeError:  # an older checker without --sibling / --request support
                    return ck.run(w['path'], orig_text=orig)[0]

            def check(orig):
                # the user's words exempt the controls they named, per kind of change (size / parent and order)
                request = turn.request or ''
                rows = run(orig, request_part(request, SIZE_WORDS))
                if orig is None:
                    return rows
                placed = {row[1]: row for row in run(orig, request_part(request, PLACE_WORDS))}
                return [placed.get(row[1], row) if row[1].startswith(PLACE_ITEMS) else row for row in rows]
            # rewrite: every rule on the whole file, plus the keep-layout comparisons against the original
            rows = check(None if mode == 'rewrite' else original)
            if mode == 'rewrite' and original is not None:
                names = {row[1] for row in rows}
                rows = list(rows) + [row for row in check(original) if row[1] not in names]
            if original is None and not w.get('added'):
                changed = ace_hosts.hunk_lines(ace_hosts.read_file(w['path']) or '', w)
                rows = [(st, item, touched, note) for st, item, lines, note in rows
                        if (touched := [line for line in lines if line in changed])]
            fails += failures(ck, w['path'], rows)
            fails += size_mismatches(w['path'], original, turn.request or '')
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


def format_only_sql(turn, w):
    if kind_of(w) != 'sql' or task_type(turn.request, w, turn) != 'format-only':
        return False
    others = {n for x in turn.writes if x.get('path') != w.get('path') for n in object_names(x)}
    return request_type(request_scope(turn.request or '', w, others)) == 'format-only'


def doc_reasons(turn, small=False):
    """An ACE skill was loaded but none of its rule documents were opened before files were written, or a framework
    screen was changed without the erp skill (a label change where only the csharp SKILL.md was read, 2026-11-25).
    Nothing for a small code-behind change (small_change): its checker runs instead."""
    files = doc_files(turn)
    if not files or small:
        return []
    # erp is for business logic: a .sql object the user asked to keep format-only (layout, no result change) skips
    # it; C# code and the agent's own `동작 보존 정리` label alone never do
    fw = is_framework([w for w in files if not format_only_sql(turn, w)])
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
INSTRUCTION_BLOCK = re.compile(r'^[ \t>*-]*(?:\*\*)?지시(?:\*\*)?\s*[:：]([^\n]*(?:\n(?![ \t>*-]*(?:\*\*)?(?:작업\s*유형|'
                               r'바뀌면|데이터|DB|형제\s*파일)\b)[ \t]*(?:[①-⑳]|\d+[.)]|[-*·•])[^\n]*)*)', re.M)
CIRCLED = re.compile(r'[①-⑳]')
SEPARATOR_ROW = re.compile(r'^[ \t>]*\|[\s:|-]*\|\s*$')
ONE_LINE = 2  # one replaced line = one removed + one added
CLAIM = re.compile(r'(?:수정|변경|반영|적용|추가|삭제|교체)\s*(?:했습니다|했어요|했다|하였습니다|완료|됐습니다|되었습니다|됐어요)'
                   r'|(?:고쳤|바꿨|넣었|뺐|지웠)(?:습니다|어요|다)')
EARLIER = re.compile(r'(?:이미|앞서|지난|아까|이전|전에|기존에|예전에|원래|어제|그때)\s*\S*\s*$')
DELEGATE = re.compile(r'^(?:Agent|Task|invoke_subagent|run_workflow|spawn_agent|SendMessage)$|subagent', re.I)
SHELL = {'bash', 'powershell', 'shell', 'exec', 'exec_command', 'run_command', 'terminal', 'shell_command', 'local_shell'}
DB_WRITE = re.compile(r'\b(?:INSERT|UPDATE|DELETE|MERGE|ALTER|CREATE|DROP|TRUNCATE|EXEC(?:UTE)?)\b', re.I)


READ_EXEC = re.compile(r'\bEXEC(?:UTE)?\s+(?:@\w+\s*=\s*)?(?:\[?\w+\]?\s*\.\s*){0,3}\[?(?:sp_(?:help\w*|columns\w*|'
                       r'depends|who2?|tables|spaceused|stored_procedures|describe_\w+|fkeys|pkeys|statistics|'
                       r'databases|server_info)|\w+_SELECT\w*)\]?', re.I)
SHELL_CHANGE = re.compile(ace_hosts.SHELL_WRITE.pattern + '|' + ace_hints.SHELL_EDIT.pattern
                          + r'|\bgit\s+(?:apply|checkout\s+--|restore)\b|\bRemove-Item\b|\b(?:rm|del|mv|cp)\s'
                          , re.I)
# A redirect into any file (not 2>$null, 2>&1, >/dev/null, > NUL).
REDIRECT = re.compile(r'(?<![0-9&=>-])>>?\s*(?!&|\$null\b|/dev/null\b|nul\b)["\']?[\w.~/\\-]', re.I)
# A command segment that only reads or searches: a write verb in its pattern or path is text, not a write.
READ_ONLY_SHELL = re.compile(r'^\s*(?:&\s*)?(?:Select-String|sls|rg|grep|egrep|findstr|Get-Content|gc|cat|type|more|less|'
                             r'head|tail|Get-ChildItem|ls|dir|Test-Path|Write-(?:Host|Output)|echo|printf|'
                             r'git\s+(?:grep|log|diff|show|status|blame))\b', re.I)
SHELL_SPLIT = re.compile(r'\s*(?:;|&&|\|\||\||\n)\s*')
# A delegation result that only says the work started (background agent, spawned id, queued task).
LAUNCH_ONLY = re.compile(r'Async agent launched|running in the background|will be notified|run_in_background'
                         r'|"?status"?\s*[:=]\s*"?(?:started|running|queued|pending|spawned)\b', re.I)
ID_FIELD = re.compile(r'["\']?\w*(?:id|Id|ID|name|Name|url|Url|path|Path)["\']?\s*[:=]\s*["\']?[\w./:\\-]*["\']?')


INLINE_NUMBER = re.compile(r'(?:^|[\s,;])\(?(\d{1,2})[.)](?=\s|$)')


def block_count(block):
    circled = set(CIRCLED.findall(block))
    if circled:
        return len(circled)
    first, *rest = block.split('\n')
    inline = set(INLINE_NUMBER.findall(first))
    rows = [l for l in rest if l.strip()]
    return max(1, len(rows) + (len(inline) if len(inline) > 1 else 0))


def instruction_count(text):
    """Items of the contract's `지시:` line (①②…, `1) A 2) B` on the line, or numbered/bulleted lines under it); 0 =
    none. The largest list of the turn: a later answer that lists fewer instructions does not drop the others."""
    return max((block_count(b) for b in INSTRUCTION_BLOCK.findall(text or '')), default=0)


def table_rows(final):
    """Rows of the last `| # | 지시 |` table in the answer; None when there is no table."""
    found = list(REPORT_TABLE.finditer(final or ''))
    if not found:
        return None
    rows = 0
    for line in final[found[-1].end():].split('\n')[1:]:
        if not line.lstrip(' \t>').startswith('|'):
            break
        if not SEPARATOR_ROW.match(line):
            rows += 1
    return rows


def changed_total(files):
    """Changed lines over all files; None when any file's size is unknown."""
    total = 0
    for w in files:
        lines = changed_lines(w)
        if lines is None:
            return None
        total += len(lines)
    return total


def write_applied(w):
    """A file edit that shows on disk: the file differs from its turn original, a created file exists, or (no
    original) the edit reported success and its new text is in the file. A failed, unseen or unapplied patch is not."""
    if w.get('ok') is False:
        return False
    path = w.get('path')
    current = ace_hosts.read_file(path) if path and os.path.isfile(path) else None
    if path and current is None:
        return False
    if current is not None and isinstance(w.get('original'), str):
        return current.replace('\r\n', '\n') != w['original'].replace('\r\n', '\n')
    if current is not None and w.get('hunks'):
        news = ['\n'.join(new) for _, new in w['hunks'] if '\n'.join(new).strip()]
        if news and not any(n in current for n in news):
            return False  # the patch's new text is nowhere in the file: it did not apply
    return w.get('ok') is True or (w.get('added') and current is not None)


def unchanged(w):
    """The file still reads as its turn original."""
    if not isinstance(w.get('original'), str) or not w.get('path'):
        return False
    current = ace_hosts.read_file(w['path'])
    return current is not None and current.replace('\r\n', '\n') == w['original'].replace('\r\n', '\n')


def shell_changes(command):
    """A shell command with a segment that writes (a read or search of a write verb is not one)."""
    return any(REDIRECT.search(part) or (SHELL_CHANGE.search(part) and not READ_ONLY_SHELL.match(part))
               for part in SHELL_SPLIT.split(command or '') if part.strip())


def delegation_finished(output):
    """A delegation answer with more than a launch notice or an id."""
    if not output or LAUNCH_ONLY.search(output) or re.fullmatch(r'\s*["\']?[\w.:/-]+["\']?\s*', output):
        return False  # a launch notice, or a bare id
    rest = re.sub(r'[\s{}\[\],"\':]+', '', ID_FIELD.sub(' ', output))
    return len(rest) >= 8


def acted(turn):
    """Evidence that the turn changed something: a file edit that shows on disk, a successful shell command that
    writes, a committed SQL write with a result, or a delegation that came back finished. Read-only shells and SQL,
    failed or unseen writes, calls without a result and delegation starts (a launch notice or an id) are not."""
    if any(write_applied(w) for w in turn.writes):
        return True
    runs = getattr(turn, 'tool_runs', None) or []
    if turn.shell_writes and not runs:
        return True  # an adapter without per-call results
    patched = any(w.get('hunks') or w.get('added') for w in turn.writes)
    for run in runs:
        name = (run.get('name') or '').lower().rsplit('.', 1)[-1]
        if run.get('ok') is not True:
            continue
        text = run.get('input') or ''
        if '*** Begin Patch' in text and patched:
            continue  # the patch's files were judged above: a wrapper call that succeeded is not the patch
        if name in SHELL and shell_changes(text):
            return True
        if (DELEGATE.search(run.get('name') or '') and name not in ('spawn_agent', 'sendmessage')
                and delegation_finished(run.get('output'))):
            return True
    for run in getattr(turn, 'db_runs', []):
        q = READ_EXEC.sub(' ', run.get('query') or '')
        if run.get('ok') is True and DB_WRITE.search(q) and not ROLLBACK.search(q):
            return True
    return False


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
    # a failed edit, or one that left the file as it was, changed nothing to report
    files = [w for w in doc_files(turn) if w.get('ok') is not False and not unchanged(w)]
    everything = '\n'.join(t for t in list(turn.answers) + list(turn.finals) if t)
    count = instruction_count(everything)
    rows = table_rows(final)
    names = ', '.join(os.path.basename(w['path']) for w in files[:4])
    small = small_change(files, turn) and count <= 1  # same rule as below: two instructions need their rows
    if files and not turn.subagent and rows is None and not small:
        # proportional: one instruction over a few changed lines may give the `지시:` and `작업 유형:` lines
        total = changed_total(files)
        short = total is not None and total <= SMALL_LINES and count <= 1
        if not (short and INSTRUCTION_LINE.search(everything) and TYPE_LINE.search(everything)):
            reasons.append('No per-instruction report: %s changed, but the final answer has no `| # | 지시 | 상태 | '
                           '위치·증거 |` table (one instruction over at most %d changed lines may give the `지시:` and '
                           '`작업 유형:` lines instead; so may a small code-behind change with one instruction). Add '
                           'it, one row per instruction with its evidence.' % (names, SMALL_LINES))
    elif files and not turn.subagent and rows is not None and count > rows:
        reasons.append('The per-instruction table has %d row(s), but the contract `지시:` lists %d instructions. Give '
                       'every instruction its own row with its status and evidence (not done → say so).'
                       % (rows, count))
    request = ace_hosts.unquoted(turn.request or '')
    asked = (ace_hints.EDITS.search(request) or APPLY_WORDS.search(request)) and not ace_hints.QUESTION.search(
        ace_hints.POLITE.sub('해', request))
    if asked and not acted(turn) and claims_change(ace_hosts.unquoted(final)):
        reasons.append('The final answer reports a change, but this turn wrote no file and ran no SQL write (read-only '
                       'commands, failed writes, calls without a result and a delegation that only started do not '
                       'count). Make the change now, or report it as not done.')
    return reasons


def work_reasons(turn):
    """work (task type, work contract, report) comes with every .sql/.cs edit except a small code-behind change."""
    files = doc_files(turn)
    if not files or 'work' in turn.skills or small_change(files, turn):
        return []
    return ['%s changed without the ACE work skill. Read work (task type, work contract, report) and its lessons, '
            'then check the changes and the report against it.' % ', '.join(os.path.basename(w['path'])
                                                                           for w in files[:4])]


def judge(turn):
    """Everything the Stop hook blocks on: file checks (analyze), the work skill and the report checks."""
    return analyze(turn) + work_reasons(turn) + report_reasons(turn)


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
