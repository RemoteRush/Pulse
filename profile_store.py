"""Small, bounded profile files. Group secrets never fall back to plaintext on Windows."""
import base64
import json
import os
import stat
import tempfile

WIN = os.name=='nt'
MAX_PROFILE = 128*1024
ENTROPY = b'PulseMonitor:group:v1'


def _indirect(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info,'st_file_attributes',0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _check_folder(folder):
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or _indirect(info):
        raise OSError('Pulse profile must be a regular folder.')
    if not WIN and (info.st_uid!=os.geteuid() or info.st_mode & 0o022):
        raise PermissionError('Only your user should be able to modify the Pulse profile.')


def read_json(path,private=False):
    _check_folder(path.parent)
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or _indirect(before) or before.st_nlink!=1:
        raise OSError('Expected a regular Pulse profile file.')
    flags = os.O_RDONLY | getattr(os,'O_NOFOLLOW',0) | getattr(os,'O_BINARY',0)
    with os.fdopen(os.open(path,flags),'rb') as source:
        info = os.fstat(source.fileno())
        if not os.path.samestat(info,before) or not stat.S_ISREG(info.st_mode):
            raise OSError('Profile file changed during open.')
        if not WIN and (info.st_uid!=os.geteuid() or (private and info.st_mode & 0o077)):
            raise PermissionError('Group preferences must be private to your account.')
        data = source.read(MAX_PROFILE+1)
    if len(data)>MAX_PROFILE:
        raise ValueError('Pulse profile file is too large.')
    return json.loads(data.decode('utf-8'))


def write_json(path,value):
    data = json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()
    write_bytes(path,data)


def write_bytes(path,data):
    """Replace the file atomically, creating only a new owner-private temporary."""
    if len(data)>MAX_PROFILE:
        raise ValueError('Pulse profile file is too large.')
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    _check_folder(path.parent)
    fd,temp = tempfile.mkstemp(prefix='.pulse-',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp,path)
    finally:
        try:
            os.unlink(temp)
        except FileNotFoundError:
            pass


def _dpapi(data,protect):
    import pywintypes
    import win32crypt
    try:
        # UI_FORBIDDEN, current user. No machine-wide or interactive fallback.
        if protect:
            return win32crypt.CryptProtectData(data,'Pulse Command Center',ENTROPY,None,None,1)
        return win32crypt.CryptUnprotectData(data,ENTROPY,None,None,1)[1]
    except pywintypes.error as exc:
        raise OSError('Could not access Pulse membership with this Windows account.') from exc


def save_group(path,state):
    if WIN:
        raw = json.dumps(state,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()
        state = {'windows_dpapi':base64.b64encode(_dpapi(raw,True)).decode('ascii')}
    write_json(path,state)


def load_group(path):
    state = read_json(path,private=True)
    if WIN and isinstance(state,dict) and 'windows_dpapi' in state:
        data = base64.b64decode(state['windows_dpapi'],validate=True)
        return json.loads(_dpapi(data,False).decode('utf-8')),False
    # An existing 1.4 file is migrated only after the full schema is checked.
    return state,WIN
