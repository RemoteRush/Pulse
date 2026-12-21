"""Small, DPI-aware views for Pulse's local optimizer."""
import tkinter as tk
from tkinter import ttk
from PIL import Image, ImageDraw, ImageTk

from dashboard import (Dashboard, BG, PANEL, LINE, INK, SUB, DIM, MINT, GOLD, BLUE,
                       PURPLE, blend)

STRIPE = '#19212d'
FOCUS = '#223745'


def style_scrollbars(parent,scale):
    style = ttk.Style(parent)
    if 'clam' in style.theme_names() and style.theme_use()!='clam':
        style.theme_use('clam')
    style.configure('Pulse.Vertical.TScrollbar',background='#364454',troughcolor=PANEL,
                    bordercolor=PANEL,lightcolor=PANEL,darkcolor=PANEL,
                    arrowcolor=SUB,arrowsize=round(13*scale),gripcount=0)
    style.map('Pulse.Vertical.TScrollbar',background=[('active','#506279')])


def size_text(value):
    if value is None:
        return '—'
    for unit in ('B', 'KiB', 'MiB', 'GiB', 'TiB'):
        if value < 1024 or unit == 'TiB':
            return f'{value:.0f} {unit}' if value >= 100 or unit == 'B' else f'{value:.1f} {unit}'
        value /= 1024


def percent(value):
    if value is None:
        return '—'
    return '<0.1%' if 0 < value < .05 else f'{value:.1f}%'


def count(n, word):
    return f'{n:,} {word}' + ('' if n == 1 else 's')


class Surface(Dashboard):
    def __init__(self, width, height, scale, bg=PANEL):
        super().__init__(width / scale, scale, {}, {})
        self.h = height / scale
        self.im = Image.new('RGB', (width, height), bg)
        self.d = ImageDraw.Draw(self.im)


class Button(tk.Button):
    """Rounded button with native focus and keyboard handling."""
    def __init__(self, parent, title, command, scale, primary=False, width=108, height=35):
        self.scale, self.primary = scale, primary
        self.width, self.height = width, height
        self.hovering = False
        bg = parent.cget('bg')
        super().__init__(parent, text=title, command=command, bd=0, highlightthickness=1,
                         highlightcolor=MINT, highlightbackground=bg, bg=bg,
                         activebackground=bg, relief='flat', padx=0, pady=0, takefocus=True)
        self.bind('<Enter>', lambda e:self.highlight(True))
        self.bind('<Leave>', lambda e:self.highlight(False))
        self.bind('<Return>', lambda e:self.invoke())
        self.update_label(title)

    def highlight(self, active):
        self.hovering = active
        self.paint()

    def update_label(self, title, enabled=True):
        self.configure(text=title, state='normal' if enabled else 'disabled',
                       cursor='hand2' if enabled else '')
        self.paint()

    def paint(self):
        s = self.scale
        view = Surface(round(self.width*s), round(self.height*s), s, self.cget('bg'))
        enabled = self.cget('state') == 'normal'
        bg, fg = ('#314258' if self.hovering else LINE), INK
        if self.primary:
            bg, fg = ('#84f0cf' if self.hovering else MINT), BG
        if not enabled:
            bg, fg = '#222b37', DIM
        view.rect(0, 0, view.w-1, view.h-1, bg, 9)
        view.text(view.w/2, view.h/2-1, self.cget('text'), 14 if self.primary else 13, fg, 1, 'mm')
        self.image = ImageTk.PhotoImage(view.im, master=self)
        self.configure(image=self.image)
        # Classic Tk stipples disabled images. Present the muted label intact
        # while leaving the underlying control disabled for mouse and keyboard.
        for label in self.winfo_children():
            label.destroy()
        if not enabled:
            tk.Label(self,image=self.image,bd=0,bg=self.cget('bg')).place(
                relx=.5,rely=.5,anchor='center')


def leaders(view, rows):
    """The highest single process reading for each resource, not system totals."""
    gap = 12
    width = (view.w-3*gap)/4
    for i, (title, field, color, glyph) in enumerate((
            ('Top CPU', 'cpu', MINT, 'cpu'), ('Top GPU', 'gpu', BLUE, 'gpu'),
            ('Top memory', 'ram', PURPLE, 'ram'), ('Top I/O', 'io', GOLD, 'disk'))):
        def metric(row):
            if field == 'io':
                return row.read + row.write if row.read is not None and row.write is not None else None
            return getattr(row, field)
        leader = max((r for r in rows if metric(r) is not None), key=metric, default=None)
        value = metric(leader) if leader else None
        label = percent(value) if i<2 else size_text(value)
        if field == 'io' and leader:
            label += '/s'
        x = i*(width+gap)
        view.rect(x, 0, x+width-1, view.h-1, PANEL, 12, LINE)
        view.ico(x+24, 22, glyph, 18, color)
        view.text(x+40, 21, title, 13, SUB, 1)
        view.text(x+width-16, 22, label, 16, color, 1, 'rm')
        name = leader.name if leader and value else ('Idle' if leader else '—')
        view.text(x+16, 51, name, 17, INK, 1, limit=width-31)


class ScrollView(tk.Canvas):
    """Draw only rows in the viewport, even on PCs with thousands of processes."""
    def __init__(self, parent, scale, step, header=0):
        self.scale, self.step, self.header = scale, step, header
        self.offset, self.hover, self.pressed = 0, None, None
        self.entries = []
        self.bar = ttk.Scrollbar(parent, orient='vertical', style='Pulse.Vertical.TScrollbar',
                                 command=self.scroll)
        super().__init__(parent, bg=PANEL, bd=0, highlightthickness=0, width=1, height=1,
                         takefocus=True)
        self.pack(side='left', fill='both', expand=True)
        self.item = self.create_image(0, 0, anchor='nw')
        self.bind('<Configure>', lambda e:self.paint())
        self.bind('<Motion>', self.motion)
        self.bind('<Leave>', lambda e:self.set_hover(None))
        self.bind('<Button-1>', self.press)
        self.bind('<ButtonRelease-1>', self.release)
        self.bind('<MouseWheel>', lambda e:self.scroll('scroll', -e.delta/120*3, 'units'))
        self.bind('<Button-4>', lambda e:self.scroll('scroll', -3, 'units'))
        self.bind('<Button-5>', lambda e:self.scroll('scroll', 3, 'units'))
        self.bind('<Next>', lambda e:self.scroll('scroll', 1, 'pages'))
        self.bind('<Prior>', lambda e:self.scroll('scroll', -1, 'pages'))
        self.bind('<FocusIn>', lambda e:self.paint())
        self.bind('<FocusOut>', lambda e:self.paint())

    def set_hover(self, target):
        if target != self.hover:
            self.hover = target
            self.configure(cursor='hand2' if target is not None else '')
            self.paint()

    def motion(self, event):
        self.set_hover(self.hit(event))

    def press(self, event):
        self.focus_set()
        self.pressed = self.hit(event)

    def release(self, event):
        target = self.hit(event)
        if target is not None and target == self.pressed:
            self.activate(target)
        self.pressed = None

    def scroll(self, mode, amount, unit=None):
        if mode == 'moveto':
            self.offset = float(amount)*self.total
        else:
            self.offset += float(amount)*(self.visible if unit=='pages' else self.step)
        self.hover = None
        self.paint()

    def paint(self):
        w, h = self.winfo_width(), self.winfo_height()
        if min(w, h) <= 2:
            return
        self.visible = max(1, round(h/self.scale - self.header))
        self.total = max(1, len(self.entries)*self.step)
        self.offset = min(max(0, self.offset), max(0, self.total-self.visible))
        if self.total > self.visible:
            if not self.bar.winfo_manager():
                self.bar.pack(side='right', fill='y')
            self.bar.set(self.offset/self.total, (self.offset+self.visible)/self.total)
        else:
            self.bar.pack_forget()
        view = Surface(w, h, self.scale)
        start = int(self.offset//self.step)
        end = int((self.offset+self.visible)//self.step)+1
        for i, entry in enumerate(self.entries[start:end], start):
            self.draw_row(view, self.header + i*self.step-self.offset, i, entry)
        self.draw_header(view)
        self.picture = ImageTk.PhotoImage(view.im, master=self)
        self.itemconfigure(self.item, image=self.picture)


class ProcessView(ScrollView):
    columns = [('name','Process',INK), ('pid','PID',SUB), ('cpu','CPU',MINT),
               ('gpu','GPU',BLUE), ('ram','RAM',PURPLE), ('read','Read/s',GOLD),
               ('write','Write/s',GOLD)]

    def __init__(self, parent, scale, inspect, toggle):
        self.rows, self.find = [], ''
        self.sort_by, self.descending = 'cpu', True
        self.inspect = inspect
        self.toggle = toggle
        self.owners, self.available, self.selected = {}, {}, set()
        self.boundaries = []
        super().__init__(parent, scale, 34, 34)
        self.bind('<Up>', lambda e:self.scroll('scroll', -1, 'units'))
        self.bind('<Down>', lambda e:self.scroll('scroll', 1, 'units'))
        self.bind('<Left>', lambda e:self.shift_sort(-1))
        self.bind('<Right>', lambda e:self.shift_sort(1))
        self.bind('<Return>', lambda e:self.activate(self.sort_by))

    def shift_sort(self, step):
        keys = [col[0] for col in self.columns]
        self.activate(keys[(keys.index(self.sort_by)+step) % len(keys)])

    def refresh(self, rows, find):
        if find != self.find:
            self.offset = 0
        self.rows, self.find = rows, find
        needle = find.casefold().strip().removesuffix('.exe')
        filtered = [r for r in rows if needle in r.name.casefold() or needle in str(r.pid)]
        key = self.sort_by
        available = [r for r in filtered if getattr(r, key) is not None]
        available.sort(key=lambda r: (-(r.ram or 0), r.pid))
        available.sort(key=lambda r:r.name.casefold() if key=='name' else getattr(r,key),
                       reverse=self.descending)
        self.entries = available + [r for r in filtered if getattr(r,key) is None]
        self.paint()

    def hit(self, event):
        if 0 <= event.y/self.scale < self.header:
            return next((key for key,x,end in self.boundaries if x <= event.x/self.scale < end), None)
        i = int((event.y/self.scale-self.header+self.offset)//self.step)
        if event.y>=0 and 0<=i<len(self.entries):
            return self.owner(self.entries[i])

    def owner(self,row):
        app = self.owners.get(row.pid)
        return app if app in self.available else None

    def motion(self, event):
        super().motion(event)
        y = event.y/self.scale - self.header
        i = int((y+self.offset)//self.step)
        self.inspect(self.entries[i] if y>=0 and 0<=i<len(self.entries) else None)

    def activate(self, key):
        if not isinstance(key,str):
            self.toggle(key)
            return
        self.descending = not self.descending if key==self.sort_by else key not in ('name','pid')
        self.sort_by, self.offset = key, 0
        self.refresh(self.rows, self.find)

    def positions(self, width):
        factor = min(1.1, (width-105)/475)
        x = width - 475*factor
        edges = [0, x]
        for col in (60, 66, 66, 93, 95, 95):
            x += col*factor
            edges.append(x)
        return edges

    def draw_header(self, view):
        edges = self.positions(view.w)
        view.rect(0, 0, view.w, self.header, '#101620')
        self.boundaries = []
        for i, (key, title, color) in enumerate(self.columns):
            x, end = edges[i:i+2]
            self.boundaries.append((key,x,end))
            selected = self.sort_by==key
            if key==self.hover or selected and self.focus_get()==self:
                view.rect(x+1, 1, end-1, self.header-1, LINE, 5)
            if selected:
                title += ' ↓' if self.descending else ' ↑'
            view.text(end-10 if i else 15, 16, title, 13, color if selected else SUB,
                      1, 'rm' if i else 'lm')
        if not self.entries:
            view.text(view.w/2, view.h/2+14, 'No matches' if self.rows else 'Reading processes…',
                      14, SUB, 0, 'mm')

    def draw_row(self, view, y, index, row):
        edges = self.positions(view.w)
        bg = STRIPE if index%2 else PANEL
        app = self.owner(row)
        checked = app in self.selected
        if app:
            bg = FOCUS if app==self.hover else '#172b2b' if checked else bg
        view.rect(0, y, view.w, y+self.step, bg)
        for i, (key, title, color) in enumerate(self.columns):
            val = getattr(row,key)
            x,end = edges[i:i+2]
            if not i:
                if app:
                    view.ico(19,y+17,'check' if checked else 'empty',17,MINT if checked else BLUE)
                start = 33 if app else 15
                view.text(start, y+16, val, 13, INK, 1, limit=end-start-5)
                continue
            if i==1:
                text = str(val)
            elif i in (2,3):
                text = percent(val)
            else:
                text = size_text(val)
            if i>1 and val:
                scale = 10 if i<4 else 2**30 if i==4 else 2**20
                shade = blend(bg, color, .05 + min(1, val/scale)*.14)
                view.rect(x+2, y+3, end-2, y+30, shade, 6)
            view.text(end-10, y+16, text, 13, color if val else DIM, 0, 'rm')


class Choices(ScrollView):
    """Stable checkbox rows, keyed by category or verified app identity."""
    def __init__(self, parent, scale, toggle, empty, step=52):
        self.toggle, self.empty, self.index = toggle, empty, 0
        super().__init__(parent, scale, step)
        self.bind('<Up>', lambda e:self.move(-1))
        self.bind('<Down>', lambda e:self.move(1))
        self.bind('<space>', lambda e:self.keyboard_toggle())
        self.bind('<Return>', lambda e:self.keyboard_toggle())

    def move(self, amount):
        self.index = max(0, min(len(self.entries)-1, self.index+amount))
        self.offset = max(min(self.offset, self.index*self.step), (self.index+1)*self.step-self.visible)
        self.paint()

    def keyboard_toggle(self):
        if self.index < len(self.entries) and self.entries[self.index][-1] is not None:
            self.activate(self.entries[self.index][0])

    def hit(self, event):
        index = int((event.y/self.scale+self.offset)//self.step)
        if 0<=index<len(self.entries) and self.entries[index][-1] is not None:
            return self.entries[index][0]

    def activate(self, key):
        self.index = next(i for i, row in enumerate(self.entries) if row[0]==key)
        self.toggle(key)

    def draw_header(self, view):
        if not self.entries:
            view.text(view.w/2, view.h/2, self.empty, 13, SUB, 0, 'mm')

    def draw_row(self, view, y, index, entry):
        key,title,note,value,state = entry
        focus = self.focus_get()==self and self.index==index
        bg = FOCUS if key==self.hover or focus else '#172b2b' if state else PANEL
        mid = y+self.step/2
        view.rect(6, y+1, view.w-6, y+self.step-1, bg, 8, MINT if focus else None)
        view.ico(24, mid, state or 'empty', 20, MINT if state else DIM if state is not None else LINE)
        view.text(44, mid-10, title, 14, DIM if state is None else INK, 1, limit=view.w-145)
        view.text(44, mid+10, note, 12, DIM if state is None else SUB, 0, limit=view.w-54)
        view.text(view.w-16, mid-10, value, 13, MINT if state else SUB, 1, 'rm')
