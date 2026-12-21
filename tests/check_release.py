"""Check the contents and checksums of an already built, combined Lite release."""
import argparse
import hashlib
import json
import io
import sys
import tarfile
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import build_compact as compact
import build_driver
import sensor_hashes
import win_fps


def expect(success, message):
    if not success:
        raise ValueError(message)


def check_deb(path, app):
    with path.open("rb") as f:
        expect(f.read(8)==b"!<arch>\n","Debian archive signature")
        for label in ("debian-binary","control.tar.gz","data.tar.gz"):
            header=f.read(60)
            expect(header[:16].strip().rstrip(b"/")==label.encode(), "Debian member order")
            size=int(header[48:58])
            blob=f.read(size)
            if size%2:
                f.read(1)
            if label=="debian-binary":
                expect(blob==b"2.0\n","Debian archive format")
                continue
            with tarfile.open(fileobj=io.BytesIO(blob),mode="r:gz") as tar:
                if label=="control.tar.gz":
                    expect(tar.getnames()==["./control"],"Unexpected installation hooks")
                    meta=tar.extractfile("./control").read()
                    expect(b"Package: pulse-monitor-lite\n" in meta and b"libxcb-present0" in meta,"Package metadata")
                else:
                    entries=tar.getmembers()
                    names={"./usr/bin/pulse-lite","./usr/share/applications/pulse-lite.desktop",
                           "./usr/share/icons/hicolor/64x64/apps/pulse-lite.png","./usr/share/doc/pulse-monitor-lite/START-HERE.txt"}
                    folders=set()
                    for member in entries:
                        parent=member.name.rsplit("/",1)[0]
                        expect(parent=="." or parent in folders,"Missing Debian parent directory")
                        if member.isdir():
                            expect(member.mode==0o755 and any(f.startswith(member.name+"/") for f in names),
                                   "Unexpected package directory")
                            folders.add(member.name)
                        else:
                            expect(member.isfile() and member.name in names and member.mode in (0o644,0o755),
                                   "Unexpected Linux package member")
                            names.remove(member.name)
                    expect(not names,"Incomplete Debian package")
                    exe=tar.getmember("./usr/bin/pulse-lite")
                    expect(exe.mode==0o755 and tar.extractfile(exe).read()==app.read_bytes(),"Linux launcher mismatch")
                    print("Linux desktop payload",sum(m.size for m in entries),"bytes")
        expect(not f.read(1),"Unexpected trailing data")


def verify(folder):
    files={}
    sums=folder / ("Pulse-Lite-"+compact.WINDOWS_VERSION+"-SHA256SUMS.txt")
    for line in sums.read_text(encoding="utf8").splitlines():
        expected,name=line.split("  ",1)
        expect(Path(name).name==name and name not in files,"Invalid checksum entry")
        files[name]=folder/name
        expect(hashlib.sha256(files[name].read_bytes()).hexdigest()==expected,"Hash mismatch for "+name)
    deb="pulse-monitor-lite_"+compact.VERSION+"_all.deb"
    expect(set(files)>={"pulse-lite","PulseLite.exe","START-HERE.txt",deb},"Incomplete release")
    expect(files["START-HERE.txt"].read_text(encoding="utf-8-sig")==
           (ROOT/"LITE-GUIDE.txt").read_text(encoding="utf-8-sig"),"Wrong quick guide")
    if "Pulse-Lite-Windows-Offline.zip" in files:
        with ZipFile(files["Pulse-Lite-Windows-Offline.zip"]) as kit:
            pins={"PulseSensorSetup.exe":sensor_hashes.SETUP_SHA256,"FrameRate/"+win_fps.TOOL:win_fps.TOOL_HASH}
            pins.update({n:item[1] for n,item in build_driver.SOURCES.items()})
            assets=set(pins)|{"PulseLite.exe","FrameRate/LICENSE.txt","THIRD-PARTY.txt","START-HERE.txt","Drivers/COPYING.txt"}
            if "UninstallPulse.exe" in files:
                for name in ("UninstallPulse.exe","UNINSTALL.txt"):
                    assets.add(name)
                    expect(kit.read("Pulse Lite/"+name)==files[name].read_bytes(),"Kit uninstaller mismatch")
            expect(kit.testzip() is None and len(kit.namelist())==len(assets),"Offline kit completeness")
            expect(set(kit.namelist())=={"Pulse Lite/"+n for n in assets},"Unexpected offline kit entries")
            for name,hash_value in pins.items():
                expect(compact.sha(kit.read("Pulse Lite/"+name))==hash_value,"Unexpected "+name)
            for name in ("PulseLite.exe","START-HERE.txt"):
                expect(kit.read("Pulse Lite/"+name)==files[name].read_bytes(),"Kit file mismatch")
            expect(kit.read("Pulse Lite/FrameRate/LICENSE.txt")== (win_fps.FOLDER/"LICENSE.txt").read_bytes(),
                   "Unexpected license")
            print("Windows offline payload",sum(m.file_size for m in kit.infolist()),"bytes")
    # This Windows release ships the exact pinned Linux Lite build from 2.0.5.
    previous=json.loads((ROOT/"uninstall_classic_release.json").read_text())
    pinned=compact.sha(files["pulse-lite"].read_bytes())==previous["pulse-lite"]["pulse-lite"]
    with ZipFile(files["pulse-lite"]) as app:
        expect(app.testzip() is None and len(app.namelist())==len(set(app.namelist())),"Portable application integrity")
        expect("__main__.py" in app.namelist() and "pulse.py" in app.namelist(),"Missing entry points")
        for name in app.namelist():
            expect(name.endswith(".py") and Path(name).name==name,"Unexpected Linux member")
            if not pinned and name!="__main__.py":
                expect(app.read(name)==compact.linux_source(name),"Linux source mismatch for "+name)
    check_deb(files[deb],files["pulse-lite"])
    print("PASS combined checksums, offline pins, Linux payload, package paths and permissions")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path,nargs="?",default=ROOT/"dist"/"Performance Metrics 2")
    verify(parser.parse_args().folder)
