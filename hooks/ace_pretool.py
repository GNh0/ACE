"""One Claude/Codex process, three independent decisions in registration order."""
import sys
import ace_io


def main(argv):
    if ace_io.disabled():
        return 0
    try:
        data = ace_io.event(strict=True)
    except Exception:
        return ace_io.decision(ace_io.BAD_EVENT)
    reasons = [ace_io.guard(data)]
    # Do not short-circuit: both advisory gates must advance their own markers.
    for module in ('ace_apply_gate', 'ace_skill_gate'):
        try:
            if module == 'ace_apply_gate' and data.calls == []:
                continue
            reasons.append(__import__(module).decide(data, ace_io.host(argv)))
        except Exception:
            pass
    return ace_io.decision('\n'.join(filter(None, reasons)))


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
