"""Detect Windows sensor prerequisites and launch only the packaged installers."""
from dataclasses import dataclass
from pathlib import Path
import os
import re
import sys

WIN = os.name == 'nt'
DRIVER_VERSION = '2.2.0'
DRIVER_HASH = '1f519a22e47187f70a1379a48ca604981c4fcf694f4e65b734aaa74a9fba3032'
DRIVER_FILE = 'Drivers/PawnIO_setup.exe'
SERVICE_FILE = 'PulseSensorSetup.exe'


def cpu_family(name, vendor='', identifier=''):
    """Identify processor families that use PawnIO in the bundled LibreHardwareMonitor."""
    model = name.casefold().replace('(r)','').replace('(tm)','')
    match = re.search(r'\bfamily\s+(\d+)',identifier,re.I)
    family = int(match[1]) if match else None
    if vendor in ('','AuthenticAMD'):
        for keyword,label in (('threadripper','AMD Threadripper'),('ryzen','AMD Ryzen'),
                              ('epyc','AMD EPYC')):
            if keyword in model:
                return label
        if vendor=='AuthenticAMD' and family in (15,16,17,18,20,21,22,23,25,26):
            return 'AMD'
    if vendor in ('','GenuineIntel'):
        if ('intel' in model and any(word in model for word in
                ('core','xeon','pentium','celeron','atom'))) or (
                vendor=='GenuineIntel' and family in (6,15,19)):
            return 'Intel'
    return ''


@dataclass(frozen=True)
class Detection:
    family: str = ''
    driver: str = 'absent'
    version: str = ''
    reader: str = 'absent'

    @property
    def older(self):
        if not re.fullmatch(r'\d+(?:\.\d+){2,3}',self.version):
            return False
        return tuple(map(int,self.version.split('.')[:3])) < tuple(map(int,DRIVER_VERSION.split('.')))

    def offer_driver(self, temperature):
        return bool(self.family and temperature is None and
                    (self.driver=='absent' or (self.driver!='disabled' and self.older)))

    def suggest_setup(self, temperature):
        return bool(self.family and temperature is None and
                    (self.driver!='installed' or self.older or self.reader!='installed'))


def _registry(path,name):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,path,0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            return winreg.QueryValueEx(key,name)[0]
    except OSError:
        return None


def detect(cpu_name):
    if not WIN:
        return Detection()
    from win_native import SERVICE
    cpu_key = r'HARDWARE\DESCRIPTION\System\CentralProcessor\0'
    vendor = _registry(cpu_key,'VendorIdentifier') or ''
    identifier = _registry(cpu_key,'Identifier') or ''
    family = cpu_family(cpu_name,vendor,identifier)
    def status(service):
        value = _registry('SYSTEM\\CurrentControlSet\\Services\\'+service,'Start')
        return 'absent' if value is None else 'disabled' if value==4 else 'installed'
    version = _registry(r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\PawnIO','DisplayVersion')
    return Detection(family,status('PawnIO'),str(version or ''),status(SERVICE))


def package_dir():
    if getattr(sys,'frozen',False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent/'dist'


def payload(kind):
    if kind=='driver':
        return package_dir()/DRIVER_FILE, DRIVER_HASH, ''
    if kind=='reader':
        from sensor_hashes import SETUP_SHA256
        return package_dir()/SERVICE_FILE, SETUP_SHA256, '/install'
    raise ValueError('Unknown setup component')


def install(kind):
    """Called on a worker only after a user chooses the specific setup action."""
    if not WIN:
        raise OSError('Windows setup is unavailable on this platform.')
    import pywintypes
    import win32api
    from win_payload import locked_file
    import win32event
    import win32process
    import pythoncom
    from win32com.shell import shell,shellcon
    from contextlib import closing

    path, expected, args = payload(kind)
    with locked_file(path,expected):
        if any(Path(str(path)+suffix).exists() for suffix in ('.config','.local','.manifest')):
            raise OSError('Unexpected setup overrides. Extract Pulse into a clean folder.')
        pythoncom.CoInitialize()
        try:
            try:
                result = shell.ShellExecuteEx(fMask=shellcon.SEE_MASK_NOCLOSEPROCESS,
                    lpVerb='runas',lpFile=str(path),lpParameters=args,
                    lpDirectory=win32api.GetSystemDirectory(),nShow=1 if kind=='driver' else 0)
            except pywintypes.error as exc:
                if exc.winerror==1223:
                    return 1223
                raise
            with closing(result['hProcess']) as process:
                win32event.WaitForSingleObject(process,win32event.INFINITE)
                return win32process.GetExitCodeProcess(process)
        finally:
            pythoncom.CoUninitialize()
