"""Build the native primary Windows release and the compatible Lite kit together."""
import argparse
from pathlib import Path
from zipfile import ZipFile

from build_compact import ROOT, windows, write
from build_uninstall import LITE, pack_zip


def package(dest, kit):
    lite = dest / LITE
    windows(lite, kit)
    guide = (ROOT / "LITE-GUIDE.txt").read_bytes()
    write(lite, "START-HERE.txt", guide)
    with ZipFile(lite / "Pulse-Lite-Windows-Offline.zip") as archive:
        files = {name.removeprefix("Pulse Lite/"): archive.read(name) for name in archive.namelist()}
    files["Pulse.exe"] = files.pop("PulseLite.exe")
    files["START-HERE.txt"] = (ROOT / "START-HERE.txt").read_bytes()
    for name, data in files.items():
        write(dest / Path(name).parent, Path(name).name, data)
    write(dest, "Pulse-Windows.zip", pack_zip(files, "Pulse/"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build" / "release")
    parser.add_argument("--kit-from", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    output = args.output.resolve()
    # Preserve both existing Linux builds when shipping a Windows-only update.
    for name in ("Pulse-Linux.tar.gz", "pulse-monitor_1.5.6_all.deb",
                 LITE+"/pulse-lite", LITE+"/Pulse-Lite-Linux-Portable.tar.gz",
                 LITE+"/pulse-monitor-lite_2.0.5_all.deb"):
        file = Path(name)
        write(output / file.parent, file.name, (args.kit_from / file).read_bytes())
    package(output, args.kit_from)
    print("Staged native builds. Verify the payloads before running build_uninstall.py on this folder.")
