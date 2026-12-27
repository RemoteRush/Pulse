"""Per-user desktop login, second-launch activation, and tray integration."""
from pathlib import Path
import hashlib
import os
import subprocess
import sys
import threading
import time

WIN = os.name == 'nt'
VERSION = '1.5.6'
LOGIN_ID = 'Pulse Monitor - background metrics'
MENU = [('show','Open Pulse'),('local','This PC'),('center','Command Center'),
        ('optimizer','System optimizer'),('overlay','Toggle game overlay'),('sessions','Game sessions'),
        ('setup','Help and setup'),('settings','Settings'),('activity','Activity log'),
        ('hide','Hide Pulse'),('quit','Quit Pulse')]
if not WIN:
    MENU.insert(4,('docker','Docker containers'))


def command(mode='tray'):
    flag = '--login-dashboard' if mode=='dashboard' else '--tray'
    if getattr(sys,'frozen',False):
        return [sys.executable,flag]
    exe = Path(sys.executable)
    if WIN and exe.with_name('pythonw.exe').exists():
        exe = exe.with_name('pythonw.exe')
    return [str(exe),str(Path(__file__).resolve().with_name('pulse.py')),flag]


def desktop_arg(arg):
    if any(ch in arg for ch in '\r\n\0'):
        raise ValueError('Unsupported character in the application path.')
    text = arg.replace('%','%%')
    text = ''.join(('\\'+ch if ch in '\\"$' + chr(96) else ch) for ch in text)
    return '"'+text.replace('\\','\\\\')+'"'


def desktop_entry(mode='tray'):
    return ('[Desktop Entry]\nType=Application\nVersion=1.0\nName=Pulse System Monitor\n'
            'Comment=Keep Pulse metrics available in the system tray\n'
            'X-PulseMonitor-Login=true\nX-GNOME-Autostart-enabled=true\n'
            'Icon=pulse-monitor\nTerminal=false\nStartupNotify=false\n'
            'Exec='+' '.join(desktop_arg(arg) for arg in command(mode))+'\n')


def startup_file():
    if WIN:
        import pywintypes
        from win32com.shell import shell,shellcon
        return Path(shell.SHGetFolderPath(0,shellcon.CSIDL_STARTUP,0,0))/'Pulse Monitor.lnk'
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'autostart'/'pulse-monitor.desktop'


def shortcut(path):
    import pywintypes
    import win32com.client
    return win32com.client.Dispatch('WScript.Shell').CreateShortcut(str(path))


def managed(path):
    if not path.is_file():
        return False
    if WIN:
        return shortcut(path).Description == LOGIN_ID
    return 'X-PulseMonitor-Login=true' in path.read_text(encoding='utf8').splitlines()


def login_enabled():
    return bool(login_mode())


def login_mode():
    path = startup_file()
    if not managed(path):
        return False
    if WIN:
        link = shortcut(path)
        for mode in ('dashboard','tray'):
            cmd = command(mode)
            if Path(link.TargetPath)==Path(cmd[0]) and link.Arguments==subprocess.list2cmdline(cmd[1:]):
                return mode
    else:
        lines = path.read_text(encoding='utf8').splitlines()
        if 'Hidden=true' not in lines and 'X-GNOME-Autostart-enabled=false' not in lines:
            for mode in ('dashboard','tray'):
                if desktop_entry(mode).splitlines()[-1] in lines:
                    return mode
    return False


def set_login(enabled):
    path = startup_file()
    if path.is_symlink() or (path.exists() and not managed(path)):
        raise OSError('A different login item already uses '+str(path))
    if not enabled:
        path.unlink(missing_ok=True)
        return
    mode = 'tray' if enabled is True else enabled
    if mode not in ('tray','dashboard'):
        raise ValueError('Unknown login mode')
    path.parent.mkdir(parents=True,exist_ok=True)
    if WIN:
        cmd = command(mode)
        link = shortcut(path)
        link.TargetPath = cmd[0]
        link.Arguments = subprocess.list2cmdline(cmd[1:])
        link.WorkingDirectory = str(Path(cmd[0]).parent)
        link.WindowStyle = 1
        link.Description = LOGIN_ID
        link.IconLocation = cmd[0]+',0'
        link.Save()
    else:
        import tempfile
        fd,name = tempfile.mkstemp(prefix='.pulse-login-',dir=path.parent)
        temp = Path(name)
        try:
            with os.fdopen(fd,'w',encoding='utf8') as f:
                f.write(desktop_entry(mode))
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
    if login_mode()!=mode:
        raise OSError('The login item could not be verified.')


class Instance:
    """Keep one monitor per user profile. A second normal launch requests Show."""
    def __init__(self,directory,hidden):
        self.primary = False
        self.handle = None
        directory = Path(directory)
        directory.mkdir(mode=0o700,parents=True,exist_ok=True)
        if WIN:
            import pywintypes
            import win32api,win32event,winerror
            digest = hashlib.sha256(str(directory).casefold().encode()).hexdigest()[:32]
            self.handle = win32event.CreateEvent(None,False,False,'Local\\PulseMonitor-'+digest)
            self.primary = win32api.GetLastError()!=winerror.ERROR_ALREADY_EXISTS
            if not self.primary and not hidden:
                win32event.SetEvent(self.handle)
        else:
            import fcntl
            self.request = directory/'show.request'
            flags = os.O_WRONLY|os.O_APPEND|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK
            self.handle = os.fdopen(os.open(directory/'session.lock',flags,0o600),'a')
            try:
                fcntl.flock(self.handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                if not hidden:
                    try:
                        fd = os.open(self.request,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
                        os.close(fd)
                    except FileExistsError:
                        pass
            else:
                self.primary = True
                self.request.unlink(missing_ok=True)

    def requested(self):
        if WIN:
            import win32event
            return win32event.WaitForSingleObject(self.handle,0)==win32event.WAIT_OBJECT_0
        if self.request.exists():
            self.request.unlink(missing_ok=True)
            return True
        return False

    def close(self):
        if self.handle is not None:
            if WIN:
                self.handle.Close()
            else:
                self.handle.close()
            self.handle = None


class WindowsTray:
    """Own message loop so an open menu cannot stall live metrics."""
    def __init__(self,callback):
        import pywintypes
        import win32event,win32gui as gui,win32con as con
        self.gui,self.con = gui,con
        self.callback = callback
        self.ready = False
        self.retry_at = 0
        self.started = threading.Event()
        self.done = win32event.CreateEvent(None,True,False,None)
        self.failure = None
        self.thread = threading.Thread(target=self.run,daemon=True,name='Pulse tray')
        self.thread.start()
        self.started.wait()
        if self.failure:
            raise self.failure

    def run(self):
        import win32event
        try:
            self.create()
        except Exception as exc:
            self.failure = exc
            return
        finally:
            self.started.set()
        try:
            while True:
                result = win32event.MsgWaitForMultipleObjects(
                    (self.done,),False,win32event.INFINITE if self.ready else 1000,
                    win32event.QS_ALLINPUT)
                if result==win32event.WAIT_OBJECT_0 or self.gui.PumpWaitingMessages():
                    break
                self.register_icon()
        finally:
            self.destroy()

    def create(self):
        import win32api as api
        gui,con = self.gui,self.con
        self.message = con.WM_APP+27
        self.recreated = gui.RegisterWindowMessage('TaskbarCreated')
        self.class_name = 'PulseMonitorTray'+str(os.getpid())
        self.instance = api.GetModuleHandle(None)
        wc = gui.WNDCLASS()
        wc.hInstance = self.instance
        wc.lpszClassName = self.class_name
        wc.lpfnWndProc = self.proc
        gui.RegisterClass(wc)
        self.hwnd = gui.CreateWindow(self.class_name,'Pulse tray',0,0,0,0,0,0,0,self.instance,None)
        if getattr(sys,'frozen',False):
            big,small = gui.ExtractIconEx(sys.executable,0,1)
            self.icons = small+big
        else:
            self.icons = [gui.LoadImage(0,str(Path(__file__).with_name('Pulse.ico')),
                          con.IMAGE_ICON,16,16,con.LR_LOADFROMFILE)]
        self.hotkey = False
        try:
            gui.RegisterHotKey(self.hwnd,1,con.MOD_CONTROL | con.MOD_SHIFT | 0x4000,con.VK_F10)
            self.hotkey = True
        except gui.error:
            pass  # Another application already owns the shortcut.
        self.register_icon()

    def register_icon(self):
        if self.ready or time.monotonic()<self.retry_at:
            return
        self.retry_at = time.monotonic()+3
        g = self.gui
        try:
            g.Shell_NotifyIcon(g.NIM_ADD,(self.hwnd,1,g.NIF_ICON|g.NIF_MESSAGE|g.NIF_TIP,
                                          self.message,self.icons[0],'Pulse • System monitor'))
            self.ready = True
        except g.error:
            self.ready = False

    def proc(self,hwnd,msg,wparam,lparam):
        g,c = self.gui,self.con
        if msg==c.WM_HOTKEY and wparam==1:
            self.callback('overlay')
            return 0
        if msg==self.recreated:
            self.ready=False
            self.retry_at=0
            return 0
        if msg==self.message:
            if lparam in (c.WM_LBUTTONUP,0x400,0x401):
                self.callback('show')
            elif lparam in (c.WM_RBUTTONUP,c.WM_CONTEXTMENU):
                menu=g.CreatePopupMenu()
                try:
                    for i,(key,title) in enumerate(MENU,1):
                        if key in ('local','quit'):
                            g.AppendMenu(menu,c.MF_SEPARATOR,0,'')
                        g.AppendMenu(menu,c.MF_STRING,i,title)
                    x,y=g.GetCursorPos()
                    try:
                        g.SetForegroundWindow(hwnd)
                    except g.error:
                        pass
                    item=g.TrackPopupMenu(menu,c.TPM_RIGHTBUTTON|c.TPM_RETURNCMD,x,y,0,hwnd,None)
                    g.PostMessage(hwnd,c.WM_NULL,0,0)
                    if item and 1<=item<=len(MENU):
                        self.callback(MENU[item-1][0])
                finally:
                    g.DestroyMenu(menu)
            return 0
        return g.DefWindowProc(hwnd,msg,wparam,lparam)

    def close(self):
        import win32event
        win32event.SetEvent(self.done)
        try:
            self.gui.PostMessage(self.hwnd,self.con.WM_CANCELMODE,0,0)
        except self.gui.error:
            pass
        self.thread.join(2)

    def destroy(self):
        g=self.gui
        if self.hotkey:
            g.UnregisterHotKey(self.hwnd,1)
            self.hotkey = False
        try:
            g.Shell_NotifyIcon(g.NIM_DELETE,(self.hwnd,1))
        except g.error:
            pass
        self.ready=False
        g.DestroyWindow(self.hwnd)
        g.UnregisterClass(self.class_name,self.instance)
        for icon in self.icons:
            g.DestroyIcon(icon)


def create_tray(directory,callback):
    if WIN:
        return WindowsTray(callback)
    from linux_tray import LinuxTray
    return LinuxTray(directory,callback)

