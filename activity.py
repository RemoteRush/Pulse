"""Bounded local history of notable Pulse actions and state changes."""
from collections import deque
from datetime import datetime
import time

from profile_store import read_json, write_json

CATEGORIES = ('Pulse','Settings','Sensors','Overlay','FPS','Game sessions',
              'Optimizer','Command Center')
LIMIT = 160


def clean(text, limit=150):
    return ''.join(ch if ch.isprintable() else ' ' for ch in text)[:limit]


class Activity:
    def __init__(self, path):
        self.path = path
        self.events = deque(maxlen=LIMIT)
        self.revision = 0
        self.next_save = 0.
        self.dirty = False
        self.error = ''
        try:
            rows = read_json(path,private=True)
            if isinstance(rows,list):
                for row in rows[-LIMIT:]:
                    if (isinstance(row,list) and len(row)==3 and
                            all(isinstance(v,str) for v in row) and row[1] in CATEGORIES):
                        self.events.append((clean(row[0],32),row[1],clean(row[2])))
        except FileNotFoundError:
            pass
        except (OSError,ValueError,RecursionError):
            self.error = 'Previous activity could not be read.'

    def add(self, category, detail):
        stamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        self.events.append((stamp,category,clean(detail)))
        self.revision += 1
        self.dirty = True

    def flush(self, force=False):
        now = time.monotonic()
        if not self.dirty or (not force and now<self.next_save):
            return
        try:
            write_json(self.path,list(self.events))
            self.error = ''
            self.dirty = False
        except (OSError,ValueError):
            self.error = 'Activity could not be saved. New events are visible while Pulse is running.'
        self.next_save = now+(15 if self.error else 3)
