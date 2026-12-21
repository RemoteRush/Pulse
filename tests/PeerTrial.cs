using System;
using System.Linq;
namespace PulseLite {
    static class PeerTrial {
        static Snapshot Sample(int usage) {
            return new Snapshot{cpu=new Device{id="cpu",name="CPU",load=usage,temp=61},
                ram=new Memory{load=50,used=8192,total=16384},gpus=new Device[0],drives=new Device[0]};
        }
        static int Main(string[] args) {
            Store.Root=args[0];
            int port=Int32.Parse(args[1]);
            using (var mesh=new Mesh(port,true)) {
                mesh.Publish(Sample(55),5,false);
                if(!mesh.Joined)mesh.Connect("Lite","127.0.0.2",Console.ReadLine());
                else mesh.Reconnect();
                Console.WriteLine(mesh.Active?mesh.Invite():"paused");
                string cmd;
                while((cmd=Console.ReadLine())!=null) {
                    if(cmd=="quit")break;
                    if(cmd=="pause")mesh.Pause();
                    if(cmd=="resume")mesh.Update("Lite","127.0.0.2",true);
                    if(cmd=="update")mesh.Publish(Sample(78),5,false);
                    if(cmd=="state") {
                        Console.WriteLine((mesh.Active?"active":"paused")+" "+(mesh.Pending?"pending":"closed"));
                        continue;
                    }
                    if(cmd=="leave")mesh.Leave();
                    Console.WriteLine(String.Join(" ",mesh.Overview().Select(v=>v.Peer.name+"="+
                        (v.Data==null ? "waiting":v.Data.cpu.load.ToString())+"-"+v.Status)));
                }
            }
            return 0;
        }
    }
}
