"""One Claude/Codex process, three independent decisions in registration order."""
import sys
import ace_io


def advisories(data, host, reasons):
    for module in ('ace_apply_gate', 'ace_skill_gate'):
        try:
            if module == 'ace_apply_gate' and getattr(data, 'sql_calls', None) == []:
                continue
            reason = __import__(module).decide(data, host)
            if reason:
                reasons.append(reason)
        except Exception:
            pass


def main(argv):
    if ace_io.disabled():
        return 0
    try:
        data = ace_io.event(strict=True, pretool=True)
    except Exception:
        return ace_io.decision(ace_io.BAD_EVENT)
    if data is None:
        return 0
    block = ace_io.guard(data)
    reasons = []
    args = data, ace_io.host(argv), reasons
    if not block:
        advisories(*args)
        return ace_io.decision('\n'.join(reasons))

    # Flush the denial first. Never let advisory work consume the host's 10 s deadline.
    ace_io.decision(block)
    try:
        from threading import Thread
        data.denied = True
        worker = Thread(target=advisories, args=args, daemon=True)
        worker.start()
        worker.join(0.25)
    except Exception:
        return 2
    if reasons:
        ace_io.decision('\n' + '\n'.join(reasons))
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
