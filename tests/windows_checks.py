"""Build isolated test programs from this checkout. No real apps are closed."""
import argparse
import base64
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "tests"
sys.path.insert(0, str(ROOT))

from cryptography.fernet import Fernet
import build_compact
import mesh
import win_fps
from peer_compat import trial


def protocol(exe):
    key = Fernet.generate_key()
    box = Fernet(key)
    data = os.urandom(448)
    code = base64.b32encode(os.urandom(16)).rstrip(b"=")
    proc = subprocess.run([exe], input=b"\n".join((key,box.encrypt(b"test-data"+data),code))+b"\n",
                          capture_output=True,timeout=10,check=True)
    token,secret = proc.stdout.splitlines()
    if box.decrypt(token)!=b"test-data"+data or base64.urlsafe_b64decode(mesh.code_key(code.decode())).hex()!=secret.decode():
        raise ValueError("Cross-language compatibility failed")
    print("PASS randomized cross-language Fernet, context and invite compatibility")


def run(args):
    with tempfile.TemporaryDirectory(prefix="PulseLite-checks-") as td:
        build = Path(td)
        def program(name, source=None, defines=()):
            directory = build / name
            directory.mkdir()
            exe = directory / (name + ".exe")
            build_compact.compile_native(directory, exe, name, [HERE / ((source or name)+".cs")], defines)
            return exe

        def check(exe, *arguments, hidden=False):
            info = None
            if hidden:
                info = subprocess.STARTUPINFO()
                info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                info.wShowWindow = subprocess.SW_HIDE
            subprocess.run([exe, *arguments], cwd=build, check=True, timeout=65, startupinfo=info)

        check(program("Reliability"), build)
        check(program("Components"))
        check(program("CleanupProbe"), build)
        protocol(program("ProtocolProbe"))
        trial(program("PeerTrial"))
        # This build can only select the test fixture. No real app is eligible.
        exit_probe = program("ExitProbe", defines=["OPTIMIZER_TEST"])
        helper = program("PulseOptFixture", "ExitProbe", ["OPTIMIZER_TEST"])
        shutil.copyfile(helper, exit_probe.parent / helper.name)
        check(exit_probe)
        renders = args.renders.resolve() if args.renders else build / "renders"
        check(program("Smoke", defines=["PAGES","TUNER"]), renders)
        check(program("Endurance"), build)
        if args.hardware:
            check(program("ResourceProbe"))
            check(program("HardwareProbe"))
            check(program("Lifecycle"), build, hidden=True)
            check(program("OpacityProbe"))
        if args.games:
            check(program("GameProbe"), build)
        if args.frames:
            subprocess.run([sys.executable, HERE / "dx_surface.py", "--cycles", program("LaunchCycle")],
                           cwd=build, timeout=40, check=True)
            exe = program("FrameTrial")
            frames = exe.parent / "FrameRate"
            frames.mkdir()
            source = win_fps.verified_tool()
            copy = frames / source.name
            shutil.copyfile(source, copy)
            if hashlib.sha256(copy.read_bytes()).hexdigest()!=win_fps.TOOL_HASH:
                raise ValueError("Frame counter verification failed")
            subprocess.run([sys.executable, HERE / "dx_surface.py", exe], cwd=build, timeout=50, check=True)
    print("PASS Pulse Lite regression checks")


if __name__=="__main__":
    if os.name!="nt":
        raise SystemExit("Run these checks on Windows x64 with .NET Framework 4.8.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardware", action="store_true", help="Read local performance counters and test the tray lifecycle")
    parser.add_argument("--frames", action="store_true", help="Open a short DXGI test surface for both frame counters")
    parser.add_argument("--games", action="store_true", help="Open a temporary game window to verify automatic detection")
    parser.add_argument("--renders", type=Path, help="Keep test renders in a dedicated folder")
    run(parser.parse_args())
