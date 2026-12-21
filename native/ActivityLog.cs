using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using System.Text;
using System.Windows.Forms;

namespace PulseLite {
    internal sealed class ActivityLog {
        const string File="activity.log";
        const int Limit=160;
        internal readonly Queue<string> Entries=new Queue<string>();
        internal int Revision;
        internal string Error="";
        bool dirty;
        double nextSave;

        internal ActivityLog() {
            try {
                var bytes=Store.Read(File);
                if(bytes==null)return;
                var rows=Encoding.UTF8.GetString(bytes).Split(new[]{'\n'},StringSplitOptions.RemoveEmptyEntries);
                foreach(string row in rows.Skip(Math.Max(0,rows.Length-Limit)))Entries.Enqueue(Format.Clean(row,190));
            } catch(System.IO.IOException){Error="Previous activity could not be read.";}
            catch(UnauthorizedAccessException){Error="Previous activity could not be read.";}
        }
        internal void Add(string category,string what) {
            if(Entries.Count==Limit)Entries.Dequeue();
            Entries.Enqueue(DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss")+"  ·  "+category+"  ·  "+Format.Clean(what,130));
            Revision++;dirty=true;
        }
        internal void Flush(bool force=false) {
            if(!dirty || (!force && Format.Now<nextSave))return;
            try {
                Store.Write(File,Encoding.UTF8.GetBytes(String.Join("\n",Entries)));
                dirty=false;Error="";
            } catch(System.IO.IOException){Error="Activity could not be saved.";}
            catch(UnauthorizedAccessException){Error="Activity could not be saved.";}
            nextSave=Format.Now+(dirty?15:3);
        }
    }
    internal sealed class ActivityWindow : Form {
        readonly ActivityLog activity;
        readonly Label status;
        readonly ListBox list;
        readonly Choice filter;
        readonly Timer timer=new Timer{Interval=660};
        int revision=-1;
        internal ActivityWindow(ActivityLog value) {
            activity=value;
            Ui.Window(this,"Pulse  ·  Activity log");
            ClientSize=new Size(Ui.P(780),Ui.P(482));
            FormBorderStyle=FormBorderStyle.FixedDialog;
            MaximizeBox=false;MinimizeBox=false;ShowInTaskbar=false;
            Ui.Caption(this,"Activity log",20,14,190,31,20,true);
            Ui.Caption(this,"Recent Pulse actions and errors stay on this PC.",20,52,721,28,14);
            filter=Ui.Select(this,new[]{"All events","Pulse","Settings","Sensors","FPS","Overlay","Game sessions","Optimizer","Command Center"},0,546,16,214);
            filter.SelectedIndexChanged+=(s,e)=>{revision=-1;RefreshLog();};
            list=new ListBox{BackColor=Ui.Panel,ForeColor=Ui.Ink,BorderStyle=BorderStyle.FixedSingle,
                IntegralHeight=false,HorizontalScrollbar=true,Font=Ui.FontAt(14,false,true)};
            Ui.Place(this,list,20,89,740,332);
            status=Ui.Caption(this,"",20,430,575,37,13);
            CancelButton=Ui.Button(this,"Done",665,432,95,34,Close,true);
            timer.Tick+=(sender,args)=>RefreshLog();
            timer.Start();
            RefreshLog();
        }
        void RefreshLog() {
            status.Text=activity.Error;
            if(revision==activity.Revision)return;
            revision=activity.Revision;
            list.BeginUpdate();
            list.Items.Clear();
            list.Items.AddRange(activity.Entries.Reverse().Where(row=>filter.SelectedIndex==0 ||
                row.Length>19 && row.IndexOf("  ·  "+filter.Text+"  ·  ",StringComparison.Ordinal)==19).ToArray());
            if(list.Items.Count==0)list.Items.Add("No events yet.");
            list.EndUpdate();
        }
        protected override void Dispose(bool disposing) {
            if(disposing)timer.Dispose();
            base.Dispose(disposing);
        }
    }
}
