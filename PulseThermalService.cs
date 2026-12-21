using System;
using System.IO.MemoryMappedFiles;
using System.Security.AccessControl;
using System.Security.Principal;
using System.ServiceProcess;
using System.Text;
using System.Threading;
using LibreHardwareMonitor.Hardware;
using Microsoft.Win32;

// Demand-start service. The only input after start is a keep-alive event.
// No commands, filenames, sensor selectors or executable paths come from clients.
sealed class PulseThermalService : ServiceBase
{
    const string Name = "PulseThermalReader";
    const string Prefix = @"Global\PulseThermalReader.v1.";
    readonly ManualResetEvent stopping = new ManualResetEvent(false);
    Thread sampler;
    static void Main() { Run(new PulseThermalService { ServiceName = Name, AutoLog = false }); }

    protected override void OnStart(string[] ignored)
    {
        sampler = new Thread(Sample) { IsBackground = true };
        sampler.Start();
    }

    protected override void OnStop()
    {
        stopping.Set();
        if (sampler != null && Thread.CurrentThread != sampler) sampler.Join(7000);
    }

    void Sample()
    {
        try
        {
            string sid = (string)Registry.GetValue(
                @"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Services\" + Name,
                "PulseReaderSid", null);
            var user = new SecurityIdentifier(sid);
            var system = new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null);
            var mem = new MemoryMappedFileSecurity();
            mem.AddAccessRule(new AccessRule<MemoryMappedFileRights>(system,
                              MemoryMappedFileRights.FullControl, AccessControlType.Allow));
            mem.AddAccessRule(new AccessRule<MemoryMappedFileRights>(user,
                              MemoryMappedFileRights.Read, AccessControlType.Allow));
            var evt = new EventWaitHandleSecurity();
            evt.AddAccessRule(new EventWaitHandleAccessRule(system,
                              EventWaitHandleRights.FullControl, AccessControlType.Allow));
            evt.AddAccessRule(new EventWaitHandleAccessRule(user,
                              EventWaitHandleRights.Modify, AccessControlType.Allow));
            bool created;
            using (var heartbeat = new EventWaitHandle(false, EventResetMode.AutoReset,
                   Prefix+"Active",out created,evt))
            {
                if (!created) return;
                using (var map = MemoryMappedFile.CreateNew(Prefix+"Temperatures",65536,
                       MemoryMappedFileAccess.ReadWrite, MemoryMappedFileOptions.None,
                       mem, System.IO.HandleInheritability.None))
                using (var view = map.CreateViewAccessor())
                {
                    var pc = new Computer { IsCpuEnabled = true, IsStorageEnabled = true };
                    try
                    {
                        pc.Open();
                        var idle = System.Diagnostics.Stopwatch.StartNew();
                        int seq = 0;
                        while (!stopping.WaitOne(0))
                        {
                            if (heartbeat.WaitOne(0)) idle.Restart();
                            if (idle.Elapsed.TotalSeconds >= 15) break;
                            var lines = new StringBuilder();
                            foreach (var h in pc.Hardware) PulseSensors.Read(h,lines);
                            byte[] data = Encoding.UTF8.GetBytes(lines.ToString());
                            if (data.Length>65528) break;
                            view.Write(0,++seq);
                            view.Write(4,data.Length);
                            view.WriteArray<byte>(8,data,0,data.Length);
                            view.Write(0,++seq);
                            if (stopping.WaitOne(2000)) break;
                        }
                    }
                    finally { pc.Close(); }
                }
            }
        }
        catch (Exception ex)
        {
            try { System.Diagnostics.EventLog.WriteEntry("Application",
                "PulseThermalReader: "+ex.Message,System.Diagnostics.EventLogEntryType.Error); }
            catch { }
        }
        finally { if (!stopping.WaitOne(0)) Stop(); }
    }
}
