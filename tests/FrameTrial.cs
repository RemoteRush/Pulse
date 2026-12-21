using System;
using System.Diagnostics;
using System.Threading;

namespace PulseLite {
    // The parent of this test is our own synthetic DXGI surface.
    internal static class FrameTrial {
        static int Main(string[] args) {
            int target=Int32.Parse(args[0]);
            var o=new Options();
            o.SetGame(args[2],true);
            var game=GameWindow.Inspect(new IntPtr(Int64.Parse(args[1])),o);
            if(game==null || game.Pid!=target)return 3;
            var focus=new GameFocus();
            if(focus.Observe(game,0)!=null || focus.Observe(game,.7)!=game || focus.Observe(null,1)!=null ||
                focus.Observe(game,2)!=game)return 4;
            Console.WriteLine("PASS test window detection and simulated focus changes");
            int built=0,extra=0,recovered=0;
            bool stale=false,switched=false;
            bool cleared=false;
            var clock=Stopwatch.StartNew();
            using(var direct=new Tracking(false,()=>Volatile.Read(ref target)))
            using(var kit=new Tracking(true,()=>Volatile.Read(ref target))) {
                while(clock.Elapsed.TotalSeconds<19) {
                    Thread.Sleep(400);
                    int a=direct.Value,b=kit.Value;
                    Console.WriteLine("{0:0.0}s  DirectX {1}  PresentMon {2}",clock.Elapsed.TotalSeconds,a,b);
                    if(direct.Error!="" || kit.Error!="") {
                        Console.WriteLine(direct.Error+" / "+kit.Error);
                        return 1;
                    }
                    if(clock.Elapsed.TotalSeconds<5 && a>=60 && a<=110)built++;
                    if(clock.Elapsed.TotalSeconds>9 && clock.Elapsed.TotalSeconds<12.5 && a==0 && b==0)stale=true;
                    if(direct.Source.StartsWith("PresentMon"))switched=true;
                    if(clock.Elapsed.TotalSeconds>=14 && a>=60 && a<=110 && b>=60 && b<=110)recovered++;
                    if(b>=60 && b<=110)extra++;
                }
                Volatile.Write(ref target,0);
                Thread.Sleep(3600);
                cleared=direct.Value==0 && kit.Value==0;
            }
            // Exercise crash recovery in an isolated test namespace after the parallel counters exit.
            string owner=GraphicsTrace.Scope(Guid.NewGuid().ToString("N"),0);
            if(GraphicsTrace.Recover(owner)!=0)return 5;
            using(var trace=new GraphicsTrace(int.Parse(args[0]),(address,time)=>{})) {
                trace.Start();
                if(GraphicsTrace.Recover(owner)!=1 || GraphicsTrace.Recover(owner)!=0)return 6;
            }
            Console.WriteLine("PASS isolated stale trace cleanup");
            Console.WriteLine("DirectX good samples {0}. PresentMon good samples {1}. Cleared {2}.",built,extra,cleared);
            Console.WriteLine("Stale cleared {0}, switched {1}, recovered samples {2}",stale,switched,recovered);
            return built>=4 && extra>=4 && cleared && stale && switched && recovered>=3?0:2;
        }
    }
}
