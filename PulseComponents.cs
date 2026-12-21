using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Principal;
using System.ServiceProcess;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

#if SHARED_HELPER
[assembly: DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
[assembly: System.Reflection.AssemblyTitle("Pulse shared component removal")]
[assembly: System.Reflection.AssemblyVersion("1.1.0.0")]
#endif
// The dashboard uninstaller and the small elevated helper perform the same read-only
// checks. Only the helper build contains service and device removal calls.
internal static class Components {
    internal const string Reader="PulseThermalReader", Driver="PawnIO";
    internal const int ReaderGone=1,DriverGone=2,Restart=4,Cancel=8,ReaderKept=16,DriverKept=32,Failed=64;
    const string Services=@"SYSTEM\CurrentControlSet\Services\";
    const string Programs=@"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\";
    static readonly string ProgramFiles=Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);
    static readonly string Folder=Path.Combine(ProgramFiles,"Pulse Monitor Sensors");
    static readonly string Vendor=Path.Combine(ProgramFiles,"PawnIO");
    static readonly string Uninstaller=Path.Combine(Vendor,"uninstall.exe");
    static bool Same(string a,string b) {return String.Equals(a,b,StringComparison.OrdinalIgnoreCase);}
    internal static bool Plain(string path) {
        if(String.IsNullOrEmpty(path) || !Path.IsPathRooted(path) || path.StartsWith(@"\\"))
            return false;
        for(string p=Path.GetFullPath(path);p!=null;p=Path.GetDirectoryName(p))
            if((File.GetAttributes(p)&FileAttributes.ReparsePoint)!=0)return false;
        return true;
    }
    internal static bool Matches(Stream file,string digest) {
        if(file.Length<=0 || file.Length>64L*1024*1024)return false;
        using(var sha=SHA256.Create())return Same(BitConverter.ToString(sha.ComputeHash(file)).Replace("-",""),digest);
    }
    internal static FileStream Locked(string path,string digest) {
        foreach(string suffix in new[]{".local",".config",".manifest"})
            if(File.Exists(path+suffix)||Directory.Exists(path+suffix))throw new IOException("Unexpected executable override.");
        if(!Plain(path))throw new IOException("The executable is linked or stored on a network drive.");
        var f=File.Open(path,FileMode.Open,FileAccess.Read,FileShare.Read);
        try {
            if(!Matches(f,digest))throw new IOException("Component verification failed.");
            return f;
        } catch { f.Dispose();throw; }
    }
    static object Value(string path,string name) {
        using(var key=Registry.LocalMachine.OpenSubKey(path))
            return key==null?null:key.GetValue(name,null,RegistryValueOptions.DoNotExpandEnvironmentNames);
    }
    static bool Registered(string name) {
        using(var key=Registry.LocalMachine.OpenSubKey(Services+name))return key!=null;
    }
    // null means available. An empty string means absent. All other values explain a hold.
    internal static string CheckReader() {
        try {
            if(!Registered(Reader))return Directory.Exists(Folder)?"Unregistered sensor folder. Kept for safety.":"";
            string path=Services+Reader;
            string binary=Path.Combine(Folder,"PulseThermalService.exe");
            if(!Same(Value(path,"ImagePath") as string,"\""+binary+"\"") ||
               !Object.Equals(Value(path,"Type"),16) || !Plain(Folder))
                return "Unrecognized service configuration.";
#if !SHARED_HELPER
            using(var identity=WindowsIdentity.GetCurrent())
                if(!Same(Value(path,"PulseReaderSid") as string,identity.User.Value))
                    return "The reader belongs to another Windows account.";
#endif
            foreach(string item in ComponentPins.Reader) {
                string file=Path.Combine(Folder,item.Substring(65));
                if(!Plain(file))return "Linked component in the sensor folder.";
                using(var input=File.OpenRead(file))
                    if(!Matches(input,item.Substring(0,64)))return "Installed reader files differ from this release.";
            }
            return null;
        } catch(Exception) {return "Could not verify the installed reader.";}
    }

    static string DeviceId() {
        string path=Services+Driver+@"\Enum";
        string id=Value(path,"0") as string;
        if(!Object.Equals(Value(path,"Count"),1) || id==null || id.Length!=16 ||
            !id.StartsWith(@"ROOT\PAWNIO\",StringComparison.OrdinalIgnoreCase) ||
            !id.Substring(12).All(c=>c>='0' && c<='9'))return null;
        string instance=@"SYSTEM\CurrentControlSet\Enum\"+id;
        var hw=Value(instance,"HardwareID") as string[];
        if(!Same(Value(instance,"Service") as string,Driver) ||
            !Same(Value(instance,"ClassGUID") as string,"{62f9c741-b25a-46ce-b54c-9bccce08b6f2}") ||
            hw==null || hw.Length!=1 || !Same(hw[0],@"Root\PawnIO") ||
            !(Value(instance,"Capabilities") is int) || ((int)Value(instance,"Capabilities")&0x80)!=0)
            return null;
        return id;
    }
    internal static string CheckDriver() {
        try {
            bool service=Registered(Driver);
            string key=Programs+Driver;
            var location=Value(key,"InstallLocation") as string;
            if(!service && location==null && !File.Exists(Uninstaller))return "";
            if(!service || !Same(location,Vendor) || !Same(Value(key,"DisplayName") as string,Driver) ||
               !Same(Value(key,"Publisher") as string,"namazso") ||
               !Same(Value(key,"DisplayVersion") as string,"2.2.0.0") ||
               !Same(Value(key,"UninstallString") as string,"\""+Uninstaller+"\" -uninstall") ||
               !Object.Equals(Value(Services+Driver,"Type"),1) || DeviceId()==null)
                return "Unrecognized PawnIO version or device.";
            using(Locked(Uninstaller,ComponentPins.PawnIO)){}
            return null;
        } catch(Exception) {return "Could not verify the installed PawnIO device and uninstaller.";}
    }

    internal static bool KnownConsumer(string name) {
        if(String.IsNullOrEmpty(name))return false;
        string normalized=name.Replace(" ","").Replace("-","").Replace(".","").ToLowerInvariant();
        return normalized.StartsWith("fancontrol") || normalized.StartsWith("librehardwaremonitor") ||
            normalized.StartsWith("pawnioutil") || normalized.StartsWith("pawnioexplorer");
    }
    internal static bool OtherConsumer() {
        foreach(var process in Process.GetProcesses())using(process) {
            try {if(KnownConsumer(process.ProcessName))return true;}
            catch(InvalidOperationException){}
        }
        foreach(var hive in new[]{RegistryHive.LocalMachine,RegistryHive.CurrentUser})
        foreach(var view in new[]{RegistryView.Registry64,RegistryView.Registry32})
        using(var registry=RegistryKey.OpenBaseKey(hive,view))
        using(var programs=registry.OpenSubKey(Programs.TrimEnd('\\'))) {
            if(programs==null)continue;
            foreach(var sub in programs.GetSubKeyNames()) {
                using(var key=programs.OpenSubKey(sub))
                    if(key!=null && KnownConsumer(key.GetValue("DisplayName",null,
                        RegistryValueOptions.DoNotExpandEnvironmentNames) as string))return true;
            }
        }
        return false;
    }

    internal static bool Running(string app) {
        var all=Process.GetProcessesByName(app);
        foreach(var p in all)p.Dispose();
        return all.Length!=0;
    }
    internal static bool PulseBusy() {
        return Running("Pulse") || Running("PulseLite") || Running("PulseSensors");
    }

#if SHARED_HELPER
    // No paths, services, driver names, or arbitrary commands are accepted from callers.
    [DllImport("advapi32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern IntPtr OpenSCManager(string machine,string database,uint access);
    [DllImport("advapi32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern IntPtr OpenService(IntPtr mgr,string name,uint access);
    [DllImport("advapi32.dll",SetLastError=true)] static extern bool DeleteService(IntPtr service);
    [DllImport("advapi32.dll")] static extern bool CloseServiceHandle(IntPtr handle);
    [DllImport("cfgmgr32.dll",CharSet=CharSet.Unicode)]
    static extern uint CM_Locate_DevNodeW(out uint device,string id,uint flags);
    [DllImport("cfgmgr32.dll")] static extern uint CM_Get_Child(out uint child,uint device,uint flags);
    [DllImport("cfgmgr32.dll",CharSet=CharSet.Unicode)]
    static extern uint CM_Query_And_Remove_SubTreeW(uint device,out uint veto,IntPtr name,uint length,uint flags);
    [DllImport("cfgmgr32.dll")] static extern uint CM_Setup_DevNode(uint device,uint flags);
    static bool HasDependents(ServiceController service) {
        var dependents=service.DependentServices;
        foreach(var entry in dependents)entry.Dispose();
        return dependents.Length!=0;
    }
    static bool RemoveReader() {
        if(CheckReader()!=null || PulseBusy())return false;
        // The on-demand server exits by itself after its final client disconnects.
        // Never stop a busy reader or cascade a stop into another service.
        using(var sc=new ServiceController(Reader)) {
            if(HasDependents(sc))return false;
            if(sc.Status!=ServiceControllerStatus.Stopped)
                sc.WaitForStatus(ServiceControllerStatus.Stopped,TimeSpan.FromSeconds(23));
            sc.Refresh();
            if(sc.Status!=ServiceControllerStatus.Stopped || HasDependents(sc) || PulseBusy() ||
                CheckReader()!=null)return false;
            var manager=OpenSCManager(null,null,1);
            if(manager==IntPtr.Zero)throw new Win32Exception();
            try {
                var service=OpenService(manager,Reader,0x10000);
                if(service==IntPtr.Zero)throw new Win32Exception();
                try {if(!DeleteService(service))throw new Win32Exception();}
                finally {CloseServiceHandle(service);}
            } finally {CloseServiceHandle(manager);}
        }
        for(int i=0;i<30 && Registered(Reader);i++)Thread.Sleep(100);
        if(Registered(Reader))return false;
        foreach(string item in ComponentPins.Reader) {
            string path=Path.Combine(Folder,item.Substring(65));
            if(!Plain(path))throw new IOException();
            using(var stream=File.OpenRead(path))
                if(!Matches(stream,item.Substring(0,64)))throw new IOException();
            File.Delete(path);
        }
        if(Plain(Folder) && !Directory.EnumerateFileSystemEntries(Folder).Any())Directory.Delete(Folder,false);
        return true;
    }
    static int RemoveDriver() {
        if(Registered(Reader) || PulseBusy() || CheckDriver()!=null || OtherConsumer())return DriverKept;
        using(var sc=new ServiceController(Driver))if(HasDependents(sc))return DriverKept;
        uint device,child,veto;
        string id=DeviceId();
        if(id==null || CM_Locate_DevNodeW(out device,id,0)!=0 ||
            CM_Get_Child(out child,device,0)!=0x0D)return DriverKept;
        Process process=null;
        bool prepared=false,removed=false;
        try {
            using(Locked(Uninstaller,ComponentPins.PawnIO)) {
                if(Registered(Reader) || PulseBusy())return DriverKept;
                // This is a removal operation, never a preview. Let Windows veto
                // open handles and other dependencies on this single leaf device.
                if(CM_Query_And_Remove_SubTreeW(device,out veto,IntPtr.Zero,0,1)!=0)return DriverKept;
                prepared=true;
                process=Process.Start(new ProcessStartInfo(Uninstaller,"-uninstall -silent"){
                    UseShellExecute=false,WorkingDirectory=Environment.SystemDirectory,CreateNoWindow=true
                });
            }
            if(process==null)throw new IOException();
            process.WaitForExit();
            if(process.ExitCode!=0 && process.ExitCode!=3010)return Failed|DriverKept;
            if(process.ExitCode==3010){removed=true;return DriverGone|Restart;}
            if(Registered(Driver) || Value(Programs+Driver,"UninstallString")!=null)return Failed|DriverKept;
            removed=true;
            return DriverGone;
        } finally {
            if(process!=null)process.Dispose();
            if(prepared && !removed)CM_Setup_DevNode(device,0);
        }
    }
    [STAThread] static int Main(string[] args) {
        if(args.Length!=1 || !new[]{"reader","pawnio","both"}.Contains(args[0]))return Cancel;
        bool reader=args[0]!="pawnio",driver=args[0]!="reader";
        int result=0;
        try {
            using(var identity=WindowsIdentity.GetCurrent())
                if(!new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator))return Cancel;
            string text="Remove "+(reader?"the shared Pulse temperature service":"")+
                (reader && driver?" and ":"")+(driver?"PawnIO if unused":"")+" from this PC?\n\n"+
                "This affects all users. Close all copies of Pulse first."+
                (driver?"\n\nContinue only if no other software needs PawnIO, including programs that are closed. Windows can veto removal if the device is in use.":"");
            if(MessageBox.Show(text,"Pulse  •  Shared components",MessageBoxButtons.YesNo,
                MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)!=DialogResult.Yes)return Cancel;
            if(reader)result|=RemoveReader()?ReaderGone:ReaderKept;
            if(driver)result|=(result&ReaderKept)!=0?DriverKept:RemoveDriver();
            return result;
        } catch(Exception) {
            return result|Failed|(reader && (result&ReaderGone)==0?ReaderKept:0)|
                (driver && (result&DriverGone)==0?DriverKept:0);
        }
    }
#endif
}
