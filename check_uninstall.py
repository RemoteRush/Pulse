"""Exercise removal in throwaway directories, without using real startup entries."""
import contextlib
import io
import os
from pathlib import Path
import py_compile
import subprocess
from types import ModuleType
from unittest.mock import patch


def expect(value, label):
    if not value:
        raise RuntimeError(label)


def stage(root, files):
    root.mkdir()
    for name, raw in files.items():
        path = root / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(raw)
    (root / "personal.txt").write_text("mine")


def shortcut(root):
    # Use the application shortcut format in a disposable folder, never Startup.
    shell = Path(os.environ["WINDIR"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    code = """
    $ErrorActionPreference = 'Stop'
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $PWD 'Pulse Monitor.lnk'))
    $link.TargetPath = (Join-Path $PWD 'Pulse.exe')
    $link.Arguments = '--tray'
    $link.Description = 'Pulse Monitor - background metrics'
    $link.Save()
    """
    subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", code],
                   cwd=root, check=True, timeout=20)
    return root / "Pulse Monitor.lnk"


def check_windows(folder, key, files, production):
    root = folder / ("Sample " + key)
    stage(root, files)
    lite = key != "Classic"
    app = root / ("PulseLite.exe" if key in ("Lite","Standalone") else "Pulse.exe")
    trial = root / "Trial.exe"
    trial.write_bytes((folder / trial.name).read_bytes())
    (root / "disposable.fixture").touch()
    published = root / "UninstallPulse.exe"
    published.write_bytes(production)
    if lite:
        login = root / "fixture-run-value.txt"
        target = app if key != "Standalone" else folder / app.name
        flag = "--login-dashboard" if key == "Full" else "--tray"
        login.write_text(f'"{target}" {flag}', encoding="utf-8")
    else:
        login = shortcut(root)
    guide = root / "START-HERE.txt"
    guide.write_text("edited")
    profile = root / "fixture-profile" / ("PulseLite" if lite else "PulseMonitor")
    profile.mkdir(parents=True)
    settings, group = (("settings.ini", "command-center.bin") if lite else ("preferences.json", "group.json"))
    for name in (settings, group, "unrelated.txt"):
        (profile / name).write_bytes(b"fixture")
    expect(login.exists(), "Could not create fixture login entry")

    def run(binary, *args, expected=0):
        result = subprocess.run([binary, *args], cwd=root, capture_output=True, timeout=20)
        expect(result.returncode == expected, (result.returncode, result.stdout, result.stderr))
        return result.stdout

    run(published, "--preview")
    report = run(trial, "--preview")
    expect((b"matching login entry" in report) == (key != "Standalone"), "Startup preview mismatch")
    expect(app.exists() and login.exists(), "Preview made changes")
    app.write_bytes(b"different build")
    run(trial, expected=1)
    expect(app.exists() and login.exists(), "Deleted a different build")
    app.write_bytes(files[app.name])
    other = root / ("Pulse.exe" if app.name=="PulseLite.exe" else "PulseLite.exe")
    other.touch()
    run(trial, expected=1)
    expect(app.exists() and login.exists(), "Ambiguous folder accepted")
    other.unlink()
    run(trial)
    expect(all((profile / name).exists() for name in (settings, group)), "App-only removed personal data")
    expect(login.exists() == (key == "Standalone"), "Wrong startup removal")
    expect(guide.read_text() == "edited" and (root / "personal.txt").read_text() == "mine",
           "User files changed")
    expect(all(not (root / name).exists() for name in files if name != guide.name), "Left app files")
    expect(all(not (root / name).exists() for name in ("Drivers", "Sensors", "FrameRate")),
           "Left empty directories")
    app.write_bytes(files[app.name])
    (root / "full.fixture").touch()
    (root / "cancel.fixture").touch()
    report = run(trial)
    expect(b"Cancelled" in report and app.exists() and (profile / settings).exists(),
           "Cancelling elevation changed files")
    (root / "cancel.fixture").unlink()
    (root / "other-app.fixture").touch()
    expect(b"Another app" in run(trial, "--preview"), "Known consumer was ignored")
    (root / "other-app.fixture").unlink()
    (root / "other-login.fixture").touch()
    expect(b"Another Pulse startup entry" in run(trial, "--preview"), "Other startup was ignored")
    (root / "other-login.fixture").unlink()
    (root / "busy.fixture").touch()
    report = run(trial, expected=2)
    expect(b"blocked" in report and b"Removed PawnIO" not in report, "Device veto misreported")
    (root / "busy.fixture").unlink()
    app.write_bytes(files[app.name])
    for name in (settings, group):
        (profile / name).write_bytes(b"fixture")
    report = run(trial)
    expect(b"Removed PawnIO" in report and b"Removed the temperature service" in report,
           "Simulated complete removal not reported")
    expect(not app.exists() and not (profile / settings).exists() and not (profile / group).exists(),
           "Left selected profile files")
    expect((profile / "unrelated.txt").read_bytes() == b"fixture", "Removed an unknown profile file")
    expect((root / "personal.txt").read_text() == "mine", "Unrelated document removed")
    print("Windows passed:", key, "(app-only, full, startup, profile, simulated UAC and device holds)")


def check_linux(folder, data, script):
    tool = ModuleType("isolated_uninstaller")
    exec(compile(script, "uninstall-pulse.py", "exec"), tool.__dict__)
    for key, package in [("pulse.py", "pulse-monitor"), ("pulse-lite", "pulse-monitor-lite")]:
        root = folder / ("Linux $ 50% " + key)
        stage(root, data[key])
        config = root / "profile"
        lite = key == "pulse-lite"
        entry = config / "autostart" / ("pulse-lite.desktop" if lite else "pulse-monitor.desktop")
        entry.parent.mkdir(parents=True)
        app = root / key
        profile = config / ("PulseLite" if lite else "PulseMonitor")
        profile.mkdir()
        icon = "pulse-lite.png" if lite else "pulse-monitor.png"
        for name in (*tool.PROFILE_FILES, icon, "notes.txt"):
            (profile / name).write_bytes(b"test")

        def set_login(target, flag="--tray"):
            cmd = ["/usr/bin/python3"] + (["-I"] if lite else []) + [target, flag]
            line = " ".join(tool.desktop_arg(value) for value in cmd)
            entry.write_text("[Desktop Entry]\nX-PulseMonitor-Login=true\nExec=" + line + "\n",
                             encoding="utf-8")

        set_login(app, "--login-dashboard")
        expect(tool.login_matches(entry,app,lite)==(not lite), "Wrong edition for dashboard login")
        set_login(app)
        expect(tool.login_matches(entry, app, lite), "Linux login not recognized")
        expect(not tool.login_matches(entry, root / "different", lite), "Wrong Linux login")
        with (contextlib.redirect_stdout(io.StringIO()), patch("builtins.input", return_value="NO"),
              patch.object(tool.subprocess, "run") as command):
            tool.uninstall(root, config, preview=True)
            tool.uninstall(root, config)
            expect(app.exists() and entry.exists(), "Linux cancelled removal")
            app.write_bytes(b"changed")
            try:
                tool.uninstall(root, config)
            except ValueError:
                pass
            else:
                raise RuntimeError("Accepted a different Linux build")
            app.write_bytes(data[key][key])
            (root / "README.md").write_text("edited")
            with patch("builtins.input", return_value="REMOVE"):
                expect(tool.uninstall(root, config) == 0, "Linux portable removal failed")
                expect((profile / "group.json").exists(), "Linux app-only removed group")
                expect(not entry.exists(), "Login entry remains")
                expect((root / "README.md").read_text() == "edited", "Changed file removed")
                expect((root / "personal.txt").exists(), "Personal file removed")
                expect(all(not (root / name).exists() for name in data[key] if name != "README.md"),
                       "Portable files remain")
                set_login(tool.PACKAGES[package])
                tool.uninstall(root, config, package, preview=True)
                command.assert_not_called()
                command.side_effect = subprocess.CalledProcessError(1, "dpkg")
                try:
                    tool.uninstall(root, config, package)
                except subprocess.CalledProcessError:
                    pass
                expect(entry.exists(), "Login lost after dpkg failure")
                command.side_effect = None
                tool.uninstall(root, config, package)
                command.assert_called_with(["/usr/bin/sudo", "/usr/bin/dpkg", "--remove", package], check=True)
                expect(not entry.exists(), "Package login remains")
                app.write_bytes(data[key][key])
                tool.uninstall(root, config, purge=True)
                expect(app.exists() and (profile / "group.json").exists(), "Purge did not require explicit choice")
            with patch("builtins.input", return_value="REMOVE ALL"):
                if not lite:
                    cached = Path(py_compile.compile(str(app), doraise=True))
                    unrelated = cached.with_name("user.pyc")
                    unrelated.write_bytes(b"example")
                tool.uninstall(root, config, preview=True, purge=True)
                expect(app.exists() and (profile / "preferences.json").exists(), "Profile preview made changes")
                expect(tool.uninstall(root, config, purge=True) == 0, "Profile purge failed")
                expect(not app.exists() and all(not (profile / name).exists() for name in (*tool.PROFILE_FILES,icon)),
                       "Profile purge missed files")
                expect((profile / "notes.txt").exists(), "Purge deleted unrelated files")
                if not lite:
                    expect(not cached.exists() and unrelated.exists(), "Unrelated cache removed or app cache left")
                (profile / "group.json").write_text("one")
                reviewed = tool.profile_plan(profile)
                (profile / "group.json").write_text("changed")
                expect(tool.erase_profile(profile, reviewed) and (profile / "group.json").exists(),
                       "Modified profile removed after review")
        print("Linux portable, profile purge and simulated dpkg passed:", key)


def check(folder, data, tools):
    for key in ("Full", "Lite", "Standalone"):
        files = data[key] if key != "Standalone" else {"PulseLite.exe": data["Lite"]["PulseLite.exe"]}
        check_windows(folder, key, files, tools["UninstallPulse.exe"])
    check_linux(folder, data, tools["uninstall-pulse.py"])
