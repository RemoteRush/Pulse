using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Runtime.Serialization.Json;
using System.Security.Cryptography;
using System.Text;
using System.Xml;

namespace PulseLite {
    // Fixed wire types. Deserialization is bounded and happens only after MAC and context checks.
    public class Member {
        public string id,name,host,os;
    }
    public sealed class Packet {
        public Member peer;
        public Member[] members;
        public Snapshot data;
        public DockerReport docker;
        public int interval;
        public bool paused;
    }
    public sealed class Admission {
        public string key;
        public Member[] members;
    }
    public sealed class Proof { public string challenge; }
    public sealed class GroupState {
        public Member local;
        public string key;
        public Member[] members;
        public bool enabled,shareDocker;
    }
    internal static class Wire {
        internal const int Max=131072;
        static readonly Encoding Utf8=new UTF8Encoding(false,true);
        static readonly string Alphabet="ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
        internal static byte[] Random(int length) {
            var data=new byte[length];
            using(var rng=RandomNumberGenerator.Create())rng.GetBytes(data);
            return data;
        }
        internal static string Hex(byte[] input) {
            return BitConverter.ToString(input).Replace("-","").ToLowerInvariant();
        }
        internal static byte[] Challenge(string input) {
            if (input==null || input.Length!=48)throw new InvalidDataException();
            byte[] output=new byte[24];
            for(int i=0;i<24;i++)output[i]=Convert.ToByte(input.Substring(2*i,2),16);
            return output;
        }
        internal static string Encode(byte[] raw) {
            return Convert.ToBase64String(raw).Replace('+','-').Replace('/','_');
        }
        internal static byte[] Decode(string token) {
            return Convert.FromBase64String(token.Replace('-','+').Replace('_','/'));
        }
        internal static byte[] Join(params byte[][] arrays) {
            int length=0;
            foreach(var a in arrays)length=checked(length+a.Length);
            byte[] result=new byte[length];
            int p=0;
            foreach(var a in arrays){Buffer.BlockCopy(a,0,result,p,a.Length);p+=a.Length;}
            return result;
        }
        internal static byte[] Bytes(string s) {return Utf8.GetBytes(s);}
        static byte[] Slice(byte[] a,int start,int length) {
            if(start<0 || length<0 || start>a.Length-length)throw new InvalidDataException();
            var result=new byte[length];
            Buffer.BlockCopy(a,start,result,0,length);
            return result;
        }
        internal static string Code(byte[] bytes) {
            if(bytes.Length!=16)throw new ArgumentException();
            int bits=0,pool=0;
            var output=new StringBuilder();
            foreach(byte b in bytes) {
                pool=(pool<<8)|b;bits+=8;
                while(bits>=5){bits-=5;output.Append(Alphabet[(pool>>bits)&31]);}
            }
            if(bits>0)output.Append(Alphabet[(pool<<(5-bits))&31]);
            return output.ToString();
        }
        internal static byte[] InviteKey(string code) {
            if(code==null || code.Length>90)throw new InvalidDataException("Check the invitation.");
            code=code.Replace("-","").Replace(" ","").ToUpperInvariant();
            if(code.Length!=26)throw new InvalidDataException("Use the entire invitation code.");
            int bits=0,pool=0,j=0;
            var raw=new byte[16];
            foreach(char ch in code) {
                int v=Alphabet.IndexOf(ch);
                if(v<0)throw new InvalidDataException("Invalid invitation.");
                pool=(pool<<5)|v;bits+=5;
                if(bits>=8){bits-=8;raw[j++]=(byte)(pool>>bits);}
            }
            if(Code(raw)!=code)throw new InvalidDataException("Invalid invitation.");
            using(var sha=SHA256.Create())return sha.ComputeHash(Join(Bytes("Pulse invite v1"),raw));
        }

        internal static byte[] Json<T>(T obj) {
            using(var buffer=new MemoryStream()) {
                var formatter=new DataContractJsonSerializer(typeof(T));
                formatter.WriteObject(buffer,obj);
                if (buffer.Length>Max)throw new InvalidDataException();
                return buffer.ToArray();
            }
        }
        internal static T Parse<T>(byte[] raw) {
            if (raw.Length>Max)throw new InvalidDataException();
            var quotas=new XmlDictionaryReaderQuotas{MaxDepth=12,MaxArrayLength=2048,MaxStringContentLength=8192,
                MaxBytesPerRead=8192,MaxNameTableCharCount=16384};
            var settings=new DataContractJsonSerializerSettings {MaxItemsInObjectGraph=4096};
            using(var reader=JsonReaderWriterFactory.CreateJsonReader(raw,quotas))
                return (T)new DataContractJsonSerializer(typeof(T),settings).ReadObject(reader);
        }

        // Fernet v0x80 interoperability. Fresh IVs, HMAC-SHA256 over the whole
        // versioned ciphertext, no decoding of unauthenticated payload bytes.
        static byte[] Crypt(byte[] key,byte[] iv,byte[] input,bool encrypt) {
            using(var aes=Aes.Create()) {
                aes.Mode=CipherMode.CBC;
                aes.Padding=PaddingMode.PKCS7;
                aes.Key=Slice(key,16,16);
                aes.IV=iv;
                using(var transform=encrypt?aes.CreateEncryptor():aes.CreateDecryptor())
                    return transform.TransformFinalBlock(input,0,input.Length);
            }
        }
        internal static byte[] Seal(byte[] key,byte[] raw) {
            if (key.Length!=32 || raw.Length>Max)throw new InvalidDataException();
            byte[] iv=Random(16);
            var seconds=DateTimeOffset.UtcNow.ToUnixTimeSeconds();
            byte[] stamp=BitConverter.GetBytes(IPAddress.HostToNetworkOrder(seconds));
            byte[] blob=Join(new byte[]{128},stamp,iv,Crypt(key,iv,raw,true));
            using(var mac=new HMACSHA256(Slice(key,0,16)))
                return Bytes(Encode(Join(blob,mac.ComputeHash(blob))));
        }
        internal static byte[] Open(byte[] key,byte[] token,byte[] context) {
            if (key.Length!=32 || token.Length>Max) throw new InvalidDataException();
            byte[] blob=Decode(Utf8.GetString(token));
            if (blob.Length<73 || blob[0]!=128 || (blob.Length-57)%16!=0)throw new InvalidDataException();
            int n=blob.Length-32;
            using(var mac=new HMACSHA256(Slice(key,0,16))) {
                byte[] tag=mac.ComputeHash(blob,0,n);
                int mismatch=0;
                for (int i=0;i<tag.Length;i++)mismatch|=tag[i]^blob[n+i];
                if(mismatch!=0)throw new InvalidDataException();
            }
            var plain=Crypt(key,Slice(blob,9,16),Slice(blob,25,n-25),false);
            if (plain.Length<context.Length)throw new InvalidDataException();
            for(int i=0;i<context.Length;i++)if(plain[i]!=context[i])throw new InvalidDataException();
            return Slice(plain,context.Length,plain.Length-context.Length);
        }

        static int Timeout(double end) {
            int ms=(int)((end-Format.Now)*1000);
            if(ms<1)throw new TimeoutException();
            return ms;
        }
        internal static byte[] Read(Socket s,int size,double end) {
            if(size<1 || size>Max) throw new InvalidDataException();
            var data=new byte[size];
            int n=0;
            while(n<size) {
                s.ReceiveTimeout=Timeout(end);
                int got=s.Receive(data,n,size-n,SocketFlags.None);
                if(got==0)throw new EndOfStreamException();
                n+=got;
            }
            return data;
        }
        static void Write(Socket s,byte[] data,double end) {
            int n=0;
            while(n<data.Length) {
                s.SendTimeout=Timeout(end);
                int sent=s.Send(data,n,data.Length-n,SocketFlags.None);
                if(sent==0)throw new EndOfStreamException();
                n+=sent;
            }
        }
        internal static void Send<T>(Socket s,byte[] key,byte[] context,T obj,double end) {
            var token=Seal(key,Join(context,Json(obj)));
            if(token.Length>Max)throw new InvalidDataException();
            Write(s,Join(BitConverter.GetBytes(IPAddress.HostToNetworkOrder(token.Length)),token),end);
        }
        internal static T Receive<T>(Socket s,byte[] key,byte[] context,double end) {
            int size=IPAddress.NetworkToHostOrder(BitConverter.ToInt32(Read(s,4,end),0));
            return Parse<T>(Open(key,Read(s,size,end),context));
        }
        internal static T Exchange<T,U>(Socket s,string local,string target,int port,byte[] key,U packet,bool join) {
            double end=Format.Now+3;
            s.Bind(new IPEndPoint(IPAddress.Parse(local),0));
            var pending=s.BeginConnect(new IPEndPoint(IPAddress.Parse(target),port),null,null);
            using(var wait=pending.AsyncWaitHandle)
                if(!wait.WaitOne(Timeout(end)))throw new TimeoutException();
            s.EndConnect(pending);
            var nonce=Random(24);
            Write(s,Join(Bytes(join?"PLS1J":"PLS1M"),nonce),end);
            var proof=Receive<Proof>(s,key,Join(Bytes("server"),nonce),end);
            var challenge=Challenge(proof.challenge);
            Send(s,key,Join(Bytes("client"),nonce,challenge),packet,end);
            return Receive<T>(s,key,Join(Bytes("result"),nonce,challenge),end);
        }
    }
}
