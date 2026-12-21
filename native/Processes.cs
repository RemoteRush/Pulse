using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;
using System.Threading;
using Microsoft.Win32.SafeHandles;

namespace PulseLite {
    // The wildcard query exists only while the optimizer window is open.
    internal sealed class Engines : IDisposable {
        const string Pdh="pdh.dll";
        [DllImport(Pdh,CharSet=CharSet.Unicode)] static extern uint PdhOpenQuery(string data,IntPtr user,out IntPtr query);
        [DllImport(Pdh,CharSet=CharSet.Unicode)] static extern uint PdhAddEnglishCounter(IntPtr query,string path,IntPtr user,out IntPtr counter);
        [DllImport(Pdh)] static extern uint PdhCollectQueryData(IntPtr query);
        [DllImport(Pdh,CharSet=CharSet.Unicode)] static extern uint PdhGetFormattedCounterArray(
            IntPtr counter,uint type,ref uint size,out uint count,IntPtr buffer);
        [DllImport(Pdh)] static extern uint PdhCloseQuery(IntPtr query);
        IntPtr query,counter,buffer;
        uint capacity;
        internal Engines() {
            try {
                if(PdhOpenQuery(null,IntPtr.Zero,out query)!=0 ||
                    PdhAddEnglishCounter(query,@"\GPU Engine(*)\Utilization Percentage",IntPtr.Zero,out counter)!=0)Dispose();
            } catch(EntryPointNotFoundException){Dispose();}catch(DllNotFoundException){Dispose();}
        }
        internal Dictionary<int,double> Read() {
            var output=new Dictionary<int,double>();
            if(query==IntPtr.Zero || PdhCollectQueryData(query)!=0)return output;
            uint count;
            for(int pass=0;pass<3;pass++) {
                uint n=capacity;
                uint code=PdhGetFormattedCounterArray(counter,0x200,ref n,out count,buffer);
                if(code==0x800007d2 && n>capacity && n<16777216) {
                    var larger=Marshal.AllocHGlobal((int)n+4096);
                    if(buffer!=IntPtr.Zero)Marshal.FreeHGlobal(buffer);
                    buffer=larger;capacity=n+4096;
                    continue;
                }
                if(code!=0 || count>capacity/24 || buffer==IntPtr.Zero)break;
                // On x64 each entry is a name pointer, status, alignment and a double.
                for(int i=0;i<count;i++) {
                    IntPtr row=IntPtr.Add(buffer,i*24);
                    uint status=(uint)Marshal.ReadInt32(row,8);
                    if(status>1)continue;
                    string name=Marshal.PtrToStringUni(Marshal.ReadIntPtr(row));
                    if(name==null || !name.StartsWith("pid_",StringComparison.Ordinal))continue;
                    int end=name.IndexOf('_',4),pid;
                    if(end<5 || !Int32.TryParse(name.Substring(4,end-4),out pid))continue;
                    double usage=BitConverter.Int64BitsToDouble(Marshal.ReadInt64(row,16)),old;
                    if(usage>=0 && (!output.TryGetValue(pid,out old) || usage>old))output[pid]=Math.Min(100,usage);
                }
                break;
            }
            return output;
        }
        public void Dispose() {
            if(buffer!=IntPtr.Zero){Marshal.FreeHGlobal(buffer);buffer=IntPtr.Zero;capacity=0;}
            if(query!=IntPtr.Zero){PdhCloseQuery(query);query=IntPtr.Zero;counter=IntPtr.Zero;}
        }
    }

    internal sealed class Proc {
        internal int Id,Parent;
        internal string Name,Path;
        internal long Started,CPUTicks,BytesIn,BytesOut,Working=-1;
        internal bool Io;
        internal double Time;
        internal double? Cpu,Gpu,Read,Write;
        internal string Key {get{return Id.ToString(CultureInfo.InvariantCulture)+"/"+Started.ToString(CultureInfo.InvariantCulture);}}
        internal bool Eligible {get{return Path!=null;}}
        internal string Title {get{return Name+"  ·  PID "+Id;}}
    }

    internal sealed class Processes : IDisposable {
        const string K="kernel32.dll";
        const uint Query=0x1000,Sync=0x100000,Terminate=1;
        [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)]
        struct Entry {
            public uint Size,References;
            public int Pid;
            public IntPtr Heap;
            public uint Module,Threads;
            public int Parent,Priority;
            public uint Flags;
            [MarshalAs(UnmanagedType.ByValTStr,SizeConst=260)]public string Name;
        }
        [StructLayout(LayoutKind.Sequential)]
        struct Counters {
            public long ReadOps,WriteOps,OtherOps,Read,Write,Other;
        }
        [StructLayout(LayoutKind.Sequential)]
        struct MemoryInfo {
            public uint Size,Faults;
            public long Peak,Working,PoolHigh,Pool,NonPoolHigh,NonPool,File,FileHigh;
        }
        [DllImport(K)] static extern SafeFileHandle CreateToolhelp32Snapshot(uint flags,uint process);
        [DllImport(K,CharSet=CharSet.Unicode)] static extern bool Process32First(SafeFileHandle list,ref Entry row);
        [DllImport(K,CharSet=CharSet.Unicode)] static extern bool Process32Next(SafeFileHandle list,ref Entry row);
        [DllImport(K)] static extern SafeFileHandle OpenProcess(uint access,bool inherit,int pid);
        [DllImport(K)] static extern bool ProcessIdToSessionId(int pid,out uint session);
        [DllImport(K)] static extern bool IsProcessCritical(SafeFileHandle process,out bool critical);
        [DllImport(K)] static extern bool GetProcessTimes(SafeFileHandle h,out long created,out long ended,out long kernel,out long user);
        [DllImport(K)] static extern bool GetProcessIoCounters(SafeFileHandle h,out Counters result);
        [DllImport(K)] static extern bool K32GetProcessMemoryInfo(SafeFileHandle h,out MemoryInfo result,uint bytes);
        [DllImport(K,CharSet=CharSet.Unicode)] static extern bool QueryFullProcessImageName(SafeFileHandle h,uint flags,StringBuilder name,ref int size);
        [DllImport(K)] static extern uint WaitForSingleObject(SafeFileHandle h,uint milliseconds);
        [DllImport(K)] static extern bool TerminateProcess(SafeFileHandle h,uint exitCode);
        [DllImport("advapi32.dll")] static extern bool OpenProcessToken(SafeFileHandle h,uint access,out SafeFileHandle token);
        delegate bool EachWindow(IntPtr window,IntPtr state);
        [DllImport("user32.dll")] static extern bool EnumWindows(EachWindow callback,IntPtr state);
        [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr window);
        [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window,out int pid);
        [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool PostMessage(IntPtr window,uint msg,IntPtr wParam,IntPtr lParam);

        static readonly HashSet<string> Optional=new HashSet<string>(
            ("discord|discordcanary|discordptb|slack|teams|ms-teams|zoom|telegram|signal|whatsapp|webex|viber|spotify|"+
             "tidal|deezer|itunes|vlc|steam|epicgameslauncher|galaxyclient|battle.net|eadesktop|ubisoftconnect|heroic|"+
             "curseforge|goggalaxy|vesktop|teamspeak|ts3client_win64|amazon music|applemusic")
             .Split('|').Select(n=>n+".exe"),StringComparer.OrdinalIgnoreCase);
        static readonly SecurityIdentifier owner=CurrentOwner();
        static readonly int self=Process.GetCurrentProcess().Id;
#if OPTIMIZER_TEST
        static Processes(){Optional.Clear();Optional.Add("PulseOptFixture.exe");}
#endif
        readonly Engines gpu=new Engines();
        Dictionary<int,Proc> previous=new Dictionary<int,Proc>();

        static SecurityIdentifier CurrentOwner() {
            using(var id=WindowsIdentity.GetCurrent())return id.User;
        }
        static Dictionary<int,Proc> List() {
            var list=new Dictionary<int,Proc>();
            using(var snapshot=CreateToolhelp32Snapshot(2,0)) {
                if(snapshot.IsInvalid)return list;
                var row=new Entry{Size=(uint)Marshal.SizeOf(typeof(Entry))};
                if(Process32First(snapshot,ref row))do {
                    if(row.Pid>0)list[row.Pid]=new Proc{Id=row.Pid,Parent=row.Parent,Name=Format.Clean(row.Name,260)};
                } while(Process32Next(snapshot,ref row));
            }
            return list;
        }
        static bool Candidate(Proc p,Dictionary<int,Proc> list) {
            if(!Optional.Contains(p.Name) || p.Id<5)return false;
            Proc ancestor;
            var seen=new HashSet<int>();
            int id=self;
            while(id>0 && seen.Add(id)) {
                if(p.Id==id)return false;
                if(!list.TryGetValue(id,out ancestor))break;
                id=ancestor.Parent;
            }
            id=p.Parent;
            seen.Clear();
            while(id>0 && seen.Add(id) && list.TryGetValue(id,out ancestor)) {
                if(String.Equals(ancestor.Name,p.Name,StringComparison.OrdinalIgnoreCase))return false;
                id=ancestor.Parent;
            }
            return true;
        }
        static string VerifiedPath(Proc p,SafeFileHandle process) {
            uint session,mySession;
            bool critical;
            if(!ProcessIdToSessionId(p.Id,out session) || session==0 ||
                !ProcessIdToSessionId(self,out mySession) || session!=mySession ||
                !IsProcessCritical(process,out critical) || critical)return null;
            SafeFileHandle token;
            if(!OpenProcessToken(process,8,out token))return null;
            using(token)
            using(var identity=new WindowsIdentity(token.DangerousGetHandle())) {
                if(!owner.Equals(identity.User))return null;
            }
            int n=4096;
            var buf=new StringBuilder(n);
            if(!QueryFullProcessImageName(process,0,buf,ref n))return null;
            string path=buf.ToString();
            if(path!=Format.Clean(path,4095) || !Path.IsPathRooted(path) || path.StartsWith(@"\\") ||
                !String.Equals(Path.GetFileName(path),p.Name,StringComparison.OrdinalIgnoreCase) ||
                path.StartsWith(Environment.GetFolderPath(Environment.SpecialFolder.Windows)+@"\",StringComparison.OrdinalIgnoreCase))
                return null;
            return path;
        }
        internal Proc[] Read(bool optimizer=true) {
            var current=List();
            var values=gpu.Read();
            double now=Format.Now;
            foreach(var p in current.Values) {
                double engine;
                if(values.TryGetValue(p.Id,out engine))p.Gpu=engine;
                using(var handle=OpenProcess(Query,false,p.Id)) {
                    long end,kernel,user;
                    if(handle.IsInvalid || !GetProcessTimes(handle,out p.Started,out end,out kernel,out user) || end!=0)continue;
                    p.CPUTicks=kernel+user;p.Time=now;
                    MemoryInfo ram;
                    if(K32GetProcessMemoryInfo(handle,out ram,72))p.Working=ram.Working;
                    Counters io;
                    if(GetProcessIoCounters(handle,out io)){p.BytesIn=io.Read;p.BytesOut=io.Write;p.Io=true;}
                    Proc old;
                    if(previous.TryGetValue(p.Id,out old) && old.Started==p.Started && now-old.Time>.05) {
                        double dt=now-old.Time;
                        p.Cpu=Math.Max(0,Math.Min(100,(p.CPUTicks-old.CPUTicks)/(dt*100000*Environment.ProcessorCount)));
                        if(p.Io && old.Io) {
                            p.Read=Math.Max(0,(p.BytesIn-old.BytesIn)/dt);
                            p.Write=Math.Max(0,(p.BytesOut-old.BytesOut)/dt);
                        }
                    }
                    if(optimizer && Candidate(p,current)) {
                        try {p.Path=VerifiedPath(p,handle);}catch(Exception){}
                    }
                }
            }
            previous=current;
            return current.Values.ToArray();
        }
        static bool Matches(SafeFileHandle h,Proc approved,Dictionary<int,Proc> current) {
            Proc p;
            long stamp,end,kernel,user;
            return approved.Eligible && current.TryGetValue(approved.Id,out p) && p.Parent==approved.Parent &&
                Candidate(p,current) && GetProcessTimes(h,out stamp,out end,out kernel,out user) &&
                end==0 && stamp==approved.Started && VerifiedPath(p,h)==approved.Path;
        }
        // Hold the original process open while requesting a normal close. Never
        // send an exit request to a new PID or to an unselected helper or game.
        internal static string[] Close(Proc[] approved,bool force,Func<bool> canceled) {
            var record=new Dictionary<Proc,string>();
            var active=new Dictionary<Proc,SafeFileHandle>();
            var list=List();
            try {
                foreach(var p in approved) {
                    record[p]="Skipped • no longer eligible";
                    if(canceled() || !p.Eligible || !Optional.Contains(p.Name))continue;
                    var h=OpenProcess(Query|Sync|(force?Terminate:0),false,p.Id);
                    try {
                        if(h.IsInvalid || !Matches(h,p,list))continue;
                        active.Add(p,h);
                        EnumWindows((win,state)=>{
                            int pid;
                            if(IsWindowVisible(win) && GetWindowThreadProcessId(win,out pid)!=0 && pid==p.Id &&
                                WaitForSingleObject(h,0)==258)PostMessage(win,0x10,IntPtr.Zero,IntPtr.Zero);
                            return true;
                        },IntPtr.Zero);
                    } catch(Exception) {record[p]="Access denied";}
                    finally {if(!active.ContainsKey(p))h.Dispose();}
                }
                double deadline=Format.Now+3;
                while(Format.Now<deadline && !canceled() && active.Values.Any(h=>WaitForSingleObject(h,0)==258))Thread.Sleep(90);
                var fresh=List();
                foreach(var pair in active) {
                    var h=pair.Value;var p=pair.Key;
                    if(WaitForSingleObject(h,0)==0) {record[p]="Closed";continue;}
                    record[p]="Still running";
                    try {
                        if(force && !canceled() && Matches(h,p,fresh) && TerminateProcess(h,1))
                            record[p]=WaitForSingleObject(h,1500)==0?"Ended":"Exit pending";
                    } catch(Exception){record[p]="Could not verify the process again";}
                }
                var after=List();
                foreach(var p in active.Keys) {
                    if(record[p]!="Closed" && record[p]!="Ended")continue;
                    if(after.Values.Any(v=>v.Name==p.Name && !list.ContainsKey(v.Id) && Candidate(v,after)))
                        record[p]+=" • another instance started";
                }
            } finally {foreach(var h in active.Values)h.Dispose();}
            return approved.Select(p=>record[p]+"   ·   "+p.Title).ToArray();
        }
        public void Dispose(){gpu.Dispose();}
    }
}
