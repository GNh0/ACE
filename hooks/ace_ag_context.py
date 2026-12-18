"""Antigravity adapter for the shared bootstrap and context hints."""
import json
import os
import re
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import ace_antigravity  # noqa: E402
import ace_hints  # noqa: E402
import ace_state  # noqa: E402


def pre_invocation(event):
    conversation = event.get('conversationId')
    if not isinstance(conversation, str) or not conversation:
        return []
    state = ace_antigravity.current_request(event, ace_antigravity.load(event), start=True)
    msgs, changed = [], False
    steps, previous = event.get('initialNumSteps'), state.get('initial_steps')
    # The host has no compact event. A smaller visible trajectory or a leading /compact is observable here.
    compacted = isinstance(steps, int) and isinstance(previous, int) and steps < previous
    if compacted or (not state.get('hinted') and re.match(r'^\s*/compact(?:\s|$)', state['request'])):
        msgs.extend(session_start(event))
        import ace_skill_gate
        ace_skill_gate.reset(conversation)  # the skill text is gone with the compacted steps
        state['skills'], changed = [], True
    if isinstance(steps, int) and (compacted or not state.get('hinted')):
        state['initial_steps'], changed = steps, True
    if not state.get('hinted'):
        state['hinted'], changed = True, True
        hint = ace_hints.prompt_hint({'prompt': state['request'], '_previous_edit': state['previous_edit']},
                                     host='antigravity')
        if hint:
            msgs.append(hint)
    if state.get('tool_hint'):
        msgs.append(state.pop('tool_hint'))
        changed = True
    if not state.get('completed') and state.get('stop_notes'):
        msgs.extend('[ACE] ' + note for note in state.pop('stop_notes'))
        changed = True
    if changed:
        ace_antigravity.save(event, state)
    return msgs


def session_start(event):
    folder = ace_antigravity.work_folder(event)
    # the same context as ace_state.py SessionStart on Claude Code and Codex, the lessons cleanup notice included
    return [(ace_state.bootstrap(folder) if folder else ace_hints.bootstrap_text()) + ace_state.lessons_notice()]


def main(argv):
    name = next((a for a in argv if a in ('PreInvocation', 'SessionStart')), '')
    msgs = []
    try:
        event = json.loads(sys.stdin.buffer.read().decode('utf-8-sig', 'replace') or '{}')
        if isinstance(event, dict) and os.environ.get('ACE_HOOK', '').strip().lower() != 'off':
            msgs = pre_invocation(event) if name == 'PreInvocation' else session_start(event) if name else []
    except Exception:
        msgs = []
    out = {'injectSteps': [{'systemMessage': {'systemMessage': m}} for m in msgs]} if msgs else {}
    sys.stdout.write(json.dumps(out))


if __name__ == '__main__':
    main(sys.argv[1:])
