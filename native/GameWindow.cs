using System;
using System.Diagnostics;
using System.Drawing;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;
using Microsoft.Win32.SafeHandles;

namespace PulseLite {
    // Delay an automatic launch until the same process survives a second poll.
    // Confirmed processes can replace splash windows or return from Alt+Tab immediately.
    internal sealed class GameFocus {
        GameWindow candidate,confirmed;
        double firstSeen,lastSeen;
        internal bool Pending {get{return candidate!=null;}}
        internal GameWindow Observe(GameWindow window,double now) {
            if(window==null){candidate=null;return null;}
            if(confirmed!=null && confirmed.Pid==window.Pid && now-lastSeen<15 &&
                String.Equals(confirmed.Name,window.Name,StringComparison.OrdinalIgnoreCase)) {
                candidate=null;
            } else {
                if(candidate==null || candidate.Pid!=window.Pid ||
                   !String.Equals(candidate.Name,window.Name,StringComparison.OrdinalIgnoreCase)) {
                    candidate=window;firstSeen=now;return null;
                }
                if(now-firstSeen<.65)return null;
                candidate=null;
            }
            lastSeen=now;
            confirmed=window;
            return window;
        }
    }

    // Only inspect the focused window. No hooks, process enumeration or window titles.
    internal sealed class GameWindow {
        [StructLayout(LayoutKind.Sequential)]
        struct Rect {internal int Left,Top,Right,Bottom;}
        [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr window);
        [DllImport("user32.dll")] static extern bool IsIconic(IntPtr window);
        [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr window,out Rect rect);
        [DllImport("user32.dll")] static extern int GetWindowLong(IntPtr h,int index);
        [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out int pid);
        [DllImport("user32.dll",CharSet=CharSet.Unicode)]
        static extern int GetClassName(IntPtr h,StringBuilder value,int size);
        [DllImport("kernel32.dll")] static extern SafeFileHandle OpenProcess(uint access,bool inherit,int pid);
        [DllImport("kernel32.dll",CharSet=CharSet.Unicode)]
        static extern bool QueryFullProcessImageName(SafeFileHandle h,uint flags,StringBuilder name,ref int size);
        static readonly int self=Process.GetCurrentProcess().Id;
        internal readonly IntPtr Handle;
        internal readonly int Pid;
        internal readonly Rectangle ScreenBounds;
        internal string Name;

        internal GameWindow(IntPtr handle,int pid,Rectangle bounds) {
            Handle=handle;Pid=pid;ScreenBounds=bounds;
        }
        internal bool Same(GameWindow other) {
            return other!=null && other.Pid==Pid && other.Handle==Handle;
        }
        internal static bool Matches(Options o,string path,string kind,bool full) {
            path=path.ToLowerInvariant().Replace('\\','/');
            kind=kind.ToLowerInvariant();
            string name=path.Substring(path.LastIndexOf('/')+1);
            bool show;
            if(o.Games.TryGetValue(name,out show))return show;
            if(name!="" && String.Equals(name,o.PreparedProgram,StringComparison.OrdinalIgnoreCase))return true;
            if(name=="")name=kind;
            if(name.EndsWith(".exe",StringComparison.Ordinal))name=name.Substring(0,name.Length-4);
            if(name=="" || GameNames.SKIP.Contains(name) || GameNames.SKIP.Contains(kind) ||
                GameNames.IGNORE_CLASSES.Any(s=>kind.StartsWith(s,StringComparison.Ordinal)) ||
                GameNames.IGNORE_PARTS.Any(name.Contains) ||
                GameNames.IGNORE_ENDINGS.Any(s=>name.EndsWith(s,StringComparison.Ordinal)) ||
                path.Contains("/windows/system32/") || path.Contains("/windows/syswow64/"))return false;
            return full || GameNames.ENGINES.Contains(kind) ||
                name.EndsWith("-shipping",StringComparison.Ordinal) || GameNames.LIBRARIES.Any(path.Contains);
        }
        // A fresh frame from the exact process can identify a window whose image query failed.
        internal static string Resolve(string path,int pid,int preparedPid,string program) {
            return path.Length==0 && pid>0 && pid==preparedPid && Options.ValidPrepared(program)?program:path;
        }
        static string ProgramName(int pid) {
            // PROCESS_QUERY_LIMITED_INFORMATION. Protected processes can deny the query.
            using(var process=OpenProcess(0x1000,false,pid)) {
                if(process.IsInvalid)return "";
                int size=2048;
                var text=new StringBuilder(size);
                return QueryFullProcessImageName(process,0,text,ref size)?text.ToString():"";
            }
        }
        internal static GameWindow Read(Options o,int preparedPid=0) {
            IntPtr win=GetForegroundWindow();
            var result=Inspect(win,o,preparedPid);
            return win==GetForegroundWindow()?result:null;
        }
        internal static GameWindow Inspect(IntPtr win,Options o,int preparedPid=0) {
            int pid;
            Rect r;
            if(win==IntPtr.Zero || !IsWindowVisible(win) || IsIconic(win) ||
                GetWindowThreadProcessId(win,out pid)==0 || pid==self || pid<=0 ||
                !GetWindowRect(win,out r) || r.Right<=r.Left || r.Bottom<=r.Top)return null;
            var cls=new StringBuilder(256);
            if(GetClassName(win,cls,cls.Capacity)==0)return null;
            string kind=cls.ToString();
            switch(kind) {
                case "Progman":case "WorkerW":case "Shell_TrayWnd":
                case "Shell_SecondaryTrayWnd":case "#32768":case "#32770":return null;
            }
            var screen=Screen.FromHandle(win);
            if(screen==null)return null;
            var b=screen.Bounds;
            bool full=Math.Abs((long)r.Left-b.Left)<=3 && Math.Abs((long)r.Top-b.Top)<=3 &&
                      Math.Abs((long)r.Right-b.Right)<=3 && Math.Abs((long)r.Bottom-b.Bottom)<=3 &&
                      (GetWindowLong(win,-16)&0x00c00000)==0;
            string path=Resolve(ProgramName(pid),pid,preparedPid,o.PreparedProgram);
            return Matches(o,path,kind,full)?new GameWindow(win,pid,b){
                Name=Format.Clean(path.Length==0?kind:System.IO.Path.GetFileName(path),180)}:null;
        }
    }
}
