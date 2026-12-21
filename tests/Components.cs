using System;
using System.IO;
using System.Linq;
namespace PulseLite {
    internal static class Components {
        static void Refuse(string path) {
            try {using(Tools.Open(path)){}}
            catch(IOException){return;}
            throw new Exception("Unverified component accepted");
        }
        static void Main() {
            // Run only from a new test directory with authentic setup files absent.
            foreach(string name in new[]{Tools.Driver,Tools.Reader,Tools.Pm}) {
                string file=Tools.FilePath(name);
                Directory.CreateDirectory(Path.GetDirectoryName(file));
                using(var fs=new FileStream(file,FileMode.CreateNew,FileAccess.Write,FileShare.None))fs.WriteByte(1);
                Refuse(name);
                using(var fs=new FileStream(file+".config",FileMode.CreateNew,FileAccess.Write,FileShare.None))fs.WriteByte(2);
                Refuse(name);
            }
            Console.WriteLine("PASS changed components and unexpected sidecar files rejected without execution");
        }
    }
}
