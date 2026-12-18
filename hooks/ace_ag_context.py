"""Antigravity adapter for the shared bootstrap and context hints."""
import sys
import ace_io

if __name__ == '__main__' and ace_io.disabled():
    print('{}', end='')
    sys.exit(0)

import json
import re


def pre_invocation(event):
    conversation = event.get('conversationId')
    if not isinstance(conversation, str) or not conversation:
        return []
    import ace_antigravity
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
        import ace_hints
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
    import ace_state
    return [ace_state.bootstrap(ace_io.work_folder(event))]


def main(argv):
    name = next((a for a in argv if a in ('PreInvocation', 'SessionStart')), '')
    msgs = []
    try:
        if not ace_io.disabled():
            event = ace_io.event()
            msgs = pre_invocation(event) if name == 'PreInvocation' else session_start(event) if name else []
    except Exception:
        msgs = []
    out = {'injectSteps': [{'systemMessage': {'systemMessage': m}} for m in msgs]} if msgs else {}
    sys.stdout.write(json.dumps(out))


if __name__ == '__main__':
    main(sys.argv[1:])
