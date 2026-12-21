using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.ServiceProcess;
using System.Text;
using System.Threading;
using Microsoft.Win32;
using Microsoft.Win32.SafeHandles;

namespace PulseLite {
    internal sealed class Thermal {
        const string Service="PulseThermalReader";
        const string Prefix=@"Global\PulseThermalReader.v1.";
        double nextStart,nextCheck,lastChange;
        uint lastSeq;
        internal static bool Installed(string name) {
            object start=Registry.GetValue(@"HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Services\"+name,"Start",null);
            return start is int && (int)start!=4;
        }
        internal static bool NeedsDriver(string cpu) {
            string model=(cpu??"").ToLowerInvariant();
            foreach (string part in new[]{"ryzen","epyc","threadripper","intel","xeon","pentium","celeron","athlon"})
                if (model.Contains(part)) return true;
            return false;
        }
        internal double? Cpu;
        readonly Dictionary<string,double> disks=new Dictionary<string,double>(StringComparer.OrdinalIgnoreCase);
        internal double? Disk(string id,string name) {
            double t;
            return disks.TryGetValue(id,out t) || disks.TryGetValue(name,out t) ? t : (double?)null;
        }
        internal void Parse(string text) {
            int rank=10;
            var main=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var names=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
            foreach (var line in text.Split('\n')) {
                var v=line.Trim().Split('\t');
                double t;
                if (v.Length!=5 || v[2]!="Temperature" ||
                    !Double.TryParse(v[4],NumberStyles.Float,CultureInfo.InvariantCulture,out t) ||
                    !Format.Thermal(t).HasValue) continue;
                var key=v[0].ToLowerInvariant();
                var label=v[3].ToLowerInvariant();
                if (key.Contains("cpu")) {
                    int r=label.Contains("package") || label.Contains("tctl") ? 0 :
                        (label.Contains("tdie") && !label.Contains("ccd") ? 1 : 2);
                    if (r<rank || (r==rank && t>(Cpu??0))) {rank=r; Cpu=t;}
                } else if ((key.StartsWith("/hdd/") || key.StartsWith("/ssd/") ||
                    key.StartsWith("/storage/") || key.StartsWith("/nvme/")) &&
                    !label.Contains("critical") && !label.Contains("threshold") &&
                    !label.Contains("warning") && !label.Contains("limit")) {
                    int index;
                    if(!Int32.TryParse(key.Substring(key.LastIndexOf('/')+1),out index) || index<0)continue;
                    var id="PhysicalDrive"+index;
                    bool primary=label=="temperature" || label=="composite temperature";
                    if (!main.Contains(id) && (primary || !disks.ContainsKey(id))) disks[id]=t;
                    if (primary) main.Add(id);
                    string name=v[1].Trim(),other;
                    if (name.Length>0) names[name]=names.TryGetValue(name,out other) && other!=id ? "" : id;
                }
            }
            foreach(var pair in names) if (pair.Value.Length>0) disks[pair.Key]=disks[pair.Value];
        }
        internal void Read() {
            Cpu=null;
            disks.Clear();
            if(Format.Now<nextCheck)return;
            try {
                using(var active=EventWaitHandle.OpenExisting(Prefix+"Active",EventWaitHandleRights.Modify)) active.Set();
                using(var file=MemoryMappedFile.OpenExisting(Prefix+"Temperatures",MemoryMappedFileRights.Read))
                using(var view=file.CreateViewAccessor(0,65536,MemoryMappedFileAccess.Read)) {
                    for(int pass=0;pass<3;pass++) {
                        uint seq=view.ReadUInt32(0);
                        int n=view.ReadInt32(4);
                        if(seq==0 || (seq&1)!=0 || n<1 || n>65528)continue;
                        var bytes=new byte[n];
                        if(view.ReadArray(8,bytes,0,n)==n && view.ReadUInt32(0)==seq) {
                            if (lastSeq!=seq) {lastSeq=seq;lastChange=Format.Now;}
                            if (Format.Now-lastChange<10)Parse(Encoding.UTF8.GetString(bytes));
                            break;
                        }
                    }
                }
            } catch (WaitHandleCannotBeOpenedException) {
                if (Format.Now<nextStart)return;
                nextStart=Format.Now+12;
                try {
                    if(Installed(Service)) using(var service=new ServiceController(Service))service.Start();
                    else nextCheck=nextStart;
                } catch (Exception) { } // A manual setup action is required if the reader is missing.
            } catch (IOException) {} catch (UnauthorizedAccessException) {}
        }
    }

    internal sealed class Storage {
        [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)]
        static extern SafeFileHandle CreateFile(string path,uint access,uint share,IntPtr sa,uint method,uint flags,IntPtr template);
        [DllImport("kernel32.dll",CharSet=CharSet.Unicode)]
        static extern uint QueryDosDevice(string device,[Out] char[] result,int size);
        [DllImport("kernel32.dll",SetLastError=true)]
        static extern bool DeviceIoControl(SafeFileHandle handle,uint code,byte[] input,int inputSize,
            [Out] byte[] output,int outputSize,out int written,IntPtr overlapped);

        sealed class Disk {
            internal string Id,Model;
            internal int Bus;
            internal readonly List<string> Mounts=new List<string>();
            internal long Last,Idle,Read,Written;
            internal double? Temp;
        }
        readonly byte[] buffer=new byte[4096];
        List<Disk> disks=new List<Disk>();
        double scanAt,thermalAt;
        int Query(string path,uint code,byte[] input=null) {
            using (var handle=CreateFile(@"\\.\"+path,0,3,IntPtr.Zero,3,0,IntPtr.Zero)) {
                int n;
                if (!handle.IsInvalid && DeviceIoControl(handle,code,input,input==null ? 0:input.Length,
                    buffer,buffer.Length,out n,IntPtr.Zero)) return n;
            }
            return 0;
        }
        int Property(string path,params int[] fields) {
            byte[] input=new byte[fields.Length*4];
            Buffer.BlockCopy(fields,0,input,0,input.Length);
            return Query(path,0x2d1400,input);
        }
        void Refresh() {
            var byId=new Dictionary<string,Disk>(StringComparer.OrdinalIgnoreCase);
            foreach (var drive in DriveInfo.GetDrives()) {
                try {
                    if (drive.DriveType!=DriveType.Fixed && drive.DriveType!=DriveType.Removable)continue;
                    string mount=drive.Name.TrimEnd('\\'),id=mount;
                    if (Query(mount,0x560000)>=12 && BitConverter.ToInt32(buffer,0)==1)
                        id="PhysicalDrive"+BitConverter.ToUInt32(buffer,8);
                    Disk disk;
                    if (!byId.TryGetValue(id,out disk)) byId[id]=disk=new Disk{Id=id};
                    disk.Mounts.Add(mount);
                } catch(IOException) {} catch(UnauthorizedAccessException) {}
            }
            char[] names=new char[65536];
            int length=(int)QueryDosDevice(null,names,names.Length);
            foreach(var id in new string(names,0,length).Split('\0')) {
                int index;
                if (!id.StartsWith("PhysicalDrive",StringComparison.Ordinal) ||
                    !Int32.TryParse(id.Substring(13),out index) || index<0 || byId.ContainsKey(id)) continue;
                if (Property(id,0,0,0)>0) byId.Add(id,new Disk{Id=id});
            }
            foreach (var disk in byId.Values) {
                disk.Model=disk.Id;
                int n=Property(disk.Id,0,0,0);
                if (n>=32 && disk.Id.StartsWith("PhysicalDrive",StringComparison.Ordinal)) {
                    disk.Bus=BitConverter.ToInt32(buffer,28);
                    int offset=BitConverter.ToInt32(buffer,16);
                    if (offset>0 && offset<n) {
                        string model=Format.Text(buffer,offset,Math.Min(120,n-offset));
                        if(model!="")disk.Model=model;
                    }
                }
                var old=disks.Find(d=>d.Id==disk.Id && d.Model==disk.Model);
                if(old!=null) {
                    disk.Last=old.Last; disk.Idle=old.Idle;
                    disk.Read=old.Read; disk.Written=old.Written;
                }
            }
            disks=new List<Disk>(byId.Values);
            disks.Sort((a,b)=>String.CompareOrdinal(a.Mounts.Count==0 ? "~"+a.Id:a.Mounts[0],
                b.Mounts.Count==0 ? "~"+b.Id:b.Mounts[0]));
            scanAt=Format.Now+15;
            thermalAt=0;
        }
        double? Temperature(Disk d) {
            if (Property(d.Id,52,0,0)>=28 && BitConverter.ToUInt16(buffer,12)>0) {
                var v=Format.Thermal(BitConverter.ToInt16(buffer,26));
                if (v.HasValue) return v;
            }
            if(d.Bus==17 && Property(d.Id,50,0,3,2,2,0,40,512,0,0,0,0)>=51)
                return Format.Thermal(BitConverter.ToUInt16(buffer,49)-273);
            return null;
        }
        internal Device[] Read(Thermal helper) {
            double now=Format.Now;
            if (now>=scanAt)Refresh();
            var list=new List<Device>();
            foreach (var disk in disks) {
                var data=new Device{id=disk.Id,name=disk.Model};
                int bytes=Query(disk.Id,0x70020);
                if (bytes<64 && disk.Mounts.Count>0) bytes=Query(disk.Mounts[0],0x70020);
                if (bytes>=64) {
                    long read=BitConverter.ToInt64(buffer,0),written=BitConverter.ToInt64(buffer,8);
                    long idle=BitConverter.ToInt64(buffer,32),stamp=BitConverter.ToInt64(buffer,56);
                    if(disk.Last>0 && stamp>disk.Last && read>=disk.Read && written>=disk.Written && idle>=disk.Idle) {
                        double elapsed=stamp-disk.Last;
                        data.load=Math.Max(0,Math.Min(100,100*(1-(idle-disk.Idle)/elapsed)));
                        data.read=(read-disk.Read)*1e7/elapsed;
                        data.write=(written-disk.Written)*1e7/elapsed;
                    }
                    disk.Read=read;disk.Written=written;disk.Last=stamp;disk.Idle=idle;
                } else disk.Last=0;
                if(now>=thermalAt)disk.Temp=Temperature(disk);
                data.temp=disk.Temp??helper.Disk(disk.Id,disk.Model);
                var volumes=new List<Volume>();
                foreach(var path in disk.Mounts) {
                    try {
                        var drive=new DriveInfo(path);
                        if (!drive.IsReady)continue;
                        long cap=drive.TotalSize,used=cap-drive.TotalFreeSpace;
                        if(cap>0 && used>=0) volumes.Add(new Volume{label=path,total=cap,used=used,percent=100.0*used/cap});
                    } catch(IOException){} catch(UnauthorizedAccessException){}
                }
                data.volumes=volumes.ToArray();
                list.Add(data);
            }
            if(now>=thermalAt)thermalAt=now+5;
            return list.ToArray();
        }
    }

    internal sealed class Gpu : IDisposable {
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate IntPtr Allocate(int bytes);
        [DllImport("msvcrt.dll",CallingConvention=CallingConvention.Cdecl)] static extern IntPtr malloc(int bytes);
        const string Adl="atiadlxx.dll", Nv="nvml.dll";
        [DllImport(Adl)] static extern int ADL2_Main_Control_Create(Allocate alloc,int connected,out IntPtr handle);
        [DllImport(Adl)] static extern int ADL2_Main_Control_Destroy(IntPtr handle);
        [DllImport(Adl)] static extern int ADL2_Adapter_NumberOfAdapters_Get(IntPtr handle,out int n);
        [DllImport(Adl)] static extern int ADL2_Adapter_AdapterInfo_Get(IntPtr handle,[Out] byte[] buffer,int size);
        [DllImport(Adl)] static extern int ADL2_New_QueryPMLogData_Get(IntPtr handle,int index,[In,Out] int[] values);
        [DllImport(Nv)] static extern int nvmlInit_v2();
        [DllImport(Nv)] static extern int nvmlShutdown();
        [DllImport(Nv)] static extern int nvmlDeviceGetCount_v2(out uint count);
        [DllImport(Nv)] static extern int nvmlDeviceGetHandleByIndex_v2(uint i,out IntPtr card);
        [DllImport(Nv)] static extern int nvmlDeviceGetName(IntPtr card,[Out] byte[] name,uint count);
        [DllImport(Nv)] static extern int nvmlDeviceGetUtilizationRates(IntPtr card,[Out] uint[] values);
        [DllImport(Nv)] static extern int nvmlDeviceGetTemperature(IntPtr card,int type,out uint value);
        static readonly Allocate allocator=malloc;
        IntPtr adl;
        bool nvidia;
        readonly Dictionary<int,string> radeon=new Dictionary<int,string>();
        readonly Dictionary<IntPtr,string> geforce=new Dictionary<IntPtr,string>();
        internal Gpu() {
            try { AddRadeon(); } catch (DllNotFoundException){} catch(EntryPointNotFoundException){}
            try { AddNvidia(); } catch (DllNotFoundException){} catch(EntryPointNotFoundException){}
        }
        void AddRadeon() {
            IntPtr ctx;
            if (ADL2_Main_Control_Create(allocator,1,out ctx)!=0) return;
            adl=ctx;
            int n;
            if (ADL2_Adapter_NumberOfAdapters_Get(adl,out n)!=0 || n<1 || n>128) return;
            var bytes=new byte[1572*n];
            if (ADL2_Adapter_AdapterInfo_Get(adl,bytes,bytes.Length)!=0)return;
            var seen=new HashSet<string>();
            for (int offset=0;offset<bytes.Length;offset+=1572) {
                int vendor=BitConverter.ToInt32(bytes,offset+276);
                if ((vendor==1002 || vendor==0x1002) && seen.Add(BitConverter.ToString(bytes,offset+264,12)))
                    radeon[BitConverter.ToInt32(bytes,offset+4)]=Format.Text(bytes,offset+280,256);
            }
        }
        void AddNvidia() {
            if (nvmlInit_v2()!=0)return;
            nvidia=true;
            uint n;
            if (nvmlDeviceGetCount_v2(out n)!=0)return;
            for(uint i=0;i<n && i<32;i++) {
                IntPtr card;
                if (nvmlDeviceGetHandleByIndex_v2(i,out card)!=0)continue;
                byte[] name=new byte[128];
                geforce[card]=nvmlDeviceGetName(card,name,128)==0 ? Format.Text(name,0,128) : "NVIDIA GPU";
            }
        }
        internal Device[] Read() {
            var cards=new List<Device>();
            foreach (var pair in radeon) {
                var next=new Device{id="amd"+pair.Key,name=pair.Value};
                var values=new int[513]; values[0]=values.Length*4;
                try {
                    if (ADL2_New_QueryPMLogData_Get(adl,pair.Key,values)==0) {
                        if (values[39]!=0) next.load=Format.Load(values[40]);
                        if (values[17]!=0) next.temp=Format.Thermal(values[18]);
                        if (!next.temp.HasValue && values[57]!=0) next.temp=Format.Thermal(values[58]);
                    }
                } catch (EntryPointNotFoundException) {}
                cards.Add(next);
            }
            foreach (var pair in geforce) {
                var next=new Device{id="nv"+cards.Count,name=pair.Value};
                var utilization=new uint[2];uint temp;
                try {
                    if (nvmlDeviceGetUtilizationRates(pair.Key,utilization)==0) next.load=Format.Load(utilization[0]);
                    if (nvmlDeviceGetTemperature(pair.Key,0,out temp)==0) next.temp=Format.Thermal(temp);
                } catch (EntryPointNotFoundException) {}
                cards.Add(next);
            }
            // Favor dedicated cards on ties, without reordering constantly as load changes.
            cards.Sort((a,b)=>String.CompareOrdinal(
                (a.name=="AMD Radeon(TM) Graphics" ? "1" : "0")+a.id,
                (b.name=="AMD Radeon(TM) Graphics" ? "1" : "0")+b.id));
            return cards.ToArray();
        }
        public void Dispose() {
            if (adl!=IntPtr.Zero) { ADL2_Main_Control_Destroy(adl); adl=IntPtr.Zero; }
            if (nvidia) { nvmlShutdown(); nvidia=false; }
        }
    }

    internal sealed class Sampler : IDisposable {
        [StructLayout(LayoutKind.Sequential)]
        struct Status {
            internal uint Length,Load;
            internal ulong Total,Available,Pagefile,FreePage,Virtual,FreeVirtual,Extended;
        }
        [DllImport("kernel32.dll")] static extern bool GlobalMemoryStatusEx(ref Status status);
        [DllImport("kernel32.dll")] static extern bool GetSystemTimes(out long idle,out long kernel,out long user);
        readonly Thermal service=new Thermal();
        readonly Gpu graphics=new Gpu();
        readonly Storage storage=new Storage();
        readonly string name;
        long idle,total;
        internal Sampler() {
            name=Format.Clean(Registry.GetValue(@"HKEY_LOCAL_MACHINE\HARDWARE\DESCRIPTION\System\CentralProcessor\0",
                "ProcessorNameString","Processor") as string,110);
            Cpu();
        }
        double? Cpu() {
            long a,b,c;
            if (!GetSystemTimes(out a,out b,out c)) return null;
            long t=b+c;
            double? load=total>0 && t>total ? Format.Load(Math.Max(0,100.0*(1.0-(a-idle)/(double)(t-total)))) : null;
            idle=a;total=t;
            return load;
        }
        internal Snapshot Sample() {
            double? usage=Cpu();
            var memory=new Status{Length=(uint)Marshal.SizeOf(typeof(Status))};
            if(!GlobalMemoryStatusEx(ref memory) || memory.Total==0) throw new IOException("RAM sample unavailable.");
            long cap=(long)memory.Total,used=cap-(long)memory.Available;
            var ram=new Memory{total=cap,used=used,load=100.0*used/cap};
            var data=new Snapshot{cpu=new Device{id="cpu",name=name,load=usage},ram=ram};
            try { service.Read(); data.cpu.temp=service.Cpu; } catch (Exception) {}
            try {data.gpus=graphics.Read();} catch (Exception) {data.gpus=new Device[0];}
            try {data.drives=storage.Read(service);} catch (Exception){data.drives=new Device[0];}
            return data;
        }
        public void Dispose() {graphics.Dispose();}
    }
}
