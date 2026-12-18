"""Orca response validation and launch records, shared by launch and collect."""
import json
import os
import subprocess

from dispatch_io import dump, load

WIN_CMDLINE_LIMIT = 32766
CMD_BAT_LIMIT = 8191


def orca_exe():
    env_cmd = os.environ.get('ORCA_CLI_COMMAND')
    if env_cmd:
        return env_cmd
    if os.name == 'nt':
        import shutil
        exe = shutil.which('orca.exe')
        if exe:
            return exe
    return 'orca'


def _object(data, key, default=None):
    value = data.get(key)
    return value if isinstance(value, dict) else (default or {})


def check_orca_launch(data):
    """Verify `orca agent launch --json` opened a structured chat and delivered the prompt.
    Returns (ok, session_handle, error_message)."""
    if not isinstance(data, dict):
        return False, None, 'orca agent launch returned non-object JSON'
    if data.get('ok') is False:
        return False, None, 'orca agent launch failed: %s' % (data.get('error') or data.get('message') or 'ok=false')
    res = _object(data, 'result', data)
    launch = _object(res, 'launch', res)
    outcome = _object(launch, 'outcome')
    kind = outcome.get('kind')
    handle = outcome.get('handle') or launch.get('orcaSessionId') or res.get('orcaSessionId')
    receipt = _object(launch, 'receipt')
    detail = receipt.get('detail') or ''
    if kind != 'structured':
        return False, handle, 'expected outcome.kind="structured" (chat), got %r%s' % (
            kind, (' (%s)' % detail) if detail else '')
    p_out = _object(launch, 'prompt').get('outcome')
    if p_out not in ('journaled', 'delivered'):
        return False, handle, 'prompt was not delivered to chat (prompt.outcome=%r)' % (p_out,)
    if not handle:
        return False, None, 'missing session handle in launch response'
    return True, str(handle), ''


def normalize_sid(sid):
    """Normalize an Orca session id: `orca_session_id:<id>` and the chat handle
    `structured-agent-session-<id>` (what `orca agent launch` returns) both name `<id>`,
    which is what `orca agent read` reports as orcaSessionId."""
    s = str(sid or '').strip()
    if s.startswith('orca_session_id:'):
        s = s[len('orca_session_id:'):].strip()
    if s.startswith('structured-agent-session-'):
        s = s[len('structured-agent-session-'):]
    return s


def _extract_orca_session_id(data):
    """Extract the session id from an `orca agent read/list --json` payload (never top-level RPC `id`)."""
    if not isinstance(data, dict):
        return None
    res = _object(data, 'result', data)
    for obj in (res, data):
        if not isinstance(obj, dict):
            continue
        for k in ('orcaSessionId', 'sessionId', 'session_id', 'handle'):
            v = obj.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
    return None


def launch_record(pdir, pend):
    """Load and cross-check the launch record written by `orca-launch` (`launch.json` / `pending.json`).
    Returns (record_dict_or_none, error_message_or_empty)."""
    launch_path = os.path.join(pdir, 'launch.json')
    file_rec = None
    if os.path.isfile(launch_path):
        try:
            raw = load(launch_path)
            if not isinstance(raw, dict):
                return None, 'launch.json is not a JSON object'
            file_rec = raw
        except (OSError, ValueError) as e:
            return None, 'cannot read launch.json (%s)' % e
    pend_rec = pend.get('launch') if isinstance(pend.get('launch'), dict) else None
    if file_rec is not None and pend_rec is not None:
        if bool(file_rec.get('ok')) != bool(pend_rec.get('ok')):
            return None, 'launch.json and pending.json disagree on launch ok status'
        fsid = normalize_sid(file_rec.get('session_id'))
        psid = normalize_sid(pend_rec.get('session_id'))
        if fsid and psid and fsid != psid:
            return None, 'launch.json (%s) and pending.json (%s) disagree on session_id' % (
                file_rec.get('session_id'), pend_rec.get('session_id'))
    return (file_rec if file_rec is not None else pend_rec), ''


def check_orca_cmdline_limit(argv, is_windows=None):
    """Verify `orca agent launch` argv fits within the Windows CreateProcess / cmd.exe command-line limit.
    `orca agent launch` only accepts `--prompt <text>` (no file/stdin flag), so oversized prompts must be
    refused cleanly instead of crashing with WinError 206. Returns an error message or None."""
    win = (os.name == 'nt') if is_windows is None else bool(is_windows)
    if not win or not argv:
        return None
    limit = CMD_BAT_LIMIT if os.path.splitext(str(argv[0]))[1].lower() in ('.cmd', '.bat') else WIN_CMDLINE_LIMIT
    cmdline_len = len(subprocess.list2cmdline(argv))
    if cmdline_len > limit:
        return (
            'orca agent launch command line is %d chars, exceeding the Windows limit (%d chars); '
            'orca agent launch only accepts --prompt <text> (no file/stdin option), so shorten the brief '
            'or put long details in a file and point the prompt to it' % (cmdline_len, limit)
        )
    return None


def check_orca_done(data, expected_session_id=None):
    """Verify an Orca agent session reached state='done' with a non-empty final assistant answer, and when
    `expected_session_id` is given, that the session JSON belongs to that exact session.
    Returns (ok, final_text, error_message)."""
    if not isinstance(data, dict):
        return False, '', 'invalid Orca session JSON'
    if data.get('ok') is False:
        return False, '', 'Orca read failed: %s' % (data.get('error') or 'ok=false')
    res = _object(data, 'result', data)
    state = res.get('state') if isinstance(res, dict) else None
    if not state:
        state = data.get('state')
    if state != 'done':
        return False, '', 'Orca session has not reached done (state=%r; missing means unknown, never done)' % (state,)
    if expected_session_id:
        actual_sid = _extract_orca_session_id(data)
        if not actual_sid:
            return False, '', 'Orca session JSON is missing session id (expected %r)' % (expected_session_id,)
        if normalize_sid(actual_sid) != normalize_sid(expected_session_id):
            return False, '', 'Orca session id mismatch: session JSON has %r, expected %r' % (
                actual_sid, expected_session_id)
    final = ''
    for key in ('lastAssistantMessage', 'final', 'reply'):
        v = res.get(key)
        if isinstance(v, str) and v.strip():
            final = v
            break
    if not final:
        entries = res.get('entries') or res.get('messages') or []
        if isinstance(entries, list):
            for item in reversed(entries):
                if not isinstance(item, dict):
                    continue
                role = str(item.get('role') or item.get('sender') or item.get('kind') or '').lower()
                if role in ('assistant', 'agent', 'model', 'reply'):
                    txt = item.get('text') or item.get('content') or item.get('body') or ''
                    if isinstance(txt, str) and txt.strip():
                        final = txt
                        break
    if not final.strip():
        return False, '', 'Orca session reached done but has no non-empty final answer'
    return True, final, ''


def save_launch(pdir, pend, ok, handle, error, returncode, stdout, stderr):
    record = {'ok': ok, 'session_id': handle, 'error': error}
    dump(os.path.join(pdir, 'launch.json'), dict(record, returncode=returncode, stdout=stdout, stderr=stderr))
    pend['launch'] = record
    dump(os.path.join(pdir, 'pending.json'), pend)


def read_session(args, sid):
    path = getattr(args, 'session_json', None)
    if path:
        try:
            return load(path, errors='replace'), ''
        except (OSError, ValueError) as e:
            return None, 'cannot read session JSON %s (%s)' % (path, e)
    if not getattr(args, 'verify_orca', False):
        return None, 'missing done-state verification; pass --session-json <read.json> or --verify-orca'
    try:
        proc = subprocess.run([orca_exe(), 'agent', 'read', sid, '--json'], capture_output=True, text=True,
                              encoding='utf-8', errors='replace')
    except OSError as e:
        return None, 'failed to run orca agent read (%s)' % e
    if proc.returncode != 0:
        return None, 'orca agent read failed (exit %d): %s' % (
            proc.returncode, (proc.stderr or proc.stdout or '').strip()[-300:])
    try:
        return json.loads((proc.stdout or '').lstrip('\ufeff').strip()), ''
    except ValueError:
        return None, 'orca agent read did not return valid JSON'
