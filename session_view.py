"""Game session graphs using the dashboard's colors and standard Tk widgets."""
import tkinter as tk
from tkinter import ttk

from dashboard import BG, PANEL, LINE, INK, SUB, MINT, BLUE
from optimizer_view import Button, style_scrollbars
from session_history import APP_METRICS, INTERVAL


class HistoryWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root, bg=BG)
        self.app = app
        self.title('Pulse  •  Game sessions')
        self.withdraw()
        width,height = 830,520
        x = max(0,app.root.winfo_rootx()+(app.root.winfo_width()-width)//2)
        y = max(0,app.root.winfo_rooty()+(app.root.winfo_height()-height)//2)
        self.geometry(f'{width}x{height}+{x}+{y}')
        self.minsize(610,390)
        self.transient(app.root)
        self.bind('<Escape>', lambda event:self.destroy())
        self.job = None
        self.selection = None
        self.displayed = []
        self.metric_keys = []
        self.record = tk.BooleanVar(self,app.cfg['record_games'])
        style_scrollbars(self,app.scale)
        style = ttk.Style(self)
        style.configure('Pulse.Session.TCombobox',padding=5,arrowcolor=SUB,bordercolor=LINE)
        style.map('Pulse.Session.TCombobox',fieldbackground=[('readonly',PANEL)],
                  foreground=[('readonly',INK)],background=[('readonly',PANEL)],
                  selectbackground=[('readonly',PANEL)],selectforeground=[('readonly',MINT)])
        header = tk.Frame(self,bg=BG,padx=18,pady=14)
        header.pack(fill='x')
        tk.Label(header,text='Game sessions',bg=BG,fg=INK,font=('TkDefaultFont',16,'bold')).pack(side='left')
        tk.Checkbutton(header,text='Record game sessions',variable=self.record,command=self.toggle,
                       bg=BG,fg=INK,selectcolor=PANEL,activebackground=BG,activeforeground=MINT).pack(side='right')
        body = tk.Frame(self,bg=BG,padx=18)
        body.pack(fill='both',expand=True)
        self.sessions = ttk.Combobox(body,state='readonly',style='Pulse.Session.TCombobox')
        self.sessions.pack(fill='x',pady=(0,8))
        self.sessions.bind('<<ComboboxSelected>>',self.select_session)
        filters = tk.Frame(body,bg=BG)
        filters.pack(fill='x',pady=(0,8))
        self.app_list = ttk.Combobox(filters,state='readonly',width=24,style='Pulse.Session.TCombobox')
        self.app_list.pack(side='left',padx=(0,8))
        self.app_list.bind('<<ComboboxSelected>>',self.refresh)
        self.metrics = ttk.Combobox(filters,state='readonly',style='Pulse.Session.TCombobox')
        self.metrics.pack(side='left',fill='x',expand=True)
        self.metrics.bind('<<ComboboxSelected>>',self.draw)
        self.canvas = tk.Canvas(body,bg=PANEL,highlightthickness=1,highlightbackground=LINE)
        self.canvas.pack(fill='both',expand=True)
        self.canvas.bind('<Configure>', self.draw)
        self.note = tk.Label(body,bg=BG,fg=SUB,anchor='w',justify='left',wraplength=550)
        self.note.pack(fill='x',pady=8)
        footer = tk.Frame(self,bg=BG,padx=18,pady=10)
        footer.pack(fill='x')
        Button(footer,'Done',self.destroy,app.scale,True,85).pack(side='right')
        self.poll()
        self.deiconify()

    def destroy(self):
        if self.job is not None:
            self.after_cancel(self.job)
            self.job = None
        super().destroy()
        # Drop the Tcl variable on the UI thread before the window is collected.
        self.record = None

    def poll(self):
        self.refresh()
        self.job = self.after(1250,self.poll)

    def toggle(self):
        self.app.cfg['record_games'] = bool(self.record.get())
        self.app.log('Game sessions','Recording enabled.' if self.record.get() else 'Recording disabled.')
        if not self.record.get():
            self.app.game_history.stop()
        self.app.save()
        self.refresh()

    def select_session(self,event):
        index = self.sessions.current()
        self.selection = self.displayed[index] if index>=0 else None
        self.app_list.set('')
        self.metrics.set('')
        self.refresh()

    def refresh(self,event=None):
        history = self.app.game_history
        self.record.set(self.app.cfg['record_games'])
        self.displayed = list(history.sessions)
        index = next((i for i,s in enumerate(self.displayed) if s is self.selection),0)
        self.selection = self.displayed[index] if self.displayed else None
        self.sessions.configure(values=[f'{s.date}  ·  {s.name}'+('  ·  Recording' if s is history.current else '')
                                        for s in self.displayed])
        if self.displayed:
            self.sessions.current(index)
        else:
            self.sessions.set('No recorded sessions')
        samples = self.selection.samples if self.selection else ()
        names = sorted({name for sample in samples for name in sample.apps})
        options = ['Whole PC',*names]
        selected = self.app_list.get()
        self.app_list.configure(values=options)
        if selected not in options:
            self.app_list.current(0)
        whole = self.app_list.current()==0
        if whole:
            self.metric_keys = list(dict.fromkeys(key for sample in samples for key in sample.system))
            labels = [label for label,_ in self.metric_keys]
        else:
            self.metric_keys = [(title,unit) for _,title,unit,_ in APP_METRICS]
            labels = [label for label,_ in self.metric_keys]
        selected = self.metrics.get()
        self.metrics.configure(values=labels)
        if not labels:
            self.metrics.set('No metrics yet')
        elif selected not in labels:
            self.metrics.current(0)
        self.note.configure(text=('Temperature and drive activity describe the whole PC. '
            'Per-app graphs show CPU, busiest GPU engine, RAM and I/O for the game and top apps.'
            if self.selection else 'Turn recording on and focus a game. Pulse can record from the tray. '
                                   'Up to eight sessions stay available until you quit Pulse.'))
        self.draw()

    def draw(self,event=None):
        cv = self.canvas
        cv.delete('all')
        width,height = cv.winfo_width(),cv.winfo_height()
        if width<150 or height<110:
            return
        index = self.metrics.current()
        samples = self.selection.samples if self.selection else ()
        if index<0 or not samples:
            cv.create_text(width/2,height/2,text='No samples yet',fill=SUB)
            return
        metric = self.metric_keys[index]
        name = self.app_list.get()
        whole = self.app_list.current()==0
        points = [(s.elapsed, s.system.get(metric) if whole else
                   s.apps[name][index] if name in s.apps else None) for s in samples]
        available = [v for _,v in points if v is not None]
        if not available:
            cv.create_text(width/2,height/2,text='This metric was unavailable during the session',fill=SUB)
            return
        left,top,right,bottom = 70,24,width-24,height-35
        unit = metric[1]
        fahrenheit = unit=='°C' and self.app.cfg['fahrenheit']
        if fahrenheit:
            unit='°F'
            points=[(t,None if v is None else v*1.8+32) for t,v in points]
            available=[v*1.8+32 for v in available]
        high = 100 if unit=='%' else max(1,max(available)*1.1)
        low = min(0,min(available))
        first,last = points[0][0],points[-1][0]
        span = max(INTERVAL,last-first)
        for division in range(5):
            factor=division/4
            y=bottom-factor*(bottom-top)
            cv.create_line(left,y,right,y,fill=LINE)
            cv.create_text(left-8,y,text=f'{low+(high-low)*factor:.3g} {unit}',fill=SUB,anchor='e')
        previous=None
        for stamp,value in points:
            if value is None:
                previous=None
                continue
            x=left+(stamp-first)/span*(right-left)
            y=bottom-(value-low)/(high-low)*(bottom-top)
            if previous and stamp-previous[2]<=INTERVAL*2.5:
                cv.create_line(previous[0],previous[1],x,y,fill=MINT,width=2)
            else:
                cv.create_oval(x-2,y-2,x+2,y+2,fill=BLUE,outline='')
            previous=x,y,stamp
        for x,seconds,anchor in ((left,first,'w'),(right,last,'e')):
            minutes,secs=divmod(round(seconds),60)
            cv.create_text(x,bottom+18,text=f'{minutes}:{secs:02d}',fill=SUB,anchor=anchor)
