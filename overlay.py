"""A compact, click-through game strip shared by the HUD and settings preview."""
import math
import os
import time
import tkinter as tk
from PIL import Image, ImageDraw, ImageTk
from dashboard import Dashboard, BG, INK, MINT, BLUE, PURPLE, GOLD, GIB, font, pct
from fps import Counter
from games import GameFocus

WIN = os.name == 'nt'
SHORTCUT = 'Ctrl+Shift+F10'
CORNERS = ('Top left','Top right','Bottom left','Bottom right')
SIZES = ('Compact','Medium','Large')
ZOOM = (.85,1.2,1.45)
EDGE = 2
OPACITIES = (55,70,85,100)
DEFAULT_OPACITY = 70
BACKGROUND = (12,18,28)
METRICS = {
    'fps':'FPS', 'gpu_load':'GPU usage', 'gpu_temp':'GPU temp',
    'cpu_load':'CPU usage', 'cpu_temp':'CPU temp', 'ram_used':'RAM used',
    'ram_load':'RAM %', 'drive_load':'Drive activity', 'drive_temp':'Drive temps',
}
ESSENTIALS = ('fps','gpu_load','gpu_temp','cpu_load','cpu_temp')
FPS_COLOR = '#ffdc87'


def opacity(value):
    return value if type(value) is int and value in OPACITIES else DEFAULT_OPACITY


def preview_backdrop(image):
    """Show the actual transparency over a quiet two-tone sample."""
    sample = Image.new('RGB',image.size,'#486881')
    ImageDraw.Draw(sample).polygon(((image.width//3,0),(image.width,0),
                                    (image.width,image.height),(image.width//2,image.height)),
                                   fill='#876354')
    sample.paste(image,mask=image.getchannel('A'))
    return sample


def selected_metrics(values):
    if not isinstance(values,(list,tuple)):
        return ESSENTIALS
    return tuple(k for k in METRICS if k in values) or ESSENTIALS


def displays(root):
    if WIN:
        try:
            import pywintypes
            import win32api
            monitors = [win32api.GetMonitorInfo(item[0]) for item in win32api.EnumDisplayMonitors()]
            if monitors:
                return [m['Monitor'] for m in sorted(monitors,key=lambda m:(-m['Flags'],m['Monitor']))]
        except ImportError:
            pass
        except (OSError,pywintypes.error):
            pass
    else:
        try:
            from linux_overlay import monitors
            screens = monitors()
            if screens:
                return screens
        except (OSError,AttributeError):
            pass
    return [(0,0,root.winfo_screenwidth(),root.winfo_screenheight())]


def position(screen, corner, size, margin):
    left,top,right,bottom = screen
    width,height = size
    x = right-width-margin if corner in (1,3) else left+margin
    y = bottom-height-margin if corner in (2,3) else top+margin
    return max(left,x),max(top,y)


def select_display(screens,index,point):
    if point:
        x,y = point
        for screen in screens:
            if screen[0]<=x<screen[2] and screen[1]<=y<screen[3]:
                return screen
    return screens[index] if 0<=index<len(screens) else screens[0]


def busiest(cards):
    return max(cards,key=lambda c:(c['load'] is not None,c['load'] or 0),default={})


def drive_label(drive,index):
    volumes = drive.get('volumes',[])
    label = volumes[0]['label'] if volumes else ''
    return label if label and len(label)<=4 else f'#{index}'


def drive_labels(data):
    for i,drive in enumerate(data.get('drives',[]),1):
        yield drive_label(drive,i),drive.get('temp')


class Hud(Dashboard):
    """Measure fixed-width slots once per layout, independent of changing digits."""
    def groups(self,data,fps):
        selected = self.cfg['overlay_metrics']
        if 'fps' in selected:
            yield 'FPS',FPS_COLOR,[('—' if fps is None else str(fps),'8888')]
        for device,label,color,item in (
                ('gpu','GPU',BLUE,busiest(data.get('gpus',[]))),
                ('cpu','CPU',MINT,data.get('cpu',{})),
                ('ram','RAM',PURPLE,data.get('ram',{}))):
            slots = self.slots(device,item)
            if slots:
                yield label,color,slots
        if 'drive_load' in selected or 'drive_temp' in selected:
            empty = True
            for i,drive in enumerate(data.get('drives',[]),1):
                if drive.get('id') not in self.cfg['overlay_hidden_drives']:
                    yield drive_label(drive,i),GOLD,self.slots('drive',drive)
                    empty = False
            if empty:
                yield 'Disk',GOLD,self.slots('drive',{})

    def slots(self,device,item):
        selected = self.cfg['overlay_metrics']
        slots = []
        if device+'_load' in selected:
            slots.append((pct(item.get('load')),'100%'))
        if device+'_temp' in selected:
            slots.append((self.temp(item.get('temp')),'188°F' if self.cfg['fahrenheit'] else '188°C'))
        if device=='ram' and 'ram_used' in selected:
            used = item.get('used')
            digits = max(2,len(str(round((item.get('total') or 0)/GIB))))
            slots.append(('—' if used is None else f'{used/GIB:.1f} GiB','8'*digits+'.8 GiB'))
        return slots

    def render(self,data,status='Live',fps=None):
        q = self.q
        label,value = font(q(12),2),font(q(14),2)
        # Common Linux fallback fonts use wider digits than Segoe UI. Tighten
        # the gaps in Compact without shrinking the numbers a second time.
        compact_linux = not WIN and self.cfg['overlay_size']==0
        pad,gap = (q(7),q(4)) if compact_linux else (q(9),q(5))
        row_height = q(28)
        groups = list(self.groups(data or {},fps))
        if status!='Live':
            groups.append((status,GOLD,[]))
        # A normal layout is one strip. On narrow screens (or a machine with
        # many drives) wrap only between complete labelled groups.
        rows = [[]]
        x = pad
        width = 0
        for name,color,slots in groups:
            fields = [(name,label,color,math.ceil(label.getlength(name)))]
            for text,pattern in slots:
                span = math.ceil(max(value.getlength(pattern),value.getlength(text)))
                fields.append((text,value,INK,span))
            size = sum(f[3] for f in fields)+gap*(len(fields)-1)
            if rows[-1] and x+2*pad+size+pad>q(self.w):
                rows.append([])
                x = pad
            if rows[-1]:
                x += 2*pad
            rows[-1].append((x,fields))
            x += size
            width = max(width,x+pad)
        height = row_height*len(rows)
        alpha = round(255*opacity(self.cfg.get('overlay_opacity'))/100)
        im = Image.new('RGBA',(width,height),(*BACKGROUND,alpha))
        draw = ImageDraw.Draw(im)
        draw.rectangle((0,0,width-1,height-1),outline=(53,65,81,alpha),width=max(1,q(1)))
        for row,groups in enumerate(rows):
            y = row*row_height
            if y:
                draw.line((pad,y,width-pad,y),'#263141')
            for x,fields in groups:
                if x>pad:
                    draw.line((x-pad,y+q(7),x-pad,y+row_height-q(7)),'#425064',width=max(1,q(1)))
                for text,face,color,span in fields:
                    # Align capital letters and digits by their visible height.
                    cap = -face.getbbox('H',anchor='ls')[1]
                    origin = (x+span//2,y+(row_height+cap)//2)
                    if alpha<255:
                        draw.text((origin[0],origin[1]+max(1,q(1))),text,
                                  font=face,fill='#04080f',anchor='ms')
                    draw.text(origin,text,font=face,fill=color,anchor='ms')
                    x += span+gap
        return im


def _windows_style(win):
    """Set NOACTIVATE before mapping so launching a game never focuses Tk."""
    import pywintypes
    import win32gui as gui
    import win32con as con
    try:
        hwnd = gui.GetAncestor(win.winfo_id(),2)
        flags = gui.GetWindowLong(hwnd,con.GWL_EXSTYLE)
        # Layered + transparent routes mouse input to the window underneath.
        flags |= (con.WS_EX_LAYERED | con.WS_EX_TRANSPARENT | con.WS_EX_TOOLWINDOW |
                  0x08000000)  # WS_EX_NOACTIVATE
        if flags!=gui.GetWindowLong(hwnd,con.GWL_EXSTYLE):
            gui.SetWindowLong(hwnd,con.GWL_EXSTYLE,flags)
        return hwnd
    except pywintypes.error as exc:
        raise OSError('Could not prepare overlay window.') from exc


def _windows_position(win, x, y, image):
    """Supply premultiplied pixels so only the background fades over a game."""
    import ctypes as c
    import pywintypes
    import win32gui as gui
    import win32con as con
    hwnd = _windows_style(win)
    try:
        create = c.windll.gdi32.CreateBitmap
        create.argtypes = (c.c_int,c.c_int,c.c_uint,c.c_uint,c.c_void_p)
        create.restype = c.c_void_p
        raw = image.convert('RGBa').tobytes('raw','BGRa')
        bitmap = create(*image.size,1,32,raw)
        if not bitmap:
            raise OSError('Could not allocate overlay bitmap.')
        try:
            dc = gui.CreateCompatibleDC(0)
            try:
                old = gui.SelectObject(dc,bitmap)
                try:
                    gui.UpdateLayeredWindow(hwnd,0,(x,y),image.size,dc,(0,0),0,
                                            (0,0,255,1),con.ULW_ALPHA)
                finally:
                    gui.SelectObject(dc,old)
            finally:
                gui.DeleteDC(dc)
        finally:
            gui.DeleteObject(bitmap)
    except pywintypes.error as exc:
        raise OSError('Could not enable click-through display.') from exc


class GameOverlay:
    def __init__(self,app):
        self.app = app
        self.window = self.photo = None
        self.error = ''
        self.geometry_key = self.frame_key = None
        self.next_display_check = 0.
        self.screen = None
        self.counter = None
        self.fps = None
        self.next_fps = 0.
        self.last_fps_warning = ''
        self.prepared = None
        self.focus = GameFocus()
        self.game = None
        self.point = None
        self.focused_game = None

    @property
    def active(self):
        return self.window is not None

    def manual(self,enabled):
        if not enabled:
            if self.game:
                self.focus.dismissed = self.game
            self.close()
        elif not self.active:
            cfg = self.app.cfg
            game = self.focus.current(cfg['overlay_rules']) if cfg['overlay_auto'] else None
            self.focus.dismissed = None
            self.start(game)

    def poll_game(self):
        """Only auto-opened strips follow the game. Leave a manual strip alone."""
        cfg = self.app.cfg
        program = cfg['fps_prepare'] if WIN else ''
        if self.prepared and self.prepared.program!=program:
            self.stop_prepared()
        if program and self.prepared is None:
            from win_fps import PreparedTrace
            self.prepared = PreparedTrace(program)
            self.app.log('FPS','Preparing capture for '+program+'.')
        if not cfg['overlay_auto']:
            if self.game:
                self.close()
            if not cfg['record_games'] and not (self.prepared and self.active):
                self.focused_game = None
                if self.focus.source is not None or self.focus.dismissed:
                    self.focus.close()
                return
        now = time.monotonic()
        if now<self.focus.next_check:
            return
        self.focus.next_check = now+(.4 if self.game else .75)
        rules = cfg['overlay_rules']
        if program and program not in rules:
            rules = {**rules,program:True}
        game = self.focus.current(rules)
        self.focused_game = game
        if not cfg['overlay_auto'] or (self.active and not self.game):
            return
        if not game or game.key==self.focus.dismissed:
            if self.game:
                self.close()
            return
        if self.game!=game.key:
            if self.game:
                self.close()
            # Automatic launches must never display a warning over a game.
            try:
                self.start(game)
            except (tk.TclError,ImportError,AttributeError,OSError,RuntimeError) as exc:
                self.error = 'Overlay unavailable. '+str(exc)
                self.close()
            if not self.active:
                self.focus.dismissed = game.key
        elif self.point!=game.center:
            self.point = game.center
            self.next_display_check = 0.

    def prepared_for(self,game):
        return self.prepared if (self.prepared and game and
            os.path.basename(game.path).lower()==self.prepared.program) else None

    def stop_prepared(self):
        if self.prepared:
            self.prepared.close(wait=self.app.exiting)
            self.prepared = None
            self.app.log('FPS','Prepared capture stopped.')

    def start(self,game=None):
        if self.active:
            return
        self.game = game.key if game else None
        self.point = game.center if game else None
        self.error = ''
        win = self.window = tk.Toplevel(self.app.root,bg=BG)
        win.withdraw()
        win.title('Pulse game overlay')
        win.overrideredirect(True)
        win.attributes('-topmost',True)
        if WIN:
            win.attributes('-toolwindow',True)
        else:
            win.attributes('-alpha',opacity(self.app.cfg.get('overlay_opacity'))/100)
        win.protocol('WM_DELETE_WINDOW',lambda:self.app.toggle_overlay(False))
        self.panel = tk.Label(win,bg=BG,bd=0,highlightthickness=0,padx=0,pady=0,takefocus=False)
        self.panel.pack(fill='both',expand=True)
        self.update(True)

    def update(self,force=False):
        if not self.active:
            return
        app,win = self.app,self.window
        cfg = app.cfg
        # A game can switch resolution, or a laptop can lose an external
        # monitor while the dashboard is in the tray or sampling is paused.
        now = time.monotonic()
        if force or now>=self.next_display_check:
            screens = displays(app.root)
            index = cfg['overlay_display']
            screen = select_display(screens,index,self.point if cfg['overlay_follow'] else None)
            force = force or self.screen!=screen
            self.screen = screen
            self.next_display_check = now+5
        metrics = cfg['overlay_metrics']
        prearmed = self.prepared_for(self.focused_game)
        if 'fps' in metrics and not app.paused:
            if prearmed:
                if self.counter is not None:
                    self.counter.close()
                    self.counter = None
                self.fps = prearmed.read(self.focused_game.key[0])
                if self.fps is not None:
                    self.last_fps_warning = ''
            elif self.counter is None:
                self.counter = Counter(self.game)
                self.next_fps = 0.
            if self.counter and (force or now>=self.next_fps):
                self.fps = self.counter.read()
                if self.fps is not None:
                    self.last_fps_warning = ''
                self.next_fps = now+.22
        elif self.counter is not None:
            self.counter.close()
            self.counter = None
        if 'fps' not in metrics:
            self.fps = None
        sensors = metrics!=('fps',)
        waiting = sensors and (app.stale or not app.data)
        status = 'Paused' if app.paused else 'Waiting' if waiting else 'Live'
        stamp = app.data.get('time') if app.data and sensors else None
        alpha = opacity(cfg.get('overlay_opacity'))
        frame = (stamp,status,self.fps,metrics,cfg['overlay_hidden_drives'],alpha,
                 cfg['overlay_size'],cfg['fahrenheit'],cfg['overlay_corner'],cfg['overlay_display'])
        if not force and self.frame_key==frame:
            return
        self.frame_key = frame
        scale = app.scale*ZOOM[cfg['overlay_size']]
        margin = round(EDGE*app.scale)
        width = (self.screen[2]-self.screen[0]-2*margin)/scale
        im = Hud(width,scale,cfg,{}).render(app.data,status,self.fps)
        self.photo = ImageTk.PhotoImage(im.convert('RGB'),master=win)
        self.panel.configure(image=self.photo)
        key = (im.size,cfg['overlay_corner'],self.screen,alpha)
        first = self.geometry_key is None
        moved = self.geometry_key!=key
        self.geometry_key = key
        x,y = position(self.screen,key[1],im.size,margin)
        try:
            if moved:
                win.geometry(f'{im.width}x{im.height}+{max(0,x)}+{max(0,y)}')
                win.update_idletasks()
            if first:
                if WIN:
                    _windows_style(win)
                win.deiconify()
                win.update_idletasks()
            if WIN:
                _windows_position(win,x,y,im)
            elif moved:
                from linux_overlay import click_through
                win.attributes('-alpha',alpha/100)
                click_through(win)
        except (tk.TclError,ImportError,AttributeError,OSError) as exc:
            self.error = 'Overlay unavailable. '+str(exc)
            self.close()

    def close(self):
        self.game = self.point = None
        if self.counter is not None:
            if self.counter.warning:
                self.last_fps_warning = self.counter.warning
            self.counter.close(wait=self.app.exiting)
            self.counter = None
        self.fps = None
        if self.window:
            self.window.destroy()
        self.window = self.panel = self.photo = None
        self.frame_key = self.geometry_key = None
