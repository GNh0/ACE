"""ACE Stop/SubagentStop hook for Claude Code, Codex and Google Antigravity. Prints nothing when fine.

  python -B ace_stop_check.py [--host claude|codex|antigravity|auto] [<Antigravity event>]

sql (or erp) skill used in the session: blocks once if this turn wrote or applied an SP with neither execution
evidence (rollback test, EXCEPT comparison) nor `실행 검증: 하지 않음 - <이유>`, or if a written SP fails check_sql.py.
csharp (or erp) skill used: blocks once if a written .cs fails check_designer.py (against the turn's original
when it can be rebuilt). No ACE skill used: blocks once to load it (csharp and erp together for a framework screen),
except for a small code-behind change (SMALL_LINES changed lines per file, SMALL_FILES files at most, no Designer file, no .sql, no caption/text
assignment): then only check_designer.py runs and blocks on a failure. Never blocks twice for one stop (stop_hook_active), never on its own errors;
ACE_HOOK=off turns it off. Host adapters: ace_hosts.py (Claude Code, Codex), ace_antigravity.py.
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
import ace_hosts  # noqa: E402

PROC = re.compile(r'\b(CREATE|ALTER)\s+(OR\s+ALTER\s+)?PROC(EDURE)?\b', re.I)
REAL_PROC = re.compile(r'\b(CREATE|ALTER)\s+(OR\s+ALTER\s+)?PROC(EDURE)?\s+(?!#)[\w\[]', re.I)
SKIP_REASON = re.compile(r'실행\s*검증\s*:\s*하지\s*않음\s*[-–—:]\s*\S')
COPY_NAME = re.compile(r'orig|backup|bak|before|원본', re.I)  # comparison copies are not deliverables
FIXTURE_DIR = re.compile(r'[\\/]comply(?:_\w+)?[\\/]', re.I)  # comply scenario fixtures and graded runs
MAX_LINES = 15
SMALL_LINES = 15  # changed lines per file
SMALL_FILES = 3   # files per turn
# A changed line that touches what the user sees or the designer: never a "small" change. Any string literal counts
# (a caption split over lines, a message text), and so do resources and the designer method.
CAPTION = re.compile(r'\.(Text|Caption|ToolTip|NullText|Hint)\s*\+?=(?!=)|Properties\.Items\.Add|ApplyResources'
                     r'|\bResources\b|\bInitializeComponent\b|["\']|[\uac00-\ud7a3]')
DESIGNER_IN_FILE = re.compile(r'\bvoid\s+InitializeComponent\s*\(')
MULTILINE_STRING = re.compile(r'"""|@"[^"\n]*\n|\$@"[^"\n]*\n|@\$"[^"\n]*\n')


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


FORMAT_ONLY = re.compile(r'서식\s*만|줄\s*만\s*맞춰|들여쓰기|결과(?:가)?\s*바뀌면\s*안\s*돼'
                         r'|\b(?:format.only|formatting only|preserve (?:behavior|results))\b', re.I)
REWRITE = re.compile(r'정리\s*해(?=$|[^가-힣]|줘|주세요)|우리\s*스타일로'
                     r'|다시\s*짜(?=$|[^가-힣]|줘|주세요)|재작성|새로\s*(?:작성|만들)'
                     r'|\b(?:rewrite|new (?:file|procedure|SP|screen)|copy.to.new)\b', re.I)
STYLE = {'120자 이하', '탭 문자 없음', '리터럴·주석·[...] 밖 소문자 없음', 'LEFT/RIGHT/FULL JOIN에 OUTER',
         '선행 쉼표(줄 끝 쉼표 없음)', '오른쪽 맞춤 절(  FROM / WHERE) 없음', 'INSERT 열 목록을 한 줄로 쓰지 않음',
         'INSERT 열 목록에 한 칸짜리 줄 없음(마지막 줄 제외)', '테이블 변수·OPENXML WITH 열은 한 줄에 하나',
         '긴 값 때문에 벌어진 칸(20칸 이상 공백) 없음', 'ON은 JOIN 다음 줄', 'SELECT 열은 한 줄에 하나(선행 쉼표)',
         '테이블(FROM/JOIN·쓰기 대상)에 DBO. 스키마 없음'}


def task_type(request, write):
    if write.get('added'):
        return 'rewrite'
    file = os.path.basename(write['path'])
    stem = os.path.splitext(file)[0]
    names = re.compile(r'(?<!\w)(?:' + re.escape(file) + '|' + re.escape(stem) + r')(?![A-Za-z0-9_])', re.I)
    clauses = re.split(r'[;\n,]|(?<=[.!?])\s+|(?<=하고)\s+(?=[`"\[]?[a-z0-9])', request, flags=re.I)
    named = [clause for clause in clauses if names.search(clause)]
    scope = ace_hosts.unquoted(' '.join(named) if named else request)
    if FORMAT_ONLY.search(scope):
        return 'format-only'
    return 'rewrite' if REWRITE.search(scope) else 'targeted'


def layout_lines(ck, raw, rule, lines):
    if rule in STYLE:
        return lines
    if rule in {'CONCAT( 없음(문자열은 +로 잇는다)', "N'…' 리터럴 없음"}:
        _, concat_semantic, _, unicode_semantic, _ = ck.string_findings(raw, ck.mask(raw))
        semantic = concat_semantic if rule.startswith('CONCAT') else unicode_semantic
        return [n for n in lines if n not in semantic]
    return []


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
    applied = evidence = False
    for q in turn.db:
        # Real procedure apply (not a #temp procedure) or dynamic ALTER.
        real = REAL_PROC.search(q)
        if real or (re.search(r"N?'ALTER'", q) and re.search(r'\bEXEC(UTE)?\s*\(', q, re.I)):
            applied = True
        # Rollback and EXCEPT comparisons, including temp-procedure comparisons.
        if not real and ((re.search(r'\bROLLBACK\b', q, re.I) and re.search(r'\bEXEC(UTE)?\s+[\w\[#@]', q, re.I))
                         or re.search(r'\bEXCEPT\b', q, re.I)):
            evidence = True
    if not (sp_files or applied or unnamed_sp):
        return []
    reasons = []
    if not evidence and not any(SKIP_REASON.search(t or '') for t in turn.finals):
        reasons.append('No SP execution verification was reported. Record scenario results from authorized tests, '
                       'or state `실행 검증: 하지 않음 - <이유>` in the user report.')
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
            mode = task_type(turn.request, w)
            unknown = w.get('original') is None and not w.get('added')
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


def small_change(files, turn=None):
    """A small code-behind edit (an event hookup, a condition): the rule documents add nothing there, the checker
    still runs. Designer code, SPs, captions/strings (the 2026-11-25 label case) and new files are never small.
    Claude Code only: its tool results carry the exact original; Codex/Antigravity originals are rebuilt from patches
    and can miss shell edits, so those hosts keep the full check. A turn at the write cap is never small."""
    if turn is not None and (getattr(turn, 'host', None) != 'claude' or len(turn.writes) >= ace_hosts.MAX_WRITES
                             or getattr(turn, 'shell_writes', False)):
        return False  # a file changed through the shell is not in the turn's writes: its size is unknown
    if not files or len(files) > SMALL_FILES:  # the same small fix on a few screens; more is a real change
        return False
    for w in files:
        path = (w.get('path') or '').lower()
        if not path.endswith('.cs') or path.endswith('.designer.cs'):
            return False
        text = ace_hosts.read_file(w['path']) or ''
        if DESIGNER_IN_FILE.search(text) or MULTILINE_STRING.search(text):
            return False
        lines = changed_lines(w)
        if lines is None or len(lines) > SMALL_LINES or any(CAPTION.search(l) for l in lines):
            return False
    return True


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
            mode = task_type(turn.request, w)
            rows = ck.run(w['path'], orig_text=None if mode == 'rewrite' else original)[0]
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
    missing = (langs | ({'erp'} if fw else set())) - turn.skills
    if 'erp' in turn.skills:
        missing -= {'sql', 'csharp'}  # erp carries both language checks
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
    reasons = analyze(turn)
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
            out = ace_antigravity.antigravity(event, data, analyze, report_notes)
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
