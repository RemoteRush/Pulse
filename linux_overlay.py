"""X11 overlay input shape, monitor bounds and a single registered key chord."""
from contextlib import contextmanager
import ctypes as c
import os

P,I,U,B = c.c_void_p,c.c_int,c.c_uint,c.c_ubyte


def _fn(lib,name,result,*args):
    fn = getattr(lib,name)
    fn.argtypes,fn.restype = args,result
    return fn


@contextmanager
def display():
    x = c.CDLL('libX11.so.6')
    d = _fn(x,'XOpenDisplay',P,P)(None)
    if not d:
        raise OSError('X11 display unavailable.')
    try:
        yield x,d
    finally:
        _fn(x,'XCloseDisplay',I,P)(d)


class Screen(c.Structure):
    _fields_ = [('id',I),('x',c.c_short),('y',c.c_short),('w',c.c_short),('h',c.c_short)]


def monitors():
    lib = c.CDLL('libXinerama.so.1')
    with display() as (x,d):
        if not _fn(lib,'XineramaIsActive',I,P)(d):
            return []
        count = I()
        info = _fn(lib,'XineramaQueryScreens',c.POINTER(Screen),P,P)(d,c.byref(count))
        if not info:
            return []
        try:
            return [(s.x,s.y,s.x+s.w,s.y+s.h) for s in info[:count.value]]
        finally:
            _fn(x,'XFree',I,P)(info)


def click_through(win):
    ext = c.CDLL('libXext.so.6')
    with display() as (x,d):
        major,minor = I(),I()
        if (not _fn(ext,'XShapeQueryVersion',I,P,P,P)(d,c.byref(major),c.byref(minor))
                or (major.value,minor.value)<(1,1)):
            raise OSError('X11 Shape input is unavailable.')
        root,parent,children,count = c.c_ulong(),c.c_ulong(),P(),U()
        target = win.winfo_id()
        if not _fn(x,'XQueryTree',I,P,c.c_ulong,P,P,P,P)(
                d,target,c.byref(root),c.byref(parent),c.byref(children),c.byref(count)):
            raise OSError('Could not find the overlay window.')
        if children:
            _fn(x,'XFree',I,P)(children)
        # Tk places a child window inside an override-redirect wrapper.
        if parent.value and parent.value!=root.value:
            target = parent.value
        _fn(ext,'XShapeCombineRectangles',None,P,c.c_ulong,I,I,I,P,I,I,I)(
            d,target,2,0,0,None,0,0,0)  # ShapeInput, empty region, ShapeSet
        _fn(x,'XSync',I,P,I)(d,0)


class Cookie(c.Structure):
    _fields_ = [('sequence',U)]


class GameWindow:
    """Read the active X11 client on a separate checked XCB connection.

    A window disappearing between requests gives an empty reply. Never issue
    requests about a foreign window on Tk's Xlib connection.
    """
    def __init__(self):
        self.xwayland = os.environ.get('XDG_SESSION_TYPE','').lower()=='wayland' or bool(os.getenv('WAYLAND_DISPLAY'))
        with display() as (x,d):
            self.root = _fn(x,'XDefaultRootWindow',c.c_ulong,P)(d)
        lib = c.CDLL('libxcb.so.1')
        self.free = _fn(c.CDLL(None),'free',None,P)
        self.disconnect = _fn(lib,'xcb_disconnect',None,P)
        self.failed = _fn(lib,'xcb_connection_has_error',I,P)
        self.requests = {}
        for name,args in (('intern_atom',(B,c.c_ushort,c.c_char_p)),
                          ('get_input_focus',()),('get_property',(B,U,U,U,U,U)),
                          ('get_geometry',(U,)),('translate_coordinates',(U,U,c.c_short,c.c_short))):
            self.requests[name] = (_fn(lib,'xcb_'+name,Cookie,P,*args),
                                   _fn(lib,'xcb_'+name+'_reply',P,P,Cookie,P))
        self.conn = _fn(lib,'xcb_connect',P,P,P)(None,None)
        if not self.conn or self.failed(self.conn):
            self.close()
            raise OSError('X11 connection unavailable.')
        try:
            self.atoms = {}
            for name in ('_NET_ACTIVE_WINDOW','WM_CLASS','_NET_WM_PID','_NET_WM_STATE',
                         '_NET_WM_STATE_FULLSCREEN','STEAM_GAME','STEAM_GAME_ID'):
                with self.reply('intern_atom',0,len(name),name.encode()) as ptr:
                    if not ptr:
                        raise OSError('X11 atom lookup failed.')
                    self.atoms[name] = U.from_address(ptr+8).value
        except OSError:
            self.close()
            raise

    @contextmanager
    def reply(self,name,*args):
        request,receive = self.requests[name]
        ptr = receive(self.conn,request(self.conn,*args),None)
        try:
            yield ptr
        finally:
            if ptr:
                self.free(ptr)

    def prop(self,window,name,bits=32):
        with self.reply('get_property',0,window,self.atoms[name],0,0,128) as p:
            if not p or B.from_address(p+1).value!=bits:
                return () if bits==32 else b''
            size = min(128,U.from_address(p+4).value)*4
            count = min(U.from_address(p+16).value,size//(bits//8))
            if bits==8:
                return c.string_at(p+32,count)
            return tuple((U*count).from_address(p+32))

    def read(self):
        from games import Window
        active = self.prop(self.root,'_NET_ACTIVE_WINDOW')
        if active and not self.xwayland:
            win = active[0]
        else:
            with self.reply('get_input_focus') as ptr:
                win = U.from_address(ptr+8).value if ptr else 0
            # XWayland can retain _NET_ACTIVE_WINDOW after switching to a
            # native Wayland surface. Require a focused X11 client as well.
            if self.xwayland and win not in (0,1,self.root) and active and active[0]:
                win = active[0]
        if self.failed(self.conn):
            raise OSError('X11 disconnected.')
        if win in (0,1,self.root):
            return None
        pid = (self.prop(win,'_NET_WM_PID') or (0,))[0]
        if pid==os.getpid():
            return None
        kind = self.prop(win,'WM_CLASS',8).rstrip(b'\0').split(b'\0')[-1].decode('utf-8','replace')
        if kind.lower() in ('tk','pulse','pulselite'):
            return None
        try:
            path = os.readlink(f'/proc/{pid}/exe') if pid else ''
        except OSError:
            path = ''
        steam = any((self.prop(win,name) or (0,))[0] for name in ('STEAM_GAME','STEAM_GAME_ID'))
        full = self.atoms['_NET_WM_STATE_FULLSCREEN'] in self.prop(win,'_NET_WM_STATE')
        return Window((pid,win),path,kind,full,self.center(win),steam)

    def center(self,window):
        with self.reply('get_geometry',window) as ptr:
            if not ptr:
                return None
            w,h = (c.c_ushort*2).from_address(ptr+16)
        with self.reply('translate_coordinates',window,self.root,w//2,h//2) as ptr:
            if ptr:
                return tuple((c.c_short*2).from_address(ptr+12))

    def close(self):
        if self.conn:
            self.disconnect(self.conn)
            self.conn = None


class Shortcut:
    """Use checked XCB requests so a shortcut conflict cannot abort Tk."""
    def __init__(self):
        self.connection = None
        if os.environ.get('XDG_SESSION_TYPE','').lower()=='wayland' or os.getenv('WAYLAND_DISPLAY'):
            return
        with display() as (x,d):
            root = _fn(x,'XDefaultRootWindow',c.c_ulong,P)(d)
            self.code = _fn(x,'XKeysymToKeycode',B,P,c.c_ulong)(d,0xffc7)  # F10
        if not self.code:
            return
        lib = c.CDLL('libxcb.so.1')
        self.disconnect = _fn(lib,'xcb_disconnect',None,P)
        self.poll = _fn(lib,'xcb_poll_for_event',P,P)
        self.free = _fn(c.CDLL(None),'free',None,P)
        grab = _fn(lib,'xcb_grab_key_checked',Cookie,P,B,U,c.c_ushort,B,B,B)
        check = _fn(lib,'xcb_request_check',P,P,Cookie)
        self.connection = conn = _fn(lib,'xcb_connect',P,P,P)(None,None)
        if not conn or _fn(lib,'xcb_connection_has_error',I,P)(conn):
            self.close()
            return
        # Shift + Control. Keep it usable with Caps Lock and Num Lock.
        for extra in (0,2,16,18):
            error = check(conn,grab(conn,0,root,5|extra,self.code,1,1))
            if error:
                self.free(error)
                self.close()
                return
        self.last_release = None

    def pump(self,callback):
        if not self.connection:
            return
        for _ in range(32):
            event = self.poll(self.connection)
            if not event:
                break
            try:
                kind,key = c.string_at(event,2)
                if key==self.code and kind in (2,3):
                    timestamp = U.from_address(event+4).value
                    if kind==3:
                        self.last_release = timestamp
                    elif timestamp!=self.last_release:
                        callback('overlay')
            finally:
                self.free(event)

    def close(self):
        if self.connection:
            self.disconnect(self.connection)
            self.connection = None
