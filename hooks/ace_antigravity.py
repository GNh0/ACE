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
SHELL_TOOLS = {'run_command', 'shell', 'terminal', 'exec_command'}
DELEGATE_TOOLS = re.compile(r'^(?:invoke_subagent|run_workflow)$|subagent', re.I)


def _ag_state_path(conversation):
    folder = os.path.join(tempfile.gettempdir(), 'ace-hook')
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, 'antigravity-%s.json' % hashlib.sha256(conversation.encode('utf-8')).hexdigest()[:24])


def ag_guard_event(event):
    """Keep structured tool arguments for the database guard."""
    if not isinstance(event.get('toolCall'), dict) or not event['toolCall'].get('name'):
        raise ValueError('missing toolCall')
    tool, args = tool_call(event)
    return {'tool_name': tool, 'tool_input': args, 'cwd': work_folder(event),
            '_last_user': event.get('lastUserInput') or ''}


def tool_call(event):
    call = event.get('toolCall') if isinstance(event.get('toolCall'), dict) else {}
    args = call.get('args') if isinstance(call.get('args'), dict) else {}
    tool = str(call.get('name') or '')
    if tool == 'call_mcp_tool':
        server, name = args.get('ServerName'), args.get('ToolName')
        if isinstance(server, str) and isinstance(name, str) and server and name:
            return 'mcp__' + server + '__' + name, args.get('Arguments')
    return tool, args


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
    """A child conversation (subagent / workflow worker): the root-only report checks skip it."""
    from ace_db_guard import child_context
    return bool(child_context(event) or event.get('isSubagent') is True)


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
                # a child conversation stays a child: an earlier event may carry the marker the Stop event lacks
                'subagent': bool(state.get('subagent')),
                # a weak correction needs the previous request to have edited a file or run SQL
                'previous_edit': bool(state.get('writes') or state.get('shell_edit') or state.get('db'))}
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
        state['tools'] = (state.get('tools') or [])[-199:] + [tool]
        if is_subagent(event):
            state['subagent'] = True
        result = tool_result(event)
        # No result field = nothing seen: never evidence (Claude Code and Codex record None the same way).
        ok = ace_hosts.result_ok(result)
        skills |= skills_in(text, work_folder(event))
        docs |= docs_in(text, work_folder(event))
        target = write_path(event, args) if tool in AG_WRITES | {'read_file', 'view_file'} else None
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
        # Only what the Stop check reads is kept on disk: a shell command line (does it write?) and a delegation's
        # answer (finished or only started?). Other tools' input and output never reach the state file.
        state['tool_runs'] = (state.get('tool_runs') or [])[-199:] + [
            {'name': tool, 'input': text[:ace_hosts.OUTPUT_KEEP] if tool in SHELL_TOOLS else '', 'ok': ok,
             'output': result[:ace_hosts.OUTPUT_KEEP] if result is not None and DELEGATE_TOOLS.search(tool) else None}]
        empty = ace_hosts.empty_result(result)
        for call in sql_calls({'tool_name': tool, 'tool_input': args, 'cwd': work_folder(event)}):
            query = call[0]
            if not isinstance(query, str):
                continue
            state['db'].append(query[:20000])
            # db_results: the Stop evidence (ok None without a result). db_runs: only what ace_apply_gate reads as
            # "this call came back without an error" (PostToolUse fires only for calls without one; Antigravity often
            # sends no result field, so None here would deny every guarded apply). Never read as evidence.
            state.setdefault('db_results', []).append({'query': query[:20000], 'ok': ok,
                                                       'db': ace_hosts.db_key(call[1]), 'empty': empty})
            state.setdefault('db_runs', []).append({'query': query[:20000], 'ok': ok is not False})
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
            turn.request = state['request']
            turn.shell_writes = bool(state.get('shell_edit'))
            turn.caller_paths = state.get('caller_paths', [])
            for w in state['writes']:
                turn.add_write(w['path'], w['body'], original=w.get('original'), added=w['added'],
                               hunks=[tuple(h) for h in w['hunks']], whole=w.get('whole', not w['hunks']),
                               ok=w.get('ok'))
            turn.db = list(state['db'])
            runs = state.get('db_results')
            # an older state without results saw no output: not evidence
            turn.db_runs = list(runs) if isinstance(runs, list) else [{'query': q, 'ok': None} for q in turn.db]
            turn.finals = [final_text(event)]
            turn.answers = answer_texts(event)
            turn.tools = list(state.get('tools') or [])
            turn.tool_runs = [r for r in state.get('tool_runs') or [] if isinstance(r, dict)]
            turn.subagent = is_subagent(event) or bool(state.get('subagent'))
            finish_originals(turn)
            reasons = analyze(turn)
            notes = report_notes(turn)
            if reasons:
                state['blocked'] = True
                out = {'decision': 'continue', 'reason': '[ACE] ' + '\n\n'.join(reasons + notes)}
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
    import datetime
    import ace_state
    folder = work_folder(event)
    if not folder:
        return
    uniq = lambda xs: list(dict.fromkeys(reversed(xs)))
    lines = ['# ACE work state (%s, Antigravity)' % datetime.datetime.now().strftime('%Y-%m-%d %H:%M'), '',
             'Folder: %s' % folder, '', '## Recent user requests (newest last)', '']
    lines += ['- ' + ' '.join(u.split())[:300] for u in (hist.get('users') or [])[-8:]] or ['- None']
    lines += ['', '## Written or edited files (newest first)'] + (['- ' + f for f in uniq(hist.get('files') or [])[:25]] or ['- None'])
    lines += ['', '## SPs created or updated in the database'] + (['- ' + p for p in uniq(hist.get('procs') or [])[:15]] or ['- None'])
    lines += ['', 'Check the live definition hash again before applying a change.']
    os.makedirs(ace_state.STATE_DIR, exist_ok=True)
    with open(os.path.join(ace_state.STATE_DIR, ace_state.key_of(folder) + '.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
