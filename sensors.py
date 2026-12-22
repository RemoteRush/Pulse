"""Cross-platform sampling. Missing values stay None all the way to the display."""
import ctypes as c
import logging
import os
import time
import psutil

WIN = os.name == 'nt'
if WIN:
    import win_native as native
else:
    import linux_native as native


def attempt(fn, *args, default=None, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception as e:
        logging.debug('%s: %s', fn, e)
        return default


class Nvidia:
    def __init__(self):
        self.lib = d = (c.WinDLL('nvml.dll', winmode=0x800) if WIN else
                        c.CDLL('libnvidia-ml.so.1'))
        if d.nvmlInit_v2():
            raise OSError
        n = c.c_uint()
        d.nvmlDeviceGetCount_v2(c.byref(n))
        self.cards = []
        for i in range(n.value):
            handle, name = c.c_void_p(), c.create_string_buffer(128)
            if not d.nvmlDeviceGetHandleByIndex_v2(i, c.byref(handle)):
                d.nvmlDeviceGetName(handle, name, len(name))
                self.cards.append((handle, name.value.decode(errors='replace') or 'NVIDIA GPU'))

    def read(self):
        for i, (handle, name) in enumerate(self.cards):
            load, temp = (c.c_uint*2)(), c.c_uint()
            a = self.lib.nvmlDeviceGetUtilizationRates(handle, c.byref(load))
            b = self.lib.nvmlDeviceGetTemperature(handle, 0, c.byref(temp))
            yield 'nv'+str(i), name, None if a else load[0], None if b else temp.value

    def close(self):
        self.lib.nvmlShutdown()


def rates(old, new):
    if not old or not new or new[0] <= old[0] or new[2] < old[2] or new[3] < old[3]:
        return None, None, None
    dt = new[0] - old[0]
    return (min(100., max(0., (new[1]-old[1])*100/dt)),
            (new[2]-old[2])/dt, (new[3]-old[3])/dt)


def cpu_sensor(rows):
    candidates = []
    for parent, _, kind, name, value in rows:
        if kind == 'Temperature' and 'cpu' in parent.lower() and 0 < value < 150:
            label = name.casefold()
            rank = 0 if 'package' in label or 'tctl' in label else (
                1 if 'tdie' in label and 'ccd' not in label else 2)
            candidates.append((rank, -value))
    return -min(candidates)[1] if candidates else None


def disk_sensor(rows, disk, model, unique):
    def normalized(text):
        return ' '.join(text.replace('\x00', '').casefold().split())
    candidates = []
    for parent, name, kind, label, value in rows:
        if kind != 'Temperature' or not 0 < value < 150:
            continue
        if not parent.lower().startswith(('/hdd/', '/ssd/', '/nvme/', '/storage/')):
            continue
        if any(word in label.casefold() for word in ('warning','critical','threshold','limit')):
            continue
        index_matches = disk == 'PhysicalDrive' + parent.split('/')[-1]
        if model and normalized(model) != normalized(name):
            continue
        if index_matches or (unique and model):
            primary = label.casefold() in ('temperature','composite temperature')
            candidates.append((not index_matches, not primary, value))
    return min(candidates)[2] if candidates else None


def extra_gpus(rows, cards):
    for parent, name, kind, label, value in rows:
        if 'gpu' not in parent.lower():
            continue
        match = next((card for card in cards if card['name'] == name), None)
        if match is None:
            match = dict(id=parent, name=name, load=None, temp=None)
            cards.append(match)
        if kind == 'Load' and label in ('GPU Core', 'GPU D3D 3D') and match['load'] is None:
            match['load'] = value
        if kind == 'Temperature' and label == 'GPU Core' and match['temp'] is None:
            match['temp'] = value


class Monitor:
    def __init__(self, *, allow_smart=True):
        self.allow_smart = allow_smart
        self.cpu = attempt(native.cpu_name, default='Processor')
        self.providers = list(filter(None, [attempt(Nvidia),
                                            attempt(native.Radeon) if WIN else None]))
        self.bridge = native.HardwareMonitor() if WIN else None
        self.refresh = 0
        self.thermal = 0
        self.disks = []
        self.last = {}
        self.temps = {}
        psutil.cpu_percent()

    def storage(self, now, rows):
        if now >= self.refresh:
            parts = attempt(psutil.disk_partitions, default=[])
            previous = {(disk,model) for disk,model,_,_ in self.disks}
            self.disks = attempt(lambda: list(native.volumes(parts)), default=self.disks)
            # Hotplug can reuse an OS disk number for a different device.
            self.last = {disk:self.last.get(disk) for disk,model,_,_ in self.disks
                         if (disk,model) in previous}
            self.temps.clear()
            self.refresh = now + 15
            self.thermal = 0
        result = []
        for disk, model, mounts, info in self.disks:
            perf = attempt(native.performance, disk, mounts)
            load, read, write = rates(self.last.get(disk), perf)
            self.last[disk] = perf
            if now >= self.thermal:
                if WIN or self.allow_smart:
                    self.temps[disk] = attempt(native.temperature, disk, info)
                else:
                    self.temps[disk] = attempt(native.temperature, disk, info, allow_smart=False)
            temp = self.temps.get(disk)
            if temp is None and rows:
                temp = disk_sensor(rows, disk, model, sum(d[1] == model for d in self.disks) == 1)
            capacity = []
            for mount in mounts:
                usage = attempt(psutil.disk_usage, mount)
                if usage and usage.total:
                    capacity.append(dict(label=mount.rstrip('\\'), used=usage.used,
                                         total=usage.total, percent=usage.percent))
            result.append(dict(id=disk, name=model or disk, volumes=capacity,
                               temp=temp, load=load, read=read, write=write))
        if now >= self.thermal:
            self.thermal = now + 5
        return sorted(result, key=lambda d: d['volumes'][0]['label'] if d['volumes'] else '~')

    def sample(self):
        now = time.monotonic()
        rows = attempt(self.bridge.read, now, default=[]) if WIN else []
        helper = attempt(native.helper_readings) if WIN else None
        if helper:
            rows = helper + rows
        temp = cpu_sensor(rows) if WIN else attempt(native.cpu_temperature)
        mem = psutil.virtual_memory()
        cards = []
        sources = [p.read for p in self.providers]
        if not WIN:
            sources.append(native.gpus)
        for fn in sources:
            for key, name, load, t in attempt(lambda: list(fn()), default=[]):
                cards.append(dict(id=key, name=name,
                                  load=load if load is not None and 0 <= load <= 100 else None,
                                  temp=t if t and 0 < t < 150 else None))
        extra_gpus(rows, cards)
        return dict(cpu=dict(id='cpu', name=self.cpu, load=psutil.cpu_percent(), temp=temp),
                    ram=dict(id='ram', load=mem.percent, used=mem.total-mem.available,
                             total=mem.total), gpus=cards, drives=self.storage(now, rows),
                    helper=helper is not None, time=time.time())

    def close(self):
        for provider in self.providers:
            attempt(provider.close)
