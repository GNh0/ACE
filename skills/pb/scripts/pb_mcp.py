"""Read PBL source directly, falling back to the bundled x86 ORCA helper.
Unchanged libraries reuse cached exports; never write to the source PBL.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import struct
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE_DAYS = 3
EXPORT_TIMEOUT = 900
READER_VERSION = 2  # bump when the cached output format changes

SHARED = r"C:\Program Files\Sybase\Shared\PowerBuilder"
ORDER = ["125", "105", "70"]
VERSIONS = {v: ([SHARED], f"PBORC{v}.DLL", f"PBVM{v}.DLL", "unicode") for v in ORDER[:2]}
VERSIONS["70"] = ([r"C:\Program Files (x86)\Sybase\Shared\PowerBuilder", SHARED], "pborc70.dll", "pbvm70.dll", "ansi")
FORMATS = {
    ".sra": ("Application", ".apl"), ".srd": ("DataWindow", ".dwo"), ".srf": ("Function", ".fun"),
    ".srm": ("Menu", ".men"), ".srq": ("Query", ".qry"), ".srs": ("Structure", ".str"),
    ".sru": ("UserObject", ".udo"), ".srw": ("Window", ".win"), ".srp": ("Pipeline", ".pip"),
    ".srj": ("Project", ".prj"), ".srx": ("ProxyObject", ".prx"),
}
# Helper messages that mean "this runtime cannot read the library; try the next version".
WRONG_VERSION = ("Session open failed", "Bad library", "SySAM", "license", "LibraryDirectory failed")


class PbError(Exception):
    pass


# ---------------------------------------------------------------- direct PBL reader

def ansi_codec() -> str:
    return os.environ.get("ACE_PB_ANSI") or ("mbcs" if os.name == "nt" else "cp949")


def ansi_decode(raw: bytes) -> str:
    """Decode ANSI bytes the way ORCA does (MultiByteToWideChar on the system code page)."""
    if os.name == "nt" and not os.environ.get("ACE_PB_ANSI") and raw:
        import ctypes
        convert = ctypes.windll.kernel32.MultiByteToWideChar
        size = convert(0, 0, raw, len(raw), None, 0)
        buffer = ctypes.create_unicode_buffer(size)
        convert(0, 0, raw, len(raw), buffer, size)
        return buffer[:size]
    return raw.decode(ansi_codec(), "replace")


def read_pbl(path: Path) -> tuple[dict[str, str], dict]:
    try:
        return _read_pbl(path)
    except (struct.error, IndexError, UnicodeError) as exc:
        raise ValueError(f"damaged or unknown PBL layout: {exc}") from exc


CACHE_DIR = re.compile(r"^[0-9a-f]{16}(\.tmp-\d+)?$")
SAFE_NAME = re.compile(r"^[^\\/:*?\"<>|\x00-\x1f]+$")


def _read_pbl(path: Path) -> tuple[dict[str, str], dict]:
    """Read every source entry of a PBL. Returns ({file name: source text}, info).

    Layout: HDR* header (512 bytes ANSI / 1024 Unicode), FRE* bitmap (512), then the
    root NOD* block. Each NOD* block links left/right child nodes and holds ENT*
    entries (name, first DAT* block, length, comment length). DAT* blocks chain the
    entry bytes: comment first, then the source text. Unicode libraries (PB 10+)
    store UTF-16 text and count the comment in characters.
    """
    data = path.read_bytes()
    if data[:4] != b"HDR*":
        raise ValueError("not a PowerBuilder library (no HDR* header)")
    uni = data[4:6] == b"P\x00"
    root = (1024 if uni else 512) + 512
    entries: dict[str, tuple[int, int, int]] = {}
    seen: set[int] = set()
    stack = [root]
    while stack:
        node = stack.pop()
        if not node or node in seen:
            continue
        if data[node:node + 4] != b"NOD*":
            raise ValueError(f"directory node expected at {node:#x}")
        seen.add(node)
        left, _parent, right, _space, _first, count, _last = struct.unpack_from("<IIIHHHH", data, node + 4)
        pos = node + 32
        for _ in range(count):
            if data[pos:pos + 4] != b"ENT*":
                raise ValueError(f"directory entry expected at {pos:#x}")
            head = pos + (12 if uni else 8)
            first, length, _stamp, comment, size = struct.unpack_from("<IIIHH", data, head)
            raw = data[head + 16:head + 16 + size]
            name = (raw.decode("utf-16-le", "replace") if uni else ansi_decode(raw)).rstrip("\0")
            entries[name] = (first, length, comment)
            pos = head + 16 + size
        stack += [left, right]
    sources: dict[str, str] = {}
    for name, (first, length, comment) in entries.items():
        ext = os.path.splitext(name)[1].lower()
        if ext not in FORMATS or not SAFE_NAME.match(name):
            continue
        chunks, total, block, visited = [], 0, first, set()
        while block and total < length:
            if block in visited or data[block:block + 4] != b"DAT*":
                raise ValueError(f"data block chain broken at {block:#x} for {name}")
            visited.add(block)
            nxt, size = struct.unpack_from("<IH", data, block + 4)
            chunks.append(data[block + 10:block + 10 + size])
            total += size
            block = nxt
        if total < length:
            raise ValueError(f"data for {name} ends after {total} of {length} bytes")
        body = b"".join(chunks)[:length]
        body = body[comment * 2:] if uni else body[comment:]
        text = body.decode("utf-16-le", "replace") if uni else ansi_decode(body)
        sources[name] = text.rstrip("\0")
    names = {n.lower() for n in entries}
    marks = re.findall(rb"PDW(\d{4})|P\x00D\x00W\x00((?:\d\x00){4})", data)
    builds: dict[str, int] = {}
    for a, b in marks:
        mark = (a or b.replace(b"\0", b"")).decode()
        builds[mark] = builds.get(mark, 0) + 1
    info = {"format": "unicode (PB 10+)" if uni else "ansi (PB 9 or older)",
            "not_compiled": sorted(n for n in sources if os.path.splitext(n)[0].lower() + FORMATS[os.path.splitext(n)[1].lower()][1] not in names)}
    if builds:
        mark = max(builds, key=builds.get)
        info["datawindows_compiled_by"] = f"PB {int(mark[:2])}.{mark[2]}"
    return sources, info


# ---------------------------------------------------------------- cache and ORCA fallback

def cache_root() -> Path:
    root = os.environ.get("ACE_PB_CACHE") or os.path.join(os.environ.get("TEMP") or os.environ.get("TMP") or str(Path.home()), "ace-pb")
    path = Path(root)
    path.mkdir(parents=True, exist_ok=True)
    return path


def prune_cache(root: Path | None = None) -> None:
    root = root or cache_root()
    now = time.time()
    for entry in root.iterdir():
        if not CACHE_DIR.match(entry.name):  # only folders this tool created
            continue
        try:
            age = now - entry.stat().st_mtime
            stale = age > CACHE_DAYS * 86400 or (".tmp-" in entry.name and age > 3600)
            if entry.is_dir() and stale:
                shutil.rmtree(entry, ignore_errors=True)
        except OSError:
            pass


def helper_command() -> list[str]:
    helper = os.environ.get("ACE_PB_HELPER") or str(HERE / "PblExporter.exe")
    if helper.lower().endswith(".py"):
        return [sys.executable, "-B", helper]
    path = Path(helper)
    if not path.is_file():
        raise PbError(f"helper not found: {helper}")
    data = path.read_bytes()[:4096]
    pe = int.from_bytes(data[0x3C:0x40], "little") if data[:2] == b"MZ" else -1
    if pe < 0 or data[pe:pe + 4] != b"PE\0\0" or int.from_bytes(data[pe + 4:pe + 6], "little") != 0x014C:
        raise PbError(f"helper is not an x86 executable: {helper}")
    return [str(path)]


def runtime(version: str) -> tuple[str, list[str], str] | None:
    """Return (orca dll, runtime dirs, api mode) when this PB version is installed."""
    defaults, dll, vm_dll, api = VERSIONS[version]
    override = os.environ.get(f"ACE_PB{version}_DIR")
    dirs = [override] if override else defaults
    dirs = [d for d in dirs if os.path.isdir(d)]
    orca = next((os.path.join(d, dll) for d in dirs if os.path.isfile(os.path.join(d, dll))), None)
    vm = any(os.path.isfile(os.path.join(d, vm_dll)) for d in dirs)
    if not orca or not vm:
        return None
    return orca, dirs, api


def pbl_key(pbl: Path) -> str:
    import hashlib
    st = pbl.stat()
    settings = f"{READER_VERSION}|{os.environ.get('ACE_PB_ANSI', '')}|{os.environ.get('ACE_PB_READER', '')}"
    raw = f"{settings}|{os.path.normcase(str(pbl))}|{st.st_size}|{st.st_mtime_ns}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def ansi_safe(text: str) -> bool:
    try:
        return text.encode("mbcs", "strict").decode("mbcs") == text
    except (UnicodeError, LookupError):
        return text.isascii()


def run_helper(version: str, lib: Path, out: Path) -> tuple[bool, str, list[str]]:
    """Export every object of lib into out with ORCA. Returns (ok, message, failed object names)."""
    found = runtime(version)
    if not found:
        return False, f"PB {version} runtime not installed", []
    orca, dirs, api = found
    if api == "ansi" and not ansi_safe(str(lib)):
        return False, f"PB {version} needs an ANSI-safe cache path (set ACE_PB_CACHE)", []
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join(dirs + [env.get("PATH", "")])
    import subprocess
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(helper_command() + [orca, str(lib), "exportall", str(out), api], env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=EXPORT_TIMEOUT,
                              creationflags=flags)
    except subprocess.TimeoutExpired:
        return False, f"PB {version}: helper timed out after {EXPORT_TIMEOUT}s", []
    stdout = proc.stdout.decode(ansi_codec(), "replace")
    stderr = proc.stderr.decode(ansi_codec(), "replace")
    failed = re.findall(r"\[FAIL\]\s+(\S+)", stderr)
    errors = " ".join(line.strip() for line in stderr.splitlines() if line.strip() and "[FAIL]" not in line)
    done = re.search(r"Done: OK=(\d+)", stdout)
    files = list(out.glob("*.sr?")) if out.is_dir() else []
    if proc.returncode in (0, 5) and done and (files or int(done.group(1)) == 0) and not any(w in errors for w in WRONG_VERSION):
        return True, f"PB {version}: {done.group(1)} objects", failed
    return False, f"PB {version}: {errors or 'no output'} (exit {proc.returncode})", failed


def export_with_orca(path: Path, tmp: Path, out: Path) -> tuple[str, list[str], list[str]]:
    lib = tmp / "lib.pbl"
    shutil.copyfile(path, lib)
    tried = []
    try:
        for version in ORDER:
            shutil.rmtree(out, ignore_errors=True)
            ok, message, failed = run_helper(version, lib, out)
            tried.append(message)
            if ok:
                return f"ORCA PB {version[:-1]}.{version[-1]}", failed, tried
    finally:
        lib.unlink(missing_ok=True)
    raise PbError("no installed PowerBuilder runtime could read this PBL: " + " | ".join(tried))


def ensure_export(pbl: str) -> dict:
    """Write a PBL's object sources into the cache (once per PBL state) and return its meta."""
    path = Path(pbl).expanduser()
    if not path.is_file():
        raise PbError(f"PBL not found: {pbl}")
    path = path.resolve()
    root = cache_root()
    entry = root / pbl_key(path)
    meta_file = entry / "meta.json"
    if meta_file.is_file():
        os.utime(entry)
        return json.loads(meta_file.read_text(encoding="utf-8"))
    prune_cache(root)
    tmp = root / f"{entry.name}.tmp-{os.getpid()}"
    shutil.rmtree(tmp, ignore_errors=True)
    out = tmp / "src"
    out.mkdir(parents=True)
    try:
        meta: dict = {"pbl": str(path)}
        failed: list[str] = []
        try:
            if os.environ.get("ACE_PB_READER") == "orca":
                raise ValueError("ORCA requested by ACE_PB_READER")
            sources, info = read_pbl(path)
            for name, text in sources.items():
                (out / name).write_text(text, encoding="utf-8-sig", newline="")
            meta["reader"] = "direct"
            meta.update(info)
        except ValueError as exc:
            meta["reader"], failed, tried = export_with_orca(path, tmp, out)
            meta["direct_read_error"] = str(exc)
            meta["tried"] = tried
        meta["objects"] = sorted(({"name": f.stem, "type": FORMATS.get(f.suffix.lower(), (f.suffix,))[0], "file": f.name}
                                  for f in out.glob("*.sr?")), key=lambda o: (o["type"], o["name"].lower()))
        if failed:
            meta["failed"] = failed
        meta["exported"] = time.strftime("%Y-%m-%d %H:%M:%S")
        (tmp / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        try:
            tmp.rename(entry)
        except OSError:
            if (entry / "meta.json").is_file():  # another host finished the same library first
                return json.loads((entry / "meta.json").read_text(encoding="utf-8"))
            raise
        return meta
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def source_dir(meta: dict) -> Path:
    return cache_root() / pbl_key(Path(meta["pbl"])) / "src"


def find_object(meta: dict, name: str) -> dict:
    for obj in meta["objects"]:
        if obj["name"].lower() == name.lower():
            return obj
    raise PbError(f"object '{name}' not found in {meta['pbl']} (see pb_list)")


def line_count(path: Path) -> int:
    with path.open("rb") as handle:
        return sum(1 for _ in handle)


# ---------------------------------------------------------------- tools

def library_info(meta: dict) -> dict:
    info = {"pbl": meta["pbl"], "read_by": meta["reader"]}
    for key in ("format", "datawindows_compiled_by", "not_compiled", "failed", "direct_read_error"):
        if meta.get(key):
            info[key] = meta[key]
    return info


def tool_list(pbl: str, filter: str | None = None) -> dict:
    meta = ensure_export(pbl)
    objects = meta["objects"]
    if filter:
        rx = re.compile(fnmatch_to_regex(filter), re.I)
        objects = [o for o in objects if rx.search(o["name"])]
    grouped: dict[str, list[str]] = {}
    for obj in objects:
        grouped.setdefault(obj["type"], []).append(obj["name"])
    result = library_info(meta)
    result.update({"count": len(objects), "objects": grouped})
    return result


def fnmatch_to_regex(pattern: str) -> str:
    if any(ch in pattern for ch in "*?"):
        return "^" + re.escape(pattern).replace(r"\*", ".*").replace(r"\?", ".") + "$"
    return re.escape(pattern)


def tool_export(pbl: str, objects: list[str] | None = None) -> dict:
    meta = ensure_export(pbl)
    src = source_dir(meta)
    result = library_info(meta)
    result["folder"] = str(src)
    if not objects:
        counts: dict[str, int] = {}
        for obj in meta["objects"]:
            counts[obj["type"]] = counts.get(obj["type"], 0) + 1
        result["counts"] = counts
        return result
    files, missing = [], []
    for name in objects:
        try:
            obj = find_object(meta, name)
        except PbError:
            missing.append(name)
            continue
        path = src / obj["file"]
        files.append({"name": obj["name"], "type": obj["type"], "path": str(path), "lines": line_count(path)})
    result["files"] = files
    if missing:
        result["not_found"] = missing
    return result


def expand_pbls(paths: list[str], recursive: bool = False) -> list[Path]:
    found: list[Path] = []
    for raw in paths:
        path = Path(raw).expanduser()
        if path.is_dir():
            found.extend(sorted(path.rglob("*.pbl") if recursive else path.glob("*.pbl")))
        elif path.is_file():
            found.append(path)
        else:
            raise PbError(f"path not found: {raw}")
    unique, seen = [], set()
    for path in found:
        key = os.path.normcase(str(path.resolve()))
        if key not in seen:
            seen.add(key)
            unique.append(path.resolve())
    return unique


def tool_search(pattern: str, paths: list[str], regex: bool = False, types: list[str] | None = None,
                recursive: bool = False, max_results: int = 200) -> dict:
    rx = re.compile(pattern if regex else re.escape(pattern), re.I)
    exts = {("." + t.lower().lstrip(".")) for t in types} if types else None
    files, errors, searched, total, shown = [], [], 0, 0, 0
    for pbl in expand_pbls(paths, recursive):
        try:
            meta = ensure_export(str(pbl))
        except PbError as exc:
            errors.append({"pbl": str(pbl), "error": str(exc)})
            continue
        searched += 1
        if meta.get("failed"):
            errors.append({"pbl": meta["pbl"], "error": "objects not exported, so not searched: " + ", ".join(meta["failed"])})
        src = source_dir(meta)
        for obj in meta["objects"]:
            path = src / obj["file"]
            if exts and path.suffix.lower() not in exts:
                continue
            lines = []
            with path.open(encoding="utf-8-sig", errors="replace") as handle:
                for number, line in enumerate(handle, 1):
                    if rx.search(line):
                        total += 1
                        if shown < max_results:
                            shown += 1
                            lines.append([number, line.strip()[:240]])
            if lines:
                files.append({"pbl": meta["pbl"], "object": obj["name"], "type": obj["type"], "path": str(path), "lines": lines})
    result = {"pattern": pattern, "libraries": searched, "matches": total, "files": files}
    if total > shown:
        result["truncated"] = f"showing {shown} of {total} lines; narrow the pattern or types"
    if errors:
        result["errors"] = errors
    return result


def tool_object(pbl: str, name: str) -> dict:
    meta = ensure_export(pbl)
    obj = find_object(meta, name)
    path = source_dir(meta) / obj["file"]
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    result = {"pbl": meta["pbl"], "name": obj["name"], "type": obj["type"], "path": str(path)}
    if obj["type"] == "DataWindow":
        result.update(parse_datawindow(text))
    else:
        result.update(parse_script_object(text))
    return result


# ---------------------------------------------------------------- DataWindow parser

def unescape(value: str) -> str:
    table = {'"': '"', "'": "'", "~": "~", "t": "\t", "r": "\r", "n": "\n"}
    return re.sub(r"~(.)", lambda m: table.get(m[1].lower(), m[0]), value, flags=re.S) if "~" in value else value


class Scanner:
    """Tokenizer for DataWindow syntax: name(attr=value ...) with quoted strings and nested groups."""

    WORD = re.compile(r"[\w.$#\[\]-]+")
    BARE = re.compile(r"[^\s()]+(?:\([^()]*\))?")

    def __init__(self, text: str, line: int = 1):
        self.text, self.i, self.line = text, 0, line

    def peek(self) -> str:
        return self.text[self.i] if self.i < len(self.text) else ""

    def advance(self, count: int = 1) -> str:
        chunk = self.text[self.i:self.i + count]
        self.line += chunk.count("\n")
        self.i += count
        return chunk

    def skip_space(self, chars=" \t\r\n,") -> None:
        while self.peek() and self.peek() in chars:
            self.advance()

    def word(self, pattern=WORD) -> str:
        m = pattern.match(self.text, self.i)
        return self.advance(m.end() - self.i) if m else ""

    def quoted(self) -> str:
        quote = self.advance()
        start = self.i
        while self.peek():
            ch = self.peek()
            if ch == "~":
                self.advance(2)
                continue
            if ch == quote:
                value = self.text[start:self.i]
                self.advance()
                return value
            self.advance()
        return self.text[start:self.i]

    def group(self) -> tuple[str, int]:
        """Read a balanced (...) group; return its inner text and start line."""
        start_line = self.line
        self.advance()
        start, depth = self.i, 1
        while self.peek():
            ch = self.peek()
            if ch in "\"'":
                self.quoted()
                continue
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    inner = self.text[start:self.i]
                    self.advance()
                    return inner, start_line
            self.advance()
        return self.text[start:self.i], start_line

    def attrs(self) -> list[tuple[str, object, int]]:
        """Parse key=value pairs; value is str (quoted, unescaped), ('group', inner, line), or bare str."""
        items = []
        while True:
            self.skip_space()
            if not self.peek():
                return items
            line = self.line
            key = self.word()
            if not key:
                self.advance()
                continue
            self.skip_space(" \t")
            assigned = self.peek() == "="
            if assigned:
                self.advance()
                self.skip_space(" \t")
            if self.peek() == "(":
                value = ("group", *self.group())
            elif not assigned:
                value = ""
            elif self.peek() in "\"'":
                value = unescape(self.quoted())
            else:
                value = self.word(self.BARE)
            items.append((key, value, line))


def top_objects(text: str) -> list[tuple[str, str, int]]:
    """Split DataWindow source into top-level objects (kind, inner text, line)."""
    scanner = Scanner(text)
    objects = []
    while scanner.peek():
        scanner.skip_space()
        if not scanner.peek():
            break
        start = scanner.line
        name = scanner.word()
        if name and scanner.peek() == "(":
            inner, _ = scanner.group()
            objects.append((name, inner, start))
            continue
        if not name:
            scanner.advance()
        else:  # e.g. "release 7;" or "$PBExportHeader$..." lines
            while scanner.peek() and scanner.peek() != "\n":
                scanner.advance()
    return objects


def parse_values(raw: str) -> list[dict]:
    """values="Label\\tCODE/Label2\\tCODE2/" -> [{"value": "CODE", "label": "Label"}]."""
    pairs = []
    for part in raw.split("/"):
        if not part:
            continue
        label, _, value = part.partition("\t")
        pairs.append({"value": value, "label": label})
    return pairs


def parse_arguments(inner: str) -> list[dict]:
    return [{"name": n, "type": t} for n, t in re.findall(r'\(\s*"([^"]+)"\s*,\s*(\w+)\s*\)', inner)]


def parse_pbselect(sql: str) -> dict:
    items = []
    for key, value, line in Scanner(sql.strip()).attrs():
        if key.upper() == "PBSELECT" and isinstance(value, tuple):
            items.extend(Scanner(value[1]).attrs())  # ORDER and ARG may follow the closing parenthesis
        else:
            items.append((key, value, line))
    parts: dict[str, list] = {}
    for key, value, _ in items:
        if not isinstance(value, tuple):
            continue
        fields = {k.upper(): v for k, v, _ in Scanner(value[1]).attrs() if not isinstance(v, tuple)}
        parts.setdefault(key.upper(), []).append(fields)
    result = {}
    # Output order is independent of the order of groups in the export.
    for key, dest in (("TABLE", "tables"), ("COLUMN", "columns"), ("COMPUTE", "computes"), ("JOIN", "joins"),
                      ("WHERE", "where"), ("ORDER", "order"), ("GROUP", "group"), ("ARG", "args")):
        if key in parts:
            result[dest] = [select_part(key, fields) for fields in parts[key]]
    return result


def select_part(key, fields):
    name = fields.get("NAME", "")
    if key == "JOIN":
        return " ".join(fields.get(k, "") for k in ("LEFT", "OP", "RIGHT")).strip() + (
            f' (outer {fields["OUTER1"]})' if fields.get("OUTER1") else "")
    if key == "WHERE":
        return " ".join(fields[k] for k in ("EXP1", "OP", "EXP2", "LOGIC") if fields.get(k))
    if key == "ORDER" and fields.get("ASC", "yes").lower() == "no":
        return name + " desc"
    if key == "ARG":
        return f'{name} {fields.get("TYPE", "")}'.strip()
    return name

UPDATE_WHERE = {"0": "key columns", "1": "key and updatable columns", "2": "key and modified columns"}
EDIT_KEYS = ("dddw.name", "dddw.displaycolumn", "dddw.datacolumn", "ddlb.limit", "checkbox.on", "checkbox.off",
             "checkbox.text", "editmask.mask", "radiobuttons.columns", "edit.required", "edit.limit", "edit.displayonly")


def control_style(flat: dict) -> dict:
    style = {k: flat[k] for k in EDIT_KEYS if k in flat and
             (flat[k] not in ("", "0", "no") or k in ("checkbox.on", "checkbox.off"))}
    if isinstance(flat.get("values"), str) and flat["values"]:
        style["values"] = parse_values(flat["values"])
    return style


CONTROL_FIELDS = {"compute": ("name", "band", "expression"), "report": ("name", "dataobject"),
                  "group": ("level", "by"), "button": ("name", "text", "action")}

def parse_datawindow(text: str) -> dict:
    header = {}
    m = re.search(r"^\W*release\s+([\d.]+)", text, re.M)
    if m:
        header["release"] = m.group(1)
    m = re.search(r"\$PBExportComments\$(.*)", text)
    if m and m.group(1).strip():
        header["comments"] = m.group(1).strip()
    columns, controls, labels = [], {}, {}
    result = header
    extras = {k: [] for k in ("computes", "reports", "groups", "dddw", "buttons")}
    for kind, inner, line in top_objects(text):
        if kind not in CONTROL_FIELDS and kind not in ("table", "column", "text"):
            continue
        items = Scanner(inner, line).attrs()
        if kind == "table":
            for key, value, iline in items:
                if key == "column" and isinstance(value, tuple):
                    flat = {k: v for k, v, _ in Scanner(value[1], value[2]).attrs()}
                    col = {"id": len(columns) + 1, "name": flat.get("name", ""), "dbname": flat.get("dbname", ""),
                           "type": flat.get("type", ""), "line": iline}
                    if flat.get("key") == "yes":
                        col["key"] = True
                    if flat.get("update") == "yes":
                        col["updatable"] = True
                    if flat.get("values"):
                        col["values"] = parse_values(flat["values"])
                    if flat.get("initial"):
                        col["initial"] = flat["initial"]
                    columns.append(col)
                elif key == "retrieve" and isinstance(value, str):
                    sql = value
                    retrieve = {"line": iline, "end_line": iline + sql.count("\n")}
                    if sql.lstrip().upper().startswith("PBSELECT"):
                        retrieve["pbselect"] = parse_pbselect(sql)
                    else:
                        retrieve["sql"] = sql.strip()
                    result["retrieve"] = retrieve
                elif key == "arguments" and isinstance(value, tuple):
                    result["arguments"] = {"line": iline, "items": parse_arguments(value[1])}
                elif key == "update" and isinstance(value, str):
                    result.setdefault("update", {})["table"] = value
                    result["update"]["line"] = iline
                elif key in ("updatewhere", "updatekeyinplace") and isinstance(value, str):
                    if key == "updatewhere":
                        result.setdefault("update", {})["where"] = UPDATE_WHERE.get(value, value)
                    else:
                        result.setdefault("update", {})["key_in_place"] = value == "yes"
                elif key == "procedure" and isinstance(value, str):
                    result["procedure"] = {"line": iline, "text": value.strip()}
            continue
        flat = {}  # first occurrence wins on controls, unlike table column attributes
        for key, value, _ in items:
            flat.setdefault(key, value)
        if kind == "column":
            ctl = {"line": line, "band": flat.get("band", "")}
            for key in ("tabsequence", "protect", "visible"):
                if isinstance(flat.get(key), str) and flat[key] not in ("", "0") and not (key == "visible" and flat[key] == "1"):
                    ctl[key] = flat[key]
            ctl.update(control_style(flat))
            if flat.get("dddw.name"):
                extras["dddw"].append({"column": flat.get("name", ""), "dataobject": flat["dddw.name"], "line": line})
            controls[str(flat.get("name") or flat.get("id"))] = ctl
            if flat.get("id") and not flat.get("name"):
                controls["#" + flat["id"]] = ctl
        elif kind == "text":
            if flat.get("name"):
                labels[flat["name"]] = (flat.get("text", ""), line)
        else:
            item = {k: flat.get(k, "") for k in CONTROL_FIELDS[kind]}
            item["line"] = line
            if kind == "report" and (args := flat.get("nest_arguments")):
                item["nest_arguments"] = args[1] if isinstance(args, tuple) else args
            if kind == "group":
                by = flat.get("by")
                item["by"] = re.findall(r'"([^"]+)"', by[1]) if isinstance(by, tuple) else by
            extras[kind + "s"].append(item)
    for col in columns:
        ctl = controls.get(col["name"]) or controls.get("#" + str(col["id"]))
        if ctl:
            col["control"] = ctl
        label = labels.get(col["name"] + "_t")
        if label:
            col["label"] = label[0]
            col["label_line"] = label[1]
    if "update" in result:
        for flag in ("key", "updatable"):
            result["update"][flag + "_columns"] = [c["name"] for c in columns if c.get(flag)]
    result["columns"] = columns
    result.update((k, v) for k, v in extras.items() if v)
    return result


# ---------------------------------------------------------------- window / user object outline

def script_code(line: str, in_comment: bool):
    """(code part of one PowerScript line without // and /* */ comments, still inside a block comment)."""
    out, i, quote = [], 0, None
    while i < len(line):
        ch = line[i]
        if in_comment:
            if line.startswith("*/", i):
                in_comment, i = False, i + 2
            else:
                i += 1
            continue
        if quote:
            out.append(ch)
            if ch == "~" and i + 1 < len(line):  # PowerScript escape
                out.append(line[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            out.append(ch)
        elif line.startswith("//", i):
            break
        elif line.startswith("/*", i):
            in_comment, i = True, i + 2
            continue
        else:
            out.append(ch)
        i += 1
    return "".join(out), in_comment


def parse_script_object(text: str) -> dict:
    lines = text.splitlines()
    out: dict = {}
    controls, events, functions, dataobjects = [], [], [], []
    current_type = None
    open_block = None
    in_forward = False
    owner = None
    in_comment = False
    for number, raw in enumerate(lines, 1):
        line = raw.lstrip("\ufeff")
        code, in_comment = script_code(line, in_comment)
        stripped = line.strip()
        low = stripped.lower()
        if low == "forward":
            in_forward = True
            continue
        if low == "end forward":
            in_forward = False
            continue
        if in_forward:
            continue
        m = re.match(r"global type (\w+) from ([\w`]+)", stripped, re.I)
        if m:
            owner = None
            if "ancestor" not in out:
                out["ancestor"] = m.group(2)
                out["ancestor_line"] = number
            continue
        m = re.match(r"type (\w+) from ([\w`]+) within (\w+)", stripped, re.I)
        if m:
            current_type = {"name": m.group(1), "class": m.group(2), "line": number}
            controls.append(current_type)
            owner = m.group(1)
            continue
        if low == "end type":
            current_type = None
            continue
        m = re.match(r'(?:string\s+)?dataobject\s*=\s*"([^"]+)"', stripped, re.I)
        if m and current_type is not None:
            current_type["dataobject"] = m.group(1)
            current_type["dataobject_line"] = number
            continue
        m = re.search(r'(\w+)\.dataobject\s*=\s*(.+?)\s*$', code.strip(), re.I)
        if m:
            dataobjects.append({"control": m.group(1), "value": m.group(2).rstrip(";"), "line": number})
        m = re.match(r"event (?:type \w+ )?([\w:]+)\s*(?:\(.*?\))?\s*;", stripped, re.I)
        if m and open_block is None:
            name = m.group(1) if "::" in m.group(1) or owner is None else f"{owner}::{m.group(1)}"
            open_block = {"kind": "event", "name": name, "line": number}
            if re.search(r"call super::", stripped, re.I):
                open_block["calls_super"] = True
            continue
        m = re.match(r"(?:(?:public|private|protected|global)\s+)?(function\s+\w+|subroutine)\s+(\w+)\s*\(.*\)\s*;", stripped, re.I)
        if m and open_block is None and not low.startswith("forward"):
            open_block = {"kind": "function", "name": m.group(2), "line": number,
                          "returns": m.group(1).split()[1] if m.group(1).lower().startswith("function") else None}
            continue
        if open_block is not None and re.match(r"end (event|function|subroutine)\b", low):
            open_block["end_line"] = number
            if open_block["kind"] == "event":
                events.append({k: v for k, v in open_block.items() if k != "kind"})
            else:
                functions.append({k: v for k, v in open_block.items() if k not in ("kind",) and v is not None})
            open_block = None
    if controls:
        out["controls"] = controls
    if events:
        out["events"] = events
    if functions:
        out["functions"] = functions
    if dataobjects:
        out["dataobject_assignments"] = dataobjects
    return out


# ---------------------------------------------------------------- MCP

PBL_PROP = {"type": "string", "description": "Absolute path to the .pbl file. It is only read."}
TOOLS = [
    {"name": "pb_list",
     "description": "Browse PBL objects by type and optional name filter. Direct reading needs no PowerBuilder installation.",
     "inputSchema": {"type": "object", "properties": {"pbl": PBL_PROP,
                     "filter": {"type": "string", "description": "Name filter: substring, or a wildcard like d_order*"}},
                     "required": ["pbl"]}},
    {"name": "pb_export",
     "description": "Get source paths and line counts (.srw window, .srd DataWindow, .sru user object, .srf function, .srm menu), or the folder and counts for a whole library.",
     "inputSchema": {"type": "object", "properties": {"pbl": PBL_PROP,
                     "objects": {"type": "array", "items": {"type": "string"}, "description": "Object names, e.g. [\"w_order\", \"d_order_list\"]"}},
                     "required": ["pbl"]}},
    {"name": "pb_search",
     "description": "Where-used search for tables, columns, DataWindows, functions and windows across PBLs. Returns matching files and lines, ignoring case.",
     "inputSchema": {"type": "object", "properties": {
         "pattern": {"type": "string", "description": "Text to find; a regular expression when regex is true"},
         "paths": {"type": "array", "items": {"type": "string"}, "description": ".pbl files or folders holding them"},
         "regex": {"type": "boolean", "default": False},
         "types": {"type": "array", "items": {"type": "string"}, "description": "Limit to extensions, e.g. [\"srw\", \"srd\"]"},
         "recursive": {"type": "boolean", "default": False, "description": "Also search .pbl files in subfolders"},
         "max_results": {"type": "integer", "default": 200, "description": "Maximum matching lines returned"}},
         "required": ["pattern", "paths"]}},
    {"name": "pb_object",
     "description": "Inspect with line numbers. DataWindow: SQL/PBSELECT, arguments, columns (db name, type, key, updatable, code values, label, tab order, protect, dropdown), update table/where mode, computes, groups, nested reports. Window/UO/menu: ancestor, controls and DataObjects, events/functions with line ranges, runtime DataObject assignments.",
     "inputSchema": {"type": "object", "properties": {"pbl": PBL_PROP,
                     "name": {"type": "string", "description": "Object name, e.g. d_order_list or w_order"}},
                     "required": ["pbl", "name"]}},
]
HANDLERS = {
    "pb_list": lambda a: tool_list(a["pbl"], a.get("filter")),
    "pb_export": lambda a: tool_export(a["pbl"], a.get("objects")),
    "pb_search": lambda a: tool_search(a["pattern"], a["paths"], bool(a.get("regex")), a.get("types"),
                                       bool(a.get("recursive")), int(a.get("max_results") or 200)),
    "pb_object": lambda a: tool_object(a["pbl"], a["name"]),
}


def compact(value, indent: int = 0, width: int = 160) -> str:
    """JSON with small objects and lists kept on one line."""
    flat = json.dumps(value, ensure_ascii=False)
    if len(flat) + indent <= width or not isinstance(value, (dict, list)) or not value:
        return flat
    pad, inner = " " * indent, " " * (indent + 1)
    if isinstance(value, dict):
        body = ",\n".join(f"{inner}{json.dumps(k, ensure_ascii=False)}: {compact(v, indent + 1, width)}" for k, v in value.items())
        return "{\n" + body + "\n" + pad + "}"
    if all(not isinstance(v, (dict, list)) for v in value):
        rows, row = [], []
        for item in (json.dumps(v, ensure_ascii=False) for v in value):
            if row and len(inner) + len(", ".join(row + [item])) > width:
                rows.append(", ".join(row))
                row = []
            row.append(item)
        rows.append(", ".join(row))
        return "[\n" + ",\n".join(inner + r for r in rows) + "\n" + pad + "]"
    body = ",\n".join(inner + compact(v, indent + 1, width) for v in value)
    return "[\n" + body + "\n" + pad + "]"


def cli(argv: list[str]) -> int:
    import argparse
    parser = argparse.ArgumentParser(prog="pb_mcp.py", description="PowerBuilder library tools (ACE).")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list"); p.add_argument("pbl"); p.add_argument("--filter")
    p = sub.add_parser("export"); p.add_argument("pbl"); p.add_argument("objects", nargs="*")
    p = sub.add_parser("search"); p.add_argument("pattern"); p.add_argument("paths", nargs="+")
    p.add_argument("--regex", action="store_true"); p.add_argument("--type", action="append", dest="types")
    p.add_argument("--recursive", action="store_true"); p.add_argument("--max", type=int, default=200)
    p = sub.add_parser("object"); p.add_argument("pbl"); p.add_argument("name")
    args = vars(parser.parse_args(argv))
    cmd = args.pop("cmd")
    try:
        if cmd == "search":  # CLI --max 0 is literal; MCP treats zero as the default.
            data = tool_search(max_results=args.pop("max"), **args)
        else:
            data = HANDLERS["pb_" + cmd](args)
    except PbError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    sys.stdout.reconfigure(encoding="utf-8")
    print(compact(data))
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1:
        sys.exit(cli(sys.argv[1:]))
    sys.path.insert(0, str(HERE.parents[2] / "mcp"))  # an older registration pointing here still gets the full server
    import ace_mcp
    ace_mcp.serve()
