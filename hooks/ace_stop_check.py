"""Stop checks for Claude, Codex and Antigravity; PostToolUse records AG evidence only."""
import os
import sys
import ace_io


def main(argv):
    host = ace_io.host(argv)
    event = next((a for a in argv if a in ('PreInvocation', 'PreToolUse', 'PostToolUse', 'Stop')), 'Stop')
    ag = host == 'antigravity'
    out = None
    if not ace_io.disabled():
        try:
            data = ace_io.event()
            if ag:
                import ace_antigravity
                checks = (judge, report_notes) if event == 'Stop' else (None,)
                out = ace_antigravity.antigravity(event, data, *checks)
            elif not data.get('stop_hook_active'):
                out = stop_hook(data, host)
        except Exception:
            pass  # Stop is advisory on internal errors
    if ag and not isinstance(out, dict):
        out = {'decision': 'allow'} if event == 'PreToolUse' else {}
    if out is not None:
        import json
        sys.stdout.write(json.dumps(out))


if __name__ == '__main__' and (ace_io.disabled() or (
        ace_io.host(sys.argv) == 'antigravity' and 'PostToolUse' in sys.argv)):
    sys.exit(main(sys.argv[1:]))

import re
from contextvars import ContextVar
from functools import wraps
import ace_hosts

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AFTER_BLOCK = ace_io.AFTER_BLOCK
_snapshot = ContextVar('judge', default=None)


def once(fn):
    """Paths by value, writes by identity. Nothing survives judge(), even on error."""
    def key_of(value):
        if isinstance(value, list):
            return tuple(map(id, value))
        return value if isinstance(value, str) else id(value)

    @wraps(fn)
    def call(*args, **kwargs):
        cache = _snapshot.get()
        if cache is None or kwargs:
            return fn(*args, **kwargs)
        key = fn, tuple(map(key_of, args))
        if key not in cache:
            cache[key] = fn(*args)
        return cache[key]
    return call


@once
def exists(path):
    return os.path.isfile(path)


@once
def read_file(path):
    return ace_hosts.read_file(path)


@once
def texts_of(turn):
    return list(getattr(turn, 'answers', [])) + list(turn.finals)


@once
def contract_of(turn):
    return contract_types(texts_of(turn))


PROC = re.compile(ace_hosts.PROC_HEAD + r'\b', re.I)
REAL_PROC = re.compile(ace_hosts.PROC_HEAD + r'\s+(?!#)[\w\[]', re.I)  # not a #temp procedure
SKIP_REASON = re.compile(r'실행\s*검증\s*:\s*하지\s*않음\s*[-–—:]\s*\S')
COPY_NAME = re.compile(r'_bak(?:_\w+)?(?:\.designer)?\.\w+$', re.I)  # `_BAK` backups (work files.md)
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
    scripts = os.path.join(ROOT, 'skills', skill, 'scripts')
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    return __import__(module)


def used(turn, skill):
    return skill in turn.skills or 'erp' in turn.skills


def finding_list(fails):
    more = len(fails) - MAX_LINES
    return '\n'.join(fails[:MAX_LINES]) + ('\n- %d more' % more if more > 0 else '')


def fail_block(fails, script):
    return script + ': fix in scope and rerun:\n' + finding_list(fails)


def work_copy(path):
    return bool(COPY_NAME.search(os.path.basename(path)))


@once
def deliverables(turn, ext):
    return [w for w in turn.writes if (w['path'] or '').lower().endswith(ext)
            and not work_copy(w['path']) and not FIXTURE_DIR.search(w['path'])]


def failures(ck, path, results):
    return ['- %s: %s: %s' % (os.path.basename(path), item, ' / '.join(x for x in (ck.fmt_lines(ls, 8), note) if x))
            for st, item, ls, note in results if st == ck.FAIL]


def sql_caller(ck, turn, raw):
    """How the screen calls this SP (trn / plain / a save call), read from the .cs files of this turn."""
    proc = ck.procedure(raw, ck.mask(raw))
    if not proc or not ck.SAVE_CALLS:
        return 'unknown'
    names = '|'.join(map(re.escape, ck.SAVE_CALLS))
    invocation = re.compile(r'\b(' + names + r')\s*\(\s*"(?:[A-Z0-9_]+\.)?' + re.escape(proc) + r'"\s*[,)]', re.I)
    paths = turn.caller_paths + [w['path'] for w in deliverables(turn, '.cs')]
    comments_or_literals = re.compile(r'//[^\n]*|/\*.*?\*/|@"(?:""|[^"])*"|"(?:\\.|[^"\\])*"', re.S)

    def code_only(path):
        return comments_or_literals.sub(lambda m: ' ' if m.group().startswith('/') else m.group(),
                                        read_file(path) or '')

    modes = {ck.SAVE_CALLS[m.group(1).lower()] for path in list(dict.fromkeys(paths))[-32:]
             for m in invocation.finditer(code_only(path))}
    return next(iter(modes)) if len(modes) == 1 else 'unknown'


def sql_finding(ck, path, row):
    _, item, lines, note = row
    location = os.path.basename(path) + (':' + ','.join(str(n) for n in lines[:8]) if lines else '')
    return '- %s: %s%s' % (location, ck.item_label(item), ' / ' + note if note else '')


SQL_KIND = re.compile(r'\bSP(?![A-Za-z0-9])|프로시저|쿼리|\.sql\b|\bprocedure\b', re.I)
CS_KIND = re.compile(r'화면|폼|디자이너|그리드|코드\s*비하인드|\.cs\b|\b(?:screen|form|designer|grid)\b', re.I)
TYPE_LABELS = (('format-only', re.compile(r'동작\s*보존\s*정리|서식\s*(?:만|정리)|format.only', re.I)),
               ('rewrite', re.compile(r'재작성|\brewrite\b', re.I)),
               ('targeted', re.compile(r'지정\s*수정|\btargeted\b', re.I)))
TYPE_LINE = re.compile(r'^[ \t>*-]*(?:\*\*)?작업\s*유형(?:\*\*)?\s*[:：]\s*(.*)$', re.M)
OBJECT_PAIR = re.compile(r'^\s*[-*·•]?\s*(.+?)\s*(?:=|:|：|→)\s*(.+?)\s*$')
PROC_NAME = re.compile(ace_hosts.PROC_HEAD + r'\s+(?:\[?\w+\]?\s*\.\s*)?\[?(\w+)\]?', re.I)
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
                if not re.match(r'^[ \t]*[-*·•]', line) or not type_label(line):
                    break
                rows.append(line)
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
        m = PROC_NAME.search(read_file(path) or write.get('body') or '')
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


@once
def new_object(turn, write):
    """Saving an existing DB object to a new file is not a rewrite."""
    if not write.get('added'):
        return False
    text = read_file(write.get('path') or '') or write.get('body') or ''
    if re.search(r'^\s*ALTER\s+PROC', text, re.I | re.M):
        return False
    m = PROC_NAME.search(text)
    if m:
        read = re.compile(r'(?:sp_helptext|OBJECT_DEFINITION|OBJECT_ID|sql_modules|sp_help)\b[^;]*?\b'
                          + re.escape(m.group(1)) + r'\b', re.I)
        if any(read.search(q) for q in turn.db):
            return False
    return True


@once
def task_type(turn, write):
    return contract_type(contract_of(turn), write) or ('rewrite' if new_object(turn, write) else 'targeted')


SIBLING_LINE = re.compile(r'^[ \t>*-]*(?:\*\*)?형제\s*파일(?:\*\*)?\s*[:：]\s*\S', re.M)
ASSIGN_LINE = re.compile(r'^[ \t>*-]*(?:\*\*)?배정(?:\*\*)?\s*[:：][^\n]*\d\s*%', re.M)  # with usage read
WORKER_ENV = ('ACE_DISPATCH_CHILD',)  # a dispatch worker was already routed


def reviewable_size(files):
    if len(files) > SMALL_FILES:
        return False
    for w in files:
        lines = changed_lines(w)
        if w.get('added') or lines is None or len(lines) > SMALL_LINES:
            return False
    return True


def filenames(files):
    return ', '.join(os.path.basename(w['path']) for w in files[:4])


def work_notes(turn, files):
    if getattr(turn, 'subagent', False):
        return []
    texts = texts_of(turn)
    notes = []
    small = reviewable_size(files)
    reviewed = 'review' in turn.skills or 'review' in turn.docs or getattr(turn, 'delegated', False)
    if not reviewed and not small and any(task_type(turn, w) != 'format-only' for w in files):
        notes.append('No fresh-eyes review for %s. See work/SKILL.md#finish.' % filenames(files))
    new = [os.path.basename(w['path']) for w in files if new_object(turn, w)]
    if new and not any(SIBLING_LINE.search(t or '') for t in texts):
        notes.append('Missing 형제 파일: for %s. See work/SKILL.md#start.' % ', '.join(new[:4]))
    routed = getattr(turn, 'delegated', False) or any(os.environ.get(k) for k in WORKER_ENV)
    if not routed and not small and not any(ASSIGN_LINE.search(t or '') for t in texts):
        notes.append('Missing 배정: with usage. See work/SKILL.md#start.')
    return notes


def type_notes(turn, files):
    texts = texts_of(turn)
    if getattr(turn, 'subagent', False) or any(TYPE_LINE.search(t or '') for t in texts):
        return []
    assumed = [os.path.basename(w['path']) for w in files if not new_object(turn, w)]
    if not assumed:
        return []
    return ['Missing 작업 유형: %s assumed 지정 수정. See work/SKILL.md#scope.' % ', '.join(assumed[:4])]


def layout_lines(ck, raw, rule, lines):
    if rule in STYLE:
        return lines
    if rule in {'CONCAT( 없음(문자열은 +로 잇는다)', "N'…' 리터럴 없음"}:
        _, concat_semantic, _, unicode_semantic, _ = ck.string_findings(raw, ck.mask(raw))
        semantic = concat_semantic if rule.startswith('CONCAT') else unicode_semantic
        return [n for n in lines if n not in semantic]
    return []


DB_LINE = re.compile(r'^[ \t>*-]*(?:\*\*)?DB(?:\*\*)?\s*[:：]\s*(.+)$', re.M)
# The template's mode word at the start of the `DB:` value; a sentence ("DB에는 반영하지 않았습니다") names no mode.
DB_LABELS = (('text', re.compile(r'텍스트\s*만|text only', re.I)), ('rollback', re.compile(r'롤백|rollback', re.I)),
             ('keep', re.compile(r'(?:테스트\s*)?데이터\s*유지|keep test data', re.I)),
             ('apply', re.compile(r'반영(?![가-힣])|apply\b', re.I)))
DATA_WRITE = re.compile(r'\b(?:INSERT\s+(?:INTO\s+)?|UPDATE\s+|DELETE\s+(?:FROM\s+)?|MERGE\s+(?:INTO\s+)?)(?![#@])[\[\w]',
                        re.I)
EXEC = re.compile(r'\bEXEC(?:UTE)?\s+(?:@\w+\s*=\s*)?[\w\[#]', re.I)
ROLLBACK = re.compile(r'\bROLLBACK\b', re.I)


@once
def db_mode(turn):
    """The evidence check assumes rollback if the agent gave no clear DB line."""
    found = None
    for text in texts_of(turn):
        for m in DB_LINE.finditer(text or ''):
            value = m.group(1).lstrip(' *`')
            kinds = [kind for kind, rx in DB_LABELS if rx.match(value)]
            if len(kinds) == 1:
                found = kinds[0]
    return found or 'rollback'


@once
def db_runs(turn):
    return getattr(turn, 'db_runs', None) or [{'query': q, 'ok': None} for q in turn.db]


def execution_evidence(turn):
    committed_ok = db_mode(turn) in ('keep', 'apply')
    for run in db_runs(turn):
        q = run.get('query') or ''
        if run.get('ok') is not True or REAL_PROC.search(q):
            continue  # the apply itself ran nothing
        if (re.search(r'\bEXCEPT\b', q, re.I) or (EXEC.search(q) and (ROLLBACK.search(q) or committed_ok))
                or re.search(r'\bDECLARE\s+@[\s\S]*\bSELECT\b[\s\S]*\bFROM\b', q, re.I)):
            return True
    return False


def sql_reasons(turn):
    if not used(turn, 'sql'):
        return []
    sp_files, fix_files = [], []
    for w in deliverables(turn, '.sql'):
        if not exists(w['path']):  # a path only named in a command or a test string
            continue
        text = read_file(w['path']) or ''
        if PROC.search(w['body']) or PROC.search(text):
            sp_files.append(w)
        elif DATA_WRITE.search(text):  # a standalone data-fix script: the same SQL rules, no execution evidence
            fix_files.append(w)
    unnamed_sp = any(not w['path'] and PROC.search(w['body']) for w in turn.writes)
    applied = False
    for run in db_runs(turn):
        q = run.get('query') or ''
        # Real procedure apply (not a #temp procedure) or dynamic ALTER; a failed one changed nothing.
        if run.get('ok') is not False and (REAL_PROC.search(q) or (
                re.search(r"N?'ALTER'", q) and re.search(r'\bEXEC(UTE)?\s*\(', q, re.I))):
            applied = True
    reasons = []
    if ((sp_files or applied or unnamed_sp) and db_mode(turn) != 'text' and not execution_evidence(turn)
            and not any(SKIP_REASON.search(t or '') for t in turn.finals)):
        reasons.append('No SP execution verification (%s). See sql/references/verify.md or report '
                       '실행 검증: 하지 않음 - <이유>.' % db_mode(turn))
    if not (sp_files or fix_files):
        return reasons
    fails, existing, unclassified = [], [], []
    try:
        ck = checker()
    except Exception:
        return reasons
    for w in sp_files + fix_files:
        p = w['path']
        try:
            raw = ck.read_sql(p)
            if '\x00' in raw:  # BOM-less UTF-16 read as UTF-8 by the checker: use this hook's decoding
                raw = (read_file(p) or raw).replace('\r', '\n')
            caller = sql_caller(ck, turn, raw)
            mode = task_type(turn, w)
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
        turn.notes.append('Pre-existing SQL (check_sql.py):\n' + finding_list(existing))
    if unclassified:
        turn.notes.append('check_sql.py: no reliable original:\n'
                          + finding_list(unclassified))
    return reasons


@once
def changed_lines(w):
    """Changed (added + removed) lines of one write against the turn's original; None when unknown."""
    if w.get('added') or not w.get('path') or not exists(w['path']):
        return None
    if w.get('original') is None:  # newer Claude Code: hunks only (ace_hosts patch_lines), else unknown
        return w.get('patch_lines')
    cur = read_file(w['path'])
    if cur is None:
        return None
    cur = cur.replace('\r\n', '\n')
    import difflib
    diff = list(difflib.unified_diff(w['original'].splitlines(), cur.splitlines(), lineterm='', n=0))[2:]
    return [l[1:] for l in diff if l[:1] in '+-']


def in_multiline_string(text, lines):
    inside = set()
    for m in MULTILINE_SPAN.finditer(text):
        if '\n' in m.group():  # the whole source lines the string spans
            first = text.rfind('\n', 0, m.start()) + 1
            last = text.find('\n', m.end())
            inside |= {l.strip() for l in text[first:last if last >= 0 else len(text)].split('\n') if l.strip()}
    return any(l.strip() in inside for l in lines if l.strip())


@once
def small_change(files, turn=None):
    """Only known-size code-behind edits; exclude captions, shell writes and truncated turns."""
    if turn is not None and (len(turn.writes) >= ace_hosts.MAX_WRITES or getattr(turn, 'shell_writes', False)):
        return False
    if not files or len(files) > SMALL_FILES:
        return False
    for w in files:
        path = (w.get('path') or '').lower()
        if not path.endswith('.cs') or path.endswith('.designer.cs'):
            return False
        text = read_file(w['path']) or ''
        if DESIGNER_IN_FILE.search(text):
            return False
        lines = changed_lines(w)
        if (lines is None or len(lines) > SMALL_LINES or any(CAPTION.search(l) for l in lines)
                or in_multiline_string(text, lines)):
            return False
    return True


def designer_siblings(path, limit=6):
    """Same-folder .Designer.cs files for check_designer.py --sibling, newest first; never the file or a backup."""
    if not (path or '').lower().endswith('.designer.cs'):
        return []
    folder = os.path.dirname(os.path.abspath(path))
    me = os.path.normcase(os.path.abspath(path))
    try:
        found = [os.path.join(folder, n) for n in os.listdir(folder)
                 if n.lower().endswith('.designer.cs') and not work_copy(n)]
        found = [p for p in found if os.path.normcase(p) != me and os.path.isfile(p)]
        found.sort(key=os.path.getmtime, reverse=True)
    except OSError:
        return []
    return found[:limit]


def csharp_reasons(turn, force=False):
    files = deliverables(turn, '.cs') if force or used(turn, 'csharp') else []
    if not files:
        return []
    fails, broken = [], []
    try:
        ck = checker('csharp', 'check_designer')
    except Exception:
        ck = None
    for w in files:
        if not exists(w['path']):
            continue
        try:
            original = w['original']
            orig = None if task_type(turn, w) == 'rewrite' else original
            rows = ck.run(w['path'], siblings=designer_siblings(w['path']), orig_text=orig)[0]
            if original is None and not w.get('added'):
                changed = ace_hosts.hunk_lines(read_file(w['path']) or '', w)
                rows = [(st, item, touched, note) for st, item, lines, note in rows
                        if (touched := [line for line in lines if line in changed])]
            fails += failures(ck, w['path'], rows)
        except Exception:  # one file the checker cannot read never hides another file's failures
            broken.append(os.path.basename(w['path']))
    reasons = [fail_block(fails, 'check_designer.py')] if fails else []
    if force and broken:  # the skill check was skipped for this small change, so the checker must have run
        reasons.append('check_designer.py unavailable for %s. See csharp/SKILL.md.' % ', '.join(broken[:4]))
    return reasons


def framework_pattern():
    import json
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


FRAMEWORK = None
LANG = {'.sql': 'sql', '.cs': 'csharp'}


@once
def doc_files(turn):
    """.sql/.cs deliverables that exist (a path only mentioned in a command or a test string is not an edit)."""
    return [w for ext in LANG for w in deliverables(turn, ext) if exists(w['path'])]


def is_framework(files):
    profile = FRAMEWORK or (files and framework_pattern())
    return bool(profile) and any(
        profile.search(w['path']) or (w['path'].lower().endswith('.cs')
                                        and profile.search((read_file(w['path']) or '')[:20000]))
        for w in files)


def doc_reasons(turn, small=False):
    files = doc_files(turn)
    if not files or small:
        return []
    # erp is for business logic: .sql the user asked to keep format-only (layout, no result change) skips it
    fw = is_framework([w for w in files if not (kind_of(w) == 'sql' and task_type(turn, w) == 'format-only')])
    langs = {LANG[os.path.splitext(w['path'])[1].lower()] for w in files}
    missing = (langs | ({'erp'} if fw else set())) - turn.skills  # erp never stands in for sql or csharp
    reasons = []
    if missing:
        reasons.append('%s: missing skills. Read skills/<name>/SKILL.md: %s.' %
                       (filenames(files), ', '.join(sorted(missing))))
    read = getattr(turn, 'docs_before_write', None)
    read = turn.docs if read is None else read
    unread = sorted(s for s in (langs | ({'erp'} & turn.skills)) if s in turn.skills and s not in read)
    if unread:
        reasons.append('Missing task references before edit. See skills/<name>/SKILL.md: ' + ', '.join(unread))
    return reasons


def analyze(turn):
    files = doc_files(turn)
    small = small_change(files, turn)
    reasons = doc_reasons(turn, small) + sql_reasons(turn) + csharp_reasons(turn, force=small)
    if files and not small:
        turn.notes += type_notes(turn, files) + work_notes(turn, files)
    return reasons


REPORT_TABLE = re.compile(r'^[ \t>]*\|\s*#\s*\|\s*(?:\*\*)?지시', re.M)
INSTRUCTION_LINE = re.compile(r'^[ \t>*-]*(?:\*\*)?지시(?:\*\*)?\s*[:：]\s*\S', re.M)
CLAIM = re.compile(r'(?:수정|변경|반영|적용|추가|삭제|교체)\s*(?:했습니다|했어요|했다|하였습니다|완료|됐습니다|되었습니다|됐어요)'
                   r'|(?:고쳤|바꿨|넣었|뺐|지웠)(?:습니다|어요|다)')
EARLIER = re.compile(r'(?:이미|앞서|지난|아까|이전|전에|기존에|예전에|원래|어제|그때)\s*\S*\s*$')


@once
def unchanged(w):
    if not isinstance(w.get('original'), str) or not w.get('path'):
        return False
    current = read_file(w['path'])
    return current is not None and current.replace('\r\n', '\n') == w['original'].replace('\r\n', '\n')


def acted(turn):
    if any(w.get('ok') is not False and not unchanged(w) for w in turn.writes):
        return True
    if getattr(turn, 'shell_acted', False) or getattr(turn, 'delegated', False):
        return True
    return any(run.get('ok') is True and sql_writes(run.get('query') or '')
               and not ROLLBACK.search(run.get('query') or '') for run in db_runs(turn))


def sql_writes(query):
    import ace_db_guard
    try:
        return ace_db_guard.sql_effect(query) != 'read'
    except (ValueError, RecursionError):
        return True


def claims_change(final):
    return any(not EARLIER.search(final[max(0, m.start() - 16):m.start()]) for m in CLAIM.finditer(final))


def report_reasons(turn):
    """Only police completion claims in reports, not ordinary answers about past changes."""
    final = '\n'.join(t for t in turn.finals if t)
    everything = '\n'.join(t for t in texts_of(turn) if t)
    reasons = []
    files = [w for w in doc_files(turn) if w.get('ok') is not False and not unchanged(w)]
    reported = REPORT_TABLE.search(final) or INSTRUCTION_LINE.search(everything)
    if files and not reported and not getattr(turn, 'subagent', False) and not small_change(files, turn):
        reasons.append('No per-instruction report for %s. See work/references/report.md.' % filenames(files))
    if reported and not acted(turn) and claims_change(ace_hosts.unquoted(final)):
        reasons.append('Claimed a change but wrote no file and showed no DB write. Check work/references/report.md.')
    return reasons


def work_reasons(turn):
    files = doc_files(turn)
    if not files or 'work' in turn.skills or small_change(files, turn):
        return []
    return ['%s changed without the ACE work skill. Read work/SKILL.md.' % filenames(files)]


def judge(turn):
    token = _snapshot.set({})
    try:
        return analyze(turn) + work_reasons(turn) + report_reasons(turn)
    finally:
        _snapshot.reset(token)


def report_notes(turn):
    """Return non-blocking findings not already listed in the final report."""
    final = '\n'.join(t for t in turn.finals if t)
    missing = []
    for note in turn.notes:
        if not note.startswith('Pre-existing'):
            missing.append(note)
        elif any(row.split(': ', 1)[0][2:] not in final for row in note.splitlines() if ': ' in row and row.startswith('- ')):
            missing.append('Report locations only. Do not edit:\n' + note)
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
        return {'decision': 'block', 'reason': '[ACE] ' + '\n\n'.join(reasons + notes) + AFTER_BLOCK}
    return {'systemMessage': '[ACE] ' + '\n\n'.join(notes)} if notes else None


if __name__ == '__main__':
    main(sys.argv[1:])
