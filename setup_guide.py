"""Pulse settings, self-service sensor setup and built-in usage guide."""
import os
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from PIL import ImageTk

import desktop
import games
import overlay
import sensor_setup
from activity import CATEGORIES
from dashboard import BG,PANEL,LINE,MINT,BLUE,INK,GOLD,SUB,PURPLE,GIB,icon,temperature
from optimizer_view import Button,style_scrollbars

WIN = os.name=='nt'
PAGES = {'General':'General','Sensors':'Sensor setup','Overlay':'Game overlay','Activity':'Activity log',
         'Optimizer':'Optimizer','Group':'Command Center','Readings':'Reading guide'}


def _install(result,kind):
    try:
        code = sensor_setup.install(kind)
        result.put((code,''))
    except Exception as exc:
        result.put((-1,str(exc)))


class Guide:
    def __init__(self,app,section='Sensors'):
        self.app = app
        self.busy = self.timer = None
        self.notice = ''
        self.result = queue.SimpleQueue()
        self.family = 'Segoe UI' if WIN else 'DejaVu Sans'
        self.win = w = app.popup = tk.Toplevel(app.root,bg=BG)
        w.pulse_guide = self
        w.withdraw()
        w.transient(app.root)
        w.title('Pulse  •  Settings & help')
        sw,sh = w.winfo_screenwidth(),w.winfo_screenheight()
        self.scale = min(app.scale,(sw-26)/798,(sh-70)/525)
        q = self.q
        style_scrollbars(w,self.scale)
        width,height = q(798),min(q(630),sh-70)
        x = app.root.winfo_rootx()+(app.root.winfo_width()-width)//2
        y = app.root.winfo_rooty()+(app.root.winfo_height()-height)//2
        w.geometry(f'{width}x{height}+{max(0,min(sw-width-12,x))}+{max(0,min(sh-height-65,y))}')
        w.resizable(False,False)
        w.protocol('WM_DELETE_WINDOW',self.close)
        w.bind('<Escape>',lambda e:self.close())
        w.bind('<Destroy>',self.destroyed)
        w.bind('<MouseWheel>',lambda e:self.scroll(-int(e.delta/120)*3))
        w.bind('<Button-4>',lambda e:self.scroll(-3))
        w.bind('<Button-5>',lambda e:self.scroll(3))
        w.bind('<Next>',lambda e:self.scroll(20))
        w.bind('<Prior>',lambda e:self.scroll(-20))
        top = tk.Frame(w,bg=BG)
        top.pack(fill='x',padx=q(21),pady=q(16))
        self.logo = ImageTk.PhotoImage(icon('logo',q(28),MINT),master=w)
        tk.Label(top,bg=BG,bd=0,image=self.logo).pack(side='left',padx=(0,q(11)))
        self.label(top,'Settings & help',23,INK,True).pack(side='left')
        self.label(top,'This PC   ·   Pulse '+desktop.VERSION,13,MINT,True).pack(side='right')
        foot = tk.Frame(w,bg=BG)
        foot.pack(side='bottom',fill='x',padx=q(19),pady=q(13))
        self.quit = Button(foot,'Quit Pulse',app.close,self.scale)
        self.quit.pack(side='left')
        Button(foot,'Hide Pulse',app.hide,self.scale).pack(side='left',padx=q(7))
        Button(foot,'Done',self.close,self.scale,True,95).pack(side='right')
        main = tk.Frame(w,bg=BG)
        main.pack(fill='both',expand=True,padx=q(19))
        nav = tk.Frame(main,bg=BG,width=q(172))
        nav.pack(side='left',fill='y',padx=(0,q(13)))
        nav.pack_propagate(False)
        self.tabs = {}
        for key,title in PAGES.items():
            tab = self.button(nav,title,lambda k=key:self.show(k))
            tab.configure(anchor='w',font=self.font(14,True),pady=q(11))
            tab.pack(fill='x',pady=(0,q(5)))
            self.tabs[key] = tab
        frame = tk.Frame(main,bg=PANEL,highlightthickness=1,highlightbackground=LINE)
        frame.pack(fill='both',expand=True)
        self.canvas = cv = tk.Canvas(frame,bg=PANEL,highlightthickness=0,bd=0,yscrollincrement=q(14))
        self.bar = ttk.Scrollbar(frame,orient='vertical',command=cv.yview,style='Pulse.Vertical.TScrollbar')
        cv.configure(yscrollcommand=self.bar.set)
        cv.pack(side='left',fill='both',expand=True)
        self.body = tk.Frame(cv,bg=PANEL,padx=q(20),pady=q(16))
        self.item = cv.create_window(0,0,anchor='nw',window=self.body)
        cv.bind('<Configure>',self.layout)
        self.body.bind('<Configure>',self.layout)
        self.show(section)
        w.deiconify()
        w.grab_set()
        w.focus_set()
        self.poll()

    def q(self,value):
        return round(value*self.scale)

    def font(self,size,bold=False):
        return self.family,-self.q(size),'bold' if bold else 'normal'

    def label(self,parent,text,size=14,color=SUB,bold=False):
        return tk.Label(parent,text=text,font=self.font(size,bold),anchor='w',justify='left',
                        bg=parent.cget('bg'),fg=color,bd=0,padx=0,pady=0,wraplength=self.q(505))

    def text(self,text,size=14,color=SUB,bold=False,space=6):
        label = self.label(self.body,text,size,color,bold)
        label.pack(anchor='w',pady=(0,self.q(space)))
        return label

    def button(self,parent,text,command):
        return tk.Button(parent,text=text,command=command,relief='flat',bd=0,
                         highlightthickness=1,highlightbackground=parent.cget('bg'),highlightcolor=MINT,
                         bg=LINE,fg=INK,activebackground=MINT,activeforeground=BG,
                         font=self.font(13,True),padx=self.q(10),pady=self.q(6),cursor='hand2')

    def row(self,pad=5):
        row = tk.Frame(self.body,bg=PANEL)
        row.pack(fill='x',pady=self.q(pad))
        return row

    def line(self):
        tk.Frame(self.body,bg=LINE,height=1).pack(fill='x',pady=self.q(9))

    def layout(self,event):
        cv = self.canvas
        if cv.winfo_width()<2:
            return
        cv.itemconfigure(self.item,width=cv.winfo_width())
        height = self.body.winfo_reqheight()
        cv.configure(scrollregion=(0,0,cv.winfo_width(),height))
        if height>cv.winfo_height()+2:
            self.bar.pack(side='right',fill='y')
        else:
            self.bar.pack_forget()
            cv.yview_moveto(0)

    def scroll(self,n):
        if self.bar.winfo_ismapped():
            self.canvas.yview_scroll(n,'units')

    def show(self,section):
        if self.busy:
            return
        self.section = section
        for k,tab in self.tabs.items():
            tab.configure(bg='#203631' if k==section else BG,fg=MINT if k==section else SUB)
        for child in self.body.winfo_children():
            child.destroy()
        self.buttons = {}
        self.option_labels = {}
        self.canvas.yview_moveto(0)
        if section!='Overlay':
            self.text(PAGES[section],20,INK,True,10)
        {'General':self.general,'Sensors':self.sensors,'Overlay':self.game,
         'Optimizer':self.optimizer,'Group':self.group,'Readings':self.readings,'Activity':self.activity}[section]()

    def choose(self,title,key,options):
        self.option_labels[key] = title,dict(options)
        row = self.row(4)
        caption_label = self.label(row,title,14,INK)
        caption_label.pack(side='left')
        controls = tk.Frame(row,bg=PANEL)
        controls.pack(side='right')
        self.buttons[key] = {}
        for value,caption in options:
            button = self.button(controls,caption,lambda k=key,v=value:self.set_option(k,v))
            self.buttons[key][value] = button
            if self.choices[key]==value:
                button.configure(bg=MINT,fg=BG)
            button.pack(side='left',padx=(self.q(4),0))
        return caption_label

    def set_option(self,key,value):
        app = self.app
        if key=='login':
            try:
                desktop.set_login(value)
            except Exception as exc:
                app.log('Settings','Could not change login startup.')
                messagebox.showerror('Could not change login startup',str(exc),parent=self.win)
                return
        elif key=='overlay':
            app.toggle_overlay(value)
        else:
            app.cfg[key] = value
            if key=='interval':
                app.history.clear()
                app.worker.interval = value
                app.worker.wake.set()
            if key=='top':
                app.root.attributes('-topmost',value)
            if key in ('overlay_auto','overlay_rules'):
                app.overlay.focus.close()
                app.overlay.poll_game()
            app.save()
            if not key.startswith('overlay_') or key=='overlay_auto':
                app.draw()
            app.overlay.update(True)
        if key!='overlay':
            title,labels = self.option_labels.get(key,('Overlay preferences',{}))
            detail = labels.get(value) if labels else None
            app.log('Settings',f'{title} set to {detail}.' if detail else f'{title} updated.')
        if self.section=='Overlay':
            self.refresh_overlay()
        else:
            self.choices[key] = value
            for option,btn in self.buttons[key].items():
                btn.configure(bg=MINT if option==value else LINE,fg=BG if option==value else INK)

    def general(self):
        app = self.app
        self.choices = dict(app.cfg)
        try:
            self.choices['login'] = desktop.login_mode()
        except Exception:
            self.choices['login'] = False
        self.choose('Refresh every','interval',[(1,'1 sec'),(2,'2 sec'),(5,'5 sec')])
        self.choose('Temperature','fahrenheit',[(False,'Celsius'),(True,'Fahrenheit')])
        self.choose('Keep window on top','top',[(False,'Off'),(True,'On')])
        if WIN and not app.on_demand:
            self.choose('Admin helper at launch','extra',[(False,'Manual'),(True,'Ask on launch')])
        self.line()
        self.text('Background monitoring',16,MINT,True)
        self.choose('Start at login','login',[(False,'Disabled'),('dashboard','Open dashboard'),('tray','Start in tray')])
        self.choose('Close button','tray',[(False,'Quit'),(True,'Keep running')])
        self.text('Keep running hides the dashboard and keeps sharing active. Open Pulse again to restore it. Quit Pulse stops all monitoring.',13)
        if not app.tray or not app.tray.ready:
            self.text('Tray unavailable. Use the app launcher to reopen Pulse.',13,GOLD)
        if app.on_demand:
            self.line()
            self.text('Temperature reader   ·   On demand',14,MINT,True,3)
            self.text('Open Sensor setup for driver status and live temperatures.',13)

    def game(self):
        app = self.app
        self.choices = dict(app.cfg,overlay=app.overlay.active)
        self.text('Game overlay',20,INK,True,4)
        options = [(False,'Off'),(True,'On')]
        self.choose('Show automatically in games','overlay_auto',options)
        if not WIN and (os.getenv('WAYLAND_DISPLAY') or os.getenv('XDG_SESSION_TYPE','').lower()=='wayland'):
            self.text('Auto detection can see focused XWayland games. For native Wayland, try the manual control.',13,GOLD)
        else:
            self.text('Appears when a game has focus. Switch away or quit to hide it.',13)
        self.choose('Show overlay now','overlay',options)
        self.button(self.row(),'Open game sessions',app.open_sessions).pack(side='left')
        for key in ('overlay','overlay_auto'):
            for button in self.buttons[key].values():
                button.configure(width=5)
        if app.hotkey:
            self.text(overlay.SHORTCUT+' toggles the strip, even with Pulse in the tray.',13,MINT,True)
        else:
            self.text('Use the tray menu or press '+overlay.SHORTCUT+
                      ' in the dashboard. The global shortcut is unavailable.',13,GOLD)
        row = self.row(3)
        self.label(row,'Preview   ·   Example readings',12,SUB,True).pack(side='left')
        self.dimensions = self.label(row,'',12,SUB)
        self.dimensions.pack(side='right')
        frame = tk.Frame(self.body,bg=BG,pady=self.q(8))
        frame.pack(fill='x',pady=(0,self.q(6)))
        self.preview = tk.Label(frame,bg=BG,padx=0,pady=0,bd=0)
        self.preview.pack()
        row = self.row(4)
        self.label(row,'Metrics',16,INK,True).pack(side='left')
        self.presets = {}
        for caption,keys in [('All',tuple(overlay.METRICS)),('Essentials',overlay.ESSENTIALS),
                             ('FPS only',('fps',))]:
            button = self.button(row,caption,lambda k=keys:self.select_metrics(k))
            button.pack(side='right',padx=(self.q(5),0))
            self.presets[keys] = button
        self.checks = {color:ImageTk.PhotoImage(icon('empty' if color==SUB else 'check',
                         self.q(17),color),master=self.win)
                       for color in (SUB,overlay.FPS_COLOR,BLUE,MINT,PURPLE,GOLD)}
        grid = self.row(2)
        self.metric_buttons = {}
        order = ('fps','gpu_load','gpu_temp','ram_used','cpu_load','cpu_temp',
                 'ram_load','drive_load','drive_temp')
        for i,key in enumerate(order):
            self.metric_buttons[key] = self.check_button(grid,i,overlay.METRICS[key],
                                                         lambda k=key:self.toggle_metric(k))
        self.disks = tk.Frame(self.body,bg=PANEL)
        self.disks.pack(fill='x')
        self.drive_key = None
        self.drive_buttons = {}
        self.line()
        self.choose('Size','overlay_size',list(enumerate(overlay.SIZES)))
        self.choose('Opacity','overlay_opacity',[(v,f'{v}%') for v in overlay.OPACITIES])
        self.choose('Corner','overlay_corner',list(enumerate(overlay.CORNERS)))
        self.screens = overlay.displays(app.root)
        self.display_row = self.row(2)
        self.display_text = self.label(self.display_row,'',14,INK)
        self.display_text.pack(side='left')
        self.display_button = self.button(self.display_row,'Next display',self.next_display)
        self.display_button.pack(side='right')
        self.line()
        self.text('Game detection',16,INK,True,4)
        self.text('Pulse recognizes common game folders, game windows and borderless fullscreen. '
                  'If it misses a game or shows over another app, choose its program file below. '
                  'Only the filename is saved on this PC.',13)
        row = self.row(2)
        self.button(row,'Add game…',lambda:self.add_rule(True)).pack(side='left')
        self.button(row,'Exclude app…',lambda:self.add_rule(False)).pack(side='left',padx=self.q(6))
        self.rule_list = tk.Frame(self.body,bg=PANEL)
        self.rule_list.pack(fill='x')
        self.show_rules()
        self.line()
        self.fps_status = self.text('',13,GOLD,True,3)
        self.text('Reading FPS',15,INK,True,4)
        self.text('Focus a windowed or borderless game. Give the counter a few seconds to settle. '
                  'A dash means no recent frames from the focused window. FPS stays on this PC.',13)
        if WIN:
            row = self.row(3)
            name = app.cfg['fps_prepare']
            self.label(row,'Prepared FPS · '+('Enabled' if name else 'Off'),14,INK).pack(side='left')
            self.button(row,'Choose game…',self.prepare_game).pack(side='right')
            if name:
                self.button(row,'Off',lambda:self.configure_prepared('')).pack(side='right',padx=self.q(6))
                self.button(row,'Restart',lambda:self.configure_prepared(name)).pack(side='right')
            self.text('Usually FPS starts when the game gains focus. For a game that blocks a new '
                      'trace once open, close it and choose its executable here. Pulse keeps a trace '
                      'ready for that game only while it runs.',13)
            self.text('Some games restrict new traces after launch. Start Pulse first. '
                      'Prepared FPS uses the bundled console tool without installing a service.',13)
            self.text('If Windows denies access, an administrator '
                      'can add your account to Performance Log Users. Sign out and back in afterward. '
                      'Other readings work without this permission.',13)
        else:
            self.text('FPS needs a game using X11 Present and the libxcb-present library. '
                      'Native Wayland games do not send these events.',13)
        self.text('Using the strip',15,INK,True,4)
        self.text('Choose at least one metric. GPU uses the busiest graphics card. Drive activity '
                  'means time busy. Labels like #2 follow the order under Drives. Your choices '
                  'are saved. Hide the strip with the shortcut to silence it for that game. '
                  'Turn it on outside a game to keep it visible until you switch it off.',13)
        self.text('Clicks pass through the strip. Pause stops frame tracking and freezes the '
                  'readings. Exclusive fullscreen and some Wayland desktops can hide the strip.',13)
        self.refresh_overlay()

    def check_button(self,grid,index,caption,action):
        q = self.q
        column = index%3
        grid.columnconfigure(column,weight=1,uniform='checks')
        button = self.button(grid,'  '+caption,action)
        button.configure(compound='left',anchor='w',padx=q(8),pady=q(6),disabledforeground=INK)
        button.grid(row=index//3,column=column,sticky='ew',padx=(0,q(5) if column!=2 else 0),
                    pady=(0,q(5)))
        return button

    def mark(self,button,color,checked,last=False):
        button.configure(image=self.checks[color if checked else SUB],
                         bg='#233342' if checked else BG,fg=INK if checked else SUB,
                         state='disabled' if last else 'normal',cursor='arrow' if last else 'hand2')

    def select_metrics(self,keys):
        if keys==tuple(overlay.METRICS):
            self.app.cfg['overlay_hidden_drives'] = ()
        self.set_option('overlay_metrics',keys)

    def toggle_metric(self,key):
        active = set(self.app.cfg['overlay_metrics']) ^ {key}
        if active:
            self.set_option('overlay_metrics',tuple(k for k in overlay.METRICS if k in active))

    def toggle_drive(self,key):
        hidden = set(self.app.cfg['overlay_hidden_drives']) ^ {key}
        if self.drive_buttons.keys()-hidden:
            self.set_option('overlay_hidden_drives',tuple(sorted(hidden)))

    def next_display(self):
        self.screens = overlay.displays(self.app.root)
        index = 0 if self.choices['overlay_follow'] else self.choices['overlay_display']+1
        self.app.cfg['overlay_follow'] = index>=len(self.screens)
        self.set_option('overlay_display',index%len(self.screens))

    def add_rule(self,include):
        from tkinter import filedialog
        filename = filedialog.askopenfilename(parent=self.win,
            title='Choose the game program' if include else 'Choose an app to exclude',
            filetypes=[('Programs','*.exe')] if WIN else [('All files','*')])
        if not filename or not self.win.winfo_exists():
            return
        name = games.rule_name(os.path.basename(filename))
        rules = self.app.cfg['overlay_rules'].copy()
        if not name or (name not in rules and len(rules)>=games.MAX_RULES):
            messagebox.showwarning('Game detection','Choose a short filename or remove a rule first.',parent=self.win)
            return
        rules[name] = include
        self.set_option('overlay_rules',rules)
        self.show_rules()

    def prepare_game(self):
        from tkinter import filedialog
        path = filedialog.askopenfilename(parent=self.win,title='Choose the game executable',
                                          filetypes=[('Applications','*.exe')])
        if not path:
            return
        name = games.fps_program(os.path.basename(path))
        if not name:
            messagebox.showwarning('Prepared FPS','Choose an executable with a supported filename.',
                                   parent=self.win)
            return
        self.configure_prepared(name)

    def configure_prepared(self,name):
        self.app.overlay.stop_prepared()
        self.app.cfg['fps_prepare'] = name
        self.app.save()
        self.app.overlay.poll_game()
        position = self.canvas.yview()[0]
        self.show('Overlay')
        self.win.update_idletasks()
        self.canvas.yview_moveto(position)

    def activity(self):
        self.text('Recent Pulse actions and errors are saved on this PC.',13)
        row = self.row()
        self.log_filter = ttk.Combobox(row,values=('All events',*CATEGORIES),state='readonly',width=24)
        self.log_filter.current(0)
        self.log_filter.pack(side='left')
        self.log_filter.bind('<<ComboboxSelected>>',lambda event:self.refresh_activity())
        self.log_note = self.text('',13,GOLD)
        self.log_rows = tk.Text(self.body,height=18,wrap='word',bg=BG,fg=INK,borderwidth=0,
                                padx=self.q(12),pady=self.q(8),font=self.font(13))
        self.log_rows.pack(fill='x',expand=True)
        self.log_rows.tag_configure('timestamp',foreground=MINT,font=self.font(12,True))
        self.refresh_activity()

    def refresh_activity(self):
        activity = self.app.activity
        self.log_revision = activity.revision
        self.log_note.configure(text=activity.error)
        table = self.log_rows
        position = table.yview()[0]
        table.configure(state='normal')
        table.delete('1.0','end')
        category = self.log_filter.get()
        for stamp,group,detail in reversed(activity.events):
            if category in ('All events',group):
                table.insert('end',f'{stamp}  ·  {group}\n','timestamp')
                table.insert('end',detail+'\n\n')
        if table.index('end-1c')=='1.0':
            table.insert('end','No events in this category.')
        table.configure(state='disabled')
        table.yview_moveto(position)

    def remove_rule(self,name):
        rules = self.app.cfg['overlay_rules'].copy()
        rules.pop(name,None)
        self.set_option('overlay_rules',rules)
        self.show_rules()

    def show_rules(self):
        for child in self.rule_list.winfo_children():
            child.destroy()
        for name,include in sorted(self.app.cfg['overlay_rules'].items()):
            row = tk.Frame(self.rule_list,bg=PANEL)
            row.pack(fill='x',pady=self.q(2))
            self.button(row,'Remove',lambda n=name:self.remove_rule(n)).pack(side='right')
            self.label(row,'Game' if include else 'Excluded',13,MINT if include else GOLD,True).pack(side='left')
            label = self.label(row,name,13,INK)
            label.configure(wraplength=self.q(315))
            label.pack(side='left',padx=self.q(9))

    def overlay_key(self):
        hud = self.app.overlay
        drives = (self.app.data or {}).get('drives',[])
        warning = hud.counter.warning if hud.counter else hud.last_fps_warning
        if hud.prepared:
            warning = hud.prepared.warning or warning
        return (hud.active,hud.error,warning,
                tuple((d['id'],overlay.drive_label(d,i)) for i,d in enumerate(drives,1)))

    def refresh_overlay(self):
        app = self.app
        self.snapshot = self.overlay_key()
        active,error,warning,drives = self.snapshot
        self.choices = cfg = dict(app.cfg,overlay=active)
        for key,buttons in self.buttons.items():
            for value,button in buttons.items():
                on = value==cfg[key]
                button.configure(bg=MINT if on else LINE,fg=BG if on else INK)
        selected = cfg['overlay_metrics']
        for keys,button in self.presets.items():
            on = keys==selected and not ('drive_load' in keys and cfg['overlay_hidden_drives'])
            button.configure(bg='#203631' if on else LINE,fg=MINT if on else INK)
        colors = dict(fps=overlay.FPS_COLOR,gpu=BLUE,cpu=MINT,ram=PURPLE,drive=GOLD)
        for key,button in self.metric_buttons.items():
            self.mark(button,colors[key.split('_')[0]],key in selected,selected==(key,))
        show = 'drive_load' in selected or 'drive_temp' in selected
        key = drives if show and (len(drives)>1 or cfg['overlay_hidden_drives']) else ()
        if key!=self.drive_key:
            for child in self.disks.winfo_children():
                child.destroy()
            self.drive_buttons = {}
            self.drive_key = key
            if key:
                self.label(self.disks,'Include drives',13,SUB,True).pack(anchor='w',pady=self.q(3))
                grid = tk.Frame(self.disks,bg=PANEL)
                grid.pack(fill='x')
                for i,(disk,label) in enumerate(key):
                    self.drive_buttons[disk] = self.check_button(grid,i,label,
                                                                 lambda k=disk:self.toggle_drive(k))
        included = self.drive_buttons.keys()-set(cfg['overlay_hidden_drives'])
        for disk,button in self.drive_buttons.items():
            self.mark(button,GOLD,disk in included,included=={disk})
        index = cfg['overlay_display']
        if index>=len(self.screens):
            index = 0
        x,y,r,b = self.screens[index]
        self.display_text.configure(text='Follow game   ·   Primary when manual' if cfg['overlay_follow'] else
                                    f'Display {index+1} of {len(self.screens)}   ·   {r-x} × {b-y}')
        self.display_button.configure(state='normal' if len(self.screens)>1 else 'disabled')
        self.fps_status.configure(text=error or warning or (
                                      'No frame events yet. Focus the game for a few seconds.'
                                      if active and 'fps' in selected and app.overlay.fps is None else
                                      'Windowed or borderless fullscreen'),
                                  fg=GOLD if error or warning else MINT)
        sample = dict(cpu=dict(load=36,temp=53),gpus=[dict(load=96,temp=67)],
                      ram=dict(load=39,used=12.6*GIB,total=(app.data or {}).get('ram',{}).get('total')),
                      drives=[dict(id=disk,volumes=[dict(label=label)],temp=41,load=8)
                              for disk,label in drives])
        zoom = overlay.ZOOM[cfg['overlay_size']]
        scale = app.scale*zoom
        width = (r-x-2*round(overlay.EDGE*app.scale))/scale
        im = overlay.Hud(width,scale,cfg,{}).render(sample,fps=144)
        self.dimensions.configure(text=f'{im.width} × {im.height} px')
        if im.width>self.q(500) or self.scale!=app.scale:
            im = overlay.Hud(min(width,500/zoom),self.scale*zoom,cfg,{}).render(sample,fps=144)
        self.preview_photo = ImageTk.PhotoImage(overlay.preview_backdrop(im),master=self.win)
        self.preview.configure(image=self.preview_photo)


    def sensor_key(self):
        data = self.app.data or {}
        return (self.app.setup,self.app.paused,self.app.stale,data.get('helper'),
                tuple((title,value is None) for title,value in self.temperatures()))

    def temperatures(self):
        data = self.app.data
        if not data:
            return
        yield 'CPU   ·   '+data['cpu']['name'],data['cpu']['temp']
        for gpu in data['gpus']:
            yield 'GPU   ·   '+gpu['name'],gpu['temp']
        for i,drive in enumerate(data['drives'],1):
            volumes = ', '.join(v['label'] for v in drive.get('volumes',[]) if v.get('label'))
            yield (volumes or f'Disk {i}')+'   ·   '+drive['name'],drive['temp']

    def update_readouts(self):
        for label,(_,value) in zip(self.readouts,self.temperatures()):
            caption = temperature(value,self.app.cfg['fahrenheit'])
            if label.cget('text')!=caption:
                label.configure(text=caption)

    def sensors(self):
        app = self.app
        app.refresh_setup()
        self.snapshot = self.sensor_key()
        data = app.data or {}
        cpu = data.get('cpu',{})
        temp = cpu.get('temp')
        self.readouts = []
        self.text(cpu.get('name','Detecting processor…'),15,INK,True,4)
        if not data:
            self.text('Please wait for the first sample. Pulse will check which sensors need setup.',13)
            self.button(self.row(2),'Refresh status',self.recheck).pack(side='left')
            return
        if app.paused:
            self.text('Monitoring is paused. Resume the dashboard to see new readings.',13,GOLD)
        elif app.stale:
            self.text('Waiting for fresh sensor readings. Values below may be out of date.',13,GOLD)
        else:
            self.text('CPU temperature available' if temp is not None else 'Waiting for CPU temperature',
                      13,MINT if temp is not None else GOLD,True)
        if self.notice:
            self.text(self.notice,13,BLUE,True)
        self.line()
        status = app.setup
        if WIN:
            offer = status.offer_driver(temp)
            if status.driver=='disabled':
                driver = 'Disabled'
            elif status.driver=='installed':
                driver = 'Installed'+('  ·  '+status.version if status.version else '')
            elif temp is not None:
                driver = 'Reading available'
            else:
                driver = 'Setup available' if offer else 'Not recommended'
            self.status('1   PawnIO driver',driver,offer or status.driver=='disabled')
            if status.driver=='disabled':
                self.text('The driver is disabled. Check its installation with your administrator before continuing.',13)
            elif offer:
                self.text(f'{status.family} temperature access uses a Windows kernel driver. Choose the official signed edition and leave restricted access enabled. Approve the Windows prompt and follow the installer.',13)
                self.install_button('driver','Update PawnIO' if status.older else 'Install PawnIO')
            elif status.driver=='installed':
                self.text('The hardware driver is present. It stays installed independently of Pulse.',13)
            elif temp is not None:
                self.text('Another provider already supplies your CPU reading. No driver installation is needed.',13)
            else:
                self.text('Pulse could not confirm this CPU uses PawnIO. Check sensor support with your hardware vendor.',13)
            self.line()
            running = data.get('helper')
            label = ('Connected' if running and app.on_demand else 'Session helper' if running
                     else 'Installed' if app.on_demand else 'Disabled' if status.reader=='disabled'
                     else 'Optional setup')
            self.status('2   Pulse temperature reader',label,not running and not app.on_demand)
            if status.reader=='disabled':
                self.text('Windows has disabled the Pulse reader. Check its status in Services.',13)
            elif app.on_demand:
                self.text('Pulse starts this service on demand for CPU and drive temperatures. It stops after about 15 seconds without requests.',13)
                if not running or temp is None:
                    self.text('Allow a few seconds for readings. After a driver change, quit Pulse on this PC, wait 20 seconds and reopen it. Restart Windows if the installer asks.',13,GOLD)
            else:
                self.text('Install the on-demand service once from your administrator account to read CPU and drive temperatures without a prompt at every launch. You can also start the helper for this session only.',13)
                row = self.row(2)
                self.install_button('reader','Install reader',row)
                if not running:
                    self.button(row,'Try once as admin',self.try_once).pack(side='left',padx=self.q(7))
            self.line()
            if temp is None and status.reader=='installed' and status.driver=='installed':
                self.text('If the CPU remains blank, check that the reader was installed by your Windows account. Some sensors are unavailable in virtual machines.',13)
        else:
            self.status('Linux hardware sensors','Built in',False)
            self.text('Linux uses kernel hwmon and thermal zones. No PawnIO driver or Windows reader is required.',14)
            self.text('For Ryzen, check that the kernel exposes k10temp. Intel systems typically use coretemp. Run sensors from lm-sensors to compare readings.',14)
            self.text('AMD graphics use DRM and hwmon. NVIDIA needs NVML from the NVIDIA driver. SATA disks may require drivetemp or permission to read SMART data.',14)
            self.line()
        row = self.row(3)
        heading = 'Last temperatures' if app.paused or app.stale else 'Live temperatures'
        self.label(row,heading,15,INK,True).pack(side='left')
        self.button(row,'Refresh status',self.recheck).pack(side='right')
        for title,value in self.temperatures():
            row = self.row(2)
            label = self.label(row,'',14,GOLD if value is None else MINT,True)
            label.pack(side='right')
            self.readouts.append(label)
            name = self.label(row,title,13)
            name.configure(wraplength=self.q(425))
            name.pack(side='left')
        self.update_readouts()
        self.text('A dash means no reading. Drive temperatures refresh about every five seconds.',13,space=3)
        if any(d['temp'] is None for d in data.get('drives',[])):
            self.text('Some controllers and USB enclosures do not pass through drive temperatures. Check the device driver and SMART support.',13)
        if any(d['temp'] is None for d in data.get('gpus',[])):
            self.text('For missing GPU temperatures, check the graphics driver and its sensor support.',13)

    def status(self,title,value,attention):
        row = self.row(4)
        self.label(row,title,15,INK,True).pack(side='left')
        self.label(row,value,13,GOLD if attention else MINT,True).pack(side='right')

    def install_button(self,kind,caption,parent=None):
        path,_,_ = sensor_setup.payload(kind)
        if not path.is_file():
            self.text(f'{path.name} is missing. Extract the whole Windows ZIP before opening Pulse.',13,GOLD)
            return
        button = self.button(parent or self.row(2),caption+'…',lambda:self.install(kind))
        button.configure(bg=MINT,fg=BG)
        button.pack(side='left')

    def try_once(self):
        if not self.busy and self.app.request_sensors():
            self.notice = 'Looking for extra sensors. Leave Pulse open for this session.'
            self.show('Sensors')

    def install(self,kind):
        if self.busy or not self.app.data:
            return
        self.app.refresh_setup()
        status = self.app.setup
        if ((kind=='driver' and not status.offer_driver(self.app.data['cpu']['temp']))
                or (kind=='reader' and status.reader!='absent')):
            self.show('Sensors')
            return
        self.busy = kind
        self.app.log('Sensors','Requested PawnIO setup.' if kind=='driver' else
                     'Requested temperature reader setup.')
        for child in self.body.winfo_children():
            child.destroy()
        self.text('Installing PawnIO' if kind=='driver' else 'Installing Pulse temperature reader',19,INK,True)
        self.text('Complete the Windows prompt to continue. Cancel it to keep your current configuration.')
        if kind=='driver':
            self.text('Use the default signed driver and restricted access. Restart Windows if requested.',14,MINT,True)
        threading.Thread(target=_install,args=(self.result,kind),daemon=True).start()

    def recheck(self):
        self.notice = ''
        self.app.worker.wake.set()
        self.show('Sensors')
        self.app.draw()

    def poll(self):
        if self.busy and not self.result.empty():
            code,message = self.result.get()
            kind,self.busy = self.busy,None
            self.app.log('Sensors',f'{kind.capitalize()} setup returned status {code}.')
            self.app.refresh_setup()
            detected = (self.app.setup.driver if kind=='driver' else self.app.setup.reader)
            if code in (1223,1602):
                self.notice = 'Setup canceled.'
            elif code in (3010,1641):
                self.notice = 'Windows needs a restart to finish setup.'
            elif code!=0:
                self.notice = message or f'Setup returned Windows error {code}. Check administrator access and retry.'
            elif detected!='installed':
                self.notice = 'Setup closed without a detected installation. Refresh status after any required restart.'
            elif kind=='driver':
                self.notice = ('Driver detected. Quit Pulse for 20 seconds and reopen it to reconnect the reader.'
                               if self.app.on_demand else 'Driver detected. Install the reader or try it once below.')
            else:
                self.notice = 'Reader installed. Allow a few seconds for readings to appear.'
            self.app.worker.wake.set()
            self.show('Sensors')
            self.app.draw()
        if not self.busy:
            if self.section=='Sensors' and self.snapshot!=self.sensor_key():
                self.show('Sensors')
            elif self.section=='Sensors':
                self.update_readouts()
            if self.section=='Overlay' and self.overlay_key()!=self.snapshot:
                self.refresh_overlay()
            if self.section=='Activity' and (self.log_revision!=self.app.activity.revision or
                    self.log_note.cget('text')!=self.app.activity.error):
                self.refresh_activity()
        self.timer = self.win.after(400,self.poll)

    def optimizer(self):
        self.text('Find what is using this PC',15,MINT,True)
        self.text('Sort by CPU, GPU, RAM, or read and write rates. Use Ctrl+F to find a name or process ID. Freeze list holds the order while you compare rows.')
        self.line()
        self.text('1   Select files or apps',15,INK,True)
        self.text('Check the apps you want to quit in Apps to close or use the checkboxes in the process list. Only recognized optional apps in your session can be selected. Other processes are view only.',13)
        self.text('Files to clean looks for temporary files at least 7 days old, and logs and crash reports at least 30 days old. Linux also checks old thumbnail caches.',13)
        self.text('2   Review the exact items',15,INK,True)
        self.text('Review & optimize shows file paths, app names and process IDs, including detected helpers. Click a row to keep it. Use Back to change your selection.',13)
        self.text('3   Save your work and confirm',15,INK,True)
        self.text('Selected files are deleted permanently. Apps have 3 seconds to quit before Pulse ends the listed processes. Clear the force quit option for a normal close only. Closing an app can interrupt a call or download and discard unsaved work.',13,GOLD)
        self.text('Results list completed changes and any issues. If an app immediately restarts, its new process is shown and left running.',13)
        self.button(self.row(),'Open optimizer',self.open_optimizer).pack(side='left')

    def open_optimizer(self):
        self.close()
        self.app.open_optimizer()

    def group(self):
        self.text('Share readings on a private LAN or VPN',15,MINT,True)
        self.text('Every paired PC can see every other connected PC. Keep Pulse running on each one. You can close the dashboard and leave Pulse in the tray.')
        self.line()
        self.text('1   On the first PC',15,INK,True)
        self.text('Choose Command Center → Create group. Name the PC, select its private network address and choose Create & invite.',13)
        self.text('2   On the next PC',15,INK,True)
        self.text('Choose Join group. Select its own address and paste the entire invitation, including the address and code. Leave the invitation open until connected. Each code works once for 10 minutes.',13)
        self.text('3   Add more computers',15,INK,True)
        self.text('Use + Invite on any connected PC. Choose a machine card to view its readings. Manage group → Pause sharing stops sending and receiving on this PC.',13)
        self.line()
        self.text('Connection tips',15,INK,True)
        self.text('Check the selected address and allow Pulse on your trusted private network if prompted. Each pair needs a route over TCP port 47821. Keep the port off the public internet.',13)
        self.text('Only invite people you trust. Members can see hardware, volume labels and readings and can invite others. The optimizer and game overlay always use this PC.',13)

    def readings(self):
        self.text('Click a section header to expand or collapse it. Use the top pause button to freeze readings, including the overlay. The graphs cover 60 refresh intervals.')
        for title,detail in (
            ('CPU and GPU','Load is the percentage in use. CPU combines all logical processors. GPU readings depend on the driver. On Ryzen, Pulse prefers the package temperature over individual dies.'),
            ('Memory','Used RAM is total physical memory minus available memory. GiB uses powers of 1024.'),
            ('Drives','Activity is the percentage of time the disk was busy. R and W show read and write rates. Used space and capacity are separate from activity. Drive temperatures refresh about every 5 seconds.'),
            ('Missing values','A dash means the sensor has no reading yet or the hardware does not expose it. Give Pulse a few seconds, then check Sensor setup on the PC with the missing reading.'),
            ('Controls','Use Tab and Enter to reach dashboard controls. Escape clears focus. Use the mouse wheel or Page Up and Page Down to scroll. Ctrl+Q in the dashboard quits Pulse.')):
            self.text(title,15,INK,True,3)
            self.text(detail,13,SUB,False,10)

    def close(self):
        if not self.busy:
            self.win.destroy()

    def destroyed(self,event):
        if event.widget==self.win and self.timer:
            self.win.after_cancel(self.timer)
            self.timer = None
