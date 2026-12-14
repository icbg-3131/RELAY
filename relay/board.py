"""Persistent assignments and content-addressed controller storage."""
import json
import os
from pathlib import Path

from .audio import HASH, MAX_WAV, digest


def label(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 48 or not value.isprintable():
        raise ValueError('Use a name between 1 and 48 characters.')
    return value.strip()


def slot(value):
    if type(value) is not int or not 1 <= value <= 9:
        raise ValueError('Invalid pad.')
    return value - 1


def write_atomic(path, data):
    part = path.with_suffix('.part')
    part.write_bytes(data)
    os.replace(part, path)


class Board:
    """All access is serialized by the session lock."""
    def __init__(self, directory):
        self.root = Path(directory)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.index = self.root / 'board.json'
        self.pads = [None] * 9
        if self.index.exists():
            items = json.loads(self.index.read_text())
            if len(items) != 9:
                raise ValueError('Invalid board.json')
            for i, item in enumerate(items):
                if item is None:
                    continue
                key = item['id']
                if HASH.fullmatch(key) and self.path(key).is_file():
                    if self.path(key).stat().st_size <= MAX_WAV and digest(self.path(key).read_bytes()) == key:
                        self.pads[i] = dict(id=key, name=label(item['name']))
        self.prune()

    def path(self, key):
        return self.root / (key + '.wav')

    def ids(self):
        return list(dict.fromkeys(p['id'] for p in self.pads if p))

    def prune(self):
        for path in self.root.glob('*.wav'):
            if HASH.fullmatch(path.stem) and path.stem not in self.ids():
                path.unlink(missing_ok=True)

    def get(self, number):
        item = self.pads[slot(number)]
        if not item:
            raise ValueError('Add a sound first.')
        return item

    def update(self, number, name=None, data=None):
        pads = self.pads.copy()
        i = slot(number)
        if data is not None:
            key = digest(data)
            pads[i] = dict(id=key, name=label(name))
            if not self.path(key).exists():
                write_atomic(self.path(key), data)
        elif name is not None:
            pads[i] = dict(self.get(number), name=label(name))
        else:
            pads[i] = None
        write_atomic(self.index, json.dumps(pads).encode())
        self.pads = pads
        self.prune()
