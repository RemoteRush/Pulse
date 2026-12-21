"""Validate packaged Windows tools through handles that deny writes and replacement."""
from contextlib import closing, contextmanager, ExitStack
import hashlib
from pathlib import Path
import stat


@contextmanager
def locked_file(path,expected):
    import pywintypes
    import win32con
    import win32file
    path = Path(path)
    if not path.is_absolute() or path.drive.startswith('\\') or not path.is_file():
        raise OSError(f'{path.name} is missing or is not a local file. Extract the entire ZIP.')
    try:
        with closing(win32file.CreateFile(str(path),win32con.GENERIC_READ,win32con.FILE_SHARE_READ,
                     None,win32con.OPEN_EXISTING,win32file.FILE_FLAG_OPEN_REPARSE_POINT,None)) as handle:
            name = win32file.GetFinalPathNameByHandle(handle,0).removeprefix('\\\\?\\')
            attrs = win32file.GetFileAttributes(str(path))
            size = win32file.GetFileSize(handle)
            if (Path(name)!=path or attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    or not 0<size<32*1024**2):
                raise OSError('Unexpected tool path or size. Extract the original Windows ZIP.')
            digest = hashlib.sha256()
            while size:
                _,chunk = win32file.ReadFile(handle,min(size,256*1024))
                if not chunk:
                    raise OSError('Incomplete tool file.')
                digest.update(chunk)
                size -= len(chunk)
            if digest.hexdigest()!=expected:
                raise OSError(f'{path.name} failed verification. Extract the original Windows ZIP.')
            yield path
    except pywintypes.error as exc:
        raise OSError(f'Windows could not verify or start {path.name}.') from exc


@contextmanager
def sensor_files(folder,files):
    """Keep every reviewed file locked until the elevated reader has exited."""
    with ExitStack() as stack:
        for name,digest in files.items():
            stack.enter_context(locked_file(folder/name,digest))
        if {p.name for p in folder.iterdir()}!=set(files):
            raise OSError('Unexpected content in Sensors. Extract Pulse into a clean folder.')
        yield
