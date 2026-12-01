"""ACE csharp static checker. Usage:
python check_designer.py <X.Designer.cs | X.cs> [--original <orig_copy>] [--project <solution_root>]
                         [--sibling <sibling.Designer.cs> ...] [--request "<user request>"]
*.Designer.cs runs Designer checks; other .cs files run code-behind checks. With --original, only newly added/changed items are judged.
Final line: 'ACE-CHECK: PASS <passed>/<judged>' or 'ACE-CHECK: FAIL <passed>/<judged>'. Exits 1 on any failure.
"""
import argparse
from collections import Counter
import difflib
import io
import json
import os
import re
import sys

PASS, FAIL, CHECK = '통과', '실패', '확인'
BASE_CONTROL_PROPS = {
    'Name', 'Location', 'Size', 'Width', 'Height', 'MaximumSize', 'MinimumSize',
    'TabIndex', 'TabStop', 'Text', 'Visible', 'Enabled', 'Dock', 'Anchor',
    'Margin', 'Padding', 'Tag', 'Font', 'ForeColor', 'BackColor',
}
GROUP_TYPE_RE = re.compile(r'Group|Panel|TabControl|SplitContainer', re.I)
KEEP_CLAUSE_RE = re.compile(
    r'유지|그대로|건드리지|바꾸지|변경하지|줄이지|늘리지|옮기지|넣지\s*말|넣지\s*마'
    r'|\b(?:keep|unchanged|preserve|do\s+not\s+(?:change|resize|move|shrink|put)'
    r'|don\'t\s+(?:change|resize|move|shrink|put))\b',
    re.I,
)
GENERIC_STEMS = {'list', 'detail', 'main', 'top', 'bottom', 'left', 'right', 'search', 'info', 'panel', 'group', 'grid'}
CTRL_NAME_PREFIX_RE = re.compile(r'^(?:rpscbo|rpsSpin|rpsbtn|rpschk|col[A-Za-z0-9]+_|lbl|txt|cbo|ymd|btn|chk|grp|pnl|pn|grd|gvw|spn|num|dt|lu|ux)', re.I)


def profile_dir():
    """Local framework profile (real names never ship in the repo): $ACE_PROFILE_DIR or ~/.claude/ace/profile."""
    return os.environ.get('ACE_PROFILE_DIR') or os.path.join(os.path.expanduser('~'), '.claude', 'ace', 'profile')


def load_framework():
    """프로필의 컨트롤 값(<profile>/designer.json, 형식은 skills/erp/data/designer.example.json). 없으면 빈 값:
    컨트롤 라이브러리 크기·블록·역할·접두어 점검을 건너뛴다."""
    p = os.path.join(profile_dir(), 'designer.json')
    try:
        with io.open(p, encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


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


def read_text(path):
    with io.open(path, 'rb') as f:
        data = f.read()
    for enc in ('utf-8-sig', 'cp949'):
        try:
            return data.decode(enc).replace('\r\n', '\n').replace('\r', '\n')
        except UnicodeError:
            continue
    raise ValueError('Cannot decode file: ' + path)


def size_of(v):
    m = re.search(r'Size\(\s*(-?\d+)\s*,\s*(-?\d+)\s*\)', v or '')
    return (int(m.group(1)), int(m.group(2))) if m else None


def point_of(v):
    m = re.search(r'Point\(\s*(-?\d+)\s*,\s*(-?\d+)\s*\)', v or '')
    return (int(m.group(1)), int(m.group(2))) if m else None


class Designer(object):
    def __init__(self, text):
        self.types, self.props, self.parent, self.parent_line, self.children = {}, {}, {}, {}, {}
        self.cols, self.events, self.main = {}, [], {}
        self.summ = {c: s for c, s in re.findall(r'this\.(\w+)\.Summary\.AddRange\((.*?)\}\);', text, re.S)}
        self.has_count = 'SummaryItemType.Count' in text
        lines = text.split('\n')
        start = next((i for i, l in enumerate(lines) if 'void InitializeComponent' in l), 0)
        view = None
        ctrl_parent = None
        for i in range(start, len(lines)):
            l, n = lines[i], i + 1
            if view:
                for c in re.findall(r'this\.(\w+)', l):
                    self.cols[view].append((c, n))
                if '}' in l:
                    view = None
                continue
            if ctrl_parent:
                for c in re.findall(r'this\.(\w+)', l):
                    self.parent[c] = ctrl_parent
                    self.parent_line[c] = n
                    self.children.setdefault(ctrl_parent, []).append((c, n))
                if '}' in l:
                    ctrl_parent = None
                continue
            m = re.match(r'\s*this\.(\w+)\s*=\s*new\s+([\w.]+)\s*\(', l)
            if m:
                self.types[m.group(1)] = (m.group(2).split('.')[-1], n)
                continue
            m = re.match(r'\s*this\.(\w+)\.Columns\.AddRange\(', l)
            if m:
                view = m.group(1)
                self.cols[view] = [(c, n) for c in re.findall(r'this\.(\w+)', l.split('{', 1)[-1])]
                if '}' in l:
                    view = None
                continue
            m = re.match(r'\s*this\.(?:(\w+)\.)?Controls\.AddRange\(', l)
            if m:
                ctrl_parent = m.group(1) or 'this'
                for c in re.findall(r'this\.(\w+)', l.split('{', 1)[-1]):
                    self.parent[c] = ctrl_parent
                    self.parent_line[c] = n
                    self.children.setdefault(ctrl_parent, []).append((c, n))
                if '}' in l:
                    ctrl_parent = None
                continue
            m = re.match(r'\s*this\.(?:(\w+)\.)?Controls\.Add\(this\.(\w+)\)', l)
            if m:
                p = m.group(1) or 'this'
                self.parent[m.group(2)] = p
                self.parent_line[m.group(2)] = n
                self.children.setdefault(p, []).append((m.group(2), n))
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

    def props_by_type(self):
        out = {}
        for n, (t, _) in self.types.items():
            ps = self.props.get(n)
            if ps:
                out.setdefault(t, set()).update(ps.keys())
        return out

    def typ(self, name):
        return self.types.get(name, ('', 0))[0]

    def prop(self, name, key):
        return self.props.get(name, {}).get(key, (None, 0))

    def line(self, name):
        return self.types.get(name, ('', 0))[1]

    def size(self, name, defaults):
        s = size_of(self.prop(name, 'Size')[0]) or defaults.get(self.typ(name))
        w, h = self.prop(name, 'Width')[0], self.prop(name, 'Height')[0]
        if s and (w or h):
            s = (int(w) if w and w.isdigit() else s[0], int(h) if h and h.isdigit() else s[1])
        return s

    def grid_suffixes(self):
        return {g[3:] for g in self.main if g.startswith('grd')}

    def view_has_count(self, v):
        """True when view `v` has a Count summary item on any of its columns."""
        return any(
            'SummaryItemType.Count' in self.summ.get(c, '') or re.search(r'\bCount\s*,', self.summ.get(c, ''))
            for c, _ in self.cols.get(v, [])
        )

    def role_has_count(self, g, single_grid=False):
        """True when this Designer has a same-role grid for `g` whose view has a Count summary."""
        sfx = g[3:] if g.startswith('grd') else g
        role = sfx.lower()
        for og, ov in self.main.items():
            osfx = og[3:] if og.startswith('grd') else og
            if osfx.lower() == role:
                if self.view_has_count(ov):
                    return True
            elif single_grid and len(self.main) == 1 and TABLE.match(sfx) and TABLE.match(osfx):
                if self.view_has_count(ov):
                    return True
        return False


_PROJECT_CACHE = {}

_CS_STRIP_RE = re.compile(
    r'(?:\$@|@\$|@)"(?:""|[^"])*"'
    r'|"(?:\\.|[^"\\\n])*"'
    r"|'(?:\\.|[^'\\\n])*'"
    r'|//[^\n]*'
    r'|/\*[\s\S]*?\*/'
    r'|^[ \t]*#[^\n]*',
    re.M,
)
_CS_CLASS_RE = re.compile(
    r'^\s*(?:(?:public|internal|private|protected|abstract|sealed|static|partial|new|unsafe|readonly|ref|file)\s+)*'
    r'(?:class|struct)\s+(\w+)(?:\s*<[^>]*>)?(.*)$',
    re.S,
)
_CS_ALLOWED_MODS = frozenset({
    'public', 'new', 'virtual', 'override', 'sealed', 'abstract', 'extern', 'unsafe', 'volatile', 'required', 'partial',
})
_CS_NON_TYPE_TOKS = frozenset({
    'void', 'static', 'const', 'readonly', 'event', 'delegate', 'class', 'struct', 'interface', 'enum', 'record',
    'operator', 'implicit', 'explicit', 'namespace', 'using', 'return', 'new',
})
_CS_BASE_SIZE_RE = re.compile(r'\bbase\.Size\s*=\s*new\s+(?:System\.Drawing\.)?Size\(\s*(\d+)\s*,\s*(\d+)\s*\)')


def _strip_leading_attrs(s):
    s = s.lstrip()
    while s.startswith('['):
        depth, i = 0, 0
        while i < len(s):
            if s[i] == '[':
                depth += 1
            elif s[i] == ']':
                depth -= 1
                if depth == 0:
                    s = s[i + 1:].lstrip()
                    break
            i += 1
        else:
            break
    return s


def _collapse_angles(s):
    out, depth = [], 0
    for ch in s:
        if ch == '<':
            depth += 1
        elif ch == '>':
            if depth > 0:
                depth -= 1
        elif depth == 0:
            out.append(ch)
    return ''.join(out)


def _extract_cs_member_names(header, is_block):
    s = _strip_leading_attrs(header).strip()
    if not s:
        return []
    if is_block:
        if '(' in s or '=' in s or re.search(r'\bthis\s*\[', s):
            return []
        s = _collapse_angles(s)
        s = re.sub(r'\s*\[\s*,*\s*\]', '[]', s)
        s = re.sub(r'\s*\?', '?', s)
        toks = s.split()
        if len(toks) < 3:
            return []
        mods, typ, name = set(toks[:-2]), toks[-2], toks[-1]
        if 'public' not in mods or not mods.issubset(_CS_ALLOWED_MODS):
            return []
        if typ in _CS_NON_TYPE_TOKS or name == 'this' or not re.fullmatch(r'[A-Za-z_]\w*', name):
            return []
        return [name]
    if '=>' in s:
        left = s.split('=>', 1)[0].strip()
        return _extract_cs_member_names(left, is_block=True)
    parts, cur, depth = [], [], 0
    for ch in s:
        if ch in '([<':
            depth += 1
            cur.append(ch)
        elif ch in ')]>':
            depth = max(0, depth - 1)
            cur.append(ch)
        elif ch == ',' and depth == 0:
            parts.append(''.join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append(''.join(cur))
    first = parts[0].split('=', 1)[0].strip()
    names = _extract_cs_member_names(first, is_block=True)
    if not names:
        return []
    for extra in parts[1:]:
        n = extra.split('=', 1)[0].strip()
        if re.fullmatch(r'[A-Za-z_]\w*', n):
            names.append(n)
    return names


def _parse_cs_source(text):
    """Extract (defaults_by_class, props_by_class, bases_by_class) for public instance members in C# classes."""
    stripped = _CS_STRIP_RE.sub(' ', text)
    defaults, props, bases = {}, {}, {}
    scopes = []  # ('class', name, is_static) | ('other',)
    last = 0
    for m in re.finditer(r'[{};]', stripped):
        ch = m.group(0)
        frag = stripped[last:m.start()]
        last = m.end()
        if ch == '{':
            hdr = _strip_leading_attrs(frag).strip()
            cm = _CS_CLASS_RE.match(hdr)
            if cm:
                cls_name = cm.group(1)
                is_static_cls = bool(re.search(r'\bstatic\b', hdr[:cm.start(1)]))
                if not is_static_cls:
                    props.setdefault(cls_name, set())
                    tail = re.split(r'\bwhere\b', cm.group(2), maxsplit=1)[0]
                    if ':' in tail:
                        raw_bases = _collapse_angles(tail.split(':', 1)[1])
                        bset = {
                            b.strip().split('.')[-1]
                            for b in raw_bases.split(',')
                            if b.strip() and re.fullmatch(r'[A-Za-z_]\w*', b.strip().split('.')[-1])
                        }
                        if bset:
                            bases.setdefault(cls_name, set()).update(bset)
                scopes.append(('class', cls_name, is_static_cls))
            else:
                if scopes and scopes[-1][0] == 'class' and not scopes[-1][2]:
                    cls_name = scopes[-1][1]
                    decls = _extract_cs_member_names(frag, is_block=True)
                    if decls:
                        props.setdefault(cls_name, set()).update(decls)
                scopes.append(('other',))
        elif ch == ';':
            if scopes and scopes[-1][0] == 'class' and not scopes[-1][2]:
                cls_name = scopes[-1][1]
                decls = _extract_cs_member_names(frag, is_block=False)
                if decls:
                    props.setdefault(cls_name, set()).update(decls)
            elif scopes:
                sm = _CS_BASE_SIZE_RE.search(frag)
                if sm:
                    for sc in reversed(scopes):
                        if sc[0] == 'class':
                            defaults[sc[1]] = (int(sm.group(1)), int(sm.group(2)))
                            break
        else:
            if scopes:
                scopes.pop()
    return defaults, props, bases


def _resolve_ctrl_props(ctrl_props, ctrl_bases):
    resolved = {}
    for cls_name in set(ctrl_props) | set(ctrl_bases):
        acc = set()
        stack = [cls_name]
        seen = set()
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            acc.update(ctrl_props.get(cur, ()))
            for b in ctrl_bases.get(cur, ()):
                if b not in seen and (b in ctrl_props or b in ctrl_bases):
                    stack.append(b)
        resolved[cls_name] = acc
    return resolved


def clear_project_cache():
    _PROJECT_CACHE.clear()


def find_project(path):
    d = os.path.dirname(os.path.abspath(path))
    while d and os.path.dirname(d) != d:
        try:
            entries = os.listdir(d)
        except OSError:
            entries = ()
        if any(f.endswith('.sln') for f in entries):
            return d
        d = os.path.dirname(d)
    return None


def _scan_project(root):
    """Scan a solution once per run: (defaults, ctrl_props, ctrl_bases, designer_files, unreadable_dirs, unreadable_files)."""
    key = os.path.normcase(os.path.abspath(root))
    cached = _PROJECT_CACHE.get(key)
    if cached is not None:
        return cached
    defaults, ctrl_props, ctrl_bases, designer_files = {}, {}, {}, {}
    unreadable_dirs, unreadable_files = set(), set()

    def _on_walk_err(err):
        unreadable_dirs.add(getattr(err, 'filename', None) or str(err))

    for d, dirs, files in os.walk(root, onerror=_on_walk_err):
        dirs[:] = [x for x in dirs if x.lower() not in ('bin', 'obj', 'backup', '.svn', '.git', 'packages')]
        for f in files:
            low = f.lower()
            if not low.endswith('.cs') or 'BAK' in f.upper():
                continue
            p = os.path.join(d, f)
            norm_p = os.path.normcase(os.path.abspath(p))
            if low.endswith('.designer.cs'):
                try:
                    txt = read_text(p)
                except (OSError, ValueError):
                    unreadable_files.add(norm_p)
                    continue
                sfxs = set(re.findall(r'this\.grd(\w+)\.MainView\s*=', txt))
                props = Designer(txt).props_by_type()
                designer_files[norm_p] = (sfxs, props)
            else:
                try:
                    txt = read_text(p)
                except (OSError, ValueError):
                    unreadable_files.add(norm_p)
                    continue
                f_defaults, f_props, f_bases = _parse_cs_source(txt)
                defaults.update(f_defaults)
                for cls_name, ps in f_props.items():
                    ctrl_props.setdefault(cls_name, set()).update(ps)
                for cls_name, bs in f_bases.items():
                    ctrl_bases.setdefault(cls_name, set()).update(bs)
    data = (defaults, ctrl_props, ctrl_bases, designer_files, unreadable_dirs, unreadable_files)
    _PROJECT_CACHE[key] = data
    return data


def _project_info_full(root, self_path):
    """(defaults, grid suffixes, property names per control type, scan_incomplete, designer_all_props, fail_types)"""
    if not root:
        return {}, set(), {}, False, set(), set()
    defaults, ctrl_props, ctrl_bases, designer_files, unreadable_dirs, unreadable_files = _scan_project(root)
    me = os.path.normcase(os.path.abspath(self_path))
    resolved_ctrl = _resolve_ctrl_props(ctrl_props, ctrl_bases)
    suffixes = set()
    proj_props = {}
    designer_all = set()
    designer_types = set()
    for p, (sfxs, props) in designer_files.items():
        if p == me:
            continue
        suffixes |= sfxs
        for t, ps in props.items():
            designer_types.add(t)
            proj_props.setdefault(t, set()).update(ps)
            designer_all.update(ps)
    known_cs_types = set(ctrl_props) | set(ctrl_bases)
    fail_types = set(designer_types)
    for cls_name, ps in resolved_ctrl.items():
        if cls_name in proj_props:
            proj_props[cls_name].update(ps)
            designer_all.update(ps)
        elif ps:
            proj_props[cls_name] = set(ps)
        if not (ctrl_bases.get(cls_name, set()) - known_cs_types):
            fail_types.add(cls_name)
    scan_incomplete = bool(unreadable_dirs or (unreadable_files - {me}))
    return dict(defaults), suffixes, proj_props, scan_incomplete, designer_all, fail_types


def project_info(root, self_path):
    """(constructor default sizes, grid suffixes across project screens, property names per control type)"""
    return _project_info_full(root, self_path)[:3]


def is_group_control(d, n):
    return bool(GROUP_TYPE_RE.search(d.typ(n)) or n.lower().startswith(('grp', 'pnl', 'pn')) or d.children.get(n))


def _unquote(v):
    if not v:
        return ''
    s = v.strip()
    if s.startswith('@"') and s.endswith('"'):
        s = s[2:-1].replace('""', '"')
    elif s.startswith('"') and s.endswith('"'):
        s = s[1:-1]
    return s.strip(' :*\t')


def control_exempt(n, d, o, request):
    """True when the user request explicitly names control `n` (or its caption/stem) without a keep/preserve clause."""
    if not request or not request.strip():
        return False
    pats = [re.compile(r'(?<![A-Za-z0-9_])' + re.escape(n) + r'(?![A-Za-z0-9_])', re.I)]
    stem = CTRL_NAME_PREFIX_RE.sub('', n)
    if len(stem) >= 2 and stem.lower() not in GENERIC_STEMS:
        pats.append(re.compile(r'(?<![A-Za-z0-9])' + re.escape(stem) + r'(?![A-Za-z0-9])', re.I))
    labels = [n]
    if stem and re.match(r'^(?:txt|cbo|ymd|chk|spn|num|dt|lu)', n, re.I):
        labels.append('lbl' + stem)
    for src in (o, d):
        if src is None:
            continue
        for cname in labels:
            for key in ('Text', 'Caption'):
                txt = _unquote(src.prop(cname, key)[0])
                if len(txt) >= 2:
                    if re.fullmatch(r'[A-Za-z0-9_]+', txt):
                        pats.append(re.compile(r'(?<![A-Za-z0-9])' + re.escape(txt) + r'(?![A-Za-z0-9])', re.I))
                    else:
                        pats.append(re.compile(re.escape(txt), re.I))
    clauses = [c.strip() for c in re.split(r'[\n;,.]|(?<=하고)\s+|(?<=고)\s+|(?<=며)\s+', request) if c.strip()]
    for clause in clauses:
        if any(p.search(clause) for p in pats) and not KEEP_CLAUSE_RE.search(clause):
            return True
    return False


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


def check_designer(raw, orig, sibs, defaults, proj_suffixes, proj_props=None, request='',
                   proj_incomplete=False, proj_all_props=None, proj_fail_types=None):
    d = Designer(raw)
    o = Designer(orig) if orig is not None else None
    # 이름은 새 컨트롤만, 배치·크기·정렬은 새 컨트롤과 속성을 바꾼 기존 컨트롤만 판정한다
    vals = lambda x, n: {k: v[0] for k, v in x.props.get(n, {}).items()}
    added = [n for n in d.types if o is None or n not in o.types]
    new = [n for n in d.types if n in added or vals(o, n) != vals(d, n) or o.parent.get(n) != d.parent.get(n)]
    r = []

    def item(name, ls, note='', st=FAIL):
        r.append((st if ls else PASS, name, sorted(set(ls)), note))

    proj_map = {t: set(ps) for t, ps in (proj_props or {}).items()}
    proj_all = set(proj_all_props) if proj_all_props is not None else (set().union(*proj_map.values()) if proj_map else set())
    fail_types = set(proj_fail_types) if proj_fail_types is not None else set(proj_map.keys())
    sib_only = {}
    for s in sibs:
        for t, ps in s.props_by_type().items():
            sib_only.setdefault(t, set()).update(ps)
    orig_props_by_type = o.props_by_type() if o is not None else {}
    ph_bad, ph_notes, ph_chk, ph_chk_notes = [], [], [], []
    for n in d.types:
        t = d.typ(n)
        in_proj, in_sib = t in proj_map, t in sib_only
        if not in_proj and not in_sib:
            continue
        allowed = (proj_map.get(t, set()) | sib_only.get(t, set()) | orig_props_by_type.get(t, set())
                   | BASE_CONTROL_PROPS | set(REQUIRED.get(t, ())) | set(USUAL.get(t, ())))
        orig_ctrl_props = o.props.get(n, {}) if o is not None else {}
        for k, (_, ln) in d.props.get(n, {}).items():
            if k in allowed or k in orig_ctrl_props:
                continue
            if t in fail_types and not proj_incomplete and k not in proj_all:
                ph_bad.append(ln)
                ph_notes.append('%s.%s' % (n, k))
            else:
                ph_chk.append(ln)
                ph_chk_notes.append('%s.%s' % (n, k))
    item('No phantom members (absent from target project and original)', ph_bad, ', '.join(ph_notes[:8]))
    if ph_chk:
        reason = 'incomplete project scan; verify manually' if proj_incomplete else 'absent from siblings; check target project'
        r.append((CHECK, 'Unverified members (%s)' % reason,
                  sorted(set(ph_chk)), ', '.join(ph_chk_notes[:8])))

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
            ov = size_of(o.prop(n, key)[0]) if o is not None and n in o.types else None
            if size_of(v) and ov and ov[1] == size_of(v)[1]:
                continue
            if size_of(v) and size_of(v)[1] not in (25, free):
                bad.append(ln)
                notes.append('%s.%s' % (n, key))
    # CHECK item: user may request a taller height; hook does not block, verify against user request in report
    item('Label/single-line input height 25 (Maximum/MinimumSize height 25)', bad,
         ', '.join(notes[:6]) + (' / keep if requested' if bad else ''), st=CHECK)
    if tall:
        r.append((CHECK, 'Multi-line label height', tall, 'Verify whether this label intentionally spans multiple rows'))

    accepted = {t: {w} | EXTRA_W.get(t, set()) for t, (w, h) in defaults.items()}
    for other in sibs + ([o] if o else []):
        for n in other.types:
            s = size_of(other.prop(n, 'Size')[0])
            if s and other.typ(n) in accepted:
                accepted[other.typ(n)].add(s[0])
    odd = []
    for n in new:
        t, s = d.typ(n), size_of(d.prop(n, 'Size')[0])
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
         ', '.join('%s %d<%d' % (n, size_of(d.prop(n, 'Size')[0])[0], defaults[t][0]) for n, t, _ in shrunk[:8]))
    rest = [x for x in odd if x[0] not in {n for n, _, _ in shrunk}]
    if rest:
        r.append((CHECK, 'New control size differs from default', [x[3] for x in rest],
                  ', '.join('%s %d(default %d)' % (n, w, defaults[t][0]) for n, t, w, _ in rest[:8])
                  + '. Pass --sibling if matched from a same-role sibling screen'))

    bad, notes = [], []
    kids = {}
    for n, p in d.parent.items():
        dock, vis = d.prop(n, 'Dock')[0], d.prop(n, 'Visible')[0]
        loc, s = point_of(d.prop(n, 'Location')[0]), d.size(n, defaults)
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

    roles = ROLES | proj_suffixes | {x for s in sibs for x in s.grid_suffixes()} | (o.grid_suffixes() if o else set())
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
    refs = sibs + ([o] if o else [])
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
            if ('SummaryItemType.Count' not in s and not re.search(r'\bCount\s*,', s)) or (
                    o is not None and ('SummaryItemType.Count' in o_summ.get(c, '') or re.search(r'\bCount\s*,', o_summ.get(c, '')))):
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
    item('Numeric rpsSpin / code rpscbo, Repository registration & ColumnEdit link', [x[0] for x in edit_bad],
         ', '.join(x[1] for x in edit_bad[:6]))
    if edit_chk:
        r.append((CHECK, 'Code column (DIV/EMP/MAN) without rpscbo', [x[0] for x in edit_chk], ', '.join(x[1] for x in edit_chk[:6])))
    item('Grid footer (ShowFooter when summary exists; Count when same-role sibling has it)', [x[0] for x in foot_bad], ', '.join(x[1] for x in foot_bad[:4]))
    item('Grid Count column & format (first non-editable column, "...건")', [x[0] for x in cnt_bad], ', '.join(x[1] for x in cnt_bad[:4]))
    if cnt_chk:
        r.append((CHECK, 'No Count summary on grid', [x[0] for x in cnt_chk], ', '.join(x[1] for x in cnt_chk[:4])
                  + ': add Count "{0:#,##0}건" on the first non-editable column only for record grids when the same-role sibling has one; omit on aggregate/statistics grids or when the sibling has none'))
    if sum_chk:
        r.append((CHECK, 'No Sum summary on QTY/AMT column', [x[0] for x in sum_chk], ', '.join(x[1] for x in sum_chk[:6])
                  + '. Check same-role sibling (user screens put Sum on 69% of QTY and 85% of AMT columns)'))

    old_ev = {e for e, _ in o.events} if o else set()
    item('No new event subscriptions in InitializeComponent (wire in constructor)', [ln for e, ln in d.events if e not in old_ev],
         ', '.join(e for e, _ in d.events if e not in old_ev)[:200])

    if o:
        par_bad, par_notes = [], []
        for n in d.types:
            if n not in o.types:
                continue
            op, dp = o.parent.get(n), d.parent.get(n)
            if op and dp and op != dp and not control_exempt(n, d, o, request):
                par_bad.append(d.parent_line.get(n) or d.line(n))
                par_notes.append('%s(%s→%s)' % (n, op, dp))
        item('Preserve existing control parent containers (vs original)', par_bad, ', '.join(par_notes[:6]))

        ord_bad, ord_notes, seen_ord = [], [], set()
        for p, okids in o.children.items():
            dkids = d.children.get(p) or []
            o_names = [c for c, _ in okids if c in d.types and d.parent.get(c) == p]
            d_names = [c for c, _ in dkids if c in o.types and o.parent.get(c) == p]
            o_pos = {c: i for i, c in enumerate(o_names)}
            d_pos = {c: i for i, c in enumerate(d_names)}
            d_line = {c: ln for c, ln in dkids}
            common = [c for c in o_names if c in d_pos]
            groups = [g for g in common if is_group_control(o, g)]
            for c in common:
                for g in groups:
                    if c == g or (is_group_control(o, c) and c > g):
                        continue
                    if (o_pos[c] < o_pos[g]) != (d_pos[c] < d_pos[g]):
                        if not control_exempt(c, d, o, request) and not control_exempt(g, d, o, request):
                            if (c, g) not in seen_ord:
                                seen_ord.add((c, g))
                                ord_bad.append(d_line.get(c) or d.line(c))
                                ord_notes.append('%s crossed %s in %s' % (c, g, p))
            if d.typ(p) in SKIP_LAYOUT:
                continue
            for c in common:
                if is_group_control(o, c) or control_exempt(c, d, o, request):
                    continue
                cdock = d.prop(c, 'Dock')[0]
                if cdock and not cdock.endswith('None'):
                    continue
                oloc, osize = point_of(o.prop(c, 'Location')[0]), o.size(c, defaults)
                dloc, dsize = point_of(d.prop(c, 'Location')[0]), d.size(c, defaults)
                if not (oloc and osize and dloc and dsize):
                    continue
                for g in groups:
                    if c == g or control_exempt(g, d, o, request):
                        continue
                    gloc_o, gsize_o = point_of(o.prop(g, 'Location')[0]), o.size(g, defaults)
                    gloc_d, gsize_d = point_of(d.prop(g, 'Location')[0]), d.size(g, defaults)
                    if not (gloc_o and gsize_o and gloc_d and gsize_d):
                        continue
                    oh = 'left' if oloc[0] + osize[0] <= gloc_o[0] else 'right' if oloc[0] >= gloc_o[0] + gsize_o[0] else 'mid'
                    ov = 'above' if oloc[1] + osize[1] <= gloc_o[1] else 'below' if oloc[1] >= gloc_o[1] + gsize_o[1] else 'mid'
                    dh = 'left' if dloc[0] + dsize[0] <= gloc_d[0] else 'right' if dloc[0] >= gloc_d[0] + gsize_d[0] else 'mid'
                    dv = 'above' if dloc[1] + dsize[1] <= gloc_d[1] else 'below' if dloc[1] >= gloc_d[1] + gsize_d[1] else 'mid'
                    crossed = (
                        {oh, dh} == {'left', 'right'}
                        or {ov, dv} == {'above', 'below'}
                        or ((oh, ov) != ('mid', 'mid') and (dh, dv) == ('mid', 'mid'))
                    )
                    if crossed and (c, g) not in seen_ord:
                        seen_ord.add((c, g))
                        ord_bad.append(d.prop(c, 'Location')[1] or d.line(c))
                        ord_notes.append('%s moved across %s (%s/%s→%s/%s)' % (c, g, oh, ov, dh, dv))
        item('Preserve control order across group boundaries (vs original)', ord_bad, ', '.join(ord_notes[:6]))

        sz_bad, sz_notes = [], []
        for n in d.types:
            if n not in o.types or control_exempt(n, d, o, request):
                continue
            osize = o.size(n, defaults)
            nsize = d.size(n, defaults)
            if osize and nsize:
                if osize != nsize:
                    ln = d.prop(n, 'Size')[1] or d.prop(n, 'Width')[1] or d.prop(n, 'Height')[1] or d.line(n)
                    sz_bad.append(ln)
                    sz_notes.append('%s %dx%d→%dx%d' % (n, osize[0], osize[1], nsize[0], nsize[1]))
            else:
                ow, nw = o.prop(n, 'Width')[0], d.prop(n, 'Width')[0]
                oh, nh = o.prop(n, 'Height')[0], d.prop(n, 'Height')[0]
                if (ow is not None and nw is not None and ow != nw) or (oh is not None and nh is not None and oh != nh):
                    ln = d.prop(n, 'Width')[1] or d.prop(n, 'Height')[1] or d.line(n)
                    sz_bad.append(ln)
                    sz_notes.append('%s %sx%s→%sx%s' % (n, ow or '-', oh or '-', nw or '-', nh or '-'))
        item('Preserve existing control sizes unless named in request (vs original)', sz_bad, ', '.join(sz_notes[:6]))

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
    lines = raw.split('\n')
    if orig is None:
        added = [i for i, l in enumerate(lines) if not l.strip().startswith('//')]
    else:
        old_norm = [x.strip() for x in orig.split('\n')]
        new_norm = [x.strip() for x in lines]
        old_counts = Counter(old_norm)
        matched = set()
        for tag, _i1, _i2, j1, j2 in difflib.SequenceMatcher(None, old_norm, new_norm, autojunk=False).get_opcodes():
            if tag == 'equal':
                for j in range(j1, j2):
                    matched.add(j)
                    old_counts[new_norm[j]] -= 1
        added = []
        for j, s in enumerate(new_norm):
            if j in matched:
                continue
            if old_counts[s] > 0:
                old_counts[s] -= 1
            elif not s.startswith('//'):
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
    out = []
    for st, name, ls, note in results:
        tail = ' / '.join(x for x in (fmt_lines(ls), note) if x)
        out.append('[%s] %s%s' % (st, name, (': ' + tail) if tail else ''))
    judged = [x for x in results if x[0] in (PASS, FAIL)]
    ok = sum(1 for x in judged if x[0] == PASS)
    verdict = 'PASS' if ok == len(judged) else 'FAIL'
    out.append('ACE-CHECK: %s %d/%d' % (verdict, ok, len(judged)))
    return out, verdict == 'PASS'


def run(path, original=None, project=None, siblings=(), orig_text=None, request=''):
    raw = read_text(path)
    orig = read_text(original) if original else orig_text
    if not path.lower().endswith('.designer.cs'):
        return check_cs(raw, orig), 'cs'
    root = project or find_project(path)
    found, suffixes, proj_props, proj_incomplete, proj_all_props, proj_fail_types = _project_info_full(root, path)
    defaults = dict(DEFAULTS)
    defaults.update(found)
    sibs = [Designer(read_text(s)) for s in siblings]
    return check_designer(
        raw, orig, sibs, defaults, suffixes,
        proj_props=proj_props, request=request,
        proj_incomplete=proj_incomplete, proj_all_props=proj_all_props,
        proj_fail_types=proj_fail_types,
    ), ('designer(defaults: %s)' % ('source' if found else 'builtin'))


def main(argv=None):
    ap = argparse.ArgumentParser(description='ACE csharp static checker')
    ap.add_argument('file')
    ap.add_argument('--original')
    ap.add_argument('--project')
    ap.add_argument('--sibling', nargs='*', default=[])
    ap.add_argument('--request', default='', help='user request text; exempts named controls from unrequested layout changes')
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    try:
        results, mode = run(a.file, a.original, a.project, a.sibling, request=a.request)
    except (OSError, ValueError) as e:
        print('ACE-CHECK: ERROR %s' % e)
        return 2
    lines, ok = report(results)
    print('Target: %s (%s%s)' % (a.file, mode, ', vs original' if a.original else ''))
    print('\n'.join(lines))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
