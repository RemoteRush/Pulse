import json
import unittest
from unittest.mock import patch

import linux_native
from pulse_mqtt import identity, payload


def fixture():
    return dict(cpu=dict(temp=60.625, load=44.7), ram=dict(load=53.1, used=17 * 2**30),
                gpus=[dict(id='card1', temp=57, load=97)],
                drives=[dict(id='sda', temp=None, load=26, read=0, write=1024,
                             volumes=[dict(label=m, used=2**30, total=2**31, percent=50)
                                      for m in ('/', '/mnt/PLEX', '/mnt/Random')])])


class Discovery(unittest.TestCase):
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
