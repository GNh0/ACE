"""Refuse real names in the public ACE repository. Prints the hits; exit 1 on hits or git failure.

  python -B scripts/check_public.py [--staged]

The real names come only from the user's local profile (never from this repository): <profile>/profile.json
(base_forms, framework_markers, number_table, numbering_sp, save_calls keys, private_words, private_regex),
<profile>/designer.json (control_prefix, label_type, name_prefix keys), the file names in <profile>/projects/ and
the protected_db entries of ~/.claude/ace/config.json. <profile> = $ACE_PROFILE_DIR or ~/.claude/ace/profile.
Without a local profile nothing is checked. Install as the clone's pre-commit hook:
  printf '#!/bin/sh\\npython -B scripts/check_public.py --staged\\n' > .git/hooks/pre-commit
"""
import io
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = os.path.expanduser('~')
PROFILE = os.environ.get('ACE_PROFILE_DIR') or os.path.join(HOME, '.claude', 'ace', 'profile')


def load(path):
    try:
        with io.open(path, encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def words(prof):
    des = load(os.path.join(PROFILE, 'designer.json'))
    cfg = load(os.path.join(HOME, '.claude', 'ace', 'config.json'))
    w = set()
    for data, arrays, scalars, mappings in (
        (prof, ('base_forms', 'framework_markers', 'private_words'),
         ('number_table', 'numbering_sp', 'profile'), ('save_calls',)),
        (des, (), ('label_type',), ('name_prefix',)),
        (cfg, ('protected_db',), (), ()),
    ):
        for key in arrays:
            w.update(data.get(key) or [])
        for key in scalars:
            if data.get(key):
                w.add(data[key])
        for key in mappings:
            w.update((data.get(key) or {}).keys())
    pdir = os.path.join(PROFILE, 'projects')
    if os.path.isdir(pdir):
        w.update(os.path.splitext(f)[0] for f in os.listdir(pdir) if f.endswith('.md'))
    return sorted((x.strip('.') for x in w if x and len(x.strip('.')) >= 3), key=len, reverse=True)


def git(*args):
    cmd = ['git', '-C', ROOT, *args]
    try:
        return subprocess.run(cmd, capture_output=True, check=True).stdout
    except (subprocess.CalledProcessError, OSError) as exc:
        if isinstance(exc, subprocess.CalledProcessError):
            message = exc.stderr.decode('utf-8', 'replace')
            status = ' (%d)' % exc.returncode
        else:
            message, status = str(exc), ''
        command = subprocess.list2cmdline(cmd).replace('\n', '\\n').replace('\r', '\\r')
        first = message.splitlines()
        print('check_public: git failed%s: %s: %s' % (status, command, first[0] if first else ''), file=sys.stderr)
        raise


def tracked(staged):
    if not staged:
        return git('ls-files', '-co', '--exclude-standard', '-z').decode('utf-8').split('\0')[:-1]
    entries = iter(git('diff', '--cached', '--raw', '--diff-filter=ACMR', '-z').decode('utf-8').split('\0')[:-1])
    paths = []
    for header in entries:
        _, mode, _, _, status = header.split()
        path = next(entries)
        if status.startswith(('R', 'C')):
            path = next(entries)
        if mode != '160000':  # A gitlink points to a commit, not a readable staged blob.
            paths.append(path)
    return paths


def main(argv):
    prof = load(os.path.join(PROFILE, 'profile.json'))
    ws = words(prof)
    if not ws:
        print('check_public: no local profile, nothing checked')
        return 0
    extra = prof.get('private_regex') or []
    rx = re.compile('|'.join([r'(?<![A-Za-z0-9])' + re.escape(x) + r'(?![a-z0-9])' for x in ws] + extra), re.I)
    hits = []
    staged = '--staged' in argv
    try:
        for rel in tracked(staged):
            raw = git('show', ':0:' + rel) if staged else None
            try:
                if staged:
                    text = raw.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')
                elif os.path.isfile(p := os.path.join(ROOT, rel)):
                    with io.open(p, encoding='utf-8') as f:
                        text = f.read()
                else:
                    continue
            except (UnicodeDecodeError, OSError):
                continue
            for i, line in enumerate(text.split('\n'), 1):
                m = rx.search(line)
                if m:
                    hits.append('%s:%d: %s' % (rel, i, m.group(0)))
    except (subprocess.CalledProcessError, OSError):
        return 1
    if hits:
        print('check_public: real names from the local profile in the repository (use the example profile):')
        print('\n'.join(hits[:50]) + ('\n... %d more' % (len(hits) - 50) if len(hits) > 50 else ''))
        return 1
    print('check_public: OK (%d private words)' % len(ws))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
