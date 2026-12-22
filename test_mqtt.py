import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import linux_native
import install_mqtt_service as service
import pulse_mqtt
import sensors
from pulse_mqtt import identity, payload


def fixture():
    return dict(cpu=dict(temp=60.625, load=44.7), ram=dict(load=53.1, used=17 * 2**30),
                gpus=[dict(id='card1', temp=57, load=97)],
                drives=[dict(id='sda', temp=None, load=26, read=0, write=1024,
                             volumes=[dict(label=m, used=2**30, total=2**31, percent=50)
                                      for m in ('/', '/mnt/PLEX', '/mnt/Random')])])


class BootService(unittest.TestCase):
    def test_unit(self):
        text = service.unit_text('/home/test/Pulse', 1000, 'broker.local', True)
        self.assertIn('User=1000\n', text)
        self.assertIn('WantedBy=multi-user.target', text)
        self.assertIn('LoadCredential=mqtt-password:', text)
        self.assertIn('Restart=on-failure', text)
        self.assertIn('--host broker.local --plain-lan', text)
        self.assertNotIn('--plain-lan', service.unit_text('/opt/pulse', 1000, 'broker', False))
        for path, uid, host in [('/opt/pulse', 0, 'server'), ('/opt/%i', 1000, 'server'),
                                ('/opt/pulse', 1000, 'broker\nUser=root')]:
            with self.assertRaises(ValueError):
                service.unit_text(path, uid, host, True)

    def test_credential(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, CREDENTIALS_DIRECTORY=folder), \
                patch('getpass.getpass') as prompt:
            credential = Path(folder) / 'mqtt-password'
            with self.assertRaises(SystemExit):
                pulse_mqtt.mqtt_password()
            credential.write_text('  test $% pass  \n', encoding='utf-8')
            self.assertEqual(pulse_mqtt.mqtt_password(), '  test $% pass  ')
            credential.write_text('', encoding='utf-8')
            with self.assertRaises(SystemExit):
                pulse_mqtt.mqtt_password()
            prompt.assert_not_called()


class Discovery(unittest.TestCase):
    def test_preview_samples_disks_without_smart(self):
        with tempfile.TemporaryDirectory() as folder:
            hwmon = Path(folder)
            (hwmon / 'temp1_input').write_text('43850')
            disks = [('nvme0n1', 'SSD', [], [hwmon]), ('sda', 'HDD', [], [])]
            output = io.StringIO()
            with (patch('sys.platform', 'linux'),
                  patch('sys.argv', ['pulse_mqtt.py', '--preview', '--node', 'test']),
                  patch('sys.stdout', output), patch('signal.signal'),
                  patch('threading.Event.wait', return_value=False),
                  patch.object(sensors, 'WIN', False),
                  patch.object(sensors, 'native', linux_native),
                  patch.object(sensors, 'Nvidia', return_value=None),
                  patch.object(sensors.psutil, 'disk_partitions', return_value=[]),
                  patch.object(linux_native, 'volumes', return_value=disks),
                  patch.object(linux_native, 'temperature', wraps=linux_native.temperature) as temp,
                  patch('linux_native.subprocess.run') as run):
                self.assertEqual(pulse_mqtt.main(), 0)
                temp.assert_any_call('sda', [], allow_smart=False)
                run.assert_not_called()
            self.assertIn('nvme0n1 temperature 43.85', output.getvalue())
            self.assertIn('sda temperature —', output.getvalue())

    def test_metrics(self):
        cfg, values = payload(fixture(), 'test-server', 15)
        self.assertEqual(cfg['state_topic'], 'pulse/test-server/state')
        self.assertEqual(cfg['availability_topic'], 'pulse/test-server/availability')
        self.assertEqual(values.keys(), cfg['components'].keys())
        names = {c['name']: values[k] for k, c in cfg['components'].items()}
        self.assertEqual(names['RAM used'], 17)
        self.assertEqual(names['CPU temperature'], 60.625)
        self.assertEqual(names['GPU card1 usage'], 97)
        self.assertEqual(names['sda read'], 0)
        self.assertIsNone(names['sda temperature'])
        self.assertEqual(names['/mnt/PLEX usage'], 50)
        self.assertEqual(names['/mnt/Random used'], 1)
        self.assertEqual(names['/ total'], 2)
        self.assertNotIn('password', json.dumps(cfg))

    def test_timeshift_does_not_change_discovery(self):
        data = fixture()
        expected = payload(data, 'host', 15)
        volumes = data['drives'][0]['volumes']
        for path in ('/run/timeshift/123/backup', '/var/run/timeshift/456/backup'):
            volumes.append(dict(volumes[-1], label=path))
        self.assertEqual(payload(data, 'host', 15), expected)
        volumes.append(dict(volumes[-1], label='/mnt/timeshift'))
        self.assertIn('mount_' + identity('/mnt/timeshift') + '_usage', payload(data, 'host', 15)[1])

    def test_ids(self):
        self.assertNotEqual(identity('/mnt/A'), identity('/mnt/a'))
        self.assertNotEqual(identity('/mnt/A B'), identity('/mnt/A-B'))
        data = fixture()
        first, _ = payload(data, 'host', 15)
        data['drives'][0]['volumes'].reverse()
        data['cpu']['temp'] = None
        self.assertEqual(first, payload(data, 'host', 15)[0])
        second, _ = payload(data, 'other', 15)
        ids = lambda cfg: {e['unique_id'] for e in cfg['components'].values()}
        self.assertTrue(ids(first).isdisjoint(ids(second)))

    def test_no_smart(self):
        with patch('linux_native.subprocess.run') as run:
            self.assertIsNone(linux_native.temperature('sda', [], allow_smart=False))
            run.assert_not_called()
