# Pulse for Home Assistant · Linux preview

This command-line collector uses the same Linux sampler as Pulse. It does not start the dashboard, install services or run SMART tools. Disk activity is per physical device. Space usage is per mounted filesystem. Missing hardware readings remain unknown.

## Preview

From the source folder with Python 3.10+ and psutil available, run `python3 -B pulse_mqtt.py --preview`. This samples twice, prints the readings and exits without connecting to MQTT. Review mount names before sharing them.

## Interactive MQTT test

The Linux dashboard and MQTT sensor labels use the same GPU model. Pulse checks
AMD's local libdrm device and revision table, firmware names and the local PCI
database. If a model cannot be resolved, the fallback can be a GPU family or
PCI identifier. NVIDIA names come from NVML. Renaming a GPU leaves the MQTT
unique IDs unchanged for the same Linux device ID.

After updating the checkout, restart `pulse-mqtt` and quit and reopen the
desktop app to refresh both displays. Use `--preview` first to confirm the model.

Use a separate virtual environment. The base dashboard does not require the MQTT client.

```sh
python3 -m venv .venv-ha
.venv-ha/bin/python -m pip install -r requirements-headless.txt
.venv-ha/bin/python pulse_mqtt.py --host broker.example.org --node my-server
```

Use your actual broker hostname and a unique stable node name for each PC. The default username is `pulse`. Enter the password at the terminal prompt. The default connection uses TLS on port 8883 and verifies the server certificate. Use `--ca /path/to/ca.crt` for a private CA. Only on a trusted private network, `--plain-lan` selects unencrypted MQTT on port 1883. This exposes the credentials and metrics to anyone able to observe that traffic.

Pulse publishes retained device discovery at `homeassistant/device/pulse_NODE/config` and availability at `pulse/NODE/availability`. The broker retains the configuration including mount names. Readings at `pulse/NODE/state` are not retained. The default interval is 15 seconds. Home Assistant's online announcement triggers rediscovery. Ctrl+C stops the preview and marks it offline. Retained discovery remains until cleared. The interactive command stops when the terminal closes.

## Start at boot with systemd

Stop the interactive collector with Ctrl+C first. From the same permanent checkout, run the installer as your normal user. It uses sudo for setup and starts the collector as your own UID. Use a systemd host with LoadCredential support and a project path without spaces that is accessible at boot.

```sh
.venv-ha/bin/python install_mqtt_service.py --host broker.example.org
```

Replace the example hostname with your broker. Add `--plain-lan` only for unencrypted MQTT on a trusted network. The installer uses the default MQTT user `pulse` and the same hostname-based node as the interactive defaults. It asks for the MQTT password at a hidden prompt and stores it as plaintext in a root-only file at `/etc/pulse-mqtt/mqtt-password` (0600). The service receives a copy via systemd credentials. Do not post the password or commit it. To rotate it, rerun the installer.

The unit at `/etc/systemd/system/pulse-mqtt.service` starts now and at boot, without requiring a login. It retries when the broker is offline. A login rejection stops the service to prevent repeated bad logins. Inspect it with `sudo journalctl -u pulse-mqtt -n 20 --no-pager`. After updating trusted code in this checkout, run `sudo systemctl restart pulse-mqtt`. Stop and disable startup with `sudo systemctl disable --now pulse-mqtt`. This leaves the unit file, password and retained discovery in place.
