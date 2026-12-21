"""Rebuild the Windows application and assemble its portable distribution."""
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
from hashlib import sha256
import sys
import subprocess
import sensor_hashes
import build_driver
import win_fps

def fps_files():
    """Bundle the signed, unmodified console tool and its license as data."""
    license_file = win_fps.FOLDER/'LICENSE.txt'
    if sha256(license_file.read_bytes()).hexdigest()!='4c949341b1893c8c6ad82f7fb4eedf622cd1fd9c22a9af8f19b2dac19d1947b6':
        raise ValueError('PresentMon license mismatch')
    return win_fps.verified_tool(),license_file

root=Path('dist/Classic')
def build():
    options = [sys.executable,'-m','PyInstaller','--clean','--noconfirm','--onefile','--noupx',
               '--distpath',str(root),'--log-level','WARN',
               '--windowed','--name','Pulse','--icon','Pulse.ico']
    for path in fps_files():
        options += ['--add-data',str(path)+':vendor/PresentMon']
    compat = Path(sys.base_prefix)/'abi3t-compat'/'python3t.dll'
    if compat.exists():
        options += ['--add-binary',str(compat)+':.']
    subprocess.run(options+['pulse.py'],check=True)

def package():
    drivers = build_driver.verify(root)
    _,license_file = fps_files()
    notices = root/'THIRD-PARTY.txt'
    notices.write_bytes(Path('THIRD-PARTY.txt').read_bytes() +
        b'\n\nIntel PresentMon-2.6.1-x64.exe  (standalone console tool)\n'
        b'https://github.com/GameTechDev/PresentMon/releases/tag/v2.6.1\n\n'+
        license_file.read_bytes())
    if sha256((root/'PulseSensorSetup.exe').read_bytes()).hexdigest()!=sensor_hashes.SETUP_SHA256:
        raise ValueError('Sensor setup file mismatch')
    temp=root/'Pulse-Windows.tmp'
    with ZipFile(temp,'w',compression=ZIP_DEFLATED) as z:
        for name in ['Pulse.exe','PulseSensorSetup.exe','THIRD-PARTY.txt',*drivers]:
            z.write(root/name,'Pulse/'+name)
        for name,digest in sensor_hashes.FILES.items():
            helper=root/'Sensors'/name
            if sha256(helper.read_bytes()).hexdigest()!=digest:
                raise ValueError('Sensor file mismatch: '+name)
            z.write(helper,'Pulse/Sensors/'+name)
        z.write('README.md','Pulse/README.md')
        z.write('START-HERE.txt','Pulse/START-HERE.txt')
    with ZipFile(temp) as z:
        assert z.testzip() is None
        for file in ('Pulse.exe','PulseSensorSetup.exe',*drivers):
            assert z.read('Pulse/'+file)==(root/file).read_bytes()
    temp.replace(root/'Pulse-Windows.zip')
    print('Verified Windows package, setup and sensor helper files')

if __name__=='__main__':
    build()
    package()
