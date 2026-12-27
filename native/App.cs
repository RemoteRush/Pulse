using System;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

namespace PulseLite {
    internal static class Login {
        internal const string Key=@"Software\Microsoft\Windows\CurrentVersion\Run",Name="Pulse Lite";
        internal static string Command(int mode) {
            return "\""+Application.ExecutablePath+"\" "+(mode==1?"--login-dashboard":"--tray");
        }
        internal static int Identify(object entry) {
            if(entry==null)return 0;
            for(int i=1;i<=2;i++)
                if(String.Equals(entry as string,Command(i),StringComparison.OrdinalIgnoreCase))return i;
            return -1;
        }
        internal static int Mode {
            get {using(var key=Registry.CurrentUser.OpenSubKey(Key))
                return key==null?0:Identify(key.GetValue(Name,null,RegistryValueOptions.DoNotExpandEnvironmentNames));}
        }
        internal static void Change(int mode) {
            if(mode<0 || mode>2)throw new ArgumentOutOfRangeException();
            using(var key=Registry.CurrentUser.CreateSubKey(Key)) {
                if(Identify(key.GetValue(Name,null,RegistryValueOptions.DoNotExpandEnvironmentNames))<0)
                    throw new IOException("Another Pulse copy starts at login. Disable login in that copy first.");
                if(mode!=0) {
                    if(Command(mode).Length>260 || Application.ExecutablePath.StartsWith(@"\\"))
                        throw new IOException("Move Pulse to a shorter path on a local drive first.");
                    key.SetValue(Name,Command(mode),RegistryValueKind.String);
                } else key.DeleteValue(Name,false);
            }
            if(Mode!=mode)throw new IOException("The Windows login setting did not change.");
        }
    }
    internal static class App {
        internal static Icon Icon;
        internal static EventWaitHandle Claim(out bool first) {
            SecurityIdentifier user;
            using(var id=WindowsIdentity.GetCurrent())user=id.User;
            var security=new EventWaitHandleSecurity();
            security.AddAccessRule(new EventWaitHandleAccessRule(user,EventWaitHandleRights.FullControl,AccessControlType.Allow));
            return new EventWaitHandle(false,EventResetMode.AutoReset,@"Local\PulseLite.v2."+user.Value,out first,security);
        }
        [STAThread]
        static int Main(string[] args) {
            bool silent=args.Any(a=>a=="--tray");
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            try {
                bool first;
                using(var activation=Claim(out first)) {
                    if(!first) {if(!silent)activation.Set();return 0;}
                    if(args.Contains("--import-classic"))return Classic.Import();
                    Ui.Initialize();
                    using(Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath))
                    using(var mesh=new Mesh())
                    using(var main=new MonitorWindow(Options.Load(),mesh))
                    using(var context=new ResidentContext(main)) {
                        var handle=main.Handle;
                        var registered=ThreadPool.RegisterWaitForSingleObject(activation,
                            (state,timeout)=>main.Post(main.Restore),null,Timeout.Infinite,false);
                        try {
                            int stale=GraphicsTrace.Recover();
                            if(stale>0)main.Activity.Add("FPS","Closed "+stale+" abandoned Pulse capture session(s).");
                            main.Start(silent,args.Contains("--login-dashboard"));
                            Application.Run(context);
                        } finally {
                            registered.Unregister(null);
                            main.Shutdown();
                        }
                    }
                }
                return 0;
            } catch(Exception ex) {
                if(!silent)MessageBox.Show("Pulse could not continue.\n\n"+ex.Message,"Pulse",
                    MessageBoxButtons.OK,MessageBoxIcon.Error);
                return 1;
            } finally {Ui.Release();}
        }
    }
    // Application.Run makes ApplicationContext.MainForm visible automatically.
    // Own the lifetime explicitly so a background sign-in never opens a dashboard.
    internal sealed class ResidentContext : ApplicationContext {
        readonly MonitorWindow monitor;
        internal ResidentContext(MonitorWindow window) {
            monitor=window;
            monitor.FormClosed+=Closed;
        }
        void Closed(object sender,FormClosedEventArgs e) { ExitThread(); }
        protected override void Dispose(bool disposing) {
            if(disposing)monitor.FormClosed-=Closed;
            base.Dispose(disposing);
        }
    }
    internal sealed class MonitorWindow : Form {
        const int HotId=220;
        [DllImport("user32.dll")] static extern bool RegisterHotKey(IntPtr h,int id,uint mods,uint key);
        [DllImport("user32.dll")] static extern bool UnregisterHotKey(IntPtr h,int id);
        [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
        [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h,int command);
        internal readonly Mesh Network;
        internal readonly Options Settings;
        internal readonly Dashboard Body;
        internal readonly GameHistory GameHistory=new GameHistory();
        internal readonly ActivityLog Activity=new ActivityLog();
        ActivityWindow activityWindow;
        string lastFpsError="";
        bool? lastSharing;
        string sensorState="",fpsTarget="";
        int fpsPid;
        double fpsStarted;
        bool sustained;
        System.Collections.Generic.Dictionary<string,string> saved;
        internal string Shortcut="";
        internal bool ShowingOverlay {get{return overlay!=null;}}
        readonly ActionButton local,center,optimize,setup,pause,customize,game,help,history,docker;
        readonly ToolTip tips=new ToolTip();
        readonly System.Windows.Forms.Timer timer=new System.Windows.Forms.Timer{Interval=1000};
        readonly AutoResetEvent wake=new AutoResetEvent(false);
        readonly object gate=new object();
        Thread thread;
        volatile bool stop,paused;
        volatile int seconds;
        int pending;
        double lastSample;
        DateTime lastTime;
        Snapshot latest;
        string failure="";
        bool exiting,started,disposed,hotkey,persistenceFailed;
        Overlay overlay;
        GameWindow autoGame,dismissed;
        Tracking tracking;
        Tracking prepared;
        GameWindow focusedGame;
        readonly GameFocus gameFocus=new GameFocus();
        string lastSource="";
        int trackingPid;
        bool trackingRequested,directFallback;
        readonly CapturePolicy capturePolicy=new CapturePolicy();
        SessionsWindow sessions;
        Tray tray;
        ContextMenuStrip menu;
        ToolStripMenuItem trayOverlay;
        Preferences preferences;
        Optimizer optimizer;
        DockerWindow containers;
        DockerWindow remoteDocker;
        string dockerPeer;
        internal MonitorWindow(Options o,Mesh mesh) {
            Settings=o;Network=mesh;saved=o.Summary();
            if(Settings.PresentMon && !Tools.Has(Tools.Pm))Settings.PresentMon=false;
            Ui.Window(this,"Pulse  ·  System monitor");
            DoubleBuffered=true;
            ResizeRedraw=true;
            TopMost=o.Top;
            local=Ui.Button(this,"This PC",0,0,94,40,()=>Body.Mode(false));
            center=Ui.Button(this,"Command Center",0,0,147,40,()=>Body.Mode(true));
            optimize=Ui.Button(this,"Optimizer",0,0,103,40,OpenOptimizer,true);
            pause=Ui.Button(this,"Pause",0,0,72,40,Pause);
            setup=Ui.Button(this,"Settings",0,0,85,40,()=>Configure(0));
            Body=new Dashboard(o,mesh){OnGroup=()=>Configure(2),OnChange=Changed,OnDocker=OpenRemoteDocker};
            Controls.Add(Body);
            help=Ui.Button(this,"Help & sensors",0,0,133,36,()=>Configure(3));
            history=Ui.Button(this,"Game sessions",0,0,134,36,OpenSessions);
            docker=Ui.Button(this,"Docker",0,0,82,36,()=>{
                if(Settings.Center && Body.Detail!=null)OpenRemoteDocker(Body.Detail);
                else OpenDocker();
            });
            game=Ui.Button(this,"Game overlay",0,0,145,36,Toggle);
            customize=Ui.Button(this,"Customize",0,0,106,36,()=>Configure(1));
            MinimumSize=SizeFromClientSize(new Size(Ui.P(708),Ui.P(338)));
            var area=Screen.PrimaryScreen.WorkingArea;
            ClientSize=new Size(Math.Min(Ui.P(832),Math.Max(Ui.P(708),area.Width-Ui.P(40))),
                Math.Min(Ui.P(900),Math.Max(Ui.P(340),area.Height-Ui.P(83))));
            LayoutControls();
            seconds=o.Interval;
            timer.Tick+=(s,e)=>Tick();
            RefreshButtons();
            tips.SetToolTip(pause,"Freeze local readings and stop frame counting. Sharing remains connected.");
            tips.SetToolTip(customize,"Set automatic game detection, metrics, opacity, corner, display and size");
        }
        void LayoutControls() {
            if(customize==null)return;
            int w=Ui.D(ClientSize.Width),h=Ui.D(ClientSize.Height);
            int first=w>=786?167:135;
            local.Location=new Point(Ui.P(first),Ui.P(17));
            center.Location=new Point(Ui.P(first+98),Ui.P(17));
            optimize.Location=new Point(Ui.P(first+256),Ui.P(17));
            pause.Location=new Point(Ui.P(w-183),Ui.P(17));
            setup.Location=new Point(Ui.P(w-104),Ui.P(17));
            Body.SetBounds(Ui.P(18),Ui.P(72),ClientSize.Width-Ui.P(36),Math.Max(0,ClientSize.Height-Ui.P(134)));
            help.Location=new Point(Ui.P(18),Ui.P(h-49));
            bool compact=w<794;
            help.Text=compact?"Help":"Help & sensors";
            help.Width=Ui.P(compact?63:133);
            history.Location=new Point(Ui.P(compact?89:159),Ui.P(h-49));
            docker.Location=new Point(Ui.P(compact?231:301),Ui.P(h-49));
            game.Location=new Point(Ui.P(w-277),Ui.P(h-49));
            customize.Location=new Point(Ui.P(w-125),Ui.P(h-49));
        }
        protected override void OnResize(EventArgs e) {
            base.OnResize(e);
            if(WindowState!=FormWindowState.Minimized)LayoutControls();
        }
        protected override void OnPaint(PaintEventArgs e) {
            base.OnPaint(e);
            Graphics g=e.Graphics;
            Ui.Prepare(g);
            int w=Ui.D(ClientSize.Width),h=Ui.D(ClientSize.Height);
            Ui.Logo(g,19,19);
            Ui.Text(g,"Pulse",Ui.Ink,24,65,14,80,44,true);
            if(w>=786)Ui.Text(g,"2.1",Ui.Mint,11,128,24,35,22,true);
            if(w>=774) {
                Color color=paused?Ui.Gold:Body.Local==null?Ui.Muted:Ui.Mint;
                Ui.Dot(g,color,w-256,37,4);
                Ui.Text(g,paused?"Paused":Body.Local==null?"Waiting":"Live",color,13,w-244,16,59,42,true);
            }
            string status=paused?"Sampling paused":lastTime==default(DateTime)?"Starting sensors…":
                w<887?lastTime.ToString("HH:mm:ss")+"   ·   "+Settings.Interval+" s":
                "Updated "+lastTime.ToString("HH:mm:ss")+"    ·    "+Settings.Interval+" s interval";
            if(Body.Error!="")status=Body.Error;
            if(tracking!=null && tracking.Error!="")status="FPS unavailable   ·   See Customize";
            if(persistenceFailed)status="Could not save settings";
            int left=w<794?324:394;
            Ui.Text(g,status,Ui.Muted,13,left,h-49,w-left-284,36);
        }
        internal void Post(Action callback) {
            if(stop || !IsHandleCreated || IsDisposed)return;
            try {BeginInvoke(new Action(()=>{if(!stop && !IsDisposed)callback();}));}
            catch(InvalidOperationException){}
        }
        void MenuItem(string text,Action action) {
            menu.Items.Add(text,null,(s,e)=>action());
        }
        internal void Start(bool silent,bool login=false) {
            started=true;
            Activity.Add("Pulse","Pulse 2.1.5 started • "+(silent?"tray":login?"dashboard at login":"dashboard")+" • refresh every "+Settings.Interval+" s.");
            Activity.Flush();
            PrepareFps(Settings.PreparedProgram,false);
            hotkey=RegisterHotKey(Handle,HotId,0x4006,(uint)Keys.F10);
            if(hotkey)Shortcut="Ctrl + Shift + F10";
            else if(hotkey=RegisterHotKey(Handle,HotId,0x4006,(uint)Keys.F9))Shortcut="Ctrl + Shift + F9";
            tips.SetToolTip(game,Shortcut==""?"No global shortcut available":"Toggle with "+Shortcut);
            try {
                menu=new ContextMenuStrip();
                MenuItem("Open Pulse",Restore);
                MenuItem("This PC",()=>{Body.Mode(false);Restore();});
                MenuItem("Command Center",()=>{Body.Mode(true);Restore();});
                MenuItem("System optimizer",OpenOptimizer);
                MenuItem("Docker containers",OpenDocker);
                trayOverlay=new ToolStripMenuItem("Game overlay"+(Shortcut==""?"":"    "+Shortcut),null,(s,e)=>Toggle());
                menu.Items.Add(trayOverlay);
                MenuItem("Game sessions",OpenSessions);
                MenuItem("Settings",()=>Configure(0));
                MenuItem("Activity log",OpenActivity);
                MenuItem("Help and sensors",()=>Configure(3));
                menu.Items.Add(new ToolStripSeparator());
                MenuItem("Quit Pulse",Quit);
                tray=new Tray(Handle);
                tray.Check(Format.Now,silent,Activity);
            } catch(Exception) {
                if(tray!=null)tray.Dispose();
                tray=null;Activity.Add("Pulse","Tray setup failed. Opening dashboard.");
            }
            thread=new Thread(Sample){Name="Pulse sensor worker",IsBackground=true};
            thread.Start();
            timer.Start();
            if(!silent || tray==null)Restore();
        }
        void Sample() {
            Sampler source=null;
            try {
                while(!stop) {
                    double start=Format.Now;
                    Network.Reconnect();
                    if(!paused) {
                        Snapshot value=null;
                        string error="";
                        try {
                            if(source==null)source=new Sampler();
                            value=source.Sample();
                        } catch(Exception) {error="Sensors unavailable. Retrying…";}
                        lock(gate) {
                            if(!paused && !stop) {
                                latest=value;lastSample=Format.Now;failure=error;
                                Network.Publish(latest,seconds,false);
                                if(Interlocked.Exchange(ref pending,1)==0)Post(Receive);
                            }
                        }
                        GameHistory.Sample(value,Post);
                    } else if(GameHistory.Current==null) {
                        GameHistory.CloseSampler();
                    }
                    int delay=(int)(Math.Max(.2,seconds-(Format.Now-start))*1000);
                    if(!stop)wake.WaitOne(delay);
                }
            } finally {
                GameHistory.CloseSampler();
                try {if(source!=null)source.Dispose();} catch(Exception) {}
            }
        }
        int missingCpu;
        internal string DriverFile,DriverError;
        internal bool CheckingDriver;
        internal void PrepareDriver() {
            if(CheckingDriver || PawnInstaller.ServiceState("PawnIO")!=0)return;
            CheckingDriver=true;
            DriverFile=DriverError=null;
            Activity.Add("Sensors","Checking for a verified PawnIO 2.2.0 installer.");
            ThreadPool.QueueUserWorkItem(_=>{
                string file=null,error=null;
                try {
                    file=PawnInstaller.Prepare(()=>Post(()=>Activity.Add("Sensors","Downloading PawnIO 2.2.0 from the official GitHub release.")));
                } catch(System.Net.WebException) {
                    error="Cannot reach GitHub. Check your connection or use the offline installer.";
                } catch(InvalidDataException) {
                    error="PawnIO download failed verification. Installation blocked.";
                } catch(Exception) {
                    error="Cannot save or verify PawnIO. Check your local profile or use the offline installer.";
                }
                Post(()=>{
                    DriverFile=file;DriverError=error;CheckingDriver=false;
                    Activity.Add("Sensors",error??"PawnIO installer verified. Choose Install driver in Help & sensors.");
                });
            });
        }
        void Receive() {
            lock(gate) {
                Interlocked.Exchange(ref pending,0);
                Body.Local=latest;
                Body.Error=failure;
            }
            if(!paused)Body.History.Add(Body.Local);
            var cpu=Body.Local==null?null:Body.Local.cpu;
            if(!paused && !CheckingDriver && DriverFile==null && DriverError==null && missingCpu<3) {
                missingCpu=cpu==null || cpu.temp.HasValue?0:missingCpu+1;
                if(missingCpu==3 && PawnInstaller.Needed(cpu,missingCpu,PawnInstaller.ServiceState("PawnIO")))PrepareDriver();
            }
            lastTime=DateTime.Now;
            if(Visible && WindowState!=FormWindowState.Minimized){Body.Invalidate();Invalidate();}
            RefreshOverlay();
        }
        CancellationTokenSource dockerCheck;
        double nextDocker;
        void WatchDocker() {
            int count=Network.AlertCount;
            center.Text=count==0?"Command Center":"Command Center ("+count+")";
            center.Accent=count==0?Ui.Mint:Ui.Gold;
            if(paused || !Network.Active || !Network.ShareDocker) {
                if(dockerCheck!=null)dockerCheck.Cancel();
                nextDocker=0;
                return;
            }
            var me=Network.Me;
            if(me==null || dockerCheck!=null || Format.Now<nextDocker)return;
            var check=dockerCheck=new CancellationTokenSource();
            ThreadPool.QueueUserWorkItem(_=>{
                DockerReport report;
                try {
                    bool partial;
                    var rows=DockerMonitor.Read(cmd=>DockerMonitor.Query(cmd,check.Token),out partial);
                    DockerMonitor.AddSizes(rows,cmd=>DockerMonitor.Query(cmd,check.Token));
                    report=DockerReport.FromLocal(rows,partial);
                } catch(Exception) {report=DockerReport.FromLocal(null,false);}
                Post(()=>{
                    if(!check.IsCancellationRequested) {
                        Network.PublishDocker(me.id,report);
                        nextDocker=Format.Now+5;
                    }
                    check.Dispose();dockerCheck=null;
                });
            });
        }
        void Tick() {
            if(exiting)return;
            WatchDocker();
            if(tray!=null && tray.Check(Format.Now,!Visible,Activity))Restore();
            var sample=Body.Local;
            string state=sample==null?"Waiting for readings.":"Temperature coverage • CPU "+
                (sample.cpu.temp.HasValue?"1":"0")+"/1, GPU "+sample.gpus.Count(g=>g.temp.HasValue)+"/"+sample.gpus.Length+
                ", drives "+sample.drives.Count(d=>d.temp.HasValue)+"/"+sample.drives.Length+".";
            if(state!=sensorState){Activity.Add("Sensors",state);sensorState=state;}
            if(lastSharing!=Network.Active) {
                if(Network.Active || lastSharing==true)
                    Activity.Add("Command Center",Network.Active?"Sharing started.":"Sharing stopped.");
                lastSharing=Network.Active;
            }
            Activity.Flush();
            if(Settings.RecordGames || (prepared!=null && overlay!=null) ||
                (Settings.AutoOverlay && (overlay==null || autoGame!=null)))
                focusedGame=gameFocus.Observe(GameWindow.Read(Settings,prepared==null?0:prepared.FreshPid),Format.Now);
            else focusedGame=gameFocus.Observe(null,Format.Now);
            if(Settings.AutoOverlay)FollowGame(focusedGame);
            if(Settings.RecordGames) {
                var prior=GameHistory.Current;
                GameHistory.Observe(focusedGame);
                var current=GameHistory.Current;
                if(prior!=current) {
                    if(prior!=null)Finished(prior);
                    if(current!=null)Activity.Add("Game sessions","Recording "+current.Name+" (PID "+current.Pid+").");
                }
            }
            UpdateCounter();
            timer.Interval=tracking!=null?333:gameFocus.Pending?700:1000;
            int recovered=(tracking==null?0:tracking.TakeRecovered())+(prepared==null?0:prepared.TakeRecovered());
            if(recovered>0)Activity.Add("FPS","Cleared "+recovered+" abandoned Pulse trace(s) before capture.");
            string source=tracking!=null?tracking.Source:UsingPrepared?"Prepared capture":"";
            if(source!=lastSource) {
                if(source!="" && lastSource!="")Activity.Add("FPS","Capture changed from "+lastSource+" to "+source+".");
                lastSource=source;
            }
            int fps=ReadFps();
            GameHistory.Fps=focusedGame!=null?fps:0;
            string target=fps<=0?"":focusedGame==null?"Active window":focusedGame.Name;
            int activePid=fps>0 && focusedGame!=null?focusedGame.Pid:0;
            if(fpsTarget!=target || activePid!=fpsPid) {
                Activity.Add("FPS",target==""?"Frame readings stopped.":target+" • first reading "+fps+" FPS.");
                fpsTarget=target;fpsPid=activePid;fpsStarted=Format.Now;sustained=false;
            } else if(activePid>0 && !sustained && Format.Now-fpsStarted>=30) {
                sustained=true;
                Activity.Add("FPS","Receiving frames for 30 seconds • current reading "+fps+" FPS.");
            }
            if(!paused && Body.Local!=null && Format.Now-Volatile.Read(ref lastSample)>seconds*3+3) {
                Body.Local=null;
                Body.Error="Waiting for a fresh sample…";
                Body.Invalidate();Invalidate();
                RefreshOverlay();
            }
            if(Visible && Settings.Center && (paused || seconds>1))Body.Invalidate();
            if(tracking!=null) {
                RefreshOverlay();
                if(tracking.Error!="" && Visible)Invalidate();
            }
            else if(prepared!=null && overlay!=null)RefreshOverlay();
            string issue=prepared!=null && prepared.Error!=""?prepared.Error:tracking==null?"":tracking.Error;
            if(issue!=lastFpsError) {
                lastFpsError=issue;
                if(issue!="")Activity.Add("FPS",issue.IndexOf("blocked",StringComparison.OrdinalIgnoreCase)>=0 ||
                    issue.IndexOf("denied",StringComparison.OrdinalIgnoreCase)>=0?
                    "Windows blocked the frame trace.":"FPS capture reported an error. See Game overlay settings.");
            }
        }
        void Pause() {
            lock(gate) {
                Body.Paused=paused=!paused;
                Network.Publish(latest,seconds,paused);
            }
            wake.Set();
            Activity.Add("Pulse",paused?"Monitoring paused.":"Monitoring resumed.");
            if(containers!=null && !containers.IsDisposed)containers.SetPaused(paused);
            RebuildCounter();
            RefreshButtons();
            Invalidate(true);
        }
        void UpdateCounter(bool restart=false) {
            bool visible=overlay!=null && Settings.Has(0);
            bool recording=Settings.RecordGames && focusedGame!=null && GameHistory.Current!=null;
            bool needed=!paused && (visible || recording);
            int selected=needed && UsingPrepared?focusedGame.Pid:0;
            bool fallback=capturePolicy.NeedFallback(selected,selected!=0 && prepared.ValueFor(selected)>0,
                selected!=0 && prepared.Error!="",Format.Now);
            bool requested=needed && (selected==0 || fallback);
            int pid=selected!=0?selected:autoGame!=null?autoGame.Pid:recording?focusedGame.Pid:0;
            if(!restart && requested==trackingRequested && (!requested || (trackingPid==pid && fallback==directFallback)))return;
            if(fallback && !directFallback)Activity.Add("FPS","Prepared frames unavailable. Trying DirectX for the focused game.");
            if(!fallback && directFallback && selected!=0)Activity.Add("FPS","Prepared frame readings resumed.");
            directFallback=fallback;
            trackingRequested=requested;
            trackingPid=pid;
            if(tracking!=null) {
                var previous=tracking;tracking=null;
                previous.Dispose();
            }
            if(requested)tracking=new Tracking(!fallback && Settings.PresentMon,pid,fallback);
            timer.Interval=tracking!=null?333:1000;
            RefreshOverlay();
        }
        void RebuildCounter(){UpdateCounter(true);}
        bool UsingPrepared {get{return prepared!=null && focusedGame!=null &&
            String.Equals(focusedGame.Name,Settings.PreparedProgram,StringComparison.OrdinalIgnoreCase);}}
        int ReadFps() {
            if(paused)return 0;
            if(UsingPrepared) {
                int fps=prepared.ValueFor(focusedGame.Pid);
                if(fps>0 || !directFallback || trackingPid!=focusedGame.Pid)return fps;
            }
            return tracking==null?0:tracking.Value;
        }
        internal void PrepareFps(string program,bool save=true) {
            if(prepared!=null) {
                prepared.Dispose();prepared=null;
                Activity.Add("FPS","Prepared capture stopped.");
            }
            Settings.PreparedProgram=program;
            if(Options.ValidPrepared(program) && Tools.Has(Tools.Pm)) {
                prepared=new Tracking(program);
                Activity.Add("FPS","Preparing capture for the selected game.");
            } else if(Options.ValidPrepared(program)) {
                Activity.Add("FPS","Prepared capture needs the verified offline kit.");
            }
            if(save)Apply(true);
        }
        internal string CounterStatus {
            get {
                if(!Settings.Has(0))return "Select FPS to count frames.";
                if(paused)return "Frame counting is paused.";
                if(directFallback && tracking!=null) {
                    if(tracking.Value>0)return tracking.Value+" FPS • DirectX fallback";
                    return tracking.Error!=""?tracking.Error:"Waiting for game frames. If blocked, restart capture before launching.";
                }
                if(prepared!=null && prepared.Error!="")return prepared.Error;
                if(UsingPrepared)return ReadFps()>0?ReadFps()+" FPS":"Waiting for prepared capture frames.";
                if(tracking==null)return Settings.AutoOverlay?"Auto is ready. Focus a game to start counting frames.":
                    "Show the overlay to start counting frames.";
                if(tracking.Error!="")return tracking.Error;
                return tracking.Value==0?"Focus a game. No recent frames means a dash.":tracking.Value+" FPS";
            }
        }
        void RefreshOverlay() {
            if(overlay==null)return;
            int fps=Settings.Has(0)?ReadFps():0;
            overlay.RefreshData(Settings,Body.Local,fps,paused,autoGame);
            string text=!Settings.Has(0)?"Overlay on":fps>0?fps+" FPS  ·  On":"FPS —  ·  On";
            if(game.Text!=text)game.Text=text;
        }
        internal void Toggle() {
            if(overlay!=null) {
                dismissed=autoGame;
                Display(false,null);
            } else {
                dismissed=null;
                Display(true,Settings.AutoOverlay?GameWindow.Read(Settings,prepared==null?0:prepared.FreshPid):null);
            }
        }
        internal void FollowGame(GameWindow current) {
            // Manual strips remain visible until the user turns them off.
            if(!Settings.AutoOverlay || (overlay!=null && autoGame==null))return;
            if(current==null || current.Same(dismissed)) {
                if(autoGame!=null)Display(false,null);
                return;
            }
            dismissed=null;
            if(current.Same(autoGame)) {
                bool moved=current.ScreenBounds!=autoGame.ScreenBounds;
                autoGame=current;
                if(moved)RefreshOverlay();
                return;
            }
            Display(true,current);
        }
        internal void AutoChanged() {
            dismissed=null;
            if(!Settings.AutoOverlay && autoGame!=null)Display(false,null);
            Changed();
        }
        void Finished(GameSession session) {
            Activity.Add("Game sessions","Finished "+session.Name+" • "+(int)(Format.Now-session.Start)+" s • "+session.Samples.Count+" samples retained.");
        }
        internal void RecordGames(bool enabled) {
            Settings.RecordGames=enabled;
            Activity.Add("Game sessions",enabled?"Recording enabled.":"Recording disabled.");
            if(!enabled && GameHistory.Current!=null) {
                Finished(GameHistory.Current);
                GameHistory.Stop();
            }
            UpdateCounter();
            wake.Set();
            Changed();
        }
        internal void OpenSessions() {
            Restore();
            if(sessions==null || sessions.IsDisposed){
                sessions=new SessionsWindow(this);
                ShowChild(sessions);
            }
            sessions.Activate();
        }
        internal void OpenActivity() {
            Restore();
            if(activityWindow==null || activityWindow.IsDisposed) {
                activityWindow=new ActivityWindow(Activity);
                ShowChild(activityWindow);
            }
            activityWindow.Activate();
        }
        void Display(bool show,GameWindow current) {
            if(show!=(overlay!=null))Activity.Add("Overlay",show?(current==null?"Overlay shown manually.":"Overlay shown for "+current.Name+"."):"Overlay hidden.");
            autoGame=current;
            if(show && overlay==null) {
                overlay=new Overlay();
                RebuildCounter();
                overlay.Show();
            } else if(!show && overlay!=null) {
                overlay.Dispose();overlay=null;
                RebuildCounter();
            } else if(show)UpdateCounter();
            RefreshButtons();
            Invalidate();
        }
        internal void Restore() {
            if(!Visible){if(started)Activity.Add("Pulse","Dashboard opened.");Show();}
            if(WindowState==FormWindowState.Minimized)WindowState=FormWindowState.Normal;
            // A launcher can request SW_HIDE for the first native ShowWindow call.
            if(!IsWindowVisible(Handle))ShowWindow(Handle,5);
            Activate();
            Body.Invalidate();Invalidate();
        }
        void ShowChild(Form window) {
            var area=Screen.FromControl(this).WorkingArea;
            window.StartPosition=FormStartPosition.Manual;
            window.Location=new Point(Math.Max(area.Left,Math.Min(area.Right-window.Width,Left+(Width-window.Width)/2)),
                Math.Max(area.Top,Math.Min(area.Bottom-window.Height,Top+(Height-window.Height)/2)));
            window.Show(this);
        }
        void OpenRemoteDocker(string id) {
            if(remoteDocker!=null && !remoteDocker.IsDisposed && dockerPeer!=id)remoteDocker.Close();
            if(remoteDocker==null || remoteDocker.IsDisposed) {
                dockerPeer=id;
                remoteDocker=new DockerWindow(false,remote:()=>Network.Overview().FirstOrDefault(v=>v.Peer.id==id));
                ShowChild(remoteDocker);
            }
            if(remoteDocker.WindowState==FormWindowState.Minimized)remoteDocker.WindowState=FormWindowState.Normal;
            remoteDocker.Activate();
        }
        void OpenDocker() {
            Restore();
            if(containers==null || containers.IsDisposed) {
                containers=new DockerWindow(paused);
                ShowChild(containers);
            }
            if(containers.WindowState==FormWindowState.Minimized)containers.WindowState=FormWindowState.Normal;
            containers.Activate();
        }
        void OpenOptimizer() {
            Restore();
            if(optimizer==null || optimizer.IsDisposed) {
                optimizer=new Optimizer(Activity);ShowChild(optimizer);
            }
            if(optimizer.WindowState==FormWindowState.Minimized)optimizer.WindowState=FormWindowState.Normal;
            optimizer.Activate();
        }
        void Configure(int page) {
            Restore();
            if(preferences==null || preferences.IsDisposed) {
                preferences=new Preferences(this,page);
                ShowChild(preferences);
            } else preferences.SelectPage(page);
            if(preferences.WindowState==FormWindowState.Minimized)preferences.WindowState=FormWindowState.Normal;
            preferences.Activate();
        }
        void RefreshButtons() {
            local.Selected=!Settings.Center;center.Selected=Settings.Center;
            game.Selected=ShowingOverlay;
            if(!ShowingOverlay)game.Text="Game overlay";
            if(trayOverlay!=null)trayOverlay.Checked=ShowingOverlay;
            pause.Text=paused?"Resume":"Pause";
            pause.Selected=paused;
        }
        internal void Changed() {Apply(false);}
        internal void Apply(bool newCounter) {
            if(seconds!=Settings.Interval){seconds=Settings.Interval;wake.Set();}
            TopMost=Settings.Top;
            if(sessions!=null && !sessions.IsDisposed)sessions.UnitsChanged();
            if(newCounter)RebuildCounter();else RefreshOverlay();
            RefreshButtons();Invalidate(true);
            try {
                Settings.Save();persistenceFailed=false;
                var current=Settings.Summary();
                foreach(var pair in current)if(saved[pair.Key]!=pair.Value)
                    Activity.Add("Settings",pair.Key+" • "+pair.Value);
                saved=current;
            }
            catch(Exception){persistenceFailed=true;Activity.Add("Settings","Could not save preferences.");}
        }
        protected override void WndProc(ref Message m) {
            if(tray!=null && !exiting) {
                if(Tray.Restart!=0 && m.Msg==Tray.Restart)tray.Reset();
                if(m.Msg==Tray.Callback && m.WParam.ToInt64()==1) {
                    if(m.LParam.ToInt64()==0x202)Restore();
                    else if(m.LParam.ToInt64()==0x205) {
                        Tray.SetForegroundWindow(Handle);
                        menu.Show(Cursor.Position);
                    }
                    return;
                }
            }
            if(m.Msg==0x312 && m.WParam.ToInt32()==HotId && !exiting) {Toggle();return;}
            if(m.Msg==0x7e && overlay!=null)Post(RefreshOverlay);
            base.WndProc(ref m);
        }
        protected override bool ProcessCmdKey(ref Message msg,Keys keyData) {
            if(keyData==(Keys.Control|Keys.Q)){Quit();return true;}
            if(keyData==(Keys.Control|Keys.O)){Toggle();return true;}
            if(keyData==Keys.F1){Configure(3);return true;}
            if(keyData==Keys.Escape && Body.Detail!=null){Body.Mode(true);return true;}
            return base.ProcessCmdKey(ref msg,keyData);
        }
        protected override void OnFormClosing(FormClosingEventArgs e) {
            if(!exiting && e.CloseReason==CloseReason.UserClosing && tray!=null && !Settings.ExitOnClose) {
                e.Cancel=true;
                if(optimizer!=null && !optimizer.IsDisposed) {
                    optimizer.Close();
                    if(!optimizer.IsDisposed)return;
                }
                if(preferences!=null && !preferences.IsDisposed) {
                    preferences.Close();
                    if(!preferences.IsDisposed)return;
                }
                if(sessions!=null && !sessions.IsDisposed)sessions.Close();
                if(containers!=null && !containers.IsDisposed)containers.Close();
                if(remoteDocker!=null && !remoteDocker.IsDisposed)remoteDocker.Close();
                if(activityWindow!=null && !activityWindow.IsDisposed)activityWindow.Close();
                Activity.Add("Pulse","Dashboard hidden. Background monitoring continues.");
                Hide();
                BufferedGraphicsManager.Current.Invalidate();
                return;
            }
            base.OnFormClosing(e);
            if(!e.Cancel)Shutdown();
        }
        internal void Quit() {exiting=true;Close();}
        internal void Shutdown() {
            if(disposed)return;
            disposed=exiting=stop=true;
            if(dockerCheck!=null)dockerCheck.Cancel();
            if(started && GameHistory.Current!=null)Finished(GameHistory.Current);
            if(started){Activity.Add("Pulse","Quit.");Activity.Flush(true);}
            timer.Stop();timer.Dispose();
            if(started && hotkey && IsHandleCreated)UnregisterHotKey(Handle,HotId);
            if(tray!=null)tray.Dispose();
            if(menu!=null)menu.Dispose();
            if(overlay!=null)overlay.Dispose();
            if(tracking!=null)tracking.Dispose();
            if(prepared!=null)prepared.Dispose();
            tips.Dispose();wake.Set();
            Network.Dispose();
            if(thread==null || thread.Join(1600))wake.Dispose();
        }
        protected override void Dispose(bool disposing) {
            if(disposing)Shutdown();
            base.Dispose(disposing);
        }
    }
}
