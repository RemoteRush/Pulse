using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace PulseLite {
    public sealed class DockerRow {
        public string Id,Name,State,Status,Image;
        public string Cpu="—",Memory="—",Network="—",Disk="—";
    }

    public sealed class DockerReport {
        public DockerRow[] Rows;
        public int Age,Total;
        public bool Partial,Available;

        internal static DockerReport FromLocal(DockerRow[] rows,bool partial) {
            var report=new DockerReport{Available=rows!=null,Partial=partial,Total=rows==null?0:rows.Length};
            report.Rows=(rows??new DockerRow[0]).Take(80).Select(r=>new DockerRow{
                Id=Format.Clean(r.Id,12),Name=Format.Clean(r.Name,96),State=Format.Clean(r.State,20),
                Status=Format.Clean(r.Status,96),Image=Format.Clean(r.Image,128),Cpu=Format.Clean(r.Cpu,20),
                Memory=Format.Clean(r.Memory,48),Network=Format.Clean(r.Network,48),Disk=Format.Clean(r.Disk,48)
            }).ToArray();
            return Valid(report)?report:null;
        }

        internal static IEnumerable<string> Changes(DockerReport previous,DockerReport current) {
            if(previous==null || current==null || !previous.Available || !current.Available)yield break;
            var before=previous.Rows.ToDictionary(r=>r.Id);
            foreach(var row in current.Rows) {
                DockerRow old;
                if(!before.TryGetValue(row.Id,out old))continue;
                if((row.State=="exited" || row.State=="dead") &&
                   (old.State=="running" || old.State=="paused" || old.State=="restarting"))
                    yield return "Stopped   ·   "+row.Name;
                else if(row.State=="running" && row.Status.Contains("(unhealthy)") &&
                        !(old.State=="running" && old.Status.Contains("(unhealthy)")))
                    yield return "Unhealthy   ·   "+row.Name;
            }
        }

        static bool Field(string value,int limit) {
            return !String.IsNullOrWhiteSpace(value) && value.Length<=limit && Format.Clean(value,limit)==value;
        }
        internal static bool Valid(DockerReport report) {
            if(report==null || report.Rows==null || report.Rows.Length>80 ||
                report.Age<0 || report.Age>=20 || report.Total<report.Rows.Length ||
                report.Total>1000000 || (!report.Available && report.Total!=0))return false;
            var ids=new HashSet<string>();
            foreach(var row in report.Rows)
                if(row==null || !Field(row.Id,12) || !ids.Add(row.Id) || !Field(row.Name,96) ||
                    !Field(row.State,20) || !Field(row.Status,96) || !Field(row.Image,128) ||
                    !Field(row.Cpu,20) || !Field(row.Memory,48) || !Field(row.Network,48) ||
                    !Field(row.Disk,48))return false;
            return true;
        }
    }

    internal static class DockerMonitor {
        const string List="ps --all --no-trunc --format \"{{.ID}}|{{.Names}}|{{.State}}|{{.Status}}|{{.Image}}\"";
        const string Stats="stats --no-stream --no-trunc --format \"{{.ID}}|{{.CPUPerc}}|{{.MemUsage}}|{{.NetIO}}|{{.BlockIO}}\"";

        internal static DockerRow[] Read(Func<string,string> query,out bool partial) {
            partial=false;
            var rows=new Dictionary<string,DockerRow>();
            foreach(string line in query(List).Split(new[]{'\r','\n'},StringSplitOptions.RemoveEmptyEntries)) {
                string[] fields=line.Split('|');
                if(fields.Length!=5 || fields[0]=="" || fields[1]=="")
                    throw new InvalidDataException("Unexpected Docker listing.");
                rows[fields[0]]=new DockerRow{Id=fields[0],Name=fields[1],State=fields[2],
                    Status=fields[3],Image=fields[4]};
            }
            // Join by immutable ID. Containers can disappear or be recreated between commands.
            if(rows.Values.Any(r=>r.State=="running")) {
                try {
                    foreach(string line in query(Stats).Split(new[]{'\r','\n'},StringSplitOptions.RemoveEmptyEntries)) {
                        string[] fields=line.Split('|');
                        DockerRow row;
                        if(fields.Length!=5 || !rows.TryGetValue(fields[0],out row) || row.State!="running")continue;
                        row.Cpu=fields[1];row.Memory=fields[2];row.Network=fields[3];row.Disk=fields[4];
                    }
                } catch(IOException) {partial=true;}
                if(rows.Values.Any(r=>r.State=="running" && r.Cpu=="—"))partial=true;
            }
            return rows.Values.OrderBy(r=>r.Name,StringComparer.OrdinalIgnoreCase).ToArray();
        }

        internal static string Query(string command,CancellationToken cancel) {
            cancel.ThrowIfCancellationRequested();
            string exe=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                @"Docker\Docker\resources\bin\docker.exe");
            if(!File.Exists(exe))throw new FileNotFoundException("Docker Desktop CLI not found.");
            // Never follow a remote context or search the application directory for docker.exe.
            var info=new ProcessStartInfo(exe,"--host npipe:////./pipe/docker_engine "+command) {
                UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=Environment.SystemDirectory,
                RedirectStandardOutput=true,RedirectStandardError=true
            };
            info.EnvironmentVariables.Remove("DOCKER_CONTEXT");
            info.EnvironmentVariables.Remove("DOCKER_HOST");
            using(var process=Process.Start(info)) {
                var stdout=process.StandardOutput.ReadToEndAsync();
                var stderr=process.StandardError.ReadToEndAsync();
                var watch=Stopwatch.StartNew();
                while(!process.WaitForExit(100)) {
                    if(!cancel.IsCancellationRequested && watch.ElapsedMilliseconds<10000)continue;
                    try {process.Kill();}catch(InvalidOperationException){}
                    cancel.ThrowIfCancellationRequested();
                    throw new IOException("Docker timed out.");
                }
                cancel.ThrowIfCancellationRequested();
                if(process.ExitCode!=0 || !Task.WaitAll(new Task[]{stdout,stderr},1000))
                    throw new IOException("Docker unavailable.");
                return stdout.Result;
            }
        }
    }

    internal sealed class DockerWindow : Form {
        readonly System.Windows.Forms.Timer timer=new System.Windows.Forms.Timer{Interval=5000};
        readonly DataGridView table;
        readonly Label heading,summary,status;
        readonly TextBox filter;
        readonly ActionButton refresh;
        readonly Func<string,CancellationToken,string> query;
        readonly Func<View> remote;
        DockerReport report;
        DockerRow[] rows=new DockerRow[0];
        CancellationTokenSource pending;
        bool paused,unavailable;

        internal DockerWindow(bool initialPause,Func<string,CancellationToken,string> read=null,Func<View> remote=null) {
            query=read??DockerMonitor.Query;
            this.remote=remote;
            Ui.Window(this,"Pulse  ·  Docker containers");
            ClientSize=new Size(Ui.P(1000),Ui.P(516));
            MinimumSize=SizeFromClientSize(new Size(Ui.P(710),Ui.P(315)));
            heading=Ui.Caption(this,"Docker containers",20,12,282,32,21,true);
            heading.AutoEllipsis=true;
            summary=Ui.Caption(this,"Local engine",20,46,282,26,14,false,Ui.Mint);
            var search=Ui.Caption(this,"Filter name or image",608,21,150,30,14);
            filter=Ui.Field(this,"",760,21,220,128);
            search.Anchor=filter.Anchor=AnchorStyles.Top|AnchorStyles.Right;
            filter.TextChanged+=(s,e)=>ShowRows();
            table=new DataGridView {
                BackgroundColor=Ui.Panel,GridColor=Ui.Edge,BorderStyle=BorderStyle.None,
                ReadOnly=true,AllowUserToAddRows=false,AllowUserToDeleteRows=false,
                AllowUserToResizeRows=false,RowHeadersVisible=false,MultiSelect=false,
                SelectionMode=DataGridViewSelectionMode.FullRowSelect,EnableHeadersVisualStyles=false,
                ColumnHeadersBorderStyle=DataGridViewHeaderBorderStyle.Single,
                ColumnHeadersHeightSizeMode=DataGridViewColumnHeadersHeightSizeMode.DisableResizing,
                ColumnHeadersHeight=Ui.P(36),CellBorderStyle=DataGridViewCellBorderStyle.SingleHorizontal
            };
            table.RowTemplate.Height=Ui.P(37);
            table.DefaultCellStyle=new DataGridViewCellStyle{BackColor=Ui.Panel,ForeColor=Ui.Ink,
                SelectionBackColor=Ui.Accent,SelectionForeColor=Ui.Ink,Padding=new Padding(Ui.P(4),0,0,0)};
            table.ColumnHeadersDefaultCellStyle=new DataGridViewCellStyle{BackColor=Ui.Raised,ForeColor=Ui.Sub,
                Font=Ui.FontAt(13,true,true),SelectionBackColor=Ui.Raised};
            string[] titles={"Container","Status","CPU","Memory","Network ↓ / ↑","Disk R / W","Image"};
            int[] widths={138,161,72,161,142,142,144};
            for(int i=0;i<titles.Length;i++)
                table.Columns.Add(new DataGridViewTextBoxColumn{HeaderText=titles[i],MinimumWidth=Ui.P(widths[i]),
                    AutoSizeMode=DataGridViewAutoSizeColumnMode.Fill,FillWeight=widths[i],
                    SortMode=DataGridViewColumnSortMode.NotSortable});
            Ui.Place(this,table,20,84,960,366);
            table.Anchor=AnchorStyles.Left|AnchorStyles.Right|AnchorStyles.Top|AnchorStyles.Bottom;
            status=Ui.Caption(this,"Reading local containers…",20,463,730,36,13);
            status.Anchor=AnchorStyles.Bottom|AnchorStyles.Left|AnchorStyles.Right;
            refresh=Ui.Button(this,"Refresh",766,463,106,36,Poll,true);
            var done=Ui.Button(this,"Done",880,463,100,36,Close);
            refresh.Anchor=done.Anchor=AnchorStyles.Right|AnchorStyles.Bottom;
            CancelButton=done;
            if(remote!=null) {
                timer.Interval=1000;
                refresh.Visible=false;
                status.Width+=Ui.P(110);
                summary.Text="Command Center";
                status.Text="Waiting for the remote machine…";
            }
            var area=Screen.PrimaryScreen.WorkingArea;
            ClientSize=new Size(Math.Min(Ui.P(1150),area.Width-Ui.P(45)),Math.Min(Ui.P(516),area.Height-Ui.P(84)));
            timer.Tick+=(s,e)=>Poll();
            Shown+=(s,e)=>SetPaused(initialPause);
        }
        void ReadRemote() {
            var view=remote();
            string name=view==null?"Disconnected":view.Peer.name;
            heading.Text="Docker  ·  "+name;
            Text="Pulse  ·  Command Center  ·  Docker  ·  "+name;
            var next=view==null?null:view.Docker;
            double age=next==null?0:Format.Now-view.Seen+next.Age;
            string reason=view==null?"This machine is no longer in your group.":
                view.Status=="Offline"?"Machine offline. Waiting for Command Center to reconnect.":
                view.Paused?"Monitoring paused on the remote machine.":
                next==null?"No report yet. On Linux, enable Docker sharing in Command Center → Manage group.":
                age>=20?"Waiting for fresh container readings.":
                !next.Available?"Docker unavailable. Check Docker access on the remote machine.":null;
            if(reason!=null) {
                if(!unavailable)table.Rows.Clear();
                unavailable=true;report=null;rows=new DockerRow[0];
                summary.Text="Command Center";
                status.Text=reason;
                return;
            }
            status.Text="Command Center   ·   Updated "+(int)age+" s ago"+
                (next.Partial?"   ·   Some metrics unavailable":"")+
                (next.Total>next.Rows.Length?"   ·   First "+next.Rows.Length+" of "+next.Total+" containers":"");
            if(next==report)return;
            unavailable=false;report=next;rows=next.Rows;
            ShowRows();
        }
        internal void SetPaused(bool value) {
            paused=value;
            if(paused) {
                timer.Stop();
                if(pending!=null)pending.Cancel();
                refresh.Enabled=false;
                status.Text="Monitoring paused. Resume from the Pulse dashboard.";
            } else if(pending==null)Poll();
        }
        async void Poll() {
            if(paused || pending!=null || IsDisposed)return;
            if(remote!=null) {
                ReadRemote();
                timer.Start();
                return;
            }
            timer.Stop();
            refresh.Enabled=false;
            pending=new CancellationTokenSource();
            var cancel=pending.Token;
            bool partial=false;
            DockerRow[] sample;
            try {
                sample=await Task.Run(()=>DockerMonitor.Read(cmd=>query(cmd,cancel),out partial));
            } catch(OperationCanceledException) {
                return;
            } catch(Exception error) {
                if(cancel.IsCancellationRequested)return;
                unavailable=true;
                rows=new DockerRow[0];
                table.Rows.Clear();
                summary.Text="Docker unavailable";
                status.Text=error is FileNotFoundException?"Docker Desktop CLI not found. Install Docker Desktop to monitor containers.":
                    "Check that Docker Desktop is running and your account has access. Retrying in 5 s.";
                return;
            } finally {
                pending.Dispose();pending=null;
                if(!IsDisposed && !paused) {
                    refresh.Enabled=true;
                    if(cancel.IsCancellationRequested)Poll();else timer.Start();
                }
            }
            if(cancel.IsCancellationRequested)return;
            unavailable=false;
            rows=sample;
            status.Text="Updated "+DateTime.Now.ToString("HH:mm:ss")+"   ·   "+
                (partial?"Some metrics unavailable. Retrying in 5 s.":"Local engine   ·   Refreshes every 5 s");
            ShowRows();
        }
        void ShowRows() {
            if(unavailable)return;
            string term=filter.Text.Trim();
            int top=table.FirstDisplayedScrollingRowIndex;
            int offset=table.HorizontalScrollingOffset;
            string selected=table.CurrentRow==null?null:table.CurrentRow.Tag as string;
            table.Rows.Clear();
            foreach(var row in rows) {
                if(row.Name.IndexOf(term,StringComparison.OrdinalIgnoreCase)<0 &&
                    row.Image.IndexOf(term,StringComparison.OrdinalIgnoreCase)<0)continue;
                int index=table.Rows.Add(row.Name,row.Status,row.Cpu,row.Memory,row.Network,row.Disk,row.Image);
                var item=table.Rows[index];
                item.Tag=row.Id;
                item.Cells[0].ToolTipText=row.Name+"  ·  "+row.Id;
                var style=item.Cells[1].Style;
                style.SelectionForeColor=style.ForeColor=row.Status.Contains("(unhealthy)")?Ui.Red:
                    row.State=="running" && !row.Status.Contains("health: starting")?Ui.Mint:Ui.Gold;
                if(row.Id==selected)table.CurrentCell=item.Cells[0];
            }
            if(top>0 && top<table.Rows.Count)table.FirstDisplayedScrollingRowIndex=top;
            if(offset>0)table.HorizontalScrollingOffset=offset;
            summary.Text=rows.Length==0?(report!=null && report.Total>0?"Container details unavailable":"No containers found"):rows.Count(r=>r.State=="running")+
                " running   ·   "+rows.Length+(report!=null && report.Total>rows.Length?" received":" total")+
                (term==""?"":"   ·   "+table.Rows.Count+" shown");
        }
        protected override void Dispose(bool disposing) {
            if(disposing) {
                timer.Dispose();
                if(pending!=null)pending.Cancel();
            }
            base.Dispose(disposing);
        }
    }
}
