"""Read-only ACE installation and hook-registration inventory. Starts no host or model."""
import argparse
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


def read(path, toml=False):
    try:
        text = path.read_text(encoding='utf-8-sig')
        data = tomllib.loads(text) if toml and tomllib else (None if toml else json.loads(text))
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
    registered, events = hook_status(folder, 'hooks/hooks.json', enabled)
    return dict(version=v, hooks_registered=registered, hook_events=events)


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
    enabled = (config or {}).get('plugins', {}).get(ID, {}).get('enabled')
    if (config or {}).get('features', {}).get('codex_hooks') is False:
        enabled = False
    filename = metadata.get('hooks')
    registered, events = hook_status(folder, filename, enabled)
    trusted = (config or {}).get('hooks', {}).get('state', {})
    prefix = ID + ':' + (filename or '').removeprefix('./') + ':'
    entries = sum(key.startswith(prefix) and isinstance(value, dict) and bool(value.get('trusted_hash'))
                  for key, value in trusted.items())
    return dict(version=v, installed_versions=sorted(set(installed.values())),
                hooks_registered=registered, hook_events=events, recorded_trust_entries=entries,
                detail='Recorded trust entries do not prove the current content is trusted or loaded.')


def antigravity(home):
    config = read(home / 'config.json')
    folder = home / 'plugins/ace'
    plugin = (config or {}).get('plugins', {}).get('ace') or {}
    enabled = plugin.get('disabled') is not True and plugin.get('enabled') is not False
    registered, events = hook_status(folder, 'hooks.json', enabled, antigravity=True)
    return dict(version=version(folder, 'antigravity'), hooks_registered=registered, hook_events=events)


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
