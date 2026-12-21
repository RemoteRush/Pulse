using System;
using System.Linq;
using System.Diagnostics;
using System.Threading;
namespace PulseLite {
    static class ResourceProbe {
        static int Main() {
            using(var monitor=new Processes()) {
                monitor.Read();
                Thread.Sleep(1400);
                var rows=monitor.Read();
                var own=rows.First(p=>p.Id==Process.GetCurrentProcess().Id);
                Console.WriteLine("Processes {0}. CPU {1}, RAM {2}, GPU {3}, IO {4}.",
                    rows.Length,rows.Count(p=>p.Cpu.HasValue),rows.Count(p=>p.Working>=0),
                    rows.Count(p=>p.Gpu.HasValue),rows.Count(p=>p.Read.HasValue && p.Write.HasValue));
                Console.WriteLine("Test process {0} {1} {2}",Format.Percent(own.Cpu),Format.Bytes(own.Working),Format.Rate(own.Read));
                if(!own.Cpu.HasValue || own.Working<=0 || !own.Read.HasValue || own.Eligible)return 1;
                if(rows.Any(p=>p.Eligible && p.Path==null))return 2;
            }
            return 0;
        }
    }
}
