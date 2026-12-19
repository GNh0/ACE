"""Read-only ACE installation and hook-registration inventory. Starts no host or model."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re

try:
    import tomllib
except ImportError:
    tomllib = None

ROOT = Path(__file__).resolve().parents[1]
ID = 'ace@gnho-labs'
HOST_MANIFESTS = {'claude': '.claude-plugin/plugin.json', 'codex': '.codex-plugin/plugin.json',
                  'antigravity': '.antigravity-plugin/plugin.json'}
HOOK_EVENTS = {'SessionStart', 'PreToolUse', 'PostToolUse', 'Stop'}


# Python 3.10 lacks tomllib. Read only the scalar metadata used by this diagnostic.
# Consume strings and bracketed values so unrelated multiline settings cannot look like hook tables.
TOML_TOKEN = re.compile(
    r'(?s:"{3}(?:\\.|[^\\])*?"{3}|\'{3}.*?\'{3}|"(?:\\.|[^"\\\n])*"|\'[^\'\n]*\')'
    r"""|#[^\n]*|[\[\]{}\n]|[^"'#\[\]{}\n]+"""
)
TOML_KEY = re.compile(r"""\s*("(?:\\.|[^"\\])*"|'[^']*'|[A-Za-z0-9_-]+)\s*(\.|$)""")
TOML_METADATA = {
    'plugins': (['plugins', ID], 3, ('enabled',)),
    'features': (['features'], 2, ('hooks', 'codex_hooks')),
    'hooks': (['hooks', 'state'], 4, ('enabled', 'trusted_hash', 'trusted_content_hash')),
}


def toml_keys(text):
    keys = []
    text = text.strip()
    while text:
        match = TOML_KEY.match(text)
        if not match:
            raise ValueError('unsupported TOML key')
        key = match[1]
        keys.append(json.loads(key) if key.startswith('"') else key.strip("'"))
        text = text[match.end():]
        if bool(text) != (match[2] == '.'):
            raise ValueError('invalid dotted key')
    return keys


def codex_toml(text):
    if tomllib:
        return tomllib.loads(text)
    data, table, stack, parts = {}, [], [], []
    headers = set()
    offset = 0
    for token in TOML_TOKEN.finditer(text + '\n'):
        if token.start() != offset:
            raise ValueError('unsupported TOML syntax')
        offset = token.end()
        value = token[0]
        if value.startswith('#'):
            continue
        if value in ('[', '{'):
            stack.append(']' if value == '[' else '}')
        elif value in (']', '}'):
            if not stack or stack.pop() != value:
                raise ValueError('unbalanced TOML brackets')
        if value != '\n' or stack:
            parts.append(value)
            continue
        line = ''.join(parts).strip()
        parts.clear()
        if not line:
            continue
        if line.startswith('['):
            array = line.startswith('[[')
            table = toml_keys(line[2:-2] if array else line[1:-1])
            if not table or (array and (table[0] in ('plugins', 'features') or table[:2] == ['hooks', 'state'])):
                raise ValueError('unsupported metadata table')
            header = tuple(table)
            if header in headers:
                raise ValueError('duplicate TOML table')
            if array:
                # Each array-of-tables element may declare its own nested tables.
                headers = {h for h in headers if h[:len(header)] != header}
            else:
                headers.add(header)
            continue
        key, sep, raw = line.partition('=')
        if not sep:
            raise ValueError('expected TOML assignment')
        path = table + toml_keys(key)
        if not path or path[0] not in TOML_METADATA:
            continue
        prefix, size, fields = TOML_METADATA[path[0]]
        if path[:len(prefix)] != prefix[:len(path)] or (
                (len(path) == size or (path[0] == 'features' and len(path) > size))
                and path[size - 1] not in fields):
            continue
        # Inline metadata tables are deliberately rejected instead of guessing their contents.
        if len(path) != size:
            raise ValueError('unsupported TOML metadata structure')
        raw = raw.strip()
        scalar = raw[1:-1] if re.fullmatch(r"'[^'\n]*'", raw) else json.loads(raw)
        if not isinstance(scalar, (str, bool)):
            raise ValueError('unsupported TOML metadata value')
        target = data
        for name in path[:-1]:
            target = target.setdefault(name, {})
            if not isinstance(target, dict):
                raise ValueError('conflicting TOML keys')
        if path[-1] in target:
            raise ValueError('duplicate TOML key')
        target[path[-1]] = scalar
    if stack or offset != len(text) + 1:
        raise ValueError('incomplete TOML metadata')
    return data


def read(path, toml=False):
    try:
        text = path.read_text(encoding='utf-8-sig')
        data = codex_toml(text) if toml else json.loads(text)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def version(folder, host):
    m = read(folder / HOST_MANIFESTS[host])
    return m.get('version') if m else None


def hook_status(folder, filename, enabled, antigravity=False):
    if not filename:
        return False, []
    config = read(folder / filename)
    if config is None:
        return False, []
    if antigravity:
        events = sorted({event for group in config.values() if isinstance(group, dict) and group.get('enabled') is not False
                         for event, hooks in group.items() if isinstance(hooks, list) and hooks})
    else:
        events = sorted(k for k, hooks in (config.get('hooks') or {}).items() if hooks)
    required = HOOK_EVENTS | {'PreInvocation' if antigravity else 'UserPromptSubmit'}
    return (enabled if required.issubset(events) else False), events


def host_result(v, folder, filename, enabled, antigravity=False):
    registered, events = hook_status(folder, filename, enabled, antigravity)
    return dict(version=v, hooks_registered=registered, hook_events=events)


def claude(home):
    registry = read(home / 'plugins/installed_plugins.json')
    rows = (registry or {}).get('plugins', {}).get(ID) or []
    settings = read(home / 'settings.json') or {}
    enabled = settings.get('enabledPlugins', {}).get(ID, True)
    if settings.get('disableAllHooks') is True:
        enabled = False
    installed = {}
    for row in rows:
        if not isinstance(row, dict) or not row.get('installPath'):
            continue
        folder = Path(row['installPath']).expanduser()
        v = version(folder, 'claude')
        if v:
            installed[v] = folder
    if len(installed) != 1:
        return dict(version=None, installed_versions=sorted(installed), hooks_registered=False if not installed else None,
                    hook_events=[], detail='Installation registry missing, stale, or contains multiple ACE versions.')
    v, folder = next(iter(installed.items()))
    return host_result(v, folder, 'hooks/hooks.json', enabled)


def codex_declarations(folder, filename):
    """Normalize the command hooks as Codex does before comparing their trust hashes."""
    events = (read(folder / filename) or {}).get('hooks') or {}
    for event, groups in events.items():
        label = re.sub(r'(?<!^)(?=[A-Z])', '_', event).lower()
        for gi, group in enumerate(groups):
            for hi, hook in enumerate(group['hooks']):
                command = hook.get('commandWindows', hook.get('command_windows')) if os.name == 'nt' else None
                normalized = {'type': 'command', 'command': command if command is not None else hook['command'],
                              'timeout': max(1, hook.get('timeout', 600)), 'async': hook.get('async', False)}
                for option in ('statusMessage', 'onFailure', 'additionalContextLimit'):
                    if hook.get(option) is not None:
                        normalized[option] = hook[option]
                identity = {'event_name': label, 'hooks': [normalized]}
                if group.get('matcher') not in (None, '', '*'):
                    identity['matcher'] = group['matcher']
                encoded = json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
                yield f'{ID}:{filename}:{label}:{gi}:{hi}', 'sha256:' + hashlib.sha256(encoded).hexdigest()


def codex_content_hash(folder):
    digest = hashlib.sha256(b'codex-plugin-bundle-v1')
    pending = [folder]
    while pending:
        entry = pending.pop()
        if entry.name in ('.venv', '__pycache__') or entry.name.endswith(('.pyc', '.egg-info')):
            continue
        rel = entry.relative_to(folder)
        name = os.fsencode(str(rel)) if rel.parts else b''
        digest.update(len(name).to_bytes(8, 'little'))
        digest.update(name)
        if entry.is_symlink() or getattr(entry, 'is_junction', lambda: False)():
            raise OSError('unsupported plugin entry')
        if entry.is_dir():
            digest.update(b'directory')
            pending.extend(sorted(entry.iterdir(), key=lambda p: os.fsencode(p.name), reverse=True))
        elif entry.is_file():
            digest.update(b'file')
            size = entry.stat().st_size
            digest.update(size.to_bytes(8, 'little'))
            with entry.open('rb') as f:
                remaining = size
                while remaining and (chunk := f.read(min(remaining, 65536))):
                    digest.update(chunk)
                    remaining -= len(chunk)
                if remaining or f.read(1):
                    raise OSError('plugin file changed during hashing')
        else:
            raise OSError('unsupported plugin entry')
    return 'sha256:' + digest.hexdigest()


def codex(home):
    config = read(home / 'config.toml', toml=True)
    cache = home / 'plugins/cache/gnho-labs/ace'
    try:
        installed = {p: v for p in cache.iterdir() if p.is_dir() and (v := version(p, 'codex'))}
    except OSError:
        installed = {}
    if not installed:
        return dict(version=None, installed_versions=[], hooks_registered=False, hook_events=[],
                    detail='No installed ACE cache version found.')
    folder = max(installed, key=lambda p: (p.name == 'local',
                 [int(x) if x.isdigit() else -1 for x in re.split(r'[.\-+]', p.name)], p.name))
    v = installed[folder]
    metadata = read(folder / HOST_MANIFESTS['codex']) or {}
    enabled = (config or {}).get('plugins', {}).get(ID, {}).get('enabled') is True
    # Codex 0.17x: hooks are a stable feature on by default (`features.hooks`); older builds needed `codex_hooks`.
    features = (config or {}).get('features', {})
    features_on = features.get('hooks', True) is not False and features.get('codex_hooks') is not False
    filename = (metadata.get('hooks') or '').removeprefix('./')
    registered, events = hook_status(folder, filename, enabled)
    trusted = (config or {}).get('hooks', {}).get('state', {})
    prefix = ID + ':' + filename + ':'
    entries = sum(key.startswith(prefix) and isinstance(value, dict) and bool(value.get('trusted_hash'))
                  for key, value in trusted.items())
    detail = 'Matches the static declarations and recorded trust; host activation was not observed.'
    if config is None:
        registered = False
        detail = 'Not active: Codex config.toml could not be read or parsed.'
    elif not features_on:
        registered = False
        detail = 'Not active: features.hooks (or codex_hooks) is disabled.'
    elif not registered:
        detail = 'Not active: the plugin is disabled or hook declarations are incomplete.'
    else:
        try:
            hashes = list(codex_declarations(folder, filename))
            bundle = None
            for key, expected in hashes:
                state = trusted.get(key) or {}
                declaration, _, combined = str(state.get('trusted_hash') or '').partition('/')
                content = state.get('trusted_content_hash') or combined
                if state.get('enabled') is False or declaration != expected:
                    registered = False
                    break
                if content:
                    bundle = bundle or codex_content_hash(folder)
                    if bundle != content:
                        registered = False
                        break
            registered = bool(registered and hashes)
        except (OSError, KeyError, TypeError, ValueError, AttributeError):
            registered = False
        if not registered:
            detail = 'Not active: one or more hook hashes are missing, stale or disabled.'
    return dict(version=v, installed_versions=sorted(set(installed.values())),
                hooks_registered=registered, hook_events=events, recorded_trust_entries=entries,
                detail=detail)


def antigravity(home):
    config = read(home / 'config.json')
    folder = home / 'plugins/ace'
    plugin = (config or {}).get('plugins', {}).get('ace') or {}
    enabled = plugin.get('disabled') is not True and plugin.get('enabled') is not False
    return host_result(version(folder, 'antigravity'), folder, 'hooks.json', enabled, antigravity=True)


def inspect(root=ROOT, home=None):
    home = home or Path.home()
    repo = {host: version(root, host) for host in HOST_MANIFESTS}
    marketplace = read(root / '.claude-plugin/marketplace.json') or {}
    repo['marketplace'] = next((p.get('version') for p in marketplace.get('plugins', [])
                                if isinstance(p, dict) and p.get('name') == 'ace'), None)
    hosts = {
        'claude': claude(Path(os.environ.get('CLAUDE_CONFIG_DIR') or home / '.claude')),
        'codex': codex(Path(os.environ.get('CODEX_HOME') or home / '.codex')),
        'antigravity': antigravity(home / '.gemini/config'),
    }
    for host, data in hosts.items():
        data['matches_repo'] = (data['version'] == repo[host]) if data['version'] and repo[host] else None
    local = home / '.claude/ace'
    profile = Path(os.environ.get('ACE_PROFILE_DIR') or local / 'profile')
    lessons = local / 'lessons'
    return {'repo': repo, 'hosts': hosts, 'profile_present': (profile / 'profile.json').is_file(),
            'lessons_present': any(lessons.glob('*.md')), 'registration_scope': 'static configuration, not runtime'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', action='store_true')
    data = inspect()
    if parser.parse_args(argv).json:
        print(json.dumps(data, indent=2))
        return
    status = {True: 'yes', False: 'no', None: 'unknown'}
    print('ACE repo: ' + ', '.join('%s=%s' % (h, v or 'unknown') for h, v in data['repo'].items()))
    for host, row in data['hosts'].items():
        installed = row['version'] or ', '.join(row.get('installed_versions', [])) or 'unknown'
        print('%s: installed %s; matches repo: %s; hooks registered: %s (%s)' % (
            host, installed, status[row['matches_repo']], status[row['hooks_registered']],
            ', '.join(row['hook_events']) or 'no declarations found'))
        if row.get('detail'):
            print('  ' + row['detail'])
    print('Profile present: %s; lessons present: %s.' % (
        status[data['profile_present']], status[data['lessons_present']]))
    print('Registration scope: ' + data['registration_scope'] + '.')


if __name__ == '__main__':
    main()
