"""Antigravity requires a single decision; ask preserves the host permission prompt."""
import ace_io


def main():
    if ace_io.disabled():
        return ace_io.decision(None, True)
    import ace_antigravity as ag
    try:
        event = ace_io.event(strict=True)
        data = ag.ag_guard_event(event)
        reason = ace_io.guard(data)
    except Exception:
        reason = ace_io.BAD_EVENT
    if not reason:
        try:
            if data.sql_calls:
                import ace_apply_gate
                reason = ace_apply_gate.decide_antigravity(event, data)
            if not reason:
                import ace_skill_gate
                reason = ace_skill_gate.decide_antigravity(event, data)
            if not reason:
                ag.remember_whole_write(event, data)
        except (OSError, ValueError):
            pass
    return ace_io.decision(reason, True)


if __name__ == '__main__':
    main()
