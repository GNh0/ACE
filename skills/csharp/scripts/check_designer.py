"""Static checks for Designer files and code-behind changes."""
from collections import Counter
import os
import re
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../../sql/scripts')))
import ace_lang
from ace_lang import CHECK, FAIL, PASS, profile_dir, read_text


def load_framework():
    return ace_lang.load_profile('designer.json')


FW = load_framework()
# 프로필 컨트롤의 생성자 base.Size. --project에서 컨트롤 소스를 찾으면 그 값을 쓴다
CTRL_PREFIX = FW.get('control_prefix') or None
LABEL = FW.get('label_type') or None
DEFAULTS = {k: tuple(v) for k, v in FW.get('defaults', {}).items()}
EXTRA_W = {k: set(v) for k, v in FW.get('extra_width', {}).items()}  # erp controls.md 날짜 블록의 폭
SINGLE = set(FW.get('single_line', []))
# 이름 접두어(erp controls.md#names): DevExpress 형식 + 프로필 컨트롤(designer.json name_prefix)
PREFIX = {'SimpleButton': 'btn', 'GroupControl': 'grp', 'GridControl': 'grd', 'GridView': 'gvw',
          'BandedGridView': 'gvw', 'SplitterControl': 'splitter|split', 'RepositoryItemLookUpEdit': 'rpscbo',
          'RepositoryItemButtonEdit': 'rpsbtn', 'RepositoryItemCheckEdit': 'rpschk', 'RepositoryItemSpinEdit': 'rpsSpin',
          'TreeList': 'treeList'}
PREFIX.update(FW.get('name_prefix', {}))
DEFAULT_NAME = re.compile(r'^(' + (re.escape(CTRL_PREFIX) + r'[A-Za-z]+|' if CTRL_PREFIX else '') + r'gridColumn|bandedGridColumn|gridBand|gridView|bandedGridView|gridControl'
                          r'|repositoryItem[A-Za-z]+|labelControl|textEdit|simpleButton|panelControl|groupControl'
                          r'|splitterControl|treeListColumn|xtraTabPage|xtraTabControl|checkEdit|lookUpEdit)\d+$')
TABLE = re.compile(r'^(Tab\d)?[A-Z]{2}\d{3}T\d?$')
# 기준 프로젝트 화면의 그리드 역할 이름(designer.json grid_roles). 목록 List, 상세 Detail, 테이블 기준 grd<테이블>은 따로 허용
ROLES = set(FW.get('grid_roles', [])) | {'List', 'Detail'}
# erp controls.md 블록 필수 줄: 버튼은 사용자 화면 100%, Mask·Display/ValueMember는 82~92%라 [확인]
REQUIRED = {k: tuple(v) for k, v in FW.get('required', {}).items()}
USUAL = {k: tuple(v) for k, v in FW.get('usual', {}).items()}
SKIP_LAYOUT = {'TableLayoutPanel', 'FlowLayoutPanel', 'LayoutControl'}


def pair(v, kind='Size'):
    m = re.search(kind + r'\(\s*(-?\d+)\s*,\s*(-?\d+)\s*\)', v or '')
    return tuple(map(int, m.groups())) if m else None


def summary_has_count(text):
    return 'SummaryItemType.Count' in text or re.search(r'\bCount\s*,', text)


class Designer(object):
    def __init__(self, text):
        self.types, self.props, self.parent, self.cols, self.events, self.main = {}, {}, {}, {}, [], {}
        self.parent_line = {}
        self.summ = dict(re.findall(r'this\.(\w+)\.Summary\.AddRange\((.*?)\}\);', text, re.S))
        self.has_count = 'SummaryItemType.Count' in text
        lines = text.split('\n')
        start = next((i for i, l in enumerate(lines) if 'void InitializeComponent' in l), 0)
        view = owner = None
        for i in range(start, len(lines)):
            l, n = lines[i], i + 1
            if not (view or owner):
                m = re.match(r'\s*this\.(?:(\w+)\.Columns|(?:(\w+)\.)?Controls)\.AddRange\(', l)
                if m:
                    view = m.group(1)
                    if view:
                        self.cols[view] = []
                    else:
                        owner = m.group(2) or 'this'
                    l = l.split('{', 1)[-1]
            if view or owner:
                for c in re.findall(r'this\.(\w+)', l):
                    if view:
                        self.cols[view].append((c, n))
                    else:
                        self.parent[c], self.parent_line[c] = owner, n
                if '}' in l:
                    view = owner = None
                continue
            m = re.match(r'\s*this\.(\w+)\s*=\s*new\s+([\w.]+)\s*\(', l)
            if m:
                self.types[m.group(1)] = (m.group(2).split('.')[-1], n)
                continue
            m = re.match(r'\s*this\.(?:(\w+)\.)?Controls\.Add\(this\.(\w+)\)', l)
            if m:
                self.parent[m.group(2)], self.parent_line[m.group(2)] = m.group(1) or 'this', n
                continue
            m = re.match(r'\s*this\.([\w.]+?)\s*\+=', l)
            if m:
                self.events.append((m.group(1), n))
                continue
            m = re.match(r'\s*this\.(\w+)\.([\w.]+)\s*=\s*(.*?);?\s*$', l)
            if m:
                self.props.setdefault(m.group(1), {})[m.group(2)] = (m.group(3), n)
                if m.group(2) == 'MainView':
                    self.main[m.group(1)] = m.group(3).replace('this.', '')

    def typ(self, name):
        return self.types.get(name, ('', 0))[0]

    def prop(self, name, key):
        return self.props.get(name, {}).get(key, (None, 0))

    def line(self, name):
        return self.types.get(name, ('', 0))[1]

    def size(self, name, defaults):
        s = pair(self.prop(name, 'Size')[0]) or defaults.get(self.typ(name))
        w, h = self.prop(name, 'Width')[0], self.prop(name, 'Height')[0]
        if s and (w or h):
            s = (int(w) if w and w.isdigit() else s[0], int(h) if h and h.isdigit() else s[1])
        return s

    def grid_suffixes(self):
        return {g[3:] for g in self.main if g.startswith('grd')}

    def view_has_count(self, v):
        return any(summary_has_count(self.summ.get(c, '')) for c, _ in self.cols.get(v, []))

    def role_has_count(self, g, single_grid=False):
        sfx = g.removeprefix('grd')
        single = single_grid and len(self.main) == 1 and TABLE.match(sfx)
        for grid, view in self.main.items():
            other = grid.removeprefix('grd')
            if (other.lower() == sfx.lower() or single and TABLE.match(other)) and self.view_has_count(view):
                return True
        return False


def find_project(path):
    d = os.path.dirname(os.path.abspath(path))
    while d and os.path.dirname(d) != d:
        try:
            if any(f.endswith('.sln') for f in os.listdir(d)):
                return d
        except OSError:  # an unreadable parent folder is not a solution
            pass
        d = os.path.dirname(d)
    return None


_PROJECTS = {}  # one solution scan per run: the Stop hook checks several files of the same solution


def file_evidence(path):
    text = read_text(path)
    name = os.path.basename(os.path.normcase(path))
    suffixes, size = set(), {}
    if name.lower().endswith('.designer.cs'):
        suffixes.update(re.findall(r'this\.grd(\w+)\.MainView\s*=', text))
    elif CTRL_PREFIX and name.lower().startswith(CTRL_PREFIX.lower()):
        m = re.search(r'^\s*base\.Size\s*=\s*new\s+(?:System\.Drawing\.)?Size\((\d+),\s*(\d+)\)', text, re.M)
        if m:
            size[os.path.splitext(name)[0]] = tuple(map(int, m.groups()))
    return set(re.findall(r'\w+', text)), suffixes, size

def scan_project(root):
    """Cache per-file evidence, not source text: each target excludes itself."""
    key = os.path.normcase(os.path.abspath(root))
    if key not in _PROJECTS:
        evidence, broken = {}, []
        for d, dirs, files in os.walk(root, onerror=broken.append):
            dirs[:] = [x for x in dirs if x.lower() not in ('bin', 'obj', 'backup', '.svn', '.git', 'packages')]
            for f in files:
                if f.lower().endswith('.cs') and 'BAK' not in f.upper():
                    p = os.path.join(d, f)
                    try:
                        evidence[os.path.normcase(os.path.abspath(p))] = file_evidence(p)
                    except (OSError, ValueError):
                        broken.append(p)
        _PROJECTS[key] = (evidence, bool(broken))
    return _PROJECTS[key]


def project_info(root, self_path):
    """(constructor default sizes, grid suffixes of the project's screens, identifiers of the other .cs files or None
    when the solution is unknown or not fully readable)"""
    defaults, suffixes = {}, set()
    if not root:
        return defaults, suffixes, None
    evidence, broken = scan_project(root)
    me = os.path.normcase(os.path.abspath(self_path))
    words = set()
    for p, (names, grids, size) in evidence.items():
        if p != me:
            words.update(names)
            suffixes.update(grids)
            defaults.update(size)
    return defaults, suffixes, None if broken else words


def first_locked(d, v):
    """편집 안 되는 보이는 열 중 VisibleIndex가 가장 작은 열(뷰 전체 Editable=false면 첫 보이는 열)."""
    view_ro = d.prop(v, 'OptionsBehavior.Editable')[0] == 'false' or d.prop(v, 'OptionsBehavior.ReadOnly')[0] == 'true'
    vis = []
    for c, _ in d.cols.get(v, []):
        if c not in d.types or d.prop(c, 'Visible')[0] != 'true':
            continue
        ro = (view_ro or d.prop(c, 'OptionsColumn.AllowEdit')[0] == 'false'
              or d.prop(c, 'OptionsColumn.ReadOnly')[0] == 'true')
        vi = d.prop(c, 'VisibleIndex')[0] or ''
        if ro:
            vis.append((int(vi) if vi.lstrip('-').isdigit() else 999, c))
    return min(vis)[1] if vis else None


def check_designer(raw, orig, sibs, defaults, proj_suffixes, proj_words=None):
    d = Designer(raw)
    o = Designer(orig) if orig is not None else None
    # 이름은 새 컨트롤만, 배치·크기·정렬은 새 컨트롤과 속성을 바꾼 기존 컨트롤만 판정한다
    vals = lambda x, n: {k: v[0] for k, v in x.props.get(n, {}).items()}
    added = {n: None for n in d.types if not o or n not in o.types}
    new = {n: None for n in d.types if n in added or vals(o, n) != vals(d, n) or o.parent.get(n) != d.parent.get(n)}
    r = []

    def item(name, ls, note='', st=FAIL):
        r.append((st if ls else PASS, name, sorted(set(ls)), note))

    def details(name, rows, limit=6, review=False, suffix=''):
        lines = [ln for ln, _ in rows]
        note = ', '.join(msg for _, msg in rows[:limit]) + suffix
        if not review:
            item(name, lines, note)
        elif rows:  # Notices retain order and duplicate lines.
            r.append((CHECK, name, lines, note))

    # Phantom members (a regenerated Designer kept a property the library does not have): on the project's own control
    # types, a property name found in no other .cs file of the solution and not in the original fails; when the
    # solution is unknown or could not be read completely, a name absent from the siblings is only listed.
    known = set(re.findall(r'\w+', orig or '')) | {w for x in sibs for p in x.props.values() for k in p
                                                   for w in k.split('.')}
    bad, unsure = [], []
    for n in d.types:
        if not (CTRL_PREFIX and d.typ(n).lower().startswith(CTRL_PREFIX.lower())):
            continue
        for k, (_, ln) in d.props.get(n, {}).items():
            leaf = k.split('.')[-1]
            if leaf not in known and (proj_words is None or leaf not in proj_words):
                (bad if proj_words is not None else unsure).append((ln, '%s.%s' % (n, k)))
    details('No phantom members (absent from the target solution and the original)', bad, 8)
    details('Unverified members (solution not scanned or not fully readable)', unsure, 8, True)

    bad, notes = [], []
    for n in new:
        if d.typ(n) != LABEL:
            continue
        for key, ok in (('Appearance.TextOptions.HAlignment', 'Far'), ('Appearance.TextOptions.VAlignment', 'Center'),
                        ('AutoSizeMode', 'None')):
            v, ln = d.prop(n, key)
            if v is not None and not v.endswith('.' + ok):
                bad.append(ln)
                notes.append('%s.%s=%s' % (n, key.split('.')[-1], v.split('.')[-1]))
    item('Label alignment (Far/Center) and AutoSizeMode=None', bad, ', '.join(notes[:6]))

    bad, notes, tall = [], [], []
    for n in new:
        t = d.typ(n)
        if t not in SINGLE and t != LABEL:
            continue
        s = d.size(n, defaults)
        # Do not flag existing controls whose height did not change from original (e.g. width-only edit, tall QR input)
        was = o.size(n, defaults) if o is not None and n in o.types else None
        if s and s[1] != 25 and not (was and was[1] == s[1]):
            (tall if t == LABEL and s[1] > 25 else bad).append(d.prop(n, 'Size')[1] or d.line(n))
            notes.append('%s height %d' % (n, s[1]))
        for key, free in (('MaximumSize', 65535), ('MinimumSize', 0)):  # free = constructor default (unbounded)
            v, ln = d.prop(n, key)
            ov = pair(o.prop(n, key)[0]) if o is not None and n in o.types else None
            size = pair(v)
            if size and size[1] not in (25, free) and not (ov and ov[1] == size[1]):
                bad.append(ln)
                notes.append('%s.%s' % (n, key))
    # CHECK item: user may request a taller height; hook does not block, verify against user request in report
    item('Label/single-line input height 25 (Maximum/MinimumSize height 25)', bad,
         ', '.join(notes[:6]) + (' / keep if requested' if bad else ''), st=CHECK)
    if tall:
        r.append((CHECK, 'Multi-line label height', tall, 'Verify whether this label intentionally spans multiple rows'))

    accepted = {t: {w} | EXTRA_W.get(t, set()) for t, (w, h) in defaults.items()}
    refs = sibs + ([o] if o else [])
    for other in refs:
        for n in other.types:
            s = pair(other.prop(n, 'Size')[0])
            if s and other.typ(n) in accepted:
                accepted[other.typ(n)].add(s[0])
    odd = []
    for n in new:
        t, s = d.typ(n), pair(d.prop(n, 'Size')[0])
        if t in accepted and s and s[0] not in accepted[t] and d.prop(n, 'Visible')[0] != 'false':
            odd.append((n, t, s[0], d.prop(n, 'Size')[1]))
    groups = {}
    for n, t, w, ln in odd:
        if w < defaults[t][0] - 3:  # 1-3px difference is DPI rounding
            groups.setdefault(w, []).append((n, t, ln))
    shrunk = []
    for w, g in groups.items():  # Batch shrinking labels and inputs to one width
        kinds = {t for _, t, _ in g}
        if len(g) >= 3 and LABEL in kinds and kinds & SINGLE:
            shrunk += g
    item('Do not shrink multiple controls to one width (keep default sizes)', [ln for _, _, ln in shrunk],
         ', '.join('%s %d<%d' % (n, pair(d.prop(n, 'Size')[0])[0], defaults[t][0]) for n, t, _ in shrunk[:8]))
    reduced = {n for n, _, _ in shrunk}
    rest = [x for x in odd if x[0] not in reduced]
    if rest:
        r.append((CHECK, 'New control size differs from default', [x[3] for x in rest],
                  ', '.join('%s %d(default %d)' % (n, w, defaults[t][0]) for n, t, w, _ in rest[:8])
                  + '. Pass --sibling if matched from a same-role sibling screen'))

    bad, notes = [], []
    kids = {}
    for n, p in d.parent.items():
        dock, vis = d.prop(n, 'Dock')[0], d.prop(n, 'Visible')[0]
        loc, s = pair(d.prop(n, 'Location')[0], 'Point'), d.size(n, defaults)
        if d.typ(p) in SKIP_LAYOUT or (dock and not dock.endswith('None')) or vis == 'false' or not loc or not s:
            continue
        kids.setdefault(p, []).append((n, loc[0], loc[1], s[0], s[1]))
    for p, ks in kids.items():
        for i, a in enumerate(ks):
            for b in ks[i + 1:]:
                if (a[0] in new or b[0] in new) and a[1] < b[1] + b[3] and b[1] < a[1] + a[3] \
                        and a[2] < b[2] + b[4] and b[2] < a[2] + a[4]:
                    bad.append(d.prop(b[0], 'Location')[1])
                    notes.append('%s↔%s' % (a[0], b[0]))
    item('No overlapping controls in the same parent', bad, ', '.join(notes[:6]))

    bad, notes, dflt = [], [], []
    for n in added:
        t = d.typ(n)
        if DEFAULT_NAME.match(n):
            dflt.append(d.line(n))
            continue
        p = PREFIX.get(t)
        if not p:
            continue
        if p.startswith('rps'):  # rpsSpinQTY, rpsSpinDetailQTY, shared rpsSpin
            ok = re.match(r'rps\w*?%s([A-Z0-9_]|$)' % p[3:], n, re.I) is not None
        else:
            ok = any(n.lower().startswith(q.lower()) and len(n) > len(q) and (n[len(q)].isupper() or n[len(q)].isdigit())
                     for q in p.split('|'))
        if not ok:
            bad.append(d.line(n))
            notes.append('%s(%s→%s…)' % (n, t, p.split('|')[0]))
    item('Control name prefix (controls.md#names)', bad, ', '.join(notes[:6]))
    item('No Designer default names (label17, gridColumn3 ...)', dflt)

    for table, st, name in ((REQUIRED, FAIL, 'Required property lines (controls.md#designer-blocks)'),
                            (USUAL, CHECK, 'Missing usual block property')):
        bad, notes = [], []
        for n in added:
            miss = [k for k in table.get(d.typ(n), ()) if not re.search(r'this\.%s\.%s\b' % (n, re.escape(k)), raw)]
            if miss:
                bad.append(d.line(n))
                notes.append('%s: %s' % (n, ', '.join(miss)))
        if st == FAIL or bad:
            item(name, bad, '; '.join(notes[:5]), st)

    roles = ROLES | proj_suffixes | {x for s in refs for x in s.grid_suffixes()}
    bad, notes, odd_role = [], [], []
    for g, v in d.main.items():
        sfx = g[3:] if g.startswith('grd') else None
        if sfx is None:
            continue
        if g in added and not (TABLE.match(sfx) or sfx in roles):
            # Single-grid screen fails; multi-grid screen is CHECK (may have screen-specific role name)
            (bad if len(d.main) == 1 else odd_role).append(d.line(g))
            notes.append('%s: use grdList for list, grdDetail for detail, grd<TABLE> for table-based screens' % g)
        if v != 'gvw' + sfx and (g in added or v in added):
            bad.append(d.line(v))
            notes.append('%s↔%s' % (g, v))
        for c, ln in d.cols.get(v, []):
            if c in added and not DEFAULT_NAME.match(c) and not c.lower().startswith(('col%s_' % sfx).lower()):
                bad.append(ln)
                notes.append('%s(col%s_<FIELD>)' % (c, sfx))
    item('Grid naming grd<X>/gvw<X>/col<X>_<FIELD>', bad, ', '.join(notes[:6]))
    if odd_role:
        r.append((CHECK, 'Unrecognized grid role name', odd_role, 'Verify against same-role sibling screen'))

    bad, notes = [], []
    need = {'AppearanceCell.Options.UseFont': 'true', 'AppearanceHeader.Options.UseFont': 'true',
            'AppearanceHeader.Options.UseTextOptions': 'true', 'AppearanceHeader.TextOptions.HAlignment': 'Center',
            'AppearanceHeader.TextOptions.VAlignment': 'Center'}
    for n in added:
        t = d.typ(n)
        if t not in ('GridColumn', 'BandedGridColumn', 'TreeListColumn'):
            continue
        keys = need if t != 'TreeListColumn' else {k: v for k, v in need.items() if 'TextOptions' in k}
        miss = [k.split('.')[-1] for k, v in keys.items() if not (d.prop(n, k)[0] or '').endswith(v)]
        fonts = [ln for k, (v, ln) in d.props.get(n, {}).items() if re.match(r'Appearance(Cell|Header)\.Font$', k)]
        if miss or fonts:
            bad += fonts or [d.line(n)]
            notes.append('%s %s' % (n, '/'.join(miss) + (' explicit Font' if fonts else '')))
    item('Column Appearance (UseFont, centered header, no column Font)', bad, ', '.join(notes[:5]))

    # User screens: QTY/AMT/UNP/WGT 879/885 use rpsSpin, UNIT/ACNT/STS 161/175 use rpscbo (DIV/EMP/MAN 70-77%)
    summ = d.summ
    reg = set(re.findall(r'this\.(\w+)', ' '.join(re.findall(r'RepositoryItems\.AddRange\((.*?)\}\);', raw, re.S))))
    att = {v[0].replace('this.', '') for p in d.props.values() for k, v in p.items() if k == 'ColumnEdit'}
    edit_bad, edit_chk, foot_bad, sum_chk, cnt_chk, cnt_bad = [], [], [], [], [], []
    o_summ = o.summ if o else {}
    single_grid = len(d.main) == 1
    for g, v in d.main.items():
        cols = [c for c, _ in d.cols.get(v, []) if c in added and d.prop(c, 'Visible')[0] == 'true']
        for c in cols:
            fld = (d.prop(c, 'FieldName')[0] or '').strip('"')
            ed = d.typ((d.prop(c, 'ColumnEdit')[0] or '').replace('this.', ''))
            for pat, kind, lst in ((r'(QTY|AMT|UNP|WGT)\d*$', 'SpinEdit', edit_bad), (r'(UNIT|ACNT|STS)\d*$', 'LookUp', edit_bad),
                                   (r'(DIV|EMP|MAN)\d*$', 'LookUp', edit_chk)):
                if re.search(pat, fld) and kind not in ed:
                    lst.append((d.line(c), '%s→rps%s' % (c, 'Spin' if kind == 'SpinEdit' else 'cbo')))
            if re.search(r'(QTY|AMT)\d*$', fld) and 'Sum' not in summ.get(c, ''):
                sum_chk.append((d.line(c), c))
        has_sum = any(summ.get(c) for c, _ in d.cols.get(v, []))
        if v in added:
            if has_sum and d.prop(v, 'OptionsView.ShowFooter')[0] != 'true':
                foot_bad.append((d.line(v), v + ' ShowFooter'))
            # Add Count only when a same-role sibling/original grid has one; omit for aggregate/stats grids or when none has it
            cnt_ref = any(x.role_has_count(g, single_grid=single_grid) for x in refs)
            if not d.view_has_count(v):
                (foot_bad if cnt_ref else cnt_chk).append(
                    (d.line(v), v + (' missing Count summary (present in same-role sibling/original)' if cnt_ref else '')))
        # Newly added Count summary: must sit on first non-editable visible column and end with '건'
        for c, _ in d.cols.get(v, []):
            s = summ.get(c, '')
            if not summary_has_count(s) or summary_has_count(o_summ.get(c, '')):
                continue
            target = first_locked(d, v)
            m = re.search(r'Count\s*,\s*"[^"]*"\s*,\s*"([^"]*)"', s)
            if target and c != target:
                cnt_bad.append((d.line(c), '%s→%s (first non-editable column)' % (c, target)))
            if not m or '건' not in m.group(1):
                cnt_bad.append((d.line(c), '%s format "%s" (must include "건")' % (c, m.group(1) if m else '')))
    for rp in added:
        if d.typ(rp).startswith(('RepositoryItem',) + ((CTRL_PREFIX + 'rps',) if CTRL_PREFIX else ())) and (rp not in reg or rp not in att):
            edit_bad.append((d.line(rp), '%s %s' % (rp, 'not in RepositoryItems' if rp not in reg else 'no ColumnEdit link')))
    details('Numeric rpsSpin / code rpscbo, Repository registration & ColumnEdit link', edit_bad)
    details('Code column (DIV/EMP/MAN) without rpscbo', edit_chk, review=True)
    details('Grid footer (ShowFooter when summary exists; Count when same-role sibling has it)', foot_bad, 4)
    details('Grid Count column & format (first non-editable column, "...건")', cnt_bad, 4)
    details('No Count summary on grid', cnt_chk, 4, True,
            ': add Count "{0:#,##0}건" on the first non-editable column only for record grids when the same-role '
            'sibling has one; omit on aggregate/statistics grids or when the sibling has none')
    details('No Sum summary on QTY/AMT column', sum_chk, review=True,
            suffix='. Check same-role sibling (user screens put Sum on 69% of QTY and 85% of AMT columns)')

    old_ev = {e for e, _ in o.events} if o else set()
    item('No new event subscriptions in InitializeComponent (wire in constructor)', [ln for e, ln in d.events if e not in old_ev],
         ', '.join(e for e, _ in d.events if e not in old_ev)[:200])

    if o:
        # Existing layout kept unless asked: listed for the report, never a failure (the user may have asked by
        # picture or position, "2번꺼 넓혀줘", which no checker can read).
        moved, crossed, resized = [], [], []
        groups = [g for g in o.types if g in d.types and re.search(r'Group|Panel|Tab', o.typ(g))]

        def bounds(x, n):
            loc, size = pair(x.prop(n, 'Location')[0], 'Point'), x.size(n, defaults)
            if loc and size:
                return loc[0], loc[1], loc[0] + size[0], loc[1] + size[1]

        boxes = {(x, n): bounds(x, n) for x in (o, d) for n in x.types} if groups else {}

        def inside(x, n, g):
            a, b = boxes[x, n], boxes[x, g]
            if a and b and x.parent.get(n) == x.parent.get(g):
                return b[0] <= a[0] and b[1] <= a[1] and a[2] <= b[2] and a[3] <= b[3]
        for n in d.types:
            if n not in o.types:
                continue
            if o.parent.get(n) and d.parent.get(n) and o.parent[n] != d.parent[n]:
                moved.append((d.parent_line.get(n) or d.line(n), '%s(%s→%s)' % (n, o.parent[n], d.parent[n])))
            for g in groups:
                was, now = inside(o, n, g), inside(d, n, g)
                if g != n and None not in (was, now) and was != now:
                    crossed.append((d.prop(n, 'Location')[1] or d.line(n), '%s %s %s' % (n, 'into' if now else 'out of', g)))
            a, b = o.size(n, defaults), d.size(n, defaults)
            if a and b and a != b:
                resized.append((d.prop(n, 'Size')[1] or d.line(n), '%s %dx%d→%dx%d' % (n, a[0], a[1], b[0], b[1])))
        for name, rows in (('Existing control moved to another parent', moved),
                           ('Existing control crossed a group boundary', crossed),
                           ('Existing control size changed', resized)):
            details(name, rows, review=True, suffix='. Keep unless the user asked for it')
        for n in d.types:
            if n not in o.types:
                continue
            a, b = o.props.get(n, {}), d.props.get(n, {})
            diff = [k for k in sorted(set(a) | set(b)) if a.get(k, (None,))[0] != b.get(k, (None,))[0]
                    and k not in ('TabIndex',)]
            if diff:
                r.append((CHECK, 'Existing control property changed: ' + n, [b[k][1] for k in diff if k in b],
                          ', '.join(('-' if k not in b else '+' if k not in a else '~') + k for k in diff[:8])
                          + '. Verify this change was requested'))
        gone = [n for n in o.types if n not in d.types]
        if gone:
            r.append((CHECK, 'Removed controls', [], ', '.join(gone[:10])))
    return r


CS_RULES = [
    (FAIL, 'No added PostEditor/CloseEditor/UpdateCurrentRow', r'\.(PostEditor|CloseEditor|UpdateCurrentRow)\(\)'),
    (FAIL, 'No toolbar permission P_* assignment (permissions come from program registry)',
     r'\bP_(Add|Edit|Save|Delete|Copy|Print|Clear|Excel)\s*=(?!=)'),
    (FAIL, 'No ColumnFilterInfo/FilterInfo filter', r'ColumnFilterInfo|\.FilterInfo\s*=(?!=)'),
    (FAIL, 'No forced focus (FocusedRowHandle = GetRowHandle/number)',
     r'\.FocusedRowHandle\s*=(?!=)\s*(\w+\.GetRowHandle\(|-?\d+\s*;)'),
    (FAIL, 'No column MinWidth assignment in code', r'\.MinWidth\s*=(?!=)'),
    (FAIL, 'No group title (grp*.Text) assignment in code', r'\bgrp\w*\.Text\s*=(?!=)'),
    (FAIL, 'No MessageBox.Show (use Msg helpers)', r'\bMessageBox\.Show\('),
    (FAIL, 'No lambda/delegate event subscriptions', r'\+=\s*(\([^)]*\)|\w+)\s*=>|\+=\s*delegate\b'),
    (CHECK, 'Added FocusedRowHandle/FocusedColumn assignment', r'\.Focused(RowHandle|Column)\s*=(?!=)'),
    (CHECK, 'Added BestFitColumns call', r'\.BestFitColumns\('),
]


def check_cs(raw, orig):
    """Code-behind rules on added lines only: a multiset diff, so a second copy of an existing line counts as added."""
    lines = raw.split('\n')
    if orig is None:
        added = [i for i, l in enumerate(lines) if not l.strip().startswith('//')]
    else:
        import difflib
        old, new = [x.strip() for x in orig.split('\n')], [x.strip() for x in lines]
        left, kept = Counter(old), set()
        for tag, _, _, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
            if tag == 'equal':
                kept.update(range(j1, j2))
                for j in range(j1, j2):
                    left[new[j]] -= 1
        added = []
        for j, x in enumerate(new):
            if j in kept:
                continue
            if left[x] > 0:
                left[x] -= 1  # a moved line
            elif not x.startswith('//'):
                added.append(j)
    r = []
    for st, name, pat in CS_RULES:
        hit = [i + 1 for i in added if re.search(pat, lines[i])]
        if not hit and st == CHECK:
            continue
        r.append((st if hit else PASS, name, hit, ''))
    return r


def fmt_lines(ls, limit=12):
    s = ', '.join(str(x) for x in ls[:limit])
    return ('lines ' + s + (' (+%d more)' % (len(ls) - limit) if len(ls) > limit else '')) if ls else ''


def report(results):
    return ace_lang.report(results, fmt_lines)


def run(path, original=None, project=None, siblings=(), orig_text=None):
    raw = read_text(path)
    orig = read_text(original) if original else orig_text
    if not path.lower().endswith('.designer.cs'):
        return check_cs(raw, orig), 'cs'
    root = project or find_project(path)
    found, suffixes, words = project_info(root, path)
    defaults = dict(DEFAULTS)
    defaults.update(found)
    sibs = [Designer(read_text(s)) for s in siblings]
    return check_designer(raw, orig, sibs, defaults, suffixes, words), 'designer(defaults: %s)' % (
        'source' if found else 'builtin')


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description='ACE csharp static checker')
    ap.add_argument('file')
    ap.add_argument('--original')
    ap.add_argument('--project')
    ap.add_argument('--sibling', nargs='*', default=[])
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    try:
        results, mode = run(a.file, a.original, a.project, a.sibling)
    except (OSError, ValueError) as e:
        print('ACE-CHECK: ERROR %s' % e)
        return 2
    lines, ok = report(results)
    print('Target: %s (%s%s)' % (a.file, mode, ', vs original' if a.original else ''))
    print('\n'.join(lines))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
