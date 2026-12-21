"""Sensor and dashboard regression tests. GUI tests require a desktop."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import linux_native as linux
import sensors
import pulse
from dashboard import Dashboard, ICONS


class Counters(unittest.TestCase):
    def test_ryzen_and_sata(self):
        rows = [('/amdcpu/0','Ryzen','Temperature','Core (Tctl/Tdie)',52.125),
                ('/amdcpu/0','Ryzen','Temperature','CCD1 (Tdie)',54.25),
                ('/ssd/0','SSD 4TB ','Temperature','Temperature',61),
                ('/nvme/2','NVMe','Temperature','Critical Temperature',84)]
        self.assertEqual(sensors.cpu_sensor(rows),52.125)
        self.assertEqual(sensors.disk_sensor(rows,'PhysicalDrive0','SSD 4TB',True),61)
        self.assertIsNone(sensors.disk_sensor(rows,'PhysicalDrive2','NVMe',True))

    def test_rates(self):
        self.assertEqual(sensors.rates((1,0,10,20),(3,.5,110,220)), (25.,50.,100.))
        self.assertEqual(sensors.rates((1,0,10,20),(3,3,10,20)),(100.,0.,0.))
        for old in (None,(2,1,1,1),(0,0,4,8)):
            self.assertEqual(sensors.rates(old,(2,1,2,3)),(None,None,None))

    def test_monitor_provider(self):
        rows = [('/amdcpu/0','AMD','Temperature','CPU Core #2',80),
                ('/amdcpu/0','AMD','Temperature','Core (Tctl/Tdie)',55),
                ('/hdd/1','SSD','Temperature','Temperature',39),
                ('/gpu-intel/1','Intel','Load','GPU Core',33),
                ('/gpu-intel/1','Intel','Temperature','GPU Core',53)]
        self.assertEqual(sensors.cpu_sensor(rows),55)
        self.assertEqual(sensors.disk_sensor(rows,'PhysicalDrive1','SSD',True),39)
        self.assertIsNone(sensors.disk_sensor(rows,'PhysicalDrive2','SSD',False))
        cards = []
        sensors.extra_gpus(rows,cards)
        self.assertEqual([(c['load'],c['temp']) for c in cards],[(33,53)])

    @unittest.skipUnless(os.name=='nt','Windows')
    def test_windows(self):
        import win_native as win
        smart = bytearray(528)
        smart[18] = 194
        smart[23] = 42
        self.assertEqual(win.smart_temp(smart),42)
        self.assertIsNone(win.smart_temp(b''))
        with patch.object(win,'prop',return_value=bytes(12)+b'\1'+bytes(13)+b'\x31\0'):
            self.assertEqual(win.temperature('PhysicalDrive2',17),49)
        with patch.object(win,'prop',side_effect=[None,bytes(49)+b'\x3f\1']):
            self.assertEqual(win.temperature('PhysicalDrive2',17),46)

    def test_sysfs(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(linux,'SYS',Path(folder)):
            def write(path,data):
                full = Path(folder,path)
                full.parent.mkdir(parents=True, exist_ok=True)
                full.write_text(data)
            write('class/hwmon/hwmon1/name','k10temp')
            write('class/hwmon/hwmon1/temp1_input','59000')
            write('class/hwmon/hwmon1/temp2_label','Tdie')
            write('class/hwmon/hwmon1/temp2_input','56000')
            write('class/drm/card0/device/vendor','0x1002')
            write('class/drm/card0/device/gpu_busy_percent','75')
            write('class/drm/card0/device/hwmon/hwmon3/temp1_input','49000')
            write('block/nvme0n1/device/model','Test Disk')
            write('block/nvme0n1/device/hwmon/hwmon4/temp1_input','42000')
            write('block/nvme0n1/stat','1 0 100 4 5 6 20 0 0 520 4')
            self.assertEqual(linux.cpu_temperature(),56)
            self.assertEqual(list(linux.gpus())[0][2:],(75,49))
            disk,name,mounts,dirs = next(linux.volumes([SimpleNamespace(device='/dev/nvme0n1',mountpoint='/')]))
            self.assertEqual((name,mounts),('Test Disk',['/']))
            self.assertEqual(linux.temperature(disk,dirs),42)
            self.assertEqual(linux.performance(disk,[])[1:],(.52,51200,10240))
            self.assertIsNone(linux.performance('missing',[]))

    def test_empty(self):
        d = dict(cpu=dict(id='cpu',load=5,temp=None,name='CPU'),drives=[],gpus=[],
                 ram=dict(load=20,used=20,total=100),time=time.time())
        for width in (660,820):
            for scale in (1,1.25,1.5):
                scene = Dashboard(width,scale,pulse.DEFAULT,{})
                self.assertEqual(scene.render(d).width,round(scale*width))
                self.assertTrue(all(k in dict(scene.targets) for k in ICONS))


class Desktop(unittest.TestCase):
    @unittest.skipUnless(os.name=='nt','Windows')
    def test_service_replaces_uac(self):
        import win_native
        with tempfile.TemporaryDirectory() as folder, patch.object(pulse,'SETTINGS',Path(folder)/'cfg.json'), \
             patch.object(pulse.sensor_setup,'detect',return_value=pulse.sensor_setup.Detection(reader='installed')), \
             patch.object(win_native,'service_installed',return_value=True), \
             patch.object(win_native,'helper_readings',return_value=None), \
             patch.object(win_native,'start_helper') as elevate:
            pulse.SETTINGS.write_text('{"extra": true, "interval": 2}')
            root = pulse.tk.Tk()
            app = pulse.Pulse(root)
            try:
                end = time.monotonic()+1.1
                while time.monotonic()<end:
                    root.update()
                    time.sleep(.02)
                self.assertTrue(app.on_demand)
                self.assertFalse(pulse.preferences()['extra'])
                self.assertEqual(pulse.preferences()['interval'],2)
                elevate.assert_not_called()
            finally:
                app.close()

    def test_interactions(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(pulse,'SETTINGS',Path(folder)/'cfg.json'):
            r = pulse.tk.Tk()
            errors = []
            r.report_callback_exception = lambda *a: errors.append(a)
            app = pulse.Pulse(r)
            def pump(sec):
                end = time.monotonic()+sec
                while time.monotonic()<end:
                    r.update()
                    time.sleep(.01)
            def click(key):
                a,b,c,d = dict(app.targets)[key]
                app.canvas.event_generate('<Button-1>',x=int((a+c)*app.scale/2),
                                          y=int((b+d)*app.scale/2)-app.offset)
                pump(.12)
            try:
                for _ in range(60):
                    pump(.1)
                    if app.data: break
                self.assertIsNotNone(app.data)
                click('pause')
                stamp = app.data['time']
                self.assertTrue(app.paused)
                for key in ICONS: click(key)
                self.assertEqual(set(pulse.preferences()['closed']),set(ICONS))
                self.assertLess(app.full,400*app.scale)
                for key in reversed(ICONS): click(key)
                self.assertEqual(app.data['time'],stamp)
                click('pause')
                pump(1.2)
                self.assertGreater(app.data['time'],stamp)
                click('settings')
                def descendants(widget):
                    for child in widget.winfo_children():
                        yield child
                        yield from descendants(child)
                for row in descendants(app.popup):
                    for button in row.winfo_children():
                        if isinstance(button,pulse.tk.Button) and button.cget('text') in ('2 sec','Fahrenheit','On'): button.invoke()
                self.assertEqual(pulse.preferences(),dict(pulse.DEFAULT,interval=2,fahrenheit=True,top=True))
                app.popup.destroy()
                click('details')
                self.assertTrue(app.popup.winfo_exists())
                app.popup.destroy()
                r.geometry('680x390')
                pump(.2)
                app.scroll(850)
                self.assertGreater(app.offset,0)
                self.assertFalse(errors,errors)
            finally:
                app.close()
            self.assertFalse(app.worker.is_alive())


if __name__ == '__main__':
    unittest.main()



