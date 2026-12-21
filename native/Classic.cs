using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Runtime.Serialization.Json;


namespace PulseLite {
    // Explicit local migration. Never import credentials or change sharing state.
    public static class Classic {
#pragma warning disable 0649 // Assigned by the JSON serializer
        public sealed class Config {
            public int interval,overlay_corner,overlay_display,overlay_size,overlay_opacity;
            public bool fahrenheit,top,center,record_games;
            public bool? tray,overlay_auto,overlay_follow;
            public string fps_prepare;
            public string[] overlay_metrics,closed,overlay_hidden_drives;
            public Dictionary<string,bool> overlay_rules;
        }
#pragma warning restore 0649
        internal static Options Convert(byte[] bytes) {
            var settings=new DataContractJsonSerializerSettings {UseSimpleDictionaryFormat=true,MaxItemsInObjectGraph=2048};
            var reader=new DataContractJsonSerializer(typeof(Config),settings);
            Config c;
            using(var stream=new MemoryStream(bytes))c=(Config)reader.ReadObject(stream);
            var o=new Options{Fahrenheit=c.fahrenheit,Top=c.top,Center=c.center,ExitOnClose=c.tray==false,
                AutoOverlay=c.overlay_auto!=false,RecordGames=c.record_games};
            if(c.interval==2 || c.interval==5)o.Interval=c.interval;
            if(c.overlay_corner>=0 && c.overlay_corner<4)o.Corner=c.overlay_corner;
            if(c.overlay_size>=0 && c.overlay_size<3)o.Size=c.overlay_size;
            if(c.overlay_follow==false && c.overlay_display>=0 && c.overlay_display<63)o.Screen=c.overlay_display+1;
            if(Options.Opacities.Contains(c.overlay_opacity))o.OverlayOpacity=c.overlay_opacity;
            string program=c.fps_prepare??"";
            if(Options.ValidPrepared(program))o.PreparedProgram=program;
            int metrics=Mask(c.overlay_metrics,"fps","gpu_load","gpu_temp","cpu_load","cpu_temp","ram_used","ram_load","drive_load","drive_temp");
            if(metrics!=0)o.Metrics=metrics;
            o.Closed=Mask(c.closed,"cpu","gpu","ram","disk");
            if(c.overlay_rules!=null)foreach(var pair in c.overlay_rules)o.SetGame(pair.Key,pair.Value);
            if(c.overlay_hidden_drives!=null)foreach(string id in c.overlay_hidden_drives.Take(128))
                if(!String.IsNullOrEmpty(id) && id==Format.Clean(id,64) && !id.Contains("="))o.Hidden.Add(id);
            return o;
        }
        static int Mask(string[] selected,params string[] names) {
            int bits=0;
            if(selected!=null)for(int i=0;i<names.Length;i++)if(selected.Contains(names[i]))bits|=1<<i;
            return bits;
        }
        internal static int Import() {
            if(Store.Read("settings.ini")!=null)return 2;
            string root=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"PulseMonitor");
            var options=Convert(Store.ReadLocal(Path.Combine(root,"preferences.json")));
            var activity=new ActivityLog();
            string history=Path.Combine(root,"activity.json");
            if(File.Exists(history) && Store.Read("activity.log")==null) {
                try {
                    var rows=Wire.Parse<string[][]>(Store.ReadLocal(history));
                    foreach(var row in rows.Skip(Math.Max(0,rows.Length-159)))
                        if(row!=null && row.Length==3)activity.Entries.Enqueue(Format.Clean(String.Join("  ·  ",row),190));
                } catch(Exception){activity.Add("Pulse","Previous activity could not be imported.");}
            }
            options.Save();
            activity.Add("Settings","Imported Pulse Classic preferences. Network membership was left unchanged.");
            activity.Flush(true);
            return 0;
        }
    }
}
