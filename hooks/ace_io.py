"""Shared hook IO, event-local evidence and temporary markers."""
import os
import sys

sys.dont_write_bytecode = True


SKILLS = ('work', 'sql', 'csharp', 'pb', 'erp')
DB_HELP = ' See dbhub/references/details.md.'
BAD_EVENT = '[ACE] Invalid tool event.' + DB_HELP
AFTER_BLOCK = '\n\nRepeat the full answer and report (work/references/report.md).'


def disabled():
    return os.environ.get('ACE_HOOK', '').strip().lower() == 'off'


def exit_if_off(module, reply=''):
    if module == '__main__' and disabled():
        if reply == 'gate':
            decision(None, host(sys.argv) == 'antigravity')
        else:
            sys.stdout.write(reply)
        sys.exit(0)


def cached(fn):
    def get(data):
        if not isinstance(data, Event):
            return fn(data)
        if not hasattr(data, fn.__name__):
            setattr(data, fn.__name__, fn(data))
        return getattr(data, fn.__name__)
    return get


class Event(dict):
    """Caches belong to one invocation, not to untrusted JSON keys."""
    records = None
    offset = 0
    turn_pos = None
    denied = False


def work_folder(event):
    paths = event.get('workspacePaths') if isinstance(event.get('workspacePaths'), list) else []
    return str(paths[0] if paths else event.get('cwd') or '')


def host(argv, default='auto'):
    return argv[argv.index('--host') + 1] if '--host' in argv[:-1] else default


def event(strict=False, empty=False, pretool=False):
    import json
    payload = sys.stdin.buffer.read()
    try:
        raw = payload.decode('utf-8-sig', 'strict' if strict else 'replace')
    except UnicodeDecodeError:
        if pretool and json.loads(payload.decode('utf-8-sig', 'replace')).get('tool_name') in (
                'Edit', 'Write', 'MultiEdit', 'NotebookEdit'):
            return None
        raise
    data = json.loads(raw if strict and not empty else raw or '{}')
    if not isinstance(data, dict):
        raise ValueError('expected a hook event')
    return Event(data)


def context(name, text):
    import json
    out = {'hookSpecificOutput': {'hookEventName': name, 'additionalContext': text}}
    sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode('utf-8'))


def decision(reason, ag=False):
    if ag:
        import json
        print(json.dumps({'decision': 'deny', 'reason': reason} if reason else {'decision': 'ask'}), end='')
    elif reason:
        sys.stderr.buffer.write(reason.encode('utf-8'))
        sys.stderr.buffer.flush()
        return 2
    return 0


def marker(folder, *parts):
    import hashlib
    key = '|'.join(map(str, parts)).encode('utf-8')
    return os.path.join(folder, hashlib.sha1(key).hexdigest()[:16])


def touch(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, 'w').close()


def prune(folder, days):
    import time
    limit = time.time() - days * 86400
    try:
        for name in os.listdir(folder):
            path = os.path.join(folder, name)
            if os.path.getmtime(path) < limit:
                os.remove(path)
    except OSError:
        pass


def records(lines, strict=False, cache=None, offset=0):
    import json
    rows = []
    for line in lines:
        start = offset
        offset += len(line)
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            if strict:
                raise
            continue
        if isinstance(row, dict):
            rows.append(row)
            if cache is not None and row.get('type') in ('user', 'response_item'):
                import ace_hosts
                if ace_hosts.user_message(row).strip():
                    cache.turn_pos = start  # stable even when the 3 MiB window slides
        elif strict:
            raise ValueError('expected a transcript record')
    return rows


def transcript(data, path):
    import ace_hosts
    if not isinstance(data, Event):
        return ace_hosts.read_jsonl(path)
    if data.denied:
        # A single large JSON decode or regex can hold the GIL past the advisory deadline.
        from ace_hints import TAIL_BYTES
        if (data.offset if data.records is not None else os.path.getsize(path)) > TAIL_BYTES:
            raise ValueError('advisory read budget exceeded')
    if data.records is None:
        if path.endswith('.zst'):
            data.records = ace_hosts.read_jsonl(path)
        else:
            with open(path, 'rb') as f:
                data.records = records(f, cache=data)
    elif data.offset:
        # A long protected session: only the prefix preceding the strict approval tail is still missing.
        def prefix():
            remaining = data.offset
            with open(path, 'rb') as f:
                while remaining:
                    line = f.readline(remaining)
                    if not line:
                        break
                    remaining -= len(line)
                    yield line

        data.records = records(prefix(), cache=data if data.turn_pos is None else None) + data.records
        data.offset = 0
    return data.records


def guard(data):
    try:
        import ace_hosts
        name = data.get('tool_name')
        if name and not ace_hosts.may_query(str(name)):
            data.sql_calls = []
            return None
        import ace_db_guard
        return ace_db_guard.decide(data)
    except Exception:
        return BAD_EVENT


def gate_main(argv, decide, ag_decide, ag_json=False):
    name = host(argv)
    try:
        data = event()
        reason = ag_decide(data) if name == 'antigravity' else decide(data, name)
    except Exception:
        reason = None  # advisory gates, never the DB guard
    return decision(reason, ag_json and name == 'antigravity')


def marker_dir(folder, default):
    if folder:
        return folder
    import tempfile
    return os.path.join(tempfile.gettempdir(), default)
