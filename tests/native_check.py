"""Compile the native regression suite with disposable local state."""
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import build_compact


def main():
    with tempfile.TemporaryDirectory(prefix="pulse-test-") as tmp:
        root = Path(tmp)
        exe = root / "Reliability.exe"
        build_compact.compile_native(root, exe, "Reliability", [ROOT / "tests/Reliability.cs"])
        subprocess.run([exe, root], cwd=root, check=True, timeout=60)


if __name__ == "__main__":
    main()
