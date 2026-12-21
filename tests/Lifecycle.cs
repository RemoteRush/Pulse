using System;
using System.Threading;
using System.Windows.Forms;
using System.IO;
using System.Drawing;
using System.Runtime.InteropServices;
namespace PulseLite {
    static class Lifecycle {
        [DllImport("user32.dll")]static extern bool IsWindowVisible(IntPtr handle);
        [STAThread]
        static int Main(string[] args) {
            int code=1;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Ui.Initialize();
            Store.Root=Directory.CreateDirectory(Path.Combine(args[0],"lifecycle-"+Guid.NewGuid().ToString("N"))).FullName;
            using(App.Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath))
            using(var mesh=new Mesh())
            using(var main=new MonitorWindow(new Options(),mesh))
            using(var context=new ResidentContext(main))
            using(var signal=new AutoResetEvent(false))
            using(var test=new System.Windows.Forms.Timer{Interval=420}) {
                var h=main.Handle;
                Action<string> report=step=>Console.WriteLine("{0} logical={1} native={2} placed={3} state={4} sample={5}",
                    step,main.Visible,IsWindowVisible(main.Handle),Screen.FromControl(main).WorkingArea.IntersectsWith(main.Bounds),
                    main.WindowState,main.Body.Local!=null);
                var registered=ThreadPool.RegisterWaitForSingleObject(signal,(state,timeout)=>main.Post(main.Restore),
                    null,Timeout.Infinite,false);
                int round=0;
                try {
                    main.Start(true);
                    if(!System.Linq.Enumerable.Any(main.Activity.Entries,row=>row.Contains("Tray icon registered")))return 9;
                    test.Tick+=(s,e)=>{
                        round++;
                        report("step "+round);
                        switch(round) {
                            case 1:
                                if(main.Visible || IsWindowVisible(h)){code=2;main.Quit();return;}
                                signal.Set();break;
                            case 3:
                                if(!main.Visible || !IsWindowVisible(main.Handle)){code=3;main.Quit();return;}
                                main.Close();break;
                            case 4:
                                if(main.IsDisposed || main.Visible){code=4;main.Quit();return;}
                                signal.Set();break;
                            case 6:
                                if(!main.Visible || !IsWindowVisible(main.Handle)){code=5;main.Quit();return;}
                                main.Settings.Metrics=2;
                                main.Toggle();
                                if(!main.ShowingOverlay){code=6;main.Quit();return;}
                                main.Toggle();
                                main.WindowState=FormWindowState.Minimized;
                                signal.Set();break;
                            case 8:
                                code=main.Visible && IsWindowVisible(main.Handle) && main.WindowState!=FormWindowState.Minimized &&
                                    main.Body.Local!=null && !main.ShowingOverlay?0:7;
                                main.Quit();break;
                        }
                    };
                    test.Start();
                    Application.Run(context);
                }finally{registered.Unregister(null);main.Shutdown();}
            }
            Ui.Release();
            Console.WriteLine("Lifecycle result "+code);
            return code;
        }
    }
}
