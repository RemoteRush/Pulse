"""Linux hardware discovery, using unprivileged procfs and sysfs reads."""
from pathlib import Path
import json
import re
import subprocess
import time

SYS = Path('/sys')


def read(path):
    try:
        return path.read_text(errors='replace').strip()
    except OSError:
        return ''


def number(path, scale=1):
    try:
        return int(read(path)) / scale
    except ValueError:
        return None


def cpu_name():
    for line in read(Path('/proc/cpuinfo')).splitlines():
        if line.startswith(('model name', 'Hardware')):
            return line.partition(':')[2].strip()
    return 'Processor'


def temp_at(directory):
    values = []
    for path in directory.glob('temp*_input'):
        label = read(path.with_name(path.name.replace('input', 'label'))).lower()
        value = number(path, 1000)
        if value is not None and 0 < value < 150:
            priority = 0 if label.startswith(('package', 'tdie', 'composite', 'edge')) else 1
            values.append((priority, -value))
    return -min(values)[1] if values else None


def cpu_temperature():
    readings = []
    for folder in (SYS / 'class/hwmon').glob('hwmon*'):
        if read(folder/'name') in ('k10temp', 'zenpower', 'coretemp', 'cpu_thermal',
                                   'x86_pkg_temp', 'cpu_thermal_zone', 'soc_thermal'):
            readings.append(temp_at(folder))
    if not any(readings):
        for folder in (SYS / 'class/thermal').glob('thermal_zone*'):
            if read(folder/'type').lower().startswith(('cpu', 'x86_pkg_temp', 'soc_thermal')):
                readings.append(number(folder/'temp', 1000))
    return max((v for v in readings if v and 0 < v < 150), default=None)


def gpus():
    for card in sorted((SYS/'class/drm').glob('card*')):
        if not re.fullmatch(r'card\d+', card.name):
            continue
        device = card/'device'
        vendor = read(device/'vendor')
        if vendor == '0x10de':
            continue  # handled by NVML
        driver = (device/'driver').resolve().name
        if not vendor and driver in ('driver', 'simple-framebuffer'):
            continue
        brand = {'0x1002': 'AMD Radeon', '0x8086': 'Intel Graphics'}.get(vendor, driver)
        name = read(device/'product_name') or f'{brand} · {card.name}'
        temp = next((temp_at(h) for h in (device/'hwmon').glob('hwmon*')), None)
        yield card.name, name, number(device/'gpu_busy_percent'), temp


def backing_disks(name, seen):
    if name in seen:
        return
    seen.add(name)
    node = SYS/'class/block'/name
    if (node/'partition').exists():
        yield node.resolve().parent.name
    elif (node/'slaves').is_dir() and any((node/'slaves').iterdir()):
        for child in (node/'slaves').iterdir():
            yield from backing_disks(child.name, seen)
    else:
        yield name


def volumes(parts):
    mounts = {}
    for p in parts:
        if p.device.startswith('/dev/'):
            for disk in backing_disks(Path(p.device).resolve().name, set()):
                mounts.setdefault(disk, []).append(p.mountpoint)
    for node in sorted((SYS/'block').glob('*')):
        if not (node/'device').exists() or node.name.startswith(('sr', 'fd')):
            continue
        name = read(node/'device/model') or read(node/'device/name')
        folders = list((node/'device/hwmon').glob('hwmon*'))
        # drivetemp hwmon devices can be registered on the SCSI parent.
        target = (node/'device').resolve()
        if not folders:
            folders = [h for h in (SYS/'class/hwmon').glob('hwmon*')
                       if (h/'device').resolve() == target]
        yield node.name, name, mounts.get(node.name, []), folders


def temperature(disk, folders, *, allow_smart=True):
    value = next((v for v in map(temp_at, folders) if v is not None), None)
    if value is not None or not allow_smart:
        return value
    # Optional fallback for drives without a kernel hwmon sensor. Never use sudo.
    for tool in ('/usr/sbin/smartctl', '/usr/bin/smartctl'):
        if Path(tool).is_file() and Path('/dev',disk).is_block_device():
            try:
                output = subprocess.run([tool,'-j','-n','standby','-A','/dev/'+disk],
                                        capture_output=True,timeout=2).stdout
                current = json.loads(output).get('temperature',{}).get('current')
                if isinstance(current,(int,float)) and 0 < current < 150:
                    return current
            except (OSError,ValueError,subprocess.TimeoutExpired):
                return None


def performance(disk, mounts):
    fields = read(SYS/'block'/disk/'stat').split()
    if len(fields) >= 10:
        return time.monotonic(), int(fields[9])/1000, int(fields[2])*512, int(fields[6])*512
