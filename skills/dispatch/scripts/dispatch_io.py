"""Small IO helpers for the dispatch CLI and its sibling scripts."""
import json
import os


def read(path, encoding='utf-8-sig', errors='strict'):
    with open(path, encoding=encoding, errors=errors) as f:
        return f.read()


def write(path, text):
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def load(path, **kwargs):
    return json.loads(read(path, **kwargs))


def dump(path, data):
    write(path, json.dumps(data, ensure_ascii=False, indent=1))


def json_rows(lines):
    for line in lines:
        try:
            yield json.loads(line)
        except ValueError:
            continue


def append(path, row):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    except OSError:
        pass


def row(*cells):
    return '| ' + ' | '.join(map(str, cells)) + ' |'


def header(labels):
    return [row(*labels), row(*(['---'] * len(labels)))]
