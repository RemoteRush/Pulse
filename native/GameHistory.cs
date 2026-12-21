using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Linq;
using System.Windows.Forms;

namespace PulseLite {
    internal sealed class GameSample {
        internal double Second;
        internal readonly Dictionary<string,double?> System=new Dictionary<string,double?>();
        internal readonly Dictionary<string,double?[]> Apps=new Dictionary<string,double?[]>(StringComparer.OrdinalIgnoreCase);
    }
    internal sealed class GameSession {
        internal readonly string Name;
        internal readonly int Pid;
        internal readonly long Started;
        internal readonly DateTime Date=DateTime.Now;
        internal readonly double Start=Format.Now;
        internal readonly Queue<GameSample> Samples=new Queue<GameSample>();
        internal GameSession(GameWindow game) {
            Pid=game.Pid;Name=game.Name??"Game";Started=ProcessStamp(Pid);
        }
        static long ProcessStamp(int pid) {
            try {using(var p=Process.GetProcessById(pid))return !p.HasExited?p.StartTime.Ticks:0;}
            catch(ArgumentException){return 0;}
            catch(InvalidOperationException){return 0;}
            catch(System.ComponentModel.Win32Exception){return 0;}
        }
        internal bool Running {get{return Started!=0 && ProcessStamp(Pid)==Started;}}
    }
    internal sealed class GameHistory {
        internal readonly List<GameSession> Sessions=new List<GameSession>();
        internal volatile GameSession Current;
        // Raised on the UI thread. A null session means the session list changed.
        internal event Action<GameSession> Changed;
        internal void Stop() {
            if(Current==null)return;
            Current=null;
            if(Changed!=null)Changed(null);
        }
        internal void Append(GameSession session,GameSample item) {
            if(!Sessions.Contains(session))return;
            if(session.Samples.Count>=3600)session.Samples.Dequeue();
            session.Samples.Enqueue(item);
            if(Changed!=null)Changed(session);
        }
        internal volatile int Fps;
        // The sensor worker owns the process sampler and its previous readings.
        Processes processes;
        GameSession prior;
        double nextSample;
        internal void Observe(GameWindow game) {
            var session=Current;
            if(game!=null && (session==null || session.Pid!=game.Pid)) {
                Current=new GameSession(game);
                Sessions.Insert(0,Current);
                if(Sessions.Count>8)Sessions.RemoveAt(8);
                if(Changed!=null)Changed(null);
            } else if(game==null && session!=null && !session.Running)Stop();
        }
        internal void Sample(Snapshot data,Action<Action> post) {
            var session=Current;
            if(session!=prior){
                CloseSampler();
                prior=session;
                nextSample=0;
            }
            if(session==null || Format.Now<nextSample)return;
            double now=Format.Now;
            nextSample=now+2;
            var item=new GameSample{Second=now-session.Start};
            var all=item.System;
            all["Game FPS"]=Fps>0?(double?)Fps:null;
            if(data!=null) {
                DeviceMetrics(all,"CPU",data.cpu,"usage");
                all["RAM usage (%)"]=data.ram.load;
                all["RAM used (GiB)"]=data.ram.used/Format.GiB;
                for(int i=0;i<data.gpus.Length;i++)
                    DeviceMetrics(all,"GPU "+(i+1)+" · "+data.gpus[i].name,data.gpus[i],"usage");
                for(int i=0;i<data.drives.Length;i++) {
                    var drive=data.drives[i];
                    string name="Drive "+(i+1)+" · "+Format.Drive(drive,i);
                    DeviceMetrics(all,name,drive,"activity");
                    all[name+" read (MiB/s)"]=drive.read/1048576;
                    all[name+" write (MiB/s)"]=drive.write/1048576;
                }
            }
            try {
                if(processes==null)processes=new Processes();
                var rows=processes.Read(false).Where(p=>!String.IsNullOrEmpty(p.Name)).ToArray();
                var groups=new Dictionary<string,double?[]>(StringComparer.OrdinalIgnoreCase);
                foreach(var group in rows.GroupBy(p=>p.Name,StringComparer.OrdinalIgnoreCase))
                    groups[group.Key]=Combine(group);
                var game=rows.FirstOrDefault(p=>p.Id==session.Pid);
                if(game!=null)groups["Game process"]=Combine(new[]{game});
                var keep=new HashSet<string>(StringComparer.OrdinalIgnoreCase){"Game process"};
                for(int i=0;i<5;i++) {
                    int slot=i;
                    foreach(var group in groups.Where(g=>g.Value[slot]>0)
                            .OrderByDescending(g=>g.Value[slot]).Take(6))keep.Add(group.Key);
                }
                foreach(string name in keep)if(groups.ContainsKey(name))item.Apps[name]=groups[name];
            } catch(System.ComponentModel.Win32Exception){CloseSampler();}
            post(()=>Append(session,item));
        }
        static void DeviceMetrics(Dictionary<string,double?> metrics,string name,Device device,string load) {
            metrics[name+" "+load+" (%)"]=device.load;
            metrics[name+" temperature (°C)"]=device.temp;
        }
        static double?[] Combine(IEnumerable<Proc> group) {
            return new[]{Total(group.Select(p=>p.Cpu)),group.Max(p=>p.Gpu),
                Total(group.Select(p=>p.Working>=0?(double?)p.Working/Format.GiB:null)),
                Total(group.Select(p=>p.Read/1048576)),Total(group.Select(p=>p.Write/1048576))};
        }
        static double? Total(IEnumerable<double?> values) {
            var available=values.Where(x=>x.HasValue).ToArray();
            return available.Length==0?null:available.Sum();
        }
        internal void CloseSampler() {
            if(processes!=null){processes.Dispose();processes=null;}
        }
    }
    internal sealed class SessionsWindow : Form {
        static readonly string[] AppMetrics={"CPU usage (%)","GPU usage (%)","Memory (GiB)","Read I/O (MiB/s)","Write I/O (MiB/s)"};
        readonly MonitorWindow main;
        readonly ComboBox sessions=new ComboBox(), apps=new ComboBox(), metrics=new ComboBox();
        readonly GraphPanel chart;
        readonly Label note;
        sealed class GraphPanel : Panel {
            // Keep the last complete frame on screen while the UI thread draws the next.
            Bitmap frame;
            bool dirty=true;
            readonly Action<Graphics> draw;
            internal GraphPanel(Action<Graphics> render) {
                draw=render;
                SetStyle(ControlStyles.Opaque|ControlStyles.UserPaint|ControlStyles.AllPaintingInWmPaint|
                    ControlStyles.ResizeRedraw,true);
            }
            internal void UpdateGraph(){dirty=true;Invalidate();}
            protected override void OnPaint(PaintEventArgs e) {
                if(Width<=0 || Height<=0)return;
                if(frame==null || frame.Size!=ClientSize) {
                    if(frame!=null)frame.Dispose();
                    frame=new Bitmap(ClientSize.Width,ClientSize.Height);
                    dirty=true;
                }
                if(dirty) {
                    using(var g=Graphics.FromImage(frame)) {
                        g.Clear(BackColor);
                        draw(g);
                    }
                    dirty=false;
                }
                e.Graphics.DrawImageUnscaled(frame,0,0);
            }
            protected override void Dispose(bool disposing) {
                if(disposing && frame!=null){frame.Dispose();frame=null;}
                base.Dispose(disposing);
            }
        }
        bool pending;
        GameSession drawn;
        GameSample tail;
        string drawnApp,drawnMetric;
        bool fahrenheit;
        internal int GraphChanges {get;private set;}
        GameSession[] listed=new GameSession[0];
        GameSession selected;
        bool refreshing;
        internal SessionsWindow(MonitorWindow window) {
            main=window;
            Ui.Window(this,"Pulse  ·  Game sessions");
            ClientSize=new Size(Ui.P(734),Ui.P(486));
            FormBorderStyle=FormBorderStyle.FixedDialog;MaximizeBox=false;MinimizeBox=false;ShowInTaskbar=false;
            Ui.Caption(this,"Game sessions",19,12,246,32,20,true);
            Ui.Check(this,"Record game sessions",475,14,230,main.Settings.RecordGames,value=>main.RecordGames(value));
            PlaceList(sessions,20,55,694);
            PlaceList(apps,20,94,230);
            PlaceList(metrics,260,94,454);
            chart=new GraphPanel(PaintGraph){BackColor=Ui.Panel};
            Ui.Place(this,chart,20,133,694,268);
            note=Ui.Caption(this,"",20,411,590,55,13);
            var done=Ui.Button(this,"Done",620,432,94,34,Close,true);
            CancelButton=done;
            sessions.SelectedIndexChanged+=(s,e)=>{
                if(refreshing)return;
                selected=sessions.SelectedIndex<0?null:listed[sessions.SelectedIndex];
                RefreshLists();
            };
            apps.SelectedIndexChanged+=(s,e)=>{if(!refreshing)RefreshLists();};
            metrics.SelectedIndexChanged+=(s,e)=>{if(!refreshing)RefreshLists();};
            main.GameHistory.Changed+=HistoryChanged;
            RefreshLists();
        }
        void HistoryChanged(GameSession session) {
            if(session==null || session==selected)RefreshLists();
        }
        internal void UnitsChanged() {
            if(main.Settings.Fahrenheit!=fahrenheit)RefreshLists();
        }
        void PlaceList(ComboBox box,int x,int y,int width) {
            box.DropDownClosed+=(s,e)=>{
                if(pending && IsHandleCreated)BeginInvoke(new Action(()=>{if(!IsDisposed && pending)RefreshLists();}));
            };
            box.DropDownStyle=ComboBoxStyle.DropDownList;box.Font=Ui.FontAt(14,false,true);
            box.BackColor=Ui.Raised;box.ForeColor=Ui.Ink;
            box.DrawMode=DrawMode.OwnerDrawFixed;
            box.ItemHeight=Ui.P(22);
            box.DrawItem+=(s,e)=>{
                bool active=(e.State&DrawItemState.Selected)!=0;
                using(var fill=new SolidBrush(active?Ui.Accent:Ui.Raised))
                    e.Graphics.FillRectangle(fill,e.Bounds);
                string text=e.Index<0?"":box.Items[e.Index].ToString();
                var bounds=e.Bounds;bounds.Inflate(-Ui.P(5),0);
                TextRenderer.DrawText(e.Graphics,text,box.Font,bounds,active?Ui.Mint:Ui.Ink,
                    TextFormatFlags.SingleLine|TextFormatFlags.EndEllipsis|TextFormatFlags.VerticalCenter);
                e.DrawFocusRectangle();
            };
            Ui.Place(this,box,x,y,width,32);
        }
        static void SetItems(ComboBox box,string[] values,string choice) {
            int index=values.Length==0?-1:Math.Max(0,Array.IndexOf(values,choice));
            if(box.Items.Cast<string>().SequenceEqual(values)) {
                if(box.SelectedIndex!=index)box.SelectedIndex=index;
                return;
            }
            box.BeginUpdate();
            try {
                box.Items.Clear();box.Items.AddRange(values);
                box.SelectedIndex=index;
            } finally {box.EndUpdate();}
        }
        void RefreshLists() {
            if(refreshing || IsDisposed)return;
            pending=sessions.DroppedDown || apps.DroppedDown || metrics.DroppedDown;
            if(pending)return;
            refreshing=true;
            try {
                listed=main.GameHistory.Sessions.ToArray();
                if(!listed.Contains(selected))selected=listed.FirstOrDefault();
                var names=listed.Select(s=>s.Date.ToString("HH:mm:ss")+"  ·  "+s.Name+
                    (s==main.GameHistory.Current?"  ·  Recording":"")).ToArray();
                int index=Array.IndexOf(listed,selected);
                SetItems(sessions,names,index>=0?names[index]:null);
                var samples=selected==null?Enumerable.Empty<GameSample>():selected.Samples;
                var appsList=new[]{"Whole PC"}.Concat(samples.SelectMany(s=>s.Apps.Keys).Distinct().OrderBy(n=>n)).ToArray();
                SetItems(apps,appsList,apps.SelectedItem as string);
                SetItems(metrics,apps.SelectedIndex<=0?samples.SelectMany(s=>s.System.Keys).Distinct().ToArray():AppMetrics,
                    metrics.SelectedItem as string);
                note.Text=selected==null?"Enable recording and focus a game. Up to eight sessions stay available until you quit Pulse.":
                    "Temperatures and drive activity describe the whole PC. Switch to an app for its CPU, GPU, RAM and I/O readings.";
            } finally {refreshing=false;}
            var latest=selected==null?null:selected.Samples.LastOrDefault();
            if(drawn==selected && latest==tail && drawnApp==apps.Text && drawnMetric==metrics.Text &&
               fahrenheit==main.Settings.Fahrenheit)return;
            drawn=selected;tail=latest;drawnApp=apps.Text;drawnMetric=metrics.Text;
            fahrenheit=main.Settings.Fahrenheit;
            GraphChanges++;
            chart.UpdateGraph();
        }
        void PaintGraph(Graphics g) {
            Ui.Prepare(g);
            int w=Ui.D(chart.Width),h=Ui.D(chart.Height);
            string metric=metrics.SelectedItem as string, app=apps.SelectedItem as string;
            int index=metrics.SelectedIndex;
            if(selected==null || metric==null || selected.Samples.Count==0) {
                Ui.Text(g,"No samples yet",Ui.Sub,15,0,0,w,h,false,1);return;
            }
            bool whole=apps.SelectedIndex<=0, convert=main.Settings.Fahrenheit && metric.EndsWith("(°C)");
            var points=selected.Samples.Select(s=>{
                double? value;
                double?[] data;
                if(whole)s.System.TryGetValue(metric,out value);
                else value=app!=null && s.Apps.TryGetValue(app,out data)?data[index]:null;
                return new {s.Second,Value=convert?value*1.8+32:value};
            }).ToArray();
            if(!points.Any(p=>p.Value.HasValue)) {
                Ui.Text(g,"This metric was unavailable during the session",Ui.Sub,15,0,0,w,h,false,1);return;
            }
            // Expand axes in steps so a new sample doesn't shift every previous point.
            double peak=Math.Max(1,points.Max(p=>p.Value).Value);
            double step=Math.Pow(10,Math.Floor(Math.Log10(peak)))/2;
            double high=metric.EndsWith("(%)")?100:Math.Ceiling(peak/step)*step;
            double first=points[0].Second,last=points[points.Length-1].Second;
            double span=60;
            while(last-first>span)span*=2;
            int left=63, right=w-20, top=22, bottom=h-38;
            for(int i=0;i<=4;i++) {
                float y=bottom-(bottom-top)*i/4f;
                Ui.Line(g,Ui.Dim,left,y,right,y);
                Ui.Text(g,(high*i/4).ToString("0.#"),Ui.Sub,12,0,y-12,left-8,24,false,2);
            }
            var run=new List<PointF>();
            double stamp=0;
            using(var pen=new Pen(Ui.Mint,2)) {
                pen.LineJoin=System.Drawing.Drawing2D.LineJoin.Round;
                pen.StartCap=pen.EndCap=System.Drawing.Drawing2D.LineCap.Round;
                foreach(var p in points) {
                    if(!p.Value.HasValue || p.Second-stamp>Math.Max(5,main.Settings.Interval*2.5))
                        DrawRun(g,pen,run);
                    if(!p.Value.HasValue)continue;
                    run.Add(new PointF((float)(left+(p.Second-first)/span*(right-left)),
                        (float)(bottom-p.Value.Value/high*(bottom-top))));
                    stamp=p.Second;
                }
                DrawRun(g,pen,run);
            }
            Ui.Text(g,Elapsed(first),Ui.Sub,12,left,bottom+5,80,25);
            Ui.Text(g,Elapsed(first+span),Ui.Sub,12,right-80,bottom+5,80,25,false,2);
            if(convert)Ui.Text(g,"°F",Ui.Sub,12,10,0,45,20,false,2);
        }
        static void DrawRun(Graphics g,Pen pen,List<PointF> run) {
            if(run.Count>1)g.DrawLines(pen,run.ToArray());
            else if(run.Count==1)Ui.Dot(g,Ui.Mint,run[0].X,run[0].Y,2);
            run.Clear();
        }
        static string Elapsed(double seconds) {
            var t=(int)Math.Round(seconds);
            return (t/60)+":"+(t%60).ToString("00");
        }
        protected override void Dispose(bool disposing) {
            if(disposing)main.GameHistory.Changed-=HistoryChanged;
            base.Dispose(disposing);
        }
    }
}
