"""Build and test Pulse uninstallers, then include them in both editions' releases."""
import argparse
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent
LITE = "Performance Metrics 2"
FULL_VERSION = LITE_VERSION = "2.1.5"
LINUX_VERSION, LINUX_LITE_VERSION = "1.5.6", "2.0.5"
GRAPH_RELEASE = json.loads((ROOT / "uninstall_graph_release.json").read_text(encoding="utf-8"))
CYCLE_RELEASE = json.loads((ROOT / "uninstall_cycle_release.json").read_text(encoding="utf-8"))
RECOVERY_RELEASE = json.loads((ROOT / "uninstall_recovery_release.json").read_text(encoding="utf-8"))
CAPTURE_RELEASE = json.loads((ROOT / "uninstall_capture_release.json").read_text(encoding="utf-8"))
NATIVE_RELEASE = json.loads((ROOT / "uninstall_native_release.json").read_text(encoding="utf-8"))
CLASSIC_RELEASE = json.loads((ROOT / "uninstall_classic_release.json").read_text(encoding="utf-8"))
KIT = {"Full": ("Pulse-Windows.zip", "Pulse/"),
       "Lite": (LITE + "/Pulse-Lite-Windows-Offline.zip", "Pulse Lite/")}
TOOL = "UninstallPulse.exe"
LINUX = "uninstall-pulse.py"
GUIDE = "UNINSTALL.txt"
PREVIOUS = json.loads((ROOT / "uninstall_legacy.json").read_text(encoding="utf-8"))
PRIOR = json.loads((ROOT / "uninstall_previous.json").read_text(encoding="utf-8"))
OVERLAY_RELEASE = json.loads((ROOT / "uninstall_overlay_release.json").read_text(encoding="utf-8"))
SESSION_RELEASE = json.loads((ROOT / "uninstall_session_release.json").read_text(encoding="utf-8"))
ACTIVITY_RELEASE = json.loads((ROOT / "uninstall_activity_release.json").read_text(encoding="utf-8"))
PREPARED_RELEASE = json.loads((ROOT / "uninstall_prepared_release.json").read_text(encoding="utf-8"))
CURRENT = ROOT / "uninstall_release.json"
SERVICE = "093f38672c1d134dd258d6f3a423ec543fd0c91b88c05e0906c2bd8db61b4556"


def digest(data):
    return sha256(data).hexdigest()


def payloads(dist):
    result = {}
    for key, (archive, prefix) in KIT.items():
        with ZipFile(dist / archive) as z:
            names = z.namelist()
            if len(set(names)) != len(names) or not all(n.startswith(prefix) for n in names):
                raise ValueError("Duplicate or misplaced kit files")
            result[key] = {n[len(prefix):]: z.read(n) for n in names
                           if n not in (prefix + TOOL, prefix + GUIDE)}
    with tarfile.open(dist / "Pulse-Linux.tar.gz") as tar:
        members = tar.getmembers()
        if (len(set(tar.getnames())) != len(members) or
                not all(m.isfile() and m.name.startswith("Pulse/") for m in members)):
            raise ValueError("Invalid portable Linux archive")
        result["pulse.py"] = {m.name[6:]: tar.extractfile(m).read() for m in members
                              if m.name[6:] not in (LINUX, GUIDE)}
    result["pulse-lite"] = {"pulse-lite": (dist / LITE / "pulse-lite").read_bytes()}
    for key, files in result.items():
        expected = set(PREPARED_RELEASE[key])
        if key=="Full":
            expected = (set(PREPARED_RELEASE["Lite"])-{"PulseLite.exe"}) | {"Pulse.exe"}
        if key=="pulse.py":
            expected.add("activity.py")
            # Windows-only releases still reuse the reviewed pre-Docker Linux archive.
            if digest(files.get("pulse.py", b"")) != GRAPH_RELEASE["pulse.py"]["pulse.py"]:
                expected.add("linux_docker.py")
        if set(files) != expected:
            raise ValueError("Review changes to the release file list for " + key)
        for name in files:
            if (not re.fullmatch(r"(?:(?:Sensors|Drivers|FrameRate)/)?[a-zA-Z0-9][a-zA-Z0-9._-]*", name)
                    or (key.startswith("pulse") and "/" in name)):
                raise ValueError("Unexpected release path " + name)
            if ("/" in name or name == "PulseSensorSetup.exe") and digest(files[name]) != PREVIOUS["Lite" if key=="Full" else key][name]:
                raise ValueError("Unreviewed sensor, driver or FPS component " + name)
    for key, filename, folder in (("Full", "Pulse.exe", dist), ("Lite", "PulseLite.exe", dist / LITE)):
        if result[key][filename] != (folder / filename).read_bytes():
            raise ValueError("Standalone executable and kit differ")
    return result


def records(data):
    return {edition: {name: digest(raw) for name, raw in files.items()} for edition, files in data.items()}


def array(name, values):
    return ("internal static readonly string[] " + name + "=new string[]{\n" +
            ",\n".join(json.dumps(sha + " " + file) for file, sha in sorted(values.items())) + "\n};\n")


def windows(folder, current):
    pins = folder / "ComponentPins.cs"
    service = {name[8:]: sha for name, sha in PREVIOUS["Full"].items()
               if name.startswith("Sensors/") and name.endswith(".dll")}
    service["PulseThermalService.exe"] = SERVICE
    service["PulseThermalService.exe.config"] = PREVIOUS["Full"]["Sensors/PulseSensors.exe.config"]
    driver = PREVIOUS["Full"]["Drivers/PawnIO_setup.exe"]
    pins.write_text("internal static class ComponentPins {\n" + array("Reader", service) +
                    'internal const string PawnIO="' + driver + '";\n}\n', encoding="ascii")
    compiler = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    common = [compiler, "/nologo", "/optimize+", "/platform:x64", "/warnaserror+", "/codepage:65001",
              "/r:Microsoft.CSharp.dll,System.Windows.Forms.dll,System.Drawing.dll,System.ServiceProcess.dll"]
    shared = [ROOT / "PulseComponents.cs", pins]
    helper = folder / "PulseComponentRemoval.exe"
    subprocess.run([*common, "/target:winexe", "/define:SHARED_HELPER", "/out:" + str(helper), *shared],
                   check=True, cwd=folder)
    code = "internal static class Release {\n"
    for name in ("Full", "Lite"):
        code += (array(name, current[name]) + array("Graph" + name, GRAPH_RELEASE[name]) + array("Cycle" + name, CYCLE_RELEASE[name]) + array("Recovery" + name, RECOVERY_RELEASE[name]) +
                 array("Capture" + name, CAPTURE_RELEASE[name]) + array("Native" + name, NATIVE_RELEASE[name]) + array("Classic" + name, CLASSIC_RELEASE[name]) + array("Activity" + name, ACTIVITY_RELEASE[name]) + array("Prepared" + name, PREPARED_RELEASE[name]) +
                 array("Session" + name, SESSION_RELEASE[name]) +
                 array("Overlay" + name, OVERLAY_RELEASE[name]) +
                 array("Prior" + name, PRIOR[name]) + array("Previous" + name, PREVIOUS[name]))
    code += 'internal const string Helper="' + digest(helper.read_bytes()) + '";\n'
    code += 'internal const string Guide="' + digest((ROOT / GUIDE).read_bytes()) + '";\n'
    release = folder / "Release.cs"
    release.write_text(code + "}\n", encoding="ascii")
    for name, flags in [
        ("Trial.exe", ["/target:exe", "/define:TEST_FIXTURE"]),
        (TOOL, ["/target:winexe", "/win32icon:" + str(ROOT / "Pulse.ico"),
                "/resource:" + str(helper) + "," + helper.name]),
    ]:
        subprocess.run([*common, *flags, "/out:" + str(folder / name), ROOT / "UninstallPulse.cs",
                        ROOT / "RemovalDialog.cs", release, *shared], check=True, cwd=folder)
    output = (folder / TOOL).read_bytes()
    if "disposable.fixture".encode("utf-16-le") in output or helper.read_bytes() not in output:
        raise ValueError("Unexpected release build")
    return output


def linux(current):
    guide = digest((ROOT / GUIDE).read_bytes())
    versions = {app: [dict(r[app], **{GUIDE: guide}) for r in (
                    current, ACTIVITY_RELEASE, PREPARED_RELEASE, SESSION_RELEASE, OVERLAY_RELEASE, PRIOR, PREVIOUS)]
                for app in ("pulse.py", "pulse-lite")}
    template = (ROOT / "uninstall_linux.py").read_text(encoding="utf-8")
    if template.count("RELEASES = {}") != 1:
        raise ValueError("Missing release placeholder")
    script = template.replace("RELEASES = {}", "RELEASES = " + json.dumps(versions, indent=4, sort_keys=True))
    compile(script, LINUX, "exec")
    return script.encode("utf-8")


def atomic(path, raw):
    if path.is_file() and path.read_bytes() == raw:
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as target:
        target.write(raw)
    candidate = Path(target.name)
    try:
        candidate.replace(path)
    finally:
        candidate.unlink(missing_ok=True)


def checksums(files):
    return "".join(f"{digest(raw)}  {name}\n" for name, raw in files.items()).encode("ascii")


def pack_zip(files, prefix=""):
    buf = io.BytesIO()
    with ZipFile(buf, "w", compression=ZIP_DEFLATED, compresslevel=9) as z:
        for name, raw in files.items():
            z.writestr(prefix + name, raw)
    with ZipFile(buf) as z:
        if z.testzip() or any(z.read(prefix + name) != raw for name, raw in files.items()):
            raise ValueError("Uninstaller ZIP mismatch")
    return buf.getvalue()


def pack_tar(files, prefix=""):
    import gzip
    buf = io.BytesIO()
    with tarfile.open(mode="w", fileobj=buf) as tar:
        for name, raw in files.items():
            item = tarfile.TarInfo(prefix + name)
            item.mode = 0o755 if name in ("run.sh", LINUX, "pulse-lite") else 0o644
            item.size = len(raw)
            item.uname = item.gname = "root"
            tar.addfile(item, io.BytesIO(raw))
    return gzip.compress(buf.getvalue(), mtime=0)


def publish(dist, data, tools):
    for key, (archive, prefix) in KIT.items():
        payload = dict(data[key], **{k: tools[k] for k in (TOOL, GUIDE)})
        atomic(dist / archive, pack_zip(payload, prefix))
    portable = "Pulse-Lite-Linux-Portable.tar.gz"
    for key, filename, prefix in (("pulse.py", dist / "Pulse-Linux.tar.gz", "Pulse/"),
                                  ("pulse-lite", dist / LITE / portable, "Pulse Lite/")):
        payload = dict(data[key], **{k: tools[k] for k in (LINUX, GUIDE)})
        atomic(filename, pack_tar(payload, prefix))
    tools["Pulse-Uninstall-SHA256SUMS.txt"] = checksums(tools)
    tools["Pulse-Uninstall.zip"] = pack_zip(tools)
    for dest in (dist, dist / LITE):
        for name, raw in tools.items():
            atomic(dest / name, raw)
            if (dest / name).read_bytes() != raw:
                raise ValueError("Copy mismatch " + name)
    for folder, label, names in [
        (dist, "Pulse-" + FULL_VERSION, ["Pulse.exe", "Pulse-Windows.zip", "Pulse-Linux.tar.gz",
                                         f"pulse-monitor_{LINUX_VERSION}_all.deb"]),
        (dist / LITE, "Pulse-Lite-" + LITE_VERSION, ["PulseLite.exe", "Pulse-Lite-Windows-Offline.zip",
            "pulse-lite", portable, f"pulse-monitor-lite_{LINUX_LITE_VERSION}_all.deb", "START-HERE.txt"]),
    ]:
        sums = checksums({name: (folder / name).read_bytes() for name in names + list(tools)})
        atomic(folder / (label + "-SHA256SUMS.txt"), sums)
    if payloads(dist) != data:
        raise ValueError("Released files changed while bundling")
    print(tools["Pulse-Uninstall-SHA256SUMS.txt"].decode("ascii"), end="")


def build(dist, record=False):
    from check_uninstall import check
    data = payloads(dist)
    current = records(data)
    # Fingerprints intentionally exclude the uninstaller embedded alongside the payload.
    pins = {k: digest(json.dumps(v, sort_keys=True).encode("ascii")) for k, v in current.items()}
    if not record and json.loads(CURRENT.read_text("utf-8")) != pins:
        raise ValueError("Release payload differs from the reviewed build")
    with tempfile.TemporaryDirectory(prefix="pulse-uninstall-") as tmp:
        folder = Path(tmp)
        tools = {TOOL: windows(folder, current), LINUX: linux(current), GUIDE: (ROOT / GUIDE).read_bytes()}
        check(folder, data, tools)
        publish(dist, data, tools)
    if record:
        CURRENT.write_text(json.dumps(pins, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dist", type=Path, nargs="?", default=ROOT / "dist")
    parser.add_argument("--record-release", action="store_true", help="Record fingerprints for a reviewed local release build")
    args = parser.parse_args()
    build(args.dist.resolve(), args.record_release)
