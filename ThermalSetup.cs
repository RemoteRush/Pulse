using System;
using System.ComponentModel;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.ServiceProcess;
using Microsoft.Win32;

// Self-contained setup with a fixed service, destination and payload.
static class ThermalSetup
{
    const string Name = "PulseThermalReader";
    const string Key = @"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Services\" + Name;
    static readonly string Folder = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),"Pulse Monitor Sensors");
    static readonly string Image = "\"" + Path.Combine(Folder,"PulseThermalService.exe") + "\"";
    static readonly Assembly Payload = Assembly.GetExecutingAssembly();

    [DllImport("advapi32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern IntPtr OpenSCManager(string machine,string database,uint access);
    [DllImport("advapi32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern IntPtr CreateService(IntPtr mgr,string name,string display,uint access,
        uint type,uint start,uint error,string binary,string group,IntPtr tag,string deps,
        string account,string password);
    [DllImport("advapi32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
    static extern IntPtr OpenService(IntPtr mgr,string name,uint access);
    [DllImport("advapi32.dll",SetLastError=true)]
    static extern bool DeleteService(IntPtr service);
    [DllImport("advapi32.dll",SetLastError=true)]
    static extern bool SetServiceObjectSecurity(IntPtr service,int info,byte[] data);
    [DllImport("advapi32.dll")]
    static extern bool CloseServiceHandle(IntPtr handle);

    static void RemoveFiles()
    {
        foreach (string file in Payload.GetManifestResourceNames())
            File.Delete(Path.Combine(Folder,file));
        Directory.Delete(Folder,false);
    }

    static void Install(IntPtr manager)
    {
        if (Directory.Exists(Folder) || Registry.GetValue(Key,"ImagePath",null)!=null)
            throw new InvalidOperationException("Pulse sensor service or folder already exists.");
        string user = WindowsIdentity.GetCurrent().User.Value;
        var fs = new DirectorySecurity();
        fs.SetSecurityDescriptorSddlForm("D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FRFX;;;BU)");
        Directory.CreateDirectory(Folder,fs);
        IntPtr service = IntPtr.Zero;
        try
        {
            foreach (string file in Payload.GetManifestResourceNames())
            {
                using (var input = Payload.GetManifestResourceStream(file))
                using (var output = new FileStream(Path.Combine(Folder,file),FileMode.CreateNew,
                                                   FileAccess.Write,FileShare.None))
                    input.CopyTo(output);
            }
            // Own-process service, demand start, no desktop interaction.
            service=CreateService(manager,Name,"Pulse Temperature Reader",0xF01FF,16,3,1,
                                  Image,null,IntPtr.Zero,null,null,null);
            if (service==IntPtr.Zero) throw new Win32Exception();
            Registry.SetValue(Key,"PulseReaderSid",user);
            Registry.SetValue(Key,"Description",
                "Publishes CPU and drive temperatures to Pulse on demand. Stops when idle.");
            // Only administrators and SYSTEM can configure this service.
            // The requesting user gets query-status and start, with no stop or change rights.
            var acl = new RawSecurityDescriptor("D:P(A;;0xF01FF;;;SY)(A;;0xF01FF;;;BA)(A;;LCRP;;;"+user+")");
            var bytes = new byte[acl.BinaryLength];
            acl.GetBinaryForm(bytes,0);
            if (!SetServiceObjectSecurity(service,4,bytes)) throw new Win32Exception();
        }
        catch
        {
            if (service!=IntPtr.Zero) DeleteService(service);
            RemoveFiles();
            throw;
        }
        finally { if (service!=IntPtr.Zero) CloseServiceHandle(service); }
    }

    static void Remove(IntPtr manager)
    {
        if (!String.Equals(Registry.GetValue(Key,"ImagePath",null) as string, Image,
                           StringComparison.OrdinalIgnoreCase) ||
            (File.GetAttributes(Folder)&FileAttributes.ReparsePoint)!=0)
            throw new InvalidOperationException("Service path mismatch.");
        using (var sc = new ServiceController(Name))
        {
            if (sc.Status!=ServiceControllerStatus.Stopped)
            {
                if (sc.Status!=ServiceControllerStatus.StopPending) sc.Stop();
                sc.WaitForStatus(ServiceControllerStatus.Stopped, TimeSpan.FromSeconds(20));
            }
        }
        IntPtr service = OpenService(manager,Name,0x10000);
        if (service==IntPtr.Zero) throw new Win32Exception();
        try { if (!DeleteService(service)) throw new Win32Exception(); }
        finally { CloseServiceHandle(service); }
        RemoveFiles();
    }

    static int Main(string[] args)
    {
        try
        {
            if (args.Length!=1 || (args[0]!="/install" && args[0]!="/remove"))
            {
                Console.WriteLine("PulseSensorSetup.exe /install or /remove");
                return 2;
            }
            IntPtr mgr=OpenSCManager(null,null,3);
            if (mgr==IntPtr.Zero) throw new Win32Exception();
            try { if (args[0]=="/install") Install(mgr); else Remove(mgr); }
            finally { CloseServiceHandle(mgr); }
            Console.WriteLine("Pulse sensor service setup complete.");
            return 0;
        }
        catch (Exception e) { Console.Error.WriteLine(e.Message); return e.HResult; }
    }
}

