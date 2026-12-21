using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

namespace PulseLite {
    // PresentMonAPI.h in Intel PresentMon 2.6.1.
    internal static class PresentMonService {
        [StructLayout(LayoutKind.Sequential)]
        struct Element {internal uint Metric,Statistic,Device,Index;internal ulong Offset,Size;}
        [DllImport("kernel32.dll",CharSet=CharSet.Unicode)]
        static extern bool WaitNamedPipe(string path,uint timeout);
        [DllImport("kernel32.dll",CharSet=CharSet.Unicode)]
        static extern IntPtr LoadLibraryEx(string path,IntPtr reserved,uint flags);
        [DllImport("kernel32.dll",CharSet=CharSet.Ansi,ExactSpelling=true)]
        static extern IntPtr GetProcAddress(IntPtr module,string name);
        [DllImport("kernel32.dll")] static extern bool FreeLibrary(IntPtr module);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate int Open(out IntPtr session);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate int Close(IntPtr handle);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)] delegate int Process(IntPtr session,uint pid);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
        delegate int Register(IntPtr session,out IntPtr query,ref Element metric,ulong count,double window,double offset);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
        delegate int Poll(IntPtr query,uint pid,[Out] double[] fps,ref uint count);

        static T Endpoint<T>(IntPtr library,string name) where T:class {
            var export=GetProcAddress(library,name);
            if(export==IntPtr.Zero)throw new IOException("Missing PresentMon endpoint "+name);
            return (T)(object)Marshal.GetDelegateForFunctionPointer(export,typeof(T));
        }
        static string Middleware() {
            var folder=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),"Intel");
            foreach(string name in new[]{"PresentMonSharedService","PresentMon"}) {
                var dir=Path.Combine(folder,name);
                var file=Path.Combine(dir,"PresentMonAPI2.dll");
                if(File.Exists(file) && (File.GetAttributes(file)&FileAttributes.ReparsePoint)==0 &&
                    (File.GetAttributes(dir)&FileAttributes.ReparsePoint)==0 &&
                    (File.GetAttributes(folder)&FileAttributes.ReparsePoint)==0)return file;
            }
            return null;
        }
        static void Checked(int result) {
            if(result!=0)throw new IOException("PresentMon service returned status "+result+".");
        }
        internal static bool Track(int pid,WaitHandle stop,Func<int> foreground,Action<int> publish) {
            if(!WaitNamedPipe(@"\\.\pipe\sharedpresentmonsvcnamedpipe",1))return false;
            string path=Middleware();
            if(path==null)return false;
            var dll=LoadLibraryEx(path,IntPtr.Zero,0x900); // DLL directory and System32.
            if(dll==IntPtr.Zero)return false;
            try {
                var open=Endpoint<Open>(dll,"pmOpenSession");
                var close=Endpoint<Close>(dll,"pmCloseSession");
                var start=Endpoint<Process>(dll,"pmStartTrackingProcess");
                var end=Endpoint<Process>(dll,"pmStopTrackingProcess");
                var register=Endpoint<Register>(dll,"pmRegisterDynamicQuery");
                var free=Endpoint<Close>(dll,"pmFreeDynamicQuery");
                var poll=Endpoint<Poll>(dll,"pmPollDynamicQuery");
                IntPtr session,query=IntPtr.Zero;
                Checked(open(out session));
                bool tracking=false,received=false;
                try {
                    Checked(start(session,(uint)pid));
                    tracking=true;
                    var fps=new Element{Metric=12,Statistic=1}; // Presented FPS, average
                    Checked(register(session,out query,ref fps,1,1000,0));
                    if(fps.Size!=8 || fps.Offset!=0)throw new IOException("Unexpected PresentMon data layout.");
                    var values=new double[16];
                    int empty=0;
                    while(!stop.WaitOne(250) && foreground()==pid) {
                        uint count=(uint)values.Length;
                        Checked(poll(query,(uint)pid,values,ref count));
                        if(count>values.Length)throw new IOException("Invalid swap chain count.");
                        double best=0;
                        for(int i=0;i<count;i++)if(values[i]>best && values[i]<10000)best=values[i];
                        if(best>0) {
                            received=true;
                            empty=0;
                            publish(Math.Max(1,(int)Math.Round(best)));
                        } else if(++empty>=24)return false;
                    }
                    return received || stop.WaitOne(0);
                } finally {
                    if(query!=IntPtr.Zero)free(query);
                    if(tracking)end(session,(uint)pid);
                    close(session);
                }
            } finally {FreeLibrary(dll);}
        }
    }
}
