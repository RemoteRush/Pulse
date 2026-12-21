using System;
using System.Diagnostics;
using System.Threading;

namespace PulseLite {
    // Each fixture is a distinct PID/window. The monitor and its trace scope live across both.
    internal static class LaunchCycle {
        static int Main(string[] args) {
            string owner=GraphicsTrace.Scope(Guid.NewGuid().ToString("N"),0);
            GraphicsTrace.Recover(owner);
            var focus=new GameFocus();
            var options=new Options();
            options.SetGame(args[0],true);
            int previous=0;
            for(int launch=1;launch<=2;launch++) {
                var line=Console.ReadLine().Split(' ');
                int pid=Int32.Parse(line[0]);
                if(pid==previous)return 1;
                previous=pid;
                var handle=new IntPtr(Int64.Parse(line[1]));
                var window=GameWindow.Inspect(handle,options);
                if(window==null || window.Pid!=pid || focus.Observe(window,Format.Now)!=null)return 2;
                Thread.Sleep(700);
                if(focus.Observe(GameWindow.Inspect(handle,options),Format.Now)==null)return 3;
                int samples=0;
                // Simulate a reader left behind by a previous session, without touching real Pulse.
                using(var stale=new GraphicsTrace(pid,(chain,time)=>{})) {
                    stale.Start();
                    using(var counter=new Tracking(false,()=>pid)) {
                        var clock=Stopwatch.StartNew();
                        while(clock.Elapsed.TotalSeconds<4) {
                            Thread.Sleep(250);
                            if(counter.Value>=55 && counter.Value<=115)samples++;
                        }
                        int removed=counter.TakeRecovered();
                        Console.WriteLine("Launch {0}, PID {1}: {2} good samples, {3} orphan cleared, {4}",launch,pid,samples,removed,counter.Source);
                        if(removed!=1 || samples<5)return 4;
                    }
                }
                focus.Observe(null,Format.Now);
                if(GraphicsTrace.Recover(owner)!=0)return 5;
            }
            return 0;
        }
    }
}
