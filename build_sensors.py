from pathlib import Path
import hashlib
import subprocess
import zipfile
import os

out=Path('dist/Sensors')
out.mkdir(exist_ok=True,parents=True)
pkg=Path('build/LHM.zip')
if hashlib.sha256(pkg.read_bytes()).hexdigest()!='086d9f1b5a99e643edc2cfaaac16051685b551e4c5ac0b32a57c58c0e529c001':
    raise ValueError('Unexpected LibreHardwareMonitor archive')
with zipfile.ZipFile(pkg) as archive:
    for filename in archive.namelist():
        if filename.endswith('.dll') and '/' not in filename and not filename.startswith(('OxyPlot','Aga.','Microsoft.Win32.TaskScheduler')):
            archive.extract(filename,out)
    (out/'PulseSensors.exe.config').write_bytes(archive.read('LibreHardwareMonitor.exe.config'))
compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
subprocess.run([str(compiler),'/nologo','/optimize+','/platform:x64','/target:winexe',
                '/out:'+str(out/'PulseSensors.exe'),'/win32icon:Pulse.ico',
                '/reference:'+str(out/'LibreHardwareMonitorLib.dll'),'PulseSensors.cs'],check=True)
hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(out.iterdir())
        if p.suffix in ('.dll','.config','.exe')}
Path('sensor_hashes.py').write_text('FILES = '+repr(hashes)+'\n',encoding='utf-8')
