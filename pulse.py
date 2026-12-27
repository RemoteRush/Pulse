"""Pulse desktop monitor."""
import ctypes
import os
import platform
import socket
import sys
import queue
import threading
import time
import tkinter as tk
from collections import deque
from pathlib import Path
from PIL import ImageTk

from dashboard import Dashboard, BG, PANEL, LINE, INK, SUB, MINT, GOLD, ICONS, icon
from sensors import Monitor, WIN
from mesh import Mesh
from group_ui import GroupDialog
import desktop
import games
from overlay import GameOverlay, ESSENTIALS, DEFAULT_OPACITY, opacity, selected_metrics
import sensor_setup
import profile_store
from session_history import Recorder
from activity import Activity

DEFAULT = dict(interval=1,closed=[],fahrenheit=False,top=False,extra=False,center=False,tray=True,
               overlay_auto=True,overlay_follow=True,overlay_rules={},record_games=False,fps_prepare='',
               overlay_corner=0,overlay_display=0,overlay_size=0,overlay_opacity=DEFAULT_OPACITY,
               overlay_metrics=ESSENTIALS,overlay_hidden_drives=())
BASE = (Path(os.getenv('LOCALAPPDATA', Path.home())) if WIN else
        Path(os.getenv('XDG_CONFIG_HOME', Path.home()/'.config')))
SETTINGS = BASE/'PulseMonitor'/'preferences.json'


def preferences():
    cfg = dict(DEFAULT,overlay_rules={})
    try:
        saved = profile_store.read_json(SETTINGS)
        if type(saved.get('interval')) is int and saved['interval'] in (1,2,5):
            cfg['interval'] = int(saved['interval'])
        cfg['closed'] = [k for k in ICONS if k in saved.get('closed', [])]
        cfg['tray'] = saved.get('tray') is not False
        cfg['overlay_auto'] = saved.get('overlay_auto',True) is True
        cfg['overlay_rules'] = games.rules(saved.get('overlay_rules'))
        cfg['overlay_metrics'] = selected_metrics(saved.get('overlay_metrics'))
        cfg['overlay_opacity'] = opacity(saved.get('overlay_opacity'))
        hidden = saved.get('overlay_hidden_drives')
        if isinstance(hidden,list):
            cfg['overlay_hidden_drives'] = tuple(v for v in hidden[:128]
                                                if isinstance(v,str) and 0<len(v)<=128)
        if saved.get('overlay_large') is True:
            cfg['overlay_size'] = 2
        for key,limit in (('overlay_corner',4),('overlay_display',64),('overlay_size',3)):
            value = saved.get(key)
            if type(value) is int and 0<=value<limit:
                cfg[key] = value
        for option in ('fahrenheit','top','extra','center','record_games'):
            cfg[option] = saved.get(option) is True
        cfg['fps_prepare'] = games.fps_program(saved.get(
            'fps_prepare',''))
        cfg['overlay_follow'] = saved.get('overlay_follow',cfg['overlay_display']==0) is True
    except (OSError, ValueError, TypeError, AttributeError, RecursionError):
        pass
    return cfg


class Worker(threading.Thread):
    def __init__(self, interval):
        super().__init__(daemon=True)
        self.interval = interval
        self.paused = self.stop = False
        self.wake = threading.Event()
        self.output = queue.Queue(maxsize=1)

    def run(self):
        monitor = None
        try:
            while not self.stop:
                self.wake.clear()
                if self.paused:
                    self.wake.wait(1)
                    continue
                start = time.monotonic()
                try:
                    if monitor is None:
                        monitor = Monitor()
                        # Prime rate counters before publishing the first frame.
                        monitor.sample()
                        if self.wake.wait(.24):
                            continue
                    value = monitor.sample()
                except Exception as exc:
                    value = str(exc) or type(exc).__name__
                # A blocked dashboard must resume with the most recent sample.
                try:
                    self.output.put_nowait(value)
                except queue.Full:
                    try:
                        self.output.get_nowait()
                    except queue.Empty:
                        pass
                    self.output.put_nowait(value)
                self.wake.wait(max(.1, self.interval-(time.monotonic()-start)))
        finally:
            if monitor:
                monitor.close()


class Pulse:
    def __init__(self, root, instance=None, hidden=False, login_dashboard=False):
        self.root = r = root
        self.instance = instance
        self.hidden = hidden
        if hidden:
            r.withdraw()
        self.tray = None
        self.tray_actions = queue.SimpleQueue()
        self.exiting = False
        self.retry_network = 0
        self.last_activation = 0
        self.cfg = preferences()
        self.activity = Activity(SETTINGS.with_name('activity.json'))
        self.event_state = {}
        launch = 'tray mode' if hidden else 'dashboard at login' if login_dashboard else 'dashboard'
        self.log('Pulse',f'Pulse {desktop.VERSION} started • {launch} • refresh every {self.cfg["interval"]} s.')
        self.activity.flush()
        self.tray_deadline = time.monotonic()+20 if WIN and hidden and instance else None
        self.mesh = Mesh(SETTINGS.with_name('group.json'))
        self.remote = None
        self.remote_closed = []
        self.next_overview = 0
        self.group_offset = 0
        self.on_demand = False
        self.setup = sensor_setup.Detection()
        self.next_setup = 0
        self.setup_after = time.monotonic()+5
        self.shortcut = None
        self.hotkey = False
        self.overlay = GameOverlay(self)
        self.game_history = Recorder()
        self.session_window = None
        self.docker_window = None
        self.docker_feed = None
        self.expanded_alerts = False
        if WIN:
            from win_native import service_installed
            self.on_demand = service_installed()
        r.title('Pulse  •  System monitor')
        r.configure(bg=BG)
        r.attributes('-topmost', self.cfg['top'])
        self.icon = ImageTk.PhotoImage(icon('logo',64,MINT))
        r.iconphoto(True,self.icon)
        screen = r.winfo_screenwidth(),r.winfo_screenheight()
        self.scale = min(max(1,r.winfo_fpixels('1i')/96), (screen[0]-30)/660)
        self.maxh = screen[1]-105
        self.auto_height = min(self.maxh,round(888*self.scale))
        r.geometry(f'{round( min(820*self.scale,screen[0]-30) )}x{self.auto_height}')
        r.minsize(round(660*self.scale),round(260*self.scale))
        self.canvas = cv = tk.Canvas(r,background=BG,highlightthickness=0)
        cv.pack(fill='both',expand=True)
        self.item = cv.create_image(0,0,anchor='nw')
        self.message = cv.create_text(0,0,text='Reading sensors…',fill=SUB,font=('TkDefaultFont',13))
        self.history = {}
        self.data = self.photo = self.popup = self.focus = self.hover = self.pending = None
        self.hide_timer = self.admin_timer = self.poll_id = None
        self.optimizer = None
        self.paused = self.stale = False
        self.targets = []
        self.offset = 0
        self.worker = Worker(self.cfg['interval'])
        cv.bind('<Configure>', self.resize)
        cv.bind('<Motion>',self.motion)
        cv.bind('<Leave>',lambda e:self.highlight(None))
        cv.bind('<Button-1>',self.click)
        cv.bind('<MouseWheel>',lambda e:self.scroll(-e.delta/120*70))
        cv.bind('<Button-4>',lambda e:self.scroll(-70))
        cv.bind('<Button-5>',lambda e:self.scroll(70))
        r.bind('<Tab>', self.tab)
        if not WIN:
            r.bind('<ISO_Left_Tab>', self.tab)
        r.bind('<Return>', lambda e:self.action(self.focus))
        r.bind('<space>', lambda e:self.action(self.focus or 'pause'))
        r.bind('<Escape>', lambda e:self.clear_focus())
        r.bind('<Down>',lambda e:self.scroll(50))
        r.bind('<Up>',lambda e:self.scroll(-50))
        r.bind('<Next>',lambda e:self.scroll(300))
        r.bind('<Prior>',lambda e:self.scroll(-300))
        if instance:
            try:
                self.tray = desktop.create_tray(SETTINGS.parent,self.tray_actions.put)
            except Exception as exc:
                self.log('Pulse',f'Tray initialization failed ({type(exc).__name__}).')
                # Relaunching Pulse can always restore it, even without a panel.
                self.tray = None
            self.hotkey = bool(getattr(self.tray,'hotkey',False))
            if not WIN:
                try:
                    from linux_overlay import Shortcut
                    self.shortcut = Shortcut()
                    self.hotkey = bool(self.shortcut.connection)
                except (OSError,AttributeError):
                    pass
        if not self.hotkey:
            r.bind('<Control-Shift-F10>',lambda event:self.toggle_overlay())
        r.protocol('WM_DELETE_WINDOW',self.window_close)
        r.bind('<Control-q>',lambda event:self.close())
        r.bind('<Map>',self.mapped)
        r.bind('<Unmap>',self.unmapped)
        self.worker.start()
        self.poll()
        if self.on_demand and self.cfg['extra']:
            # A previous preference must not bring back UAC after uninstallation.
            self.cfg['extra'] = False
            self.save()
        if WIN and not hidden and not login_dashboard and not self.on_demand and self.cfg['extra']:
            self.admin_timer = r.after(500,self.start_extra)

    def start_extra(self):
        self.admin_timer = None
        if not self.exiting and not self.hidden and not self.on_demand and self.cfg['extra']:
            self.request_sensors()

    def mapped(self,event):
        if event.widget==self.root and not self.hidden and not self.exiting:
            self.schedule_draw(0)

    def unmapped(self,event):
        if (event.widget==self.root and not self.hidden and not self.exiting and
                self.cfg['tray'] and self.tray and not self.hide_timer):
            self.hide_timer = self.root.after_idle(self.hide_if_minimized)

    def hide_if_minimized(self):
        self.hide_timer = None
        if not self.exiting and self.root.state()=='iconic' and self.tray.ready:
            self.hide()

    def window_close(self):
        if self.cfg['tray'] and self.instance:
            self.hide()
        else:
            self.close()

    def hide(self):
        if self.docker_window:
            self.docker_window.destroy()
        if self.session_window and self.session_window.winfo_exists():
            self.session_window.destroy()
        if self.optimizer and self.optimizer.winfo_exists():
            self.optimizer.dismiss()
            if self.optimizer and self.optimizer.winfo_exists():
                return
        if self.popup and self.popup.winfo_exists():
            dismiss=self.popup.protocol('WM_DELETE_WINDOW')
            if dismiss:
                self.popup.tk.call(dismiss)
            else:
                self.popup.destroy()
            if self.popup.winfo_exists():
                return
        if not self.hidden:
            self.log('Pulse','Dashboard hidden. Background monitoring continues.')
        self.hidden=True
        self.root.withdraw()
        # Release the large rendered surface. Sampling and graph history continue.
        self.canvas.itemconfigure(self.item,image='')
        self.photo=None

    def show(self):
        if self.hidden:
            self.log('Pulse','Dashboard restored.')
        self.hidden=False
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        if self.optimizer and self.optimizer.winfo_exists():
            self.optimizer.lift()
        if self.popup and self.popup.winfo_exists():
            self.popup.lift()
            self.popup.focus_set()
        self.draw()

    def desktop_action(self,action):
        if action=='quit':
            self.close()
        elif action=='hide':
            self.hide()
        elif action=='overlay':
            self.toggle_overlay()
        else:
            self.show()
            if action=='settings':
                self.dialog(True)
            elif action=='optimizer':
                self.open_optimizer()
            elif action=='sessions':
                self.open_sessions()
            elif action=='docker' and not WIN:
                self.open_docker()
            elif action=='activity':
                self.guide('Activity')
            elif action=='setup':
                self.guide()
            elif action in ('center','local'):
                if self.data:
                    self.action(action)
                else:
                    self.cfg['center']=action=='center'
                    self.save()

    def pump_desktop(self):
        if self.tray and not WIN:
            self.tray.pump()
        if self.shortcut:
            self.shortcut.pump(self.tray_actions.put)
        now=time.monotonic()
        if self.instance:
            ready = bool(self.tray and self.tray.ready)
            self.event('tray',ready,'Pulse','Tray icon registered.' if ready else
                       'Tray icon unavailable. Waiting for the desktop.' if self.tray else 'Tray unavailable.')
            if ready or not self.hidden:
                self.tray_deadline = None
            elif self.tray_deadline is not None and now>=self.tray_deadline:
                self.tray_deadline = None
                self.log('Pulse','No tray icon after 20 seconds. Opening the dashboard.')
                self.show()
        if self.instance and now>=self.last_activation:
            self.last_activation=now+.3
            if self.instance.requested():
                self.log('Pulse','Another launch requested the dashboard.')
                self.tray_actions.put('show')
        while not self.exiting and not self.tray_actions.empty():
            self.desktop_action(self.tray_actions.get())
        if not self.exiting and now>=self.retry_network:
            self.retry_network=now+8
            self.mesh.reconnect()

    def request_sensors(self):
        from tkinter import messagebox
        from win_native import start_helper, helper_readings
        try:
            if helper_readings() is not None or start_helper():
                if self.paused:
                    self.action('pause')
                self.worker.wake.set()
                self.log('Sensors','Requested extra sensor readings for this session.')
                return True
        except (OSError,ImportError) as error:
            messagebox.showerror('Extra sensors',
                'Keep the original Sensors folder beside Pulse.exe.\n\n'+str(error),parent=self.root)
        return False

    def refresh_setup(self):
        name = self.data['cpu']['name'] if self.data else ''
        self.setup = sensor_setup.detect(name)
        if WIN:
            self.on_demand = self.setup.reader=='installed'
            if self.on_demand and self.cfg['extra']:
                self.cfg['extra'] = False
                self.save()
        self.next_setup = time.monotonic()+30

    def overlay_target(self):
        game = self.overlay.focused_game
        return (os.path.basename(game.path) or game.kind or 'Game')[:70] if game else ''

    def toggle_overlay(self,enabled=None):
        if enabled is None:
            enabled = not self.overlay.active
        self.overlay.manual(enabled)
        self.event('overlay',(self.overlay.active,self.overlay_target() if self.overlay.active else ''),'Overlay',
                   'Overlay shown manually.' if self.overlay.active else 'Overlay hidden manually.')
        if enabled and self.overlay.error:
            from tkinter import messagebox
            messagebox.showwarning('Game overlay',self.overlay.error,parent=self.root)
        self.draw()

    def guide(self,section='Sensors'):
        if self.popup and self.popup.winfo_exists():
            if section=='Activity' and hasattr(self.popup,'pulse_guide'):
                self.popup.pulse_guide.show(section)
            self.popup.lift()
            return
        from setup_guide import Guide
        Guide(self,section)

    def save(self):
        try:
            profile_store.write_json(SETTINGS,self.cfg)
        except (OSError,ValueError):
            self.root.title('Pulse  •  Could not save preferences')
            self.log('Settings','Could not save preferences.')

    def log(self, category, detail):
        self.activity.add(category,detail)

    def event(self, key, value, category, detail):
        previous = self.event_state.get(key)
        if previous!=value:
            self.event_state[key] = value
            if detail:
                self.log(category,detail)

    def resize(self,event):
        self.canvas.coords(self.message,event.width//2,event.height//2)
        self.schedule_draw(45)

    def schedule_draw(self,delay):
        if self.exiting:
            return
        if self.pending:
            self.root.after_cancel(self.pending)
        self.pending = self.root.after(delay,self.draw_scheduled)

    def draw_scheduled(self):
        self.pending = None
        self.draw()

    def poll(self):
        self.poll_id = None
        self.pump_desktop()
        if self.exiting:
            return
        try:
            data = self.worker.output.get_nowait()
        except queue.Empty:
            data = None
        if not self.paused:
            if isinstance(data,dict):
                availability = tuple(tuple(d.get('temp') is not None for d in group)
                                     for group in ([data['cpu']], data['gpus'], data['drives']))
                if self.event_state.get('sensors')!=availability:
                    detail = ', '.join(f'{name} {sum(flags)}/{len(flags)}'
                                       for name,flags in zip(('CPU','GPU','drives'),availability))
                    self.event('sensors',availability,'Sensors','Temperature readings available • '+detail+'.')
                self.data = data
                if WIN and time.monotonic()>=self.next_setup and (not self.hidden or not self.next_setup):
                    self.refresh_setup()
                self.mesh.publish(data,self.cfg['interval'])
                self.stale = False
                self.canvas.itemconfigure(self.message,state='hidden')
                devices = [data['cpu']]+data['gpus']
                for key in self.history.keys()-{d['id'] for d in devices}:
                    del self.history[key]
                for d in devices:
                    if d['id'] not in self.history:
                        self.history[d['id']] = deque(maxlen=61)
                    self.history[d['id']].append(d['load'])
                if not self.cfg['center']:
                    self.draw()
            elif isinstance(data,str):
                self.event('sensors','error','Sensors','Sampling failed. Pulse is retrying.')
                if self.data is None:
                    self.canvas.itemconfigure(self.message,text='Retrying sensors…\n'+data,width=480)
            if self.data and not self.stale and time.time()-self.data['time']>self.cfg['interval']*3+2:
                self.stale = True
                self.event('sensors','stale','Sensors','Readings are stale.')
                self.draw()
        if not self.hidden and self.cfg['center'] and self.data and time.monotonic()>=self.next_overview:
            self.next_overview = time.monotonic()+1
            self.draw()
        visible = self.overlay.active
        self.overlay.poll_game()
        self.overlay.update()
        self.game_history.update(self,self.overlay.focused_game)
        target = self.overlay_target()
        self.event('overlay',(self.overlay.active,target if self.overlay.active else ''),'Overlay',
                   ('Overlay shown for '+target+'.' if target else 'Overlay shown manually.')
                   if self.overlay.active else 'Overlay hidden.' if visible else '')
        self.event('overlay_error',self.overlay.error,'Overlay',
                   'The overlay could not be displayed.' if self.overlay.error else '')
        counter = self.overlay.prepared or self.overlay.counter or self.game_history.counter
        warning = getattr(counter,'warning','') or self.overlay.last_fps_warning
        if not isinstance(warning,str):
            warning = ''
        self.event('fps_error',warning,'FPS',
                   ('Windows blocked the frame trace.' if 'blocked' in warning.lower() else
                    'FPS capture reported an error. See Game overlay settings.') if warning else '')
        receiving = self.overlay.fps is not None and not self.paused
        live = (target or 'active window') if receiving else ''
        if self.event_state.get('fps_live')!=live:
            self.event('fps_live',live,'FPS',f'{live} • first reading {self.overlay.fps:.1f} FPS.'
                       if live else 'Frame readings stopped.' if self.event_state.get('fps_live') else '')
        connected = bool(self.mesh.active)
        if not WIN and (self.docker_feed or self.mesh.docker_enabled):
            self.docker_monitor().tick(self)
        self.event('sharing',connected,'Command Center',
                   'Local sharing started.' if connected else 'Local sharing stopped.'
                   if self.event_state.get('sharing') else '')
        self.activity.flush()
        if visible!=self.overlay.active and not self.hidden:
            self.draw()
        delay = 250 if self.hidden and not self.overlay.active else 100
        self.poll_id = self.root.after(delay,self.poll)

    def local_name(self):
        return (self.mesh.state or {}).get('name') or socket.gethostname()[:32] or 'My PC'

    def overview(self):
        status = 'Paused' if self.paused else 'Waiting' if self.stale else 'Live'
        local = dict(id='local',name=self.local_name(),os=platform.system(),
                     data=self.data,status=status)
        return [local]+self.mesh.overview()

    def draw(self):
        # An incoming sample or user action can draw before the queued resize.
        # Cancel that job rather than lose its handle at shutdown.
        if self.pending:
            self.root.after_cancel(self.pending)
            self.pending = None
        cv = self.canvas
        if self.hidden or self.exiting or not self.data or cv.winfo_width()<2:
            return
        width = cv.winfo_width()/self.scale
        scene = Dashboard(width,self.scale,self.cfg,self.history,self.hover,self.focus)
        scene.alerts = self.mesh.docker_alerts()
        scene.expanded_alerts = self.expanded_alerts
        if self.cfg['center']:
            peers = self.overview()
            peer = next((p for p in peers if p['id']==self.remote),None)
            if peer and peer['data']:
                scene.cfg = dict(self.cfg,closed=self.remote_closed)
                scene.hist = peer['history']
                im = scene.render(peer['data'],remote=peer)
            else:
                self.remote = None
                im = scene.fleet(peers,self.mesh.active,self.mesh.state is not None,self.mesh.error)
        else:
            scene.sharing = self.mesh.active
            scene.overlay_active = self.overlay.active
            scene.hud_rate = self.overlay.fps
            scene.fps_issue = self.overlay.counter and self.overlay.counter.warning
            scene.setup_alert = (not self.paused and time.monotonic()>=self.setup_after and
                                 self.setup.suggest_setup(self.data['cpu']['temp']))
            im = scene.render(self.data,self.paused,self.stale)
        self.targets = scene.targets
        height = cv.winfo_height()
        newh = min(self.maxh,im.height)
        if abs(height-self.auto_height)<=2 and self.auto_height!=newh and self.root.state()=='normal':
            self.auto_height = newh
            self.root.geometry(f'{cv.winfo_width()}x{newh}')
        self.full = im.height
        self.offset = min(max(0,self.offset),max(0,self.full-height))
        if self.full>height:
            im = im.crop((0,self.offset,im.width,self.offset+height))
            from PIL import ImageDraw
            d = ImageDraw.Draw(im)
            y = height*self.offset/self.full
            d.rounded_rectangle((im.width-8,y,im.width-4,y+height*height/self.full),2,'#485568')
        photo = ImageTk.PhotoImage(im)
        cv.itemconfigure(self.item,image=photo)
        self.photo = photo

    def scroll(self,dy):
        if self.data:
            self.offset += round(dy*self.scale)
            self.draw()

    def hit(self,event):
        x,y = event.x/self.scale,(event.y+self.offset)/self.scale
        return next((k for k,(a,b,c,d) in self.targets if a<=x<=c and b<=y<=d),None)

    def motion(self,event):
        self.highlight(self.hit(event))

    def highlight(self,key):
        if key!=self.hover:
            self.canvas.configure(cursor='hand2' if key else '')
            self.hover = key
            self.draw()

    def click(self,event):
        self.focus = None
        self.action(self.hit(event))

    def clear_focus(self):
        self.focus = None
        if self.remote:
            self.action('back')
        else:
            self.draw()

    def tab(self,event):
        if not self.targets:
            return 'break'
        keys = [k for k,_ in self.targets]
        step = -1 if event.state & 1 or event.keysym=='ISO_Left_Tab' else 1
        i = (keys.index(self.focus)+step)%len(keys) if self.focus in keys else min(step,0)
        self.focus,(_,a,_,b) = self.targets[i]
        if a*self.scale < self.offset or b*self.scale>self.offset+self.canvas.winfo_height():
            self.offset = round((a-15)*self.scale)
        self.draw()
        return 'break'

    def action(self,key):
        if not key or not self.data:
            return
        if key=='dismiss_alerts':
            self.mesh.docker_alerts(dismiss=True)
            self.expanded_alerts = False
        elif key=='expand_alerts':
            self.expanded_alerts = not self.expanded_alerts
        elif key in ('local','center','back','pc:local','sharing'):
            self.cfg['center'] = key in ('center','back','sharing')
            self.offset = self.group_offset if self.remote and self.cfg['center'] else 0
            self.remote = self.hover = self.focus = None
            self.save()
        elif key.startswith('pc:'):
            uid = key[3:]
            peer = next((p for p in self.mesh.overview() if p['id']==uid),None)
            if peer and peer['data']:
                self.group_offset,self.offset = self.offset,0
                self.remote = uid
                self.remote_closed = []
                self.focus = self.hover = None
            elif peer:
                GroupDialog(self,'peer',peer)
        elif key in ('invite','create','join','group','guide'):
            GroupDialog(self,key)
        elif key in ICONS and self.remote:
            self.remote_closed = sorted(set(self.remote_closed) ^ {key})
        elif key in ICONS:
            closed = set(self.cfg['closed'])
            self.cfg['closed'] = sorted(closed ^ {key})
            self.log('Settings',key.upper()+(' expanded.' if key in closed else ' collapsed.'))
            self.save()
        elif key=='pause':
            if self.cfg['center']:
                return
            self.paused = not self.paused
            self.log('Pulse','Monitoring paused.' if self.paused else 'Monitoring resumed.')
            self.mesh.publish(self.data,self.cfg['interval'],self.paused)
            self.worker.paused = self.paused
            self.worker.wake.set()
            if self.paused and self.docker_feed:
                self.docker_feed.stop()
            if self.docker_window:
                self.docker_window.set_paused(self.paused)
        elif key=='settings':
            self.dialog(True)
        elif key=='overlay' and not self.remote:
            self.toggle_overlay()
            return
        elif key=='overlay_setup' and not self.remote:
            self.guide('Overlay')
        elif key=='sessions' and not self.remote:
            self.open_sessions()
            return
        elif key=='docker' and not WIN and not self.remote:
            self.open_docker()
            return
        elif key=='setup' and not self.remote:
            self.guide()
        elif key=='optimizer' and not self.remote:
            self.open_optimizer()
        elif self.remote:
            peer = next((p for p in self.mesh.overview() if p['id']==self.remote),None)
            if peer:
                GroupDialog(self,'peer',peer)
        else:
            self.guide()
        self.draw()

    def docker_monitor(self):
        if self.docker_feed is None:
            from linux_docker import DockerFeed
            self.docker_feed = DockerFeed()
        return self.docker_feed

    def open_docker(self):
        if self.docker_window:
            self.docker_window.deiconify()
            self.docker_window.lift()
            self.docker_window.focus_set()
            return
        from linux_docker import DockerWindow
        self.docker_window = DockerWindow(self)
        self.docker_monitor().tick(self, refresh=True)

    def open_sessions(self):
        if self.session_window and self.session_window.winfo_exists():
            self.session_window.lift()
            self.session_window.focus_set()
            return
        from session_view import HistoryWindow
        self.session_window = HistoryWindow(self)

    def open_optimizer(self):
        if self.popup and self.popup.winfo_exists():
            self.popup.lift()
            self.popup.focus_set()
            return
        if self.optimizer and self.optimizer.winfo_exists():
            self.optimizer.deiconify()
            self.optimizer.lift()
            self.optimizer.focus_set()
        else:
            from optimizer import Optimizer
            self.optimizer = Optimizer(self)

    def dialog(self,settings):
        self.guide('General' if settings else 'Sensors')

    def close(self):
        if self.exiting:
            return
        self.exiting=True
        if self.docker_feed:
            self.docker_feed.stop()
        if self.docker_window:
            self.docker_window.destroy()
        self.game_history.close()
        self.overlay.stop_prepared()
        self.log('Pulse','Quit.')
        self.activity.flush(force=True)
        self.overlay.focus.close()
        self.overlay.close()
        self.overlay.app = None
        if self.shortcut:
            self.shortcut.close()
        for job in (self.poll_id,self.pending,self.hide_timer,self.admin_timer):
            if job:
                self.root.after_cancel(job)
        self.poll_id = self.pending = self.hide_timer = self.admin_timer = None
        self.mesh.close()
        if self.tray:
            self.tray.close()
        self.worker.stop = True
        self.worker.wake.set()
        self.worker.join(.6)
        self.root.destroy()


def main():
    import argparse
    parser=argparse.ArgumentParser(description='Pulse System Monitor')
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--login-dashboard',action='store_true',help='Open the dashboard at sign-in')
    mode.add_argument('--tray',action='store_true',help='Start without showing the dashboard')
    login=parser.add_mutually_exclusive_group()
    login.add_argument('--enable-login',action='store_true',help='Enable per-user login startup')
    login.add_argument('--disable-login',action='store_true',help='Remove the Pulse login entry')
    args=parser.parse_args()
    if WIN:
        ctypes.windll.user32.SetProcessDPIAware()
    if args.enable_login or args.disable_login:
        desktop.set_login('dashboard' if args.enable_login and args.login_dashboard else args.enable_login)
        if args.disable_login:
            return
    instance=desktop.Instance(SETTINGS.parent,args.tray)
    try:
        if instance.primary:
            app = Pulse(tk.Tk(),instance,args.tray,args.login_dashboard)
            app.root.mainloop()
    finally:
        instance.close()


if __name__ == '__main__':
    main()
