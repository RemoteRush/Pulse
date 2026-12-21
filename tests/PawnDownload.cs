using System;
using System.IO;
namespace PulseLite {
    // Opt-in integration check. Never launches or elevates the downloaded file.
    static class PawnDownload {
        static void Main() {
            Store.Root=Path.Combine(Store.Base,"probe-"+Guid.NewGuid().ToString("N"));
            int requests=0;
            Action count=()=>requests++;
            if(PawnInstaller.Prepare(count)!=PawnInstaller.Cache || requests!=1)
                throw new Exception("Expected a verified fresh download");
            using(var file=Tools.Open(PawnInstaller.Cache))
                Console.WriteLine("Verified download: "+file.Length+" bytes");
            if(PawnInstaller.Prepare(count)!=PawnInstaller.Cache || requests!=1)
                throw new Exception("Cache not reused");
            Console.WriteLine("PASS verified cache reuse");
        }
    }
}
