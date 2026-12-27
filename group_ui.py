"""Dialog controls for Pulse's private peer group."""
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox

from dashboard import BG, PANEL, LINE, INK, SUB, MINT, GOLD
import mesh


class GroupDialog:
    def __init__(self,app,page,peer=None):
        self.app,self.group,self.page,self.peer = app,app.mesh,page,peer
        self.family = 'Segoe UI' if os.name=='nt' else 'DejaVu Sans'
        self.width = round(435*app.scale)
        self.win = w = app.popup = tk.Toplevel(app.root)
        w.withdraw()
        w.transient(app.root)
        w.title('Pulse  •  Command Center')
        w.resizable(False,False)
        w.configure(bg=PANEL,padx=24,pady=18)
        w.protocol('WM_DELETE_WINDOW',self.close)
        w.bind('<Escape>',lambda e:self.close())
        w.bind('<Destroy>',self.destroyed)
        self.busy = False
        self.has_code = False
        self.timer = None
        self.show(page)

    def label(self,text,size=10,color=SUB,bold=False):
        label = tk.Label(self.win,text=text,wraplength=self.width,justify='left',bg=PANEL,fg=color,
                         font=(self.family,size,'bold' if bold else 'normal'))
        label.pack(anchor='w',pady=4)
        return label

    def field(self,default='',readonly=False):
        var = tk.StringVar(self.win,value=default)
        entry = tk.Entry(self.win,textvariable=var,bg=BG,fg=INK,insertbackground=INK,
                         font=('Consolas' if os.name=='nt' else 'DejaVu Sans Mono',10) if readonly else (self.family,11),highlightbackground=LINE,
                         highlightcolor=MINT,highlightthickness=1,relief='flat',width=43,
                         readonlybackground=BG,selectbackground='#31546c')
        if readonly:
            entry.config(state='readonly',width=50)
        entry.pack(fill='x',ipady=7,pady=(0,8))
        return var

    def row(self):
        row = tk.Frame(self.win,bg=PANEL)
        row.pack(fill='x',pady=(8,2))
        return row

    def button(self,frame,title,handler,primary=False):
        button = tk.Button(frame,text=title,command=handler,font=(self.family,10,'bold'),
                           bg=MINT if primary else LINE,fg=BG if primary else INK,
                           activebackground=INK,activeforeground=BG,relief='flat',bd=0,
                           padx=14,pady=7,cursor='hand2')
        button.pack(side='left',padx=(0,8))
        return button

    def address(self):
        self.label('This PC’s LAN or VPN address')
        choices = {ip+'   ·   '+name[:25]:ip for ip,name in mesh.interfaces()}
        selected = (self.group.state or {}).get('host')
        self.addresses = choices
        initial = next((k for k,v in choices.items() if v==selected),next(iter(choices),'No private IPv4 address found'))
        self.selected = tk.StringVar(self.win,value=initial)
        menu = tk.OptionMenu(self.win,self.selected,*(list(choices) or [initial]))
        menu.config(bg=LINE,fg=INK,activebackground=LINE,activeforeground=INK,highlightthickness=0,
                    relief='flat',anchor='w',font=(self.family,10),pady=6)
        menu['menu'].config(bg=PANEL,fg=INK,activebackground=MINT,activeforeground=BG)
        menu.pack(fill='x',pady=(0,8))

    def show(self,page):
        for child in self.win.winfo_children():
            child.destroy()
        self.page=page
        group = self.group
        if page in ('create','join'):
            join = page=='join'
            self.label('Join group' if join else 'Create group',16,INK,True)
            self.label('Everyone in this group can see each other’s hardware, drive labels and live metrics. Use a trusted private network.')
            self.label('Machine name')
            self.name = self.field(self.app.local_name())
            self.address()
            if join:
                self.label('Invitation · address and code')
                self.invite_text = self.field()
                self.label('Paste the full invitation from any member, including its IP address.')
            else:
                self.label('After creating the group, invite your other PCs one at a time. No central server needs to stay online.')
            self.label('Allow Pulse on the trusted network if your firewall asks. Pulse uses TCP port 47821.',9,SUB)
            self.error = self.label('',10,GOLD)
            row = self.row()
            self.go = self.button(row,'Join group' if join else 'Create & invite',self.begin,True)
            self.button(row,'Cancel',self.close)
        elif page=='invite':
            self.label('Invite a machine',16,INK,True)
            self.label('On the other PC, open Command Center → Join group. Paste the full invitation below.')
            self.label('One-time invitation',10,MINT,True)
            try:
                code = group.invite()
            except ValueError as exc:
                self.label(str(exc),10,GOLD)
                self.button(self.row(),'Close',self.close)
            else:
                self.has_code = True
                self.code = code
                self.invite_field = self.field(code,True)
                self.hint = self.label('')
                self.label('Keep this private. The joining PC will exchange metrics directly with every member. Closing this window cancels the code.')
                self.label('If the connection fails, check the LAN or VPN selection and private firewall access on TCP 47821.',9)
                row = self.row()
                self.copy_button = self.button(row,'Copy invitation',self.copy,True)
                self.button(row,'Close',self.close)
                self.countdown()
        elif page=='group':
            state = group.state
            self.label('Manage group',16,INK,True)
            self.label('Every member can invite another PC. Only this PC’s settings change here.')
            self.label('Machine name')
            self.name = self.field(state['name'])
            if group.active:
                self.label(f"Sharing on {state['host']}   ·   TCP {mesh.PORT}",10,MINT,True)
                self.label('Pause sharing to change network addresses or temporarily stop sending and receiving readings.')
            else:
                self.address()
                if group.error:
                    self.label('Could not listen on the saved address. Pick an available adapter and check that only one copy of Pulse is open.',10,GOLD)
            if os.name != 'nt':
                self.docker = tk.BooleanVar(self.win, state.get('share_docker') is True)
                tk.Checkbutton(self.win, text='Share Docker containers with this group',
                               variable=self.docker, command=self.toggle_docker,
                               bg=PANEL, fg=INK, selectcolor=BG, activebackground=PANEL,
                               activeforeground=MINT).pack(anchor='w', pady=(8,0))
                self.label('All members can see container names, short IDs, images, status and usage while Pulse runs, even in the tray.',9)
            self.error = self.label('',10,GOLD)
            row = self.row()
            self.button(row,'Save name',self.rename,True)
            self.button(row,'Pause sharing' if group.active else 'Resume sharing',self.toggle)
            row = self.row()
            self.button(row,'Leave group',self.leave)
            self.button(row,'Done',self.close)
        elif page=='guide':
            self.label('Reading the overview',16,INK,True)
            self.label('Select a machine to view all its sensors. Choose Command Center to return to the overview.')
            self.label('CPU and GPU show utilization and temperature. For multiple GPUs, the busiest GPU is shown. Memory shows used percentage and GiB.')
            self.label('Storage shows the fullest volume and the hottest drive. They can be different devices. Select the machine to see each drive and its activity.')
            self.label('Offline means no direct update for 12 seconds. Offline details are the last readings received during this session. Paused readings are frozen.')
            self.button(self.row(),'Done',self.close,True)
        else:
            p = self.peer
            self.label(p['name'],16,INK,True)
            self.label(p['status']+'   ·   '+p['os']+'   ·   '+p['host'])
            self.label('This machine shares only its own sensor data. Missing temperatures must be enabled on that machine. The Command Center cannot change its settings.')
            if not p.get('data'):
                self.label('No sample received this session. Check that Pulse is open on both machines, sharing is active and TCP 47821 is reachable.')
            if p['status']=='Offline':
                self.label('Forgetting clears this offline entry here. It does not revoke a group key. A returning member can reconnect.')
                self.button(self.row(),'Forget offline machine',self.forget)
            self.button(self.row(),'Done',self.close,True)
        self.position()

    def position(self):
        w,r = self.win,self.app.root
        w.update_idletasks()
        x = r.winfo_rootx()+(r.winfo_width()-w.winfo_reqwidth())//2
        y = r.winfo_rooty()+(r.winfo_height()-w.winfo_reqheight())//2
        w.geometry(f'+{max(0,x)}+{max(0,y)}')
        w.deiconify()
        w.grab_set()
        w.focus_set()

    def countdown(self):
        self.timer = None
        invitation = self.group.invitation
        if not invitation:
            self.has_code = False
            self.show('group')
            self.label('Machine joined. Its readings will appear shortly.',10,MINT,True)
            self.position()
            self.app.draw()
            return
        remaining = max(0,int(invitation[0]-time.monotonic()))
        if remaining:
            self.hint.config(text=f'Expires in {remaining//60}:{remaining%60:02d}')
            self.timer = self.win.after(500,self.countdown)
        else:
            self.hint.config(text='Expired. Close and invite again.',fg=GOLD)
            self.copy_button.config(state='disabled')

    def copy(self):
        self.win.clipboard_clear()
        self.win.clipboard_append(self.code)
        self.copy_button.config(text='Copied')

    def begin(self):
        if self.busy:
            return
        ip = self.addresses.get(self.selected.get())
        if not ip:
            self.error.config(text='Connect to a private network or VPN first.')
            return
        self.busy = True
        self.go.config(state='disabled')
        self.error.config(text='Connecting…',fg=MINT)
        result = queue.Queue()
        invite = self.invite_text.get() if self.page=='join' else None
        name = self.name.get()
        group = self.group
        def connect():
            try:
                group.connect(name,ip,invite)
                result.put(None)
            except (EOFError,mesh.InvalidToken):
                result.put('Invitation invalid or expired. Request a fresh invitation.')
            except (OSError,TimeoutError):
                result.put('Connection failed. Check addresses, TCP 47821 and firewall access. Close any duplicate Pulse window.')
            except Exception as exc:
                result.put(str(exc) or 'Could not connect.')
        threading.Thread(target=connect,daemon=True).start()
        self.connection_result(result,invite)

    def connection_result(self,result,invite):
        # A recursive closure can keep the Tcl variables alive until collection
        # on a network worker. Keep ownership and disposal on the UI thread.
        self.timer = None
        if result.empty():
            self.timer = self.win.after(100,self.connection_result,result,invite)
            return
        self.busy = False
        error = result.get()
        self.app.log('Command Center','Connection failed.' if error else
                     'Group created.' if invite is None else 'Group joined.')
        self.go.config(state='normal')
        if error:
            self.error.config(text=error,fg=GOLD)
            self.position()
        elif invite is None:
            self.show('invite')
        else:
            self.close()
        self.app.draw()

    def toggle_docker(self):
        try:
            self.group.share_docker(self.docker.get())
            self.error.config(text='')
        except (OSError, ValueError) as exc:
            self.docker.set(self.group.state.get('share_docker') is True)
            self.error.config(text=str(exc))
            self.position()

    def toggle(self):
        try:
            if self.group.active:
                self.group.disable()
            else:
                ip = self.addresses.get(self.selected.get())
                if not ip:
                    raise ValueError('Connect to a private network or VPN first.')
                self.group.enable(ip)
            self.show('group')
            self.app.draw()
        except (ValueError,OSError) as exc:
            self.error.config(text=str(exc))
            self.position()

    def rename(self):
        try:
            self.group.rename(self.name.get())
            self.app.log('Command Center','Local machine name changed.')
            self.close()
        except (ValueError,OSError) as exc:
            self.error.config(text=str(exc))

    def forget(self):
        try:
            self.group.forget(self.peer['id'])
            self.app.log('Command Center','Forgot a peer.')
            self.app.action('back')
            self.close()
        except (ValueError,OSError) as exc:
            messagebox.showerror('Could not forget machine',str(exc),parent=self.win)

    def leave(self):
        if messagebox.askyesno('Leave group','Stop sharing and delete the group key on this PC? You will need a new invitation to rejoin.',parent=self.win):
            try:
                self.group.leave()
                self.app.log('Command Center','Left the group.')
                self.close()
            except OSError as exc:
                self.error.config(text=str(exc))

    def close(self):
        if self.busy:
            return
        if self.has_code:
            self.group.cancel_invite()
        self.win.destroy()
        self.app.draw()

    def destroyed(self,event):
        if event.widget==self.win and self.timer:
            self.win.after_cancel(self.timer)
            self.timer = None
