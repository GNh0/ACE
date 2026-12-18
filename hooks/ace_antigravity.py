"""Antigravity tracks evidence per conversation in %TEMP%/ace-hook/; only idle Stop judges."""
import hashlib
import json
import os
import re

import ace_io
from ace_io import work_folder
import ace_hosts
from ace_hosts import MAX_WRITES, Turn, docs_in, finish_originals, read_file, skills_in, source_path, strings

AG_WRITES = {'write_to_file', 'replace_file_content', 'multi_replace_file_content', 'write_file', 'edit_file'}
WHOLE_WRITES = {'write_to_file', 'write_file'}
TRUNCATION = re.compile(r'<truncated \d+ bytes>')


def _ag_state_path(conversation):
    folder = ace_io.marker_dir(None, 'ace-hook')
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, 'antigravity-%s.json' % hashlib.sha256(conversation.encode('utf-8')).hexdigest()[:24])


def ag_guard_event(event):
    if not isinstance(event.get('toolCall'), dict) or not event['toolCall'].get('name'):
        raise ValueError('missing toolCall')
    tool, args = tool_call(event)
    # a child conversation's "user input" was written by an agent: never an approval
    child = ace_hosts.child_context(event)
    path = event.get('transcriptPath')
    data = ace_io.Event(tool_name=tool, tool_input=args, cwd=work_folder(event),
                        _last_user='' if child else event.get('lastUserInput') or '', isSubagent=child)
    data.ag_path = path if isinstance(path, str) else None
    return data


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
    call = event.get('toolCall') if isinstance(event.get('toolCall'), dict) else {}
    for src, key in ((event, 'result'), (event, 'toolResult'), (event, 'toolOutput'), (event, 'output'),
                     (event, 'response'), (call, 'result'), (call, 'output')):
        value = src.get(key)
        if value is not None and value != '':
            return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return None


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
    if isinstance(event, ace_io.Event) and hasattr(event, 'state'):
        return event.state
    conversation = event.get('conversationId')
    if isinstance(conversation, str) and conversation:
        try:
            with open(_ag_state_path(conversation), encoding='utf-8') as f:
                state = json.load(f)
            if isinstance(state, dict):
                if isinstance(event, ace_io.Event):
                    event.state = state
                return state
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
        hist = (state.get('hist') or {'users': [], 'files': [], 'procs': []}).copy()
        if last.strip():
            hist['users'] = (hist.get('users') or [])[-15:] + [last]
        seq = state.get('seq', 0) + 1
        carried = {k: state.get(k, []) for k in ('skills', 'docs', 'caller_paths', 'stop_notes')}
        return {**carried, 'request': last, 'seq': seq,
                'turn': hashlib.sha256(('%d:%s' % (seq, last)).encode('utf-8')).hexdigest(),
                'writes': [], 'db': [], 'hist': hist, 'initial_steps': state.get('initial_steps'),
                'subagent': bool(state.get('subagent')),  # an earlier event may carry the marker Stop lacks
                # File writes may lack output; SQL evidence requires an observed success.
                'previous_edit': bool(any(w.get('ok') is not False for w in state.get('writes') or [])
                                      or state.get('shell_edit')
                                      or any(r.get('ok') is True for r in state.get('db_runs') or []))}
    return state


def write_path(event, args):
    target = args.get('TargetFile') or args.get('Path')
    return source_path(target, work_folder(event)) if isinstance(target, str) and target else None


def remember_whole_write(event, data=None):
    """Capture the whole original before editing; PostToolUse only confirms success."""
    tool, args = (data['tool_name'], data['tool_input']) if data else tool_call(event)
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
    return replies(event)[0]


def replies(event):
    """The final reply excludes tool steps; earlier steps can contain the contract."""
    from ace_hints import tail_records
    path = event.get('transcriptPath')
    if not isinstance(path, str) or not path:
        return '', []
    try:
        records = tail_records(path)
    except OSError:
        return '', []
    final, answers = None, []
    for row in reversed(records):
        if row.get('type') == 'USER_INPUT':
            break
        if row.get('type') != 'PLANNER_RESPONSE' or row.get('source') != 'MODEL':
            continue
        text = row.get('content')
        text = text if isinstance(text, str) else ''
        if text.strip():
            answers.append(text)
        if final is None and row.get('status') == 'DONE' and not row.get('tool_calls'):
            if row.get('truncated_fields'):
                final = full_content(path, row, text) or text
            elif text.strip():
                final = text
    return final or '', answers[::-1]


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


def antigravity(name, event, analyze, report_notes=lambda turn: []):
    conversation = event.get('conversationId')
    if not isinstance(conversation, str) or not conversation:
        return {}
    previous = load(event)
    state = current_request(event, previous)
    if 'writes' not in state:
        return {}
    # Compare with the prior state before rewriting. Only these collections mutate in place.
    if name == 'PostToolUse' and state is previous:
        state = state.copy()
        for key in ('hist', 'pending', 'writes', 'db', 'db_runs'):
            if key in state:
                state[key] = state[key].copy()
    skills = set(state.get('skills', []))
    docs = set(state.get('docs', []))
    hist = state['hist']
    out = {}
    if name == 'PostToolUse':
        import ace_hints
        tool, args = tool_call(event)
        text = '\n'.join(strings(args))
        before = state.get('pending', {}).pop(event['toolCall'].get('id'), {}) if tool in AG_WRITES else {}
        hint = ace_hints.tool_hint({'tool_name': tool, 'error': event.get('error')})
        if hint:
            state['tool_hint'] = hint
        if event.get('error'):
            if state != previous:
                save(event, state)
            return {}
        if ace_hosts.child_context(event):
            state['subagent'] = True
        result = tool_result(event)
        ok = ace_hosts.result_ok(result)  # no result field = nothing seen: never evidence
        evidence = Turn()
        evidence.add_tool(tool, text, ok, ag=True)
        for key in ('shell_acted', 'delegated'):
            if getattr(evidence, key):
                state[key] = True
        docs_prior = sorted(docs)
        roots = {}
        skills |= skills_in(text, work_folder(event), roots)
        docs |= docs_in(text, work_folder(event), roots)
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
        elif tool == 'run_command' and not args.get('IsDaemon') and ace_hosts.SHELL_EDIT.search(
                args.get('CommandLine') or ''):
            state['shell_edit'] = True
        calls = ()
        if ace_hosts.may_query(tool):
            from ace_db_guard import sql_calls
            calls = sql_calls({'tool_name': tool, 'tool_input': args, 'cwd': work_folder(event)})
        for query, _, _ in calls:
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
            final, turn.answers = replies(event)
            turn.finals = [final]
            turn.subagent = ace_hosts.child_context(event) or bool(state.get('subagent'))
            turn.shell_acted, turn.delegated = bool(state.get('shell_acted')), bool(state.get('delegated'))
            finish_originals(turn)
            reasons = analyze(turn)
            notes = report_notes(turn)
            if reasons:
                state['blocked'] = True
                out = {'decision': 'continue',
                       'reason': '[ACE] ' + '\n\n'.join(reasons + notes) + ace_io.AFTER_BLOCK}
            elif notes:
                # Stop only supports instructions that continue the turn, not informational notes.
                state['stop_notes'] = notes
        if event.get('fullyIdle') is True and not out:
            state['completed'] = True
    state['skills'] = sorted(skills)
    state['docs'] = sorted(docs)
    if name != 'PostToolUse' or state != previous:
        save(event, state)
    return out


def save_work_state(event, hist):
    """AG has no PreCompact, so save the history at Stop."""
    folder = work_folder(event)
    if not folder:
        return
    import ace_state
    text = ace_state.render(folder, (hist.get('users') or [])[-8:], hist.get('files') or [], hist.get('procs') or [],
                            host='Antigravity')
    os.makedirs(ace_state.STATE_DIR, exist_ok=True)
    with open(os.path.join(ace_state.STATE_DIR, ace_state.key_of(folder) + '.md'), 'w', encoding='utf-8') as f:
        f.write(text)
