using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace PulseLite {
    // A prepared session remains alive while a slower start or a focus change settles.
    // Only try the PID-specific fallback if there were no fresh samples for this game.
    internal sealed class CapturePolicy {
        int pid;
        double since;
        internal bool NeedFallback(int target,bool fresh,bool failed,double now) {
            if(target!=pid || fresh){pid=target;since=now;}
            return target>0 && !fresh && (failed || now-since>=9);
        }
    }

    internal sealed class PresentRows {
        readonly string program;
        readonly int target;
        readonly Rate rates=new Rate();
        int columns,timeIndex,active;
        internal PresentRows(string program,int target){this.program=program;this.target=target;}
        internal int Read(string line,out int pid) {
            pid=0;
            if(String.IsNullOrEmpty(line) || line.Length>8192)return 0;
            var row=line.Split(',');
            if(row.Length>=4 && row[1]=="ProcessID" && row[2]=="SwapChainAddress") {
                timeIndex=Array.IndexOf(row,"TimeInSeconds");
                columns=timeIndex>=3?row.Length:0;
                return 0;
            }
            if(columns==0 || row.Length<columns)return 0;
            // Extra commas can belong to the application name.
            int i=row.Length-columns;
            if(!Int32.TryParse(row[i+1],NumberStyles.None,CultureInfo.InvariantCulture,out pid) || pid<=0)return 0;
            if(program==null) {
                if(pid!=target)return 0;
            } else {
                string app=i==0?row[0]:String.Join(",",row,0,i+1);
                if(!String.Equals(app.Trim('"'),program,StringComparison.OrdinalIgnoreCase))return 0;
            }
            long chain;
            double stamp;
            if(!row[i+2].StartsWith("0x",StringComparison.OrdinalIgnoreCase) ||
                !Int64.TryParse(row[i+2].Substring(2),NumberStyles.HexNumber,CultureInfo.InvariantCulture,out chain) ||
                !Double.TryParse(row[i+timeIndex],NumberStyles.Float,CultureInfo.InvariantCulture,out stamp) ||
                stamp<0 || Double.IsNaN(stamp) || Double.IsInfinity(stamp))return 0;
            if(active!=pid){rates.Clear();active=pid;}
            return rates.Add(chain,stamp);
        }
    }

    internal sealed class Tracking : IDisposable {
        [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out int pid);
        [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr h,StringBuilder value,int size);
        static readonly int self=Process.GetCurrentProcess().Id;
        readonly ManualResetEvent stop=new ManualResetEvent(false);
        readonly Thread worker;
        readonly bool usePm,directOnly;
        readonly Func<int> foreground;
        int current;
        int preparedPid;
        long received;
        internal volatile string Error="";
        internal volatile string Source="";
        internal volatile bool Denied;
        int recovered;
        internal int TakeRecovered(){return Interlocked.Exchange(ref recovered,0);}
        internal static int RetryDelay(int failures) {
            return failures<=0?1500:failures==1?3000:failures==2?10000:30000;
        }
        internal static bool Stalled(double started,double last,double now,double timeout) {
            return now-Math.Max(started,last)>=timeout;
        }
        bool Stalled(double started,double timeout) {
            return Stalled(started,Interlocked.Read(ref received)/(double)Stopwatch.Frequency,Format.Now,timeout);
        }
        void ResetSample() {
            Interlocked.Exchange(ref received,0);
            Volatile.Write(ref current,0);
        }
        internal Tracking(bool presentMon):this(presentMon,Foreground) {}
        internal Tracking(bool presentMon,int target,bool directOnly=false):this(presentMon,()=>{
            int pid=Foreground();
            return target==0 || pid==target?pid:0;
        },directOnly) {}
        internal Tracking(bool presentMon,Func<int> target,bool directOnly=false) {
            this.directOnly=directOnly;
            usePm=presentMon;foreground=target;
            worker=new Thread(Run){IsBackground=true,Name="Pulse local FPS"};
            worker.Start();
        }
        internal Tracking(string program) {
            usePm=true;foreground=Foreground;
            worker=new Thread(()=>RunPrepared(program)){IsBackground=true,Name="Prepared FPS"};
            worker.Start();
        }
        void RunPrepared(string program) {
            int failures=0;
            while(!stop.WaitOne(0)) {
                if(GraphicsTrace.RecoverPrepared())Interlocked.Increment(ref recovered);
                Error="";
                double started=Format.Now;
                try {
                    Intel(0,false,program);
                    if(!stop.WaitOne(0) && Error=="")Error="Prepared capture stopped. Retrying automatically.";
                } catch(Win32Exception ex) {
                    Denied=ex.NativeErrorCode==5;
                    Error="Could not start prepared capture. Check Windows access and the offline kit.";
                } catch(Exception) {
                    Error="Could not verify or open prepared capture. Check the offline kit.";
                    return;
                } finally {
                    ResetSample();
                    Volatile.Write(ref preparedPid,0);
                }
                if(Denied || stop.WaitOne(0))return;
                if(Format.Now-started>=30)failures=0;
                if(stop.WaitOne(RetryDelay(++failures)))return;
            }
        }
        internal int FreshPid {get{return Value>0?Volatile.Read(ref preparedPid):0;}}
        internal int ValueFor(int pid) {
            if(pid<=0 || pid!=Volatile.Read(ref preparedPid))return 0;
            int value=Value;
            return pid==Volatile.Read(ref preparedPid)?value:0;
        }
        internal int Value {
            get {
                long last=Interlocked.Read(ref received);
                return last!=0 && Stopwatch.GetTimestamp()-last<Stopwatch.Frequency*2.2 ? Volatile.Read(ref current) : 0;
            }
        }
        static int Foreground() {
            var win=GetForegroundWindow();
            int pid;
            if (win==IntPtr.Zero || GetWindowThreadProcessId(win,out pid)==0 || pid==self || pid<=0)return 0;
            var text=new StringBuilder(48);
            GetClassName(win,text,48);
            switch(text.ToString()) {
                case "Shell_TrayWnd":case "Shell_SecondaryTrayWnd":case "Progman":case "WorkerW":return 0;
            }
            return pid;
        }
        void Publish(int value) {
            if(value<=0)return;
            Volatile.Write(ref current,value);
            Interlocked.Exchange(ref received,Stopwatch.GetTimestamp());
        }
        void Native(int pid,bool allowFallback) {
            ResetSample();
            Source="DirectX";
            var rates=new Rate();
            using(var trace=new GraphicsTrace(pid,(chain,t)=>Publish(rates.Add(chain,t)))) {
                trace.Start();
                double started=Format.Now;
                while (!stop.WaitOne(240) && foreground()==pid) {
                    trace.Flush();
                    if(Stalled(started,allowFallback?5:15))break;
                }
            }
        }
        static ProcessStartInfo Options(string args) {
            return new ProcessStartInfo(Tools.FilePath(Tools.Pm),args) {
                WorkingDirectory=Environment.SystemDirectory,CreateNoWindow=true,UseShellExecute=false,
                RedirectStandardOutput=true,RedirectStandardError=true
            };
        }
        bool Intel(int pid,bool submissionOnly=false,string program=null) {
            ResetSample();
            Source=program!=null?"Prepared capture":submissionOnly?"PresentMon submissions":"PresentMon";
            string name=GraphicsTrace.SessionName(program==null?"Focused":"Prepared");
            string session="--session_name "+name;
            string target=pid.ToString(CultureInfo.InvariantCulture);
            var rows=new PresentRows(program,pid);
            using(Tools.Open(Tools.Pm))
            using(var proc=new Process()) {
                string filter=program==null?" --process_id "+target:" --process_name \""+program+"\"";
                proc.StartInfo=Options(session+filter+" --v1_metrics --output_stdout --no_console_stats"+
                    " --no_track_input --no_track_gpu"+(program==null?" --terminate_on_proc_exit":"")+
                    (submissionOnly?" --no_track_display":""));
                proc.OutputDataReceived+=(sender,e)=>{
                    int process;
                    int value=rows.Read(e.Data,out process);
                    if(value<=0)return;
                    if(program!=null && process!=Volatile.Read(ref preparedPid)) {
                        Interlocked.Exchange(ref received,0);
                        Volatile.Write(ref current,0);
                        Volatile.Write(ref preparedPid,process);
                    }
                    Publish(value);
                };
                proc.ErrorDataReceived+=(s,e)=>{
                    if(e.Data!=null && (e.Data.IndexOf("access denied",StringComparison.OrdinalIgnoreCase)>=0 ||
                        e.Data.IndexOf("access is denied",StringComparison.OrdinalIgnoreCase)>=0 ||
                        e.Data.IndexOf("Performance Log Users",StringComparison.OrdinalIgnoreCase)>=0))
                    {
                        Denied=true;
                        Error=program==null?"Windows denied frame tracing. Check Performance Log Users.":
                            "Windows blocked prepared capture. Close the game and restart capture in Pulse.";
                    }
                };
                proc.Start();
                try {
                    proc.BeginOutputReadLine();
                    proc.BeginErrorReadLine();
                    double started=Format.Now;
                    while (!stop.WaitOne(180) && (program!=null || foreground()==pid) && !proc.HasExited) {
                        // A prepared trace must survive idle menus, focus changes and game restarts.
                        if(program==null && Stalled(started,submissionOnly?20:6))return !submissionOnly;
                    }
                    if(proc.HasExited && proc.ExitCode!=0 && Error.Length==0)
                        Error="PresentMon could not read this game. Try DirectX mode.";
                } finally {
                    // Stop only this session. Give the reader time to drain and exit.
                    if(!proc.HasExited) {
                        GraphicsTrace.StopNamed(name);
                        if(!proc.WaitForExit(900)) {
                            GraphicsTrace.StopNamed(name);
                            if(!proc.WaitForExit(450))proc.Kill();
                        }
                    }
                    proc.WaitForExit();
                }
            }
            return false;
        }
        void Capture(int pid) {
            if(!directOnly) {
                try {
                    Source="Existing FPS service";
                    if(PresentMonService.Track(pid,stop,foreground,Publish))return;
                } catch(IOException) {
                    // The local counters work independently of the optional service.
                }
            }
            if(stop.WaitOne(0) || foreground()!=pid)return;
            bool hasPm=!directOnly && Tools.Has(Tools.Pm);
            if(!usePm || !hasPm) {
                try {Native(pid,hasPm);}
                catch(Win32Exception ex) {
                    if(!hasPm || ex.NativeErrorCode==5)throw;
                }
            }
            // Native exits on stop, loss of focus or a stall, even after earlier good frames.
            if(hasPm && !stop.WaitOne(0) && foreground()==pid) {
                if(Intel(pid) && !stop.WaitOne(0) && foreground()==pid)Intel(pid,true);
            }
        }
        void Run() {
            int failures=0,previous=0;
            try {
                while(!stop.WaitOne(0)) {
                    int pid=foreground();
                    if(stop.WaitOne(220) || pid==0 || foreground()!=pid)continue;
                    if(previous!=pid)failures=0;
                    previous=pid;
                    Denied=false;
                    Error="";
                    double started=Format.Now;
                    try {
                        Interlocked.Add(ref recovered,GraphicsTrace.RecoverFocused());
                        Capture(pid);
                    }
                    catch(Win32Exception ex) {
                        Denied=ex.NativeErrorCode==5;
                        Error=ex.NativeErrorCode==5 ? "Windows blocked frame tracing. Close the game, select Prepared FPS, then relaunch the game." :
                            "Could not start frame tracing. Windows error "+ex.NativeErrorCode+".";
                    } catch(Exception) {Error="Frame counter unavailable. Check the local capture components.";}
                    finally {ResetSample();}
                    if(stop.WaitOne(0) || foreground()!=pid)continue;
                    // Bound retries on a failed helper. Never repeatedly request a denied trace.
                    if(Denied) {
                        while(!stop.WaitOne(400) && foreground()==pid){}
                        continue;
                    }
                    if(Format.Now-started>=30)failures=0;
                    double until=Format.Now+RetryDelay(Error.Length==0?0:++failures)/1000.0;
                    while(Format.Now<until && foreground()==pid && !stop.WaitOne(200)){}
                }
            } finally {ResetSample();}
        }
        public void Dispose() {
            stop.Set();
            if(worker.Join(3200))stop.Dispose();
        }
    }
}
