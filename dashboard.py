"""Dashboard renderer. Coordinates are logical pixels, scaled for the display."""
from functools import lru_cache
from pathlib import Path
import os
import time
from PIL import Image, ImageDraw, ImageFont, ImageColor

RESAMPLE = getattr(Image, "Resampling", Image)

BG = '#0c1017'
PANEL = '#151b25'
LINE = '#27303d'
INK = '#f1f5fc'
SUB = '#a5b1c4'
DIM = '#8897af'
MINT = '#58e2ba'
BLUE = '#6ab8ff'
PURPLE = '#b499ff'
GOLD = '#ffba70'
COLORS = [MINT, BLUE, PURPLE, GOLD]
TITLES = ['CPU', 'GPU', 'Memory', 'Drives']
ICONS = ['cpu', 'gpu', 'ram', 'disk']
GIB = 1024**3


def blend(a, b, ratio):
    return tuple(round(v * (1-ratio) + w * ratio)
                 for v, w in zip(ImageColor.getrgb(a), ImageColor.getrgb(b)))


@lru_cache(80)
def font(size, weight):
    if os.name == 'nt':
        root = Path(os.environ.get('WINDIR', 'C:/Windows'))/'Fonts'
        files = [root/('segoeui.ttf', 'seguisb.ttf', 'segoeuib.ttf')[weight]]
    else:
        suffix = '-Bold' if weight else '-Regular'
        files = ['Inter'+suffix+'.ttf', 'LiberationSans'+suffix+'.ttf',
                 'DejaVuSans'+('-Bold' if weight else '')+'.ttf']
    for f in files:
        try:
            return ImageFont.truetype(str(f), size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


@lru_cache(160)
def icon(name, size, color):
    s = 4
    out = Image.new('RGBA', (24*s, 24*s))
    d = ImageDraw.Draw(out)

    def path(*xy, width=1.8):
        pts = [(int(x*s), int(y*s)) for x, y in zip(xy[::2], xy[1::2])]
        w = round(width*s)
        d.line(pts, color, w, joint='curve')
        r = w//2
        for x,y in pts:
            d.ellipse((x-r,y-r,x+r,y+r),color)

    def box(a,b,x,y,r=2,fill=None):
        d.rounded_rectangle([z*s for z in (a,b,x,y)], r*s, fill, color, 7)

    if name == 'logo':
        box(0,0,23.75,23.75,7,color)
        color = BG
        path(3,12,7,12,10,5.5,14,18.5,17,12,21,12,width=2)
    elif name == 'cpu':
        box(4,4,20,20,3)
        box(8,8,16,16,1)
        for i in (8,12,16):
            path(i,2,i,4); path(i,20,i,22); path(2,i,4,i); path(20,i,22,i)
    elif name == 'gpu':
        box(1,5,23,18)
        for x in (7,17):
            box(x-3,8,x+3,14,3)
        path(6,20,14,20); path(18,20,19,20)
    elif name == 'ram':
        box(1,5,23,18)
        for x in (5,10,15,20):
            path(x,9,x,13)
        path(4,20,10,20); path(14,20,20,20)
    elif name == 'disk':
        box(2,11,22,20,3)
        path(3,12,6,5,18,5,21,12)
        path(6,15.5,7,15.5); path(11,15.5,12,15.5)
    elif name == 'screen':
        box(2,3,22,17,3)
        path(12,17,12,21)
        path(8,21,16,21)
    elif name == 'mesh':
        box(8,1,16,8,2)
        box(1,16,9,23,2)
        box(15,16,23,23,2)
        path(12,8,12,12,5,12,5,16)
        path(12,12,19,12,19,16)
    elif name == 'temp':
        box(9,2,15,17,3)
        box(7,12,17,22,5)
        path(12,9,12,17,width=2)
    elif name == 'pause':
        for x in (8,16): path(x,5,x,19,width=3)
    elif name == 'play':
        d.polygon([(7*s,4*s),(20*s,12*s),(7*s,20*s)], color)
    elif name == 'settings':
        for x,y in ((8,7),(16,17)):
            path(3,y,x-3,y); path(x+3,y,21,y)
            box(x-3,y-3,x+3,y+3,3)
    elif name == 'optimizer':
        path(14,2,4,14,11,14,10,22,20,10,13,10,14,2)
    elif name == 'overlay':
        box(2,4,22,20,3)
        box(5,7,13,13,1,color)
    elif name == 'search':
        box(3,3,16,16,7)
        path(15,15,21,21)
    elif name in ('check','partial','empty'):
        box(3,3,21,21,5,color if name!='empty' else None)
        color = BG
        if name=='check': path(7,12,11,16,17,9,width=2)
        if name=='partial': path(7,12,17,12,width=2)
    elif name == 'down': path(6,9,12,15,18,9)
    elif name == 'right': path(9,6,15,12,9,18)
    elif name == 'info':
        box(2,2,22,22,10); path(12,11,12,17); path(12,7,12,7.1)
    return out.resize((size,size), RESAMPLE.LANCZOS)


def pct(v):
    return '—' if v is None else f'{v:.0f}%'


def temperature(t,fahrenheit):
    if t is None:
        return '—'
    return f'{t*1.8+32:.0f}°F' if fahrenheit else f'{t:.0f}°C'


def space(n):
    return f'{n/1e12:.2f} TB' if n >= 1e12 else f'{n/1e9:.0f} GB'


def speed(n):
    if n is None:
        return '—'
    return f'{n/1e6:.1f} MB/s' if n >= 1e6 else f'{n/1e3:.0f} KB/s'


class Dashboard:
    alerts = ()
    expanded_alerts = False

    def alert_height(self):
        if not self.alerts:
            return 0
        return 48 + 25*(len(self.alerts) if self.expanded_alerts else 1)

    def draw_alerts(self,y):
        if not self.alerts:
            return
        self.rect(18,y,self.w-18,y+self.alert_height()-10,'#392326',10)
        title = f'Docker alerts ({len(self.alerts)})'
        if len(self.alerts)>1:
            title += '    ‹ Collapse' if self.expanded_alerts else '    › Show all'
            self.target('expand_alerts',22,y,self.w-150,y+30)
        self.text(32,y+17,title,14,'#ff938d',1)
        self.text(self.w-33,y+17,'Dismiss all',13,INK,1,'rm')
        self.target('dismiss_alerts',self.w-145,y,self.w-22,y+30)
        for i,text in enumerate(self.alerts if self.expanded_alerts else self.alerts[:1]):
            self.text(32,y+43+25*i,text,14,INK,limit=self.w-64)

    def __init__(self, width, scale, config, history, hover=None, focus=None):
        self.w, self.s, self.cfg, self.hist = width, scale, config, history
        self.hover, self.focus = hover, focus
        self.targets = []

    def q(self, v):
        return round(v*self.s)

    def rect(self,x,y,x2,y2,fill,r=0,line=None):
        coords = [self.q(i) for i in (x,y,x2,y2)]
        self.d.rounded_rectangle(coords,self.q(r),fill,line,width=max(1,self.q(1)))

    def text(self,x,y,label,size=14,color=INK,weight=0,anchor='lm',limit=None):
        face = font(self.q(size),weight)
        if limit and face.getlength(label)>self.q(limit):
            while label and face.getlength(label+'…')>self.q(limit):
                label = label[:-1]
            label += '…'
        self.d.text((self.q(x),self.q(y)),label,font=face,fill=color,anchor=anchor)
        return face.getlength(label)/self.s

    def ico(self,x,y,key,size,color):
        art = icon(key,self.q(size),color)
        self.im.paste(art,(self.q(x-size/2),self.q(y-size/2)),art)

    def target(self,key,x,y,x2,y2):
        self.targets.append((key,(x,y,x2,y2)))
        if self.focus == key:
            self.rect(x,y,x2,y2,None,10,MINT)

    def temp(self,t):
        return temperature(t,self.cfg['fahrenheit'])

    def graph(self,x,y,w,h,device,color):
        data = self.hist.get(device['id'],[])
        for j in range(3):
            yy = y + j*h/2
            for xx in range(int(x),int(x+w)-2,7):
                self.d.line((self.q(xx),self.q(yy),self.q(xx+3),self.q(yy)),LINE)
        # Draw only real samples. Time always runs left to right.
        s = 3
        a,b = self.q(w)*s,self.q(h)*s
        mask = Image.new('L',(a,b))
        trace = Image.new('RGBA',(a,b))
        md,td = ImageDraw.Draw(mask),ImageDraw.Draw(trace)
        pts = []
        def plot():
            if len(pts)>1:
                md.polygon([(pts[0][0],b),*pts,(pts[-1][0],b)],fill=255)
                td.line(pts,color,max(3,self.q(2)*s),joint='curve')
            pts.clear()
        for i,v in enumerate(reversed(data)):
            if i>60: break
            if v is None:
                plot()
                continue
            pts.append((round((a-1)*(1-i/60)),round((b-1)*(1-v/100))))
        plot()
        gradient = Image.new('RGB',(1,b))
        gradient.putdata([blend(PANEL,color,0.28*(1-i/b)**1.4) for i in range(b)])
        origin = self.q(x),self.q(y)
        size = a//s,b//s
        self.im.paste(gradient.resize(size),origin,mask.resize(size,RESAMPLE.BILINEAR))
        trace = trace.resize(size,RESAMPLE.LANCZOS)
        self.im.paste(trace,origin,trace)
        if data and data[-1] is not None:
            cy = y+h*(1-data[-1]/100)
            self.rect(x+w-5,cy-5,x+w+5,cy+5,blend(PANEL,color,.28),5)
            self.rect(x+w-3,cy-3,x+w+3,cy+3,color,3)

    def header(self,i,y,h,count):
        w = self.w
        key = ICONS[i]
        closed = key in self.cfg['closed']
        self.rect(18,y,w-18,y+h,PANEL,15,LINE)
        if self.hover == key:
            self.rect(20,y+2,w-20,y+46,'#1c2532',13)
        self.ico(48,y+24,key,22,COLORS[i])
        size = self.text(68,y+23,TITLES[i],17,INK,1)
        if count is not None:
            x = 78+size
            self.rect(x,y+14,x+25,y+34,'#252f3f',7)
            self.text(x+12,y+23,str(count),12,SUB,1,'mm')
        if i in (0,1) and not closed:
            self.text(w-80,y+23,'Recent samples' if getattr(self,'remote',None) else f'Last {self.cfg["interval"]} min',12,DIM,0,'rm')
        self.ico(w-46,y+24,'right' if closed else 'down',20,INK if self.hover==key else SUB)
        self.target(key,19,y+1,w-19,y+47)

    def device(self,y,d,color):
        w = self.w
        split = min(w*.49,425)
        name = d['name'].removesuffix(' Processor')
        self.text(40,y+10,name,14,SUB,1,limit=split-55)
        self.text(40,y+45,pct(d['load']),30,INK,1)
        self.text(40,y+71,'Utilization',12,DIM)
        tx = max(148,split*.49)
        self.rect(tx-17,y+32,tx-16,y+74,LINE)
        self.text(tx,y+45,self.temp(d['temp']),27,INK if d['temp'] is not None else DIM,1)
        self.text(tx,y+71,'Temperature',12,DIM)
        if d['temp'] is None:
            self.ico(tx+45,y+45,'info',15,SUB)
            self.target('help'+d['id'],tx-4,y+28,tx+92,y+81)
        self.graph(split,y+8,w-split-46,62,d,color)

    def memory(self,y,ram):
        end = self.w-41
        self.text(40,y+16,pct(ram['load']),29,INK,1)
        x = 138
        self.text(x,y+3,f"{ram['used']/GIB:.1f} of {ram['total']/GIB:.1f} GiB used",14,SUB,1)
        self.text(end,y+3,f"{(ram['total']-ram['used'])/GIB:.1f} GiB available",13,SUB,0,'rm')
        seg = (end-x)/64
        for i in range(64):
            self.rect(x+i*seg,y+23,x+(i+1)*seg-2,y+35,
                      PURPLE if i < round(ram['load']*.64) else '#31394a',2)

    def drive(self,y,d,vol):
        w = self.w
        start = round(.4*w)
        end = round(.67*w)
        if vol:
            label = vol['label']
            if len(label)<=4:
                self.rect(39,y+9,84,y+43,'#312b27',8)
                self.text(62,y+25,label,15,GOLD,1,'mm')
                x = 96
            else:
                x = 40
            self.text(x,y+15,d['name'] if x==96 else label,14,INK,1,limit=start-x-12)
            detail = 'R  '+speed(d['read'])+'    W  '+speed(d['write'])
            self.text(x,y+35,detail,12,DIM,limit=start-x-10)
            self.text(start,y+15,space(vol['used'])+' / '+space(vol['total']),
                      12,SUB,limit=end-start-44)
            self.text(end,y+15,pct(vol['percent']),12,INK,1,'rm')
            self.rect(start,y+32,end,y+37,'#343945',3)
            if vol['percent']>0:
                self.rect(start,y+32,start+(end-start)*vol['percent']/100,y+37,GOLD,3)
        else:
            self.text(40,y+25,d['name'],14,INK,1,limit=start-52)
            self.text(start,y+25,'No mounted volume',12,DIM)
        self.text(w*.79,y+25,pct(d['load']),16,INK,1,'rm')
        self.text(w-41,y+25,self.temp(d['temp']),16,INK if d['temp'] is not None else DIM,1,'rm')
        if d['temp'] is None:
            self.target('help'+d['id'],w-106,y+4,w-34,y+46)

    def bar_button(self,key,x,y,w,title,primary=False):
        active = self.hover==key
        fill = ('#85f3ce' if active else MINT) if primary else ('#222d3b' if active else PANEL)
        self.rect(x,y,x+w,y+36,fill,9,None if primary else LINE)
        self.text(x+w/2,y+17,title,13,BG if primary else INK,1,'mm')
        self.target(key,x,y,x+w,y+36)

    def navigation(self,center,status=None):
        w = self.w
        self.ico(39,38,'logo',37,MINT)
        start = 73 if w<788 and not center else 156
        if start == 156:
            self.text(68,36,'Pulse',26,INK,2)
        self.rect(start,18,start+253,58,PANEL,11,LINE)
        for key,x,width,title,on in [('local',start+4,86,'This PC',not center),
                ('center',start+92,157,'Command Center',center)]:
            if on or self.hover==key:
                self.rect(x,22,x+width,54,'#273747' if on else '#1f2937',8)
            if key=='center' and self.alerts:
                self.text(x+width/2,37,f'{title} ({len(self.alerts)})',13,GOLD,1,'mm',limit=width-5)
            else:
                self.text(x+width/2,37,title,14,MINT if on else SUB,1,'mm')
            self.target(key,x,22,x+width,54)
        end = start+376
        if not center or not status:
            active = self.hover=='optimizer'
            self.rect(end-111,19,end,57,'#20403d' if active else '#132925',10,'#295448')
            self.ico(end-91,38,'optimizer',18,MINT)
            self.text(end-76,37,'Optimizer',14,MINT,1)
            self.target('optimizer',end-111,19,end,57)
        sharing = not center and getattr(self,'sharing',False)
        left = w-202 if center else max(w-202,end+(38 if sharing else 9))
        if status:
            color = MINT if status=='Live' else GOLD
            self.rect(left,24,w-124,52,blend(BG,color,.09),14)
            if w-124-left>=75:
                self.rect(left+11,35,left+17,41,color,3)
                self.text(w-157,37,status,13,color,1,'mm')
            else:
                self.text((left+w-124)/2,37,status,12,color,1,'mm')
        if not center:
            if sharing:
                self.ico(left-20,38,'mesh',20,MINT)
                self.target('sharing',left-36,21,left-4,55)
            key='pause'
            x=w-89
            self.rect(x-19,19,x+19,57,'#222d3b' if key==self.hover else PANEL,10,LINE)
            self.ico(x,38,'play' if status=='Paused' else 'pause',20,INK)
            self.target(key,x-19,19,x+19,57)
        x = w-39
        self.rect(x-19,19,x+19,57,'#222d3b' if self.hover=='settings' else PANEL,10,LINE)
        self.ico(x,38,'settings',20,INK)
        self.target('settings',x-19,19,x+19,57)

    def group_card(self,y,p):
        key = 'pc:'+p['id']
        w = self.w
        live = p['status']=='Live'
        local = p['id']=='local'
        offline = p['status']=='Offline'
        self.rect(18,y,w-18,y+149,'#192330' if self.hover==key else PANEL,14,
                  '#456279' if self.hover==key else LINE)
        name = p['name']
        self.rect(38,y+18,70,y+49,blend(PANEL,BLUE,.12),8)
        self.ico(54,y+33,'screen',22,BLUE if not offline else DIM)
        self.text(82,y+22,name,17,INK if not offline else SUB,1,limit=w-315)
        detail = p['os']+('   ·   This PC' if local else '   ·   '+p['host'])
        self.text(82,y+43,detail,12,SUB,limit=w-305)
        status = p['status']
        if offline and p['age'] is not None:
            age = int(p['age'])
            status = 'Offline  ·  '+(f'{age}s ago' if age<60 else f'{age//60}m ago')
        color = MINT if live else DIM if offline else GOLD
        right = w-70
        t = self.text(right,y+32,status,13,color,1,'rm')
        self.rect(right-t-14,y+29,right-t-8,y+35,color,3)
        self.ico(w-45,y+33,'right',18,SUB)
        self.rect(38,y+61,w-38,y+61,LINE)
        data = p['data']
        if data and not offline:
            cpu,ram,drives = data['cpu'],data['ram'],data['drives']
            gpu = max(data['gpus'],key=lambda g:(g['load'] is not None,g['load'] or 0),default={})
            used = max((v['percent'] for d in drives for v in d['volumes']),default=None)
            hottest = max((d['temp'] for d in drives if d['temp'] is not None),default=None)
            metrics = [('CPU',cpu['load'],self.temp(cpu['temp'])),
                       ('GPU',gpu.get('load'),self.temp(gpu.get('temp'))),
                       ('Memory',ram['load'],f"{ram['used']/GIB:.1f} GiB"),
                       ('Storage',used,self.temp(hottest))]
            col = (w-58)/4
            for i,(title,val,note) in enumerate(metrics):
                x = 39+i*col
                end = x+col-22
                color = COLORS[i]
                self.ico(x+8,y+82,ICONS[i],16,color)
                self.text(x+22,y+81,title,13,SUB,1)
                self.text(x,y+106,pct(val),21,INK,1)
                self.text(end,y+107,note,13,SUB,0,'rm')
                self.rect(x,y+126,end,y+131,'#303b4c',3)
                if val is not None and val>0:
                    self.rect(x,y+126,x+max(3,(end-x)*val/100),y+131,color,3)
        else:
            note = ('Last readings available in details.' if offline and data else
                    'Waiting for this machine to reconnect.' if offline else
                    'Waiting for a fresh sample.')
            self.text(39,y+103,note,14,DIM)
        self.target(key,18,y,w-18,y+149)

    def fleet(self,peers,active,configured,error):
        w = self.w
        total = len(peers)
        online = sum(p['status']!='Offline' for p in peers)
        start = 157+self.alert_height()
        height = start+160*total+54+(122 if not active else 0)
        self.im = Image.new('RGB',(self.q(w),self.q(height)),BG)
        self.d = ImageDraw.Draw(self.im)
        self.navigation(True)
        self.text(21,99,'Machines',25,INK,1)
        desc = (f'{online} online   ·   {total-online} offline' if active else
                'Sharing paused' if configured else 'Sharing is off')
        if error:
            desc = 'Network unavailable  ·  Check group settings'
        self.text(22,132,desc,14,GOLD if error else SUB,limit=w-340)
        if active:
            self.bar_button('group',w-285,90,126,'Manage group')
            self.bar_button('invite',w-149,90,130,'+ Invite',True)
        elif configured:
            self.bar_button('group',w-161,90,142,'Manage group',True)
        else:
            self.bar_button('join',w-281,90,114,'Join group')
            self.bar_button('create',w-157,90,138,'Create group',True)
        self.draw_alerts(157)
        for i,peer in enumerate(peers):
            self.group_card(start+i*160,peer)
        y=start+160*total
        if not active:
            self.rect(18,y,w-18,y+110,'#131e28',13,'#253746')
            self.ico(51,y+35,'mesh',28,MINT)
            if configured:
                title = 'Reconnect to the group'
                note = 'Open Manage group and choose an address on your private LAN or VPN.'
                line = 'When sharing resumes, all connected machines can see each other.'
            else:
                title = 'One group, the same view on every PC'
                note = 'Create a group here, or join with an invitation from another machine.'
                line = 'Every member shares its readings directly. No central server is required.'
            self.text(78,y+32,title,16,INK,1,limit=w-114)
            self.text(78,y+62,note,13,SUB,limit=w-105)
            self.text(78,y+84,line,13,SUB,limit=w-105)
            y+=122
        self.ico(29,y+16,'info',16,SUB)
        self.text(44,y+15,'Reading guide',13,SUB if self.hover!='guide' else INK)
        self.target('guide',18,y,155,y+34)
        self.text(w-22,y+15,'Encrypted peer group' if active else 'This PC only',13,DIM,0,'rm')
        return self.im

    def render(self,data,paused=False,stale=False,remote=None):
        self.remote = remote
        w = self.w
        drives = [(d,v) for d in data['drives'] for v in d['volumes'] or [None]]
        heights = [141, 41+100*max(1,len(data['gpus'])) if data['gpus'] else 90,
                   104, 77+55*len(drives) if drives else 90]
        heights = [48 if key in self.cfg['closed'] else h for key,h in zip(ICONS,heights)]
        setup = not remote and getattr(self,'setup_alert',False)
        alert_height = self.alert_height() if remote else 0
        self.im = Image.new('RGB',(self.q(w),self.q(159+sum(heights)+(50 if remote or setup else 0)+alert_height)),BG)
        self.d = ImageDraw.Draw(self.im)
        status = remote['status'] if remote else 'Paused' if paused else 'Waiting' if stale else 'Live'
        self.navigation(bool(remote),status)
        y = 76
        if setup:
            self.rect(18,y,w-18,y+40,'#28221e' if self.hover!='setup' else '#372c24',10,'#58412f')
            self.ico(41,y+20,'temp',19,GOLD)
            self.text(60,y+19,'CPU temperature is missing',14,INK,1)
            self.text(w-51,y+19,'Review sensor setup',13,GOLD,1,'rm')
            self.ico(w-34,y+20,'right',16,GOLD)
            self.target('setup',18,y,w-18,y+40)
            y += 50
        if remote:
            self.bar_button('back',19,75,113,'‹  Machines')
            self.text(149,91,remote['name'],18,INK,1,limit=w-382)
            self.text(w-23,92,'Last known readings' if status=='Offline' else remote['host'],13,SUB,0,'rm')
            y += 50
            self.draw_alerts(y)
            y += alert_height
        for i,h in enumerate(heights):
            self.header(i,y,h,[None,len(data['gpus']),None,len(data['drives'])][i])
            if h>48:
                if i in (0,1):
                    items = [data['cpu']] if not i else data['gpus']
                    for j,device in enumerate(items):
                        if j:
                            self.rect(40,y+40+j*100,w-40,y+40+j*100,LINE)
                        self.device(y+49+j*100,device,COLORS[i])
                    if not items:
                        self.text(40,y+60,'No supported GPU sensors detected',14,SUB)
                elif i==2:
                    self.memory(y+49,data['ram'])
                elif drives:
                    for x,t,anchor in [(40,'Drive','lm'),(w*.4,'Space used','lm'),
                                       (w*.79,'Activity','rm'),(w-41,'Temp','rm')]:
                        self.text(x,y+56,t,12,DIM,1,anchor)
                    for j,(disk,volume) in enumerate(drives):
                        yy = y+69+j*55
                        if j: self.rect(40,yy-2,w-40,yy-2,LINE)
                        self.drive(yy,disk,volume)
                else:
                    self.text(40,y+60,'No drives detected',14,SUB)
            y += h+11
        self.ico(29,y+10,'info',16,SUB)
        self.text(43,y+9,'Sensor details' if remote else 'Help & setup',13,INK if self.hover=='details' else SUB,1)
        self.target('details',18,y-3,153,y+24)
        if not remote:
            active = getattr(self,'overlay_active',False)
            color = MINT if active else INK if self.hover=='overlay' else SUB
            self.ico(176,y+10,'overlay',18,color)
            self.text(191,y+9,'Game overlay',13,color,1)
            self.rect(298,y+1,329,y+19,MINT if active else '#344154',9)
            x = 320 if active else 307
            self.rect(x-6,y+4,x+6,y+16,BG if active else INK,6)
            self.target('overlay',158,y-4,338,y+24)
            if w>=650:
                label = 'Customize'
                color = SUB
                if active and 'fps' in self.cfg.get('overlay_metrics',()):
                    rate = getattr(self,'hud_rate',None)
                    issue = getattr(self,'fps_issue',False)
                    label = 'FPS help' if issue else 'FPS  '+('—' if rate is None else str(rate))
                    color = GOLD if issue else MINT
                hover = self.hover=='overlay_setup'
                self.rect(346,y-3,439,y+23,'#233441' if hover else PANEL,7,LINE)
                self.text(387,y+9,label,12,INK if hover else color,1,'mm',limit=68)
                self.ico(428,y+10,'right',13,color)
                self.target('overlay_setup',346,y-3,439,y+23)
                hover = self.hover=='sessions'
                self.rect(447,y-3,543,y+23,'#233441' if hover else PANEL,7,LINE)
                self.text(495,y+9,'Game sessions',12,INK if hover else SUB,1,'mm')
                self.target('sessions',447,y-3,543,y+23)
                if os.name != 'nt':
                    hover = self.hover=='docker'
                    self.rect(551,y-3,622,y+23,'#233441' if hover else PANEL,7,LINE)
                    self.text(586,y+9,'Docker',12,INK if hover else SUB,1,'mm')
                    self.target('docker',551,y-3,622,y+23)
        stamp = time.strftime('%H:%M:%S',time.localtime(data['time']))
        label = 'Received '+stamp if remote else f'Updated {stamp}   ·   {self.cfg["interval"]} s interval'
        if not remote and os.name != 'nt' and w<855:
            label = 'Updated '+stamp if w>=775 else stamp if w>=715 else ''
        self.text(w-21,y+9,label,12,DIM,0,'rm')
        return self.im

