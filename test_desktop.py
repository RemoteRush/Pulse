"""Background operation and login tests, with isolated profiles and loopback."""
from pathlib import Path
import os
import socket
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import patch

import desktop
import pulse
import mesh
from test_mesh import metrics


class Background(unittest.TestCase):
    @unittest.skipUnless(desktop.WIN,'Windows')
    def test_tray_menu(self):
        import queue
        actions=queue.Queue()
        tray=desktop.WindowsTray(actions.put)
        try:
            with patch.object(tray.gui,'SetForegroundWindow'), \
                    patch.object(tray.gui,'TrackPopupMenu',return_value=len(desktop.MENU)):
                tray.gui.PostMessage(tray.hwnd,tray.message,1,tray.con.WM_RBUTTONUP)
                self.assertEqual(actions.get(timeout=3),'quit')
        finally:
            tray.close()
        self.assertFalse(tray.thread.is_alive())

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def test_login(self):
        path = self.folder/('Temporary.lnk' if desktop.WIN else 'sample.desktop')
        with patch.object(desktop,'startup_file',return_value=path):
            self.assertFalse(desktop.login_enabled())
            desktop.set_login(True)
            self.assertTrue(desktop.login_enabled())
            desktop.set_login(True)
            self.assertEqual(len(list(self.folder.iterdir())),1)
            if desktop.WIN:
                self.assertTrue(desktop.shortcut(path).Arguments.endswith('--tray'))
            else:
                self.assertIn('"--tray"',path.read_text())
            self.assertEqual(desktop.login_mode(),'tray')
            desktop.set_login('dashboard')
            self.assertEqual(desktop.login_mode(),'dashboard')
            self.assertTrue(desktop.login_enabled())
            self.assertEqual(desktop.command('dashboard')[-1],'--login-dashboard')
            desktop.set_login(False)
            self.assertFalse(path.exists())

    def test_linux_dashboard_login(self):
        path = self.folder/'sample.desktop'
        with patch.object(desktop,'WIN',False), patch.object(desktop,'startup_file',return_value=path):
            desktop.set_login('dashboard')
            self.assertEqual(desktop.login_mode(),'dashboard')
            self.assertIn('"--login-dashboard"',path.read_text())
            desktop.set_login('tray')
            self.assertEqual(desktop.login_mode(),'tray')
            desktop.set_login(False)

    def test_single_instance(self):
        a=desktop.Instance(self.folder,False)
        self.addCleanup(a.close)
        self.assertTrue(a.primary)
        b=desktop.Instance(self.folder,True)
        self.assertFalse(b.primary)
        b.close()
        self.assertFalse(a.requested())
        c=desktop.Instance(self.folder,False)
        self.assertFalse(c.primary)
        c.close()
        self.assertTrue(a.requested())
        self.assertFalse(a.requested())
        a.close()
        d=desktop.Instance(self.folder,True)
        self.assertTrue(d.primary)
        d.close()

    def test_missing_tray_fallback(self):
        from unittest.mock import Mock
        app = Mock(instance=True,hidden=True,tray=None,shortcut=None,exiting=False,
                   last_activation=float('inf'),retry_network=float('inf'),tray_deadline=0)
        pulse.Pulse.pump_desktop(app)
        pulse.Pulse.pump_desktop(app)
        app.show.assert_called_once()
        self.assertIsNone(app.tray_deadline)

    def test_network_late(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port=sock.getsockname()[1]
        file=self.folder/'network.json'
        sender=mesh.Mesh(file,port)
        sender.connect('Desktop','127.0.0.1')
        sender.close()
        with patch.object(mesh,'listener',side_effect=OSError('not ready')):
            new=mesh.Mesh(file,port)
            self.assertFalse(new.active)
        new.reconnect()
        self.assertTrue(new.active)
        new.disable()
        new.reconnect()
        self.assertFalse(new.active)
        new.close()

    def test_hidden_monitor(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port=sock.getsockname()[1]
        profile=self.folder/'monitor'
        directory=profile/'PulseMonitor'
        directory.mkdir(parents=True)
        group=mesh.Mesh(directory/'group.json',port)
        group.connect('Office','127.0.0.1')
        peer=mesh.Mesh(self.folder/'peer.json',port)
        peer.connect('Home','127.0.0.2',group.invite())
        group.close()
        self.addCleanup(peer.close)
        class Sampler:
            i = 0
            def sample(self):
                self.i = self.i%98+1
                return metrics(self.i)
            def close(self):
                pass
        with patch.object(pulse,'SETTINGS',directory/'preferences.json'), \
                patch.object(pulse,'Mesh',lambda path:mesh.Mesh(path,port)), \
                patch.object(pulse,'Monitor',Sampler):
            root=tk.Tk()
            errors=[]
            root.report_callback_exception=lambda *args:errors.append(args)
            instance=desktop.Instance(directory,True)
            self.addCleanup(instance.close)
            app=pulse.Pulse(root,instance,hidden=True)
            def until(condition,seconds=12):
                end=time.monotonic()+seconds
                while not condition() and time.monotonic()<end:
                    root.update()
                    time.sleep(.02)
                self.assertTrue(condition(),errors)
            try:
                self.assertIsNotNone(app.tray)
                until(lambda:peer.overview()[0]['status']=='Live')
                self.assertEqual(root.state(),'withdrawn')
                self.assertIsNone(app.photo)
                first=peer.overview()[0]['data']['cpu']['load']
                until(lambda:peer.overview()[0]['data']['cpu']['load']!=first)
                self.assertEqual(root.state(),'withdrawn')
                if desktop.WIN:
                    t=app.tray
                    t.gui.PostMessage(t.hwnd,t.message,1,t.con.WM_LBUTTONUP)
                else:
                    import ctypes as c
                    from linux_tray import function,P
                    function(app.tray.gtk,'gtk_menu_item_activate',None,P)(app.tray.items['show'])
                until(lambda:root.state()=='normal')
                until(lambda:app.photo is not None)
                app.window_close()
                self.assertEqual(root.state(),'withdrawn')
                second=peer.overview()[0]['data']['cpu']['load']
                until(lambda:peer.overview()[0]['data']['cpu']['load']!=second)
                second_launch=desktop.Instance(directory,False)
                second_launch.close()
                until(lambda:root.state()=='normal')
                app.tray_actions.put('center')
                until(lambda:app.cfg['center'])
                self.assertEqual(app.mesh.overview()[0]['name'],'Home')
                self.assertFalse(errors,errors)
                app.tray_actions.put('quit')
                until(lambda:app.exiting)
                self.assertFalse(app.worker.is_alive())
                self.assertFalse(app.mesh.active)
            finally:
                if not app.exiting:
                    app.close()
