using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows.Forms;
namespace PulseLite {
    static class Endurance {
        [DllImport("user32.dll")]static extern uint GetGuiResources(IntPtr handle,int kind);
        static int[] Count(Process p) {
            GC.Collect();GC.WaitForPendingFinalizers();GC.Collect();
            p.Refresh();
            var stats=new[]{(int)GetGuiResources(p.Handle,0),(int)GetGuiResources(p.Handle,1),p.HandleCount,
                (int)(GC.GetTotalMemory(false)/1024),(int)(p.PrivateMemorySize64/1024)};
            Console.WriteLine("GDI={0} User={1} Handles={2} Managed={3} KiB Private={4} KiB",stats[0],stats[1],stats[2],stats[3],stats[4]);
            return stats;
        }
        [STAThread]
        static int Main(string[] args) {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Ui.Initialize();
            Store.Root=Directory.CreateDirectory(Path.Combine(args[0],"cycles-"+Guid.NewGuid().ToString("N"))).FullName;
            var o=new Options();
            int[] first=null,last=null;
            using(var process=Process.GetCurrentProcess())
            using(App.Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath))
            using(var mesh=new Mesh())
            using(var main=new MonitorWindow(o,mesh))
            using(var image=new Bitmap(850,850)) {
                var h=main.Handle;
                h=main.Body.Handle;
                var s=new Snapshot{cpu=new Device{id="cpu",name="Processor",load=25,temp=40},
                    gpus=new[]{new Device{id="gpu0",name="Graphics",load=32,temp=45}},
                    drives=new[]{new Device{id="drive0",name="SSD",load=3,temp=41,
                        volumes=new[]{new Volume{label="C:",total=1000000000,used=300000000,percent=30}}}},
                    ram=new Memory{total=16384,used=4096,load=25}};
                main.Body.Local=s;
                main.Body.Size=image.Size;
                for(int pass=0;pass<=4;pass++) {
                    for(int i=0;i<120;i++) {
                        s.cpu.load=i%98;
                        s.gpus[0].load=(i*13)%100;
                        main.Body.History.Add(s);
                        o.Closed=i%7==0?4:0;
                        main.Body.DrawToBitmap(image,new Rectangle(Point.Empty,image.Size));
                        using(var g=Graphics.FromImage(image))new Strip(o,s,144+i%5,false,850).Paint(g);
                        if(i%24==0) {
                            using(var dialog=new Preferences(main,0)) {
                                h=dialog.Handle;
                                dialog.SelectPage(1);
                                dialog.SelectPage(3);
                                dialog.SelectPage(0);
                            }
                            using(var dialog=new Optimizer())h=dialog.Handle;
                            using(var bar=new Overlay()){bar.RefreshData(o,s,i,false);h=bar.Handle;}
                            Application.DoEvents();
                        }
                    }
                    last=Count(process);
                    if(first==null)first=last;
                }
            }
            Ui.Release();
            if(last[0]>first[0]+10 || last[1]>first[1]+10 || last[2]>first[2]+18 || last[3]>first[3]+1024)return 1;
            Console.WriteLine("PASS 600 renders and 25 dialog cycles within handle and memory bounds");
            return 0;
        }
    }
}
