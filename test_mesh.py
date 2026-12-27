"""Loopback integration tests. No LAN listener and no actual machine data."""
import json
import os
import socket
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import mesh
import profile_store


def metrics(load=25):
    return dict(cpu=dict(id='cpu',name='Processor',load=load,temp=53),
        ram=dict(id='ram',load=50,used=8*2**30,total=16*2**30),
        gpus=[dict(id='gpu0',name='Graphics',load=40,temp=49)],
        drives=[dict(id='d0',name='SSD',temp=41,load=8,read=130000,write=33000,
                     volumes=[dict(label='C:',total=10**12,used=7*10**11,percent=70)])],
        time=time.time(),helper=True,private='never shared')


def wait_for(test,timeout=9):
    deadline = time.monotonic()+timeout
    while time.monotonic()<deadline:
        if test():
            return
        time.sleep(.1)
    raise AssertionError('Timed out waiting for peer update')


class Group(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        with socket.socket() as s:
            s.bind(('127.0.0.1',0))
            self.port = s.getsockname()[1]
        self.nodes = [self.node(i) for i in range(4)]
        for i,node in enumerate(self.nodes):
            node.publish(metrics((i+1)*10),1)

    def node(self,i):
        node = mesh.Mesh(Path(self.tmp.name)/f'node{i}.json',self.port)
        self.addCleanup(node.close)
        return node

    def test_local_docker_consent_and_expiry(self):
        from linux_docker import Container
        node = self.nodes[0]
        node.connect('Mint','127.0.0.1')
        rows = [Container(f'{i:012x}'+'a'*52, 'cache', 'running', 'Up', 'redis:7') for i in range(85)]
        node.publish_docker(rows)
        self.assertNotIn('docker',node._packet())
        node.share_docker(True)
        node.publish_docker(rows)
        report = node._packet()['docker']
        self.assertEqual((report['Total'],len(report['Rows'])),(85,80))
        self.assertEqual(report['Rows'][0]['Id'],'0'*12)
        self.assertNotIn('redis:7',str(node.state))
        with patch('mesh.time.monotonic',return_value=time.monotonic()+21):
            self.assertNotIn('docker',node._packet())
        node.publish(metrics(),1,True)
        self.assertNotIn('docker',node._packet())
        node.disable()
        self.assertFalse(node.docker_enabled)
        self.assertIsNone(node.docker)
        node.close()
        restored = self.node(0)
        self.assertTrue(restored.state['share_docker'])
        restored.leave()
        restored.connect('Mint','127.0.0.1')
        self.assertFalse(restored.docker_enabled)

    def test_docker_alerts(self):
        from linux_docker import Container
        node = self.nodes[0]
        node.connect('Mint','127.0.0.1')
        node.share_docker(True)
        def send(state,status='Up',uid='a'):
            node.publish_docker([Container(uid*64,'cache',state,status,'redis:7')])
        send('exited')
        send('running')
        send('paused')
        send('running')
        self.assertFalse(node.docker_alerts())
        send('running','Up (unhealthy)')
        send('running','Up (unhealthy)')
        send('exited')
        send('dead')
        self.assertEqual(len(node.docker_alerts()),2)
        self.assertIn('Mint   ·   Stopped   ·   cache',node.docker_alerts()[0])
        self.assertIn('Unhealthy',node.docker_alerts()[1])
        node.docker_alerts(dismiss=True)
        send('running')
        send('exited',uid='b')
        send('running')
        node.publish_docker(None)
        send('exited')
        self.assertFalse(node.docker_alerts())
        send('running')
        send('exited')
        self.assertEqual(len(node.docker_alerts()),1)
        node.disable()
        self.assertFalse(node.docker_alerts())

    def test_mesh(self):
        a,b,c,d=self.nodes
        self.assertFalse(any(n.active for n in self.nodes))
        a.connect('Atlas','127.0.0.1')
        code = a.invite()
        b.connect('Birch','127.0.0.2',code)
        with self.assertRaises(mesh.ERRORS):
            d.connect('Denied','127.0.0.4',code)
        self.assertFalse(d.active)
        c.connect('Cove','127.0.0.3',b.invite())
        def loads(node):
            return {p['name']:p['data']['cpu']['load'] for p in node.overview() if p['status']=='Live'}
        wait_for(lambda: all(len(loads(n))==2 for n in (a,b,c)))
        self.assertEqual(loads(a),{'Birch':20,'Cove':30})
        self.assertEqual(loads(b),{'Atlas':10,'Cove':30})
        self.assertEqual(loads(c),{'Atlas':10,'Birch':20})
        self.assertNotIn('private',str(a.overview()))
        self.assertNotIn('Processor',a.path.read_text())
        a.close()
        b.publish(metrics(55),1)
        c.publish(metrics(68),1)
        wait_for(lambda: loads(c).get('Birch')==55 and loads(b).get('Cove')==68)
        def online_pair():
            b.publish(metrics(55),1)
            c.publish(metrics(68),1)
            return 'Atlas' not in loads(c)
        wait_for(online_pair,timeout=15)
        self.assertEqual(loads(c),{'Birch':55})
        restarted = self.node(0)
        restarted.publish(metrics(88),5)
        b.publish(metrics(55),5)
        c.publish(metrics(68),5)
        wait_for(lambda: all(loads(n).get('Atlas')==88 for n in (b,c)))
        restarted.disable()
        self.assertFalse(restarted.active)
        restarted.enable()
        wait_for(lambda:len(loads(restarted))==2)
        restarted.leave()
        self.assertFalse(restarted.path.exists())
        self.assertFalse(restarted.active)

    def test_invite_and_schema(self):
        a,b,c,d=self.nodes
        a.connect('Atlas','127.0.0.1')
        invitation=a.invite()
        a.cancel_invite()
        with self.assertRaises(mesh.ERRORS):
            b.connect('Birch','127.0.0.2',invitation)
        self.assertFalse(b.active)
        expired=a.invite()
        a.invitation=(0,a.invitation[1])
        with self.assertRaises(mesh.ERRORS):
            b.connect('Birch','127.0.0.2',expired)
        old=a.invite()
        fresh=a.invite()
        with self.assertRaises(mesh.ERRORS):
            b.connect('Birch','127.0.0.2',old)
        self.assertEqual(a.overview(),[])
        b.connect('Birch','127.0.0.2',fresh)
        b.leave()
        c.connect('Rejoined','127.0.0.2',a.invite())
        self.assertEqual([p['name'] for p in a.overview()],['Rejoined'])
        with self.assertRaises(ValueError):
            mesh.address('8.8.8.8')
        with self.assertRaises(ValueError):
            mesh.address('0.0.0.0')
        with self.assertRaises(ValueError):
            mesh.snapshot(metrics(float('nan')))
        data=metrics()
        data['drives']*=1000
        with self.assertRaises(ValueError):
            mesh.snapshot(data)
        self.assertEqual(mesh.parse_invite(a.invite())[0],'127.0.0.1')

    def test_pause_resume(self):
        node=self.nodes[0]
        node.connect('Test','127.0.0.4')
        for _ in range(6):
            time.sleep(.05)
            node.disable()
            node.enable()
            self.assertTrue(node.active)

    def test_private_group_storage_and_migration(self):
        local = self.nodes[0]
        local.connect('Atlas','127.0.0.1')
        local.disable()
        original = local.state.copy()
        local.close()
        if os.name=='nt':
            self.assertNotIn(original['key'],local.path.read_text())
            self.assertNotIn('Atlas',local.path.read_text())
            local.path.write_text(json.dumps(original))
            restored = self.node(0)
            self.assertEqual(original,restored.state)
            self.assertNotIn(original['key'],local.path.read_text())
            self.assertIn('windows_dpapi',local.path.read_text())
        else:
            self.assertEqual(local.path.stat().st_mode & 0o777,0o600)
            self.assertEqual(original,self.node(0).state)
            local.path.chmod(0o644)
            self.assertTrue(self.node(0).profile_error)

    def test_invalid_profiles_stay_closed_and_are_preserved(self):
        local = self.nodes[0]
        local.connect('Atlas','127.0.0.1')
        original = local.state.copy()
        local.close()
        for invalid in (dict(original,enabled=1),dict(original,host='8.8.8.8'),
                        {'windows_dpapi':'invalid'},dict(original,peers={'bad':original})):
            profile_store.write_json(local.path,invalid)
            loaded = self.node(0)
            self.assertFalse(loaded.active)
            self.assertIsNone(loaded.state)
            self.assertTrue(loaded.profile_error)
            loaded.reconnect()
            with self.assertRaises(ValueError):
                loaded.connect('Another','127.0.0.1')
            self.assertEqual(json.loads(local.path.read_text()),invalid)
        local.path.write_bytes(b' '*(profile_store.MAX_PROFILE+1))
        self.assertTrue(self.node(0).profile_error)

    def test_members_and_incoming_records_validated_before_saving(self):
        local = self.nodes[0]
        local.connect('Atlas','127.0.0.1')
        peer = dict(local._self(),id='6'*24,host='127.0.0.2',name='Other')
        known = local.path.read_bytes()
        for changes in (dict(paused=0),dict(interval=True),
                        dict(members=[dict(peer,id='7'*24,host='10.0.0.3')]),
                        dict(members=[dict(peer,id='7'*24)]),dict(peer=dict(peer,host=123))):
            packet = dict(local._packet(),peer=peer)
            packet.update(changes)
            with self.assertRaises(ValueError):
                local._accept(packet,'127.0.0.2')
            self.assertFalse(local.overview())
            self.assertEqual(known,local.path.read_bytes())
        with self.assertRaises(ValueError):
            mesh.endpoint('192.168.1.2','127.0.0.1')

    def test_pausing_invalidates_invitation_and_ends_pending_exchanges(self):
        local = self.nodes[0]
        local.connect('Atlas','127.0.0.1')
        local.invite()
        with socket.socket() as incoming:
            incoming.bind(('127.0.0.2',0))
            incoming.settimeout(1)
            incoming.connect(('127.0.0.1',self.port))
            wait_for(lambda:len(local.inbound)==1)
            local.disable()
            self.assertFalse(local.inbound)
            self.assertIsNone(local.invitation)
            try:
                self.assertFalse(incoming.recv(1))
            except ConnectionResetError:
                pass

    def test_late_metrics_cannot_undo_rejoin(self):
        host,old,new,_ = self.nodes
        host.connect('Atlas','127.0.0.1')
        old.connect('Birch','127.0.0.2',host.invite())
        with old.lock:
            late=old._packet()
        old.leave()
        new.connect('Rejoined','127.0.0.2',host.invite())
        with host.lock:
            host._accept(late,'127.0.0.2')
            self.assertEqual([p['name'] for p in host.overview()],['Rejoined'])
            self.assertNotIn(late['peer']['id'],host.events)
            self.assertNotIn(late['peer']['id'],host.path.read_text())

    def test_stale(self):
        node=self.nodes[0]
        node.connect('Test','127.0.0.4')
        node.current=(metrics(),1,False,time.monotonic()-60)
        self.assertIsNone(node._packet()['data'])
        node.publish(metrics(),1,True)
        self.assertTrue(node._packet()['paused'])


if __name__=='__main__':
    unittest.main()

