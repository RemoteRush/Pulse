using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;

[assembly: DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
[assembly: System.Reflection.AssemblyTitle("Pulse")]
[assembly: System.Reflection.AssemblyDescription("Performance Metrics 2 • Local system monitor")]
[assembly: System.Reflection.AssemblyProduct("Pulse")]
[assembly: System.Reflection.AssemblyVersion("2.1.5.0")]

namespace PulseLite {
    public sealed class Volume {
        public string label;
        public long total,used;
        public double percent;
    }
    public sealed class Device {
        public string id,name;
        public double? load,temp,read,write;
        public Volume[] volumes;
    }
    public sealed class Memory {
        public double load;
        public long used,total;
    }
    public sealed class Snapshot {
        public Device cpu;
        public Memory ram;
        public Device[] gpus,drives;
        public Device Busiest() {
            Device best=null;
            if (gpus!=null) foreach (var g in gpus)
                if (best==null || (g.load??-1)>(best.load??-1)) best=g;
            return best??new Device();
        }
    }
    internal static class Format {
        internal const double GiB=1073741824.0;
        internal static double Now { get {return Stopwatch.GetTimestamp()/(double)Stopwatch.Frequency;} }
        internal static string Percent(double? n) {return n.HasValue ? n.Value.ToString("0")+"%" : "—";}
        internal static string Temp(double? n,bool fahrenheit) {
            if (!n.HasValue) return "—";
            return fahrenheit ? (n.Value*1.8+32).ToString("0")+"°F" : n.Value.ToString("0")+"°C";
        }
        internal static string Rate(double? n) {
            if (!n.HasValue) return "—";
            if (n>=1e9) return (n.Value/1e9).ToString("0.0")+" GB/s";
            return n>=1e6 ? (n.Value/1e6).ToString("0.0")+" MB/s" : (n.Value/1e3).ToString("0")+" KB/s";
        }
        internal static string Space(long n) {
            return n>=1000000000000L ? (n/1e12).ToString("0.00")+" TB" : (n/1e9).ToString("0.#")+" GB";
        }
        internal static string Bytes(long n) {
            if (n>=GiB) return (n/GiB).ToString("0.00")+" GiB";
            if (n>=1048576) return (n/1048576.0).ToString("0.#")+" MiB";
            return n>=1024 ? (n/1024.0).ToString("0.#")+" KiB" : n+" B";
        }
        internal static string Drive(Device d,int i) {
            if (d.volumes!=null && d.volumes.Length>0) {
                string label=d.volumes[0].label;
                if (!String.IsNullOrEmpty(label) && label.Length<=4) return label;
            }
            return "#"+(i+1);
        }
        internal static double? Load(double value) {
            return value>=0 && value<=100 ? value : (double?)null;
        }
        internal static double? Thermal(double value) {
            return value>0 && value<150 ? value : (double?)null;
        }
        internal static string Clean(string text,int limit) {
            if (String.IsNullOrEmpty(text)) return "";
            StringBuilder b=new StringBuilder();
            foreach (char ch in text) {
                if (Char.IsControl(ch) || Char.IsSurrogate(ch) ||
                    Char.GetUnicodeCategory(ch)==UnicodeCategory.Format) continue;
                b.Append(ch);
                if (b.Length>=limit) break;
            }
            return b.ToString().Trim();
        }
        internal static string Text(byte[] raw,int offset,int max) {
            if (offset<0 || offset>=raw.Length) return "";
            int n=0;
            while (offset+n<raw.Length && n<max && raw[offset+n]!=0) n++;
            return Clean(Encoding.UTF8.GetString(raw,offset,n),120);
        }
    }
    internal static class Store {
        internal static readonly string Base=AppDomain.CurrentDomain.BaseDirectory;
        internal static string Root=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"PulseLite");
        internal static string PathFor(string name) {
            if (String.IsNullOrWhiteSpace(name) || name=="." || name==".." ||
                Path.GetFileName(name)!=name || name.IndexOfAny(Path.GetInvalidFileNameChars())>=0)
                throw new ArgumentException();
            return Path.Combine(Root,name);
        }
        internal static byte[] Read(string name) {
            string file=PathFor(name);
            if (!File.Exists(file)) return null;
            return ReadLocal(file);
        }
        internal static byte[] ReadLocal(string file) {
            Check(Path.GetDirectoryName(file));
            Check(file);
            using (var fs=File.OpenRead(file)) {
                if (fs.Length>131072) throw new InvalidDataException("Oversized local profile.");
                using (var reader=new BinaryReader(fs)) return reader.ReadBytes((int)fs.Length);
            }
        }
        static void Check(string name) {
            if ((File.GetAttributes(name)&FileAttributes.ReparsePoint)!=0)
                throw new IOException("Use a local Pulse settings folder.");
        }
        internal static void Remove(string name) {
            string file=PathFor(name);
            if(!File.Exists(file))return;
            Check(Root);Check(file);
            File.Delete(file);
        }
        internal static void Write(string name,byte[] bytes) {
            if (bytes.Length>131072) throw new InvalidDataException("Oversized profile.");
            WriteAtomic(name,bytes);
        }
        internal static void WriteInstaller(byte[] bytes) {
            if(bytes.Length!=PawnInstaller.Size)throw new InvalidDataException();
            WriteAtomic(PawnInstaller.Cache,bytes);
        }
        static void WriteAtomic(string name,byte[] bytes) {
            Directory.CreateDirectory(Root);
            Check(Root);
            string file=PathFor(name),temp=PathFor(Path.GetRandomFileName());
            bool created=false;
            try {
                using (var f=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
                    created=true;
                    f.Write(bytes,0,bytes.Length);
                    f.Flush(true);
                }
                if (File.Exists(file)) { Check(file); File.Replace(temp,file,null); }
                else File.Move(temp,file);
                created=false;
            } finally {if(created)File.Delete(temp);}
        }
    }
    internal sealed class Options {
        internal const int Essentials=31, All=511;
        internal static readonly int[] Opacities={55,70,85,100};
        internal int OverlayOpacity=70;
        internal int Metrics=Essentials,Corner,Screen,Size,Closed,Interval=1;
        internal bool Fahrenheit,Top,Center,ExitOnClose,PresentMon;
        internal bool AutoOverlay=true,RecordGames;
        internal string PreparedProgram="";
        internal static bool ValidPrepared(string name) {
            return name!=null && name.Length>4 && name.Length<=180 && !name.StartsWith("-") &&
                !name.Contains("=") && name.EndsWith(".exe",StringComparison.OrdinalIgnoreCase) &&
                name.IndexOfAny(Path.GetInvalidFileNameChars())<0;
        }
        internal readonly Dictionary<string,bool> Games=new Dictionary<string,bool>(StringComparer.OrdinalIgnoreCase);
        internal bool SetGame(string name,bool show) {
            if(String.IsNullOrWhiteSpace(name) || name!=Format.Clean(name,180) ||
               name.IndexOfAny(Path.GetInvalidFileNameChars())>=0 || name.Contains("=") ||
               (Games.Count>=96 && !Games.ContainsKey(name)))return false;
            Games[name]=show;
            return true;
        }
        internal readonly HashSet<string> Hidden=new HashSet<string>(StringComparer.Ordinal);
        internal bool Has(int bit) {return (Metrics&(1<<bit))!=0;}
        internal static Options Load() {
            var o=new Options();
            try {
                byte[] data=Store.Read("settings.ini");
                if (data==null) return o;
                foreach (string line in Encoding.UTF8.GetString(data).Split('\n')) {
                    string[] pair=line.Trim().Split('=');
                    if (pair.Length!=2) continue;
                    if(pair[0]=="PreparedProgram" && ValidPrepared(pair[1])){o.PreparedProgram=pair[1];continue;}
                    if (pair[0]=="Hide" && pair[1].Length<=64) {o.Hidden.Add(pair[1]); continue;}
                    if (pair[0]=="Game" || pair[0]=="Exclude") {o.SetGame(pair[1],pair[0]=="Game");continue;}
                    int n;
                    if (!Int32.TryParse(pair[1],out n) || n<0) continue;
                    switch(pair[0]) {
                        case "Metrics": if(n>0 && n<=All)o.Metrics=n; break;
                        case "Corner": if(n<4)o.Corner=n; break;
                        case "Size": if(n<3)o.Size=n; break;
                        case "Opacity": if(Array.IndexOf(Opacities,n)>=0)o.OverlayOpacity=n; break;
                        case "Screen": if(n<64)o.Screen=n; break;
                        case "Interval": if(n==1||n==2||n==5)o.Interval=n; break;
                        case "Closed": if(n<16)o.Closed=n; break;
                        case "Fahrenheit": o.Fahrenheit=n==1; break;
                        case "Top": o.Top=n==1; break;
                        case "Center": o.Center=n==1; break;
                        case "ExitOnClose": o.ExitOnClose=n==1; break;
                        case "PresentMon": o.PresentMon=n==1; break;
                        case "AutoOverlay": o.AutoOverlay=n==1; break;
                        case "RecordGames": o.RecordGames=n==1; break;
                    }
                }
            } catch (IOException) {} catch (UnauthorizedAccessException) {}
            return o;
        }
        internal Dictionary<string,string> Summary() {
            var result=new Dictionary<string,string>{
                {"Refresh",Interval+" s"},{"Units",Fahrenheit?"°F":"°C"},{"Always on top",Top?"on":"off"},
                {"View",Center?"Command Center":"This PC"},{"Close button",ExitOnClose?"quit":"keep running"},
                {"FPS source",PresentMon?"PresentMon":"DirectX"},{"Prepared FPS",PreparedProgram==""?"off":"enabled"},
                {"Game recording",RecordGames?"on":"off"},{"Automatic overlay",AutoOverlay?"on":"off"},
                {"Overlay opacity",OverlayOpacity+"%"},{"Display",Screen==0?"follow game":Screen.ToString()},
                {"Overlay size",new[]{"Compact","Medium","Large"}[Size]},
                {"Overlay corner",new[]{"top left","top right","bottom left","bottom right"}[Corner]},
                {"Overlay metrics",String.Join(", ",new[]{"FPS","GPU","GPU temp","CPU","CPU temp","RAM","RAM %","drive","drive temp"}.Where((x,i)=>Has(i)))},
                {"Hidden drives",Hidden.Count.ToString()},{"Game rules",Games.Count.ToString()}};
            int n=0;
            foreach(var section in new[]{"CPU","GPU","RAM","Drives"})result[section]=(Closed&(1<<n++))==0?"expanded":"collapsed";
            return result;
        }
        internal void Save() {
            var b=new StringBuilder();
            b.AppendLine("Metrics="+Metrics).AppendLine("Corner="+Corner).AppendLine("Screen="+Screen)
             .AppendLine("Opacity="+OverlayOpacity)
             .AppendLine("AutoOverlay="+(AutoOverlay?1:0))
             .AppendLine("RecordGames="+(RecordGames?1:0))
             .AppendLine("PreparedProgram="+(ValidPrepared(PreparedProgram)?PreparedProgram:""))
             .AppendLine("Size="+Size).AppendLine("Interval="+Interval).AppendLine("Closed="+Closed)
             .AppendLine("Fahrenheit="+(Fahrenheit?1:0)).AppendLine("Top="+(Top?1:0))
             .AppendLine("Center="+(Center?1:0)).AppendLine("ExitOnClose="+(ExitOnClose?1:0))
             .AppendLine("PresentMon="+(PresentMon?1:0));
            foreach (var id in Hidden) b.AppendLine("Hide="+Format.Clean(id,64));
            foreach (var rule in Games)b.AppendLine((rule.Value?"Game=":"Exclude=")+rule.Key);
            Store.Write("settings.ini",Encoding.UTF8.GetBytes(b.ToString()));
        }
    }
}
