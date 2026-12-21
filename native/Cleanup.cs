using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;
using Microsoft.Win32.SafeHandles;

namespace PulseLite {
    // Cleanup is scoped to a fixed list of immediate children. No command line or
    // peer can supply a path. The same exclusive handle validates and deletes it.
    internal sealed class Junk {
        internal string Kind,Path;
        internal long Size,Modified,Created,Changed;
        internal ulong Index,Parent;
        internal uint Volume;
        internal bool Same(Junk j) {
            return j!=null && Kind==j.Kind && Path==j.Path && Size==j.Size && Modified==j.Modified &&
                   Created==j.Created && Changed==j.Changed && Index==j.Index && Parent==j.Parent && Volume==j.Volume;
        }
    }
    internal sealed class Cleanup {
        const string Kernel="kernel32.dll";
        [StructLayout(LayoutKind.Sequential,Pack=4)]
        struct Details {
            public FileAttributes Attributes;
            public long Created,Accessed,Modified;
            public uint Volume,SizeHi,SizeLo,Links,IndexHi,IndexLo;
            public ulong Identity {get{return ((ulong)IndexHi<<32)+IndexLo;}}
        }
        [StructLayout(LayoutKind.Sequential)]
        struct Basic {
            public long Creation,Access,Write,Change;
            public uint Attributes;
        }
        [DllImport(Kernel,CharSet=CharSet.Unicode)]
        static extern SafeFileHandle CreateFile(string path,uint access,uint share,IntPtr sa,uint how,uint flags,IntPtr template);
        [DllImport(Kernel,CharSet=CharSet.Unicode)]
        static extern uint GetFinalPathNameByHandle(SafeFileHandle file,StringBuilder result,uint size,uint flags);
        [DllImport(Kernel)] static extern bool GetFileInformationByHandle(SafeFileHandle h,out Details info);
        [DllImport(Kernel)] static extern bool GetFileInformationByHandleEx(SafeFileHandle h,int type,out Basic info,uint len);
        [DllImport(Kernel)] static extern bool SetFileInformationByHandle(SafeFileHandle h,int kind,ref byte remove,uint length);
        [DllImport(Kernel)] static extern IntPtr LocalFree(IntPtr p);
        [DllImport("advapi32.dll")] static extern uint GetSecurityInfo(SafeFileHandle h,uint type,uint details,
            out IntPtr owner,IntPtr group,IntPtr acl,IntPtr audit,out IntPtr descriptor);

        readonly Dictionary<string,bool> roots=new Dictionary<string,bool>(StringComparer.OrdinalIgnoreCase);
        readonly SecurityIdentifier user;
        internal int Skipped;
        internal bool Limited;
        internal Cleanup() : this(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData)) {}
        // The test assembly passes a disposable fake LocalAppData tree.
        internal Cleanup(string local) {
            using(var identity=WindowsIdentity.GetCurrent())user=identity.User;
            if(!Path.IsPathRooted(local) || local.StartsWith(@"\\") || local.Length<4)return;
            roots.Add(Path.Combine(local,"Temp"),false);
            foreach(var d in new[]{"CrashDumps",@"Google\Chrome\User Data\Crashpad\reports",
                @"Microsoft\Edge\User Data\Crashpad\reports"})roots.Add(Path.Combine(local,d),true);
        }
        bool Owned(SafeFileHandle handle) {
            IntPtr owner,descriptor;
            if(GetSecurityInfo(handle,1,1,out owner,IntPtr.Zero,IntPtr.Zero,IntPtr.Zero,out descriptor)!=0)return false;
            try {return owner!=IntPtr.Zero && user.Equals(new SecurityIdentifier(owner));}
            finally {LocalFree(descriptor);}
        }
        static bool Exact(SafeFileHandle h,string target) {
            if(h.IsInvalid)return false;
            var path=new StringBuilder(4096);
            uint length=GetFinalPathNameByHandle(h,path,4096,0);
            return length>4 && length<4096 && String.Equals(path.ToString(),@"\\?\"+target,StringComparison.OrdinalIgnoreCase);
        }
        static bool Direct(string directory) {
            for(var parent=new DirectoryInfo(directory);parent!=null;parent=parent.Parent) {
                var a=parent.Attributes;
                if((a&(FileAttributes.Directory|FileAttributes.ReparsePoint))!=FileAttributes.Directory)return false;
            }
            return true;
        }
        string Kind(string name) {
            bool reports;
            if(!roots.TryGetValue(Path.GetDirectoryName(name),out reports) || name!=Format.Clean(name,259) ||
               Path.GetFullPath(name)!=name)return null;
            string leaf=Path.GetFileName(name).ToLowerInvariant();
            if(leaf=="" || leaf[0]=='.' || leaf.Contains(":"))return null;
            if(reports)return leaf.EndsWith(".dmp") || leaf.EndsWith(".mdmp")?"Crash report":null;
            if(leaf.EndsWith(".tmp") || leaf.EndsWith(".temp"))return "Temporary";
            if(leaf.EndsWith(".log") || leaf.EndsWith(".log.old"))return "Log";
            return null;
        }
        static bool Old(string kind,long stamp) {
            return stamp>0 && stamp<=DateTime.UtcNow.AddDays(kind=="Temporary"?-7:-30).ToFileTimeUtc();
        }
        Junk Inspect(string name,string kind,Junk approved) {
            bool deleting=approved!=null;
            string root=Path.GetDirectoryName(name);
            if(kind==null || kind!=Kind(name) || !Direct(root))return null;
            using(var folder=CreateFile(root,0x80,3,IntPtr.Zero,3,0x02200000,IntPtr.Zero)) {
                Details parent;
                if(!Exact(folder,root) || !GetFileInformationByHandle(folder,out parent) ||
                    (parent.Attributes&(FileAttributes.Directory|FileAttributes.ReparsePoint))!=FileAttributes.Directory)return null;
                uint access=0x20080u|(deleting?0x10000u:0u);
                using(var file=CreateFile(name,access,deleting?0u:7u,IntPtr.Zero,3,0x00200000,IntPtr.Zero)) {
                    Details data;
                    Basic times;
                    if(!Exact(file,name) || !GetFileInformationByHandle(file,out data) ||
                        !GetFileInformationByHandleEx(file,0,out times,(uint)Marshal.SizeOf(typeof(Basic))))return null;
                    const FileAttributes blocked=FileAttributes.Directory|FileAttributes.ReparsePoint|FileAttributes.Hidden|
                        FileAttributes.Offline|FileAttributes.ReadOnly|FileAttributes.System|FileAttributes.Device;
                    if((data.Attributes&blocked)!=0 || data.Links!=1 || data.Volume!=parent.Volume ||
                        !Old(kind,data.Modified) || !Owned(file) || data.SizeHi>=0x80000000)return null;
                    var item=new Junk{Kind=kind,Path=name,Size=((long)data.SizeHi<<32)+data.SizeLo,
                        Created=data.Created,Modified=data.Modified,Changed=times.Change,
                        Index=data.Identity,Parent=parent.Identity,Volume=data.Volume};
                    if(deleting) {
                        byte disposition=1;
                        if(!approved.Same(item) || !SetFileInformationByHandle(file,4,ref disposition,1))return null;
                    }
                    return item;
                }
            }
        }
        internal Junk[] Scan(Func<bool> canceled) {
            var files=new List<Junk>();
            Skipped=0;Limited=false;
            int visited=0;
            foreach(string root in roots.Keys) {
                try {
                    if(!Directory.Exists(root))continue;
                    if(!Direct(root)){Skipped++;continue;}
                    foreach(var file in Directory.EnumerateFiles(root,"*",SearchOption.TopDirectoryOnly)) {
                        if(++visited>100000 || files.Count>=10000 || canceled()){Limited=true;break;}
                        try {
                            string kind=Kind(file);
                            if(kind==null || !Old(kind,File.GetLastWriteTimeUtc(file).ToFileTimeUtc()))continue;
                            var snapshot=Inspect(file,kind,null);
                            if(snapshot!=null)files.Add(snapshot);else Skipped++;
                        } catch(Exception) {Skipped++;}
                    }
                    if(Limited)break;
                } catch(Exception) {Skipped++;}
            }
            return files.OrderByDescending(f=>f.Size).ToArray();
        }
        internal bool Remove(Junk file) {
            try {return file!=null && Inspect(file.Path,file.Kind,file)!=null;}
            catch(Exception){return false;}
        }
    }
}
