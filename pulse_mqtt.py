"""Read-only Linux monitoring for Home Assistant MQTT discovery."""
import argparse
from collections import Counter
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import socket
import ssl
import sys
import threading


def identity(label):
    slug = re.sub('[^a-z0-9]+', '_', label.lower()).strip('_')[:36] or 'root'
    return slug + '_' + hashlib.sha256(label.encode()).hexdigest()[:12]


def payload(sample, node, interval):
    """Generate one device config and a single numeric state per snapshot."""
    prefix = 'pulse/' + node
    components, state = {}, {}

    def add(key, name, value, unit='%', kind=None):
        state[key] = None if value is None else round(value, 3)
        entity = dict(platform='sensor', name=name, unique_id=f'pulse_{node}_{key}',
                      unit_of_measurement=unit, state_class='measurement',
                      expire_after=max(60, interval * 4),
                      value_template="{{ value_json.get('" + key + "') }}")
        if kind:
            entity['device_class'] = kind
        components[key] = entity

    def temperature(key, name, device):
        add(key + '_temp', name + ' temperature', device['temp'], '°C', 'temperature')

    add('cpu_load', 'CPU usage', sample['cpu']['load'])
    temperature('cpu', 'CPU', sample['cpu'])
    add('ram_load', 'RAM usage', sample['ram']['load'])
    add('ram_used', 'RAM used', sample['ram']['used'] / 2**30, 'GiB', 'data_size')
    models = Counter(gpu.get('name') for gpu in sample['gpus'])
    for gpu in sample['gpus']:
        # Keep the discovery key and unique_id independent of the display name.
        key = 'gpu_' + identity(gpu['id'])
        name = gpu.get('name') or 'GPU'
        if models[gpu.get('name')] > 1:
            name += ' (' + gpu['id'] + ')'
        add(key + '_load', name + ' usage', gpu['load'])
        temperature(key, name, gpu)
    mounts = set()
    for disk in sample['drives']:
        name = disk['id']
        key = 'disk_' + identity(name)
        temperature(key, name, disk)
        add(key + '_load', name + ' activity', disk['load'])
        for op in ('read', 'write'):
            add(key + '_' + op, name + ' ' + op, disk[op], 'B/s', 'data_rate')
        for volume in disk['volumes']:
            mount = volume['label']
            # Timeshift re-mounts its backup volume under a different PID each run.
            if mount in mounts or mount.startswith(('/run/timeshift/', '/var/run/timeshift/')):
                continue
            mounts.add(mount)
            key = 'mount_' + identity(mount)
            add(key + '_usage', mount + ' usage', volume['percent'])
            for field in ('used', 'total'):
                add(key + '_' + field, mount + ' ' + field, volume[field] / 2**30,
                    'GiB', 'data_size')
    config = dict(device=dict(identifiers=['pulse_' + node], name='Pulse ' + node,
                              manufacturer='Pulse', model='Linux monitor'),
                  origin=dict(name='Pulse'), components=components,
                  state_topic=prefix + '/state', availability_topic=prefix + '/availability')
    return config, state


def mqtt_password():
    credentials = os.environ.get('CREDENTIALS_DIRECTORY')
    if credentials:
        try:
            password = (Path(credentials) / 'mqtt-password').read_text(encoding='utf-8').rstrip('\r\n')
        except (OSError, UnicodeError):
            raise SystemExit('Cannot read the systemd MQTT credential.') from None
    elif sys.stdin.isatty():
        password = getpass.getpass('MQTT password: ')
    else:
        raise SystemExit('Provide the systemd MQTT credential or run in a terminal.')
    if not password or '\n' in password or '\r' in password:
        raise SystemExit('A single nonempty MQTT password is required.')
    return password


def run(args, monitor, stop):
    import paho.mqtt.client as mqtt
    prefix = 'pulse/' + args.node
    discovery = 'homeassistant/device/pulse_' + args.node + '/config'
    available = prefix + '/availability'
    refresh = threading.Event()
    rejected = threading.Event()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id='pulse_' + args.node)
    client.max_queued_messages_set(8)
    client.reconnect_delay_set(1, 60)
    client.will_set(available, 'offline', qos=1, retain=True)
    if not args.plain_lan:
        client.tls_set_context(ssl.create_default_context(cafile=args.ca))
    else:
        print('Unencrypted MQTT. Use only on a trusted private network.', file=sys.stderr)
    client.username_pw_set(args.username, mqtt_password())

    def connected(c, userdata, flags, reason, properties):
        if reason.is_failure:
            print('MQTT connection refused:', reason, file=sys.stderr)
            if reason.value in (134, 135):
                rejected.set()
                stop.set()
            return
        c.subscribe('homeassistant/status', qos=1)
        refresh.set()
        print('MQTT connected.', flush=True)

    def message(c, userdata, msg):
        if msg.topic == 'homeassistant/status' and msg.payload == b'online':
            refresh.set()

    def failed(c, userdata):
        print('MQTT connection failed. Check host, port and TLS settings. Retrying…',
              file=sys.stderr, flush=True)

    def disconnected(c, userdata, flags, reason, properties):
        if not stop.is_set():
            print('MQTT disconnected. Retrying…', file=sys.stderr, flush=True)

    client.on_connect_fail, client.on_disconnect = failed, disconnected
    client.on_connect, client.on_message = connected, message
    client.connect_async(args.host, args.port or (1883 if args.plain_lan else 8883), 45)
    client.loop_start()
    print("Connecting to MQTT…", flush=True)
    last = None
    try:
        while not stop.is_set():
            if not client.is_connected():
                stop.wait(1)
                continue
            config, state = payload(monitor.sample(), args.node, args.interval)
            if refresh.is_set() or last != config:
                refresh.clear()
                info = client.publish(discovery, json.dumps(config), qos=1, retain=True)
                if info.rc != mqtt.MQTT_ERR_SUCCESS:
                    refresh.set()
                    stop.wait(2)
                    continue
                last = config
                client.publish(available, 'online', qos=1, retain=True)
                print(f"Published discovery for {len(state)} sensors.", flush=True)
            client.publish(prefix + '/state', json.dumps(state, allow_nan=False), retain=False)
            stop.wait(args.interval)
    finally:
        if client.is_connected():
            info = client.publish(available, 'offline', qos=1, retain=True)
            if info.rc == mqtt.MQTT_ERR_SUCCESS:
                info.wait_for_publish(timeout=3)
        client.disconnect()
        client.loop_stop()
    return 78 if rejected.is_set() else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--preview', action='store_true', help='Print readings without MQTT')
    mode.add_argument('--host', help='MQTT broker hostname or IP')
    parser.add_argument('--node', default=socket.gethostname().lower())
    parser.add_argument('--username', default='pulse')
    parser.add_argument('--port', type=int)
    parser.add_argument('--interval', type=int, default=15)
    security = parser.add_mutually_exclusive_group()
    security.add_argument('--ca', help='CA certificate for a private TLS broker')
    security.add_argument('--plain-lan', action='store_true', help='Explicitly use unencrypted MQTT')
    args = parser.parse_args()
    if not sys.platform.startswith('linux'):
        parser.error('The headless sampler requires Linux.')
    if args.host and args.host.lower() == 'ha_ip':
        parser.error('Replace HA_IP with the address of your MQTT broker.')
    if not re.fullmatch('[a-z0-9][a-z0-9_-]{0,62}', args.node):
        parser.error('Use --node with a short lowercase name, digits, underscores or hyphens.')
    if not 5 <= args.interval <= 3600 or (args.port is not None and not 1 <= args.port <= 65535):
        parser.error('Use an interval of 5–3600 seconds and a port of 1–65535.')
    from sensors import Monitor
    monitor = Monitor(allow_smart=False)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    try:
        monitor.sample()
        if stop.wait(2):
            return 0
        if args.preview:
            config, state = payload(monitor.sample(), args.node, args.interval)
            for key, entity in config['components'].items():
                value = state[key]
                print(entity['name'], '—' if value is None else f"{value} {entity['unit_of_measurement']}")
            return 0
        return run(args, monitor, stop)
    finally:
        monitor.close()


if __name__ == '__main__':
    sys.exit(main())
