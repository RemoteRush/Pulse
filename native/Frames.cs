using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

namespace PulseLite {
    // Aggregate a single second per surface. Secondary windows never inflate FPS.
    internal sealed class Rate {
        readonly Dictionary<long,Queue<double>> frames = new Dictionary<long,Queue<double>>();
        internal void Clear() { frames.Clear(); }
        internal int Add(long surface,double stamp) {
            if (stamp<0 || Double.IsNaN(stamp) || Double.IsInfinity(stamp)) return 0;
            Queue<double> q;
            if (!frames.TryGetValue(surface,out q)) {
                if (frames.Count>=16) {
                    long key=0;
                    double earliest=Double.MaxValue;
                    foreach (var pair in frames) if (pair.Value.Count==0 || pair.Value.Peek()<earliest) {
                        earliest=pair.Value.Count==0 ? 0 : pair.Value.Peek();
                        key=pair.Key;
                    }
                    frames.Remove(key);
                }
                frames[surface]=q=new Queue<double>();
            }
            while (q.Count>0 && (q.Peek()<stamp-1.0 || q.Count>=8192)) q.Dequeue();
            q.Enqueue(stamp);
            int count=0;
            foreach (var f in frames.Values) {
                while (f.Count>0 && f.Peek()<stamp-1.0) f.Dequeue();
                if (f.Count>count) count=f.Count;
            }
            double dt=stamp-q.Peek();
            if (q.Count<count || dt<.2 || count<3) return 0;
            double pace=(count-1)/dt;
            return pace>0 && pace<9999 ? (int)Math.Round(pace) : 0;
        }
    }

    // Windows x64 ETW. Real-time mode only, with PID and event-ID filters.
    // The callback consumes DXGI / Direct3D9 Present start and return events.
    internal sealed class GraphicsTrace : IDisposable {
        [StructLayout(LayoutKind.Explicit,Size=120)]
        struct Properties {
            [FieldOffset(0)] public uint TotalBytes;
            [FieldOffset(40)] public uint Clock;
            [FieldOffset(44)] public uint Flags;
            [FieldOffset(48)] public uint BufferKB;
            [FieldOffset(52)] public uint Minimum;
            [FieldOffset(56)] public uint Maximum;
            [FieldOffset(64)] public uint Mode;
            [FieldOffset(68)] public uint FlushSeconds;
            [FieldOffset(116)] public uint NameOffset;
        }
        [StructLayout(LayoutKind.Explicit,Size=448)]
        struct Logfile {
            [FieldOffset(8)] public IntPtr LoggerName;
            [FieldOffset(28)] public uint Mode;
            [FieldOffset(424)] public IntPtr Callback;
        }
        [StructLayout(LayoutKind.Explicit,Size=112)]
        struct Record {
            [FieldOffset(4)] public ushort Flags;
            [FieldOffset(8)] public uint Thread;
            [FieldOffset(12)] public int Pid;
            [FieldOffset(16)] public long Time;
            [FieldOffset(24)] public Guid Provider;
            [FieldOffset(40)] public ushort Id;
            [FieldOffset(86)] public ushort Length;
            [FieldOffset(96)] public IntPtr Data;
        }
        [StructLayout(LayoutKind.Sequential)]
        struct Filter { public IntPtr Data; public uint Length,Type; }
        [StructLayout(LayoutKind.Sequential)]
        struct Enable {
            public uint Version,Property,Flags;
            public Guid Source;
            public IntPtr Filters;
            public uint Count;
        }
        delegate void Receive(ref Record info);
        const string Adv="advapi32.dll";
        [DllImport(Adv,CharSet=CharSet.Unicode)] static extern uint StartTrace(out ulong handle,string name,IntPtr properties);
        [DllImport(Adv,CharSet=CharSet.Unicode)] static extern uint ControlTrace(ulong handle,string name,IntPtr properties,uint code);
        [DllImport(Adv)] static extern uint EnableTraceEx2(ulong handle,ref Guid id,uint control,byte level,
            ulong match,ulong require,uint timeout,ref Enable config);
        [DllImport(Adv,CharSet=CharSet.Unicode,SetLastError=true)] static extern ulong OpenTrace(ref Logfile log);
        [DllImport(Adv)] static extern uint CloseTrace(ulong handle);
        [DllImport(Adv)] static extern uint ProcessTrace(ref ulong handle,uint count,IntPtr start,IntPtr end);
        static readonly Guid Dxgi=new Guid("ca11c036-0102-4a2d-a6ad-f03cfed5d3c9");
        static readonly Guid D3D9=new Guid("783aca0a-790e-4d7f-8451-aa850511c6b9");
        struct Begin { public long Chain,Time; public ushort Id; }
        readonly Dictionary<uint,Begin> pending=new Dictionary<uint,Begin>();
        readonly Receive receive;
        readonly Action<long,double> submit;
        readonly int pid;
        IntPtr properties,namePtr;
        ulong session,consumer=ulong.MaxValue;
        Thread reader;

        internal GraphicsTrace(int pid,Action<long,double> submit) {
            this.pid=pid;
            this.submit=submit;
            receive=OnFrame;
        }

        uint EnableProvider(Guid id,short[] ids) {
            IntPtr data=Marshal.AllocHGlobal(64);
            try {
                Marshal.WriteInt32(data,pid);
                Marshal.WriteInt32(data,4,1+(ids.Length<<16)); // in-list and count
                Marshal.Copy(ids,0,IntPtr.Add(data,8),ids.Length);
                var first=IntPtr.Add(data,32);
                Marshal.StructureToPtr(new Filter{Data=data,Length=4,Type=0x80000004},first,false);
                Marshal.StructureToPtr(new Filter{Data=IntPtr.Add(data,4),Length=(uint)(4+2*ids.Length),
                    Type=0x80000200},IntPtr.Add(first,16),false);
                var settings=new Enable{Version=2,Filters=first,Count=2};
                return EnableTraceEx2(session,ref id,1,5,0,0,250,ref settings);
            } finally { Marshal.FreeHGlobal(data); }
        }

        // Only the primary instance claims these slots. Tests keep independent random names.
        static string scope;
        internal static string SessionName(string slot) {
            return "PulseLite2-"+(scope??Guid.NewGuid().ToString("N"))+"-"+slot;
        }
        internal static string Scope(string user,int sessionId) {
            using(var hash=System.Security.Cryptography.SHA256.Create()) {
                var key=System.Text.Encoding.UTF8.GetBytes(user+"|"+sessionId.ToString(CultureInfo.InvariantCulture));
                var id=new byte[16];
                Array.Copy(hash.ComputeHash(key),id,id.Length);
                return new Guid(id).ToString("N");
            }
        }
        internal static int Recover() {
            using(var user=System.Security.Principal.WindowsIdentity.GetCurrent())
            using(var process=Process.GetCurrentProcess())
                return Recover(Scope(user.User.Value,process.SessionId));
        }
        internal static int Recover(string owner) {
            scope=owner;
            return RecoverFocused()+(RecoverPrepared()?1:0);
        }
        internal static bool RecoverPrepared() {
            return scope!=null && StopNamed(SessionName("Prepared"));
        }
        // Run only on the capture worker after its previous reader has exited.
        // A prepared trace has a different lifetime and must survive game switches.
        internal static int RecoverFocused() {
            if(scope==null)return 0;
            return (StopNamed(SessionName("Focused"))?1:0)+(StopNamed(SessionName("DirectX"))?1:0);
        }
        internal static bool StopNamed(string name) {
            IntPtr block=Marshal.AllocHGlobal(4096);
            try {
                Marshal.Copy(new byte[4096],0,block,4096);
                Marshal.StructureToPtr(new Properties{TotalBytes=4096,NameOffset=120},block,false);
                return ControlTrace(0,name,block,1)==0;
            } finally {Marshal.FreeHGlobal(block);}
        }

        internal void Start() {
            if (pid<1 || IntPtr.Size!=8) throw new InvalidOperationException("Windows x64 required.");
            string name=SessionName("DirectX");
            properties=Marshal.AllocHGlobal(4096);
            Marshal.Copy(new byte[4096],0,properties,4096);
            var props=new Properties{TotalBytes=4096,Clock=1,Flags=0x20000,
                BufferKB=16,Minimum=4,Maximum=16,Mode=0x10000100,FlushSeconds=1,NameOffset=120};
            Marshal.StructureToPtr(props,properties,false);
            ulong current;
            var result=StartTrace(out current,name,properties);
            if (result!=0) throw new System.ComponentModel.Win32Exception((int)result);
            session=current;
            namePtr=Marshal.StringToHGlobalUni(name);
            var log=new Logfile{LoggerName=namePtr,Mode=0x10001100,
                Callback=Marshal.GetFunctionPointerForDelegate(receive)};
            consumer=OpenTrace(ref log);
            if (consumer==ulong.MaxValue) throw new System.ComponentModel.Win32Exception(Marshal.GetLastWin32Error());
            uint dx=EnableProvider(Dxgi,new short[]{42,43,55,56});
            uint old=EnableProvider(D3D9,new short[]{1,2});
            if (dx!=0 && old!=0) throw new System.ComponentModel.Win32Exception((int)dx);
            reader=new Thread(Read) {Name="Pulse DX frames",IsBackground=true};
            reader.Start();
        }

        void Read() {
            ulong handle=consumer;
            ProcessTrace(ref handle,1,IntPtr.Zero,IntPtr.Zero);
            GC.KeepAlive(receive);
        }

        void OnFrame(ref Record e) {
            if (e.Pid!=pid || e.Data==IntPtr.Zero || e.Length<4) return;
            bool dx=e.Provider==Dxgi;
            if (!dx && e.Provider!=D3D9) return;
            if ((dx && (e.Id==42 || e.Id==55)) || (!dx && e.Id==1)) {
                int size=(e.Flags&0x20)!=0 ? 4 : 8;
                if (e.Length<size+4 || (dx && (Marshal.ReadInt32(e.Data,size)&1)!=0)) return;
                if (pending.Count>256) pending.Clear();
                pending[e.Thread]=new Begin{Id=e.Id,Time=e.Time,
                    Chain=size==4 ? Marshal.ReadInt32(e.Data) : Marshal.ReadInt64(e.Data)};
            } else {
                Begin started;
                if (!pending.TryGetValue(e.Thread,out started) || started.Id+1!=e.Id) return;
                pending.Remove(e.Thread);
                if (Marshal.ReadInt32(e.Data)!=0) return; // occluded or unsuccessful
                submit(started.Chain,started.Time/(double)Stopwatch.Frequency);
            }
        }
        internal void Flush() {
            if (session!=0) ControlTrace(session,null,properties,3);
        }
        public void Dispose() {
            if (session!=0) { ControlTrace(session,null,properties,1); session=0; }
            if (consumer!=ulong.MaxValue) { CloseTrace(consumer); consumer=ulong.MaxValue; }
            if (reader!=null && reader.IsAlive) reader.Join(1500);
            if (namePtr!=IntPtr.Zero) { Marshal.FreeHGlobal(namePtr); namePtr=IntPtr.Zero; }
            if (properties!=IntPtr.Zero) { Marshal.FreeHGlobal(properties); properties=IntPtr.Zero; }
            GC.KeepAlive(receive);
        }
    }
}
