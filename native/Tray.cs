using System;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace PulseLite {
    // Shell_NotifyIcon reports whether Explorer actually accepted the icon.
    internal sealed class Tray {
        [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)]
        struct Data {
            internal int size;
            internal IntPtr window;
            internal int id,flags,message;
            internal IntPtr icon;
            [MarshalAs(UnmanagedType.ByValTStr,SizeConst=128)] internal string tip;
            internal int state,mask;
            [MarshalAs(UnmanagedType.ByValTStr,SizeConst=256)] internal string info;
            internal int timeout;
            [MarshalAs(UnmanagedType.ByValTStr,SizeConst=64)] internal string title;
            internal int infoFlags;
            internal Guid guid;
            internal IntPtr balloon;
        }
        [DllImport("shell32.dll",CharSet=CharSet.Unicode)]
        static extern bool Shell_NotifyIcon(int command,ref Data data);
        [DllImport("user32.dll",CharSet=CharSet.Unicode)]
        static extern int RegisterWindowMessage(string name);
        [DllImport("user32.dll")] internal static extern bool SetForegroundWindow(IntPtr window);
        internal const int Callback=0x8000+42;
        internal static readonly int Restart=RegisterWindowMessage("TaskbarCreated");
        Data data;
        internal bool Ready;
        double next,deadline;
        internal Tray(IntPtr window) {
            data=new Data{size=Marshal.SizeOf(typeof(Data)),window=window,id=1,flags=7,
                message=Callback,icon=App.Icon.Handle,tip="Pulse • System monitor"};
        }
        internal void Reset(){Ready=false;deadline=next=0;}
        internal bool Check(double now,bool hidden,ActivityLog log,Func<bool> probe=null) {
            if(now<next)return false;
            bool success=probe!=null?probe():Shell_NotifyIcon(1,ref data)||Shell_NotifyIcon(0,ref data);
            if(success!=Ready || next==0)log.Add("Pulse",success?"Tray icon registered.":"Tray unavailable. Retrying registration.");
            Ready=success;
            next=now+(Ready?30:2);
            if(Ready || !hidden)deadline=0;
            else if(deadline==0)deadline=now+20;
            else if(now>=deadline) {
                deadline=0;
                log.Add("Pulse","No tray icon after 20 seconds. Opening dashboard.");
                return true;
            }
            return false;
        }
        internal void Dispose(){Shell_NotifyIcon(2,ref data);}
    }
}
