"""Pulse's local System Optimizer. No changes are made from the live view."""
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk
from pathlib import Path
from PIL import ImageTk

import cleanup
import processes
from dashboard import BG, PANEL, LINE, INK, SUB, DIM, MINT, GOLD, BLUE, icon
from optimizer_view import Button, Choices, ProcessView, Surface, leaders, size_text, count, style_scrollbars


def outcome_details(outcomes):
    groups = {}
    for item,error in outcomes.items():
        if isinstance(item,processes.App):
            yield f'{Path(item.exe).name} (PID {item.pid}) • {error or "closed and verified"}.'
        else:
            key = (item.kind,error or 'deleted')
            count,amount = groups.get(key,(0,0))
            groups[key] = count+1,amount+item.size
    for (kind,status),(count,amount) in groups.items():
        yield f'{kind} • {count} files ({size_text(amount)}) • {status}.'


def collect(out, stop, pause):
    sampler = None
    first = True
    try:
        while not stop.is_set():
            if pause.is_set():
                stop.wait(.2)
                continue
            try:
                if sampler is None:
                    sampler = processes.Sampler()
                rows = sampler.sample(stop)
                out.put(('rows', rows))
            except Exception:
                out.put(('unavailable', None))
            stop.wait(.55 if first else 2)
            first = False
    finally:
        if sampler:
            sampler.close()


def rescan(out, stop):
    try:
        out.put(('files', cleanup.scan(stop)))
    except Exception:
        out.put(('scan_failed', None))


def apply_plan(out, stop, files, apps, force):
    """The immutable tuples come from the final review. Never expand a selection."""
    results = {}
    busy = cleanup.in_use(files)
    for item in files:
        if stop.is_set():
            break
        try:
            results[item] = 'File in use' if str(item.path) in busy else cleanup.remove(item)
        except Exception:
            results[item] = 'Could not remove'
        if len(results) % 100 == 0:
            out.put(('progress', len(results)))
    if apps and not stop.is_set():
        try:
            out.put(('closing',time.monotonic()))
            results.update(processes.close_apps(apps, force, stop))
        except Exception:
            for app in apps:
                results.setdefault(app, 'Could not verify exit')
    out.put(('done', results))


class Optimizer(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root, bg=BG)
        self.app = app
        self.withdraw()
        self.title('Pulse  •  System Optimizer')
        self.transient(app.root)
        self.family = 'Segoe UI' if os.name=='nt' else 'DejaVu Sans'
        screen_w, screen_h = self.winfo_screenwidth(), self.winfo_screenheight()
        self.scale = min(app.scale, (screen_w-24)/927, (screen_h-84)/565)
        q = self.q
        width, height = min(q(1120), screen_w-24), min(q(754), screen_h-84)
        x = app.root.winfo_rootx()+(app.root.winfo_width()-width)//2
        y = app.root.winfo_rooty()+(app.root.winfo_height()-height)//2
        self.geometry(f'{width}x{height}+{max(0,min(x,screen_w-width-12))}+{max(0,min(y,screen_h-height-84))}')
        self.minsize(q(927), q(565))
        style_scrollbars(self,self.scale)
        self.protocol('WM_DELETE_WINDOW', self.dismiss)
        self.bind('<Escape>', self.escape)
        self.bind('<Control-f>', self.find_process)
        self.bind('<F5>', lambda e:self.scan() if self.page=='live' else None)
        self.bind('<Configure>', self.resize)
        self.stop, self.pause = threading.Event(), threading.Event()
        self.out = queue.SimpleQueue()
        self.timer = self.resize_timer = None
        self.rows, self.last_rows, self.files, self.apps = [], [], {}, {}
        self.selected_files, self.selected_apps = set(), set()
        self.rules = {r.key:r for r in cleanup.rules()}
        self.page = 'live'
        self.closing = None
        self.scanning = self.frozen = False
        self.icons = {}
        self.live = tk.Frame(self, bg=BG)
        self.live.pack(fill='both', expand=True, padx=q(20), pady=q(15))
        self.build_live()
        self.scan()
        self.sampler = self.start(collect, self.pause)
        self.poll()
        self.deiconify()
        self.lift()
        self.focus_set()

    def q(self, v):
        return round(self.scale*v)

    def font(self, size, bold=False):
        return self.family, -self.q(size), 'bold' if bold else 'normal'

    def label(self, parent, text, size=13, color=SUB, bold=False, **kwargs):
        return tk.Label(parent, text=text, font=self.font(size,bold), bg=parent.cget('bg'),
                        fg=color, padx=0, pady=0, bd=0, anchor='w', **kwargs)

    def glyph(self, parent, key, size, color):
        cache = key,size,color
        if cache not in self.icons:
            self.icons[cache] = ImageTk.PhotoImage(icon(key,self.q(size),color), master=self)
        return self.label(parent,'',image=self.icons[cache])

    def panel(self, parent):
        return tk.Frame(parent,bg=PANEL,highlightthickness=1,highlightbackground=LINE)

    def start(self, target, *args):
        thread = threading.Thread(target=target, args=(self.out,self.stop,*args), daemon=True)
        thread.start()
        return thread

    def build_live(self):
        q, s = self.q, self.scale
        top = tk.Frame(self.live, bg=BG)
        top.pack(fill='x', pady=(0,q(13)))
        self.glyph(top,'optimizer',29,MINT).pack(side='left', padx=(0,q(9)))
        self.label(top,'System Optimizer',25,INK,True).pack(side='left')
        self.label(top,'This PC only',13,MINT,True).pack(side='left', padx=q(16))
        self.refresh_button = Button(top,'Rescan files',self.scan,s,width=116)
        self.refresh_button.pack(side='right')
        self.scan_summary = self.label(top,'',13,SUB)
        self.scan_summary.pack(side='right',padx=q(14))

        self.tiles = tk.Canvas(self.live,bg=BG,highlightthickness=0,height=q(74))
        self.tiles.pack(fill='x',pady=(0,q(14)))
        self.tile_image = self.tiles.create_image(0,0,anchor='nw')
        self.tiles.bind('<Configure>',lambda e:self.draw_leaders())
        self.tiles.bind('<Map>',lambda e:self.draw_leaders())

        bottom = tk.Frame(self.live,bg=BG)
        bottom.pack(side='bottom', fill='x',pady=(q(14),0))
        self.review_button = Button(bottom,'Review & optimize',self.review,s,True,177,43)
        self.review_button.pack(side='right')
        self.summary = self.label(bottom,'',15,INK,True)
        self.summary.pack(anchor='w')
        self.label(bottom,'Nothing changes until you review and run the optimizer.',13,SUB).pack(
            anchor='w',pady=(q(3),0))
        self.body = body = tk.Frame(self.live,bg=BG)
        body.pack(fill='both',expand=True)
        body.columnconfigure(0,weight=1)
        body.columnconfigure(1,minsize=q(335))
        body.rowconfigure(0,weight=1)
        left = self.panel(body)
        left.grid(row=0,column=0,sticky='nsew',padx=(0,q(14)))
        right = tk.Frame(body,bg=BG,width=q(335))
        right.grid(row=0,column=1,sticky='nsew')
        right.grid_propagate(False)
        right.columnconfigure(0,weight=1)
        right.rowconfigure(0,weight=0)
        right.rowconfigure(1,weight=1)
        title = tk.Frame(left,bg=PANEL)
        title.pack(fill='x',padx=q(14),pady=q(12))
        self.label(title,'Processes',17,INK,True).pack(side='left')
        self.process_count = self.label(title,'',13,MINT,True)
        self.process_count.pack(side='left',padx=q(9))
        self.freeze_button = Button(title,'Freeze list',self.freeze,s,width=99,height=31)
        self.freeze_button.pack(side='right')
        search = tk.Frame(title,bg=BG,highlightbackground=LINE,highlightthickness=1)
        search.pack(side='right',padx=q(10))
        self.glyph(search,'search',16,DIM).pack(side='left',padx=(q(9),q(7)))
        self.query = tk.StringVar(self)
        self.search = tk.Entry(search,textvariable=self.query,font=self.font(13),fg=INK,
                               bg=BG,bd=0,width=18,relief='flat',insertbackground=MINT)
        self.search.pack(side='left',ipady=q(6),padx=(0,q(6)))
        self.placeholder = self.label(search,'Name or PID',13,DIM)
        self.placeholder.bind('<Button-1>',lambda e:self.search.focus_set())
        self.search.bind('<FocusIn>',lambda e:self.placeholder.place_forget())
        self.search.bind('<FocusOut>',lambda e:self.hint())
        self.query_trace = self.query.trace_add('write', lambda *_:self.refresh_processes())
        self.hint()
        self.detail = self.label(left,'',12,SUB,width=1)
        self.detail.pack(side='bottom',fill='x',padx=q(14),pady=q(10))
        self.inspect(None)
        table = tk.Frame(left,bg=PANEL)
        table.pack(fill='both',expand=True)
        self.table = ProcessView(table,s,self.inspect,self.toggle_app)
        self.table.selected = self.selected_apps
        self.table.bind('<Leave>',lambda e:self.inspect(None),add='+')
        for i, (text, glyph, color) in enumerate((('Files to clean','disk',GOLD),
                                                  ('Apps to close','screen',BLUE))):
            part = self.panel(right)
            part.grid(row=i,column=0,sticky='nsew',pady=(q(12) if i else 0,0))
            bar = tk.Frame(part,bg=PANEL)
            bar.pack(fill='x',padx=q(14),pady=(q(12),q(7)))
            self.glyph(bar,glyph,19,color).pack(side='left',padx=(0,q(8)))
            self.label(bar,text,16,INK,True).pack(side='left')
            if not i:
                self.space = self.label(bar,'',13,GOLD,True)
                self.space.pack(side='right')
                area = tk.Frame(part,bg=PANEL,height=q(len(self.rules)*51))
                area.pack(fill='both',expand=True,pady=(0,q(7)))
                area.pack_propagate(False)
                self.file_list = Choices(area,s,self.toggle_rule,'Scanning…',51)
            else:
                self.app_count = self.label(bar,'',13,BLUE,True)
                self.app_count.pack(side='right')
                self.label(part,'Select an app to close it with its helpers',12,SUB).pack(
                    anchor='w',padx=q(15),pady=(0,q(6)))
                area = tk.Frame(part,bg=PANEL)
                area.pack(fill='both',expand=True,pady=(0,q(7)))
                self.app_list = Choices(area,s,self.toggle_app,'No optional apps detected')

    def resize(self, event):
        if event.widget != self or self.page != 'live':
            return
        if self.resize_timer:
            self.after_cancel(self.resize_timer)
        self.resize_timer = self.after(50,self.fit)

    def fit(self):
        self.resize_timer = None
        if self.page != 'live':
            return
        if self.winfo_height() < self.q(666):
            self.tiles.pack_forget()
        elif not self.tiles.winfo_manager():
            self.tiles.pack(before=self.body,fill='x',pady=(0,self.q(14)))

    def hint(self):
        if not self.query.get() and self.focus_get()!=self.search:
            self.placeholder.place(in_=self.search,relx=0,rely=.5,anchor='w')

    def find_process(self, event):
        if self.page=='live':
            self.search.focus_set()
            self.search.selection_range(0,'end')
        return 'break'

    def inspect(self, row):
        if not row:
            text = 'Check an app to close it. Other rows are view only. A dash means unavailable.'
        else:
            app = self.table.owner(row)
            action = f'Select {app.label} to close' if app else 'View only'
            if app in self.selected_apps:
                action = f'Unselect {app.label}'
            text = f'{action}   ·   PID {row.pid}   ·   {row.name}'
        self.detail.configure(text=text)

    def draw_leaders(self):
        if not self.tiles.winfo_ismapped():
            return
        view = Surface(self.tiles.winfo_width(),self.tiles.winfo_height(),self.scale,BG)
        leaders(view, self.rows)
        self.leaders = ImageTk.PhotoImage(view.im, master=self)
        self.tiles.itemconfigure(self.tile_image,image=self.leaders)

    def refresh_processes(self):
        self.table.refresh(self.rows,self.query.get())
        total = len(self.rows)
        self.process_count.configure(text=str(total) if not self.query.get()
                                     else f'{len(self.table.entries)} / {total}')

    def freeze(self):
        self.frozen = not self.frozen
        self.freeze_button.update_label('Resume' if self.frozen else 'Freeze list')
        if not self.frozen:
            self.set_rows(self.last_rows)

    def set_rows(self, rows):
        self.last_rows = rows
        self.apps = {r.app:r for r in rows if r.app}
        self.selected_apps.intersection_update(self.apps)
        self.table.available = self.apps
        if not self.frozen:
            self.rows = rows
            self.table.owners = {p.pid:a for a in self.apps for p in (a,*a.helpers)}
            self.refresh_processes()
            self.draw_leaders()
        else:
            self.table.paint()
        self.refresh_apps()
        self.totals()

    def scan(self):
        if self.scanning:
            return
        self.files = {}
        self.selected_files.clear()
        self.scanning = True
        self.app.log('Optimizer','Scanning for old files.')
        self.scan_summary.configure(text='Checking for old files…',fg=SUB)
        self.refresh_button.update_label('Scanning…',False)
        self.refresh_files()
        self.totals()
        self.start(rescan)

    def set_files(self, scan):
        self.scanning = False
        self.refresh_button.update_label('Rescan files')
        if scan is None:
            self.app.log('Optimizer','File scan unavailable.')
            self.scan_summary.configure(text='Scan unavailable. Try again.',fg=GOLD)
        else:
            self.files = {key:[f for f in scan.files if f.kind==key] for key in self.rules}
            note = count(len(scan.files),'file')+' found'
            if scan.skipped:
                note += f'   ·   {scan.skipped} skipped'
            if scan.limited:
                note += '   ·   Scan limit reached'
            self.app.log('Optimizer',note+' • '+size_text(sum(f.size for f in scan.files)))
            self.scan_summary.configure(text=note,fg=GOLD if scan.limited else SUB)
        self.refresh_files()
        self.totals()

    def refresh_files(self):
        entries = []
        total = 0
        for key,rule in self.rules.items():
            found = self.files.get(key,[])
            amount = sum(f.size for f in found)
            total += amount
            checked = len(self.selected_files.intersection(found))
            state = None if not found else ''
            if checked:
                state = 'check' if checked==len(found) else 'partial'
            description = count(len(found),'file') + f'   ·   {rule.days}+ days old'
            if checked and checked<len(found):
                description = f'{checked} of {len(found)} selected'
            entries.append((key,rule.name,description,size_text(amount),state))
        self.file_list.entries = [] if self.scanning else entries
        self.file_list.paint()
        self.space.configure(text='—' if self.scanning else size_text(total))

    def refresh_apps(self):
        ordered = sorted(self.apps,key=lambda app:(app.label,app.pid))
        memory = {r.pid:r.ram for r in self.last_rows}
        def usage(app):
            sizes = [memory.get(p.pid) for p in (app,*app.helpers)]
            return sum(size or 0 for size in sizes) if any(size is not None for size in sizes) else None
        self.app_list.entries = [
            (app,app.label,f'PID {app.pid}   ·   '+(count(len(app.helpers),'helper')
             if app.helpers else Path(app.exe).name),
             size_text(usage(app)),'check' if app in self.selected_apps else '')
            for app in ordered]
        self.app_list.paint()
        self.app_count.configure(text=str(len(ordered)))

    def toggle_rule(self, key):
        items = self.files.get(key,[])
        if self.selected_files.issuperset(items):
            self.selected_files.difference_update(items)
        else:
            self.selected_files.update(items)
        self.refresh_files()
        self.totals()

    def toggle_app(self, app):
        if app in self.apps:
            self.selected_apps.symmetric_difference_update({app})
            self.table.paint()
        self.refresh_apps()
        self.totals()

    def totals(self):
        files, apps = len(self.selected_files),len(self.selected_apps)
        amount = size_text(sum(f.size for f in self.selected_files))
        text = f'{count(files,"file")}  ·  {amount}   /   {count(apps,"app")} to close'
        if self.page=='live':
            self.summary.configure(text=text if apps or files else 'Select files or apps to optimize')
            ready = bool(apps or files) and not self.scanning
            if ready != (self.review_button.cget('state')=='normal'):
                self.review_button.update_label('Review & optimize',ready)
        elif self.page=='review':
            self.review_total.configure(text=text)
            label = 'Run optimizer' if files or not apps else ('Close app' if apps==1 else 'Close apps')
            self.run_button.update_label(label,bool(apps or files))

    def poll(self):
        while not self.out.empty():
            key, value = self.out.get()
            if key=='rows' and self.page=='live':
                self.set_rows(value)
            elif key=='unavailable' and self.page=='live':
                self.set_rows([])
                self.detail.configure(text='Process list unavailable. Retrying…')
            elif key in ('files','scan_failed'):
                self.set_files(value)
            elif key=='progress':
                self.review_total.configure(text=f'Checked {count(value,"file")}…')
            elif key=='closing':
                self.closing = value
                self.heading.configure(text='Closing selected apps…')
            elif key=='done':
                self.closing = None
                self.results(value)
        if self.closing is not None:
            seconds = max(0,3-int(time.monotonic()-self.closing))
            if not seconds:
                note = 'Checking which processes exited and whether an app reopened…'
            elif self.force.get():
                note = f'Waiting for a normal exit. Force quit for remaining listed processes in {seconds} s.'
            else:
                note = 'Waiting for a normal exit. Apps that stay open will be left running.'
            self.instruction.configure(text=note)
        self.timer = self.after(120,self.poll)

    def escape(self,event):
        if self.page in ('review','results'):
            self.back()
        elif self.page=='live' and self.query.get():
            self.query.set('')
        else:
            self.dismiss()

    def dismiss(self):
        if self.page!='running':
            self.destroy()

    def destroy(self):
        self.stop.set()
        self.app.optimizer = None
        for timer in (self.timer,self.resize_timer):
            if timer:
                self.after_cancel(timer)
        self.query.trace_remove('write',self.query_trace)
        super().destroy()
        # Each stored child holds its master. Release those cycles while still
        # on Tk's thread, including any images attached to the canvas widgets.
        for name,value in tuple(vars(self).items()):
            if name!='master' and isinstance(value,(tk.Misc,tk.Variable,ImageTk.PhotoImage)):
                setattr(self,name,None)
        self.icons.clear()
        self.marks = {}

    def review(self):
        if self.scanning or not (self.selected_apps or self.selected_files):
            return
        self.pause.set()
        self.page = 'review'
        self.live.pack_forget()
        self.review_items = (sorted((a for a in self.apps if a in self.selected_apps),
                                    key=lambda a:(a.label,a.pid)) +
                             [f for group in self.files.values() for f in group if f in self.selected_files])
        self.build_review()

    def build_review(self):
        q, s = self.q, self.scale
        self.sheet = page = tk.Frame(self,bg=BG)
        page.pack(fill='both',expand=True,padx=q(24),pady=q(22))
        header = tk.Frame(page,bg=BG)
        header.pack(fill='x')
        self.glyph(header,'optimizer',27,MINT).pack(side='left',padx=(0,q(9)))
        self.heading = self.label(header,'Review changes',24,INK,True)
        self.heading.pack(side='left')
        self.label(header,'This PC only',13,MINT,True).pack(side='right')
        self.review_total = self.label(page,'',16,INK,True)
        self.review_total.pack(fill='x',pady=(q(19),q(5)))
        self.instruction = self.label(page,'Uncheck anything you want to keep. Click a row or use the arrow keys and Space.')
        self.instruction.pack(fill='x',pady=(0,q(12)))

        footer = tk.Frame(page,bg=BG)
        footer.pack(side='bottom',fill='x',pady=(q(14),0))
        self.run_button = Button(footer,'Run optimizer',self.run_plan,s,True,178,44)
        self.run_button.pack(side='right')
        self.back_button = Button(footer,'Back',self.back,s,width=92,height=44)
        self.back_button.pack(side='right',padx=q(12))
        self.force = tk.BooleanVar(self,bool(self.selected_apps))
        self.force_check = tk.Checkbutton(footer, text='Force quit listed processes still running after 3 seconds',
                  variable=self.force, bg=BG,fg=INK,selectcolor=LINE, activebackground=BG,
                  activeforeground=MINT, cursor='hand2',font=self.font(14),bd=0,
                  highlightbackground=BG,highlightcolor=MINT,anchor='w',command=self.update_review)
        self.warning = self.label(page,'',14,GOLD,True,justify='left',wraplength=q(852))
        self.warning.pack(side='bottom',fill='x',pady=(q(13),0))

        panel = self.panel(page)
        panel.pack(fill='both',expand=True)
        bar = ttk.Scrollbar(panel,orient='vertical',style='Pulse.Vertical.TScrollbar')
        bar.pack(side='right',fill='y')
        self.listing = listing = tk.Text(panel,bg=PANEL,fg=INK,bd=0,highlightthickness=0,
            font=self.font(14),padx=q(14),pady=q(8),cursor='hand2',wrap='char',
            yscrollcommand=bar.set,selectbackground=LINE,takefocus=True)
        bar.configure(command=listing.yview)
        listing.pack(fill='both',expand=True)
        listing.tag_configure('choice',font=self.font(14,True),spacing1=q(8),spacing3=q(2))
        listing.tag_configure('path',font=self.font(13),foreground=SUB,lmargin1=q(29),
                              lmargin2=q(29),spacing3=q(9))
        listing.tag_configure('highlight',background='#203344')
        listing.tag_configure('skip',foreground=GOLD)
        listing.tag_configure('ok',foreground=MINT)
        self.marks = {k:ImageTk.PhotoImage(icon(k,q(20),MINT if k=='check' else DIM),master=self)
                      for k in ('check','empty')}
        self.images = []
        self.review_index = 0
        for item in self.review_items:
            self.images.append(listing.image_create('end',image=self.marks['check'],align='center'))
            label, path = self.describe(item)
            listing.insert('end','  '+label+'\n','choice')
            listing.insert('end',path+'\n','path')
        listing.configure(state='disabled')
        listing.bind('<Button-1>',self.click_item)
        listing.bind('<Up>',lambda e:self.move_review(-1))
        listing.bind('<Down>',lambda e:self.move_review(1))
        listing.bind('<space>',lambda e:self.toggle_item(self.review_index))
        listing.focus_set()
        self.move_review(0)
        self.update_review()

    def describe(self,item):
        if isinstance(item,processes.App):
            detail = item.exe
            if item.helpers:
                detail += '   ·   Helpers   ' + ', '.join(
                    (f'{Path(h.exe).name} ' if h.exe!=item.exe else '')+f'PID {h.pid}'
                    for h in item.helpers)
            return f'Close {item.label}   ·   PID {item.pid}',detail
        stamp = time.strftime('%d %b %Y',time.localtime(item.modified/1e9))
        return (f'Delete   ·   {self.rules[item.kind].name}   ·   {size_text(item.size)}'
                f'   ·   Modified {stamp}',str(item.path))

    def click_item(self,event):
        if self.page=='review':
            line = int(self.listing.index(f'@{event.x},{event.y}').split('.')[0])
            index = (line-1)//2
            if index<len(self.review_items):
                self.listing.focus_set()
                self.toggle_item(index)
            return 'break'

    def move_review(self,step):
        if self.page=='review':
            self.review_index = min(len(self.review_items)-1,max(0,self.review_index+step))
            start = self.review_index*2+1
            self.listing.tag_remove('highlight','1.0','end')
            self.listing.tag_add('highlight',f'{start}.0',f'{start+2}.0')
            self.listing.see(f'{start}.0')
            return 'break'

    def toggle_item(self,index):
        if self.page!='review':
            return
        item = self.review_items[index]
        selected = self.selected_apps if isinstance(item,processes.App) else self.selected_files
        selected.symmetric_difference_update({item})
        mark = self.marks['check' if item in selected else 'empty']
        self.listing.image_configure(self.images[index],image=mark)
        self.review_index = index
        self.move_review(0)
        self.update_review()
        return 'break'

    def update_review(self):
        self.totals()
        notes = []
        if self.selected_files:
            notes.append('Selected files will be permanently deleted.')
        if self.selected_apps:
            if self.force.get():
                notes.append('Save your work first. Force quit can discard unsaved changes and interrupt downloads.')
            else:
                notes.append('Normal close only. Apps may hide in the tray or keep running.')
            self.force_check.pack(side='left')
        else:
            self.force_check.pack_forget()
        self.warning.configure(text='  '.join(notes))

    def run_plan(self):
        if self.page!='review' or not (self.selected_apps or self.selected_files):
            return
        self.page = 'running'
        self.heading.configure(text='Optimizing this PC…')
        self.instruction.configure(text='Rechecking the identity of each selected item before applying changes.')
        self.back_button.update_label('Back',False)
        self.run_button.update_label('Working…',False)
        self.force_check.configure(state='disabled')
        self.listing.configure(cursor='arrow')
        self.listing.tag_remove('highlight','1.0','end')
        files = tuple(f for f in self.review_items if f in self.selected_files)
        apps = tuple(a for a in self.review_items if a in self.selected_apps)
        self.app.log('Optimizer',f'Cleanup started for {len(files)} files and {len(apps)} apps.')
        force = bool(apps and self.force.get())
        if apps:
            self.app.log('Optimizer','Force close permitted.' if force else 'Requesting normal app exits.')
        self.start(apply_plan, files, apps, force)

    def results(self, outcomes):
        self.page = 'results'
        self.heading.configure(text='Optimizer results')
        removed = [f for f,error in outcomes.items() if not error and isinstance(f,cleanup.File)]
        apps = sum(1 for a,error in outcomes.items() if not error and isinstance(a,processes.App))
        skipped = len(outcomes)-apps-len(removed)
        for detail in outcome_details(outcomes):
            self.app.log('Optimizer',detail)
        amount = size_text(sum(f.size for f in removed))
        self.app.log('Optimizer',f'{len(removed)} files deleted ({amount}), {apps} apps closed, {skipped} incomplete.')
        self.review_total.configure(text=f'{count(len(removed),"file")} deleted ({amount})   ·   '
                                    f'{count(apps,"app")} closed   ·   {skipped} incomplete')
        self.instruction.configure(text='Incomplete items appear first. Check the reason beside each one.' if skipped else
                                   'All selected changes completed. Pulse verified that the listed processes exited.' if apps else
                                   'All selected changes completed.')
        self.force_check.pack_forget()
        self.warning.pack_forget()
        self.back_button.pack_forget()
        self.run_button.configure(command=self.back)
        self.run_button.update_label('Done')
        listing = self.listing
        listing.configure(state='normal',cursor='xterm')
        listing.delete('1.0','end')
        for item,error in sorted(outcomes.items(), key=lambda pair:not pair[1]):
            label,path = self.describe(item)
            if error:
                text = (f'{item.label}   ·   PID {item.pid}   ·   ' if isinstance(item,processes.App)
                        else 'Skipped   ·   ')+error
            elif isinstance(item,processes.App):
                text = f'Closed {item.label}   ·   PID {item.pid}'
            else:
                text = 'Deleted   ·   '+size_text(item.size)
            listing.insert('end',text+'\n',('choice','skip' if error else 'ok'))
            listing.insert('end',path+'\n','path')
        listing.configure(state='disabled')
        listing.yview_moveto(0)
        self.run_button.focus_set()

    def back(self):
        if self.page not in ('review','results'):
            return
        done = self.page=='results'
        self.sheet.destroy()
        self.page = 'live'
        self.live.pack(fill='both',expand=True,padx=self.q(20),pady=self.q(15))
        if done:
            self.selected_apps.clear()
            self.apps.clear()
            self.frozen = False
            self.freeze_button.update_label('Freeze list')
            self.set_rows([])
            self.scan()
        self.refresh_apps()
        self.table.paint()
        self.refresh_files()
        self.totals()
        self.fit()
        self.pause.clear()
        self.focus_set()
