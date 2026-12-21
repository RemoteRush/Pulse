"""Local timelines for the games Pulse recognizes."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import math
import os
import time

import psutil

from processes import Sampler, ERRORS

INTERVAL = 2
LIMIT = 3600  # Two hours per session.
APP_METRICS = (('cpu','CPU usage','%',1), ('gpu','GPU usage','%',1),
               ('ram','Memory','GiB',2**30), ('read','Read I/O','MiB/s',2**20),
               ('write','Write I/O','MiB/s',2**20))


def system_values(data, fps):
    values = {}
    def add(device, label, fields):
        for key, title, unit, divisor in fields:
            value = device.get(key)
            values[label+' '+title,unit] = value/divisor if value is not None else None
    usage = ('load','usage','%',1)
    thermal = ('temp','temperature','°C',1)
    add(data.get('cpu',{}),'CPU',(usage,thermal))
    add(data.get('ram',{}),'RAM',(usage,('used','used','GiB',2**30)))
    for i, gpu in enumerate(data.get('gpus',[]),1):
        add(gpu,f"GPU {i} · {gpu['name']}",(usage,thermal))
    for i, drive in enumerate(data.get('drives',[]),1):
        volumes = ', '.join(v['label'] for v in drive.get('volumes',[]) if v.get('label'))
        label = f"Drive {i} · {volumes or drive['name']}"
        add(drive,label,(('load','activity','%',1),thermal,*APP_METRICS[-2:]))
    values['Game FPS','FPS'] = fps
    return values


@dataclass
class Sample:
    elapsed: float
    system: dict
    apps: dict


@dataclass
class Session:
    name: str
    pid: int
    created: float | None
    start: float = field(default_factory=time.monotonic)
    date: str = field(default_factory=lambda:time.strftime('%H:%M:%S'))
    samples: deque = field(default_factory=lambda:deque(maxlen=LIMIT))


def app_values(rows, pid):
    groups = {}
    for row in rows:
        name = row.name[:100]
        readings = groups.setdefault(name, [None]*len(APP_METRICS))
        for index, (key, _, _, divisor) in enumerate(APP_METRICS):
            value = getattr(row,key)
            if value is None or not math.isfinite(value):
                continue
            value /= divisor
            readings[index] = (max(readings[index] or 0,value) if key=='gpu'
                               else (readings[index] or 0)+value)
        if row.pid==pid:
            groups['Game process'] = [getattr(row,key)/divisor if getattr(row,key) is not None else None
                                     for key,_,_,divisor in APP_METRICS]
    # Keep the leaders for every resource, even a process with little CPU use.
    keep = {'Game process'}
    for index in range(len(APP_METRICS)):
        ordered = sorted(groups,key=lambda name:groups[name][index] or 0,reverse=True)
        keep.update(name for name in ordered[:6] if groups[name][index])
    return {name:groups[name] for name in keep if name in groups}


class Recorder:
    def __init__(self):
        self.current = None
        self.sessions = deque(maxlen=8)
        self.worker = None
        self.pending = None
        self.next_sample = 0.
        self.counter = None
        self.sampler = None
        self.sampling = False

    def close_counter(self):
        if self.counter:
            self.counter.close()
            self.counter = None

    def stop(self):
        self.current = None
        self.close_counter()
        if self.sampling:
            self.worker.submit(self.close_sampler)
            self.sampling = False
        self.pending = None

    def close(self):
        self.stop()
        if self.worker:
            self.worker.shutdown(wait=False)
            self.worker = None

    def close_sampler(self):
        if self.sampler:
            self.sampler.close()
            self.sampler = None

    def sample_apps(self, pid):
        try:
            if self.sampler is None:
                self.sampler = Sampler(optimizer=False)
            return app_values(self.sampler.sample(),pid)
        except ERRORS:
            self.close_sampler()
            return {}

    def update(self, app, game):
        if not app.cfg['record_games']:
            if self.current or self.sampling:
                self.stop()
            return
        if self.pending and self.pending[0].done():
            future, session, elapsed, readings = self.pending
            session.samples.append(Sample(elapsed, readings, future.result()))
            self.pending = None
        now = time.monotonic()
        if game and (not self.current or self.current.pid!=game.key[0]):
            pid = game.key[0]
            try:
                created = psutil.Process(pid).create_time() if pid else None
            except psutil.Error:
                created = None
            name = os.path.basename(game.path) or game.kind or 'Game'
            if game.kind.lower().endswith('.exe'):
                name = game.kind
            self.current = Session(name[:100],pid,created)
            app.log('Game sessions',f'Started recording {self.current.name} (PID {pid}).')
            self.sessions.appendleft(self.current)
            self.next_sample = 0.
        current = self.current
        focused = game and current and game.key[0]==current.pid
        # The same process stays attached when you briefly use another app.
        if current and not focused and now>=self.next_sample:
            try:
                running = current.created is not None and psutil.Process(current.pid).create_time()==current.created
            except psutil.Error:
                running = False
            if not running:
                app.log('Game sessions',f'Finished {current.name} • {time.monotonic()-current.start:.0f} s • {len(current.samples)} samples retained.')
                self.current = current = None
        prearmed = app.overlay.prepared_for(game)
        desired = game.key if focused and not app.paused and not app.overlay.counter and not prearmed else None
        if self.counter and self.counter.target!=desired:
            self.close_counter()
        if desired and self.counter is None:
            from fps import Counter
            self.counter = Counter(desired)
        if not current:
            if not self.pending and self.sampling:
                self.stop()
            return
        if app.paused or self.pending or now<self.next_sample:
            return
        if self.worker is None:
            self.worker = ThreadPoolExecutor(max_workers=1,thread_name_prefix='Pulse game history')
        self.next_sample = now+INTERVAL
        counter = app.overlay.counter or self.counter
        fps = counter.read() if counter and focused else None
        if prearmed and focused:
            fps = prearmed.read(current.pid)
        data = app.data if not app.stale else None
        values = system_values(data or {},fps)
        self.pending = (self.worker.submit(self.sample_apps,current.pid),current,now-current.start,values)
        self.sampling = True
