"""PowerBuilder source tools for ACE: an MCP stdio server and a CLI over the same functions.

Run with no arguments to serve MCP on stdio. CLI fallback:
    python -B pb_mcp.py list   <pbl> [--filter d_order*]
    python -B pb_mcp.py export <pbl> [object ...]
    python -B pb_mcp.py search <pattern> <pbl-or-folder> [...] [--regex] [--type srw ...]
    python -B pb_mcp.py object <pbl> <object>

Object source is read straight from the PBL file (no PowerBuilder install needed):
a PBL keeps each object's source text (.srw, .srd, .sru ...) as an entry in its
directory tree. When that read fails, the bundled x86 helper (PblExporter.exe)
exports through an installed PowerBuilder ORCA DLL (PB 12.5, 10.5, 7.0).
The source PBL is only read. Source files go to a cache under %TEMP%\\ace-pb;
unchanged PBLs (same path, size and mtime) reuse it, and entries unused for
CACHE_DAYS are removed.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

SERVER_NAME = "ace"
SERVER_VERSION = "1.0.0"
HERE = Path(__file__).resolve().parent
CACHE_DAYS = 3
EXPORT_TIMEOUT = 900
READER_VERSION = 2  # bump when the cached output format changes

VERSIONS = {
    "125": {"dirs": [r"C:\Program Files\Sybase\Shared\PowerBuilder"], "orca": "PBORC125.DLL", "vm": "PBVM125.DLL", "api": "unicode"},
    "105": {"dirs": [r"C:\Program Files\Sybase\Shared\PowerBuilder"], "orca": "PBORC105.DLL", "vm": "PBVM105.DLL", "api": "unicode"},
    "70": {"dirs": [r"C:\Program Files (x86)\Sybase\Shared\PowerBuilder", r"C:\Program Files\Sybase\Shared\PowerBuilder"],
           "orca": "pborc70.dll", "vm": "pbvm70.dll", "api": "ansi"},
}
ORDER = ["125", "105", "70"]
TYPES = {".sra": "Application", ".srd": "DataWindow", ".srf": "Function", ".srm": "Menu", ".srq": "Query",
         ".srs": "Structure", ".sru": "UserObject", ".srw": "Window", ".srp": "Pipeline", ".srj": "Project",
         ".srx": "ProxyObject"}
COMPILED = {".sra": ".apl", ".srd": ".dwo", ".srf": ".fun", ".srm": ".men", ".srq": ".qry", ".srs": ".str",
            ".sru": ".udo", ".srw": ".win", ".srp": ".pip", ".srj": ".prj", ".srx": ".prx"}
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
        if ext not in TYPES or not SAFE_NAME.match(name):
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
            "not_compiled": sorted(n for n in sources if os.path.splitext(n)[0].lower() + COMPILED[os.path.splitext(n)[1].lower()] not in names)}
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
    spec = VERSIONS[version]
    override = os.environ.get(f"ACE_PB{version}_DIR")
    dirs = [override] if override else spec["dirs"]
    dirs = [d for d in dirs if os.path.isdir(d)]
    orca = next((os.path.join(d, spec["orca"]) for d in dirs if os.path.isfile(os.path.join(d, spec["orca"]))), None)
    vm = any(os.path.isfile(os.path.join(d, spec["vm"])) for d in dirs)
    if not orca or not vm:
        return None
    return orca, dirs, spec["api"]


def pbl_key(pbl: Path) -> str:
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
        meta["objects"] = sorted(({"name": f.stem, "type": TYPES.get(f.suffix.lower(), f.suffix), "file": f.name}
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
    out, i = [], 0
    table = {'"': '"', "'": "'", "~": "~", "t": "\t", "r": "\r", "n": "\n"}
    while i < len(value):
        ch = value[i]
        if ch == "~" and i + 1 < len(value):
            nxt = value[i + 1]
            out.append(table.get(nxt.lower(), "~" + nxt) if nxt.lower() in table else "~" + nxt)
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


class Scanner:
    """Tokenizer for DataWindow syntax: name(attr=value ...) with quoted strings and nested groups."""

    def __init__(self, text: str, line: int = 1):
        self.text, self.i, self.line = text, 0, line

    def peek(self) -> str:
        return self.text[self.i] if self.i < len(self.text) else ""

    def advance(self, count: int = 1) -> str:
        chunk = self.text[self.i:self.i + count]
        self.line += chunk.count("\n")
        self.i += count
        return chunk

    def skip_space(self) -> None:
        while self.peek() and self.peek() in " \t\r\n,":
            self.advance()

    def word(self) -> str:
        m = re.compile(r"[\w.$#\[\]-]+").match(self.text, self.i)
        if not m:
            return ""
        return self.advance(m.end() - self.i)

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
            self.skip_space_only()
            if self.peek() == "(" :
                inner, gline = self.group()
                items.append((key, ("group", inner, gline), line))
                continue
            if self.peek() != "=":
                items.append((key, "", line))
                continue
            self.advance()
            self.skip_space_only()
            ch = self.peek()
            if ch in "\"'":
                items.append((key, unescape(self.quoted()), line))
            elif ch == "(":
                inner, gline = self.group()
                items.append((key, ("group", inner, gline), line))
            else:
                m = re.compile(r"[^\s()]+(?:\([^()]*\))?").match(self.text, self.i)
                value = self.advance(m.end() - self.i) if m else ""
                items.append((key, value, line))

    def skip_space_only(self) -> None:
        while self.peek() and self.peek() in " \t":
            self.advance()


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


def attr_map(inner: str, line: int) -> tuple[dict, list[tuple[str, object, int]]]:
    items = Scanner(inner, line).attrs()
    flat = {}
    for key, value, _ in items:
        flat.setdefault(key, value)
    return flat, items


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
    if "TABLE" in parts:
        result["tables"] = [t.get("NAME", "") for t in parts["TABLE"]]
    if "COLUMN" in parts:
        result["columns"] = [c.get("NAME", "") for c in parts["COLUMN"]]
    if "COMPUTE" in parts:
        result["computes"] = [c.get("NAME", "") for c in parts["COMPUTE"]]
    if "JOIN" in parts:
        result["joins"] = [f'{j.get("LEFT", "")} {j.get("OP", "")} {j.get("RIGHT", "")}'.strip()
                           + (f' (outer {j["OUTER1"]})' if j.get("OUTER1") else "") for j in parts["JOIN"]]
    if "WHERE" in parts:
        result["where"] = [" ".join(x for x in (w.get("EXP1", ""), w.get("OP", ""), w.get("EXP2", ""), w.get("LOGIC", "")) if x)
                           for w in parts["WHERE"]]
    if "ORDER" in parts:
        result["order"] = [o.get("NAME", "") + (" desc" if o.get("ASC", "yes").lower() == "no" else "") for o in parts["ORDER"]]
    if "GROUP" in parts:
        result["group"] = [g.get("NAME", "") for g in parts["GROUP"]]
    if "ARG" in parts:
        result["args"] = [f'{a.get("NAME", "")} {a.get("TYPE", "")}'.strip() for a in parts["ARG"]]
    return result


UPDATE_WHERE = {"0": "key columns", "1": "key and updatable columns", "2": "key and modified columns"}
EDIT_KEYS = ("dddw.name", "dddw.displaycolumn", "dddw.datacolumn", "ddlb.limit", "checkbox.on", "checkbox.off",
             "checkbox.text", "editmask.mask", "radiobuttons.columns", "edit.required", "edit.limit", "edit.displayonly")


def control_style(flat: dict) -> dict:
    style = {}
    for key in EDIT_KEYS:
        if key in flat and flat[key] not in ("", "0", "no") or key in ("checkbox.on", "checkbox.off") and key in flat:
            style[key] = flat[key]
    if isinstance(flat.get("values"), str) and flat["values"]:
        style["values"] = parse_values(flat["values"])
    return style


def parse_datawindow(text: str) -> dict:
    header = {}
    m = re.search(r"^\W*release\s+([\d.]+)", text, re.M)
    if m:
        header["release"] = m.group(1)
    m = re.search(r"\$PBExportComments\$(.*)", text)
    if m and m.group(1).strip():
        header["comments"] = m.group(1).strip()
    columns, controls, labels = [], {}, {}
    result: dict = {}
    computes, reports, groups, dddws, buttons = [], [], [], [], []
    for kind, inner, line in top_objects(text):
        if kind == "table":
            _, items = attr_map(inner, line)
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
        elif kind == "column":
            flat, _ = attr_map(inner, line)
            ctl = {"line": line, "band": flat.get("band", "")}
            for key in ("tabsequence", "protect", "visible"):
                if isinstance(flat.get(key), str) and flat[key] not in ("", "0") and not (key == "visible" and flat[key] == "1"):
                    ctl[key] = flat[key]
            ctl.update(control_style(flat))
            if flat.get("dddw.name"):
                dddws.append({"column": flat.get("name", ""), "dataobject": flat["dddw.name"], "line": line})
            controls[str(flat.get("name") or flat.get("id"))] = ctl
            if flat.get("id") and not flat.get("name"):
                controls["#" + flat["id"]] = ctl
        elif kind == "text":
            flat, _ = attr_map(inner, line)
            if flat.get("name"):
                labels[flat["name"]] = (flat.get("text", ""), line)
        elif kind == "compute":
            flat, _ = attr_map(inner, line)
            computes.append({"name": flat.get("name", ""), "band": flat.get("band", ""),
                             "expression": flat.get("expression", ""), "line": line})
        elif kind == "report":
            flat, _ = attr_map(inner, line)
            rep = {"name": flat.get("name", ""), "dataobject": flat.get("dataobject", ""), "line": line}
            if flat.get("nest_arguments"):
                rep["nest_arguments"] = flat["nest_arguments"][1] if isinstance(flat["nest_arguments"], tuple) else flat["nest_arguments"]
            reports.append(rep)
        elif kind == "group":
            flat, _ = attr_map(inner, line)
            by = flat.get("by")
            groups.append({"level": flat.get("level", ""), "by": re.findall(r'"([^"]+)"', by[1]) if isinstance(by, tuple) else by, "line": line})
        elif kind == "button":
            flat, _ = attr_map(inner, line)
            buttons.append({"name": flat.get("name", ""), "text": flat.get("text", ""), "action": flat.get("action", ""), "line": line})
    for col in columns:
        ctl = controls.get(col["name"]) or controls.get("#" + str(col["id"]))
        if ctl:
            col["control"] = ctl
        label = labels.get(col["name"] + "_t")
        if label:
            col["label"] = label[0]
            col["label_line"] = label[1]
    keys = [c["name"] for c in columns if c.get("key")]
    if "update" in result:
        result["update"]["key_columns"] = keys
        result["update"]["updatable_columns"] = [c["name"] for c in columns if c.get("updatable")]
    out = dict(header)
    out.update(result)
    out["columns"] = columns
    for name, value in (("computes", computes), ("reports", reports), ("groups", groups), ("dddw", dddws), ("buttons", buttons)):
        if value:
            out[name] = value
    return out


# ---------------------------------------------------------------- window / user object outline

def parse_script_object(text: str) -> dict:
    lines = text.splitlines()
    out: dict = {}
    controls, events, functions, dataobjects = [], [], [], []
    current_type = None
    open_block = None
    in_forward = False
    owner = None
    for number, raw in enumerate(lines, 1):
        line = raw.lstrip("\ufeff")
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
        m = re.search(r'(\w+)\.dataobject\s*=\s*(.+?)\s*$', stripped, re.I)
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
     "description": "List the objects in a PowerBuilder library (.pbl), grouped by type. Reads the source straight from the PBL file; no PowerBuilder install is needed.",
     "inputSchema": {"type": "object", "properties": {"pbl": PBL_PROP,
                     "filter": {"type": "string", "description": "Name filter: substring, or a wildcard like d_order*"}},
                     "required": ["pbl"]}},
    {"name": "pb_export",
     "description": "Write PowerBuilder objects as source files (.srw window, .srd DataWindow, .sru user object, .srf function, .srm menu ...) and return their paths and line counts. Read the files for line-numbered evidence. Omit objects to get the folder holding the whole library.",
     "inputSchema": {"type": "object", "properties": {"pbl": PBL_PROP,
                     "objects": {"type": "array", "items": {"type": "string"}, "description": "Object names, e.g. [\"w_order\", \"d_order_list\"]"}},
                     "required": ["pbl"]}},
    {"name": "pb_search",
     "description": "Search PowerBuilder source (case-insensitive) across libraries for 'where used' questions: a table, column, DataWindow, function or window name. Returns each matching object's file with line numbers.",
     "inputSchema": {"type": "object", "properties": {
         "pattern": {"type": "string", "description": "Text to find; a regular expression when regex is true"},
         "paths": {"type": "array", "items": {"type": "string"}, "description": ".pbl files or folders holding them"},
         "regex": {"type": "boolean", "default": False},
         "types": {"type": "array", "items": {"type": "string"}, "description": "Limit to extensions, e.g. [\"srw\", \"srd\"]"},
         "recursive": {"type": "boolean", "default": False, "description": "Also search .pbl files in subfolders"},
         "max_results": {"type": "integer", "default": 200, "description": "Maximum matching lines returned"}},
         "required": ["pattern", "paths"]}},
    {"name": "pb_object",
     "description": "Summarize one PowerBuilder object with source line numbers. DataWindow: retrieve SQL or PBSELECT parts, arguments, columns (db name, type, key, updatable, code values, label, tab order, protect, dropdown), update table and where mode, computed fields, nested reports, groups. Window/user object/menu: ancestor, controls with their dataobject, events and functions with line ranges, runtime dataobject assignments.",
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
INSTRUCTIONS = ("PowerBuilder library tools. Read the real source before describing PB behavior, "
                "and cite the returned file paths and line numbers.")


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


def handle(message: dict) -> dict | None:
    method, msg_id = message.get("method"), message.get("id")
    if msg_id is None:
        return None
    if method == "initialize":
        version = (message.get("params") or {}).get("protocolVersion") or "2025-06-18"
        result = {"protocolVersion": version, "capabilities": {"tools": {}},
                  "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION}, "instructions": INSTRUCTIONS}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        params = message.get("params") or {}
        handler = HANDLERS.get(params.get("name"))
        if handler is None:
            return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32602, "message": f"unknown tool {params.get('name')}"}}
        try:
            data = handler(params.get("arguments") or {})
            result = {"content": [{"type": "text", "text": compact(data)}]}
        except Exception as exc:  # a tool failure must never end the server
            if isinstance(exc, PbError):
                text = str(exc)
            elif isinstance(exc, KeyError):
                text = f"missing argument {exc}"
            else:
                text = f"{type(exc).__name__}: {exc}"
            result = {"content": [{"type": "text", "text": text}], "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def serve() -> None:
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    for raw in stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            message = json.loads(raw.decode("utf-8"))
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            reply = handle(message) if isinstance(message, dict) else None
        if reply is not None:
            stdout.write(json.dumps(reply, ensure_ascii=False).encode("utf-8") + b"\n")
            stdout.flush()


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
    args = parser.parse_args(argv)
    try:
        if args.cmd == "list":
            data = tool_list(args.pbl, args.filter)
        elif args.cmd == "export":
            data = tool_export(args.pbl, args.objects)
        elif args.cmd == "search":
            data = tool_search(args.pattern, args.paths, args.regex, args.types, args.recursive, args.max)
        else:
            data = tool_object(args.pbl, args.name)
    except PbError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    sys.stdout.reconfigure(encoding="utf-8")
    print(compact(data))
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1:
        sys.exit(cli(sys.argv[1:]))
    serve()
