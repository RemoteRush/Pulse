"""Install the Linux MQTT collector for the current non-root user."""
import argparse
import getpass
import os
from pathlib import Path
import re
import subprocess
import sys
import time


UNIT = 'pulse-mqtt.service'
CONFIG = '/etc/pulse-mqtt'
SERVICE = '/etc/systemd/system/' + UNIT
ROOT = Path(__file__).resolve().parent


def unit_text(root, uid, host, plain):
    # Only literal paths and DNS/IPv4 names may enter the system unit.
    if uid <= 0 or not re.fullmatch(r'/[a-zA-Z0-9_./+-]+', str(root)):
        raise ValueError('Use a non-root account and a plain absolute project path without spaces.')
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}', host):
        raise ValueError('Specify the MQTT broker IPv4 address or DNS name.')
    transport = ' --plain-lan' if plain else ''
    return f"""[Unit]
Description=Pulse Home Assistant MQTT monitor
After=network.target
RequiresMountsFor={root}

[Service]
Type=exec
User={uid}
WorkingDirectory={root}
LoadCredential=mqtt-password:{CONFIG}/mqtt-password
ExecStart={root}/.venv-ha/bin/python -B -u {root}/pulse_mqtt.py --host {host}{transport}
Restart=on-failure
RestartSec=20
RestartPreventExitStatus=78
TimeoutStopSec=20
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=read-only
UMask=0077

[Install]
WantedBy=multi-user.target
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', required=True)
    parser.add_argument('--plain-lan', action='store_true', help='Use unencrypted MQTT on port 1883')
    args = parser.parse_args()
    if not sys.platform.startswith('linux') or not Path('/run/systemd/system').is_dir():
        parser.error('This installer requires a Linux system running systemd.')
    if os.getuid() == 0 or not sys.stdin.isatty() or not sys.stderr.isatty():
        parser.error('Run as your regular user in a terminal, without sudo.')
    try:
        unit = unit_text(ROOT, os.getuid(), args.host, args.plain_lan)
    except ValueError as exc:
        parser.error(str(exc))
    python = ROOT / '.venv-ha/bin/python'
    if not python.is_file():
        parser.error('Create .venv-ha first. See HOME-ASSISTANT.md.')
    subprocess.run([python, '-B', '-c', 'import psutil, paho.mqtt.client, pulse_mqtt'],
                   check=True, cwd=ROOT)
    marker = 'Description=Pulse Home Assistant MQTT monitor\n'
    if Path(SERVICE).exists() and marker not in Path(SERVICE).read_text():
        parser.error('An unrelated service already uses this name.')
    if args.plain_lan:
        print('MQTT credentials and readings will cross the local network unencrypted.')
    print('Installing pulse-mqtt.service. Authenticate with your Linux sudo password if prompted.')
    subprocess.run(['sudo', '-v'], check=True)
    password = getpass.getpass('MQTT password for pulse: ')
    if not password:
        parser.error('Password required.')

    def sudo(*command, data=None):
        subprocess.run(['sudo', '-n', *command], input=data, check=True)

    sudo('install', '-d', '-m', '0700', CONFIG)
    sudo('install', '-m', '0600', '/dev/stdin', CONFIG + '/mqtt-password',
         data=password.encode('utf-8'))
    sudo('install', '-m', '0644', '/dev/stdin', SERVICE, data=unit.encode('utf-8'))
    sudo('systemctl', 'daemon-reload')
    sudo('systemctl', 'enable', UNIT)
    sudo('systemctl', 'restart', UNIT)
    time.sleep(6)
    sudo('journalctl', '--unit', UNIT, '--no-pager', '-n', '12', '-o', 'cat')
    sudo('systemctl', 'is-enabled', UNIT)
    sudo('systemctl', 'is-active', UNIT)


if __name__ == '__main__':
    main()
