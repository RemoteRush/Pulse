using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

namespace PulseLite {
    // Exercise a real foreground window in a disposable game library. The fixture
    // and all Pulse profiles are test-only. No other applications are touched.
    static class GameProbe {
        [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
        [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point point);
        static void Check(bool value,string reason) {
            if(!value)throw new Exception(reason);
        }
        static void Fixture() {
            using(var form=new Form{FormBorderStyle=FormBorderStyle.None,StartPosition=FormStartPosition.Manual,
                Bounds=new Rectangle(Screen.PrimaryScreen.Bounds.Location,new Size(Ui.P(465),Ui.P(88))),
                BackColor=Ui.Panel,Text="Pulse game test"})
            using(var timer=new System.Windows.Forms.Timer{Interval=35000}) {
                Ui.Caption(form,"Pulse  ·  Testing game detection",14,38,414,30);
                form.Shown+=(s,e)=>{
                    timer.Tick+=(a,b)=>form.Close();
                    timer.Start();
                    Console.WriteLine(form.Handle.ToInt64());
                    Console.Out.Flush();
                    ThreadPool.QueueUserWorkItem(_=>{
                        Console.ReadLine();
                        try {form.BeginInvoke(new Action(form.Close));}catch(InvalidOperationException){}
                    });
                };
                Application.Run(form);
            }
        }
        [STAThread]
        static void Main(string[] args) {
            SetProcessDPIAware();
            Application.EnableVisualStyles();
            Ui.Initialize();
            if(args[0]=="--fixture"){Fixture();return;}
            Store.Root=Directory.CreateDirectory(Path.Combine(args[0],"games-"+Guid.NewGuid().ToString("N"))).FullName;
            string dir=Directory.CreateDirectory(Path.Combine(Store.Root,"steamapps","common","Example")).FullName;
            string exe=Path.Combine(dir,"ArenaProbe.exe");
            File.Copy(Application.ExecutablePath,exe);
            var o=new Options{Metrics=2};
            using(var mesh=new Mesh())
            using(var main=new MonitorWindow(o,mesh))
            using(var proc=Process.Start(new ProcessStartInfo(exe,"--fixture"){UseShellExecute=false,CreateNoWindow=true,
                RedirectStandardInput=true,RedirectStandardOutput=true})) {
                try {
                    var handle=new IntPtr(Int64.Parse(proc.StandardOutput.ReadLine()));
                    for(int i=0;i<1400 && GetForegroundWindow()!=handle;i++)Thread.Sleep(20);
                    Check(GetForegroundWindow()==handle,"The test game did not get focus.");
                    Thread.Sleep(800);
                    var game=GameWindow.Read(o);
                    Check(game!=null && game.Pid==proc.Id,"No automatic windowed game detection");
                    main.FollowGame(game);
                    Application.DoEvents();
                    Check(main.ShowingOverlay && !main.Visible,"Automatic overlay from tray");
                    Check(GetForegroundWindow()==handle,"Overlay took keyboard focus");
                    Overlay strip=null;
                    foreach(Form f in Application.OpenForms)if(f is Overlay)strip=(Overlay)f;
                    Check(strip!=null,"Overlay not found");
                    var b=game.ScreenBounds;
                    Check(strip.Left==b.Left+Ui.P(2) && strip.Top==b.Top+Ui.P(2),"Incorrect top left");
                    Check(strip.Height==(int)Math.Ceiling(28*.85f*Ui.Scale),"Incorrect compact height");
                    Check(WindowFromPoint(new Point(strip.Left+5,strip.Top+6))==handle,"Overlay took mouse input");
                    o.Corner=3;main.Changed();
                    Check(strip.Right==b.Right-Ui.P(2) && strip.Bottom==b.Bottom-Ui.P(2),"Incorrect bottom right");
                    main.FollowGame(null);
                    Check(!main.ShowingOverlay,"Switch away");
                    main.FollowGame(game);
                    main.Toggle();main.FollowGame(null);main.FollowGame(game);
                    Check(!main.ShowingOverlay,"Dismissal ignored");
                    main.Toggle();
                    Check(main.ShowingOverlay,"Shortcut restore");
                    o.AutoOverlay=false;main.AutoChanged();
                    Check(!main.ShowingOverlay,"Disable automatic overlay");
                    main.Toggle();main.FollowGame(null);
                    Check(main.ShowingOverlay,"Manual allowed when disabled");
                    main.Toggle();
                    o.AutoOverlay=true;main.AutoChanged();
                    o.SetGame("ArenaProbe.exe",false);
                    Check(GameWindow.Read(o)==null,"Exclusion");
                    o.SetGame("ArenaProbe.exe",true);
                    main.FollowGame(GameWindow.Read(o));
                    Check(main.ShowingOverlay,"Restore");
                } finally {
                    if(!proc.HasExited){proc.StandardInput.WriteLine();proc.StandardInput.Close();}
                    proc.WaitForExit(2500);
                }
                main.FollowGame(GameWindow.Read(o));
                Check(!main.ShowingOverlay,"Overlay remained after the game exited");
                main.Shutdown();
            }
            Ui.Release();
            Console.WriteLine("PASS foreground game detection, focus, click-through, tight corners, manual override, auto off and exit");
        }
    }
}
