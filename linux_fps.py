"""Observe X11 Present completions from the focused game without game hooks."""
import ctypes as c
import time

from fps import FrameRates
from linux_overlay import Cookie, P, I, U, _fn


class Complete(c.Structure):
    # xcb_present_complete_notify_event_t through the UST field.
    _fields_ = [('response',c.c_ubyte),('extension',c.c_ubyte),('sequence',c.c_ushort),
                ('length',U),('type',c.c_ushort),('kind',c.c_ubyte),('mode',c.c_ubyte),
                ('event',U),('window',U),('serial',U),('ust',c.c_uint64)]


def completion(ptr,watched):
    event = Complete.from_address(ptr)
    # GenericEvent / PresentCompleteNotify / Pixmap. Ignore MSC timer wakes
    # and skipped flips. UST is the server's presentation time in microseconds.
    if (event.response==35 and event.type==1 and event.kind==0 and event.mode!=2
            and watched.get(event.window)==event.event and event.ust):
        return event.window,event.ust/1e6
    return None


class Present:
    def __init__(self):
        lib = c.CDLL('libxcb.so.1')
        ext = c.CDLL('libxcb-present.so.0')
        self.disconnect = _fn(lib,'xcb_disconnect',None,P)
        self.error = _fn(lib,'xcb_connection_has_error',I,P)
        self.free = _fn(c.CDLL(None),'free',None,P)
        self.poll = _fn(lib,'xcb_poll_for_event',P,P)
        self.generate = _fn(lib,'xcb_generate_id',U,P)
        self.check = _fn(lib,'xcb_request_check',P,P,Cookie)
        self.select = _fn(ext,'xcb_present_select_input_checked',Cookie,P,U,U,U)
        self.focus = _fn(lib,'xcb_get_input_focus',Cookie,P)
        self.focus_reply = _fn(lib,'xcb_get_input_focus_reply',P,P,Cookie,P)
        self.tree = _fn(lib,'xcb_query_tree',Cookie,P,U)
        self.tree_reply = _fn(lib,'xcb_query_tree_reply',P,P,Cookie,P)
        self.children = _fn(lib,'xcb_query_tree_children',c.POINTER(U),P)
        self.count = _fn(lib,'xcb_query_tree_children_length',I,P)
        version = _fn(ext,'xcb_present_query_version',Cookie,P,U,U)
        reply = _fn(ext,'xcb_present_query_version_reply',P,P,Cookie,P)
        self.watched = {}
        self.conn = conn = _fn(lib,'xcb_connect',P,P,P)(None,None)
        if not conn:
            raise OSError('X11 connection failed')
        result = None if self.error(conn) else reply(conn,version(conn,1,0),None)
        if not result:
            self.disconnect(conn)
            raise OSError('X11 Present unavailable')
        self.free(result)

    def focused(self):
        conn = self.conn
        result = self.focus_reply(conn,self.focus(conn),None)
        if not result:
            raise OSError('No X11 focus reply')
        try:
            return U.from_address(result+8).value
        finally:
            self.free(result)

    def surfaces(self,window):
        if window in (0,1):  # None or PointerRoot
            return set()
        conn = self.conn
        result = self.tree_reply(conn,self.tree(conn,window),None)
        if not result:
            return set()
        try:
            if window==U.from_address(result+8).value:
                return set()
            # Some games present to a child inside their top-level window.
            n = min(8,self.count(result))
            return {window,*self.children(result)[:n]}
        finally:
            self.free(result)

    def watch(self,surfaces):
        conn = self.conn
        for window in self.watched.keys()-surfaces:
            handle = self.watched.pop(window)
            self.free(self.check(conn,self.select(conn,handle,window,0)))
        for window in surfaces-self.watched.keys():
            handle = self.generate(conn)
            error = self.check(conn,self.select(conn,handle,window,2))
            if error:
                self.free(error)
            else:
                self.watched[window] = handle

    def drain(self,rates):
        updated = False
        for _ in range(1024):
            event = self.poll(self.conn)
            if not event:
                break
            try:
                frame = completion(event,self.watched)
                if frame:
                    rates.present(*frame)
                    updated = True
            finally:
                self.free(event)
        return updated


def capture(stop,publish,target=None):
    source = Present()
    focus = None
    refresh = 0.
    rates = FrameRates()
    try:
        while not stop.is_set():
            current = source.focused()
            if target and current!=target[1] and current not in source.surfaces(target[1]):
                current = 0
            now = time.monotonic()
            if current!=focus or now>=refresh:
                windows = source.surfaces(current)
                if current!=focus or source.watched.keys()!=windows:
                    publish(None)
                    source.watch(windows)
                    rates = FrameRates()
                refresh = now+2.
                focus = current
            if source.drain(rates):
                publish(rates.rate())
            stop.wait(.1)
    finally:
        # Closing the dedicated connection releases every input subscription.
        source.disconnect(source.conn)
