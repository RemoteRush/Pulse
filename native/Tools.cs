using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using Microsoft.Win32.SafeHandles;

namespace PulseLite {
    internal static class Tools {
        [DllImport("kernel32.dll",CharSet=CharSet.Unicode)]
        static extern uint GetFinalPathNameByHandle(SafeFileHandle file,StringBuilder text,uint length,uint options);
        internal const string Pm=@"FrameRate\PresentMon-2.6.1-x64.exe";
        internal const string Driver=@"Drivers\PawnIO_setup.exe";
        internal const string Reader="PulseSensorSetup.exe";
        internal static string FilePath(string relative) {return relative==PawnInstaller.Cache?Store.PathFor(relative):Path.Combine(Store.Base,relative);}
        internal static bool Has(string relative) {return File.Exists(FilePath(relative));}

        // Supported setup actions have fixed local paths, digests and arguments.
        internal static FileStream Open(string relative) {
            string digest;
            switch(relative) {
                case Pm: digest=Pins.Frames; break;
                case PawnInstaller.Cache:
                case Driver: digest=Pins.Driver; break;
                case Reader: digest=Pins.Reader; break;
                default: throw new InvalidOperationException("Unknown component.");
            }
            string path=FilePath(relative);
            if(path.StartsWith(@"\\") || !File.Exists(path))throw new IOException("Extract the Pulse offline kit to a local folder first.");
            foreach (string suffix in new[]{".local",".config",".manifest"})
                if(File.Exists(path+suffix) || Directory.Exists(path+suffix)) throw new IOException("Use a clean folder for Pulse.");
            if((File.GetAttributes(path)&FileAttributes.ReparsePoint)!=0)throw new IOException("Unexpected file link.");
            var file=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read);
            try {
                var name=new StringBuilder(4096);
                uint count=GetFinalPathNameByHandle(file.SafeFileHandle,name,4096,0);
                if (count<5 || count>=4096 || !String.Equals(@"\\?\"+path,name.ToString(),StringComparison.OrdinalIgnoreCase) ||
                    file.Length<1 || file.Length>33554432)throw new IOException("Unexpected component path or size.");
                using(var sha=SHA256.Create()) {
                    var hash=BitConverter.ToString(sha.ComputeHash(file)).Replace("-","");
                    if(!String.Equals(digest,hash,StringComparison.OrdinalIgnoreCase))throw new IOException("Component verification failed. Extract the original offline kit.");
                }
                return file;
            } catch {file.Dispose();throw;}
        }
        internal static int Setup(bool driver,string installer) {
            if(driver && (installer!=Driver && installer!=PawnInstaller.Cache))
                throw new IOException("Check the PawnIO installer first.");
            if(driver && PawnInstaller.ServiceState("PawnIO")!=0)
                throw new IOException("PawnIO status changed. Reopen Help & sensors.");
            string file=driver?installer:Reader;
            using(Open(file))
            using(var process=Process.Start(new ProcessStartInfo(FilePath(file),driver?"":"/install") {
                Verb="runas",UseShellExecute=true,WorkingDirectory=Environment.SystemDirectory,
                WindowStyle=driver?ProcessWindowStyle.Normal:ProcessWindowStyle.Hidden
            })) {
                if(process==null)throw new IOException("Setup could not start.");
                process.WaitForExit();
                return process.ExitCode;
            }
        }
    }
}
