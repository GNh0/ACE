"""Antigravity adapter for ace_stop_check.py, ace_ag_pretool.py and ace_ag_context.py. The host starts hooks with
cwd = plugin root: PostToolUse events are kept per conversation in %TEMP%/ace-hook/, and Stop (fullyIdle, normal end
"NO_TOOL_CALL") judges them once per request and writes the work-state file that SessionStart restores.
"""
import hashlib
import json
import os
import re
import tempfile

import ace_hosts
from ace_hosts import MAX_WRITES, Turn, docs_in, finish_originals, read_file, skills_in, source_path, strings

AG_WRITES = {'write_to_file', 'replace_file_content', 'multi_replace_file_content', 'write_file', 'edit_file'}
WHOLE_WRITES = {'write_to_file', 'write_file'}
TRUNCATION = re.compile(r'<truncated \d+ bytes>')


def _ag_state_path(conversation):
    folder = os.path.join(tempfile.gettempdir(), 'ace-hook')
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, 'antigravity-%s.json' % hashlib.sha256(conversation.encode('utf-8')).hexdigest()[:24])


def ag_guard_event(event):
    """Keep structured tool arguments for the database guard."""
    if not isinstance(event.get('toolCall'), dict) or not event['toolCall'].get('name'):
        raise ValueError('missing toolCall')
    tool, args = tool_call(event)
    # a child conversation's "user input" was written by an agent: never an approval
    child = is_subagent(event)
    path = event.get('transcriptPath')
    return {'tool_name': tool, 'tool_input': args, 'cwd': work_folder(event),
            '_last_user': '' if child else event.get('lastUserInput') or '',
            '_ag_turns': [] if child else conversation_turns(path) if isinstance(path, str) and path else None}


def conversation_turns(path):
    """(role, text) turns of an Antigravity transcript, oldest first; None when it cannot be read."""
    from ace_hints import tail_records
    try:
        records = tail_records(path)
    except OSError:
        return None
    turns = []
    for row in records:
        content = row.get('content') if isinstance(row.get('content'), str) else ''
        if not content.strip():
            continue
        if row.get('type') == 'USER_INPUT':
            turns.append(('user', content.strip()))
        elif row.get('type') == 'PLANNER_RESPONSE' and row.get('source') == 'MODEL':
            turns.append(('assistant', content.strip()))
    return turns


def tool_result(event):
    """The tool's output text from a PostToolUse event, or None when the event carries none."""
    call = event.get('toolCall') if isinstance(event.get('toolCall'), dict) else {}
    for src, key in ((event, 'result'), (event, 'toolResult'), (event, 'toolOutput'), (event, 'output'),
                     (event, 'response'), (call, 'result'), (call, 'output')):
        value = src.get(key)
        if value is not None and value != '':
            return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return None


def is_subagent(event):
    """A child conversation (subagent / workflow worker): approvals and the root-only report checks skip it."""
    from ace_db_guard import child_context
    return bool(child_context(event) or event.get('isSubagent') is True)


def tool_call(event):
    call = event.get('toolCall') if isinstance(event.get('toolCall'), dict) else {}
    args = call.get('args') if isinstance(call.get('args'), dict) else {}
    tool = str(call.get('name') or '')
    if tool == 'call_mcp_tool':
        server, name = args.get('ServerName'), args.get('ToolName')
        if isinstance(server, str) and isinstance(name, str) and server and name:
            return 'mcp__' + server + '__' + name, args.get('Arguments')
    return tool, args


def load(event):
    conversation = event.get('conversationId')
    if isinstance(conversation, str) and conversation:
        try:
            with open(_ag_state_path(conversation), encoding='utf-8') as f:
                state = json.load(f)
            return state if isinstance(state, dict) else {}
        except (OSError, ValueError):
            pass
    return {}


def save(event, state):
    with open(_ag_state_path(event['conversationId']), 'w', encoding='utf-8') as f:
        json.dump(state, f, ensure_ascii=False)


def current_request(event, state, start=False):
    last = event.get('lastUserInput')
    last = last if isinstance(last, str) else state.get('request', '')
    new = state.get('request') != last
    if new or (start and state.get('completed') and not event.get('continuationActive')):
        hist = state.get('hist') or {'users': [], 'files': [], 'procs': []}
        if last.strip():
            hist['users'] = (hist.get('users') or [])[-15:] + [last]
        seq = state.get('seq', 0) + 1
        return {'request': last, 'seq': seq,
                'turn': hashlib.sha256(('%d:%s' % (seq, last)).encode('utf-8')).hexdigest(),
                'writes': [], 'db': [], 'hist': hist, 'skills': state.get('skills', []),
                'docs': state.get('docs', []), 'caller_paths': state.get('caller_paths', []),
                'initial_steps': state.get('initial_steps'),
                'stop_notes': state.get('stop_notes', []),
                'subagent': bool(state.get('subagent')),  # an earlier event may carry the marker Stop lacks
                # the correction hint needs the previous request to have changed a file or run SQL with a
                # result, as on Claude Code and Codex: failed writes and calls without a result do not count
                'previous_edit': bool(any(w.get('ok') is not False for w in state.get('writes') or [])
                                      or state.get('shell_edit')
                                      or any(r.get('ok') is True for r in state.get('db_runs') or []))}
    return state


def write_path(event, args):
    target = args.get('TargetFile') or args.get('Path')
    return source_path(target, work_folder(event)) if isinstance(target, str) and target else None


def remember_whole_write(event):
    """Capture the whole original before editing; PostToolUse only confirms success."""
    tool, args = tool_call(event)
    if tool not in AG_WRITES or not event.get('conversationId'):
        return
    target = write_path(event, args)
    call_id = event['toolCall'].get('id')
    if not isinstance(call_id, str) or not target or not target.lower().endswith(('.cs', '.sql')):
        return
    state = current_request(event, load(event))
    key = os.path.normcase(os.path.abspath(target))
    if any(os.path.normcase(os.path.abspath(w['path'])) == key and (w['added'] or w['original'] is not None)
           for w in state.get('writes', [])):
        return
    pending = state.setdefault('pending', {})
    if len(pending) < MAX_WRITES:
        try:
            os.stat(target)
        except FileNotFoundError:
            pending[call_id] = {'path': target, 'added': True}
        except OSError:
            return
        else:
            pending[call_id] = {'path': target, 'original': read_file(target)}
        save(event, state)


def final_text(event):
    from ace_hints import tail_records
    path = event.get('transcriptPath')
    if not isinstance(path, str) or not path:
        return ''
    try:
        records = tail_records(path)
    except OSError:
        return ''
    for row in reversed(records):
        if row.get('type') == 'USER_INPUT':
            break
        if (row.get('type') == 'PLANNER_RESPONSE' and row.get('source') == 'MODEL'
                and row.get('status') == 'DONE' and not row.get('tool_calls')):
            content = row.get('content')
            content = content if isinstance(content, str) else ''
            if row.get('truncated_fields'):
                return full_content(path, row, content) or content
            if content.strip():
                return content
    return ''


def answer_texts(event):
    """Every completed model text of the current request (the work contract may precede the first edit)."""
    from ace_hints import tail_records
    path = event.get('transcriptPath')
    if not isinstance(path, str) or not path:
        return []
    try:
        records = tail_records(path)
    except OSError:
        return []
    out = []
    for row in reversed(records):
        if row.get('type') == 'USER_INPUT':
            break
        if row.get('type') == 'PLANNER_RESPONSE' and row.get('source') == 'MODEL' \
                and isinstance(row.get('content'), str) and row['content'].strip():
            out.append(row['content'])
    return out[::-1]


def full_content(path, row, abbreviated):
    """Match the same completed model step; never substitute a different final reply."""
    identity = {k: row[k] for k in ('step_index', 'step_idx', 'stepIdx', 'step_id', 'stepId', 'id', 'index')
                if row.get(k) is not None}
    fragments = TRUNCATION.split(abbreviated)
    match = None
    try:
        with open(os.path.join(os.path.dirname(path), 'transcript_full.jsonl'), encoding='utf-8-sig') as f:
            for line in f:
                try:
                    candidate = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(candidate, dict):
                    continue
                if candidate.get('type') == 'USER_INPUT':
                    match = None
                if (any(candidate.get(k) != row[k] for k in ('type', 'source', 'status'))
                        or candidate.get('tool_calls') or not isinstance(candidate.get('content'), str)):
                    continue
                if any(candidate.get(k) != v for k, v in identity.items()):
                    continue
                content = candidate['content']
                if not identity and len(fragments) > 1:
                    prefix, suffix = fragments[0].rstrip(), fragments[-1].lstrip()
                    if not content.startswith(prefix) or not content.endswith(suffix):
                        continue
                elif not identity:
                    continue
                match = content if match is None else ''  # no unique match in this request
    except (OSError, UnicodeError):
        return None
    return match


def ag_answer(reason):
    """PreToolUse output: deny with the reason, else "ask" = the host's normal permission flow. An empty object is a
    deny in Antigravity, and "allow" would skip the user's approval."""
    return json.dumps({'decision': 'deny', 'reason': reason}) if reason else json.dumps({'decision': 'ask'})


def antigravity(name, event, analyze, report_notes=lambda turn: []):
    """One Antigravity hook event (cwd = plugin root). PostToolUse records; Stop judges once per user request."""
    conversation = event.get('conversationId')
    if not isinstance(conversation, str) or not conversation:
        return {}
    state = current_request(event, load(event))
    if 'writes' not in state:
        return {}
    skills = set(state.get('skills', []))
    docs = set(state.get('docs', []))
    hist = state['hist']
    out = {}
    tool, args = tool_call(event)
    text = '\n'.join(strings(args))
    if name == 'PostToolUse':
        import ace_hints
        from ace_db_guard import sql_calls
        before = state.get('pending', {}).pop(event['toolCall'].get('id'), {}) if tool in AG_WRITES else {}
        hint = ace_hints.tool_hint({'tool_name': tool, 'error': event.get('error')})
        if hint:
            state['tool_hint'] = hint
        if event.get('error'):
            save(event, state)
            return {}
        if is_subagent(event):
            state['subagent'] = True
        result = tool_result(event)
        ok = ace_hosts.result_ok(result)  # no result field = nothing seen: never evidence
        if ok is True and tool in ace_hosts.SHELL_TOOLS and ace_hosts.SHELL_CHANGE.search(text):
            state['shell_acted'] = True
        if ok is True and (ace_hosts.DELEGATE_TOOL.search(tool) or (
                tool in ace_hosts.SHELL_TOOLS and ace_hosts.DELEGATE_SHELL.search(text))):
            state['delegated'] = True  # a subagent, or a shell command that runs a dispatch piece
        docs_prior = sorted(docs)
        skills |= skills_in(text, work_folder(event))
        docs |= docs_in(text, work_folder(event))
        target = write_path(event, args) if tool in AG_WRITES | {'read_file', 'view_file'} else None
        source_write = (tool in AG_WRITES and isinstance(target, str) and target.lower().endswith(('.sql', '.cs'))) or (
            tool == 'run_command' and ace_hosts.SHELL_WRITE.search(args.get('CommandLine') or ''))
        if source_write and 'docs_before_write' not in state:  # the first .sql/.cs write of this request
            state['docs_before_write'] = docs_prior
        if tool in ('read_file', 'view_file') and isinstance(target, str) and target.lower().endswith('.cs'):
            state['caller_paths'] = list(dict.fromkeys(state.get('caller_paths', []) + [target]))[-32:]
        if tool in AG_WRITES and isinstance(target, str) and len(state['writes']) < MAX_WRITES:
            whole = tool in WHOLE_WRITES
            if tool == 'edit_file':
                chunks, keys = [args], ('Target', 'Replacement')
            else:
                chunks = [args] if tool == 'replace_file_content' else args.get('ReplacementChunks') or []
                keys = ('TargetContent', 'ReplacementContent')
            hunks = [] if whole else [tuple(str(c.get(k, '')).replace('\r\n', '\n').split('\n') for k in keys)
                                      for c in chunks if isinstance(c, dict)]
            if whole:
                body = args.get('CodeContent') if tool == 'write_to_file' else args.get('Content')
            else:
                body = '\n'.join('\n'.join(h[1]) for h in hunks)
            if before.get('path') != target:
                before = {}
            state['writes'].append({'path': target, 'body': str(body or ''), 'hunks': hunks,
                                    'original': before.get('original'), 'added': before.get('added', False),
                                    'whole': whole, 'ok': ace_hosts.write_ok(result)})
            hist['files'] = [f for f in hist.get('files') or [] if f != target][-40:] + [target]
        elif tool == 'run_command' and not args.get('IsDaemon') and ace_hints.SHELL_EDIT.search(
                args.get('CommandLine') or ''):
            state['shell_edit'] = True
        for query, _, _ in sql_calls({'tool_name': tool, 'tool_input': args, 'cwd': work_folder(event)}):
            if not isinstance(query, str):
                continue
            state['db'].append(query[:20000])
            state.setdefault('db_runs', []).append({'query': query[:20000], 'ok': ok})
            import ace_apply_gate
            for p in sorted(ace_apply_gate.targets(query)):
                hist['procs'] = [x for x in hist.get('procs') or [] if x != p][-20:] + [p]
    elif name == 'Stop':
        save_work_state(event, hist)
        # Only Stop with an idle, completed turn is allowed to validate or advance history.
        normal = event.get('terminationReason') in (None, '', 'NO_TOOL_CALL', 'model_stop')
        if event.get('fullyIdle') is True and normal and not event.get('continuationActive') and not state.get('blocked'):
            turn = Turn()
            turn.host, turn.skills, turn.docs = 'antigravity', skills, docs
            if 'docs_before_write' in state:
                turn.docs_before_write = set(state['docs_before_write'])
            turn.request = state['request']
            turn.shell_writes = bool(state.get('shell_edit'))
            turn.caller_paths = state.get('caller_paths', [])
            for w in state['writes']:
                turn.add_write(w['path'], w['body'], original=w.get('original'), added=w['added'],
                               hunks=[tuple(h) for h in w['hunks']], whole=w.get('whole', not w['hunks']),
                               ok=w.get('ok'))
            turn.db = list(state['db'])
            # an older state without results saw no output: not evidence
            turn.db_runs = list(state.get('db_runs') or [{'query': q, 'ok': None} for q in turn.db])
            turn.finals = [final_text(event)]
            turn.answers = answer_texts(event)
            turn.subagent = is_subagent(event) or bool(state.get('subagent'))
            turn.shell_acted, turn.delegated = bool(state.get('shell_acted')), bool(state.get('delegated'))
            finish_originals(turn)
            reasons = analyze(turn)
            notes = report_notes(turn)
            if reasons:
                state['blocked'] = True
                import ace_stop_check
                out = {'decision': 'continue',
                       'reason': '[ACE] ' + '\n\n'.join(reasons + notes) + ace_stop_check.AFTER_BLOCK}
            elif notes:
                # Stop only supports instructions that continue the turn, not informational notes.
                state['stop_notes'] = notes
        if event.get('fullyIdle') is True and not out:
            state['completed'] = True
    state['skills'] = sorted(skills)
    state['docs'] = sorted(docs)
    save(event, state)
    return out


def work_folder(event):
    paths = event.get('workspacePaths') if isinstance(event.get('workspacePaths'), list) else []
    return str(paths[0] if paths else event.get('cwd') or '')


def save_work_state(event, hist):
    """Same file as ace_state.py PreCompact (~/.claude/ace/state/<folder key>.md). Antigravity has no compaction
    event, so it is written at every Stop from what PostToolUse saw (user requests, files, SPs)."""
    import ace_state
    folder = work_folder(event)
    if not folder:
        return
    text = ace_state.render(folder, (hist.get('users') or [])[-8:], hist.get('files') or [], hist.get('procs') or [],
                            host='Antigravity')
    os.makedirs(ace_state.STATE_DIR, exist_ok=True)
    with open(os.path.join(ace_state.STATE_DIR, ace_state.key_of(folder) + '.md'), 'w', encoding='utf-8') as f:
        f.write(text)
