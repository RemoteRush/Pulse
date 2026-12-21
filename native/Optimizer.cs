using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Threading;
using System.Windows.Forms;

namespace PulseLite {
    internal sealed class ReportList : ListView {
        internal ReportList(bool check) {
            View=System.Windows.Forms.View.Details;
            CheckBoxes=check;MultiSelect=false;FullRowSelect=true;
            BackColor=Ui.Panel;ForeColor=Ui.Ink;
            Font=Ui.FontAt(14,false,true);
            BorderStyle=BorderStyle.None;
            HideSelection=false;ShowItemToolTips=true;DoubleBuffered=true;
            HeaderStyle=ColumnHeaderStyle.Clickable;
            OwnerDraw=true;
            DrawColumnHeader+=(s,e)=>{
                using(var b=new SolidBrush(Ui.Raised))e.Graphics.FillRectangle(b,e.Bounds);
                var rect=e.Bounds;rect.Inflate(-Ui.P(5),0);
                var flags=TextFormatFlags.NoPrefix|TextFormatFlags.VerticalCenter|TextFormatFlags.EndEllipsis|
                          TextFormatFlags.SingleLine|(e.Header.TextAlign==HorizontalAlignment.Right?
                            TextFormatFlags.Right:TextFormatFlags.Left);
                TextRenderer.DrawText(e.Graphics,e.Header.Text,Ui.FontAt(13,true,true),rect,Ui.Sub,flags);
            };
            DrawItem+=(s,e)=>e.DrawDefault=true;
            DrawSubItem+=(s,e)=>e.DrawDefault=true;
            var height=new ImageList{ImageSize=new Size(1,Ui.P(28))};
            SmallImageList=height;
            Disposed+=(s,e)=>height.Dispose();
        }
        internal void ColumnsFor(string[] names,int[] widths,int rightFrom) {
            for(int i=0;i<names.Length;i++)Columns.Add(names[i],Ui.P(widths[i]),
                i>=rightFrom?HorizontalAlignment.Right:HorizontalAlignment.Left);
        }
    }
    internal sealed class Review : Form {
        internal Review(Proc[] apps,Junk[] files,bool force) {
            Ui.Window(this,"Pulse  ·  Review changes");
            FormBorderStyle=FormBorderStyle.FixedDialog;
            StartPosition=FormStartPosition.CenterParent;
            MaximizeBox=MinimizeBox=false;ShowInTaskbar=false;
            int h=Math.Min(557,Math.Max(359,Ui.D(Screen.PrimaryScreen.WorkingArea.Height)-83));
            ClientSize=new Size(Ui.P(712),Ui.P(h));
            Ui.Caption(this,"Review selected changes",20,16,645,35,21,true);
            Ui.Caption(this,apps.Length+" apps   ·   "+files.Length+" files   ·   "+Format.Bytes(files.Sum(f=>f.Size)),21,55,635,26,15,true,Ui.Mint);
            var lines=apps.Select(p=>(force?"CLOSE, END IF NEEDED":"ASK TO CLOSE")+"   "+p.Title+"\r\n"+p.Path)
                .Concat(files.Select(f=>"DELETE   "+f.Kind+"    "+Format.Bytes(f.Size)+"\r\n"+f.Path));
            var detail=new TextBox{Multiline=true,ReadOnly=true,BackColor=Ui.Panel,ForeColor=Ui.Ink,
                ScrollBars=ScrollBars.Both,WordWrap=false,BorderStyle=BorderStyle.FixedSingle,Text=String.Join("\r\n\r\n",lines)};
            Ui.Place(this,detail,21,91,669,h-231);
            string caution=files.Length>0?"Selected files are permanently deleted. ":"";
            if(apps.Length>0)caution+=force?"Save work first. Apps still running after three seconds will be force-closed. Unsaved data can be lost.":
                "Save work first. Pulse will request a normal close. Apps can refuse or stay in the tray.";
            Ui.Caption(this,caution,22,h-132,653,63,14,true,Ui.Gold);
            var cancel=Ui.Button(this,"Cancel",383,h-57,120,39,()=>DialogResult=DialogResult.Cancel);
            Ui.Button(this,"Apply changes",511,h-57,178,39,()=>DialogResult=DialogResult.OK,true).Accent=Ui.Red;
            CancelButton=cancel;
            ActiveControl=cancel;
        }
    }
    internal sealed class Optimizer : Form {
        readonly ActionButton apps,files,results,scan,apply,clear;
        readonly ReportList processes,cleanup;
        readonly TextBox search,report;
        readonly Label message,summary;
        readonly CheckBox force,only;
        readonly Dictionary<string,Proc> picked=new Dictionary<string,Proc>();
        readonly HashSet<Junk> trash=new HashSet<Junk>();
        readonly Cleanup cleaner=new Cleanup();
        readonly ActivityLog activity;
        readonly ManualResetEvent end=new ManualResetEvent(false);
        volatile bool canceled,busy,watch;
        int pending;
        bool building,descending=true,scanned;
        int sort=3,page;
        Proc[] sample=new Proc[0];
        Junk[] found=new Junk[0];
        readonly Dictionary<int,ListViewItem> items=new Dictionary<int,ListViewItem>();
        static readonly string[] headers={"Process","PID","CPU","RAM","GPU","Read / s","Write / s","Action"};
        internal Optimizer(ActivityLog log=null) {
            activity=log;
            Ui.Window(this,"Pulse  ·  System optimizer  ·  This PC only");
            StartPosition=FormStartPosition.CenterParent;
            DoubleBuffered=true;
            MinimizeBox=true;
            Ui.Caption(this,"System optimizer",19,14,310,38,22,true);
            apps=Ui.Button(this,"Processes",355,14,124,38,()=>Page(0),true);
            files=Ui.Button(this,"File cleanup",486,14,133,38,()=>Page(1));
            results=Ui.Button(this,"Results",626,14,115,38,()=>Page(2));
            message=Ui.Caption(this,"",21,57,883,48,14);
            search=Ui.Field(this,"",21,114,315,100);
            search.AccessibleName="Search processes or files";
            search.TextChanged+=(s,e)=>Populate(true);
            Ui.Caption(this,"Filter by name or PID",346,114,185,28,13);
            only=Ui.Check(this,"Show apps I can close",541,110,262,false,v=>Populate(true));
            scan=Ui.Button(this,"Scan for files",677,109,186,35,Scan);
            processes=new ReportList(true);
            processes.ColumnsFor(headers,new[]{195,67,73,107,66,100,100,107},1);
            processes.Columns[7].TextAlign=HorizontalAlignment.Left;
            processes.ColumnClick+=(s,e)=>{
                if(sort==e.Column)descending=!descending;
                else {sort=e.Column;descending=sort!=0 && sort!=1;}
                Populate(true);
            };
            processes.ItemCheck+=ChooseApp;
            cleanup=new ReportList(true);
            cleanup.ColumnsFor(new[]{"File","Type","Size","Last changed","Folder"},new[]{265,122,108,125,226},2);
            cleanup.Columns[4].TextAlign=HorizontalAlignment.Left;
            cleanup.ItemCheck+=(s,e)=>{
                if(building)return;
                var file=(Junk)cleanup.Items[e.Index].Tag;
                if(e.NewValue==CheckState.Checked)trash.Add(file);else trash.Remove(file);
                Selection();
            };
            report=new TextBox{BackColor=Ui.Panel,ForeColor=Ui.Ink,Multiline=true,ReadOnly=true,
                BorderStyle=BorderStyle.FixedSingle,ScrollBars=ScrollBars.Both,WordWrap=false,Text="No changes have been applied."};
            Controls.Add(processes);Controls.Add(cleanup);Controls.Add(report);
            force=Ui.Check(this,"Force-close selected apps if still running after 3 seconds",21,0,622,false,v=>Selection());
            summary=Ui.Caption(this,"",21,0,560,51,14,true,Ui.Mint);
            clear=Ui.Button(this,"Clear",0,0,93,39,ClearPlan);
            apply=Ui.Button(this,"Review changes",0,0,176,39,Apply,true);
            MinimumSize=SizeFromClientSize(new Size(Ui.P(885),Ui.P(415)));
            var screen=Screen.PrimaryScreen.WorkingArea;
            ClientSize=new Size(Ui.P(922),Ui.P(Math.Max(435,Math.Min(673,Ui.D(screen.Height)-88))));
            LayoutControls();
            Shown+=(s,e)=>{
                new Thread(Monitor){Name="Pulse process sampler",IsBackground=true}.Start();
            };
            Page(0);
        }
        protected override void OnResize(EventArgs e) {base.OnResize(e);LayoutControls();}
        void LayoutControls() {
            if(apply==null || WindowState==FormWindowState.Minimized)return;
            int height=Ui.D(ClientSize.Height),width=Ui.D(ClientSize.Width);
            foreach(Control list in new Control[]{processes,cleanup,report})
                list.SetBounds(Ui.P(20),Ui.P(155),Ui.P(width-40),Ui.P(Math.Max(70,height-261)));
            processes.Columns[0].Width=Ui.P(Math.Max(148,width-690));
            cleanup.Columns[4].Width=Ui.P(Math.Max(158,width-689));
            force.Location=new Point(Ui.P(20),Ui.P(height-100));
            summary.Location=new Point(Ui.P(20),Ui.P(height-61));
            clear.Location=new Point(Ui.P(width-300),Ui.P(height-55));
            apply.Location=new Point(Ui.P(width-197),Ui.P(height-55));
        }
        void Page(int index) {
            if(busy)return;
            page=index;
            watch=index==0;
            apps.Selected=processes.Visible=only.Visible=watch;
            files.Selected=cleanup.Visible=scan.Visible=index==1;
            results.Selected=report.Visible=index==2;
            search.Enabled=index!=2;
            search.Text="";
            if(index==0)message.Text="CPU is the share of the whole PC. GPU is the busiest engine. I/O includes file and device traffic. Check only apps you want to close. A dash means no reading.";
            if(index==1)message.Text="Scan your local Temp for .tmp and .temp files aged 7+ days, logs and crash reports aged 30+ days. Only immediate files you own are eligible. Nothing is selected automatically.";
            if(index==2)message.Text="Outcome of your most recent review. Pulse never starts a new cleanup or closes a replacement process automatically.";
            Populate(true);Selection();
        }
        void Post(Action callback) {
            try {if(!canceled && IsHandleCreated)BeginInvoke(new Action(()=>{if(!canceled)callback();}));}
            catch(InvalidOperationException){}
        }
        void Monitor() {
            try {
                while(!canceled) {
                    if(!watch || busy) {end.WaitOne(500);continue;}
                    try {
                        using(var source=new Processes()) {
                            while(!canceled && watch && !busy) {
                                var next=source.Read();
                                if(Interlocked.Exchange(ref pending,1)==0)Post(()=>{
                                    Interlocked.Exchange(ref pending,0);
                                    if(busy || !watch)return;
                                    sample=next;Populate(false);
                                });
                                if(end.WaitOne(1500))break;
                            }
                        }
                    } catch(Exception) {
                        Post(()=>{if(watch)message.Text="Process readings are unavailable. Retrying…";});
                        end.WaitOne(3000);
                    }
                }
            } finally {end.Dispose();}
        }
        void Selection() {
            force.AutoCheck=!busy && picked.Count>0;
            force.ForeColor=force.AutoCheck?Ui.Ink:Ui.Muted;
            string text=picked.Count+" apps to close     ·     "+trash.Count+" files     ·     "+Format.Bytes(trash.Sum(f=>f.Size));
            if(picked.Count==0 && trash.Count==0)text="Nothing selected   ·   Review changes before anything runs";
            summary.Text=text;
            apply.Enabled=clear.Enabled=!busy && picked.Count+trash.Count>0;
        }
        void ClearPlan() {
            picked.Clear();trash.Clear();force.Checked=false;Populate(true);Selection();
        }
        void ChooseApp(object sender,ItemCheckEventArgs e) {
            if(building)return;
            var p=(Proc)processes.Items[e.Index].Tag;
            if(!p.Eligible || busy) {e.NewValue=CheckState.Unchecked;return;}
            if(e.NewValue==CheckState.Checked)picked[p.Key]=p;
            else picked.Remove(p.Key);
            if(picked.Count==0)force.Checked=false;
            Selection();
        }
        bool Match(string text) {return text.IndexOf(search.Text.Trim(),StringComparison.OrdinalIgnoreCase)>=0;}
        string[] Cells(Proc p) {
            return new[]{p.Name,p.Id.ToString(),p.Cpu.HasValue?p.Cpu.Value.ToString("0.0")+"%":"—",
                p.Working<0?"—":Format.Bytes(p.Working),Format.Percent(p.Gpu),Format.Rate(p.Read),Format.Rate(p.Write),
                p.Eligible?"Can close":"View only"};
        }
        object Order(Proc p) {
            switch(sort) {
                case 0:return p.Name;
                case 1:return p.Id;
                case 2:return p.Cpu??-1;
                case 3:return p.Working;
                case 4:return p.Gpu??-1;
                case 5:return p.Read??-1;
                case 6:return p.Write??-1;
                default:return p.Eligible?1:0;
            }
        }
        void Populate(bool rebuild) {
            if(busy || page==2)return;
            var box=page==0?processes:cleanup;
            building=true;
            box.BeginUpdate();
            try {
                if(page==1) {
                    box.Items.Clear();
                    foreach(var f in found) {
                        if(!Match(f.Path) && !Match(f.Kind))continue;
                        var item=new ListViewItem(new[]{Path.GetFileName(f.Path),f.Kind,Format.Bytes(f.Size),
                            DateTime.FromFileTimeUtc(f.Modified).ToLocalTime().ToString("yyyy-MM-dd"),Path.GetDirectoryName(f.Path)})
                            {Tag=f,ToolTipText=f.Path,Checked=trash.Contains(f)};
                        box.Items.Add(item);
                    }
                    scan.Text=scanned?"Scan again ("+found.Length+")":"Scan for files";
                    return;
                }
                var eligible=new HashSet<string>(sample.Where(p=>p.Eligible).Select(p=>p.Key));
                foreach(string k in picked.Keys.Where(k=>!eligible.Contains(k)).ToArray())picked.Remove(k);
                if(picked.Count==0 && force.Checked)force.Checked=false;
                if(rebuild) {
                    items.Clear();box.Items.Clear();
                    for(int i=0;i<headers.Length;i++)box.Columns[i].Text=headers[i]+(i==sort?descending?" ▼":" ▲":"");
                }
                var filtered=sample.Where(p=>(!only.Checked || p.Eligible) && (Match(p.Name)||Match(p.Id.ToString())));
                var rows=descending?filtered.OrderByDescending(Order):filtered.OrderBy(Order);
                var ids=new HashSet<int>();
                foreach(var p in rows) {
                    ids.Add(p.Id);
                    ListViewItem item;
                    string[] fields=Cells(p);
                    if(!items.TryGetValue(p.Id,out item)) {
                        item=items[p.Id]=new ListViewItem(fields);
                        item.UseItemStyleForSubItems=false;
                        box.Items.Add(item);
                    } else {
                        for(int n=0;n<fields.Length;n++)
                            if(item.SubItems[n].Text!=fields[n])item.SubItems[n].Text=fields[n];
                    }
                    item.Tag=p;
                    item.Checked=p.Eligible && picked.ContainsKey(p.Key);
                    item.SubItems[7].ForeColor=p.Eligible?Ui.Mint:Ui.Muted;
                    item.ToolTipText=p.Eligible?p.Path:"View only. Only selected optional desktop apps owned by your account can close.";
                }
                foreach(int id in items.Keys.Where(k=>!ids.Contains(k)).ToArray()) {
                    box.Items.Remove(items[id]);items.Remove(id);
                }
                Selection();
            } finally {box.EndUpdate();building=false;}
        }
        void Lock(bool value) {
            busy=value;
            apps.Enabled=files.Enabled=results.Enabled=scan.Enabled=search.Enabled=only.Enabled=
                processes.Enabled=cleanup.Enabled=!value;
            Selection();
        }
        void Scan() {
            if(busy)return;
            Lock(true);
            if(activity!=null)activity.Add("Optimizer","Scanning for old files.");
            message.Text="Inspecting file age, location, owner and identity…";
            ThreadPool.QueueUserWorkItem(_=>{
                try {
                    var candidates=cleaner.Scan(()=>canceled);
                    Post(()=>{
                        found=candidates;scanned=true;trash.Clear();Lock(false);Page(1);
                        if(activity!=null)activity.Add("Optimizer",found.Length+" eligible files • "+Format.Bytes(found.Sum(f=>f.Size))+" • "+cleaner.Skipped+" skipped"+(cleaner.Limited?" • scan limit reached":""));
                        message.Text=found.Length+" eligible files   ·   "+Format.Bytes(found.Sum(f=>f.Size))+
                            "   ·   "+cleaner.Skipped+" unavailable"+(cleaner.Limited?"   ·   Scan limit reached":"")+
                            "\nChoose individual items to review. Deletion is permanent. Hover to see a full path.";
                    });
                } catch(Exception){Post(()=>{Lock(false);if(activity!=null)activity.Add("Optimizer","Scan failed.");message.Text="Scan unavailable. No changes made.";});}
            });
        }
        void Apply() {
            if(busy || picked.Count+trash.Count==0)return;
            var selected=picked.Values.ToArray();
            var discard=trash.ToArray();
            bool endApps=force.Checked && selected.Length>0;
            using(var review=new Review(selected,discard,endApps)) {
                if(review.ShowDialog(this)!=DialogResult.OK)return;
            }
            if(activity!=null)activity.Add("Optimizer","Cleanup started for "+discard.Length+" files and "+selected.Length+" apps."+(endApps?" Force close permitted.":""));
            Lock(true);
            message.Text="Rechecking the items you approved…";
            ThreadPool.QueueUserWorkItem(_=>{
                var lines=new List<string>();
                long total=0;
                var details=new List<string>();
                var groups=new Dictionary<string,int>();
                try {
                    if(selected.Length>0){details.AddRange(Processes.Close(selected,endApps,()=>canceled));lines.AddRange(details);}
                    foreach(var file in discard) {
                        if(canceled)break;
                        bool removed=cleaner.Remove(file);
                        if(removed)total+=file.Size;
                        string key=file.Kind+(removed?" deleted":" skipped");
                        int count;groups.TryGetValue(key,out count);groups[key]=count+1;
                        lines.Add((removed?"Deleted":"Skipped (changed, protected or in use)")+"   ·   "+file.Path);
                    }
                } catch(Exception){lines.Add("The operation was interrupted. Unprocessed items were left alone.");}
                Post(()=>{
                    if(activity!=null) {
                        foreach(string detail in details)activity.Add("Optimizer",detail);
                        foreach(var entry in groups)activity.Add("Optimizer",entry.Key+" • "+entry.Value+" files.");
                        int closed=details.Count(x=>x.StartsWith("Closed")||x.StartsWith("Ended"));
                        int deleted=groups.Where(x=>x.Key.EndsWith(" deleted")).Sum(x=>x.Value);
                        activity.Add("Optimizer",deleted+" files deleted ("+Format.Bytes(total)+"), "+closed+" apps closed, "+(discard.Length+selected.Length-closed-deleted)+" incomplete.");
                    }
                    report.Text="Files removed   ·   "+Format.Bytes(total)+"\r\n\r\n"+String.Join("\r\n",lines);
                    found=new Junk[0];scanned=false;sample=new Proc[0];
                    Lock(false);ClearPlan();Page(2);
                });
            });
        }
        protected override void OnFormClosing(FormClosingEventArgs e) {
            if(busy && e.CloseReason==CloseReason.UserClosing) {
                e.Cancel=true;message.Text="Finishing the operation you selected. Results will appear shortly.";return;
            }
            base.OnFormClosing(e);
        }
        protected override void Dispose(bool disposing) {
            if(disposing && !canceled) {
                canceled=true;
                try {end.Set();}catch(ObjectDisposedException){}
            }
            base.Dispose(disposing);
        }
    }
}
