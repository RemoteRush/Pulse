"""Read FPS through Intel's installed PresentMon service using its public SDK."""
import ctypes as c
from functools import lru_cache
import math
from pathlib import Path

P, U, I = c.c_void_p, c.c_uint32, c.c_int
# PresentMonAPI.h v2.6.1. One average of the game's presented FPS per swap chain.
PRESENTED_FPS = 12
AVERAGE = 1
CHAINS = 16
PIPE = r'\\.\pipe\sharedpresentmonsvcnamedpipe'


class QueryElement(c.Structure):
    _fields_ = [('metric',I), ('stat',I), ('device',U), ('index',U),
                ('offset',c.c_uint64), ('size',c.c_uint64)]


def service_library():
    # Use the system's Program Files location and only the official installation
    # directories. Never resolve middleware from PATH, the game or Pulse's folder.
    folder = c.create_unicode_buffer(260)
    if c.windll.shell32.SHGetFolderPathW(None,0x26,None,0,folder)!=0:
        return None
    root = Path(folder.value)/'Intel'
    for name in ('PresentMonSharedService','PresentMon'):
        dll = root/name/'PresentMonAPI2.dll'
        if dll.is_file() and dll.resolve()==dll:
            return dll
    return None


@lru_cache(maxsize=2)
def api(path):
    dll = c.CDLL(str(path),winmode=0x100 | 0x800)
    methods = {
        'pmOpenSession': (c.POINTER(P),),
        'pmCloseSession': (P,),
        'pmStartTrackingProcess': (P,U),
        'pmStopTrackingProcess': (P,U),
        'pmRegisterDynamicQuery': (P,c.POINTER(P),c.POINTER(QueryElement),c.c_uint64,c.c_double,c.c_double),
        'pmFreeDynamicQuery': (P,),
        'pmPollDynamicQuery': (P,U,P,c.POINTER(U)),
    }
    for name,args in methods.items():
        fn = getattr(dll,name)
        fn.argtypes,fn.restype = args,I
    return dll


def checked(result,operation):
    if result:
        raise OSError(f'PresentMon service {operation} failed (status {result}).')


def pick_fps(values,count):
    if not 0<=count<=len(values):
        raise OSError('PresentMon service reported an invalid number of swap chains.')
    rates = [v for v in values[:count] if math.isfinite(v) and 0<v<10000]
    return max(1,round(max(rates))) if rates else None


def track(pid, stop, publish, foreground):
    """Return False when the official service is unavailable or has no frames."""
    if not c.windll.kernel32.WaitNamedPipeW(PIPE,1):
        return False
    path = service_library()
    if path is None:
        return False
    dll = api(path)
    session,query = P(),P()
    checked(dll.pmOpenSession(c.byref(session)),'connection')
    tracking = False
    received = False
    try:
        checked(dll.pmStartTrackingProcess(session,pid),'tracking')
        tracking = True
        element = QueryElement(PRESENTED_FPS,AVERAGE,0,0,0,0)
        checked(dll.pmRegisterDynamicQuery(session,c.byref(query),c.byref(element),1,1000.,0.),'query')
        if (element.offset,element.size)!=(0,8):
            raise OSError('Unexpected PresentMon FPS data layout.')
        data = (c.c_double*CHAINS)()
        empty = 0
        while not stop.wait(.25) and foreground()==pid:
            count = U(CHAINS)
            checked(dll.pmPollDynamicQuery(query,pid,data,c.byref(count)),'read')
            value = pick_fps(data,count.value)
            if value is None:
                empty += 1
            else:
                received = True
                empty = 0
            publish(value)
            if empty>=24:
                return False
        return received or stop.is_set()
    finally:
        if query:
            dll.pmFreeDynamicQuery(query)
        if tracking:
            dll.pmStopTrackingProcess(session,pid)
        dll.pmCloseSession(session)
        publish(None)
