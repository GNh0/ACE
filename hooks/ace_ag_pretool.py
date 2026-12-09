"""Antigravity PreToolUse entry: runs the live-DB guard, the SP apply gate and the skill gate and returns ONE decision.

  python -B hooks/ace_ag_pretool.py

One hook gives the host one decision for both checks (deny if either check denies). Output: {"decision": "deny",
"reason": ...} or {"decision": "ask"} (the host's normal permission flow; {} would deny, "allow" would skip
approval). Guard parsing errors deny; ACE_HOOK=off gives "ask".
"""
import json
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import ace_antigravity  # noqa: E402
import ace_db_guard  # noqa: E402


def main():
    reason = None
    if os.environ.get('ACE_HOOK', '').strip().lower() != 'off':
        try:
            event = json.loads(sys.stdin.buffer.read().decode('utf-8-sig'))
            reason = ace_db_guard.decide(ace_antigravity.ag_guard_event(event))
        except Exception:
            reason = ace_db_guard.BAD_EVENT
        if not reason:
            import ace_apply_gate
            try:
                reason = ace_apply_gate.decide_antigravity(event)
                if not reason:
                    import ace_skill_gate
                    reason = ace_skill_gate.decide_antigravity(event)
                if not reason:
                    ace_antigravity.remember_whole_write(event)
            except (OSError, ValueError):
                pass
    sys.stdout.write(ace_antigravity.ag_answer(reason))


if __name__ == '__main__':
    main()
