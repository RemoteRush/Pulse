using System;
using System.IO;
using System.Linq;
using System.Drawing;
using System.Drawing.Imaging;
using System.Windows.Forms;
namespace PulseLite {
    static class Smoke {
        static void WaitFor(Func<bool> ready) {
            var timeout=System.Diagnostics.Stopwatch.StartNew();
            while(!ready()) {
                if(timeout.ElapsedMilliseconds>3000)throw new Exception("Docker view did not update");
                Application.DoEvents();
                System.Threading.Thread.Sleep(10);
            }
        }
        static void DockerView() {
            bool offline=true;
            using(var view=new DockerWindow(false,(command,cancel)=>{
                if(offline)throw new IOException();
                if(command.Contains("--size"))return "1|820MB (virtual 1.2GB)\n2|1.2GB (virtual 2GB)\n3|0B (virtual 200MB)";
                return command.StartsWith("ps ")?
                    "1|web|running|Up 8 hours (healthy)|nginx:stable\n2|cache|running|Up 1 min (unhealthy)|redis:7\n3|jobs|exited|Exited (0) 1 hour ago|worker:2":
                    "1|1.45%|30MiB / 8GiB|2MB / 7MB|0B / 1MB\n2|12.3%|146MiB / 8GiB|4MB / 1MB|1MB / 3MB";
            })) {
                view.StartPosition=FormStartPosition.Manual;
                view.ShowInTaskbar=false;
                view.Location=new Point(-10000,-10000);
                view.Show();
                var grid=view.Controls.OfType<DataGridView>().Single();
                var search=view.Controls.OfType<TextBox>().Single();
                WaitFor(()=>view.Controls.OfType<Label>().Any(l=>l.Text=="Docker unavailable"));
                offline=false;
                view.SetPaused(false);
                WaitFor(()=>view.Controls.OfType<Label>().Any(l=>l.Text.Contains("3 total")));
                view.SortBy(2);
                if((string)grid.Rows[0].Cells[0].Value!="cache")throw new Exception("CPU descending");
                view.SortBy(2);
                if((string)grid.Rows[0].Cells[0].Value!="web")throw new Exception("CPU ascending");
                view.SortBy(4);
                if((string)grid.Rows[0].Cells[4].Value!="1.2GB")throw new Exception("Writable space");
                Render(view,"docker");
                view.SetPaused(true);
                search.Text="NGINX";
                if(grid.Rows.Count!=1 || (string)grid.Rows[0].Cells[0].Value!="web")
                    throw new Exception("Docker filter failed");
                Console.WriteLine("PASS Docker outage, recovery and image filter");
            }
            var peer=new View{Peer=new Member{name="Mint"},Seen=Format.Now,Data=Fixture(),
                Docker=new DockerReport{Available=true,Total=2,Rows=new[]{
                    new DockerRow{Id="123456789abc",Name="web",State="running",Status="Up 8 hours (healthy)",
                        Cpu="1.45%",Memory="30MiB / 8GiB",Network="2MB / 7MB",Disk="0B / 1MB",Image="nginx:stable"},
                    new DockerRow{Id="abcdef123456",Name="worker",State="exited",Status="Exited (0) 1 hour ago",Image="worker:2"}
                }}};
            bool local=false;
            using(var view=new DockerWindow(false,(cmd,token)=>{local=true;return "";},()=>peer)) {
                view.StartPosition=FormStartPosition.Manual;
                view.ShowInTaskbar=false;
                view.Location=new Point(-10000,-10000);
                view.Show();
                var grid=view.Controls.OfType<DataGridView>().Single();
                WaitFor(()=>grid.Rows.Count==2);
                view.SortBy(5);
                Render(view,"remote-docker");
                peer.Seen=Format.Now-13;
                WaitFor(()=>grid.Rows.Count==0);
                if(local)throw new Exception("Remote view called local Docker");
                Console.WriteLine("PASS remote Docker display and offline clearing without local Docker");
            }
        }
        internal static Snapshot Fixture() {
            var sample=new Snapshot{
                cpu=new Device{id="cpu",name="AMD Ryzen 7 9800X3D 8-Core Processor",load=11,temp=43},
                gpus=new []{new Device{id="amd1",name="AMD Radeon RX 7900 XTX",load=18,temp=41},
                    new Device{id="amd2",name="AMD Radeon(TM) Graphics",load=0,temp=37}},
                ram=new Memory{load=25,used=16260735488,total=66156904448},
                drives=new Device[3]
            };
            string[] names={"Samsung SSD 990 PRO 1TB","SSD 4TB","SPCC M.2 PCIe SSD"};
            double[] sizes={1,4,1},percent={20,69,46};
            for(int i=0;i<3;i++) {
                long total=(long)(sizes[i]*1e12);
                sample.drives[i]=new Device{id="PhysicalDrive"+i,name=names[i],temp=42-i,load=i+2,read=183000,
                    write=13400352,volumes=new[]{new Volume{label=((char)('C'+i))+":",used=(long)(total*percent[i]/100),
                    total=total,percent=percent[i]}}};
            }
            return sample;
        }
        static void BuildControls(Control parent) {
            var handle=parent.Handle;
            parent.PerformLayout();
            foreach(Control child in parent.Controls)BuildControls(child);
        }
        internal static void Render(Control window,string file) {
            BuildControls(window);
            using(var b=new Bitmap(window.Width,window.Height)) {
                window.DrawToBitmap(b,new Rectangle(0,0,window.Width,window.Height));
                b.Save(file+".png",ImageFormat.Png);
            }
        }
        internal static void SampleStrip(Options o,Snapshot sample,int fps,string file) {
            var strip=new Strip(o,sample,fps,false,1700);
            float scale=Strip.Zoom(o);
            using(var bitmap=new Bitmap((int)Math.Ceiling(strip.Width*scale),(int)Math.Ceiling(Strip.Height*scale)))
            using(var g=Graphics.FromImage(bitmap)) {
                Ui.Prepare(g,scale);
                strip.Paint(g);
                Console.WriteLine("{0} {1}x{2}",file,bitmap.Width,bitmap.Height);
                bitmap.Save(file+".png",ImageFormat.Png);
            }
        }
        [STAThread]
        static int Main(string[] args) {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            var output=Path.GetFullPath(args[0]);
            Directory.CreateDirectory(output);
            Store.Root=Path.Combine(output,"isolated-ui");
            Directory.CreateDirectory(Store.Root);
            Directory.SetCurrentDirectory(output);
            var sample=Fixture();
            var opts=new Options();
            SampleStrip(opts,sample,144,"strip");
            opts.Metrics=1;SampleStrip(opts,sample,144,"just-fps");
            opts.Metrics=Options.All;SampleStrip(opts,sample,144,"all");
            sample.cpu.load=100;sample.cpu.temp=100;
            opts.Fahrenheit=true;SampleStrip(opts,sample,199,"big-values");
            sample=Fixture();
            foreach(int scale in new[]{100,125,150,200}) {
                Ui.Scale=scale/100f;
                opts=new Options();
                using(var mesh=new Mesh())
                using(var main=new MonitorWindow(opts,mesh)) {
                    main.ClientSize=new Size(Ui.P(832),Ui.P(900));
                    main.Body.Local=sample;
                    main.Body.History.Add(sample);
                    Render(main,"dashboard"+scale);
                    if(scale==100) {
                        DockerView();
                        opts.Center=true;Render(main,"center");
                        opts.Center=false;opts.Closed=15;main.ClientSize=new Size(708,372);Render(main,"closed");
                        opts.Closed=0;Render(main,"scroll");
                        var demo=new GameWindow(main.Handle,0,Rectangle.Empty){Name="Example game"};
                        main.GameHistory.Observe(demo);
                        for(int i=0;i<9;i++) {
                            var reading=new GameSample{Second=i*2};
                            reading.System["Game FPS"]=80+i*2;
                            reading.System["CPU usage (%)"]=22+i*4;
                            reading.Apps["Game process"]=new double?[]{12+i,65,4,.1,.2};
                            main.GameHistory.Current.Samples.Enqueue(reading);
                        }
                        using(var sessions=new SessionsWindow(main)) {
                            Render(sessions,"game-sessions");
                            ComboBox metrics=null;
                            foreach(Control control in sessions.Controls)
                                if(control is ComboBox && ((ComboBox)control).Items.Contains("CPU usage (%)"))metrics=(ComboBox)control;
                            metrics.SelectedIndex=1;
                            Panel plot=null;
                            foreach(Control control in sessions.Controls)if(control is Panel)plot=(Panel)control;
                            var area=new Rectangle(0,0,plot.Width,plot.Height);
                            using(var before=new Bitmap(plot.Width,plot.Height))
                            using(var after=new Bitmap(plot.Width,plot.Height)) {
                                plot.DrawToBitmap(before,area);
                                int changes=sessions.GraphChanges;
                                int resets=0;
                                metrics.SelectedIndexChanged+=(s,e)=>resets++;
                                var current=main.GameHistory.Current;
                                for(int i=9;i<30;i++) {
                                    var reading=new GameSample{Second=i*2};
                                    reading.System["Game FPS"]=90;
                                    reading.System["CPU usage (%)"]=31;
                                    main.GameHistory.Append(current,reading);
                                    plot.DrawToBitmap(after,area);
                                    int solid=0;
                                    for(int x=Ui.P(65);x<Ui.P(210);x++)
                                        for(int y=Ui.P(110);y<Ui.P(190);y++) {
                                            var color=before.GetPixel(x,y);
                                            if(color.G>170 && color.R<130)solid++;
                                            if(color!=after.GetPixel(x,y))throw new Exception("Existing line moved or vanished");
                                        }
                                    var end=after.GetPixel(Ui.P(63+611*i/30f),Ui.P(230-208*.31f));
                                    if(end.G<160)throw new Exception("Live line did not extend");
                                    if(solid<100)throw new Exception("Missing initial graph line");
                                }
                                if(resets!=0 || metrics.SelectedIndex!=1 || sessions.GraphChanges!=changes+21)
                                    throw new Exception("Session selection changed or unnecessary redraw");
                                changes=sessions.GraphChanges;
                                main.GameHistory.Stop();
                                main.GameHistory.Observe(new GameWindow(main.Handle,17,Rectangle.Empty){Name="Next game"});
                                main.GameHistory.Append(main.GameHistory.Current,new GameSample());
                                if(sessions.GraphChanges!=changes || metrics.SelectedIndex!=1)
                                    throw new Exception("Completed graph was refreshed");
                            }
                            Console.WriteLine("PASS stable graph pixels, live selection, single redraw per sample and steady completed graph");
                        }
                        main.Activity.Add("Pulse","Started.");
                        main.Activity.Add("FPS","Frame readings received.");
                        using(var activity=new ActivityWindow(main.Activity))Render(activity,"activity-log");
                        main.GameHistory.Current=null;
                    }
#if PAGES
                    if(scale<=125)using(var settings=new Preferences(main,0)) {
                        for(int j=0;j<4;j++) {
                            settings.SelectPage(j); Render(settings,"settings-"+j+"-"+scale);
                        }
                    }
#endif
#if TUNER
                    if(scale==100)using(var tuner=new Optimizer())Render(tuner,"optimizer");
#endif
                }
            }
            Ui.Release();
            Console.WriteLine("PASS dashboard and overlay scale tests.");
            return 0;
        }
    }
}
