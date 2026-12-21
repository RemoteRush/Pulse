"""Build the small Pulse 2 releases. Uses only local, verified components."""
import argparse
import ast
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo

ROOT = Path(__file__).resolve().parent
VERSION = "2.0.5"  # Linux
WINDOWS_VERSION = "2.1.5"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write(out, name, data, executable=False):
    out.mkdir(parents=True, exist_ok=True)
    path = out / name
    with tempfile.NamedTemporaryFile(dir=out, delete=False) as temp:
        temp.write(data)
    candidate = Path(temp.name)
    try:
        if os.name != 'nt':
            candidate.chmod(0o755 if executable else 0o644)
        candidate.replace(path)
    finally:
        candidate.unlink(missing_ok=True)
    print(f"{path.name}  {len(data):,} bytes")
    return path


def add(z, name, data):
    info = ZipInfo(name, (2024, 1, 1, 0, 0, 0))
    info.external_attr = 0o100644 << 16
    z.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)


def small_icon(raw):
    """Keep the shell and tray icon sizes in their original format."""
    images = []
    for index in range(struct.unpack_from("<H", raw, 4)[0]):
        start = 6 + 16 * index
        size, offset = struct.unpack_from("<II", raw, start + 8)
        if raw[start] in (16, 32, 96):
            images.append((raw[start:start + 12], raw[offset:offset + size]))
    data = bytearray(struct.pack("<HHH", 0, 1, len(images)))
    offset = 6 + 16 * len(images)
    for descriptor, image in images:
        data.extend(descriptor + struct.pack("<I", offset))
        offset += len(image)
    return data + b"".join(image for _, image in images)


def pins():
    import sensor_hashes, sensor_setup, win_fps
    values = [sensor_hashes.SETUP_SHA256, sensor_setup.DRIVER_HASH, win_fps.TOOL_HASH]
    if any(len(v) != 64 or len(bytes.fromhex(v)) != 32 for v in values):
        raise ValueError("Invalid component digests")
    return ('namespace PulseLite {internal static class Pins {internal const string '
            'Reader="%s",Driver="%s",Frames="%s";}}' % tuple(values))


def compiler():
    return Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"


def game_names():
    """Keep the built-in game and app filters in sync across both editions."""
    import games
    source = ['namespace PulseLite {internal static class GameNames {']
    for key in ('LIBRARIES','ENGINES','SKIP','IGNORE_CLASSES','IGNORE_PARTS','IGNORE_ENDINGS'):
        entries = ','.join(json.dumps(name) for name in sorted(getattr(games,key)))
        source.append('internal static readonly string[] '+key+'={'+entries+'};')
    return '\n'.join(source)+'}}'


def compile_native(folder, output, main="App", extra=(), defines=()):
    native = ROOT / "native"
    (folder / "Pins.cs").write_text(pins()+'\n'+game_names(), encoding="utf8")
    (folder / "PulseLite.ico").write_bytes(small_icon((ROOT / "Pulse.ico").read_bytes()))
    args = [str(compiler()), "/nologo", "/optimize+", "/platform:x64", "/utf8output",
            "/codepage:65001", "/warnaserror+", "/main:PulseLite." + main,
            "/r:System.ServiceProcess.dll,System.Security.dll,System.Windows.Forms.dll,"
            "System.Drawing.dll,System.Runtime.Serialization.dll"]
    if main == "App":
        args += ["/target:winexe", "/win32manifest:" + str(native / "App.manifest"),
                 "/win32icon:" + str(folder / "PulseLite.ico")]
    if defines:
        args.append("/define:" + ";".join(defines))
    subprocess.run([*args, "/out:" + str(output), *sorted(native.glob("*.cs")),
                    folder / "Pins.cs", *extra], check=True, cwd=folder)


def windows(out, kit, compress=False):
    import build_driver, sensor_hashes, win_fps
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        compile_native(folder, folder / "PulseLite.exe")
        app = (folder / "PulseLite.exe").read_bytes()
    files = [write(out, "PulseLite.exe", app)]
    if compress:
        # Only the file we just built. Windows transparently decompresses it.
        import ctypes
        binary = files[0].resolve()
        command = Path(os.environ["WINDIR"]) / "System32" / "compact.exe"
        subprocess.run([command, "/c", "/f", "/exe:LZX", binary], check=True)
        size = ctypes.windll.kernel32.GetCompressedFileSizeW(str(binary), None)
        if size <= 0 or size >= len(app) or binary.read_bytes() != app:
            raise RuntimeError("Could not verify Windows file compression")
        print(f"PulseLite.exe stored in {size:,} bytes on this volume")
    if kit:
        required = build_driver.verify(kit)
        setup = (kit / "PulseSensorSetup.exe").read_bytes()
        pm = win_fps.verified_tool()
        notice = (pm.parent / "LICENSE.txt").read_bytes()
        if sha(setup) != sensor_hashes.SETUP_SHA256:
            raise ValueError("Temperature setup does not match this source revision")
        if sha(notice) != "4c949341b1893c8c6ad82f7fb4eedf622cd1fd9c22a9af8f19b2dac19d1947b6":
            raise ValueError("PresentMon license mismatch")
        data = {"PulseLite.exe":app, "PulseSensorSetup.exe":setup, "FrameRate/" + pm.name:pm.read_bytes(),
                "FrameRate/LICENSE.txt":notice, "THIRD-PARTY.txt":(ROOT / "THIRD-PARTY.txt").read_bytes(),
                "START-HERE.txt":(ROOT / "LITE-GUIDE.txt").read_bytes()}
        data.update({name:(kit / name).read_bytes() for name in required})
        buf = io.BytesIO()
        with ZipFile(buf,"w") as z:
            for name,raw in sorted(data.items()):
                add(z,"Pulse Lite/" + name,raw)
        with ZipFile(buf) as z:
            if z.testzip() or len(z.infolist()) != len(data):
                raise ValueError("Offline kit verification failed")
        files.append(write(out, "Pulse-Lite-Windows-Offline.zip", buf.getvalue()))
        print("Offline kit extracted:", sum(map(len, data.values())), "bytes")
    return files


def linux_source(name):
    """Omit Windows-only code while keeping the distributed files readable Python.

    Preserve original syntax (in particular 3.10-compatible f-strings) instead of
    reprinting the tree with a newer Python version on the build host.
    """
    source = (ROOT / name).read_text(encoding="utf-8-sig")
    omit = {"desktop.py":{"WindowsTray","shortcut"}, "processes.py":{"WindowsGPU"},
            "cleanup.py":{"_windows_file"}, "overlay.py":{"_windows_position","_windows_style"}}
    lines = source.splitlines(keepends=True)
    nodes = ast.parse(source, filename=name)
    edits = []
    for node in nodes.body:
        if isinstance(node,(ast.FunctionDef,ast.ClassDef)) and node.name in omit.get(name,()):
            edits.append((node.lineno-1,node.end_lineno,""))
        elif name=="sensor_setup.py" and isinstance(node,ast.FunctionDef) and node.name in ("install","detect"):
            # Both have an explicit early return or exception for Linux.
            guard = next(n for n in node.body if isinstance(n,ast.If) and ast.unparse(n.test)=="not WIN")
            edits.append((guard.end_lineno,node.end_lineno,""))
    for node in ast.walk(nodes):
        if isinstance(node,ast.If) and isinstance(node.test,ast.Name) and node.test.id=="WIN":
            first,last = node.body[0],node.body[-1]
            if first.lineno<=node.lineno or any(a<=first.lineno-1<b for a,b,_ in edits):
                continue
            edits.append((first.lineno-1,last.end_lineno," "*first.col_offset+"pass\n"))
    for start,end,body in sorted(edits,reverse=True):
        lines[start:end] = [body]
    result = "".join(lines).encode("utf8")
    compile(result,name,"exec")
    return result


def linux(out):
    import package_linux as pkg
    buf = io.BytesIO()
    buf.write(b"#!/usr/bin/python3 -I\n")
    with ZipFile(buf, "w") as app:
        add(app, "__main__.py", b"from pulse import main\nmain()\n")
        for name in sorted(pkg.runtime):
            add(app, name, linux_source(name))
    with ZipFile(buf) as app:
        if app.testzip() or len(app.namelist()) != len(pkg.runtime) + 1:
            raise ValueError("Linux zipapp verification failed")
    body = buf.getvalue()
    files = [write(out, "pulse-lite", body, executable=True)]
    icon = io.BytesIO()
    pkg.icon("logo", 64, pkg.MINT).save(icon, format="PNG", optimize=True)
    desktop = b"""[Desktop Entry]
Type=Application
Name=Pulse Lite
Comment=Monitor hardware, trusted PCs and in-game frame rates
TryExec=/usr/bin/pulse-lite
Exec=/usr/bin/pulse-lite
Icon=pulse-lite
Terminal=false
Categories=System;Monitor;
StartupNotify=false
"""
    contents = [("./usr/bin/pulse-lite",body,0o755),
                ("./usr/share/applications/pulse-lite.desktop",desktop,0o644),
                ("./usr/share/icons/hicolor/64x64/apps/pulse-lite.png",icon.getvalue(),0o644),
                ("./usr/share/doc/pulse-monitor-lite/START-HERE.txt",
                 (ROOT / "LITE-GUIDE.txt").read_text(encoding="utf-8-sig").encode("utf8"),0o644)]
    total = sum(len(data) for _,data,_ in contents)
    control = f"""Package: pulse-monitor-lite
Version: {VERSION}
Section: utils
Priority: optional
Architecture: all
Maintainer: Pulse Monitor <local@localhost>
Installed-Size: {sum((len(b)+1023)//1024 for _,b,_ in contents)}
{pkg.DEPENDENCIES.decode()}
Description: Compact Pulse desktop system monitor
 Shows CPU, GPU, drives and memory. Includes optional tray monitoring,
 a configurable game overlay and authenticated local network sharing.
""".encode()
    deb = (b"!<arch>\n" + pkg.member("debian-binary", b"2.0\n") +
           pkg.member("control.tar.gz", pkg.tar([("./control",control,0o644)])) +
           pkg.member("data.tar.gz", pkg.tar(contents)))
    files.append(write(out, f"pulse-monitor-lite_{VERSION}_all.deb", deb))
    print("Linux desktop package extracted:", total, "bytes")
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("windows","linux","both"),
                        default="both" if os.name=="nt" else "linux")
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / "Performance Metrics 2")
    parser.add_argument("--kit-from", type=Path, help="Include verified Windows setup components from this Pulse dist folder")
    parser.add_argument("--compress-windows", action="store_true", help="Apply NTFS LZX only to the newly built standalone exe")
    args = parser.parse_args()
    files = []
    if args.target != "linux":
        files.extend(windows(args.output, args.kit_from, args.compress_windows))
    if args.target != "windows":
        files.extend(linux(args.output))
    if args.target == "both":
        files.append(write(args.output,"START-HERE.txt",(ROOT / "LITE-GUIDE.txt").read_bytes()))
    checksums = "".join(f"{sha(f.read_bytes())}  {f.name}\n" for f in files)
    label = "" if args.target=="both" else "-" + args.target
    write(args.output, f"Pulse-Lite-{VERSION if args.target=='linux' else WINDOWS_VERSION}{label}-SHA256SUMS.txt", checksums.encode("utf8"))


if __name__ == "__main__":
    main()
