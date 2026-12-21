using System;
using System.IO;
using System.Text;
namespace PulseLite {
    class ProtocolProbe {
        public static void Main() {
            byte[] key=Wire.Decode(Console.ReadLine());
            byte[] other=Wire.Bytes(Console.ReadLine());
            byte[] context=Wire.Bytes("test-data");
            var data=Wire.Open(key,other,context);
            Console.WriteLine(Encoding.ASCII.GetString(Wire.Seal(key,Wire.Join(context,data))));
            Console.WriteLine(Wire.Hex(Wire.InviteKey(Console.ReadLine())));
            bool rejected=false;
            try {Wire.Open(key,other,Wire.Bytes("stale"));} catch(InvalidDataException){rejected=true;}
            if(!rejected)throw new Exception("Context check failed");
        }
    }
}
