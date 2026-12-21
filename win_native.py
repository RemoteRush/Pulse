"""Read-only Windows hardware queries. No service or driver installation."""
import ctypes as c
import os
import struct
import time
import winreg

P = c.c_void_p
k = c.WinDLL('kernel32', use_last_error=True)
k.CreateFileW.restype = P


class _RawCounter(c.Structure):
    _fields_ = [('status', c.c_uint), ('timestamp', c.c_uint*2),
                ('first', c.c_longlong), ('second', c.c_longlong), ('count', c.c_uint)]


class _CounterItem(c.Structure):
    _fields_ = [('name', c.c_wchar_p), ('raw', _RawCounter)]


class ProcessCounters:
    """Read all processes in a single performance snapshot, including duplicate names."""
    names = ('ID Process', '% Processor Time', 'Working Set', 'IO Read Bytes/sec',
             'IO Write Bytes/sec', 'Elapsed Time')

    def __init__(self):
        import pywintypes
        import win32pdh
        self.pdh = win32pdh
        self.array = c.WinDLL('pdh.dll', winmode=0x800).PdhGetRawCounterArrayW
        self.query = self.pdh.OpenQuery()
        try:
            self.handles = [self.pdh.AddEnglishCounter(self.query, '\\Process(*)\\'+name)
                            for name in self.names]
        except Exception:
            self.close()
            raise

    def read(self, handle):
        size, count = c.c_uint(), c.c_uint()
        args = P(int(handle)), c.byref(size), c.byref(count)
        if (self.array(*args, None) & 0xffffffff) != 0x800007d2:  # PDH_MORE_DATA
            raise OSError('Process counters unavailable')
        buf = c.create_string_buffer(size.value)
        if self.array(*args, buf) or count.value * c.sizeof(_CounterItem) > len(buf):
            raise OSError('Incomplete process counters')
        return [(item.name, item.raw.first if item.raw.status <= 1 else None)
                for item in (_CounterItem * count.value).from_buffer(buf)]

    def sample(self):
        self.pdh.CollectQueryData(self.query)
        columns = [self.read(h) for h in self.handles]
        if not columns[0] or any(len(col) != len(columns[0]) for col in columns):
            raise OSError('Mismatched process counters')
        result = []
        for group in zip(*columns):
            name = group[0][0]
            if not name or any(entry[0] != name for entry in group):
                raise OSError('Mismatched process names')
            pid, ticks, ram, read, write, created = (entry[1] for entry in group)
            if pid and pid > 0:
                result.append((pid, name, created, ticks / 1e7 if ticks is not None else None,
                               ram, read, write))
        return result

    def close(self):
        self.pdh.CloseQuery(self.query)


def query(path, code, data=b'', access=0):
    h = k.CreateFileW('\\\\.\\' + path, access, 3, None, 3, 0, None)
    if h == P(-1).value:
        return
    out = c.create_string_buffer(4096)
    size = c.c_uint()
    try:
        if k.DeviceIoControl(P(h), code, data, len(data), out, len(out),
                             c.byref(size), None):
            return out.raw[:size.value]
    finally:
        k.CloseHandle(P(h))


def prop(disk, idx, extra=b''):
    return query(disk, 0x2d1400, struct.pack('<II', idx, 0) + extra.ljust(4, b'\0'))


def cpu_name():
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                        r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as key:
        return winreg.QueryValueEx(key, 'ProcessorNameString')[0].strip()


def smart_temp(data):
    # SENDCMDOUTPARAMS header followed by ATA SMART READ DATA.
    if data and len(data) >= 528:
        for attr in (194, 190):
            for i in range(18, 378, 12):
                if data[i] == attr and 0 < data[i + 5] < 125:
                    return data[i + 5]


def temperature(disk, bus):
    desc = prop(disk, 52)  # StorageDeviceTemperatureProperty
    if desc and len(desc) >= 28 and desc[12:14] != b'\0\0':
        temp = struct.unpack_from('<h', desc, 26)[0]
        if 0 < temp < 150:
            return temp
    if bus == 17:  # NVMe SMART / Health Information log, composite Kelvin
        data = prop(disk, 50, struct.pack('<10I', 3, 2, 2, 0, 40, 512, 0, 0, 0, 0))
        if data and len(data) >= 51:
            temp = struct.unpack_from('<H', data, 49)[0] - 273
            if 0 < temp < 150:
                return temp
    if bus in (3, 11) and c.windll.shell32.IsUserAnAdmin():
        # The legacy SMART interface requires a privileged handle even for reads.
        idx = int(disk[13:])
        params = struct.pack('<I8BB19x', 512, 0xd0, 1, 1, 0x4f, 0xc2,
                             0xa0 | ((idx & 1) << 4), 0xb0, 0, idx & 255)
        return smart_temp(query(disk, 0x7c088, params, 0xc0000000))


def volumes(parts):
    result = {}
    for p in parts:
        if 'fixed' not in p.opts and 'removable' not in p.opts:
            continue
        vol = p.mountpoint.rstrip('\\')
        ext = query(vol, 0x560000)
        if ext and len(ext) >= 12 and struct.unpack_from('I', ext)[0] == 1:
            disk = 'PhysicalDrive' + str(struct.unpack_from('I', ext, 8)[0])
        else:
            disk = vol
        result.setdefault(disk, []).append(p.mountpoint)
    # Include physical disks without an assigned drive letter.
    names = c.create_unicode_buffer(65536)
    length = k.QueryDosDeviceW(None, names, len(names))
    for disk in names[:length].split('\0'):
        if (disk.startswith('PhysicalDrive') and disk[13:].isdigit()
                and disk not in result and prop(disk, 0)):
            result[disk] = []
    for disk, mounts in result.items():
        desc = prop(disk, 0) or b''
        name, bus = '', 0
        if disk.startswith('PhysicalDrive') and len(desc) >= 32:
            offset = struct.unpack_from('I', desc, 16)[0]
            bus = struct.unpack_from('I', desc, 28)[0]
            if offset:
                name = desc[offset:].split(b'\0')[0].decode(errors='replace').strip()
        yield disk, name, mounts, bus


def performance(disk, mounts):
    perf = query(disk, 0x70020)
    if not perf and mounts:
        perf = query(mounts[0].rstrip('\\'), 0x70020)
    if perf and len(perf) >= 64:
        read, write, _, _, idle, now = struct.unpack_from('<5q16xq', perf)
        return now / 1e7, (now - idle) / 1e7, read, write


class Radeon:
    """AMD Display Library PMLog. Hold the allocator alive with the context."""
    def __init__(self):
        self.dll = d = c.WinDLL('atiadlxx.dll', winmode=0x800)
        crt = c.CDLL('msvcrt')
        crt.malloc.restype = P
        self.alloc = c.WINFUNCTYPE(P, c.c_int)(crt.malloc)
        self.ctx = h = P()
        if d.ADL2_Main_Control_Create(self.alloc, 1, c.byref(h)):
            raise OSError
        n = c.c_int()
        d.ADL2_Adapter_NumberOfAdapters_Get(h, c.byref(n))
        buf = c.create_string_buffer(1572 * n.value)
        self.cards = {}
        if d.ADL2_Adapter_AdapterInfo_Get(h, buf, len(buf)):
            raise OSError
        for j in range(n.value):
            a = buf.raw[1572*j:1572*j+1572]
            idx = struct.unpack_from('i', a, 4)[0]
            bus, dev, func, vendor = struct.unpack_from('4i', a, 264)
            if vendor in (1002, 0x1002):
                name = a[280:536].split(b'\0')[0].decode(errors='replace')
                self.cards.setdefault((bus, dev, func), (idx, name))

    def read(self):
        for key, (i, name) in sorted(self.cards.items()):
            b = (c.c_int * 513)()
            b[0] = c.sizeof(b)
            metrics = {}
            if not self.dll.ADL2_New_QueryPMLogData_Get(self.ctx, i, c.byref(b)):
                metrics = {j: b[2*j+2] for j in range(256) if b[2*j+1]}
            yield str(key), name, metrics.get(19), metrics.get(8, metrics.get(28))

    def close(self):
        self.dll.ADL2_Main_Control_Destroy(self.ctx)

class HardwareMonitor:
    """Optional Libre/Open Hardware Monitor bridge. Connect only when running."""
    def __init__(self):
        self.service = None
        self.check_after = 0

    def read(self, now):
        import psutil
        if self.service is None and now < self.check_after:
            return []
        try:
            if self.service is None:
                self.check_after = now + 15
                names = {p.info['name'].lower() for p in psutil.process_iter(['name'])
                         if p.info['name']}
                for service in ('LibreHardwareMonitor', 'OpenHardwareMonitor'):
                    if service.lower() + '.exe' in names:
                        import pythoncom
                        import win32com.client
                        pythoncom.CoInitialize()
                        locator = win32com.client.Dispatch('WbemScripting.SWbemLocator')
                        self.service = locator.ConnectServer('.', 'root\\' + service)
                        break
            if self.service:
                hardware = {str(h.Identifier): str(h.Name) for h in
                            self.service.ExecQuery('SELECT Identifier,Name FROM Hardware')}
                return [(str(s.Parent), hardware.get(str(s.Parent), ''), str(s.SensorType),
                         str(s.Name), float(s.Value)) for s in self.service.ExecQuery(
                    "SELECT Parent,Name,SensorType,Value FROM Sensor WHERE "
                    "SensorType='Temperature' OR SensorType='Load'") if s.Value is not None]
        except Exception:
            self.service = None
            self.check_after = now + 15
        return []

SERVICE = 'PulseThermalReader'
PREFIX = 'Global\\PulseThermalReader.v1.'
_next_start = 0


def service_installed():
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            'SYSTEM\\CurrentControlSet\\Services\\' + SERVICE) as key:
            return winreg.QueryValueEx(key, 'Start')[0] != 4
    except OSError:
        return False


def request_service():
    """Request only SERVICE_START, never permission to change the service."""
    global _next_start
    now = time.monotonic()
    if now < _next_start:
        return
    _next_start = now + 10
    scm = c.WinDLL('advapi32', use_last_error=True)
    scm.OpenSCManagerW.restype = scm.OpenServiceW.restype = P
    manager = scm.OpenSCManagerW(None, None, 1)
    if not manager:
        return
    try:
        service = scm.OpenServiceW(P(manager), SERVICE, 0x10)
        if service:
            try:
                if scm.StartServiceW(P(service), 0, None):
                    _next_start = now + 3
            finally:
                scm.CloseServiceHandle(P(service))
    finally:
        scm.CloseServiceHandle(P(manager))


def helper_readings():
    """Use the optional demand-start service, or a manually approved helper."""
    rows = mapped_readings('Local\\PulseReadings-' + str(os.getpid()))
    if rows is not None or not service_installed():
        return rows
    k.OpenEventW.restype = P
    event = k.OpenEventW(2, False, PREFIX + 'Active')
    if not event:
        request_service()
        return None
    try:
        k.SetEvent(P(event))
    finally:
        k.CloseHandle(P(event))
    return mapped_readings(PREFIX + 'Temperatures')


def mapped_readings(mapping):
    """Open an existing snapshot strictly read-only."""
    k.OpenFileMappingW.restype = k.MapViewOfFile.restype = P
    handle = k.OpenFileMappingW(4, False, mapping)
    if not handle:
        return None
    try:
        ptr = k.MapViewOfFile(P(handle), 4, 0, 0, 65536)
        if not ptr:
            return None
        try:
            for _ in range(3):
                seq, size = struct.unpack('<II', c.string_at(ptr,8))
                if not seq or seq % 2 or size > 65528:
                    continue
                raw = c.string_at(ptr+8, size)
                if seq != c.c_uint.from_address(ptr).value:
                    continue
                result = []
                for line in raw.decode('utf-8', errors='replace').splitlines():
                    fields = line.split('\t')
                    if len(fields) == 5:
                        try:
                            result.append((*fields[:4],float(fields[4])))
                        except ValueError:
                            continue
                return result
            return []
        finally:
            k.UnmapViewOfFile(P(ptr))
    finally:
        k.CloseHandle(P(handle))


def start_helper():
    """Explicit, per-session consent. Only the optional helper requests UAC."""
    from contextlib import ExitStack, closing
    import threading
    import pywintypes
    import pythoncom
    import win32api
    import win32event
    from win32com.shell import shell,shellcon
    import sensor_hashes
    import sensor_setup
    from win_payload import sensor_files
    folder = sensor_setup.package_dir()/'Sensors'
    def wait_for_reader(locks,process):
        with locks, closing(process):
            win32event.WaitForSingleObject(process,win32event.INFINITE)
    with ExitStack() as locks:
        locks.enter_context(sensor_files(folder,sensor_hashes.FILES))
        pythoncom.CoInitialize()
        try:
            result = shell.ShellExecuteEx(fMask=shellcon.SEE_MASK_NOCLOSEPROCESS,
                lpVerb='runas',lpFile=str(folder/'PulseSensors.exe'),lpParameters=str(os.getpid()),
                lpDirectory=win32api.GetSystemDirectory(),nShow=0)
        except pywintypes.error as exc:
            if exc.winerror==1223:
                return False
            raise OSError('Windows could not start the temperature reader.') from exc
        finally:
            pythoncom.CoUninitialize()
        threading.Thread(target=wait_for_reader,args=(locks.pop_all(),result['hProcess']),
                         name='Pulse reader lifetime',daemon=True).start()
        return True
