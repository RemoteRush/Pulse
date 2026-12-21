#if OPTIMIZER_TEST
using System;
using System.Linq;
using System.Diagnostics;
using System.IO;
using System.Threading;
namespace PulseLite {
    static class PulseOptFixture {
        static void Main(){Thread.Sleep(16000);}
    }
    static class ExitProbe {
        static int Main() {
            using(var child=Process.Start(new ProcessStartInfo(Path.Combine(Store.Base,"PulseOptFixture.exe")) {
                CreateNoWindow=true,UseShellExecute=false}))
            using(var source=new Processes()) {
                try {
                    Thread.Sleep(320);
                    var p=source.Read().Single(row=>row.Id==child.Id);
                    if(!p.Eligible){Console.WriteLine("Test fixture unavailable");return 1;}
                    long actual=p.Started;
                    p.Started++;
                    string result=Processes.Close(new[]{p},true,()=>false)[0];
                    Console.WriteLine(result);
                    if(child.HasExited || !result.StartsWith("Skipped"))return 2;
                    p.Started=actual;
                    result=Processes.Close(new[]{p},false,()=>false)[0];
                    Console.WriteLine(result);
                    if(child.HasExited || !result.StartsWith("Still running"))return 3;
                    result=Processes.Close(new[]{p},true,()=>false)[0];
                    Console.WriteLine(result);
                    if(!child.HasExited || !result.StartsWith("Ended"))return 4;
                    Console.WriteLine("PASS process identity, polite close and confirmed force option");
                    return 0;
                } finally {
                    if(!child.HasExited)child.WaitForExit(17000);
                }
            }
        }
    }
}
#endif
