Historical guide for earlier or private offline kits. For public downloads use README.md and SENSORS.txt.

# Performance Metrics 2

Pulse 2.1 uses the native Lite implementation as the default on Windows. Start with [the quick guide](LITE-GUIDE.txt).

| Use case | File |
| --- | --- |
| Windows 10 or 11 x64, including PCs with a working Pulse reader | **PulseLite.exe** |
| Windows setup on a new PC, or optional Intel PresentMon | **Pulse-Lite-Windows-Offline.zip** |
| Debian or Ubuntu desktop | **pulse-monitor-lite_2.0.5_all.deb** |
| Other Linux desktops with system dependencies installed | **pulse-lite** |

Pulse shows the overlay automatically while a recognized game has focus, even from the tray. Switch away or quit the game to hide it. Use **Customize → Show automatically in games** to change the saved preference. The default display follows the game and uses the primary screen for a manual strip. You can also select a fixed screen and any corner.

Detection checks the focused program, game folders, window class and fullscreen state locally. Select **Add game** or **Exclude app** for a missed game or false match. Choose the program that runs the game. These rules apply to every file with the selected filename. Remove a rule to restore normal detection. Windows and X11 support automatic detection. XWayland depends on the compositor and native Wayland games need manual control.

The shortcut hides the strip for that game window. Press it again to restore the strip. Turn the strip on outside a game to keep it visible until you turn it off. In **Customize**, choose 55%, 70% (the default), 85% or 100% opacity. Windows uses opaque text over a translucent panel. Linux applies opacity to the whole strip when the compositor supports it.

Both portable kits include a [removal tool](UNINSTALL.txt). App only preserves the settings and shared temperature components. Remove everything selects all available options, with a separate confirmation for shared Windows components. Keep PawnIO if any other software needs it.

## What lives on disk

The Windows executable uses the system's .NET Framework 4.8 and WinForms. It does not unpack Python at login or require a private runtime directory. It samples the CPU, memory, storage, AMD ADL and NVIDIA NVML directly where available. It can use the same demand-start temperature reader as Pulse 1.5. GPU readings depend on vendor support. Service and driver installation are separate and optional.

The standalone executable includes a DirectX frame counter, dashboard, optimizer, tray, settings and two-way Command Center. At 100% scaling the compact overlay measures 277 × 24 pixels for a three-digit frame rate and the default readings, with a 2-pixel corner inset. FPS alone measures 62 pixels wide. The strip shows a count of additional groups if the selected metrics will not fit the display. Choose fewer readings or a smaller size to see every value.

On Linux the executable is a standard Python zip application. Python imports from the file directly. It uses the same sampling, overlay and UI source as Pulse, excluding Windows-only paths during packaging. The Debian package installs this file, a launcher, an icon and the guide. Shared packages such as Python, Tk, Pillow, cryptography, psutil, GTK, AppIndicator and X11 libraries can take additional space on a new system. The tray uses the system X11 tray when available and retains AppIndicator support on compatible desktops.

## Using the two editions together

- Pulse 2.1 and PulseLite 2.1 on Windows run the same binary. Their settings, activity, Command Center membership and per-user Run entry are shared. Choose one executable as your primary copy. In General select Open dashboard, Start in tray or Disabled. Classic 1.x has an independent profile and startup shortcut. On Linux the editions continue to use separate profiles.
- Only one copy should bind TCP 47821 at a given address. Stop sharing in one before joining the other. No inbound firewall exception, port forward, cloud account or router change is created automatically. See the trust model below before pairing.
- Windows first tries Ctrl + Shift + F10. If that shortcut is in use, it tries Ctrl + Shift + F9. The current choice appears in Settings. Ctrl + O also works in the dashboard. Prefer a borderless game. Some protected games, exclusive fullscreen and Wayland environments can block frame events or the overlay.
- The Windows counter counts successful DXGI and D3D9 Present events for the foreground PID, ignoring test presents and using the busiest surface. The optional [Intel PresentMon console tool](https://github.com/GameTechDev/PresentMon/releases/tag/v2.6.1) is provided in the kit for other supported applications. Capture runs only while the overlay and FPS are enabled and monitoring is active. No game injection or trace files are used. Application frame submissions can differ from the number of refreshes on a panel. Linux counts supported X11 Present completions.
- Setup reuses the existing sensor service. The verified kit contains [PawnIO 2.2.0](https://github.com/namazso/PawnIO.Setup/releases/tag/2.2.0), driver source and a bundled installer for a service using [LibreHardwareMonitor 0.9.6](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases/tag/v0.9.6). Lite reads the service directly. It does not need a second copy of its DLLs beside the dashboard. Only use installers in a fully extracted, trusted local kit. The service and driver remain on the system after you move the portable executable. See the quick guide for removal.

## Scope and trust

The app is a monitor for trusted machines. A shared group key authenticates the group. Individual peers do not have distinct signing keys. Members can make introductions and invite additional members. Treat the invitation as a secret. Closing the dialog, pausing, using the code once, or waiting ten minutes invalidates it. Leaving drops this machine's saved membership. To exclude a former member or recover from a leaked key, form a new group with the trusted machines.

Each connection exchanges a bounded set of local sensor values using challenge-bound [Fernet](https://github.com/fernet/spec/blob/master/Spec.md) messages. Remote readings cannot be submitted as optimizer actions. Incoming messages have size, time, structure, concurrency and address limits. No device inventory, network discovery or profile is sent to an external service. Windows protects the group file with [current-user DPAPI](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata). Linux requires a regular owner-private file. This does not protect against software already running as that same account.

The optimizer always runs locally. Windows shows CPU as a percentage of whole-system capacity, working-set RAM, the busiest GPU engine and per-process I/O. I/O counts file and device traffic and can include cached operations. A process with missing permissions can show a dash. Selection is limited to an allowlist of optional applications. The Windows build checks the session, owner, executable, creation time, ancestry and critical-process state, and holds a handle through the close request. It never follows a relaunched PID or ends a whole process tree. A tray app may need the separate force-close option and can restart itself. Force-closing can lose unsaved work.

Before cleanup, review the full list of file paths. The native edition only checks immediate files in local Temp, CrashDumps, Chrome Crashpad reports and Edge Crashpad reports. It rechecks file identity, owner, location, age, attributes, size and timestamps on an exclusive handle before deletion. The Linux edition also covers old cached thumbnails and checks locks and open files. There is no unattended cleanup.

## Build and test

From this checkout, use Python 3.10 or newer. On Windows the compiler is the x64 .NET Framework compiler in the Windows directory. Only building the Linux app and running the Python tests require the Python runtime dependencies. For an installation with the optional components, point --kit-from to a complete, trusted Pulse dist folder that matches sensor_hashes.py and build_driver.py. The build verifies those components. It does not download anything. To recreate them from the pinned sources, follow the development section of the [Pulse 1.5 guide](README.md).

    python build_compact.py --target windows
    python build_compact.py --target linux
    python build_compact.py --target both --kit-from dist
    python tests/windows_checks.py
    python tests/windows_checks.py --hardware --frames --renders build/renders
    python tests/windows_checks.py --games
    python -m unittest -v

To package both editions together, run `python build_uninstall.py` with the combined distribution root after the application builds. The builder needs both original Windows kits, the full Linux archive, Lite launcher, desktop packages and matching standalone apps. When reviewing a fresh local build, add `--record-release` to update the payload fingerprints. The builder tests the removal paths, includes removal tools in the Windows and Linux archives and refreshes both sets of checksums.

The default output is dist/Performance Metrics 2. To choose a different folder, pass --output. The combined build writes a SHA-256 list. To store only the newly built .exe using [Windows LZX file compression](https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/compact) on a supported NTFS volume, add --compress-windows. The build verifies the resulting bytes and checks [stored size](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getcompressedfilesizew). Copying the executable, extracting the offline archive or syncing it may lose this filesystem optimization. The executable contents and SHA-256 remain unchanged by NTFS compression. A new compile can produce a different hash.

The Windows suite builds its own temporary fixtures. It checks sensor parsing, layout, repeated rendering, limited cleanup, component validation, cross-language encryption and group interoperability on loopback. Its process test can select only its own disposable fixture. Hardware checks additionally sample this PC and exercise the tray lifecycle. Frame checks show a brief synthetic Direct3D window and compare both counters against the same rendering process. These checks do not install system components, change login settings or run cleanup on real user files.

The optional game check opens a small disposable game window in the top-left corner. If Windows leaves it in the background, focus the window labeled **Pulse game test** within 28 seconds. The check verifies the strip, input passthrough, switch, shortcut behavior and clean exit.
