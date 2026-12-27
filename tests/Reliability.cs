using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Threading;

namespace PulseLite {
    internal static class Reliability {
        static int checkedCount;
        static void Check(bool value,string name) {
            if(!value)throw new Exception("Check failed: "+name);
            checkedCount++;
        }
        static void Refuse(Action action,string name) {
            try {action();}catch(Exception){checkedCount++;return;}
            throw new Exception("Expected rejection: "+name);
        }
        static Snapshot Example() {
            return new Snapshot{cpu=new Device{name="Processor",load=82,temp=49},
                ram=new Memory{total=16384,used=8192,load=50},
                gpus=new[]{new Device{name="GPU 1",load=8,temp=40},new Device{name="GPU 2",load=89,temp=47}},
                drives=new[]{new Device{name="SSD",id="PhysicalDrive1",temp=52,load=37,read=530000,
                    volumes=new[]{new Volume{total=500,used=250,percent=50,label="D:"}}}}};
        }
        static void Profiles() {
            var o=Options.Load();
            Check(o.Metrics==Options.Essentials && !o.Fahrenheit && !o.PresentMon && o.OverlayOpacity==70,"safe defaults");
            Check(o.AutoOverlay && o.Games.Count==0,"automatic game overlay by default");
            Check(o.SetGame("Arcade.exe",true) && o.SetGame("Helper.exe",false),"game rules");
            Check(!o.SetGame("demo.exe\nTop=1",true) && !o.SetGame(@"C:\FullPath.exe",true),"filenames only");
            o.AutoOverlay=false;
            o.OverlayOpacity=55;
            o.Metrics=1;o.Screen=3;o.Size=2;o.Interval=5;o.Corner=2;o.Closed=6;o.Fahrenheit=true;
            o.Hidden.Add("PhysicalDrive1");
            o.Save();
            var saved=Options.Load();
            Check(!saved.AutoOverlay && saved.Games["arcade.exe"] && !saved.Games["Helper.exe"],"saved game rules");
            Check(saved.OverlayOpacity==55 && saved.Metrics==1 && saved.Screen==3 && saved.Size==2 && saved.Interval==5 &&
                saved.Corner==2 && saved.Closed==6 && saved.Fahrenheit && saved.Hidden.Contains("PhysicalDrive1"),"settings roundtrip");
            Store.Write("settings.ini",Encoding.ASCII.GetBytes("Metrics=0\nScreen=9999\nCorner=-1\nSize=4294967296\nInterval=0\nOpacity=4\nBroken\n"));
            var bad=Options.Load();
            Check(bad.OverlayOpacity==70 && bad.Metrics==31 && bad.Screen==0 && bad.Corner==0 && bad.Size==0 && bad.Interval==1,"invalid preferences");
            Refuse(()=>Store.Write("../outside",new byte[10]),"profile directory boundary");
            Refuse(()=>Store.PathFor(".."),"parent reference");
            Refuse(()=>Store.PathFor("log:config"),"unexpected stream");
            Refuse(()=>Store.Write("oversized",new byte[131073]),"write bound");
            File.WriteAllBytes(Store.PathFor("oversized"),new byte[131073]);
            Refuse(()=>Store.Read("oversized"),"read bound");
            string profile=Store.PathFor("command-center.bin");
            File.WriteAllText(profile,"unreadable");
            using(var m=new Mesh()) {
                Check(!m.Active && !m.Joined && m.Error!="","keep unreadable group offline");
                Refuse(()=>m.Connect("Example","10.0.0.1",null),"do not overwrite unreadable membership");
                Check(File.ReadAllText(profile)=="unreadable","preserve membership on load failure");
            }
            Check(Directory.GetFiles(Store.Root,"*.tmp").Length==0,"no temporary files");
        }
        static void Security() {
            foreach(var ip in new[]{"0.0.0.0","127.0.0.1","::1","169.254.8.9","8.8.8.8","192.0.2.1","10.1","10.000.0.3","172.32.0.4"})
                Check(!Mesh.Private(ip),"reject non-LAN or noncanonical IP");
            foreach(var ip in new[]{"10.0.0.2","192.168.10.3","100.78.7.8","172.16.0.1","172.31.255.10"})
                Check(Mesh.Private(ip),"private address");
            Refuse(()=>Wire.InviteKey("ABC"),"partial invite");
            var raw=Wire.Random(16);
            string invite=Wire.Code(raw);
            Check(Wire.InviteKey(invite).SequenceEqual(Wire.InviteKey(invite.ToLowerInvariant())),"invite normalization");
            var key=Wire.Random(32);var context=Wire.Bytes("client");
            var msg=Wire.Bytes("local metrics");
            byte[] token=Wire.Seal(key,Wire.Join(context,msg));
            Check(Wire.Open(key,token,context).SequenceEqual(msg),"frame roundtrip");
            Refuse(()=>Wire.Open(Wire.Random(32),token,context),"different membership");
            Refuse(()=>Wire.Open(key,token,Wire.Bytes("server")),"challenge context");
            byte[] content=Wire.Decode(Encoding.ASCII.GetString(token));
            content[content.Length-3]^=1;
            Refuse(()=>Wire.Open(key,Wire.Bytes(Wire.Encode(content)),context),"modified tag");
            Refuse(()=>Wire.Read(null,Wire.Max+1,0),"length before receive");
            Refuse(()=>Wire.Parse<Packet>(new byte[Wire.Max+1]),"JSON parser bound");
            Refuse(()=>Wire.Parse<Packet>(Wire.Bytes("{\"data\":"+new string('[',256)+"0"+new string(']',256)+"}")),"JSON depth");
            var sample=Example();
            Mesh.Check(sample);
            Check(sample.drives[0].id=="drive0","remote drive IDs rebuilt");
            sample.gpus[1].load=Double.NaN;
            Refuse(()=>Mesh.Check(sample),"nonfinite metric");
            var unknown=Example();unknown.ram.used=unknown.ram.total+1;
            Refuse(()=>Mesh.Check(unknown),"inconsistent RAM");
            var extra=Example();extra.drives=new Device[49];
            Refuse(()=>Mesh.Check(extra),"too many drives");
            Refuse(()=>Tools.Open("other.exe"),"unknown tool denied");
            Refuse(()=>Tools.Open(@"..\PulseSensorSetup.exe"),"component directory escape");
            Check(Format.Clean("a\u202eb\u0000cd",3)=="abc","no control characters");
        }
        static void Frames() {
            Check(!Tracking.Stalled(0,7,10,5) && Tracking.Stalled(0,7,12,5),"stall after successful frames");
            Check(!Tracking.Stalled(30,7,33,5) && Tracking.Stalled(30,0,35,5),"independent capture deadline");
            var scope=GraphicsTrace.Scope("user",2);
            Check(scope==GraphicsTrace.Scope("user",2) && scope!=GraphicsTrace.Scope("user",3) &&
                scope!=GraphicsTrace.Scope("other",2),"separate per-account and session capture names");
            Check(GraphicsTrace.SessionName("Focused")!=GraphicsTrace.SessionName("Focused"),"isolated test readers");
            Check(Tracking.RetryDelay(1)==3000 && Tracking.RetryDelay(2)==10000 &&
                Tracking.RetryDelay(200)==30000,"bounded recovery delays");
            var policy=new CapturePolicy();
            Check(!policy.NeedFallback(14,false,false,0) && !policy.NeedFallback(14,false,false,8.9),"prepared warmup");
            Check(policy.NeedFallback(14,false,false,9),"missing frames trigger DirectX");
            Check(!policy.NeedFallback(14,true,false,10) && !policy.NeedFallback(14,false,false,11),"prepared recovery");
            Check(!policy.NeedFallback(15,false,false,40),"independent PID grace");
            Check(policy.NeedFallback(15,false,true,41) && !policy.NeedFallback(0,false,true,45),"failed trace and focus loss");
            var stream=new PresentRows("Arena,Example.exe",0);
            int pid,reading=0;
            stream.Read("Application,ProcessID,SwapChainAddress,TimeInSeconds",out pid);
            for(int n=0;n<=60;n++)
                reading=stream.Read("Arena,Example.exe,31,0x1,"+(n/60.0).ToString(System.Globalization.CultureInfo.InvariantCulture),out pid);
            Check(reading==60 && pid==31,"prepared compact schema and comma in name");
            Check(stream.Read("other.exe,31,0x1,1.2",out pid)==0,"wrong executable");
            Check(stream.Read("Arena,Example.exe,32,0x1,1.3",out pid)==0,"new PID clears rate");
            var direct=new PresentRows(null,23);
            direct.Read("Application,ProcessID,SwapChainAddress,Runtime,TimeInSeconds,Flags",out pid);
            Check(direct.Read("client.exe,23,0x1,DXGI,NaN,0",out pid)==0,"malformed timestamp");
            for(int n=0;n<=90;n++)
                reading=direct.Read("client.exe,23,0x1,DXGI,"+(n/90.0).ToString(System.Globalization.CultureInfo.InvariantCulture)+",0",out pid);
            Check(reading==90 && direct.Read("client.exe,24,0x1,DXGI,1.1,0",out pid)==0,"PID scope");
            var r=new Rate();
            Check(r.Add(1,Double.NaN)==0 && r.Add(1,Double.PositiveInfinity)==0,"invalid frame time");
            int value=0;
            for(int i=0;i<241;i++) {
                value=r.Add(1,i/120.0);
                if(i%4==0)r.Add(2,i/120.0);
            }
            Check(value==120,"secondary surface not added to FPS");
            Check(r.Add(1,5)==0,"old frames dropped");
            r.Clear();
            for(int i=0;i<81;i++)value=r.Add(2,i/40.0);
            Check(value==40,"changed game rate");
            var s=Example();
            var o=new Options{Metrics=1};
            var counter=new Strip(o,s,144,false,1920);
            Check(counter.Width<=76 && Strip.Height<=28 && !counter.Identity.Contains("GPU"),"FPS only");
            Check(new Strip(o,s,0,false,1920).Identity.Contains("—"),"no invented FPS");
            o.Metrics=Options.Essentials;
            var strip=new Strip(o,s,60,false,1920);
            Check(strip.Width<=330 && strip.Identity.Contains("89%") && !strip.Identity.Contains("RAM"),"compact essentials");
            o.Metrics=Options.All;
            Check(new Strip(o,s,60,false,1920).Identity.Contains("D:"),"selected disk");
            Check(new Strip(o,s,60,false,320).Width<=320,"narrow display");
            o.Hidden.Add("PhysicalDrive1");
            Check(!new Strip(o,s,60,false,1920).Identity.Contains("D:"),"hidden disk");
            for(int i=0;i<9;i++) {
                o.Hidden.Clear();o.Metrics=1<<i;
                var one=new Strip(o,s,121,false,1920);
                Check(one.Width>40 && one.Width<135 && one.Extra==0,"one metric "+i);
            }
        }
        static void Games() {
            var focus=new GameFocus();
            var splash=new GameWindow((IntPtr)10,9,System.Drawing.Rectangle.Empty){Name="play.exe"};
            var game=new GameWindow((IntPtr)12,10,System.Drawing.Rectangle.Empty){Name="play.exe"};
            var replacement=new GameWindow((IntPtr)13,10,System.Drawing.Rectangle.Empty){Name="play.exe"};
            Check(focus.Observe(splash,0)==null && focus.Pending,"ignore initial splash");
            Check(focus.Observe(game,1)==null && focus.Observe(game,1.2)==null,"PID handoff starts new confirmation");
            Check(focus.Observe(game,1.7)==game && !focus.Pending,"stable game detected");
            Check(focus.Observe(replacement,1.8)==replacement,"same process changes window");
            Check(focus.Observe(null,2)==null && focus.Observe(game,3)==game,"quick alt tab");
            Check(focus.Observe(null,4)==null && focus.Observe(game,21)==null,"expired confirmation");
            Check(focus.Observe(null,22)==null && !focus.Pending,"candidate canceled");
            var o=new Options();
            foreach(string name in new[]{@"C:\SteamLibrary\SteamApps\common\Planet\Planet.exe",
                @"D:\XboxGames\Example\Content\Play.exe",@"D:\Epic Games\City\Game.exe",
                "Example-Win64-Shipping.exe"})
                Check(GameWindow.Matches(o,name,"client",false),"windowed game "+name);
            foreach(string name in new[]{"Explorer.exe","msedge.exe","chrome.exe","Firefox.exe","mpv.exe",
                "vlc.exe","Steam.exe","discord.exe","EADesktop.exe","obs64.exe",
                @"C:\SteamApps\common\Example\Launcher.exe",@"C:\Epic Games\EpicGamesLauncher.exe"})
                Check(!GameWindow.Matches(o,name,"generic",true),"skip "+name);
            o.PreparedProgram="arena.exe";
            Check(GameWindow.Matches(o,GameWindow.Resolve("",21,21,o.PreparedProgram),"generic",false),"prepared frame PID");
            Check(!GameWindow.Matches(o,GameWindow.Resolve("",22,21,o.PreparedProgram),"generic",false),"other PID");
            Check(GameWindow.Resolve("editor.exe",21,21,o.PreparedProgram)=="editor.exe","reported path wins");
            o.SetGame("arena.exe",false);
            Check(!GameWindow.Matches(o,GameWindow.Resolve("",21,21,o.PreparedProgram),"generic",true),"explicit exclusion wins");
            Check(GameWindow.Matches(o,"client.exe","UnityWndClass",false),"Unity");
            Check(GameWindow.Matches(o,"client.exe","UnrealWindow",false),"Unreal");
            Check(GameWindow.Matches(o,"client.exe","generic",true),"borderless fullscreen");
            Check(!GameWindow.Matches(o,"client.exe","generic",false),"ordinary window");
            Check(!GameWindow.Matches(o,"client.exe","Chrome_WidgetWin_1",true),"browser surface");
            o.SetGame("Client.exe",true);
            Check(GameWindow.Matches(o,@"c:\x\client.exe","generic",false),"manual include");
            o.SetGame("Client.exe",false);
            Check(!GameWindow.Matches(o,@"c:\x\client.exe","UnrealWindow",true),"manual exclude");
        }
        static void Sensors() {
            var t=new Thermal();
            t.Parse("/amdcpu/0\tAMD\tTemperature\tCCD1 (Tdie)\t69\n"+
                "/amdcpu/0\tAMD\tTemperature\tCore (Tctl/Tdie)\t49.625\n"+
                "/ssd/0\tDuplicate\tTemperature\tTemperature\t42\n"+
                "/ssd/1\tDuplicate\tTemperature\tTemperature\t52\n"+
                "/nvme/2\tNVMe\tTemperature\tCritical Temperature\t82\n");
            Check(t.Cpu==49.625,"Ryzen control temperature");
            Check(t.Disk("PhysicalDrive1","Duplicate")==52 && t.Disk("missing","Duplicate")==null,"same-model storage");
            Check(t.Disk("PhysicalDrive2","NVMe")==null,"threshold excluded");
            Check(Thermal.NeedsDriver("AMD Ryzen 7 9800X3D") && Thermal.NeedsDriver("Intel(R) Core i9") &&
                !Thermal.NeedsDriver("Unknown"),"sensor requirements");
            Check(Format.Temp(50,true)=="122°F" && Format.Temp(null,false)=="—","temperature units");
            Check(!Format.Thermal(Double.NaN).HasValue && !Format.Load(101).HasValue,"invalid samples");
        }
        static void Containers() {
            bool partial;
            int calls=0;
            var empty=DockerMonitor.Read(cmd=>{calls++;return "";},out partial);
            Check(empty.Length==0 && calls==1 && !partial,"empty Docker engine skips stats");
            string listing="b|db|running|Up 1 hour (healthy)|postgres:16\r\n"+
                "a|api|running|Up 2 minutes (unhealthy)|local/api:latest\n"+
                "c|worker|exited|Exited (1) 2 hours ago|jobs:1\n";
            var rows=DockerMonitor.Read(cmd=>cmd.StartsWith("ps ")?listing:
                "a|113%|128MiB / 2GiB|1MB / 2MB|3MB / 4MB\nb|2%|1GiB / 2GiB|0B / 0B|0B / 0B\n",out partial);
            Check(!partial && rows.Length==3 && rows[0].Name=="api" && rows[0].Cpu=="113%" &&
                rows[1].Cpu=="2%" && rows[2].Cpu=="—","Docker stats by ID and stopped containers");
            Check(rows[0].Status.Contains("unhealthy") && rows[0].Memory=="128MiB / 2GiB" &&
                rows[0].Network=="1MB / 2MB" && rows[0].Disk=="3MB / 4MB","Docker health and usage");
            rows=DockerMonitor.Read(cmd=>cmd.StartsWith("ps ")?listing:"new|4%|1GB|0B|0B",out partial);
            Check(partial && rows.All(row=>row.Cpu=="—"),"ignore replaced containers");
            rows=DockerMonitor.Read(cmd=>{if(cmd.StartsWith("ps "))return listing;throw new IOException();},out partial);
            Check(partial && rows.Length==3,"Docker list survives stats failure");
            DockerMonitor.AddSizes(rows,cmd=>rows[0].Id+"|999MB (virtual 8GB)\n"+rows[1].Id+"|1.1GB (virtual 2GB)");
            Check(rows[0].Space=="999MB" && rows[2].Space=="—","Docker writable layer by ID");
            rows[0].Cpu="9%";rows[1].Cpu="105%";
            rows[0].Memory="999MiB / 64GiB";rows[1].Memory="1GiB / 2GiB";
            rows[0].Disk="800MB / 1B";rows[1].Disk="1MB / 1GB";
            foreach(int column in new[]{2,3,4,5}) {
                Check(DockerSort.Order(rows,column,true).SequenceEqual(new[]{rows[1],rows[0],rows[2]}) &&
                    DockerSort.Order(rows,column,false).SequenceEqual(rows),"Docker numeric sort, missing last "+column);
            }
            Refuse(()=>DockerMonitor.Read(cmd=>"invalid",out partial),"invalid Docker output");
            var report=new DockerReport{Rows=rows,Available=true,Total=rows.Length};
            Check(DockerReport.Valid(report),"valid remote container report");
            var healthy=DockerReport.FromLocal(new[]{new DockerRow{Id="123",Name="api",State="running",Status="Up",Image="web"}},false);
            var sick=DockerReport.FromLocal(new[]{new DockerRow{Id="123",Name="api",State="running",Status="Up (unhealthy)",Image="web"}},false);
            var exit=DockerReport.FromLocal(new[]{new DockerRow{Id="123",Name="api",State="exited",Status="Exited",Image="web"}},false);
            Check(!DockerReport.Changes(null,sick).Any() && !DockerReport.Changes(sick,sick).Any(),"no startup or repeated Docker alerts");
            Check(DockerReport.Changes(healthy,sick).Single().Contains("Unhealthy") &&
                DockerReport.Changes(sick,exit).Single().Contains("Stopped"),"Docker alert transitions");
            Check(!DockerReport.Changes(exit,healthy).Any() && !DockerReport.Changes(healthy,null).Any(),"recovery and lost connection");
            exit.Rows[0].Id="456";
            Check(!DockerReport.Changes(healthy,exit).Any(),"replacement is not a stopped container");
            report.Age=20;
            Check(!DockerReport.Valid(report),"expired remote report");
            report.Age=0;
            rows[1].Id=rows[0].Id;
            Check(!DockerReport.Valid(report),"duplicate remote ID");
            rows[1].Id="unique";
            rows[1].Name="line\nbreak";
            Check(!DockerReport.Valid(report),"remote control characters");
            report.Rows=new DockerRow[81];report.Total=81;
            Check(!DockerReport.Valid(report),"oversized report");
        }
        static int Main(string[] args) {
            Store.Root=Directory.CreateDirectory(Path.Combine(args[0],"reliability-"+Guid.NewGuid().ToString("N"))).FullName;
            Profiles();Security();Frames();Games();Sensors();Containers();
            var cpu=new Device{name="AMD Ryzen 7"};
            Check(!PawnInstaller.Needed(cpu,2,0) && PawnInstaller.Needed(cpu,3,0),"wait for missing readings");
            foreach(int state in new[]{-2,-1,1})
                Check(!PawnInstaller.Needed(cpu,3,state),"skip installed, disabled or unknown driver");
            cpu.temp=49;
            Check(!PawnInstaller.Needed(cpu,3,0) && !PawnInstaller.Needed(new Device{name="unknown"},3,0),"no unnecessary download");
            Check(PawnInstaller.Allowed(new Uri("https://release-assets.githubusercontent.com/file")),"official asset host");
            foreach(string url in new[]{"http://github.com/","https://github.com.invalid/","https://evil@github.com/","https://github.com:444/"})
                Check(!PawnInstaller.Allowed(new Uri(url)),"reject unexpected download origin");
            foreach(int size in new[]{7,PawnInstaller.Size,PawnInstaller.Size+1})
                Refuse(()=>PawnInstaller.Read(new MemoryStream(new byte[size])),"reject truncated, altered or oversized driver");
            Check(!File.Exists(Store.PathFor(PawnInstaller.Cache)),"rejected data is not cached");
            Check(Login.Identify(Login.Command(1))==1 && Login.Identify(Login.Command(2))==2,"login modes");
            Check(Login.Identify("different.exe --tray")==-1 && Login.Identify(null)==0,"foreign login");
            var migrated=Classic.Convert(System.Text.Encoding.UTF8.GetBytes(
                @"{""record_games"":true,""overlay_metrics"":[""fps"",""drive_temp""],""fps_prepare"":""arena.exe"",""overlay_rules"":{""play.exe"":true},""closed"":[""disk""]}"));
            Check(migrated.RecordGames && migrated.Metrics==257 && migrated.PreparedProgram=="arena.exe" &&
                migrated.Closed==8 && migrated.Games["play.exe"],"classic preferences");
            App.Icon=System.Drawing.SystemIcons.Application;
            var tray=new Tray(IntPtr.Zero);
            var log=new ActivityLog();
            Check(!tray.Check(1,true,log,()=>false) && !tray.Check(19,true,log,()=>false),"wait for Explorer");
            Check(tray.Check(21,true,log,()=>false),"restore on failed registration");
            Check(!tray.Check(23,false,log,()=>true) && tray.Ready,"late registration");
            tray.Reset();
            Check(!tray.Check(24,true,log,()=>true) && tray.Ready,"Explorer restart");
            Console.WriteLine("PASS "+checkedCount+" profile, component, peer, overlay and sensor checks");
            return 0;
        }
    }
}
