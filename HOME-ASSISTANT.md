# Pulse for Home Assistant · Linux preview

This command-line collector uses the same Linux sampler as Pulse. It does not start the dashboard, install services or run SMART tools. Disk activity is per physical device. Space usage is per mounted filesystem. Missing hardware readings remain unknown.

## Preview

From the source folder with Python 3.10+ and psutil available, run `python3 -B pulse_mqtt.py --preview`. This samples twice, prints the readings and exits without connecting to MQTT. Review mount names before sharing them.

## Interactive MQTT test

Use a separate virtual environment. The base dashboard does not require the MQTT client.

```sh
python3 -m venv .venv-ha
.venv-ha/bin/python -m pip install -r requirements-headless.txt
.venv-ha/bin/python pulse_mqtt.py --host broker.example.org --node my-server
```

Use your actual broker hostname and a unique stable node name for each PC. The default username is `pulse`. Enter the password at the terminal prompt. The default connection uses TLS on port 8883 and verifies the server certificate. Use `--ca /path/to/ca.crt` for a private CA. Only on a trusted private network, `--plain-lan` selects unencrypted MQTT on port 1883. This exposes the credentials and metrics to anyone able to observe that traffic.

Pulse publishes retained device discovery at `homeassistant/device/pulse_NODE/config` and availability at `pulse/NODE/availability`. The broker retains the configuration including mount names. Readings at `pulse/NODE/state` are not retained. The default interval is 15 seconds. Home Assistant's online announcement triggers rediscovery. Ctrl+C stops the preview and marks it offline. Retained discovery remains until cleared. This preview needs an interactive terminal and does not yet start at login.
