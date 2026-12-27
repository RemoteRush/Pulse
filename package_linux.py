"""Build a portable source archive and a no-postinstall Debian desktop package."""
import io
from pathlib import Path
import tarfile
import gzip
from dashboard import icon,MINT
from desktop import VERSION

DIST=Path('dist')
DEPENDENCIES = (b'Depends: python3 (>= 3.10), python3-tk, python3-psutil, python3-cryptography, '
                b'python3-pil.imagetk, fonts-dejavu-core, libgtk-3-0 | libgtk-3-0t64, '
                b'libayatana-appindicator3-1 | libappindicator3-1, libx11-6, libxext6, '
                b'libxcb1, libxcb-present0, libxinerama1')
runtime=['pulse.py','sensors.py','dashboard.py','linux_native.py','mesh.py','group_ui.py','profile_store.py',
         'desktop.py','linux_tray.py','optimizer.py','optimizer_view.py','processes.py','cleanup.py',
         'sensor_setup.py','setup_guide.py','games.py','overlay.py','linux_overlay.py','fps.py','linux_fps.py',
         'session_history.py','session_view.py','activity.py','linux_docker.py']
source=runtime+['win_native.py','win_payload.py','win_fps.py','presentmon_service.py','test_desktop.py','test_optimizer.py','test_mesh.py','test_group_ui.py',
        'requirements.txt','test_pulse.py','test_features.py','test_fps.py','README.md','START-HERE.txt',
        'package_linux.py','pulse-monitor.desktop']

def file(name):
    return Path(name).read_bytes().replace(b'\r\n',b'\n')

def tar(files):
    out=io.BytesIO()
    with tarfile.open(fileobj=out,mode='w') as archive:
        parents=set()
        for path,raw,mode in files:
            # dpkg requires the payload to declare missing directories before
            # installing files into them, including the app and icon folders.
            if path.startswith('./usr/'):
                folder='.'
                for part in path.split('/')[1:-1]:
                    folder+='/'+part
                    if folder in parents:
                        continue
                    entry=tarfile.TarInfo(folder+'/')
                    entry.type=tarfile.DIRTYPE
                    entry.mode=0o755
                    entry.uname=entry.gname='root'
                    archive.addfile(entry)
                    parents.add(folder)
            info=tarfile.TarInfo(path)
            info.size=len(raw)
            info.mode=mode
            info.uname=info.gname='root'
            archive.addfile(info,io.BytesIO(raw))
    return gzip.compress(out.getvalue(),mtime=0)

def member(name,data):
    header=f'{name+"/":<16}{0:<12}{0:<6}{0:<6}{"100644":<8}{len(data):<10}'+'$'+'\n'
    return header.replace('$',chr(96)).encode()+data+b'\n'*(len(data)%2)

def build(out=DIST):
    out.mkdir(parents=True,exist_ok=True)
    launcher=b'#!/bin/sh\nexec /usr/bin/python3 /usr/share/pulse-monitor/pulse.py "$@"\n'
    portable=b'#!/bin/sh\ncd "$(dirname "$0")" || exit 1\nexec python3 pulse.py "$@"\n'
    portable_files=[('Pulse/'+p,file(p),0o644) for p in source]
    portable_files.append(('Pulse/run.sh',portable,0o755))
    (out/'Pulse-Linux.tar.gz').write_bytes(tar(portable_files))
    png=io.BytesIO()
    icon('logo',96,MINT).save(png,format='PNG')
    contents=[('./usr/share/pulse-monitor/'+p,file(p),0o644) for p in runtime]
    contents.extend([
        ('./usr/share/applications/pulse-monitor.desktop',file('pulse-monitor.desktop'),0o644),
        ('./usr/share/icons/hicolor/96x96/apps/pulse-monitor.png',png.getvalue(),0o644),
        ('./usr/bin/pulse-monitor',launcher,0o755),
        ('./usr/share/doc/pulse-monitor/START-HERE.txt',file('START-HERE.txt'),0o644),
        ('./usr/share/doc/pulse-monitor/README.md',file('README.md'),0o644)])
    control=f"""Package: pulse-monitor
Version: {VERSION}
Section: utils
Priority: optional
Architecture: all
Maintainer: Pulse Monitor <local@localhost>
{DEPENDENCIES.decode()}
Description: Lightweight desktop system monitor
 Shows CPU, GPU, memory and storage readings with expandable sections.
 Includes a game overlay, help, process viewer and optional reviewed cleanup.
""".encode()
    (out/f'pulse-monitor_{VERSION}_all.deb').write_bytes(b'!<arch>\n'+member('debian-binary',b'2.0\n')+
        member('control.tar.gz',tar([('./control',control,0o644)]))+member('data.tar.gz',tar(contents)))


if __name__=='__main__':
    build()
