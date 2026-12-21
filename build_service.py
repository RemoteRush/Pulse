from pathlib import Path
import os, subprocess, hashlib
import sensor_hashes

csc=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
common=[str(csc),'/nologo','/optimize+','/platform:x64','/reference:System.ServiceProcess.dll','/win32icon:Pulse.ico']
Path('build').mkdir(exist_ok=True)
dlls=[]
for name,sha in sensor_hashes.FILES.items():
    path=Path('dist/Sensors')/name
    assert hashlib.sha256(path.read_bytes()).hexdigest()==sha
    if name.endswith('.dll'):
        dlls.append('/resource:'+str(path)+','+name)
subprocess.run(common+['/target:winexe','/out:build/PulseThermalService.exe',
    '/main:PulseThermalService','/reference:dist/Sensors/LibreHardwareMonitorLib.dll',
    'PulseSensors.cs','PulseThermalService.cs'],check=True)
subprocess.run(common+['/out:dist/PulseSensorSetup.exe',
    '/resource:build/PulseThermalService.exe,PulseThermalService.exe',
    '/resource:dist/Sensors/PulseSensors.exe.config,PulseThermalService.exe.config',
    *dlls,'ThermalSetup.cs'],check=True)
setup_hash = hashlib.sha256(Path('dist/PulseSensorSetup.exe').read_bytes()).hexdigest()
Path('sensor_hashes.py').write_text('FILES = '+repr(sensor_hashes.FILES)+'\nSETUP_SHA256 = '+
                                   repr(setup_hash)+'\n',encoding='utf-8')
