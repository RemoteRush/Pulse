using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Linq;
using System.Windows.Forms;

namespace PulseLite {
    internal sealed class History {
        struct Sample {internal double Time,Value;}
        readonly Dictionary<string,Queue<Sample>> series=new Dictionary<string,Queue<Sample>>();
        internal void Add(Device d) {
            if (d==null || String.IsNullOrEmpty(d.id))return;
            Queue<Sample> line;
            if(!series.TryGetValue(d.id,out line)) {
                if(series.Count>=32)series.Clear();
                line=series[d.id]=new Queue<Sample>();
            }
            double now=Format.Now;
            while(line.Count>0 && (line.Peek().Time<now-61 || line.Count>=120))line.Dequeue();
            line.Enqueue(new Sample{Time=now,Value=d.load??Double.NaN});
        }
        internal void Add(Snapshot s) {
            if(s==null)return;
            Add(s.cpu);foreach(var gpu in s.gpus)Add(gpu);
        }
        internal void Graph(Graphics g,string id,Color color,int x,int y,int width,int height,bool pause) {
            using(var p=new Pen(Ui.Edge){DashPattern=new[]{4f,4f}})
                for(int i=0;i<3;i++)g.DrawLine(p,x,y+i*height/2,x+width,y+i*height/2);
            Queue<Sample> line;
            if(id==null || !series.TryGetValue(id,out line) || line.Count==0)return;
            var points=new List<PointF>();
            double end=pause?line.Last().Time:Format.Now,last=0;
            using(var pen=new Pen(color,1.8f){LineJoin=LineJoin.Round}) {
                foreach(var s in line) {
                    if(s.Time<end-60)continue;
                    if(Double.IsNaN(s.Value) || s.Time-last>8) {
                        if(points.Count>1)g.DrawLines(pen,points.ToArray());
                        points.Clear();
                    }
                    if(Double.IsNaN(s.Value))continue;
                    float sx=(float)(x+width*(1-(end-s.Time)/60)),sy=(float)(y+height*(1-s.Value/100));
                    points.Add(new PointF(sx,sy));
                    last=s.Time;
                }
                if(points.Count>1) {
                    g.DrawLines(pen,points.ToArray());
                    PointF a=points[0],b=points[points.Count-1];
                    points.Add(new PointF(b.X,y+height));points.Add(new PointF(a.X,y+height));
                    using(var fill=new LinearGradientBrush(new Rectangle(x,y-1,width,height+2),
                        Color.FromArgb(68,color),Color.FromArgb(6,color),90f))
                        g.FillPolygon(fill,points.ToArray());
                    points.RemoveRange(points.Count-2,2);
                }
                if(points.Count>0) {
                    var tip=points[points.Count-1];
                    Ui.Dot(g,Color.FromArgb(65,color),tip.X,tip.Y,6);
                    Ui.Dot(g,color,tip.X,tip.Y,3.5f);
                }
            }
        }
    }

    internal sealed class Dashboard : Control {
        internal readonly Options Settings;
        internal readonly Mesh Network;
        internal readonly History History=new History();
        internal Snapshot Local;
        internal bool Paused;
        internal string Error="";
        internal Action OnGroup,OnChange;
        internal Action<string> OnDocker;
        internal string Detail;
        readonly VScrollBar scroll=new VScrollBar{Visible=false,TabStop=false};
        readonly List<Rectangle> boxes=new List<Rectangle>();
        readonly List<Action> actions=new List<Action>();
        int focus=-1,hover=-1;
        static readonly Color[] Colors={Ui.Mint,Ui.Blue,Ui.Lilac,Ui.Gold};
        static readonly string[] Titles={"CPU","GPU","Memory","Drives"};
        int offset,width;
        internal Dashboard(Options o,Mesh mesh) {
            Settings=o;Network=mesh;
            SetStyle(ControlStyles.Selectable | ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint |
                ControlStyles.OptimizedDoubleBuffer | ControlStyles.ResizeRedraw,true);
            BackColor=Ui.Bg;
            TabStop=true;
            AccessibleName="System metrics. Arrow keys select a section, Enter expands or collapses it.";
            scroll.Scroll+=(s,e)=>Invalidate();
            scroll.ValueChanged+=(s,e)=>Invalidate();
            Controls.Add(scroll);
        }
        internal void Mode(bool center,string id=null) {
            Settings.Center=center;Detail=id;
            hover=focus=-1;
            scroll.Value=0;
            Invalidate();
            if(OnChange!=null)OnChange();
        }
        int Hit(Point p) {
            int x=Ui.D(p.X),y=Ui.D(p.Y)+scroll.Value;
            return boxes.FindIndex(b=>b.Contains(x,y));
        }
        protected override void OnMouseMove(MouseEventArgs e) {
            int index=Hit(e.Location);
            if(hover!=index) {hover=index;Invalidate();}
            Cursor=index<0?Cursors.Default:Cursors.Hand;
            base.OnMouseMove(e);
        }
        protected override void OnMouseLeave(EventArgs e) {hover=-1;Invalidate();base.OnMouseLeave(e);}
        protected override void OnMouseDown(MouseEventArgs e) {
            if(e.Button==MouseButtons.Left) {
                Focus();focus=Hit(e.Location);
                if(focus>=0)actions[focus]();
            }
            base.OnMouseDown(e);
        }
        int BottomLimit {get{return Math.Max(0,scroll.Maximum-scroll.LargeChange+1);}}
        void ScrollTo(int y) {scroll.Value=Math.Max(0,Math.Min(BottomLimit,y));}
        protected override void OnMouseWheel(MouseEventArgs e) {
            ScrollTo(scroll.Value-e.Delta/2);
            base.OnMouseWheel(e);
        }
        protected override void OnGotFocus(EventArgs e) {if(focus<0)focus=0;Invalidate();base.OnGotFocus(e);}
        protected override void OnLostFocus(EventArgs e) {Invalidate();base.OnLostFocus(e);}
        protected override bool IsInputKey(Keys key) {
            return key==Keys.Up || key==Keys.Down || key==Keys.Left || key==Keys.Right || base.IsInputKey(key);
        }
        protected override void OnKeyDown(KeyEventArgs e) {
            if(actions.Count>0) {
                if(e.KeyCode==Keys.PageDown || e.KeyCode==Keys.PageUp) {
                    ScrollTo(scroll.Value+(e.KeyCode==Keys.PageUp?-1:1)*scroll.LargeChange);
                } else if(e.KeyCode==Keys.Down || e.KeyCode==Keys.Right || e.KeyCode==Keys.Up || e.KeyCode==Keys.Left) {
                    focus=Math.Max(0,Math.Min(boxes.Count-1,focus+(e.KeyCode==Keys.Down||e.KeyCode==Keys.Right?1:-1)));
                    var r=boxes[focus];
                    if(r.Top<scroll.Value)ScrollTo(r.Top);
                    else if(r.Bottom>scroll.Value+Ui.D(Height))ScrollTo(r.Bottom-Ui.D(Height));
                    Invalidate();
                } else if(e.KeyCode==Keys.Space || e.KeyCode==Keys.Enter) {
                    if(focus>=0 && focus<actions.Count)actions[focus]();
                } else {base.OnKeyDown(e);return;}
                e.Handled=true;
            }
            base.OnKeyDown(e);
        }
        Color Target(int x,int y,int w,int h,Action invoke) {
            int index=actions.Count;
            boxes.Add(new Rectangle(x,y,w,h));actions.Add(invoke);
            return focus==index && Focused && ShowFocusCues ? Ui.Mint : hover==index ? Ui.Dim : Ui.Edge;
        }
        static int Rows(Snapshot s) {
            return Math.Max(1,s.drives.Sum(d=>Math.Max(1,d.volumes==null?0:d.volumes.Length)));
        }
        bool Expanded(int section) {return (Settings.Closed&(1<<section))==0;}
        int Block(int section,Snapshot s) {
            if(!Expanded(section))return 46;
            switch(section) {
                case 0:return 137;
                case 1:return s.gpus.Length==0 ? 84 : 45+92*s.gpus.Length;
                case 2:return 103;
                default:return 77+55*Rows(s);
            }
        }
        void DeviceRow(Graphics g,Device d,int y,Color c,bool chart) {
            Ui.Text(g,d.name,Ui.Sub,14,21,y,width-42,22,true);
            Ui.Text(g,Format.Percent(d.load),Ui.Ink,28,20,y+22,122,36,true);
            Ui.Text(g,"Utilization",Ui.Muted,12,21,y+57,117,18);
            Ui.Line(g,Ui.Edge,148,y+30,148,y+69);
            Ui.Text(g,Format.Temp(d.temp,Settings.Fahrenheit),Ui.Ink,26,166,y+22,135,36,true);
            Ui.Text(g,"Temperature",Ui.Muted,12,167,y+57,130,18);
            if(chart)History.Graph(g,d.id,c,340,y+12,width-370,54,Paused);
            else {
                int x=340;
                Ui.Text(g,"Utilization",Ui.Muted,13,x,y+12,width-x-30,22);
                Ui.Bar(g,c,x,y+45,width-x-32,7,d.load??0);
            }
        }
        void MemoryRow(Graphics g,Memory m,int y) {
            Ui.Text(g,Format.Percent(m.load),Ui.Ink,27,21,y+1,93,45,true);
            Ui.Text(g,(m.used/Format.GiB).ToString("0.0")+" of "+(m.total/Format.GiB).ToString("0.0")+" GiB used",
                Ui.Sub,14,117,y,310,22,true);
            Ui.Text(g,((m.total-m.used)/Format.GiB).ToString("0.0")+" GiB available",Ui.Sub,13,430,y,width-453,22,false,2);
            float step=(width-139)/64f;
            for(int i=0;i<64;i++)Ui.Box(g,i<Math.Round(m.load*0.64)?Ui.Lilac:Ui.Dim,
                117+step*i,y+29,step-1.5f,12,2);
        }
        void DriveRows(Graphics g,Device[] drives,int y) {
            int x=width*39/100,bar=width-x-220;
            Ui.Text(g,"Drive",Ui.Muted,12,21,y,x-35,22);
            Ui.Text(g,"Space used",Ui.Muted,12,x,y,bar,22);
            Ui.Text(g,"Activity",Ui.Muted,12,width-198,y,82,22,false,2);
            Ui.Text(g,"Temp",Ui.Muted,12,width-107,y,84,22,false,2);
            y+=21;
            if(drives.Length==0)Ui.Text(g,"No local storage readings available.",Ui.Sub,14,21,y,width-42,42);
            int i=0,index=0;
            foreach(var d in drives) {
                var volumes=d.volumes==null || d.volumes.Length==0 ? new Volume[]{null} : d.volumes;
                foreach(var v in volumes) {
                    if(i++>0)Ui.Line(g,Ui.Edge,21,y,width-22,y);
                    Ui.Box(g,Color.FromArgb(31,Ui.Gold),21,y+10,46,34,8);
                    Ui.Text(g,v==null?"#"+(index+1):v.label,Ui.Gold,14,22,y+10,44,34,true,1);
                    Ui.Text(g,d.name,Ui.Ink,14,79,y+6,x-95,22,true);
                    Ui.Text(g,"R  "+Format.Rate(d.read)+"    W  "+Format.Rate(d.write),Ui.Muted,12,79,y+28,x-95,20);
                    if(v!=null && v.total>0) {
                        Ui.Text(g,Format.Space(v.used)+" / "+Format.Space(v.total),Ui.Sub,12,x,y+6,bar-43,22);
                        Ui.Text(g,Format.Percent(v.percent),Ui.Ink,12,x+bar-43,y+6,43,22,true,2);
                        Ui.Bar(g,Ui.Gold,x,y+34,bar,6,v.percent);
                    } else Ui.Text(g,"No mounted volume",Ui.Muted,13,x,y,bar,52);
                    Ui.Text(g,Format.Percent(d.load),Ui.Ink,16,width-203,y,87,52,true,2);
                    Ui.Text(g,Format.Temp(d.temp,Settings.Fahrenheit),Ui.Ink,16,width-106,y,83,52,true,2);
                    y+=55;
                }
                index++;
            }
        }
        void Section(Graphics g,Snapshot data,int n,bool chart) {
            int h=Block(n,data),y=offset;
            offset+=h+10;
            bool open=Expanded(n);
            Color edge=Target(0,y,width,45,()=>{
                Settings.Closed^=1<<n;
                Invalidate();
                if(OnChange!=null)OnChange();
            });
            if(y+h<scroll.Value || y>Ui.D(Height)+scroll.Value)return;
            Ui.Box(g,Ui.Panel,1,y+1,width-2,h-2,14,edge);
            Ui.Glyph(g,n,30,y+23,Colors[n]);
            Ui.Text(g,Titles[n],Ui.Ink,17,50,y+1,100,44,true);
            if(n==1 || n==3) {
                int x=n==1?94:109;
                Ui.Box(g,Ui.Raised,x,y+12,27,22,7);
                Ui.Text(g,(n==1?data.gpus.Length:data.drives.Length).ToString(),Ui.Sub,12,x,y+12,27,22,true,1);
            }
            if(open && n<=1 && chart && (n==0 || data.gpus.Length>0))
                Ui.Text(g,"Last minute",Ui.Muted,12,width-166,y,103,46,false,2);
            if(!open) {
                string summary=n==0?Format.Percent(data.cpu.load)+"    "+Format.Temp(data.cpu.temp,Settings.Fahrenheit):
                    n==1?Format.Percent(data.Busiest().load)+"    "+Format.Temp(data.Busiest().temp,Settings.Fahrenheit):
                    n==2?Format.Percent(data.ram.load)+"    "+Format.Bytes(data.ram.used):"";
                Ui.Text(g,summary,Ui.Sub,14,width-370,y,306,46,true,2);
            }
            Ui.Chevron(g,width-27,y+23,open,Ui.Sub);
            y+=45;
            if(!open)return;
            if(n==0)DeviceRow(g,data.cpu,y,Ui.Mint,chart);
            if(n==1) {
                if(data.gpus.Length==0)Ui.Text(g,"No supported GPU counters available.",Ui.Sub,14,21,y-4,width-42,28);
                for(int i=0;i<data.gpus.Length;i++) {
                    if(i>0)Ui.Line(g,Ui.Edge,21,y-7,width-21,y-7);
                    DeviceRow(g,data.gpus[i],y,Ui.Blue,chart);
                    y+=92;
                }
            }
            if(n==2)MemoryRow(g,data.ram,y-3);
            if(n==3)DriveRows(g,data.drives,y-1);
        }
        void GroupTop(Graphics g) {
            var me=Network.Me;
            string state=Network.Active && me!=null ? "Sharing on  "+me.host:me!=null?"Sharing paused":"Only this PC is visible";
            if(!String.IsNullOrEmpty(Network.Error))state=Network.Error;
            Ui.Text(g,"Machines",Ui.Ink,21,3,2,width-161,29,true);
            Ui.Text(g,state,Ui.Sub,13,4,30,width-155,25);
            Color edge=Target(width-145,7,143,40,OnGroup);
            Ui.Box(g,Ui.Accent,width-145,7,143,40,8,edge);
            Ui.Text(g,Network.Joined?"Manage group":"Set up sharing",Ui.Mint,14,width-145,7,143,40,true,1);
            offset=67;
        }
        bool expandedAlerts;
        void DockerAlerts(Graphics g,string[] alerts,int lines) {
            if(lines==0)return;
            int y=offset;
            Ui.Box(g,Ui.Danger,0,y,width,38+lines*25,10);
            var toggle=Target(6,y+2,width-115,32,()=>{expandedAlerts=!expandedAlerts;Invalidate();});
            Ui.Text(g,"Docker alerts ("+alerts.Length+")"+(alerts.Length>1?(expandedAlerts?"    ‹ Collapse":"    › Show all"):""),
                toggle==Ui.Edge?Ui.Red:Ui.Ink,14,14,y+1,width-130,32,true);
            Target(width-100,y+2,95,32,()=>{Network.ClearAlerts();expandedAlerts=false;Invalidate();});
            Ui.Text(g,"Dismiss all",Ui.Ink,13,width-111,y+1,96,32,true,2);
            for(int i=0;i<lines;i++)Ui.Text(g,alerts[i],Ui.Ink,14,14,y+31+i*25,width-28,25);
            offset+=48+lines*25;
        }
        void Machine(Graphics g,View v) {
            int y=offset;
            offset+=132;
            bool local=v==null;
            var me=Network.Me;
            string name=local?me==null?Environment.MachineName:me.name:v.Peer.name;
            string status=local?Local==null?"Waiting":Paused?"Paused":"Live":v.Status;
            Snapshot data=local?Local:status=="Offline"?null:v.Data;
            Color edge=Target(0,y,width,121,()=>Mode(!local,local?null:v.Peer.id));
            if(y+122<scroll.Value || y>Ui.D(Height)+scroll.Value)return;
            Ui.Box(g,Ui.Panel,1,y+1,width-2,120,14,edge);
            Ui.Text(g,name+(local?"   ·   This PC":""),Ui.Ink,17,20,y+5,width/2,36,true);
            if(!local)Ui.Text(g,v.Peer.os+"   "+v.Peer.host,Ui.Muted,13,width/2+22,y+5,width/2-185,36,false,2);
            Color accent=status=="Live"?Ui.Mint:status=="Offline"?Ui.Muted:Ui.Gold;
            Ui.Dot(g,accent,width-130,y+24,4);
            Ui.Text(g,status,accent,14,width-116,y+5,76,36,true);
            Ui.Chevron(g,width-26,y+24,false,Ui.Sub);
            Ui.Line(g,Ui.Edge,20,y+47,width-20,y+47);
            if(data==null) {
                Ui.Text(g,status=="Offline"?"Offline. Last readings are hidden until this machine reconnects.":"Waiting for a new sample…",
                    Ui.Sub,14,20,y+50,width-40,60);return;
            }
            var gpu=data.Busiest();
            var drive=data.drives.OrderByDescending(d=>d.load??-1).FirstOrDefault()??new Device();
            var loads=new[]{data.cpu.load,gpu.load,(double?)data.ram.load,drive.load};
            var details=new[]{Format.Temp(data.cpu.temp,Settings.Fahrenheit),Format.Temp(gpu.temp,Settings.Fahrenheit),
                Format.Bytes(data.ram.used),Format.Temp(data.drives.Select(d=>d.temp).DefaultIfEmpty(null).Max(),Settings.Fahrenheit)};
            for(int i=0;i<4;i++) {
                int w=(width-20)/4,x=20+i*w;
                Ui.Text(g,Titles[i],Colors[i],13,x,y+52,w-22,23,true);
                Ui.Text(g,Format.Percent(loads[i]),Ui.Ink,20,x,y+76,65,30,true);
                Ui.Text(g,details[i],Ui.Sub,13,x+61,y+78,w-69,28);
            }
        }
        protected override void OnPaint(PaintEventArgs e) {
            var g=e.Graphics;
            g.Clear(Ui.Bg);
            Ui.Prepare(g);
            Snapshot snap=Local;
            bool center=Settings.Center;
            var list=center?Network.Overview():null;
            var alerts=center?Network.Alerts:null;
            int lines=center && alerts.Length>0?(expandedAlerts?alerts.Length:1):0;
            var detail=center && Detail!=null?list.FirstOrDefault(v=>v.Peer.id==Detail):null;
            if(detail!=null)snap=detail.Status=="Offline"?null:detail.Data;
            int required=!center||detail!=null ? (snap==null?108:Enumerable.Range(0,4).Sum(n=>Block(n,snap)+10)-10)
                +(detail==null?0:60) : 67+(list.Length+1)*132-10;
            if(lines>0)required+=48+lines*25;
            int available=Ui.D(Height);
            scroll.LargeChange=Math.Max(1,available);
            scroll.SmallChange=50;scroll.Maximum=Math.Max(0,required-1);
            ScrollTo(scroll.Value);
            scroll.Visible=required>available;
            scroll.SetBounds(Width-scroll.Width,0,scroll.Width,Height);
            width=Ui.D(Width)-(required>available?Ui.D(scroll.Width)+6:0);
            g.TranslateTransform(0,-scroll.Value);
            boxes.Clear();actions.Clear();offset=0;
            if(width<350 || Height<10)return;
            if(center && detail==null) {
                GroupTop(g);DockerAlerts(g,alerts,lines);Machine(g,null);
                foreach(var v in list)Machine(g,v);
                if(!Network.Joined && available>258) {
                    Ui.Text(g,"Connect a trusted PC on the same LAN or VPN to compare live readings.",Ui.Muted,
                        14,3,offset+9,width-6,32);
                }
                return;
            }
            if(detail!=null) {
                Color edge=Target(1,4,143,40,()=>Mode(true));
                Ui.Box(g,Ui.Panel,1,4,143,40,8,edge);
                Ui.Text(g,"‹   All machines",Ui.Mint,14,1,4,143,40,true,1);
                Ui.Text(g,detail.Peer.name,Ui.Ink,17,162,4,width-420,40,true);
                Color dockerEdge=Target(width-249,4,133,40,()=>OnDocker(detail.Peer.id));
                Ui.Box(g,detail.Docker==null?Ui.Panel:Ui.Accent,width-249,4,133,40,8,dockerEdge);
                Ui.Text(g,"View Docker",Ui.Mint,14,width-249,4,133,40,true,1);
                Ui.Text(g,detail.Status,Ui.Sub,14,width-122,4,115,40,true,2);
                offset=60;
                DockerAlerts(g,alerts,lines);
            }
            if(snap==null) {
                Ui.Box(g,Ui.Panel,1,offset+1,width-2,102,12,Ui.Edge);
                string message=detail!=null?"Waiting for this machine to reconnect.":Error!=""?Error:"Reading local sensors…";
                Ui.Text(g,message,Ui.Sub,15,20,offset,width-40,103,true,1);
                return;
            }
            for(int n=0;n<4;n++)Section(g,snap,n,detail==null);
        }
    }
}
