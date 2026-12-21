using System;
using System.Linq;
using System.IO;
using System.Runtime.InteropServices;
namespace PulseLite {
    static class CleanupProbe {
        [DllImport("kernel32.dll",CharSet=CharSet.Unicode)]static extern bool CreateHardLink(string n,string original,IntPtr info);
        static string Create(string folder,string name,int days=15) {
            string path=Path.Combine(folder,name);
            File.WriteAllText(path,"not user data");
            File.SetLastWriteTimeUtc(path,DateTime.UtcNow.AddDays(-days));
            return path;
        }
        static int Main(string[] args) {
            string fake=Directory.CreateDirectory(Path.Combine(Path.GetFullPath(args[0]),Guid.NewGuid().ToString("N"))).FullName;
            var root=Directory.CreateDirectory(Path.Combine(fake,"Temp")).FullName;
            var dumps=Directory.CreateDirectory(Path.Combine(fake,"CrashDumps")).FullName;
            var cleanup=new Cleanup(fake);
            string approved=Create(root,"approved.tmp"),locked=Create(root,"locked.temp"),changed=Create(root,"changed.tmp");
            string other=Create(root,"untouched.txt",400);
            Create(root,".hidden.tmp");Create(root,"recent.tmp",1);Create(root,"young.log",28);
            Create(dumps,"ready.dmp",46);Create(dumps,"wrong.temp",46);Create(root,"ready.log.old",34);
            Create(Directory.CreateDirectory(Path.Combine(root,"subdir")).FullName,"nested.tmp");
            string target=Create(root,"source.tmp");
            if(!CreateHardLink(Path.Combine(root,"alias.tmp"),target,IntPtr.Zero))return 6;
            var scan=cleanup.Scan(()=>false);
            Console.WriteLine("{0} eligible • {1} rejected",scan.Length,cleanup.Skipped);
            foreach(var f in scan)Console.WriteLine(f.Kind+" "+Path.GetFileName(f.Path));
            if(scan.Length!=5)return 1;
            var original=scan.First(f=>f.Path==changed);
            File.WriteAllText(changed,"same length!.");
            File.SetLastWriteTimeUtc(changed,DateTime.FromFileTimeUtc(original.Modified));
            if(cleanup.Remove(original) || !File.Exists(changed))return 2;
            using(var busy=new FileStream(locked,FileMode.Open,FileAccess.Read,FileShare.ReadWrite))
                if(cleanup.Remove(scan.First(f=>f.Path==locked)))return 3;
            if(!cleanup.Remove(scan.First(f=>f.Path==approved)) || File.Exists(approved))return 4;
            if(!File.Exists(other)||!File.Exists(target)||File.ReadAllText(locked)!="not user data")return 5;
            Console.WriteLine("PASS reviewed delete, changed item, locks, age, scope, hard links");
            return 0;
        }
    }
}
