using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO.MemoryMappedFiles;
using System.Text;
using System.Threading;
using LibreHardwareMonitor.Hardware;

// This optional process only publishes readings. No commands are accepted over IPC.
class PulseSensors
{
    static string Clean(string text)
    {
        return text.Replace('\t', ' ').Replace('\r', ' ').Replace('\n', ' ');
    }

    internal static void Read(IHardware h, StringBuilder lines)
    {
        try
        {
            h.Update();
            foreach (var s in h.Sensors)
            {
                if (s.SensorType != SensorType.Temperature || !s.Value.HasValue) continue;
                lines.AppendFormat(CultureInfo.InvariantCulture, "{0}\t{1}\tTemperature\t{2}\t{3}\n",
                    h.Identifier, Clean(h.Name), Clean(s.Name), s.Value.Value);
            }
            foreach (var child in h.SubHardware) Read(child, lines);
        }
        catch (Exception) { } // A disconnected device must not interrupt the other sensors.
    }

    static int Main(string[] args)
    {
        bool test = args.Length == 1 && args[0] == "--check";
        int pid = 0;
        if (!test && (args.Length != 1 || !int.TryParse(args[0],out pid) || pid <= 0))
            return 1;
        try
        {
            using (var owner = test ? Process.GetCurrentProcess() : Process.GetProcessById(pid))
            using (var map = MemoryMappedFile.CreateNew(@"Local\PulseReadings-" + owner.Id, 65536))
            using (var view = map.CreateViewAccessor())
            {
                var pc = new Computer { IsCpuEnabled = true, IsStorageEnabled = true };
                int sequence = 0;
                try
                {
                    pc.Open();
                    while (!owner.HasExited)
                    {
                        var lines = new StringBuilder();
                        foreach (var h in pc.Hardware)
                        {
                            if (test) Console.WriteLine("{0} {1}", h.Identifier, h.Name);
                            Read(h, lines);
                        }
                        if (test) { Console.WriteLine(lines); break; }
                        byte[] raw = Encoding.UTF8.GetBytes(lines.ToString());
                        if (raw.Length > 65528) return 2;
                        view.Write(0, ++sequence);
                        view.Write(4, raw.Length);
                        view.WriteArray<byte>(8, raw, 0, raw.Length);
                        view.Write(0, ++sequence);
                        if (owner.WaitForExit(2000)) break;
                    }
                }
                finally { pc.Close(); }
            }
            return 0;
        }
        catch (Exception ex)
        {
            if (test) Console.WriteLine(ex);
            return 3;
        }
    }
}

