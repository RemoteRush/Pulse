using System;
using System.Threading;
namespace PulseLite {
    class TraceProbe {
        static int Main(string[] args) {
            int fps=0,count=0;
            var rates=new Rate();
            try {
                using(var trace=new GraphicsTrace(int.Parse(args[0]),delegate(long chain,double time){
                    int f=rates.Add(chain,time);
                    if (f>0) Interlocked.Exchange(ref fps,f);
                    Interlocked.Increment(ref count);
                })) {
                    trace.Start();
                    for (int n=0;n<16;n++) {
                        Thread.Sleep(300);
                        trace.Flush();
                        Console.WriteLine("{0} frames at {1} FPS",count,fps);
                    }
                }
            } catch(Exception e){ Console.WriteLine(e); return 1; }
            return count>120 && fps>60 && fps<110 ? 0 : 2;
        }
    }
}
