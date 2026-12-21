"""Optimizer regression tests. Only disposable fixtures may be modified."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,Mock
import os
import subprocess
import sys
import tempfile
import time
import tkinter as tk
import unittest

import psutil
import cleanup
import desktop
import optimizer
import processes
import pulse
from dashboard import Dashboard

class LogDetails(unittest.TestCase):
    def test_outcome_privacy(self):
        outcomes = {processes.App(21,1,str(Path("private")/"editor.exe"),"Editor"):None,
                    cleanup.File("cache",Path("private/document"),512,1,()):None,
                    cleanup.File("cache",Path("private/second"),512,1,()):None,
                    cleanup.File("cache",Path("private/third"),512,1,()):"File in use"}
        details = list(optimizer.outcome_details(outcomes))
        self.assertEqual(len(details),3)
        self.assertIn("editor.exe (PID 21)",details[0])
        self.assertIn("2 files (1.0 KiB)",details[1])
        self.assertIn("File in use",details[2])
        self.assertNotIn("private",str(details))


# A Windows venv launcher waits for a second process that actually owns the
# Tk window. These fixtures use only the standard library and need its real PID.
FIXTURE_PYTHON = getattr(sys, '_base_executable', sys.executable) if os.name == 'nt' else sys.executable


class Files(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.temp = self.base/'Temp'
        self.temp.mkdir()
        rules = [replace(r,roots=(self.temp,)) for r in cleanup.rules()]
        setting = patch.object(cleanup,'rules',return_value=rules)
        setting.start()
        self.addCleanup(setting.stop)

    def old(self,name,days=45):
        path = self.temp/name
        path.write_bytes(b'item')
        when = time.time() - days*cleanup.DAY
        os.utime(path,(when,when))
        return path

    def test_preview_limits_and_exact_selection(self):
        keep = [self.old('report.txt'), self.old('new.tmp',5), self.old('new.log',12),
                self.old('setup.dmp',20), self.old('.secret.tmp'), self.old('file.tmp.exe')]
        (self.temp/'inside').mkdir()
        keep.append(self.old('inside/notes.tmp'))
        self.old('update.TMP',8)
        self.old('old.log')
        self.old('program.dmp')
        self.old('old.temp')
        scan = cleanup.scan()
        self.assertFalse(scan.limited)
        self.assertEqual({f.path.name for f in scan.files},
                         {'update.TMP','old.log','program.dmp','old.temp'})
        self.assertEqual(sum(i.size for i in scan.files),16)
        self.assertTrue(all(i.path.exists() for i in scan.files))
        late = self.old('late.tmp')
        target = scan.files[0]
        self.assertIsNone(cleanup.remove(target))
        self.assertFalse(target.path.exists())
        self.assertTrue(all(p.exists() for p in keep+[late]+[f.path for f in scan.files[1:]]))
        self.assertIsNotNone(cleanup.remove(target))
        with patch.object(cleanup,'MAX_FILES',1):
            self.assertTrue(cleanup.scan().limited)

    def test_changed_and_replaced_files(self):
        path = self.old('app.tmp')
        original, = cleanup.scan().files
        path.write_bytes(b'updated')
        self.assertTrue(cleanup.remove(original))
        self.assertEqual(path.read_bytes(),b'updated')
        self.old('app.tmp')
        current, = cleanup.scan().files
        path.rename(self.base/'saved')
        self.old('app.tmp')
        os.utime(path,ns=(current.modified,current.modified))
        self.assertTrue(cleanup.remove(current))
        self.assertTrue(path.exists())
        self.assertTrue(cleanup.remove(replace(current,path=self.base/'saved')))
        self.assertTrue((self.base/'saved').exists())
        self.assertTrue(cleanup.remove(replace(current,kind='dumps')))

    def test_link_and_directory_guards(self):
        path = self.old('data.tmp')
        target, = cleanup.scan().files
        try:
            os.link(path,self.base/'copy')
        except PermissionError:
            self.skipTest('Host disallows creating test hard links')
        self.assertFalse(cleanup.scan().files)
        self.assertTrue(cleanup.remove(target))
        self.assertTrue(path.exists())
        self.assertTrue(cleanup._link(SimpleNamespace(st_mode=0o100644,st_file_attributes=1024)))
        try:
            (self.temp/'alias.tmp').symlink_to(self.base/'copy')
        except (OSError,NotImplementedError):
            return
        self.assertFalse(cleanup.scan().files)
        self.temp.rename(self.base/'original')
        self.temp.symlink_to(self.base/'original',target_is_directory=True)
        self.assertFalse(cleanup.scan().files)
        self.assertTrue(cleanup.remove(target))

    def test_in_use_file(self):
        path = self.old('busy.tmp')
        item, = cleanup.scan().files
        with path.open('rb') as lock:
            if not cleanup.WIN:
                import fcntl
                self.assertIn(str(path),cleanup.in_use([item]))
                fcntl.flock(lock,fcntl.LOCK_EX)
            self.assertTrue(cleanup.remove(item))
        self.assertTrue(path.exists())
        self.assertNotIn(str(path),cleanup.in_use([item]))


class ProcessTests(unittest.TestCase):
    def test_windows_and_linux_engines(self):
        self.assertEqual(processes._windows_engines({'pid_5_luid_gpu':8,'pid_5_copy':15,
                          'pid_8_compute':134,'_Total':200}),{5:15,8:100})
        source = ('drm-driver: amdgpu\ndrm-client-id: 25\ndrm-pdev: card0\n'
                  'drm-engine-gfx: 800000000 ns\ndrm-engine-capacity-gfx: 2\n'
                  'drm-engine-blit: 200000000 ns\n')
        new = processes._drm_counters(source)
        self.assertEqual(len(new),2)
        self.assertEqual(processes._gpu_rate(new,{k:0 for k in new},1),40)
        self.assertIsNone(processes._gpu_rate(new,{},1))
        lower = dict.fromkeys(new,0)
        self.assertEqual(processes._gpu_rate(lower,new,1),0)
        self.assertEqual(new,lower)

    def test_rates_and_pid_reuse(self):
        s = processes.Sampler()
        self.addCleanup(s.close)
        s.count = 4
        s.drm = False
        readings = [[(100,'example',1,20,3300,600,900)],[(100,'example',1,22,3456,800,1500)],
                    [(100,'example',2,24,4000,812,1510)]]
        with patch.object(s,'readings',side_effect=readings), \
             patch.object(processes,'_protected',return_value=set()), \
             patch.object(processes.time,'monotonic',side_effect=[20,22,23]):
            self.assertIsNone(s.sample()[0].cpu)
            row, = s.sample()
            self.assertEqual((row.cpu,row.ram,row.read,row.write),(25,3456,100,300))
            row, = s.sample()
            self.assertEqual((row.cpu,row.read,row.write),(None,None,None))

    def test_live_sampler(self):
        s = processes.Sampler()
        try:
            first = s.sample()
            self.assertIn(os.getpid(),{r.pid for r in first})
            time.sleep(.1)
            rows = s.sample()
            own = next(r for r in rows if r.pid==os.getpid())
            self.assertTrue(0<=own.cpu<=100)
            self.assertGreater(own.ram,0)
            self.assertIsNone(own.app)
        finally:
            s.close()

    def test_protected_and_recycled_pids(self):
        me = psutil.Process()
        self.assertIsNone(processes._eligible(me,'spotify',processes._protected()))
        self.assertIsNone(processes._eligible(me,'system',set()))
        self.assertIsNone(processes._eligible(me,'chrome.exe',set()))
        fake = processes.App(me.pid,me.create_time()-10,me.exe(),'Spotify')
        with patch.object(processes,'_request_close') as close, \
             patch.object(psutil.Process,'kill') as kill:
            self.assertTrue(processes.close_apps([fake],force=True)[fake])
            close.assert_not_called()
            kill.assert_not_called()

    def test_graceful_and_force_choices(self):
        sample = processes.App(123,1,'example','Test')
        with patch.object(processes,'_verified') as verify, \
             patch.object(processes,'_request_close') as request, \
             patch.object(psutil,'wait_procs') as wait:
            p = verify.return_value
            wait.return_value = ([],[p])
            self.assertEqual(processes.close_apps([sample])[sample],'Still running')
            request.assert_called_once_with(p)
            p.kill.assert_not_called()
            verify.side_effect = [p,None]
            self.assertTrue(processes.close_apps([sample],True)[sample])
            p.kill.assert_not_called()
            verify.side_effect = [p,p]
            wait.side_effect = [([],[p]),([p],[])]
            self.assertIsNone(processes.close_apps([sample],True)[sample])
            p.kill.assert_called_once_with()

    def test_immediate_relaunch_reported_and_left_running(self):
        selected = processes.App(123,1,'/apps/player','Player')
        replacement = replace(selected,pid=456,started=2)
        original = Mock()
        fresh = Mock()
        fresh.pid = replacement.pid
        with patch.object(processes,'_verified',return_value=original), \
             patch.object(processes,'_request_close') as request, \
             patch.object(processes,'_protected',return_value=set()), \
             patch.object(processes,'_eligible',return_value=replacement), \
             patch.object(psutil,'pids',side_effect=[[123,222],[222,456]]), \
             patch.object(psutil,'Process',return_value=fresh) as lookup, \
             patch.object(psutil,'wait_procs',return_value=([original],[])), \
             patch.object(processes.time,'sleep'):
            report=processes.close_apps([selected],force=True)
            self.assertIn('new instance',report[selected])
            self.assertIn('456',report[selected])
            lookup.assert_called_once_with(456)
            request.assert_called_once_with(original)
            fresh.kill.assert_not_called()
            fresh.terminate.assert_not_called()

    def test_relaunch_ignores_another_installation(self):
        selected=processes.App(123,1,'/apps/player','Player')
        other=replace(selected,pid=456,started=2,exe='/other/player')
        results={selected:None}
        with patch.object(processes,'_protected',return_value=set()), \
             patch.object(processes,'_eligible',return_value=other), \
             patch.object(psutil,'pids',return_value=[111,456]), \
             patch.object(psutil,'Process'),patch.object(processes.time,'sleep'):
            processes._check_relaunches(results,{111})
            self.assertIsNone(results[selected])

    def test_close_disposable_app(self):
        # Only this new child is accepted by the temporary test policy.
        code = ('import tkinter as tk; w=tk.Tk(); w.title("Pulse disposable test");'
                'w.geometry("150x40+0+0"); w.update(); print("ready",flush=True);'
                'w.after(25000,w.destroy); w.mainloop()')
        with subprocess.Popen([FIXTURE_PYTHON,'-c',code],stdout=subprocess.PIPE,text=True) as child:
            try:
                self.assertEqual(child.stdout.readline().strip(),'ready')
                proc = psutil.Process(child.pid)
                app = processes.App(proc.pid,proc.create_time(),proc.exe(),'Disposable')
                def fixture(p,*args):
                    if p.pid==child.pid and (p.create_time(),p.exe())==(app.started,app.exe):
                        return app
                with patch.object(processes,'_eligible',side_effect=fixture):
                    self.assertIsNone(processes.close_apps([app])[app])
                child.wait(timeout=3)
            finally:
                if child.poll() is None:
                    child.terminate()

    def test_disposable_tray_app_exits_with_its_reviewed_helper_only(self):
        # The test app hides its window on WM_CLOSE / ignores SIGTERM, like a
        # tray app. It has a renderer plus an unrelated child that must survive.
        code = """
import signal,subprocess,sys,tkinter as tk
signal.signal(signal.SIGTERM,signal.SIG_IGN)
w=tk.Tk()
w.title('Pulse disposable tray test')
w.geometry('150x40+0+0')
w.protocol('WM_DELETE_WINDOW',w.withdraw)
helper = subprocess.Popen([sys.executable,'-c','import time; time.sleep(45)','--type=renderer'])
other = subprocess.Popen([sys.executable,'-c','import time; time.sleep(45)','separate-app'])
w.update()
print(helper.pid,other.pid,flush=True)
w.after(45000,w.destroy)
w.mainloop()
"""
        with subprocess.Popen([FIXTURE_PYTHON,'-c',code],stdout=subprocess.PIPE,text=True) as child:
            fixtures = []
            try:
                main = psutil.Process(child.pid)
                fixtures.append(main)
                renderer, other = [psutil.Process(int(p)) for p in child.stdout.readline().split()]
                fixtures.extend([renderer,other])
                identity = processes.App(main.pid,main.create_time(),main.exe(),'Disposable')
                def fixture(p,*args):
                    if p==main and (p.create_time(),p.exe())==(identity.started,identity.exe):
                        return identity
                with patch.object(processes,'_eligible',side_effect=fixture):
                    helpers = processes._helpers(main,identity,processes._protected())
                    self.assertEqual(list(helpers.values()),[renderer])
                    reviewed = replace(identity,helpers=tuple(helpers))
                    self.assertIsNone(processes.close_apps([reviewed],force=True)[reviewed])
                child.wait(timeout=3)
                self.assertFalse(renderer.is_running() and renderer.status()!=psutil.STATUS_ZOMBIE)
                self.assertTrue(other.is_running())
            finally:
                for p in fixtures:
                    try:
                        if p.is_running():
                            p.kill()
                    except psutil.NoSuchProcess:
                        pass
                if child.poll() is None:
                    child.kill()


class Layout(unittest.TestCase):
    def test_local_button_and_remote_isolation(self):
        from PIL import Image,ImageDraw
        for width in (660,710,787,788,820,1024):
            for center,status in ((False,'Paused'),(False,'Waiting'),(True,None),(True,'Live')):
                view = Dashboard(width,1,pulse.DEFAULT,{})
                view.im = Image.new('RGB',(width,80))
                view.d = ImageDraw.Draw(view.im)
                view.sharing = True
                view.navigation(center,status)
                buttons = dict(view.targets)
                if center and status:
                    self.assertNotIn('optimizer',buttons)
                else:
                    a,b,c,d = buttons['optimizer']
                    self.assertGreater(a,buttons['center'][2])
                    for k in ('settings','pause','sharing'):
                        if k in buttons:
                            self.assertLess(c,buttons[k][0])
        self.assertIn('optimizer',dict(desktop.MENU))


class Interactions(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name).resolve()
        self.errors = []
        self.root = root = tk.Tk()
        root.geometry('720x510')
        root.report_callback_exception = lambda *e:self.errors.append(e)
        self.addCleanup(self.teardown)
        self.app = processes.App(215,801,'/example/spotify','Spotify')
        self.rows = [processes.Row(215,'Spotify',1.2,100,4,10,40,self.app),
                     processes.Row(218,'Pulse',.2,200,None,None,None)]
        self.rows.extend(processes.Row(i+1000,'Example',None,20,None,None,None) for i in range(32))
        self.client = SimpleNamespace(root=root,scale=1,log=Mock())
        rules = [replace(r,roots=(self.dir,)) for r in cleanup.rules()]
        self.mock(cleanup,'rules',return_value=rules)
        self.mock(optimizer,'collect',new=self.collect)
        self.close_mock = self.mock(processes,'close_apps',return_value={self.app:None})

    def mock(self,module,attr,**kwargs):
        p = patch.object(module,attr,**kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def collect(self,out,stop,pause):
        out.put(('rows',self.rows))
        stop.wait(60)

    def teardown(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass
        self.client = self.root = None
        self.assertFalse(self.errors,self.errors)

    def pump(self,condition=lambda:True,seconds=12):
        end = time.monotonic()+seconds
        while True:
            self.root.update()
            if condition() or self.errors or time.monotonic()>=end:
                break
            time.sleep(.02)
        self.assertFalse(self.errors,self.errors)
        self.assertTrue(condition())

    def create_files(self):
        result = []
        for name in ('keep.tmp','delete.tmp','other.log'):
            path = self.dir/name
            path.write_bytes(b'sample')
            old = time.time()-60*cleanup.DAY
            os.utime(path,(old,old))
            result.append(path)
        return result

    def open(self):
        w = optimizer.Optimizer(self.client)
        self.pump(lambda:not w.scanning and bool(w.rows) and w.winfo_ismapped())
        return w

    def click(self,view,x,y):
        for action in ('<Button-1>','<ButtonRelease-1>'):
            view.event_generate(action,x=x,y=y)
        self.pump()

    def test_plan_review_opt_out_and_result(self):
        keep,delete,other = self.create_files()
        w = self.open()
        self.assertEqual(w.review_button.cget('state'),'disabled')
        self.click(w.file_list,26,25)
        self.click(w.app_list,26,25)
        self.assertEqual(len(w.selected_files),2)
        self.assertEqual(w.selected_apps,{self.app})
        w.review_button.invoke()
        self.pump()
        self.assertEqual(w.page,'review')
        self.assertTrue(w.force.get())
        self.assertIn('3 seconds',w.force_check.cget('text'))
        self.assertIn(str(keep),w.listing.get('1.0','end'))
        self.assertIn('PID 215',w.listing.get('1.0','end'))
        self.assertTrue(delete.exists())
        self.close_mock.assert_not_called()
        w.toggle_item(next(i for i,f in enumerate(w.review_items) if getattr(f,'path',None)==keep))
        w.back_button.invoke()
        self.pump()
        self.assertEqual(w.file_list.entries[0][-1],'partial')
        self.assertTrue(delete.exists())
        w.review_button.invoke()
        self.pump()
        self.assertEqual(len(w.review_items),2)
        self.click(w.listing,22,16)
        self.assertFalse(w.selected_apps)
        self.assertFalse(w.force_check.winfo_ismapped())
        w.run_button.invoke()
        self.pump(lambda:w.page=='results')
        self.close_mock.assert_not_called()
        self.assertTrue(keep.exists() and other.exists())
        self.assertFalse(delete.exists())
        self.assertIn('1 file deleted',w.review_total.cget('text'))
        w.run_button.invoke()
        self.pump(lambda:w.page=='live' and not w.scanning)
        self.assertFalse(w.selected_files or w.selected_apps)
        w.dismiss()
        w.sampler.join(2)
        self.assertFalse(w.sampler.is_alive())

    def test_table_filters_and_selection_stability(self):
        w = self.open()
        self.assertEqual(w.table.entries[0].pid,215)
        w.table.activate('ram')
        self.assertEqual(w.table.entries[0].pid,218)
        w.query.set('pulse')
        self.assertEqual([r.pid for r in w.table.entries],[218])
        w.query.set('215')
        self.assertEqual([r.name for r in w.table.entries],['Spotify'])
        w.query.set('')
        w.table.scroll('scroll',1,'pages')
        self.assertGreater(w.table.offset,0)
        w.freeze_button.invoke()
        w.toggle_app(self.app)
        new_app = replace(self.app,started=self.app.started+5)
        w.set_rows([replace(self.rows[0],app=new_app)])
        self.assertFalse(w.selected_apps)
        self.assertEqual(w.rows,self.rows)
        w.freeze_button.invoke()
        self.assertEqual(len(w.rows),1)
        w.toggle_app(new_app)
        w.review_button.invoke()
        self.pump()
        w.force_check.invoke()
        w.toggle_item(0)
        self.assertFalse(w.force.get())
        self.assertEqual(w.run_button.cget('state'),'disabled')
        w.toggle_item(0)
        w.run_button.invoke()
        self.pump(lambda:w.page=='results')
        self.close_mock.assert_called_once_with((new_app,),False,w.stop)

    def test_selected_app_review_uses_current_helpers_only(self):
        w = self.open()
        self.click(w.table,22,51)
        self.assertEqual(w.selected_apps,{self.app})
        helper = processes.Helper(300,900,self.app.exe)
        updated = replace(self.app,helpers=(helper,))
        w.set_rows([replace(self.rows[0],app=updated),replace(self.rows[1],pid=300,name='Spotify')])
        w.query.set('300')
        self.click(w.table,22,51)
        self.assertFalse(w.selected_apps)
        self.click(w.table,22,51)
        w.review_button.invoke()
        self.pump()
        self.assertIn('PID 300',w.listing.get('1.0','end'))
        self.assertEqual(w.run_button.cget('text'),'Close app')
        self.assertTrue(w.force.get())
        w.run_button.invoke()
        self.pump(lambda:w.page=='results')
        self.close_mock.assert_called_once_with((updated,),True,w.stop)
        self.assertEqual(self.close_mock.call_args.args[0][0].helpers,(helper,))

    def test_dashboard_and_tray_lifecycle(self):
        from test_mesh import metrics
        self.mock(pulse,'SETTINGS',new=self.dir/'preferences.json')
        self.mock(pulse.Worker,'start',new=lambda worker:None)
        self.mock(pulse.Worker,'join',new=lambda *a:None)
        app = pulse.Pulse(self.root)
        try:
            app.data = metrics(2)
            self.pump()
            app.draw()
            a,b,c,d = dict(app.targets)['optimizer']
            self.click(app.canvas,round((a+c)*app.scale/2),round((b+d)*app.scale/2))
            self.pump(lambda:app.optimizer and app.optimizer.winfo_ismapped())
            w = app.optimizer
            app.desktop_action('optimizer')
            self.assertIs(app.optimizer,w)
            app.hide()
            self.assertTrue(w.stop.is_set())
            self.assertIsNone(app.optimizer)
            self.assertEqual(app.root.state(),'withdrawn')
            app.desktop_action('optimizer')
            self.pump(lambda:app.optimizer and app.optimizer.winfo_ismapped())
            self.assertIsNot(app.optimizer,w)
            self.assertEqual(self.root.state(),'normal')
        finally:
            app.close()


if __name__ == '__main__':
    unittest.main()
