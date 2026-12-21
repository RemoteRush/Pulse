using System;
using System.IO;
using System.Net;
using System.Security.Cryptography;

namespace PulseLite {
    // Only the vendor release pinned in sensor_setup.py can reach setup.
    internal static class PawnInstaller {
        internal const string Cache="PawnIO-2.2.0-setup.exe";
        const string Url="https://github.com/namazso/PawnIO.Setup/releases/download/2.2.0/PawnIO_setup.exe";
        internal const int Size=3410960;
        internal static int ServiceState(string name) {
            try {
                using(var key=Microsoft.Win32.Registry.LocalMachine.OpenSubKey(
                    @"SYSTEM\CurrentControlSet\Services\"+name)) {
                    if(key==null)return 0;
                    object start=key.GetValue("Start");
                    return !(start is int)?-2:(int)start==4?-1:1;
                }
            }catch(Exception){return -2;}
        }
        internal static bool Needed(Device cpu,int misses,int state) {
            return state==0 && misses>=3 && cpu!=null && !cpu.temp.HasValue && Thermal.NeedsDriver(cpu.name);
        }
        internal static bool Allowed(Uri uri) {
            return uri.IsAbsoluteUri && uri.Scheme=="https" && uri.IsDefaultPort && uri.UserInfo.Length==0 &&
                (uri.Host=="github.com" || uri.Host=="release-assets.githubusercontent.com" ||
                 uri.Host=="objects.githubusercontent.com");
        }
        internal static byte[] Read(Stream input) {
            var data=new byte[Size];
            int used=0;
            while(used<Size) {
                int n=input.Read(data,used,Size-used);
                if(n==0)throw new InvalidDataException();
                used+=n;
            }
            if(input.ReadByte()!=-1)throw new InvalidDataException();
            using(var sha=SHA256.Create())
                if(!String.Equals(BitConverter.ToString(sha.ComputeHash(data)).Replace("-",""),
                    Pins.Driver,StringComparison.OrdinalIgnoreCase))throw new InvalidDataException();
            return data;
        }
        static byte[] Fetch() {
            // The framework compiler can default to legacy TLS on Windows.
            if(ServicePointManager.SecurityProtocol!=(SecurityProtocolType)0)
                ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;
            var uri=new Uri(Url);
            for(int hop=0;hop<4 && Allowed(uri);hop++) {
                var request=(HttpWebRequest)WebRequest.Create(uri);
                request.AllowAutoRedirect=false;
                request.UserAgent="Pulse-PawnIO-Setup";
                request.Timeout=15000;
                request.ReadWriteTimeout=15000;
                using(var response=(HttpWebResponse)request.GetResponse()) {
                    int code=(int)response.StatusCode;
                    if(code==301 || code==302 || code==303 || code==307 || code==308) {
                        uri=new Uri(uri,response.Headers["Location"]??"");
                        continue;
                    }
                    if(code!=200 || (response.ContentLength>=0 && response.ContentLength!=Size))
                        throw new InvalidDataException();
                    using(var input=response.GetResponseStream())return Read(input);
                }
            }
            throw new InvalidDataException();
        }
        internal static bool Valid(string file) {
            try {using(Tools.Open(file))return true;}
            catch(IOException){return false;}
            catch(UnauthorizedAccessException){return false;}
        }
        internal static string Prepare(Action downloading) {
            if(Valid(Tools.Driver))return Tools.Driver;
            if(Valid(Cache))return Cache;
            downloading();
            byte[] data=Fetch();
            Store.WriteInstaller(data);
            using(Tools.Open(Cache))return Cache;
        }
    }
}
