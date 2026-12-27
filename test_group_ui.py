"""UI journey using isolated, private loopback peers."""
import socket
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
import tkinter as tk

import mesh
import linux_docker
import pulse
from test_mesh import metrics


class NetworkUI(unittest.TestCase):
    def test_all_views(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port=sock.getsockname()[1]
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(pulse,'SETTINGS',Path(folder)/'cfg.json'), \
                patch.object(pulse,'Mesh',lambda path:mesh.Mesh(path,port)), \
                patch.object(mesh,'interfaces',return_value=[('127.0.0.1','Test loopback')]):
            root=tk.Tk()
            errors=[]
            root.report_callback_exception=lambda *a:errors.append(a)
            app=pulse.Pulse(root)
            peer=mesh.Mesh(Path(folder)/'independent.json',port)
            def pump(duration=.1,until=None):
                start=time.monotonic()
                while time.monotonic()-start<duration:
                    root.update()
                    if until and until():
                        return
                    time.sleep(.01)
                if until and not until():
                    self.fail('UI did not reach expected state. '+str(errors))

            def click(key):
                x,y,z,t=dict(app.targets)[key]
                app.canvas.event_generate('<Button-1>',x=round((x+z)*app.scale/2),
                    y=round((y+t)*app.scale/2)-app.offset)
                pump()
            def items(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from items(child)
            def button(label):
                return next((b for b in items(app.popup) if isinstance(b,tk.Button) and
                             b.cget('text')==label),None)
            def press(label):
                btn=button(label)
                self.assertIsNotNone(btn,label)
                btn.invoke()
                pump()
            def fields():
                return [field for field in items(app.popup) if isinstance(field,tk.Entry)]
            try:
                pump(7,lambda:app.data is not None)
                click('center')
                self.assertTrue(pulse.preferences()['center'])
                self.assertFalse(app.mesh.active)
                click('create')
                fields()[0].delete(0,'end')
                fields()[0].insert(0,'Studio PC')
                press('Create & invite')
                pump(3,lambda:button('Copy invitation') is not None)
                invite=fields()[0].get()
                self.assertTrue(invite.startswith('127.0.0.1 '))
                peer.publish(metrics(33),5)
                peer.connect('Workbench','127.0.0.2',invite)
                pump(4,lambda:button('Done') is not None)
                press('Done')
                key='pc:'+peer.state['id']
                pump(7,lambda:key in dict(app.targets) and app.mesh.overview()[0]['data'])
                click(key)
                self.assertEqual(app.remote,peer.state['id'])
                click('gpu')
                self.assertEqual(app.remote_closed,['gpu'])
                self.assertEqual(app.cfg['closed'],[])
                click('back')
                click('local')
                self.assertFalse(pulse.preferences()['center'])
                self.assertTrue(app.mesh.active)
                click('center')
                def collect(cancel, results, sizes):
                    row = linux_docker.Container('a'*64,'cache','running','Up','redis:7')
                    results.put(([row], 'Sample', False))
                with patch('group_ui.os') as system, patch.object(pulse,'WIN',False), \
                        patch.object(linux_docker,'collect',collect):
                    system.name = 'posix'
                    click('group')
                    share = next(w for w in items(app.popup) if isinstance(w,tk.Checkbutton))
                    self.assertFalse(app.mesh.docker_enabled)
                    share.invoke()
                    pump(3,lambda:app.mesh.docker is not None)
                    self.assertIsNone(app.docker_window)
                    self.assertEqual(app.mesh._packet()['docker']['Rows'][0]['Name'],'cache')
                    share.invoke()
                    self.assertNotIn('docker',app.mesh._packet())
                press('Pause sharing')
                self.assertFalse(app.mesh.active)
                press('Resume sharing')
                self.assertTrue(app.mesh.active)
                # A recording mock retains the Tk parent in its call history,
                # which can release the interpreter on a later worker thread.
                with patch('tkinter.messagebox.askyesno',new=lambda *args,**kw:True):
                    press('Leave group')
                self.assertIsNone(app.mesh.state)
                click('join')
                fields()[1].insert(0,peer.invite())
                press('Join group')
                pump(5,lambda:app.mesh.active)
                pump(.3)
                self.assertFalse(app.popup.winfo_exists())
                self.assertFalse(errors,errors)
            finally:
                peer.close()
                app.close()

if __name__=='__main__':
    unittest.main()
