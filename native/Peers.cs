using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

namespace PulseLite {
    internal sealed class View {
        internal Member Peer;
        internal Snapshot Data;
        internal DockerReport Docker;
        internal bool Paused;
        internal double Seen;
        internal string Status {
            get {return Format.Now-Seen>=12 || Seen==0 ? "Offline" : Paused ? "Paused" : Data==null ? "Waiting" : "Live";}
        }
    }
    internal sealed class Mesh : IDisposable {
        const string FileName="command-center.bin";
        const int Max=32;
        readonly object gate=new object();
        readonly int port;
        readonly bool tests;
        GroupState group;
        Socket listener;
        readonly Dictionary<Socket,string> open=new Dictionary<Socket,string>();
        readonly Dictionary<string,View> views=new Dictionary<string,View>();
        readonly Dictionary<string,double> retired=new Dictionary<string,double>();
        readonly List<KeyValuePair<string,double>> attempts=new List<KeyValuePair<string,double>>();
        byte[] invite,secret;
        double expires,retry;
        bool disposed,broken;
        Snapshot data;
        int interval=1;
        bool paused;
        double sampleTime;
        readonly Queue<string> alerts=new Queue<string>();
        DockerReport localDocker;
        double dockerTime;
        internal string[] Alerts {get {lock(gate)return alerts.Reverse().ToArray();}}
        internal int AlertCount {get {lock(gate)return alerts.Count;}}
        internal void ClearAlerts() {lock(gate)alerts.Clear();}
        internal bool ShareDocker {get {lock(gate)return group!=null && group.shareDocker;}}
        internal void SetDockerSharing(bool enabled) {
            lock(gate) {
                if(group==null)throw new InvalidOperationException("Join a group first.");
                Commit(group.local,group.members,secret,group.enabled,enabled);
                localDocker=null;
            }
        }
        void NotifyDocker(Member source,DockerReport previous,DockerReport current) {
            foreach(string change in DockerReport.Changes(previous,current)) {
                if(alerts.Count>=50)alerts.Dequeue();
                alerts.Enqueue(DateTime.Now.ToString("HH:mm:ss")+"   ·   "+source.name+"   ·   "+change);
            }
        }
        internal void PublishDocker(string id,DockerReport report) {
            lock(gate) {
                if(listener==null || !group.shareDocker || group.local.id!=id || paused)return;
                double now=Format.Now;
                if(now-dockerTime<20)NotifyDocker(group.local,localDocker,report);
                localDocker=report;dockerTime=now;
            }
        }
        internal volatile string Error="";
        static readonly byte[] Purpose=Wire.Bytes("PulseLite:group:v1");
        internal Mesh(int port=47821,bool testLoopback=false) {
            this.port=port;tests=testLoopback;
            try {
                var raw=Store.Read(FileName);
                if(raw==null)return;
                var loaded=Wire.Parse<GroupState>(ProtectedData.Unprotect(raw,Purpose,DataProtectionScope.CurrentUser));
                loaded.local=Identity(loaded.local);
                ValidateMembers(loaded.local,loaded.members);
                var key=Wire.Decode(loaded.key);
                if(key.Length!=32)throw new InvalidDataException();
                group=loaded;
                secret=key;
            } catch (Exception) {
                broken=true;
                Error="Cannot read saved membership. Check the Windows account and Pulse profile.";
            }
        }
        internal bool Active {get {lock(gate)return listener!=null;}}
        internal bool Joined {get {lock(gate)return group!=null;}}
        internal bool Pending {get {lock(gate)return invite!=null && Format.Now<expires;}}
        internal Member Me {get {lock(gate)return group==null ? null : group.local;}}
        internal static bool Private(string s,bool loopback=false) {
            IPAddress ip;
            if(!IPAddress.TryParse(s,out ip) || ip.AddressFamily!=AddressFamily.InterNetwork || ip.ToString()!=s)return false;
            var b=ip.GetAddressBytes();
            if(loopback)return b[0]==127;
            return b[0]==10 || (b[0]==192 && b[1]==168) || (b[0]==172 && b[1]>=16 && b[1]<=31)
                || (b[0]==100 && b[1]>=64 && b[1]<=127);
        }
        internal static List<string> Interfaces() {
            var options=new List<string>();
            try {
                foreach(var link in NetworkInterface.GetAllNetworkInterfaces()) {
                    if(link.OperationalStatus!=OperationalStatus.Up)continue;
                    foreach(var address in link.GetIPProperties().UnicastAddresses) {
                        string ip=address.Address.ToString();
                        if(Private(ip) && !options.Contains(ip))options.Add(ip);
                    }
                }
            } catch (NetworkInformationException) {}
            return options;
        }
        static string Label(string text,int length) {
            string clean=Format.Clean(text,length);
            if(clean=="")throw new InvalidDataException("Enter a valid name.");
            return clean;
        }
        Member Identity(Member m) {
            if(m==null || m.id==null || m.id.Length!=24 || m.id.Any(ch=>"0123456789abcdef".IndexOf(ch)<0) ||
                !Private(m.host,tests)) throw new InvalidDataException("Invalid machine or private IP address.");
            return new Member{id=m.id,name=Label(m.name,32),os=Label(m.os,20),host=m.host};
        }
        void ValidateMembers(Member me,Member[] list) {
            if(list==null || list.Length>=Max)throw new InvalidDataException("Invalid group size.");
            var ids=new HashSet<string>{me.id};
            var hosts=new HashSet<string>{me.host};
            for(int i=0;i<list.Length;i++) {
                var p=list[i]=Identity(list[i]);
                if(!ids.Add(p.id) || !hosts.Add(p.host))throw new InvalidDataException("Each machine needs a distinct address.");
            }
        }
        static void Range(double? value,double max) {
            if(value.HasValue && !(value>=0 && value<=max))throw new InvalidDataException();
        }
        static void DeviceInfo(Device d,string id,bool disk) {
            if(d==null)throw new InvalidDataException();
            d.id=id;d.name=Label(d.name,110);
            Range(d.load,100);Range(d.temp,160);
            if(!disk){d.volumes=null;d.read=null;d.write=null;return;}
            Range(d.read,1e18);Range(d.write,1e18);
            if(d.volumes==null || d.volumes.Length>48)throw new InvalidDataException();
            foreach(var v in d.volumes) {
                v.label=Label(v.label,80);
                if(v.used<0 || v.total<v.used)throw new InvalidDataException();
                Range(v.percent,100);
            }
        }
        internal static void Check(Snapshot d) {
            if (d==null) return;
            if(d.cpu==null || d.ram==null || d.drives==null || d.gpus==null ||
                d.gpus.Length>16 || d.drives.Length>48 || d.ram.used<0 || d.ram.used>d.ram.total)
                throw new InvalidDataException();
            Range(d.ram.load,100);
            DeviceInfo(d.cpu,"cpu",false);
            int volumes=0;
            for(int i=0;i<d.gpus.Length;i++)DeviceInfo(d.gpus[i],"gpu"+i,false);
            for(int i=0;i<d.drives.Length;i++) {
                DeviceInfo(d.drives[i],"drive"+i,true);
                volumes+=Math.Max(1,d.drives[i].volumes.Length);
            }
            if(volumes>64)throw new InvalidDataException();
        }
        void Commit(Member local,Member[] members,byte[] key,bool enabled,bool? shareDocker=null) {
            ValidateMembers(local,members);
            var record=new GroupState{local=local,members=members,key=Wire.Encode(key),enabled=enabled,
                shareDocker=shareDocker??(group!=null && group.shareDocker)};
            var protectedBytes=ProtectedData.Protect(Wire.Json(record),Purpose,DataProtectionScope.CurrentUser);
            Store.Write(FileName,protectedBytes);
            group=record;secret=key;
        }
        Socket Listen(string ip) {
            if(!Private(ip,tests))throw new InvalidDataException("Select a private LAN or VPN address.");
            var s=new Socket(AddressFamily.InterNetwork,SocketType.Stream,ProtocolType.Tcp);
            try {
                s.ExclusiveAddressUse=true;
                s.Bind(new IPEndPoint(IPAddress.Parse(ip),port));
                s.Listen(32);
                return s;
            } catch {s.Close();throw;}
        }
        void Start(Socket s) {
            listener=s;
            Error="";
            new Thread(()=>Serve(s)){IsBackground=true,Name="Pulse peer listener"}.Start();
        }
        internal void Connect(string name,string ip,string invitation) {
            var me=Identity(new Member{name=name,host=ip,id=Wire.Hex(Wire.Random(12)),os="Windows"});
            lock(gate) {
                if(broken || disposed || group!=null)throw new InvalidOperationException("Cannot overwrite an existing membership.");
            }
            Socket s=Listen(ip);
            try {
                var peers=new Member[0];
                var key=Wire.Random(32);
                if(invitation!=null) {
                    if(invitation.Length>256)throw new InvalidDataException("Check invitation.");
                    var parts=invitation.Trim().Split(new[]{' ','\t','\n','\r'},2,StringSplitOptions.RemoveEmptyEntries);
                    if(parts.Length!=2 || !Private(parts[0],tests) || parts[0]==ip)
                        throw new InvalidDataException("Paste the address and code from a different PC.");
                    using(var client=new Socket(AddressFamily.InterNetwork,SocketType.Stream,ProtocolType.Tcp)) {
                        var result=Wire.Exchange<Admission,Member>(client,ip,parts[0],port,Wire.InviteKey(parts[1].Trim()),me,true);
                        key=Wire.Decode(result.key);
                        peers=result.members;
                        ValidateMembers(me,peers);
                        if (key.Length!=32 || !peers.Any(p=>p.host==parts[0]))throw new InvalidDataException();
                    }
                }
                lock(gate) {
                    if(disposed || group!=null)throw new InvalidOperationException("Canceled.");
                    Commit(me,peers,key,true);
                    Start(s);
                }
            } catch {s.Close();throw;}
        }
        internal string Invite() {
            lock(gate) {
                if(listener==null || group.members.Length>=Max-1)throw new InvalidOperationException("Sharing is paused or the group is full.");
                var code=Wire.Code(Wire.Random(16));
                invite=Wire.InviteKey(code);
                expires=Format.Now+600;
                string result=group.local.host+" "+code.Substring(0,6);
                for(int i=6;i<26;i+=5)result+="-"+code.Substring(i,5);
                return result;
            }
        }
        internal void CancelInvite() {lock(gate)invite=null;}
        void Stop() {
            localDocker=null;alerts.Clear();
            var old=listener;
            listener=null;invite=null;
            if (old!=null)old.Close();
            foreach (var sock in open.Keys)sock.Close();
            open.Clear();views.Clear();attempts.Clear();retired.Clear();
        }
        internal void Leave() {
            lock(gate) {
                if(group==null)return;
                Store.Remove(FileName);
                Stop();
                group=null;secret=null;Error="";
            }
        }
        internal void Pause() {
            lock(gate) {
                if(group==null)return;
                Commit(group.local,group.members,secret,false);
                Stop();Error="";
            }
        }
        internal void Update(string name,string host,bool resume) {
            lock(gate) {
                if(group==null || disposed)return;
                var me=Identity(new Member{id=group.local.id,os="Windows",name=name,
                    host=listener==null?host:group.local.host});
                Socket fresh=listener==null && resume ? Listen(me.host):null;
                try {
                    Commit(me,group.members,secret,resume || listener!=null);
                    if(fresh!=null)Start(fresh);
                } catch {if(fresh!=null)fresh.Close();throw;}
            }
        }
        internal void Reconnect() {
            lock(gate) {
                if(disposed || group==null || !group.enabled || listener!=null || Format.Now<retry)return;
                retry=Format.Now+8;
                try {Start(Listen(group.local.host));}
                catch(SocketException) {Error="Waiting for saved address or port. Close any other monitor using this address.";}
            }
        }
        public void Dispose() {lock(gate){disposed=true;Stop();}}
        internal void Publish(Snapshot value,int seconds,bool isPaused) {
            lock(gate){data=value;sampleTime=Format.Now;interval=seconds;paused=isPaused;if(paused)localDocker=null;}
        }
        internal View[] Overview() {
            lock(gate) {
                if(group==null)return new View[0];
                return group.members.Select(m=>views.ContainsKey(m.id) ? views[m.id] :
                    new View{Peer=m}).OrderBy(v=>v.Peer.name).ToArray();
            }
        }

        Packet LocalPacket() {
            double age=Format.Now-dockerTime;
            var docker=localDocker==null || paused || age>=20?null:new DockerReport{
                Available=localDocker.Available,Partial=localDocker.Partial,Rows=localDocker.Rows,
                Total=localDocker.Total,Age=(int)age};
            return new Packet{peer=group.local,data=paused || Format.Now-sampleTime<=interval*3+3 ? data:null,
                docker=docker,
                interval=interval,paused=paused,members=group.members.Where(p=>views.ContainsKey(p.id)
                    && Format.Now-views[p.id].Seen<12).ToArray()};
        }
        static string Endpoint(Member p) {return p.id+"@"+p.host;}
        bool Recent(Member p) {
            double until;
            return retired.TryGetValue(Endpoint(p),out until) && until>Format.Now;
        }
        // Only the direct sender provides measurements. Introductions start
        // independent exchanges and never supply somebody else's readings.
        void Learn(Member peer,Member[] advertised,bool join) {
            var me=group.local;
            if (peer.id==me.id || peer.host==me.host || (!join && Recent(peer)))throw new InvalidDataException();
            var others=new List<Member>();
            var previous=new List<Member>();
            bool changed=true;
            foreach(var p in group.members) {
                if(p.id==peer.id || p.host==peer.host) {
                    if(p.id==peer.id && p.host==peer.host)changed=p.name!=peer.name || p.os!=peer.os;
                    else previous.Add(p);
                } else others.Add(p);
            }
            if(others.Count>=Max-1)throw new InvalidDataException("Group full.");
            others.Add(peer);
            if(advertised!=null)foreach(var m in advertised) {
                if(others.Count>=Max-1)break;
                if(m.id==me.id || m.host==me.host || Recent(m) ||
                    previous.Any(p=>p.id==m.id) || others.Any(p=>p.id==m.id || p.host==m.host))continue;
                others.Add(m);
                changed=true;
            }
            if(changed || previous.Count>0) {
                Commit(me,others.ToArray(),secret,true);
                foreach(var k in retired.Where(pair=>pair.Value<=Format.Now).Select(pair=>pair.Key).ToArray())
                    retired.Remove(k);
                foreach(var p in previous) {
                    views.Remove(p.id);retired[Endpoint(p)]=Format.Now+12;
                }
                retired.Remove(Endpoint(peer));
            }
        }
        void Accept(Packet packet,string ip) {
            var peer=Identity(packet.peer);
            if(peer.host!=ip || (packet.interval!=1 && packet.interval!=2 && packet.interval!=5))
                throw new InvalidDataException();
            ValidateMembers(peer,packet.members);
            Check(packet.data);
            Learn(peer,packet.members,false);
            var report=!packet.paused && DockerReport.Valid(packet.docker)?packet.docker:null;
            View previous;
            if(views.TryGetValue(peer.id,out previous) && previous.Docker!=null &&
               Format.Now-previous.Seen<12 && Format.Now-previous.Seen+previous.Docker.Age<20)
                NotifyDocker(peer,previous.Docker,report);
            views[peer.id]=new View{Peer=peer,Data=packet.data,Paused=packet.paused,Seen=Format.Now,
                Docker=report};
        }
        void Incoming(Socket server,Socket client,string ip) {
            try {
                double end=Format.Now+3;
                var preamble=Wire.Read(client,29,end);
                string mode=Encoding.ASCII.GetString(preamble,0,5);
                if(mode!="PLS1M" && mode!="PLS1J")return;
                bool join=mode=="PLS1J";
                byte[] nonce=new byte[24],key;
                Buffer.BlockCopy(preamble,5,nonce,0,24);
                lock(gate) {
                    if(listener!=server || (join && !Pending))return;
                    key=join ? invite:secret;
                }
                byte[] challenge=Wire.Random(24);
                Wire.Send(client,key,Wire.Join(Wire.Bytes("server"),nonce),new Proof{challenge=Wire.Hex(challenge)},end);
                var request=Wire.Join(Wire.Bytes("client"),nonce,challenge);
                var response=Wire.Join(Wire.Bytes("result"),nonce,challenge);
                if(join) {
                    Member peer=Identity(Wire.Receive<Member>(client,key,request,end));
                    Admission reply;
                    lock(gate) {
                        if(listener!=server || invite!=key || !Pending || peer.host!=ip)return;
                        Learn(peer,null,true);
                        invite=null;
                        var list=new List<Member>{group.local};
                        list.AddRange(group.members.Where(p=>p.id!=peer.id));
                        reply=new Admission{key=group.key,members=list.ToArray()};
                    }
                    Wire.Send(client,key,response,reply,end);
                } else {
                    var packet=Wire.Receive<Packet>(client,key,request,end);
                    Packet reply;
                    lock(gate) {
                        if(listener!=server)return;
                        Accept(packet,ip);
                        reply=LocalPacket();
                    }
                    Wire.Send(client,key,response,reply,end);
                }
            } catch(Exception) { /* Invalid or interrupted exchange. No payload is logged. */ }
            finally {client.Close();lock(gate)open.Remove(client);}
        }
        void Dial(Socket server,string ip,Packet packet,byte[] key) {
            Socket client=null;
            try {
                lock(gate) {
                    if(listener!=server || open.Values.Count(s=>s==null)>=8)return;
                    client=new Socket(AddressFamily.InterNetwork,SocketType.Stream,ProtocolType.Tcp);
                    open.Add(client,null);
                }
                var reply=Wire.Exchange<Packet,Packet>(client,packet.peer.host,ip,port,key,packet,false);
                lock(gate)if(listener==server)Accept(reply,ip);
            } catch(Exception) { /* Retry on the next exchange interval. */ }
            finally {if(client!=null){client.Close();lock(gate)open.Remove(client);}}
        }
        void Serve(Socket server) {
            var next=new Dictionary<string,double>();
            try {
                while(true) {
                    lock(gate) {
                        if(listener!=server)return;
                        double now=Format.Now;
                        foreach(var k in next.Where(p=>p.Value<=now).Select(p=>p.Key).ToArray())next.Remove(k);
                        Packet packet=null;
                        var key=secret;
                        int available=8-open.Values.Count(s=>s==null);
                        foreach(var peer in group.members) {
                            if(available<1)break;
                            string ip=peer.host;
                            if(next.ContainsKey(ip))continue;
                            View view;
                            double age=views.TryGetValue(peer.id,out view) ? now-view.Seen:99;
                            if(age<5 && String.CompareOrdinal(group.local.id,peer.id)>0)continue;
                            if(packet==null)packet=LocalPacket();
                            next[ip]=now+(age<12 ? 2 : 4);
                            available--;
                            ThreadPool.QueueUserWorkItem(_=>Dial(server,ip,packet,key));
                        }
                    }
                    if(!server.Poll(450000,SelectMode.SelectRead))continue;
                    Socket client=server.Accept();
                    string remote=((IPEndPoint)client.RemoteEndPoint).Address.ToString();
                    lock(gate) {
                        double now=Format.Now;
                        attempts.RemoveAll(item=>item.Value<now-1);
                        if(listener!=server || !Private(remote,tests) || remote==group.local.host ||
                            open.Values.Count(ip=>ip!=null)>=12 || open.Values.Count(ip=>ip==remote)>=2 ||
                            attempts.Count>=48 || attempts.Count(item=>item.Key==remote)>=5) {
                            client.Close();continue;
                        }
                        attempts.Add(new KeyValuePair<string,double>(remote,now));
                        open[client]=remote;
                    }
                    ThreadPool.QueueUserWorkItem(_=>Incoming(server,client,remote));
                }
            } catch(Exception) {
                lock(gate) if(listener==server) {Stop();Error="Network unavailable. Retrying the saved address.";}
            }
        }
    }
}
