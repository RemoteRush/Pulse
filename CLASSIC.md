Historical guide for earlier or private offline kits. For public downloads use README.md and SENSORS.txt.

# Pulse Classic 1.5.6

Pulse monitors Windows x64 and Linux systems. **This PC** shows the local dashboard. **Command Center** shows the same private group on every member PC. The selected view is remembered. Sharing is off until you explicitly create or join a group.

## Get started

1. **Windows** — Extract the **entire** `Pulse-Windows.zip` to a permanent folder. Open `Pulse.exe` with your normal account. Keep the Drivers and Sensors folders and `PulseSensorSetup.exe` beside it. To update a running copy, choose **Quit Pulse** in the tray, then replace the files in its current folder and open Pulse again. Your per-user preferences and group are stored separately.
2. **Linux** — Follow the [Linux installation steps](#linux). For an upgrade, install the new .deb or replace the extracted folder after quitting Pulse. Open Pulse on your graphical desktop.
3. **Check readings** — Wait a few seconds on **This PC**. Expand or collapse a section with its arrow. A dash means the value is unavailable. If temperatures are missing, click **Help & setup → Sensor setup** at the bottom or choose the settings icon at the upper right. Windows users can follow [Temperature access on Windows](#temperature-access-on-windows).
4. **Choose what stays visible** — The settings icon opens **Settings & help**. **General** controls temperature units, refresh speed, startup, and what happens when you close the dashboard. Scroll down in any help page to see more. **Done** returns to monitoring.

| I want to… | Where to go |
| --- | --- |
| Enable or disable automatic display | **Customize → Show automatically in games** |
| Show or hide the strip now | **This PC → Game overlay** or press **Ctrl+Shift+F10** |
| Choose overlay metrics, opacity, size or position | **Settings & help → Game overlay** |
| Find a busy app, close it or remove old files | **Optimizer** in the top bar |
| Check a missing value | **Help & setup → Sensor setup** or click the small info icon by a missing temperature |
| Keep monitoring after closing the window | **Settings & help → General → Close button → Keep running** |
| View other PCs | **Command Center → Create group** or **Join group** |
| Stop Pulse completely | **Quit Pulse** in the tray menu, or **Ctrl+Q** in the dashboard |

## Game overlay

Leave Pulse open or in the tray. **Show automatically in games** starts enabled. The strip appears within about a second of a recognized game gaining focus, including a game already open when Pulse starts. Switch away or quit the game to hide it. Returning to the game restores it. Clicks pass through to your game.

- **Change automatic display.** Open **Customize** beside Game overlay, or **Settings & help → Game overlay**. Switch **Show automatically in games** off to stop automatic detection on this PC. The choice is saved across restarts.
- **Toggle now.** Press **Ctrl+Shift+F10** in a game to dismiss the strip for that game window. Press again to restore it. Outside a game, use the shortcut, **Show overlay now**, the tray, or the dashboard to keep a manual strip visible until you turn it off. Manual controls work with automatic detection disabled.
- **Correct detection.** Pulse checks the focused program, window class, game folders, fullscreen state and available Steam signals locally. Some windowed games and fullscreen apps look alike. Under **Game detection**, choose **Add game** for a missed title or **Exclude app** for a false match. Select the executable that runs the game. A rule applies to every program with that filename, regardless of its folder. **Remove** restores automatic classification. Pulse does not launch the file.
- **Placement.** Compact is 24 pixels high and sits 2 pixels from the selected corner at 100% scale. Choose Medium or Large for larger text. **Follow game** uses the game's display for automatic overlays and the primary display for a manual strip. **Next display** cycles through fixed screens and back to Follow game. If the selected display disconnects, Pulse falls back to the first display.
- **Metrics.** Start with **FPS only**, **Essentials** (FPS plus GPU and CPU usage and temperatures), or **All**. Click individual metrics to change them. Keep at least one selected. RAM offers percentages and GiB. Select individual drives for activity or temperature. Labels like **#2** follow the order in Drives. GPU uses the busiest card. Wide strips wrap between groups when space runs out.
- **Opacity.** Choose 55%, 70% (the default), 85% or 100%. Windows uses a translucent background with opaque text. Linux applies opacity to the whole strip and needs desktop compositing. The preview shows sample readings.

For the best results use windowed or borderless fullscreen. Exclusive fullscreen can hide the strip. On Linux, automatic detection uses X11. A compositor may also expose focused XWayland games. Native Wayland games require the manual control and the compositor may still restrict visibility.

## Game sessions

Open **Game sessions** at the bottom of **This PC** or from the tray menu, then turn on **Record game sessions**. The setting starts off and is saved. Focus a recognized game to start recording. The timeline continues while you switch away, as long as the game process is running. FPS is sampled while the game is focused, including with the overlay hidden.

Choose **Whole PC** for game FPS, CPU and GPU usage and temperatures, RAM, and drive temperatures, activity and throughput. **Game process** graphs the rendering process separately. The app list also includes the programs with the highest CPU, GPU, RAM or I/O readings in each sample. GPU usage is the busiest reported engine. Average temperatures and I/O activity for the whole machine cannot be assigned to one app. A gap means no sample was available. Game sessions stay local in memory. Pulse keeps up to eight sessions and up to two hours of sampled readings per session. Turning recording off stops collection and leaves those graphs available until you quit Pulse.

### How to read FPS

Pulse normally starts FPS when a game gains focus. If a Windows game blocks a new trace after launch, close it and choose its executable in **Customize → Game overlay → Prepared FPS**. Pulse prepares capture for that filename while it runs. Use **Restart** to retry with the game closed or **Off** to return to the usual focus-based capture. Pulse can still use the official PresentMon service if one is already installed.

## Activity log

Open **Settings & help → Activity log** or **Activity log** in the tray. Review recent settings changes, sensor status, overlay and FPS errors, recording sessions, sharing, and optimizer outcomes. The log shows the launch mode, tray registration, temperature coverage, game and FPS events, scan totals and individual app exits. File cleanup is grouped by category and outcome to keep paths private. Pulse keeps up to 160 events in the local profile across restarts. Full profile removal also removes the log.

- Give the focused game a few seconds to supply frames. A dash means Pulse has no current measurement. FPS uses roughly one second of frame timestamps and selects the busiest rendering surface. Hardware readings use the dashboard interval and temperature units. Pause freezes the last readings and stops frame tracking. A **Waiting** indicator means the hardware sample is missing or stale.
- On Windows x64, Pulse includes the [Intel PresentMon 2.6.1 console tool](https://github.com/GameTechDev/PresentMon/releases/tag/v2.6.1). It times the focused application's frame presentations to Windows. These can differ from frames ultimately shown on the monitor. Pulse requests events for that process only, reads results from a pipe, and closes its own session when focus changes, FPS is deselected, the overlay closes or monitoring pauses. It does not write a recording or inject code into games. Pulse never elevates the counter. If Windows denies tracing, ask an administrator about [Performance Log Users](https://github.com/GameTechDev/PresentMon#user-access-denied) and sign out and back in after a membership change.
- On Linux, the counter reads X11 Present completion events for the focused window and its direct child windows. It omits skipped frames. X11 games that do not use Present and native Wayland games may have no FPS reading. The rest of the strip can still work.
- The overlay and FPS are always local, even when viewing a remote PC. FPS, window names and process IDs are not sent to Command Center. Exclusive fullscreen and some Wayland desktops can hide desktop overlays. Try borderless mode. Under Wayland, or if the shortcut is taken, use the tray or dashboard controls.

## System Optimizer

Open **Optimizer** in the dashboard header or **System optimizer** in the tray menu. The separate window always works on the computer running Pulse. Process details, filenames and cleanup selections stay on that computer. There are no remote optimizer commands or scheduled cleanups.

1. Check the four highest individual resource readings. Click a column heading to sort the process list and click it again to reverse the order. **Ctrl+F** searches by name or process ID. **Freeze list** holds the rankings while you read them. The app choices still refresh so a process that exits loses its selection.
2. Select a program in **Apps to close** or click a checkbox row in **Processes**. All rows for that app, including its recognized helpers, are selected together. Other rows are view only. File cleaning is optional. Choose categories under **Files to clean**, or leave them all unchecked to close apps only. Nothing is selected when the optimizer opens. **Rescan files** or **F5** replaces the file preview and clears file selections.
3. Choose **Review & optimize**. The review shows filenames, sizes and modification dates, plus each app’s executable path and main and helper process IDs. Click a row to exclude it or use the arrow keys and Space. **Back** returns to your choices without making changes.
4. **Save your work first.** For selected apps, **Force quit listed processes still running after 3 seconds** starts checked. Pulse asks the main app to close normally and waits three seconds. If the app hides in the tray or stays running, Pulse then ends the listed processes that still match the review. This can discard unsaved changes and interrupt calls, games, downloads or sync. Uncheck the option for normal close only.
5. Choose **Close app**, **Close apps** or **Run optimizer** to confirm. Selected files are permanently deleted, bypassing the recycle bin or trash. There is no undo. You do not need to select any files to close an app.
6. Check **Optimizer results**. Pulse verifies exits and lists incomplete items first. It rechecks file identity, ownership, age and process identity before acting. Files and processes created after the review are excluded. Pulse briefly checks for a new instance of the same app and reports its new PID if detected. It leaves the new process running. Apps may also restart later. Check the app’s own background or startup settings if this happens. If access is denied, quit the app from its own menu. If an entry changed, start a new review. File totals use logical size, so the actual change in free space may differ.

### Files considered

| Category | Minimum age since last change | Locations and file types |
| --- | --- | --- |
| Temporary files | 7 days | Files ending in .tmp or .temp directly in the user's Local AppData Temp folder on Windows, or /tmp on Linux |
| Temporary logs | 30 days | Files ending in .log or .log.old in the same temporary folder |
| Crash reports | 30 days | .dmp and .mdmp files in Windows Local AppData CrashDumps and Chrome or Edge Crashpad reports, or completed Chrome, Chromium and Discord crash reports on Linux |
| Cached thumbnails on Linux | 30 days | .png files in normal, large, x-large and xx-large folders under the user's thumbnail cache. The desktop can regenerate them. |

The scan checks only direct children of these folders. It skips directories, symbolic links, Windows reparse points, hard links, files belonging to other users and files that fail the safety checks. A preview is limited to 10,000 candidates. Inaccessible files may be missing. Review old crash dumps or logs first if you are investigating an issue.

### Process readings and app choices

The list refreshes about every two seconds while the optimizer is open. CPU is the share of total logical CPU capacity. RAM is resident memory for each process and can include shared pages. GPU shows the busiest reported engine per process from Windows GPU counters or supported Linux DRM drivers. Read and write rates use the OS process I/O counters, which can include more than storage activity on Windows. A dash means that a reading is unavailable or still warming up. Small windows hide the four summary cards to leave more room for the list.

App choices are limited to recognized optional chat, media and game-launcher programs owned by this user, such as Discord, Slack, Spotify, Steam, CurseForge and GOG Galaxy. The RAM beside an app sums the available readings for its main process and recognized helpers. This can count shared memory more than once. Helpers must match the app's executable and helper arguments or an explicitly recognized helper in the same installation. Other child programs, such as a game launched by a client, are excluded. System services, security tools, Pulse, browsers, editors and unrecognized processes have no close control. The optimizer never requests administrator privileges. Closing it or hiding Pulse stops the extra process sampling and keeps normal hardware monitoring and group sharing running.

## Start at login and keep sharing

Under **Settings & help → General → Start at login**, choose **Open dashboard** for a visible window or **Start in tray** for background monitoring. On Windows a hidden startup opens the dashboard if no tray icon registers within 20 seconds. Select **Disabled** to remove that user's startup entry. On Windows the shortcut is in the current user's Startup folder. On Linux Pulse writes a per-user desktop entry under XDG_CONFIG_HOME/autostart, normally ~/.config/autostart. Keep the application in a permanent location. After moving it, reselect the desired mode to update the path.

**Keep running** is the default close-button behavior. Closing the window hides it, frees the rendered dashboard and keeps collecting and sharing live readings. Reopen it from the Pulse tray menu or launch Pulse again. A normal second launch restores the existing dashboard. To stop the program completely choose **Quit Pulse** in the tray menu or Settings, or press Ctrl+Q in the main window. To make the close button exit instead, choose **Settings → Close button → Quit**. Quit does not remove your next-login preference.

Startup applies to graphical sign-in, not boot before login. If you already paired the computer, Pulse retries the saved private address while waiting for the network or VPN to become available. No additional firewall rules or group memberships are created. A deliberately paused dashboard stays paused while hidden. On Windows, use the on-demand sensor service for extra temperatures without a UAC dialog at login.

On Linux, you can also run **pulse-monitor --enable-login --tray** or **./run.sh --enable-login --tray** for the portable version. Use **--disable-login** to remove the entry. **--tray** alone starts a single hidden session. The tray uses GTK 3 and Ayatana AppIndicator or a legacy X11 status icon. On GNOME, enable AppIndicator support in the desktop if the icon is hidden. Even without an icon, opening Pulse normally restores the existing window.

## Connect multiple machines

1. Run this version of Pulse on each PC. On any one of them, select **Command Center → Create group**. Enter a friendly name and choose that computer’s LAN or VPN address. Select **Create & invite**.
2. On a second machine, choose **Command Center → Join group**. Select its own address on the same private network. Paste or type the entire invitation, including the first computer’s address, a space and the code. Keep the invitation window open until the second computer joins.
3. For each additional machine, choose **+ Invite** on any connected PC. Each invitation works once and expires after 10 minutes. Anyone with a valid invitation can join, so transfer it privately.
4. Keep Pulse running on the computers you want to monitor, even if hidden in the tray. Click any card for the detailed CPU, GPU, memory and drive dashboard. Use **Machines** or **Command Center** to return. Remote dropdowns affect only your view.

Every member sends its own readings directly to every other connected member. There is no central collector. After peers exchange addresses, the original inviter can close Pulse and the rest keep updating. Group members reconnect automatically on the next launch. The group supports up to 32 machines with distinct IPv4 addresses. Use one running copy of Pulse per machine.

**Network.** Choose reachable private IPv4 addresses on the LAN or a routed private VPN. Pulse supports 10.x, 172.16–31.x, 192.168.x and 100.64.0.0/10. It listens only on the selected address, on TCP 47821. If the firewall asks, allow Pulse on your trusted private network. Each pair needs a direct route and at least one direction open. Do not forward this port to the internet. A VPN with isolated clients or a guest Wi-Fi network may block peer traffic. Use stable addresses when possible. If your IP changes, use **Manage group → Pause sharing**, choose the new local address, then **Resume sharing**.

**Status.** Live updates are normally exchanged every two seconds. Offline appears after 12 seconds without direct updates. Offline details show the last readings received this session. A paused local dashboard sends a frozen sample marked Paused. Switching views keeps sharing active. To stop both sending and receiving, choose **Manage group → Pause sharing**. Choose Quit Pulse to end all connections. The optional Windows temperature service is separate and has no network interface.

**Privacy.** Only join a group whose members you trust. All members can see the participating names, addresses, operating systems, CPU and GPU models, drive and volume labels (including Linux mount paths), usage, read/write rates, temperatures and memory readings. No remote commands, file access or desktop controls are provided. Encrypted, authenticated Fernet messages use a shared group key and fresh challenges. The key authenticates the group, not an individual user's identity. Any member can invite another member. Graph history and snapshots stay in memory. Keep the per-user group.json file private. It holds membership information alongside preferences.json.

**Membership storage.** On Windows, Pulse uses [Windows Data Protection](https://learn.microsoft.com/en-us/windows/win32/api/dpapi/nf-dpapi-cryptprotectdata) with the current user to protect membership on disk. The first successful load upgrades older group files, including paused groups. Earlier versions cannot read the protected format. Pair again if you move to a different Windows account or reinstall the OS. On Linux, the file must be owned by your account with mode 600 and the profile directory must only be writable by you. A file that fails validation leaves sharing off and is preserved. Check file ownership and permissions. To start over, quit Pulse, move the file to a secure backup location, restart Pulse and use a new invitation.

**Leaving.** Manage group → Leave group erases membership on this PC. To remove an old offline card, open its Sensor details and choose **Forget offline machine**. Forgetting is local and does not revoke the shared key. If a group key may have leaked or you need to exclude a former member, create a fresh group and invite only the trusted machines.

## Windows

Open **dist\Pulse.exe** in this project or **Pulse.exe** in the fully extracted Windows ZIP. Python is included. Pulse, the Pulse reader and its setup program are locally built and unsigned. The bundled [official PawnIO 2.2.0 installer](https://github.com/namazso/PawnIO.Setup/releases/tag/2.2.0) is signed by namazso.eu. Pulse checks the packaged installers against their expected SHA-256 digests before launching them. Setup works with the bundled files, without downloading a driver at runtime.

### Temperature access on Windows

Open **This PC → Help & setup → Sensor setup**. This page identifies your CPU, checks the installed driver and reader, and lists sensors with missing temperatures. If the readings are present, no setup is needed. Pulse never installs a driver automatically. A setup prompt appears only after you choose an installation.

1. **Check PawnIO.** On Ryzen, Threadripper, EPYC and other recognized AMD and Intel CPU families, Pulse offers **Install PawnIO** if CPU temperature is missing and the driver is absent. It can offer an update for an older detected version. Click the button and approve the Windows prompt. Use the default signed driver with restricted access. Restart Windows if asked. The driver stays installed independently of Pulse. Skip this step if **Installed** appears or if a different sensor provider already supplies the temperature.
2. **Set up the reader.** Choose **Install reader** while signed in to your usual Windows administrator account and approve the separate Windows prompt. The Pulse Temperature Reader grants access to the installing account. Providing credentials for a different account can leave the original account without access. For a single session, choose **Try once as admin** instead. The temporary reader needs approval again after you quit Pulse. For sign-in monitoring without prompts, use the installed reader.
3. **Verify the result.** Choose **Refresh status** and wait a few seconds for **Connected** and the temperature readings. If Pulse was running before a driver installation, choose **Quit Pulse**, wait 20 seconds and open it again. Closing just the dashboard usually keeps Pulse in the tray. You can leave UAC enabled and run the dashboard normally.

**Troubleshooting**

- If setup files are missing or fail verification, extract a fresh copy of the whole ZIP before retrying. Keep the original `Drivers\PawnIO_setup.exe`, `PulseSensorSetup.exe` and `Sensors` directory with the app.
- If the reader shows **Installed** without connecting, check that monitoring is running, the installing account matches your sign-in, and Windows has not disabled the service. A disabled driver or service needs administrator review. Do not turn off Windows security features.
- On Ryzen, Pulse prioritizes the package sensor (Tctl/Tdie) over individual CCDs. Some virtual machines, firmware, RAID controllers and USB enclosures do not expose CPU or drive temperatures. Check the device driver, storage controller and SMART support. Pulse leaves an unavailable temperature blank instead of substituting an unrelated motherboard reading.

### Reader details and removal

The optional Windows service is called **Pulse Temperature Reader** (PulseThermalReader). It starts on request, samples temperatures every two seconds and stops after roughly 15 seconds without requests. This includes quitting Pulse or leaving the dashboard paused. Hiding the window keeps sensor requests active. It runs under LocalSystem because the hardware interfaces require elevated access. Its files are under Program Files, separate from the desktop app. It publishes only temperature readings with hardware and sensor labels through local, read-only shared memory. The installing account can request startup and signal that it is still reading. The service does not take commands or paths from the app and does not listen on the network.

For manual installation, quit Pulse and open PowerShell in the extracted folder under your administrator account. Run the following command and approve the Windows prompt.

    Start-Process -FilePath .\PulseSensorSetup.exe -Verb RunAs -ArgumentList '/install' -Wait

To remove only the sensor service, choose Quit Pulse first, then use

    Start-Process -FilePath .\PulseSensorSetup.exe -Verb RunAs -ArgumentList '/remove' -Wait

Removing the service leaves the separate [PawnIO driver](https://pawnio.eu/) installed. To remove PawnIO, first check whether another tool depends on it, then use Windows Settings → Apps → Installed apps → PawnIO → Uninstall.

### Uninstall Pulse or Pulse Lite

Quit the app from the tray. On Windows open **UninstallPulse.exe** beside the application. **App only** preserves personal settings and shared components. **Remove everything** selects all available items. You can also choose settings, the temperature service and PawnIO individually. Review the final list before confirming. The reader and driver affect all users and require Windows approval.

Keep PawnIO if any other software needs it. Pulse checks the installed version, known consumers and service dependencies. [Windows can veto device removal](https://learn.microsoft.com/en-us/windows/win32/api/cfgmgr32/nf-cfgmgr32-cm_query_and_remove_subtreew). Closed portable applications can be missed, so removing the driver also requires your confirmation. Pulse uses the [vendor's uninstaller](https://github.com/namazso/PawnIO.Setup/releases/tag/2.2.0) and never forces a reboot.

On Linux, run `python3 -I uninstall-pulse.py` beside the portable app. For a Debian package, add `--package pulse-monitor` or `--package pulse-monitor-lite`. Type `REMOVE` to keep personal data or `REMOVE ALL` to erase it. Add `--preview` to check first. See the [removal guide](UNINSTALL.txt) for file scope and shared components.

The default Windows sources are AMD ADL, NVIDIA NVML, Windows disk performance and storage temperature properties, and psutil. The helper adds CPU and drive temperatures. Older LibreHardwareMonitor and OpenHardwareMonitor instances exposing their sensors via WMI can also supply readings. [LibreHardwareMonitor 0.9.6](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases/tag/v0.9.6) supplies the optional library.

## Linux

On Debian 12 or newer and Ubuntu 22.04 or newer, open a terminal in the directory containing the .deb package and run

    sudo apt install ./pulse-monitor_1.5.6_all.deb

Open **Pulse System Monitor** from the application menu or run **pulse-monitor**. To remove the package, run **sudo apt remove pulse-monitor**.

For other distributions, extract **Pulse-Linux.tar.gz**. Use Python 3.10 or newer, Tk, psutil, cryptography, Pillow with ImageTk, and DejaVu Sans or Liberation Sans on a graphical desktop. Install GTK 3 and libayatana-appindicator3 for the system tray. On Fedora the packages include python3-tkinter, python3-psutil, python3-cryptography, python3-pillow-tk and dejavu-sans-fonts. Launch **./run.sh** from the extracted Pulse directory. If the distribution does not package Python dependencies, install Tk and the Python venv package from the distribution, then run

    python3 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt
    .venv/bin/python pulse.py

The overlay uses X11, Xext, Xinerama and XCB including libxcb-present0 for frame events. The .deb lists these dependencies. Portable users should install the corresponding runtime libraries for their distribution. Wayland desktops require XWayland for Tk and may restrict overlay placement, visibility and shortcuts.

Linux needs no PawnIO installer or Windows reader. CPU temperature uses Linux hwmon and CPU thermal zones. If the value is unavailable, compare with the `sensors` command from lm-sensors and check that the kernel exposes the CPU sensor through k10temp on Ryzen or coretemp on Intel. AMD graphics use DRM and hwmon. NVIDIA cards use NVML from the NVIDIA driver. Other graphics drivers must expose a compatible busy percentage or temperature sensor. No simulated readings are shown.

Drive activity uses Linux block statistics. NVMe and SATA temperatures use hwmon when present. SATA may need the kernel drivetemp module. Pulse can also read smartctl JSON when smartmontools is installed and access is already allowed. It never invokes sudo. A volume spanning multiple physical disks can appear on each backing device. Its capacity refers to the mounted filesystem.

## Controls and units

- Click a section header or its arrow to hide or restore CPU, GPU, Memory or Drives. The window fits the content until you resize it manually.
- Settings offers 1, 2 and 5 second intervals, Celsius or Fahrenheit and an always-on-top option. The charts show utilization from 0 to 100% over 60 sample intervals. Changing the interval resets the graphs.
- Press Tab and Enter to navigate and activate controls. In This PC, Space pauses or resumes with no control focused. The green network icon means sharing is active. Escape clears focus. Scroll with the wheel, arrow keys or Page Up and Page Down.
- Memory used is total minus available physical memory, in GiB. Disk capacity uses decimal GB and TB. Activity is the percentage of time a disk was busy during the last interval. R and W are read and write rates. Drive temperatures refresh approximately every five seconds, and drive discovery runs every 15 seconds.
- Preferences are in %LOCALAPPDATA%\PulseMonitor\preferences.json on Windows and ~/.config/PulseMonitor/preferences.json on Linux, respecting XDG_CONFIG_HOME.

## Development

On Windows, use `python build_uninstall.py` with the combined release directory to compile and test both uninstallers, update the portable archives and regenerate release checksums. The default rebuild checks the recorded payload fingerprints. After reviewing a new build of both editions, use `--record-release` to update them. The build rejects unreviewed component changes. The embedded manifests also recognize the original 1.5.0 and Lite 2.0.0 releases.

Run **python -m unittest -v** in a Python environment with the requirements installed and a display available. Rebuild Linux packages with **python package_linux.py**.

To rebuild Windows, install requirements.txt and PyInstaller. Place the original .NET Framework LibreHardwareMonitor.zip from release v0.9.6 at build/LHM.zip. Run **python build_sensors.py** to validate the release checksum, build the helper with the Windows .NET Framework compiler and generate the file hashes. Run **python build_service.py** to package and record the hash of the Windows service setup tool. Run **python build_driver.py** to obtain or verify the pinned official PawnIO installer, source archives and license. Keep the unmodified Intel tool and license in vendor/PresentMon. Both are checked against pinned SHA-256 values. Then run **python package_classic.py**. The build script includes the Python 3.15 compatibility DLL when present.
