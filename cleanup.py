"""Local, opt-in cleanup. A scan produces immutable individual file snapshots."""
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import os
import stat
import time

WIN = os.name == 'nt'
if WIN:
    import ctypes
    import pywintypes
    import win32api
    import win32con
    import win32file
    import win32security
    import win32timezone  # Loaded dynamically by GetFileInformationByHandle in a frozen build.
    FILE_ERRORS = (OSError, pywintypes.error)
else:
    import fcntl
    FILE_ERRORS = (OSError,)

DAY = 86400
MAX_FILES = 10000


@dataclass(frozen=True)
class Rule:
    key: str
    name: str
    days: int
    extensions: tuple
    roots: tuple


def rules():
    """Only immediate children of these exact directories are considered."""
    home = Path.home()
    if WIN:
        local = Path(os.environ.get('LOCALAPPDATA', home/'AppData'/'Local'))
        temp = (local/'Temp',)
        dumps = (local/'CrashDumps',
                 local/'Google/Chrome/User Data/Crashpad/reports',
                 local/'Microsoft/Edge/User Data/Crashpad/reports')
    else:
        cache = Path(os.environ.get('XDG_CACHE_HOME', home/'.cache'))
        config = Path(os.environ.get('XDG_CONFIG_HOME', home/'.config'))
        temp = (Path('/tmp'),) if os.geteuid() else ()
        dumps = tuple(config/app/'Crash Reports/completed' for app in
                      ('chromium', 'google-chrome', 'discord'))
    result = [
        Rule('temp', 'Temporary files', 7, ('.tmp', '.temp'), temp),
        Rule('logs', 'Temporary logs', 30, ('.log', '.log.old'), temp),
        Rule('dumps', 'Crash reports', 30, ('.dmp', '.mdmp'), dumps),
    ]
    if not WIN:
        sizes = ('normal', 'large', 'x-large', 'xx-large')
        result.append(Rule('thumbs', 'Cached thumbnails', 30, ('.png',),
                           tuple(cache/'thumbnails'/size for size in sizes)))
    return result


@dataclass(frozen=True)
class File:
    kind: str
    path: Path
    size: int
    modified: int
    identity: tuple


@dataclass(frozen=True)
class Scan:
    files: tuple
    skipped: int
    limited: bool


def _link(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _directory(root):
    if (not root.is_absolute() or '..' in root.parts or root == root.parent
            or (WIN and root.drive.startswith('\\'))):
        return None
    for parent in reversed((root, *root.parents)):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or _link(info):
            return None
    return info.st_dev, info.st_ino


def _matches(rule, path):
    return (path.parent in rule.roots and path.name.casefold().endswith(rule.extensions)
            and not path.name.startswith('.') and ':' not in path.name
            and str(path).isprintable())


def _snapshot(rule, path, directory, info, now):
    if (not stat.S_ISREG(info.st_mode) or _link(info) or info.st_nlink != 1
            or info.st_mtime_ns > (now - rule.days * DAY) * 10**9
            or not info.st_mode & stat.S_IWUSR):
        return None
    if WIN:
        if info.st_file_attributes & (stat.FILE_ATTRIBUTE_SYSTEM | stat.FILE_ATTRIBUTE_HIDDEN
                                      | stat.FILE_ATTRIBUTE_OFFLINE):
            return None
    elif info.st_uid != os.geteuid() or info.st_mode & 0o111:
        return None
    return File(rule.key, path, info.st_size, info.st_mtime_ns,
                (directory, info.st_dev, info.st_ino, info.st_ctime_ns))


def _windows_file(item, delete):
    """Check ownership and identity on the handle used for disposition."""
    access = win32con.READ_CONTROL | 0x80  # FILE_READ_ATTRIBUTES
    if delete:
        access |= win32con.DELETE
    with closing(win32file.CreateFile(str(item.path), access, 0 if delete else 7,
                 None, win32con.OPEN_EXISTING, win32file.FILE_FLAG_OPEN_REPARSE_POINT, None)) as h:
        name = win32file.GetFinalPathNameByHandle(h, 0).removeprefix('\\\\?\\')
        if Path(name) != item.path:
            return False
        security = win32security
        owner = security.GetSecurityInfo(h, security.SE_FILE_OBJECT,
                                        security.OWNER_SECURITY_INFORMATION).GetSecurityDescriptorOwner()
        with closing(security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)) as token:
            if owner != security.GetTokenInformation(token, security.TokenUser)[0]:
                return False
        attrs, _, _, _, _, high, low, links, idx_hi, idx_lo = win32file.GetFileInformationByHandle(h)
        if (attrs & (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_DIRECTORY)
                or links != 1 or high << 32 | low != item.size
                or idx_hi << 32 | idx_lo != item.identity[2]):
            return False
        if delete:
            # A path replacement after review must never redirect deletion.
            info = item.path.lstat()
            if (info.st_mtime_ns != item.modified or info.st_ctime_ns != item.identity[3]
                    or info.st_ino != item.identity[2] or info.st_dev != item.identity[1]):
                return False
            flag = ctypes.c_ubyte(1)
            if not ctypes.windll.kernel32.SetFileInformationByHandle(
                    ctypes.c_void_p(int(h)), 4, ctypes.byref(flag), ctypes.sizeof(flag)):
                raise ctypes.WinError()
        return True


def scan(cancel=None):
    files, skipped = [], 0
    now = time.time()
    by_root = {}
    for rule in rules():
        for root in rule.roots:
            by_root.setdefault(root, []).append(rule)
    for root, candidates in by_root.items():
        try:
            directory = _directory(root)
            if not directory:
                skipped += 1
                continue
            with os.scandir(root) as entries:
                for entry in entries:
                    if len(files) >= MAX_FILES or (cancel and cancel.is_set()):
                        return Scan(tuple(files), skipped, True)
                    path = root / entry.name
                    rule = next((r for r in candidates if _matches(r, path)), None)
                    if not rule:
                        continue
                    try:
                        item = _snapshot(rule, path, directory, path.lstat(), now)
                        if item and (not WIN or _windows_file(item, False)):
                            files.append(item)
                    except FILE_ERRORS:
                        skipped += 1
        except FileNotFoundError:
            continue
        except FILE_ERRORS:
            skipped += 1
    files.sort(key=lambda item: (item.kind, -item.size, str(item.path)))
    return Scan(tuple(files), skipped, False)


def in_use(files):
    """Linux advisory locks alone do not catch ordinary files left open by apps."""
    if WIN or not files:
        return set()  # Windows requests an exclusive handle during deletion.
    paths = {str(f.path) for f in files}
    busy = set()
    try:
        processes = os.listdir('/proc')
    except OSError:
        return paths
    for pid in processes:
        if not pid.isdecimal():
            continue
        root = Path('/proc',pid)
        try:
            if root.stat().st_uid != os.geteuid():
                continue
            with os.scandir(root/'fd') as entries:
                for entry in entries:
                    try:
                        path = os.readlink(entry.path)
                        if path in paths:
                            busy.add(path)
                    except OSError:
                        continue
        except OSError:
            continue
    return busy


def remove(item):
    """Delete exactly one confirmed file, or return the reason for skipping it."""
    rule = next((r for r in rules() if r.key == item.kind and _matches(r, item.path)), None)
    if not rule:
        return 'Outside cleanup folders'
    try:
        root = item.path.parent
        directory = _directory(root)
        if not directory or directory != item.identity[0]:
            return 'Folder changed'
        if WIN:
            current = _snapshot(rule, item.path, directory, item.path.lstat(), time.time())
            if item != current or not _windows_file(item, True):
                return 'File changed or protected'
        else:
            parent = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                folder = os.fstat(parent)
                if directory != (folder.st_dev, folder.st_ino):
                    return 'Folder changed'
                name = item.path.name
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    info = os.fstat(fd)
                    if (item != _snapshot(rule, item.path, directory, info, time.time())
                            or not os.path.samestat(info, os.stat(name, dir_fd=parent, follow_symlinks=False))):
                        return 'File changed or protected'
                    os.unlink(name, dir_fd=parent)
                finally:
                    os.close(fd)
            finally:
                os.close(parent)
    except FILE_ERRORS:
        return 'Missing, locked or inaccessible'
    return None
