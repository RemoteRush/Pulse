# Pulse

Pulse is a lightweight system monitor for Windows and Linux. Track CPU and GPU load, temperatures, memory and storage activity on a live dashboard. A compact overlay shows selected metrics while you play, and session graphs let you compare game and background process usage over time.

- **This PC** shows local sensors and collapsible sections. Missing measurements appear as a dash.
- **Docker** on Linux and Windows shows local containers, health, CPU, memory, network traffic and disk activity.
- **Game overlay** supports automatic detection, per-app overrides, adjustable size, placement, opacity and FPS capture. Some protected or exclusive fullscreen games may block measurements.
- **Command Center** lets paired computers see each other on a trusted LAN or private VPN. Sharing is off by default.
- **Optimizer** shows process usage and previews cleanup. Review every item before confirming. File deletion is permanent and forced exits can lose work.
- **Activity log** keeps the last 160 events locally. It can include application names and process IDs. Do not post it publicly without reviewing it.

## Downloads

Open **Releases** on this repository. Use `Pulse-Windows.zip` for Windows 10 or 11 x64, `Pulse-Linux.tar.gz` for a portable Linux install or `pulse-monitor_1.5.6_all.deb` for Debian or Ubuntu. The automatic source archives contain development files. The Windows build is unsigned. Compare downloads to the release SHA-256 list before opening them.

![Windows dashboard with sample data](Dashboard.png)

## Build from a fresh checkout

### Windows x64

Use Windows 10 or 11 with .NET Framework 4.8 and Python 3.10 or newer for the build. The native app runs without Python. From the repository root in PowerShell, run

```powershell
python build_compact.py --target windows --output build/native
python tests/native_check.py
.\build\native\PulseLite.exe
```

The standalone build includes DirectX FPS capture. To enable Prepared FPS, create the FrameRate directory next to the executable and copy the console and its license from vendor/PresentMon into it. Pulse checks the console binary against its pinned digest before use. No new FPS service is required. The public Windows download includes the optional temperature reader. On a supported CPU with three missing temperature readings and no installed PawnIO service, Pulse checks the offline kit and local cache, then downloads the [official PawnIO 2.2.0 installer](https://github.com/namazso/PawnIO.Setup/releases/tag/2.2.0) from GitHub if needed. GitHub receives a normal HTTPS request without sensor data. Pulse verifies the pinned SHA-256 before caching under `%LOCALAPPDATA%\PulseLite` and again before setup. Choose **Help & sensors → Install driver** and approve Windows setup. Keep restricted mode. If offline, place `PawnIO_setup.exe` in the extracted `Drivers` folder and choose **Retry download**. Full profile removal clears the verified cache.

### Linux

Install the system dependencies described in [the Linux guide](CLASSIC.md#linux). With Python 3.10 or newer, a graphical session and Tk available, install the libraries in requirements.txt and run `python pulse.py`. Use `python package_linux.py` to build packages. X11 offers the most complete overlay support.

## Watching Docker containers

On **Linux Mint**, run Pulse on the machine hosting your containers. Check that `docker ps` works from your desktop account without sudo. Pulse uses a local Unix socket. It checks an explicit `DOCKER_HOST=unix:///…` first, then the rootless socket in the user runtime directory, then `/var/run/docker.sock`. For a custom local socket, launch Pulse from a terminal with `DOCKER_HOST=unix:///path/to/docker.sock pulse-monitor`.

For local monitoring on **Windows**, start Docker Desktop. Pulse uses its CLI in the default Program Files location and the local Windows Docker engine pipe. Viewing a Mint machine from Windows works without Docker Desktop on Windows.

Choose **Docker** on the local dashboard or **Docker containers** in the tray menu. Filter by container name or image. Pulse lists stopped containers too. A dash means the reading is unavailable. Click a column heading to sort, then click again to reverse. Resource columns start highest first. Missing readings stay last, and the order survives filtering and refreshes.

- **CPU** sorts by percentage, including values above 100% on multicore hosts.
- **RAM used** sorts by usage, ignoring the limit.
- **Disk space** shows the container’s writable layer, excluding image layers, volumes and bind mounts. Pulse checks this about once a minute with `docker ps --size`. Update the sharing host to see this column in Command Center.
- **Disk I/O** sorts by cumulative bytes read plus written. **Network** uses the same rule for received and sent bytes.

The local window refreshes five seconds after each check. Use **Refresh** to check immediately. Pulse retries if the engine is offline. Closing the window stops checks unless you enabled group sharing for Docker.

### View Mint containers from Windows

1. Run the updated Pulse on both machines. If they are already paired, keep the existing group. Otherwise open **Command Center → Set up sharing** on Windows, create a group and choose **New invitation**. Keep that window open while you use **Command Center → Join group** on Mint.
2. On Mint, open **Command Center → Manage group** and check **Share Docker containers with this group**. The setting is off by default. Keep Pulse running on Mint, including in the tray if you prefer.
3. On Windows, select the Mint machine in **Command Center** and choose **View Docker**. Filter by name or image to follow particular containers. Windows hosts can also share their local Docker readings from **Command Center → Manage group**.

### Docker alerts

Pulse watches every machine sharing Docker in the group while Command Center is connected. **Docker alerts** shows the machine, container, local time and event when a container stops or becomes unhealthy. Select **Show all** to review up to 50 recent alerts or **Dismiss all** to clear them. The count on Command Center remains visible when you switch to local metrics.

Alerts are kept in memory. The first sample establishes a baseline. Unchanged failures, missing containers, pauses and disconnected hosts do not trigger stop alerts. A recovered container can alert again. Changes between samples may go unseen. Pausing group sharing or leaving the group clears the alerts.

Every member of the trusted group receives the shared readings, including newly invited members. Pulse shares up to 80 containers in name order with short IDs, names, images, state, health and resource usage. It sends no container logs, environment variables or commands. The Windows view clears stale or disconnected readings. Pulse uses its existing encrypted connection on TCP 47821, so you can leave Docker's network API disabled.

Uncheck the option on Mint to stop sharing Docker while keeping other metrics available. Pausing monitoring or group sharing also suspends Docker sharing. Leaving the group clears the setting. Pulse never changes container state or writes container readings to the activity log.

## Game detection and FPS

Pulse confirms a new game process across two checks to skip short launch windows. Switching away hides an automatic overlay. Returning to the same process within 15 seconds restores it on the next check. Pulse evaluates the focused window using the game library folder, engine, fullscreen state and your local rules. For a windowed game outside a recognized library, use **Customize → Add game**. Use **Exclude app** for a false positive. Both rules apply by executable filename.

If frames are missing, close the game, start Pulse and select **Customize → Prepared FPS → Choose game**. Select the program that renders the game, then launch it. The setting shows whether capture is enabled. Only the filename is kept in local preferences. The Activity log can show the actual running process and whether frames continued for 30 seconds.

On Windows, ordinary DirectX capture switches to the bundled console after five seconds without new frames, including stalls after a successful start. If display events go missing, the console can use submission timing. Pulse clears an old value after 2.2 seconds. Before attaching to each game, Pulse clears its own abandoned foreground capture sessions for the current account and Windows session. It leaves the prepared reader running and automatically retries temporary reader failures with increasing delays. Windows access denials still require permission or preparing capture before a game launches. The Activity log records capture transitions.

For Prepared FPS, Pulse keeps the original capture alive and tries the built-in DirectX counter if no fresh reading arrives for nine seconds. **Off** restores normal focus-based capture. A dash indicates no recent sample. FPS measures frame presentations and may differ from a game's own counter. No additional service, game modification or administrator prompt is required by this mode.

## Game sessions on Windows

A live chart updates when a new sample arrives. Existing selections stay in place as the graph grows. Select a completed session to review it without redraws from other games. Session graphs remain in memory until Pulse quits.

## Using a Windows release

Extract `Pulse-Windows.zip` and open **Pulse.exe**. Keep the FrameRate folder beside the app for Prepared FPS. Both Pulse.exe and PulseLite.exe now use the same native Windows build, profile and single-instance lock. Use one copy per Windows account. No separate Python runtime is needed on Windows.

- Choose **Settings → General → Start at login → Open dashboard**, **Start in tray** or **Disabled**. A hidden dashboard reopens if Explorer fails to register its icon for 20 seconds. Click the tray icon or launch Pulse again to restore the window.
- Open **Settings → General → Activity log** for recent events. Use the category picker for optimizer results, sensor coverage or frame capture. Pulse keeps up to 160 entries on this PC.
- Select **Game sessions** on the dashboard for process graphs. Use **Customize** to choose overlay fields and prepare capture for a selected executable before starting a game.
- When upgrading from Classic, disable its login entry and quit it. Before first use, run `Pulse.exe --import-classic` to copy preferences and the local log into a fresh native profile. Existing native settings are preserved. Rejoin your private group separately. The Windows reader and PawnIO can be reused.
- Maintainers can stage a private offline kit with `python package_windows.py` using an existing verified dist as input. Check the staged components and run `python build_uninstall.py build/release --record-release` to test removal and package the kits. Use `python tests/windows_checks.py --hardware --games --frames` for interactive Windows checks.

See [the quick guide](START-HERE.txt), [network setup](CLASSIC.md#connect-multiple-machines), [uninstall instructions](UNINSTALL.txt) and [Classic reference](CLASSIC.md). Generated binaries and archives in dist are excluded from Git.

## Contributions and reporting

Keep changes focused and include regression tests. For issues, describe the platform, version, expected behavior and reproduction steps. Omit pairing codes, profile files, private addresses and personal paths. See the [sensor setup guide](SENSORS.txt). Review [third-party notices](THIRD-PARTY.txt) and [the PresentMon license](vendor/PresentMon/LICENSE.txt). Anyone can use and modify Pulse for personal, noncommercial purposes and submit improvements through pull requests. See the [license](LICENSE) and [contribution guide](CONTRIBUTING.md).
