"""Read foreground presents from a private, in-memory PresentMon session."""
import ctypes as c
import hashlib
import os
from pathlib import Path
import subprocess
import threading
import time
import uuid

from fps import FrameRates
from presentmon_service import track as service_track
from win_payload import locked_file

TOOL = 'PresentMon-2.6.1-x64.exe'
TOOL_HASH = '809c339627136cb618b1c702a330045614d90bed42a9a4c74f0d817d8142845a'
FOLDER = Path(__file__).resolve().parent/'vendor'/'PresentMon'


def verified_tool():
    path = FOLDER/TOOL
    if hashlib.sha256(path.read_bytes()).hexdigest()!=TOOL_HASH:
        raise OSError('Unexpected PresentMon binary')
    return path


def foreground():
    import pywintypes
    import win32gui
    import win32process
    try:
        window = win32gui.GetForegroundWindow()
        if not window or win32gui.GetClassName(window) in (
                'Progman','WorkerW','Shell_TrayWnd','Shell_SecondaryTrayWnd'):
            return 0
        pid = win32process.GetWindowThreadProcessId(window)[1]
        return pid if pid!=os.getpid() else 0
    except pywintypes.error:
        return 0


class GameWindow:
    """Keep one path in memory while a window stays focused. Recheck geometry
    each time so switching to borderless mode or moving a game works in place.
    """
    def __init__(self):
        self.key = None
        self.path = ''
        self.refresh = 0.

    def read(self):
        import psutil
        import pywintypes
        import win32api
        import win32con as con
        import win32gui as gui
        import win32process
        from games import Window
        try:
            win = gui.GetForegroundWindow()
            if not win or not gui.IsWindowVisible(win) or gui.IsIconic(win):
                return None
            pid = win32process.GetWindowThreadProcessId(win)[1]
            if not pid or pid==os.getpid():
                return None
            kind = gui.GetClassName(win)
            if kind in ('Progman','WorkerW','Shell_TrayWnd','Shell_SecondaryTrayWnd','#32770','#32768'):
                return None
            rect = gui.GetWindowRect(win)
            x,y,right,bottom = rect
            if right<=x or bottom<=y:
                return None
            screen = win32api.GetMonitorInfo(win32api.MonitorFromWindow(win,2))['Monitor']
            full = (all(abs(a-b)<=3 for a,b in zip(rect,screen)) and
                    not gui.GetWindowLong(win,con.GWL_STYLE)&con.WS_CAPTION)
            key = (pid,win)
            now = time.monotonic()
            if self.key!=key or now>=self.refresh:
                self.key = key
                try:
                    self.path = psutil.Process(pid).exe()
                except (psutil.Error,OSError):
                    self.path = ''
                self.refresh = now+(15 if self.path else 2)
            return Window(key,self.path,kind,full,((screen[0]+screen[2])//2,(screen[1]+screen[3])//2))
        except (pywintypes.error,OSError):
            return None  # The game may have closed while querying its window.

    def close(self):
        self.key = None
        self.path = ''


class PresentStream:
    """Process only the relevant CSV columns. The executable name is discarded."""
    def __init__(self,pid=None,program=None):
        self.pid = str(pid).encode('ascii') if pid is not None else None
        self.program = program
        self.rates = FrameRates()
        self.remainder = b''
        self.fields = 0
        self.time_index = 0

    def feed(self,chunk):
        lines = (self.remainder+chunk).split(b'\n')
        self.remainder = lines.pop()[-8192:]
        updated = False
        for line in lines:
            message = line.strip().lower()
            if (not self.fields or message.startswith(b'error:')) and (
                    b'access denied' in message or b'access is denied' in message or
                    b'performance log users' in message or b'0x80070005' in message):
                raise PermissionError('Frame trace access denied')
            header = line.strip().removeprefix(b'\xef\xbb\xbf')
            if header.startswith(b'Application,ProcessID,SwapChainAddress,'):
                fields = header.split(b',')
                if b'TimeInSeconds' in fields:
                    self.fields = len(fields)
                    self.time_index = fields.index(b'TimeInSeconds')
                continue
            if not self.fields:
                continue
            # Split from the right so a comma in the executable name is safe.
            row = line.rsplit(b',',self.fields-1)
            if len(row)!=self.fields:
                continue
            if self.program:
                if row[0].strip(b'"').lower()!=self.program or not row[1].isdigit():
                    continue
                if row[1]!=self.pid:
                    self.pid = row[1]
                    self.rates = FrameRates()
            elif row[1]!=self.pid:
                continue
            try:
                self.rates.present(int(row[2],16),float(row[self.time_index]))
                updated = True
            except ValueError:
                continue
        return updated


def _read(pipe):
    # Do not wait on a blocking readline when the game is idle or minimized.
    import msvcrt
    size = c.c_uint32()
    handle = c.c_void_p(msvcrt.get_osfhandle(pipe.fileno()))
    if not c.windll.kernel32.PeekNamedPipe(handle,None,0,None,c.byref(size),None):
        return b''
    return os.read(pipe.fileno(),min(size.value,65536)) if size.value else b''


def _finish(tool,name,proc):
    if proc.poll() is not None:
        return
    # The session might still be starting when the user taps the shortcut twice.
    # Never target the default session or one created by another application.
    for attempt in range(2):
        try:
            subprocess.run([tool,'--session_name',name,'--terminate_existing_session'],
                           creationflags=subprocess.CREATE_NO_WINDOW,cwd=tool.parent,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                           stdin=subprocess.DEVNULL,timeout=.8)
            # PresentMon can flush more than a pipe's capacity on shutdown.
            deadline = time.monotonic()+.5
            while time.monotonic()<deadline:
                if proc.poll() is not None:
                    return
                if not _read(proc.stdout):
                    time.sleep(.015)
        except (subprocess.TimeoutExpired,OSError):
            if proc.poll() is not None:
                return
    if proc.poll() is None:
        proc.terminate()


class PreparedTrace:
    """Optional, process-name-filtered trace that waits for the game to launch."""
    def __init__(self, program):
        self.program = program
        self.stop = threading.Event()
        self.sample = None, None, 0.
        self.warning = ''
        self.thread = threading.Thread(target=self.run,name='Prepared FPS',daemon=True)
        self.thread.start()

    def read(self,pid):
        target,rate,stamp = self.sample
        return rate if target==pid and time.monotonic()-stamp<2.2 else None

    def run(self):
        name = 'PulsePrepared-'+uuid.uuid4().hex
        try:
            with locked_file(FOLDER/TOOL,TOOL_HASH) as tool:
                args = [tool,'--session_name',name,'--process_name',self.program,
                        '--output_stdout','--no_console_stats','--no_track_input',
                        '--no_track_gpu','--v1_metrics']
                stream = PresentStream(program=self.program.encode('ascii'))
                with subprocess.Popen(args,cwd=tool.parent,creationflags=subprocess.CREATE_NO_WINDOW,
                                      stdout=subprocess.PIPE,stderr=subprocess.STDOUT,bufsize=0,
                                      stdin=subprocess.DEVNULL) as proc:
                    try:
                        while not self.stop.wait(.17):
                            for _ in range(16):
                                chunk = _read(proc.stdout)
                                if not chunk:
                                    break
                                if stream.feed(chunk):
                                    self.sample = int(stream.pid),stream.rates.rate(),time.monotonic()
                            if proc.poll() is not None:
                                raise OSError(f'PresentMon exited with status {proc.returncode}.')
                    finally:
                        _finish(tool,name,proc)
        except PermissionError:
            self.warning = ('Windows blocked the prepared FPS trace. Close the game, '
                            'restart prepared capture in Pulse, then reopen the game.')
        except OSError:
            self.warning = 'The prepared FPS trace could not start. Check the Pulse installation.'
        finally:
            self.sample = None,None,0.

    def close(self,wait=False):
        self.stop.set()
        if wait:
            self.thread.join(3)


def _track(tool,pid,stop,publish,submission_only=False):
    session = 'PulseFPS-'+uuid.uuid4().hex
    args = [tool,'--session_name',session,'--process_id',str(pid),
            '--output_stdout','--no_console_stats','--no_track_input','--no_track_gpu',
            '--v1_metrics','--terminate_on_proc_exit']
    if submission_only:
        args.append('--no_track_display')
    stream = PresentStream(pid)
    deadline = time.monotonic()+6
    got_rate = False
    with subprocess.Popen(args,creationflags=subprocess.CREATE_NO_WINDOW,cwd=tool.parent,
                          stdout=subprocess.PIPE,stderr=subprocess.STDOUT,bufsize=0,
                          stdin=subprocess.DEVNULL) as proc:
        try:
            while not stop.wait(.065) and foreground()==pid:
                result = proc.poll()
                changed = False
                for _ in range(16):
                    chunk = _read(proc.stdout)
                    if not chunk:
                        break
                    changed |= stream.feed(chunk)
                if result is not None:
                    if result:
                        raise OSError(f'PresentMon exited with status {result}.')
                    break
                if changed:
                    rate = stream.rates.rate()
                    got_rate = got_rate or rate is not None
                    publish(rate)
                if not submission_only and not got_rate and time.monotonic()>=deadline:
                    return True
        finally:
            publish(None)
            _finish(tool,session,proc)


def capture(stop,publish,target=None):
    with locked_file(FOLDER/TOOL,TOOL_HASH) as tool:
        while not stop.is_set():
            pid = foreground()
            # On Alt+Tab the FPS worker may notice the focus change before
            # the overlay timer does. Do not start a trace for a different app.
            if not pid or (target and pid!=target[0]):
                stop.wait(.15)
                continue
            # Avoid launching a trace for every window crossed during Alt+Tab.
            if not stop.wait(.25) and pid==foreground():
                service_error = None
                try:
                    if service_track(pid,stop,publish,foreground):
                        continue
                except (OSError,AttributeError) as exc:
                    service_error = str(exc)
                if foreground()!=pid:
                    continue
                try:
                    retry = _track(tool,pid,stop,publish)
                    if retry is True and not stop.is_set() and foreground()==pid:
                        # DirectX submissions can still provide a valid count.
                        _track(tool,pid,stop,publish,submission_only=True)
                except PermissionError as exc:
                    if service_error:
                        raise PermissionError(
                            f'Windows blocked the FPS trace. {service_error}') from exc
                    raise PermissionError(
                        'Windows blocked the FPS trace. Try preparing FPS capture in Pulse '
                        'before opening the game.') from exc
