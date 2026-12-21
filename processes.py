"""Local process sampling and requests to close selected optional desktop apps."""
from dataclasses import dataclass, field, replace
import os
from pathlib import Path
import time

import psutil

WIN = os.name == 'nt'
if WIN:
    import pywintypes
    from win_native import ProcessCounters
    import win32con
    import win32gui
    import win32pdh
    import win32process
    import win32ts
    ERRORS = (psutil.Error, OSError, pywintypes.error)
else:
    ERRORS = (psutil.Error, OSError)

# Exact executable names only. Never offer arbitrary processes, OS components,
# security tools, browsers, editors, hardware services or Pulse itself.
OPTIONAL = {
    'discord': 'Discord', 'discordcanary': 'Discord Canary', 'discordptb': 'Discord PTB',
    'slack': 'Slack', 'teams': 'Teams', 'ms-teams': 'Teams', 'zoom': 'Zoom',
    'telegram': 'Telegram', 'telegram-desktop': 'Telegram', 'signal': 'Signal',
    'whatsapp': 'WhatsApp', 'webex': 'Webex', 'viber': 'Viber',
    'spotify': 'Spotify', 'tidal': 'TIDAL', 'deezer': 'Deezer', 'itunes': 'iTunes',
    'vlc': 'VLC', 'rhythmbox': 'Rhythmbox', 'audacious': 'Audacious',
    'steam': 'Steam', 'epicgameslauncher': 'Epic Games Launcher',
    'galaxyclient': 'GOG Galaxy', 'battle.net': 'Battle.net',
    'eadesktop': 'EA app', 'ubisoftconnect': 'Ubisoft Connect',
    'heroic': 'Heroic', 'lutris': 'Lutris', 'curseforge': 'CurseForge',
    'goggalaxy': 'GOG Galaxy',
    'vesktop': 'Vesktop', 'teamspeak': 'TeamSpeak', 'ts3client_win64': 'TeamSpeak',
    'amazon music': 'Amazon Music', 'applemusic': 'Apple Music',
}

# Only these named helpers can have a different filename, and only within the
# parent app's installation directory. Games launched by a client stay separate.
HELPERS = {
    'galaxyclient': {'gog galaxy notifications renderer','galaxyclient helper'},
    'steam': {'steamwebhelper'},
    'epicgameslauncher': {'epicwebhelper'},
}


@dataclass(frozen=True)
class Helper:
    pid: int
    started: float
    exe: str


@dataclass(frozen=True)
class App:
    pid: int
    started: float
    exe: str
    label: str
    # Keep the selection attached to the main process across helper restarts.
    helpers: tuple[Helper, ...] = field(default=(),compare=False)


@dataclass(frozen=True)
class Row:
    pid: int
    name: str
    cpu: float | None
    ram: int | None
    gpu: float | None
    read: float | None
    write: float | None
    app: App | None = None


def _name(name):
    name = name.casefold()
    return name.removesuffix('.exe') if WIN else name


def _owned(p, protected):
    if p.pid <= 1 or p.pid in protected:
        return False
    if WIN:
        session = win32ts.ProcessIdToSessionId(p.pid)
        return (session and session == win32ts.ProcessIdToSessionId(os.getpid())
                and p.username().casefold() == psutil.Process().username().casefold())
    return os.geteuid() and set(p.uids()) == {os.geteuid()}


def _subprocess(p):
    return any(arg.startswith(('--type=', '--crashpad-handler')) for arg in p.cmdline()[1:])


def _eligible(p, name, protected):
    key = _name(name)
    if key not in OPTIONAL or p.pid <= 1 or p.pid in protected:
        return None
    try:
        if not _owned(p, protected):
            return None
        exe = p.exe()
        if not exe or not exe.isprintable() or _name(Path(exe).name) != key:
            return None
        # Electron/Chromium helpers share the main app's executable name.
        if _subprocess(p):
            return None
        parent = p.parent()
        if parent and _name(parent.name()) == key:
            return None
        return App(p.pid, p.create_time(), exe, OPTIONAL[key])
    except ERRORS:
        return None


def _helper(p, app, protected):
    exe = p.exe()
    if not exe or not exe.isprintable() or not _owned(p, protected):
        return None
    main, child = Path(app.exe), Path(exe)
    if main == child:
        if not _subprocess(p):
            return None
    elif (_name(child.name) not in HELPERS.get(_name(main.name),())
          or main.parent not in child.parents):
        return None
    return Helper(p.pid,p.create_time(),exe)


def _helpers(p, app, protected):
    """Return only verified renderer/background children of this instance."""
    try:
        children = p.children(recursive=True)
    except ERRORS:
        return {}
    result = {}
    for child in children:
        try:
            helper = _helper(child,app,protected)
            if helper and child.is_running():
                result[helper] = child
        except ERRORS:
            continue
    return result


def _protected():
    try:
        return {os.getpid(), *(p.pid for p in psutil.Process().parents())}
    except ERRORS:
        return {os.getpid(), os.getppid()}


def _verified(app):
    # Use a new process object on every request. A reused PID, changed user,
    # helper or replaced executable must not inherit a previous selection.
    p = psutil.Process(app.pid)
    if _eligible(p, p.name(), _protected()) == app and p.is_running():
        return p


def _request_close(p):
    if not WIN:
        p.terminate()  # SIGTERM
        return

    def post(hwnd, _):
        try:
            if (win32gui.IsWindowVisible(hwnd)
                    and win32process.GetWindowThreadProcessId(hwnd)[1] == p.pid
                    and p.is_running()):
                win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
        except ERRORS:
            pass
    win32gui.EnumWindows(post, None)


def _check_relaunches(results, existing):
    """Report a new instance of a just-closed app without ever signalling it."""
    closed = {Path(app.exe) for app,reason in results.items() if reason is None}
    if not closed:
        return
    # Allow a tray app's launcher a brief chance to create its replacement.
    time.sleep(.35)
    protected = _protected()
    try:
        new_pids = set(psutil.pids()) - existing
    except ERRORS:
        return
    for pid in new_pids:
        try:
            p = psutil.Process(pid)
            replacement = _eligible(p,p.name(),protected)
            if not replacement or Path(replacement.exe) not in closed or not p.is_running():
                continue
        except ERRORS:
            continue
        for app in results:
            if results[app] is None and Path(app.exe)==Path(replacement.exe):
                results[app] = f'Exited, but a new instance is running (PID {pid})'


def close_apps(apps, force=False, cancel=None):
    """Close the reviewed instances. Never signal a process group or chase new PIDs."""
    result, pending = {}, {}
    existing = set(psutil.pids())
    for app in apps:
        if cancel and cancel.is_set():
            break
        result[app] = 'No longer eligible'
        try:
            p = _verified(app)
            if p:
                # Re-establish ancestry before closing the parent. Orphaned helpers
                # can then be rechecked individually even if the parent has exited.
                current = _helpers(p,app,_protected()) if app.helpers else {}
                _request_close(p)
                pending[p] = app,None
                result[app] = None
                for helper in app.helpers:
                    if helper in current:
                        pending[current[helper]] = app,helper
                    elif psutil.pid_exists(helper.pid):
                        result[app] = 'Could not verify helper PID '+str(helper.pid)
        except ERRORS:
            result[app] = 'Unavailable or access denied'
    if not pending:
        return result
    _, alive = psutil.wait_procs(list(pending), timeout=3)
    ending = []
    for p in sorted(alive,key=lambda item:pending[item][1] is not None):
        app,helper = pending[p]
        if not force or (cancel and cancel.is_set()):
            result[app] = ('Still running' if helper is None else
                           result[app] or f'Helper PID {helper.pid} still running')
            continue
        try:
            if not p.is_running():
                continue
            if helper:
                current = psutil.Process(helper.pid)
                if _helper(current,app,_protected())!=helper:
                    result[app] = f'Helper PID {helper.pid} changed'
                    continue
            else:
                current = _verified(app)
            if not current or current!=p:
                if p.is_running():
                    result[app] = 'Identity changed before exit'
                continue
            current.kill()
            ending.append(p)
        except psutil.NoSuchProcess:
            continue
        except ERRORS:
            result[app] = 'Could not end process · check permissions'
    if ending:
        _, survived = psutil.wait_procs(ending,timeout=2)
        for p in survived:
            result[pending[p][0]] = f'PID {p.pid} still running'
    _check_relaunches(result,existing)
    return result


def _windows_engines(counters):
    values = {}
    for instance, value in counters.items():
        parts = instance.split('_', 2)
        if len(parts) == 3 and parts[0] == 'pid' and parts[1].isdigit() and value is not None:
            pid = int(parts[1])
            values[pid] = min(100., max(values.get(pid, 0.), value))
    return values


class WindowsGPU:
    def __init__(self):
        self.query = None
        try:
            self.query = win32pdh.OpenQuery()
            self.counter = win32pdh.AddEnglishCounter(
                self.query, r'\GPU Engine(*)\Utilization Percentage')
        except (AttributeError, *ERRORS):
            self.close()

    def sample(self):
        if self.query:
            try:
                win32pdh.CollectQueryData(self.query)
                data = win32pdh.GetFormattedCounterArray(self.counter, win32pdh.PDH_FMT_DOUBLE)
                return _windows_engines(data)
            except (AttributeError, *ERRORS):
                pass
        return {}

    def close(self):
        if self.query:
            win32pdh.CloseQuery(self.query)
            self.query = None


def _drm_counters(text):
    fields = dict(line.split(':', 1) for line in text.splitlines() if line.startswith('drm-') and ':' in line)
    client = fields.get('drm-client-id')
    if not client:
        return {}
    device = fields.get('drm-pdev', fields.get('drm-driver', ''))
    readings = {}
    for key, raw in fields.items():
        if not key.startswith('drm-engine-') or key.startswith('drm-engine-capacity-'):
            continue
        engine = key.removeprefix('drm-engine-')
        parts = raw.split()
        if len(parts) == 2 and parts[1] == 'ns' and parts[0].isdigit():
            capacity = fields.get('drm-engine-capacity-' + engine, '1').strip()
            if capacity.isdigit() and int(capacity):
                readings[device, client, engine] = int(parts[0]) / int(capacity)
    return readings


def _linux_engines(pid):
    """Inspect only DRM descriptors. Duplicated descriptors share a client ID."""
    root = Path('/proc', str(pid))
    counters = {}
    try:
        if root.stat().st_uid != os.geteuid():
            return counters
        with os.scandir(root/'fd') as descriptors:
            for fd in descriptors:
                try:
                    if os.readlink(fd.path).startswith('/dev/dri/'):
                        data = (root/'fdinfo'/fd.name).read_text(errors='replace')
                        counters.update(_drm_counters(data))
                except OSError:
                    continue
    except OSError:
        pass
    return counters


def _rate(new, old, seconds):
    if new is not None and old is not None and new >= old and seconds > 0:
        return (new - old) / seconds


def _portable(cancel):
    for pid in psutil.pids():
        if cancel and cancel.is_set():
            return
        if not pid:
            continue
        try:
            p = psutil.Process(pid)
            data = p.as_dict(['name', 'create_time', 'cpu_times', 'memory_info', 'io_counters'])
        except ERRORS:
            continue
        if data['name']:
            times, mem, io = data['cpu_times'], data['memory_info'], data['io_counters']
            yield (pid, data['name'], data['create_time'],
                   times.user + times.system if times else None, mem.rss if mem else None,
                   io.read_bytes if io else None, io.write_bytes if io else None)


def _gpu_rate(new, old, seconds):
    combined = {}
    for key, value in new.items():
        if key in old and seconds > 0:
            new[key] = max(value, old[key])
            engine = key[0], key[2]
            combined[engine] = combined.get(engine, 0.) + (new[key] - old[key]) / (seconds * 1e7)
    if combined:
        return min(100., max(combined.values()))


class Sampler:
    """Sample process activity. Only the optimizer needs cleanup eligibility."""
    def __init__(self,optimizer=True):
        self.previous = {}
        self.optimizer = optimizer
        self.count = psutil.cpu_count() or 1
        self.windows_gpu = WindowsGPU() if WIN else None
        self.drm = not WIN and Path('/dev/dri').is_dir()
        self.counters = None
        if WIN:
            try:
                self.counters = ProcessCounters()
            except (AttributeError, *ERRORS):
                pass

    def readings(self, cancel):
        if self.counters:
            try:
                return self.counters.sample()
            except ERRORS:
                pass
        return _portable(cancel)

    def sample(self, cancel=None):
        gpus = self.windows_gpu.sample() if self.windows_gpu else {}
        protected = _protected() if self.optimizer else ()
        rows, previous = [], {}
        for pid, name, created, cpu, ram, read, write in self.readings(cancel):
            if cancel and cancel.is_set():
                break
            app = None
            if self.optimizer and _name(name) in OPTIONAL:
                try:
                    p = psutil.Process(pid)
                    app = _eligible(p, p.name(), protected)
                    if app:
                        app = replace(app,helpers=tuple(_helpers(p,app,protected)))
                except ERRORS:
                    pass
            drm = _linux_engines(pid) if self.drm else {}
            now = time.monotonic()
            key = pid, created
            old_time, old_cpu, old_read, old_write, old_drm = self.previous.get(
                key, (now, None, None, None, {}))
            if created is not None:
                previous[key] = (now, cpu, read, write, drm)
            dt = now - old_time
            usage = _rate(cpu, old_cpu, dt)
            gpu = gpus.get(pid) if WIN else _gpu_rate(drm, old_drm, dt)
            display = name if name.isprintable() else ''.join(ch if ch.isprintable() else '?' for ch in name)
            rows.append(Row(pid, display, min(100., usage * 100 / self.count) if usage is not None else None,
                            ram, gpu,
                            _rate(read, old_read, dt), _rate(write, old_write, dt), app))
        self.previous = previous
        return rows

    def close(self):
        if self.counters:
            self.counters.close()
        if self.windows_gpu:
            self.windows_gpu.close()
