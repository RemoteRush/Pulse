"""Read-only local Docker monitoring for Pulse on Linux."""
import os
import re
from pathlib import Path
import queue
import shutil
import subprocess
import threading
import time
import tkinter as tk
from tkinter import ttk
from dataclasses import dataclass

from dashboard import BG, PANEL, LINE, INK, SUB, MINT, GOLD
from optimizer_view import Button, style_scrollbars

LIST = ('ps', '--all', '--no-trunc', '--format', '{{.ID}}|{{.Names}}|{{.State}}|{{.Status}}|{{.Image}}')
SIZES = ('ps', '--all', '--size', '--no-trunc', '--format', '{{.ID}}|{{.Size}}')
STATS = ('stats', '--no-stream', '--no-trunc', '--format',
         '{{.ID}}|{{.CPUPerc}}|{{.MemUsage}}|{{.NetIO}}|{{.BlockIO}}')


@dataclass
class Container:
    id: str
    name: str
    state: str
    status: str
    image: str
    usage: tuple = ('—', '—', '—', '—')
    space: str = '—'


def byte_count(text):
    match = re.fullmatch(r'([0-9]+(?:\.[0-9]+)?)\s*([kmgtpe]?)(i?)b', text.strip(), re.I)
    if match:
        number, prefix, binary = match.groups()
        power = 'kmgtpe'.index(prefix.lower()) + 1 if prefix else 0
        return float(number) * (1024 if binary else 1000) ** power


def metric(row, column):
    cpu, ram, network, disk = row.usage
    if column == 'CPU':
        if re.fullmatch(r'[0-9]+(?:\.[0-9]+)?%', cpu):
            return float(cpu[:-1])
    elif column == 'RAM used':
        return byte_count(ram.partition('/')[0])
    elif column == 'Disk space':
        return byte_count(row.space)
    else:
        pair = (disk if column == 'Disk I/O' else network).split('/')
        values = [byte_count(part) for part in pair]
        if len(values) == 2 and None not in values:
            return sum(values)


def ordered(rows, column, descending):
    rows = sorted(rows, key=lambda row: row.name.casefold())
    if column in ('Container', 'Status', 'Image'):
        attr = 'name' if column == 'Container' else column.lower()
        return sorted(rows, key=lambda row: getattr(row, attr).casefold(), reverse=descending)

    def key(row):
        value = metric(row, column)
        return (value is None, -value if descending and value is not None else value)
    return sorted(rows, key=key)


class DiskSizes:
    """Docker walks writable layers to measure size. Avoid doing that every poll."""
    def __init__(self):
        self.next_check = 0
        self.sizes = {}

    def apply(self, rows, query):
        if rows and time.monotonic() >= self.next_check:
            try:
                lines = query(SIZES).splitlines()
            except InterruptedError:
                raise
            except OSError:
                lines = []
            self.sizes = {}
            for line in lines:
                ident, _, text = line.partition('|')
                size = text.partition(' (')[0].strip()
                if byte_count(size) is not None:
                    self.sizes[ident] = size
            self.next_check = time.monotonic() + 60
        for row in rows:
            row.space = self.sizes.get(row.id, '—')


def snapshot(query):
    rows = {}
    for line in query(LIST).splitlines():
        fields = line.split('|')
        if len(fields) != 5 or not all(field.strip() for field in fields):
            raise ValueError('Unexpected Docker container listing.')
        rows[fields[0]] = Container(*fields)
    running = {key for key, row in rows.items() if row.state == 'running'}
    if running:
        try:
            stats = query(STATS)
        except OSError:
            stats = ''
        # Names can be reused between the list and stats calls.
        for line in stats.splitlines():
            fields = line.split('|')
            if len(fields) == 5 and fields[0] in running and all(field.strip() for field in fields):
                rows[fields[0]].usage = tuple(fields[1:])
                running.remove(fields[0])
    return sorted(rows.values(), key=lambda row: row.name.casefold()), bool(running)


def local_host():
    host = os.environ.get('DOCKER_HOST', '')
    if host.startswith('unix:///'):
        return host
    runtime = os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}'
    rootless = Path(runtime) / 'docker.sock'
    if rootless.is_absolute() and rootless.is_socket():
        return 'unix://' + str(rootless)
    return 'unix:///var/run/docker.sock'


def query_cli(exe, host, args, cancel):
    env = os.environ.copy()
    env.pop('DOCKER_CONTEXT', None)
    env.pop('DOCKER_HOST', None)
    if cancel.is_set():
        raise InterruptedError
    with subprocess.Popen([exe, '--host', host, *args], cwd='/', env=env,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, encoding='utf-8', errors='replace') as proc:
        deadline = time.monotonic() + 10
        while True:
            if cancel.is_set() or time.monotonic() >= deadline:
                proc.kill()
                proc.communicate()
                raise TimeoutError
            try:
                output, _ = proc.communicate(timeout=.15)
                break
            except subprocess.TimeoutExpired:
                continue
        if proc.returncode:
            raise OSError('Local Docker engine unavailable.')
        return output


def collect(cancel, results, sizes):
    # Only plain Python values cross the thread boundary. Tk stays on the main thread.
    try:
        exe = shutil.which('docker', path='/usr/bin:/usr/local/bin:/snap/bin:/bin')
        if not exe:
            raise FileNotFoundError
        host = local_host()
        def query(args):
            return query_cli(exe, host, args, cancel)
        rows, partial = snapshot(query)
        sizes.apply(rows, query)
        note = 'Some metrics unavailable. Retrying in 5 s.' if partial else 'Local engine   ·   Refreshes every 5 s'
        result = rows, time.strftime('Updated %H:%M:%S') + '   ·   ' + note, partial
    except FileNotFoundError:
        result = None, 'Docker CLI not found. Install Docker on this PC to monitor containers.', False
    except (OSError, ValueError):
        result = None, 'Check that Docker is running and your account can run docker ps. Retrying in 5 s.', False
    results.put(result)


class DockerFeed:
    """One collector serves the local window and opt-in background sharing."""
    def __init__(self):
        self.cancel = None
        self.results = queue.SimpleQueue()
        self.next_check = 0
        self.sharing = False
        self.sizes = DiskSizes()

    def stop(self):
        if self.cancel:
            self.cancel.set()
        self.next_check = 0

    def tick(self, app, refresh=False):
        view = app.docker_window
        sharing = app.mesh.docker_enabled
        if app.paused or not (view or sharing):
            self.stop()
            self.sharing = False
            return
        if self.cancel:
            try:
                rows, note, partial = self.results.get_nowait()
            except queue.Empty:
                return
            cancelled = self.cancel.is_set()
            self.cancel = None
            if not cancelled:
                if view:
                    view.display(rows, note)
                if sharing:
                    app.mesh.publish_docker(rows, partial)
                self.next_check = time.monotonic() + 5
        if refresh or (sharing and not self.sharing) or time.monotonic() >= self.next_check:
            self.cancel = threading.Event()
            if view:
                view.busy(True)
            threading.Thread(target=collect, args=(self.cancel, self.results, self.sizes), daemon=True).start()
        self.sharing = sharing


class DockerWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root, bg=BG)
        self.app = app
        self.job = self.cancel = None
        self.rows = None
        self.results = queue.SimpleQueue()
        self.title('Pulse  •  Docker containers')
        self.transient(app.root)
        self.bind('<Escape>', lambda event: self.destroy())
        scale = app.scale
        width = min(round(1280*scale), self.winfo_screenwidth()-40)
        height = min(round(500*scale), self.winfo_screenheight()-100)
        self.geometry(f'{width}x{height}')
        self.minsize(650, 300)
        header = tk.Frame(self, bg=BG, padx=18, pady=12)
        header.pack(fill='x')
        tk.Label(header, text='Docker containers', bg=BG, fg=INK,
                 font=('TkDefaultFont', 16, 'bold')).pack(side='left')
        self.search = tk.StringVar(self)
        tk.Entry(header, textvariable=self.search, bg=PANEL, fg=INK, insertbackground=INK,
                 relief='flat', width=22).pack(side='right', ipady=5)
        tk.Label(header, text='Filter name or image', bg=BG, fg=SUB).pack(side='right', padx=8)
        self.summary = tk.Label(self, text='Local engine', bg=BG, fg=MINT, anchor='w')
        self.summary.pack(fill='x', padx=18, pady=(0, 10))
        tk.Label(self, text='Click a heading to sort   ·   RAM used / limit   ·   Disk space excludes volumes and images   ·   Disk I/O read / write',
                 bg=BG, fg=SUB, anchor='w').pack(fill='x', padx=18, pady=(0, 10))
        footer = tk.Frame(self, bg=BG, padx=18, pady=12)
        footer.pack(side='bottom', fill='x')
        Button(footer, 'Done', self.destroy, scale, width=84).pack(side='right')
        self.refresh = Button(footer, 'Refresh', self.poll, scale, True, 95)
        self.refresh.pack(side='right', padx=8)
        self.note = tk.Label(footer, text='Reading local containers…', bg=BG, fg=SUB,
                             anchor='w', justify='left')
        self.note.pack(fill='both', expand=True)
        self.note.bind('<Configure>', lambda event: self.note.configure(wraplength=max(1, event.width)))
        body = tk.Frame(self, bg=BG)
        body.pack(fill='both', expand=True, padx=18)
        style_scrollbars(self, scale)
        style = ttk.Style(self)
        style.configure('Docker.Treeview', background=PANEL, fieldbackground=PANEL,
                        foreground=INK, borderwidth=0, rowheight=round(34*scale))
        style.map('Docker.Treeview', background=[('selected', '#203a43')])
        style.configure('Docker.Treeview.Heading', background=LINE, foreground=SUB, padding=6)
        self.column, self.descending = 'Container', False
        columns = ('Container', 'Status', 'CPU', 'RAM used', 'Disk space', 'Disk I/O', 'Network ↓ / ↑', 'Image')
        self.table = ttk.Treeview(body, columns=columns, show='headings', style='Docker.Treeview')
        for title, size in zip(columns, (162, 198, 88, 170, 125, 154, 154, 152)):
            align = 'w' if title in ('Container', 'Status', 'Image') else 'e'
            self.table.heading(title, text=title, anchor=align, command=lambda col=title: self.sort_by(col))
            self.table.column(title, width=round(size*scale), minwidth=round(size*scale), anchor=align)
        self.mark_heading()
        self.table.tag_configure('stripe', background='#192330')
        self.table.tag_configure('unhealthy', foreground='#ff938d')
        self.table.tag_configure('inactive', foreground=GOLD)
        vertical = ttk.Scrollbar(body, style='Pulse.Vertical.TScrollbar', command=self.table.yview)
        horizontal = ttk.Scrollbar(body, orient='horizontal', command=self.table.xview)
        self.table.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        self.table.grid(row=0, column=0, sticky='nsew')
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        self.search.trace_add('write', self.render)
        self.paused = app.paused
        if app.paused:
            self.set_paused(True)

    def mark_heading(self):
        for title in self.table['columns']:
            arrow = (' ▼' if self.descending else ' ▲') if title == self.column else ''
            self.table.heading(title, text=title + arrow)

    def sort_by(self, column):
        self.descending = not self.descending if column == self.column else column not in ('Container', 'Status', 'Image')
        self.column = column
        self.mark_heading()
        self.render()
        self.table.yview_moveto(0)

    def render(self, *_):
        term = self.search.get().strip().casefold()
        visible = [row for row in self.rows or () if term in row.name.casefold() or term in row.image.casefold()]
        visible = ordered(visible, self.column, self.descending)
        ids = {row.id for row in visible}
        for old in self.table.get_children():
            if old not in ids:
                self.table.delete(old)
        for index, row in enumerate(visible):
            tag = 'unhealthy' if '(unhealthy)' in row.status else 'active' if row.state == 'running' else 'inactive'
            cpu, ram, network, disk = row.usage
            values = (row.name, row.status, cpu, ram, row.space, disk, network, row.image)
            tags = (tag, 'stripe') if index % 2 else (tag,)
            if self.table.exists(row.id):
                self.table.item(row.id, values=values, tags=tags)
                self.table.move(row.id, '', index)
            else:
                self.table.insert('', index, iid=row.id, values=values, tags=tags)
        if self.rows is None:
            label = 'Docker unavailable'
        elif not self.rows:
            label = 'No containers found'
        else:
            running = sum(row.state == 'running' for row in self.rows)
            label = f'{running} running   ·   {len(self.rows)} total'
            unhealthy = sum('(unhealthy)' in row.status for row in self.rows)
            if unhealthy:
                label += f'   ·   {unhealthy} unhealthy'
            if term:
                label += f'   ·   {len(visible)} shown'
        self.summary.configure(text=label)

    def busy(self, value):
        self.refresh.configure(state='disabled' if value else 'normal')
        self.refresh.paint()

    def set_paused(self, paused):
        self.paused = paused
        if paused:
            self.note.configure(text='Monitoring paused. Resume from the dashboard.')
            self.busy(True)
        else:
            self.poll()

    def poll(self):
        self.app.docker_feed.tick(self.app, refresh=True)

    def display(self, rows, note):
        self.rows = rows
        self.render()
        self.note.configure(text=note)
        self.busy(False)

    def destroy(self):
        self.app.docker_window = None
        if not self.app.mesh.docker_enabled:
            self.app.docker_feed.stop()
        self.search = None
        super().destroy()
