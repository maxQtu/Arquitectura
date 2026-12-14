# SPDX-License-Identifier: GPL-3.0-or-later
"""Lightweight library index, persistent choices and bounded thumbnail cache.

No Qt, no DXF reads, and no filesystem scans in the search/selection path.
"""
from collections import OrderedDict
from pathlib import Path
import json
import math
import os
import unicodedata

RECENT_LIMIT = 24
TRANSFORM_LIMIT = 256
ROOT_LIMIT = 12
PAGE_SIZE = 84
THUMBNAIL_LIMIT = 128


def normalized(text):
    return ''.join(ch for ch in unicodedata.normalize('NFKD', str(text).casefold())
                   if not unicodedata.combining(ch)).replace('_', ' ').replace('-', ' ')


def path_key(path):
    return os.path.normcase(os.path.abspath(os.fspath(path)))


class LibraryIndex:
    """Index a discovered root once; subsequent queries only compare strings."""
    def __init__(self, root, paths):
        self.root = Path(root)
        self.paths = tuple(paths)
        self._keys = {p: path_key(p) for p in self.paths}
        self._by_key = {k: p for p, k in self._keys.items()}
        self._search = {p: normalized(str(p.relative_to(self.root))) for p in self.paths}
        self._folders = {}
        for p in self.paths:
            self._folders.setdefault(p.parent, []).append(p)

    def find(self, query='', directory=None, scope='all', state=None):
        tokens = normalized(query).split()
        if scope == 'favorites' and state is not None:
            pool = (p for p in self.paths if self._keys[p] in state.favorites)
        elif scope == 'recent' and state is not None:
            pool = (self._by_key[k] for k in state.recent if k in self._by_key)
        elif tokens or directory is None or directory == self.root:
            pool = self.paths
        else:
            pool = self._folders.get(directory, ())
        if not tokens:
            return list(pool)
        return [p for p in pool if all(word in self._search[p] for word in tokens)]


def page_slice(items, page, size=PAGE_SIZE):
    pages = max(1, (len(items) + size - 1) // size)
    page = max(0, min(int(page), pages - 1))
    return page, pages, items[page * size:(page + 1) * size]


def _strings(value):
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(v for v in value if isinstance(v, str) and v))


def valid_transform(value):
    try:
        scale, rotation, mirror = value
        scale, rotation = float(scale), float(rotation)
        if not math.isfinite(scale) or not .001 <= scale <= 100000:
            return None
        if not math.isfinite(rotation) or not isinstance(mirror, bool):
            return None
        return scale, rotation % 360, mirror
    except (TypeError, ValueError, OverflowError):
        return None


class LibraryHistory:
    """Paths survive root changes; the browser only shows items in its root."""
    def __init__(self, serialized=''):
        try:
            data = json.loads(serialized)
        except (TypeError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        self.favorites = set(_strings(data.get('favorites')))
        self.recent = _strings(data.get('recent'))[:RECENT_LIMIT]
        self.roots = _strings(data.get('roots'))[:ROOT_LIMIT]
        self.transforms = OrderedDict()
        records = data.get('transforms', {})
        if isinstance(records, dict):
            for k, v in list(records.items())[-TRANSFORM_LIMIT:]:
                clean = valid_transform(v)
                if clean is not None and k:
                    self.transforms[k] = clean

    def dump(self):
        return json.dumps({'favorites': sorted(self.favorites), 'recent': self.recent,
                           'roots': self.roots, 'transforms': self.transforms},
                          ensure_ascii=False, separators=(',', ':'))

    def toggle_favorite(self, path):
        key = path_key(path)
        if key in self.favorites:
            self.favorites.remove(key)
            return False
        self.favorites.add(key)
        return True

    def is_favorite(self, path):
        return path_key(path) in self.favorites

    def visit_root(self, path):
        key = path_key(path)
        self.roots = [key] + [k for k in self.roots if k != key]
        del self.roots[ROOT_LIMIT:]

    def record(self, path, scale, rotation, mirror):
        """Only called after the native insertion command has succeeded."""
        transform = valid_transform((scale, rotation, mirror))
        if transform is None:
            return False
        key = path_key(path)
        if self.recent and self.recent[0] == key and self.transforms.get(key) == transform:
            return False  # repeated copies do not write settings again
        self.recent = [key] + [k for k in self.recent if k != key]
        del self.recent[RECENT_LIMIT:]
        self.transforms[key] = transform
        self.transforms.move_to_end(key)
        while len(self.transforms) > TRANSFORM_LIMIT:
            self.transforms.popitem(last=False)
        return True

    def transform(self, path):
        return self.transforms.get(path_key(path), (1., 0., False))


class ThumbnailCache:
    """Bounded LRU; caches errors too, so a corrupt DXF is not retried on scroll.

    A new explicit scan advances the epoch; results from an in-flight older
    scan are discarded. No stat/read is needed when changing the search.
    """
    def __init__(self, limit=THUMBNAIL_LIMIT):
        self.limit = limit
        self.epoch = 0
        self.entries = OrderedDict()

    def invalidate(self):
        self.epoch += 1
        self.entries.clear()

    def get(self, path):
        if path not in self.entries:
            return None
        self.entries.move_to_end(path)
        return self.entries[path]

    def put(self, epoch, path, result):
        if epoch != self.epoch:
            return False
        self.entries[path] = result
        self.entries.move_to_end(path)
        while len(self.entries) > self.limit:
            self.entries.popitem(last=False)
        return True
