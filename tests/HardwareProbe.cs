using System;
using System.Threading;
namespace PulseLite {
    public static class HardwareProbe {
        public static int Main() {
            Console.OutputEncoding=System.Text.Encoding.UTF8;
            using(var s=new Sampler()) {
                var first=s.Sample();
                Thread.Sleep(1150);
                var data=s.Sample();
                Console.WriteLine("CPU {0}  {1}, {2:F1} C. RAM {3} of {4}",data.cpu.name,Format.Percent(data.cpu.load),
                    data.cpu.temp,Format.Bytes(data.ram.used),Format.Bytes(data.ram.total));
                foreach(var card in data.gpus)Console.WriteLine("GPU {0} {1} {2} C",card.name,Format.Percent(card.load),card.temp);
                foreach(var d in data.drives) Console.WriteLine("Disk {0} {1}  {2} {3} C   {4} {5}",
                    Format.Drive(d,0),d.name,Format.Percent(d.load),d.temp,Format.Rate(d.read),Format.Rate(d.write));
                return data.ram.total>0 && data.cpu.load!=null ? 0 : 1;
            }
        }
    }
}
