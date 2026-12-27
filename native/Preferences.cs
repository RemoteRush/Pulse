using System;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Threading;
using System.Windows.Forms;

namespace PulseLite {
    internal sealed class Preferences : Form {
        readonly MonitorWindow main;
        readonly Options o;
        readonly Mesh mesh;
        readonly Panel panel;
        readonly ActionButton[] tabs=new ActionButton[4];
        readonly System.Windows.Forms.Timer clock=new System.Windows.Forms.Timer{Interval=900};
        readonly Label feedback;
        int page=-1;
        bool busy;
        Action update;
        ActionButton done;
        static readonly string[] names={"General","Game overlay","Sharing","Help & sensors"};
        internal Preferences(MonitorWindow window,int index) {
            main=window;o=window.Settings;mesh=window.Network;
            Ui.Window(this,"Pulse  ·  Settings");
            FormBorderStyle=FormBorderStyle.FixedDialog;
            StartPosition=FormStartPosition.CenterParent;
            MinimizeBox=false;MaximizeBox=false;ShowInTaskbar=false;
            int height=Math.Min(654,Math.Max(400,Ui.D(Screen.FromControl(window).WorkingArea.Height)-82));
            ClientSize=new Size(Ui.P(674),Ui.P(height));
            for(int i=0;i<4;i++) {
                int choice=i;
                tabs[i]=Ui.Button(this,names[i],17+161*i,16,156,39,()=>SelectPage(choice));
            }
            panel=new Panel{BackColor=Ui.Panel,AutoScroll=true,TabStop=false};
            Ui.Place(this,panel,16,68,642,height-131);
            feedback=Ui.Caption(this,"",19,height-57,503,51,13);
            done=Ui.Button(this,"Done",538,height-50,119,37,Close,true);
            clock.Tick+=(s,e)=>{if(!busy && update!=null)update();};
            clock.Start();
            SelectPage(index);
        }
        void Note(string text,bool error=false) {
            feedback.Text=text;
            feedback.ForeColor=error?Ui.Red:Ui.Sub;
        }
        internal void SelectPage(int index) {
            if(busy)return;
            if(page==2)mesh.CancelInvite();
            page=index;update=null;
            panel.SuspendLayout();
            panel.AutoScrollPosition=new Point(0,0);
            while(panel.Controls.Count>0)panel.Controls[0].Dispose();
            for(int i=0;i<tabs.Length;i++)tabs[i].Selected=index==i;
            Note("Changes are saved on this PC.");
            if(index==0)General();
            if(index==1)Game();
            if(index==2)Sharing();
            if(index==3)Sensors();
            panel.ResumeLayout(true);
        }
        void Heading(string text,int y) {Ui.Caption(panel,text,21,y,581,30,18,true);}
        Label Info(string text,int y,int h=30) {return Ui.Caption(panel,text,22,y,580,h,14);}
        void General() {
            Ui.Caption(panel,"Monitoring",21,14,412,30,18,true);
            Ui.Caption(panel,"Update interval",22,60,171,26);
            var every=Ui.Select(panel,new[]{"1 second","2 seconds","5 seconds"},o.Interval==1?0:o.Interval==2?1:2,202,59,156);
            every.SelectedIndexChanged+=(s,e)=>{o.Interval=new[]{1,2,5}[every.SelectedIndex];main.Changed();};
            Ui.Check(panel,"Show temperatures in Fahrenheit",22,98,555,o.Fahrenheit,v=>{o.Fahrenheit=v;main.Changed();});
            Ui.Check(panel,"Keep the dashboard above other windows",22,133,555,o.Top,v=>{o.Top=v;main.Changed();});
            Heading("Background monitoring",185);
            int active=-1;
            try {active=Login.Mode;}catch(Exception){}
            bool canRead=active>=0;
            Ui.Caption(panel,"Start at login",22,226,165,28);
            var login=Ui.Select(panel,new[]{"Disabled","Open dashboard","Start in tray"},Math.Max(0,active),202,224,235);
            login.Enabled=canRead;
            login.SelectedIndexChanged+=(s,e)=>{
                if(login.SelectedIndex==active)return;
                try {
                    Login.Change(login.SelectedIndex);
                    active=login.SelectedIndex;
                    main.Activity.Add("Settings","Start at login • "+login.Text);
                    Note("Start at login • "+login.Text);
                } catch(Exception ex) {
                    main.Activity.Add("Settings","Could not change login startup.");
                    login.SelectedIndex=active;Note(ex.Message,true);
                }
            };
            Ui.Check(panel,"Keep sampling and sharing when I close the window",22,262,585,!o.ExitOnClose,
                v=>{o.ExitOnClose=!v;main.Changed();});
            Info("Click the tray icon to reopen Pulse. Choose Quit from its menu or press Ctrl + Q to stop it. Disable automatic login before moving the file.",302,56);
            Heading("Quick controls",378);
            Info("Toggle the overlay with "+(main.Shortcut!=""?main.Shortcut:"the tray menu")+
                ". With Pulse focused, Ctrl + O works too. Select a section header to collapse it. F1 opens help.",414,58);
            Info("If the tray is unavailable for 20 seconds, Pulse opens the dashboard.",471,50);
            Ui.Button(panel,"Activity log",450,12,148,34,main.OpenActivity);
            if(!canRead)Note("Windows login settings are unavailable on this account.",true);
        }

        sealed class Example : Control {
            internal Options Settings;
            internal Snapshot Sample;
            internal Example(){DoubleBuffered=true;BackColor=Ui.Panel;}
            protected override void OnPaint(PaintEventArgs e) {
                float scale=Strip.Zoom(Settings);
                Ui.Prepare(e.Graphics,scale);
                var strip=new Strip(Settings,Sample,144,false,(int)(Width/scale));
                e.Graphics.TranslateTransform(0,Math.Max(0,(Height/scale-Strip.Height)/2));
                Ui.Box(e.Graphics,Color.FromArgb(72,104,129),0,0,strip.Width,Strip.Height);
                Ui.Box(e.Graphics,Color.FromArgb(135,99,84),strip.Width/2,0,strip.Width-strip.Width/2,Strip.Height);
                strip.Paint(e.Graphics);
            }
        }
        void Game() {
            var snap=main.Body.Local;
            Ui.Caption(panel,"Game overlay",21,12,222,30,18,true);
            Ui.Check(panel,"Show automatically in games",304,12,300,o.AutoOverlay,
                v=>{o.AutoOverlay=v;main.AutoChanged();});
            var preview=new Example{Settings=o,Sample=snap};
            Ui.Place(panel,preview,23,46,582,45);
            var metrics=new CheckBox[9];
            var labels=new[]{"FPS","GPU utilization","GPU temperature","CPU utilization","CPU temperature",
                "RAM used (GiB)","RAM used (%)","Drive activity","Drive temperature"};
            bool changing=false;
            Action<int> select=bits=>{
                if(changing)return;
                changing=true;
                bool reset=(bits&1)!=(o.Metrics&1);
                if(bits==0){bits=o.Metrics;Note("Keep at least one metric selected.",true);reset=false;}
                else Note("Example shows 144 FPS. The overlay uses the game in focus.");
                o.Metrics=bits;
                for(int n=0;n<metrics.Length;n++)metrics[n].Checked=o.Has(n);
                changing=false;main.Apply(reset);preview.Invalidate();
            };
            for(int i=0;i<metrics.Length;i++) {
                int bit=1<<i;
                metrics[i]=Ui.Check(panel,labels[i],22+194*(i%3),98+33*(i/3),193,o.Has(i),v=>select(v?o.Metrics|bit:o.Metrics&~bit));
            }
            Ui.Button(panel,"FPS only",21,202,102,35,()=>select(1));
            Ui.Button(panel,"Essentials",130,202,111,35,()=>select(Options.Essentials));
            Ui.Button(panel,"All metrics",248,202,120,35,()=>select(Options.All));
            var toggle=Ui.Button(panel,"",416,202,187,35,main.Toggle,main.ShowingOverlay);
            string[] screens=Screen.AllScreens.Select((s,i)=>(i+1)+"  ·  "+s.Bounds.Width+" × "+s.Bounds.Height).ToArray();
            Ui.Caption(panel,"Size",22,248,165,27);
            Ui.Caption(panel,"Position",213,248,166,27);
            Ui.Caption(panel,"Display",407,248,170,27);
            var size=Ui.Select(panel,new[]{"Compact","Medium","Large"},o.Size,22,279,173);
            size.SelectedIndexChanged+=(s,e)=>{o.Size=size.SelectedIndex;main.Changed();preview.Invalidate();};
            var corner=Ui.Select(panel,new[]{"Top left","Top right","Bottom left","Bottom right"},o.Corner,213,279,173);
            corner.SelectedIndexChanged+=(s,e)=>{o.Corner=corner.SelectedIndex;main.Changed();};
            var screen=Ui.Select(panel,new[]{"Game / primary"}.Concat(screens).ToArray(),o.Screen<=screens.Length?o.Screen:0,407,279,193);
            screen.SelectedIndexChanged+=(s,e)=>{o.Screen=screen.SelectedIndex;main.Changed();};
            bool hasPm=Tools.Has(Tools.Pm);
            Ui.Caption(panel,"FPS fallback",22,321,104,28);
            var fps=Ui.Select(panel,new[]{"Built-in DirectX",hasPm?"Intel PresentMon":"PresentMon (needs kit)"},o.PresentMon?1:0,125,322,243);
            Ui.Caption(panel,"Opacity",407,321,84,28);
            var opacity=Ui.Select(panel,Options.Opacities.Select(v=>v+"%").ToArray(),
                Array.IndexOf(Options.Opacities,o.OverlayOpacity),493,322,107);
            opacity.SelectedIndexChanged+=(s,e)=>{
                if(opacity.SelectedIndex<0)return;
                o.OverlayOpacity=Options.Opacities[opacity.SelectedIndex];
                main.Changed();preview.Invalidate();
            };
            fps.SelectedIndexChanged+=(s,e)=>{
                if(fps.SelectedIndex==1 && !hasPm){fps.SelectedIndex=0;Note("Extract the offline kit for the optional PresentMon counter.",true);return;}
                o.PresentMon=fps.SelectedIndex==1;
                main.Apply(true);
            };
            var status=Info("",351,32);
            status.ForeColor=Ui.Mint;
            Info("Auto shows the strip while a game has focus and hides it when you switch away. Use windowed or borderless mode. Add missed games below.",382,48);
            Ui.Caption(panel,"Drives in overlay",21,441,490,27,15,true);
            int j=0;
            if(snap!=null)foreach(var d in snap.drives) {
                var current=d;
                string title=Format.Drive(d,j)+"   "+d.name;
                if(title.Length>31)title=title.Substring(0,30)+"…";
                Ui.Check(panel,title,22+292*(j%2),462+29*(j/2),284,!o.Hidden.Contains(d.id),
                    v=>{if(v)o.Hidden.Remove(current.id);else o.Hidden.Add(current.id);main.Changed();preview.Invalidate();});
                j++;
            }
            if(j==0)Info("Reopen after drives appear to pick individual drives.",475,32);
            int history=Math.Max(518,477+29*((j+1)/2));
            Ui.Button(panel,"Game sessions",22,history,167,35,main.OpenSessions);
            Heading("Prepared FPS",history+48);
            var prepared=Info("",history+80,38);
            Action showPrepared=()=>prepared.Text=o.PreparedProgram==""?
                "Choose a game before launching it. This mode requires the offline kit.":
                "Capture enabled for the selected game. Start Pulse before launching it.";
            if(!hasPm) {
                prepared.Text="Extract the complete offline kit to prepare FPS for a specific game.";
            } else {
                showPrepared();
                Ui.Button(panel,"Choose game…",22,history+123,147,35,()=>{
                    using(var picker=new OpenFileDialog{Filter="Programs (*.exe)|*.exe",RestoreDirectory=true}) {
                        if(picker.ShowDialog(this)!=DialogResult.OK)return;
                        if(!Options.ValidPrepared(picker.SafeFileName)){Note("Choose a valid game executable.",true);return;}
                        main.PrepareFps(picker.SafeFileName);
                        showPrepared();
                    }
                });
                Ui.Button(panel,"Restart",177,history+123,100,35,()=>main.PrepareFps(o.PreparedProgram));
                Ui.Button(panel,"Off",285,history+123,83,35,()=>{main.PrepareFps("");showPrepared();});
            }
            GameRules(history+176);
            update=()=>{
                toggle.Text=main.ShowingOverlay?"Hide overlay now":"Show overlay now";
                toggle.Selected=main.ShowingOverlay;
                status.Text=main.CounterStatus;
                if(main.Body.Local!=preview.Sample){preview.Sample=main.Body.Local;preview.Invalidate();}
            };
            update();
            Note("Example shows 144 FPS. Toggle with "+(main.Shortcut==""?"the tray menu":main.Shortcut)+".");
        }
        void GameRules(int y) {
            Heading("Game detection",y);
            Info("Pulse recognizes game folders, game windows and borderless fullscreen. Choose an app to include or skip. Only the filename is saved on this PC.",y+34,50);
            var list=new ListBox{BackColor=Ui.Bg,ForeColor=Ui.Ink,BorderStyle=BorderStyle.FixedSingle,
                IntegralHeight=false,Font=Ui.FontAt(14,false,true),HorizontalScrollbar=true};
            Ui.Place(panel,list,22,y+134,578,100);
            var filenames=new System.Collections.Generic.List<string>();
            var remove=Ui.Button(panel,"Remove selected",408,y+90,192,35,()=>{
                int i=list.SelectedIndex;
                if(i<0)return;
                o.Games.Remove(filenames[i]);
                filenames.RemoveAt(i);
                list.Items.RemoveAt(i);
                list.Visible=list.Items.Count>0;
                main.AutoChanged();
            });
            list.SelectedIndexChanged+=(s,e)=>remove.Enabled=list.SelectedIndex>=0;
            Action<string> refresh=selected=>{
                list.Items.Clear();filenames.Clear();remove.Enabled=false;
                foreach(var rule in o.Games.OrderBy(pair=>pair.Key)) {
                    filenames.Add(rule.Key);
                    int i=list.Items.Add((rule.Value?"Game":"Excluded")+"  ·  "+rule.Key);
                    if(String.Equals(selected,rule.Key,StringComparison.OrdinalIgnoreCase))list.SelectedIndex=i;
                }
                list.Visible=o.Games.Count>0;
            };
            Action<bool> add=include=>{
                using(var dlg=new OpenFileDialog{Title=include?"Choose the game program":"Choose an app to exclude",
                    Filter="Programs (*.exe)|*.exe",RestoreDirectory=true,CheckFileExists=true}) {
                    if(dlg.ShowDialog(this)!=DialogResult.OK)return;
                    if(!o.SetGame(dlg.SafeFileName,include)) {
                        Note("Choose a short program name or remove a rule first.",true);
                        return;
                    }
                    main.AutoChanged();
                    refresh(dlg.SafeFileName);
                    Note("Game detection updated on this PC.");
                }
            };
            Ui.Button(panel,"Add game…",22,y+90,140,35,()=>add(true));
            Ui.Button(panel,"Exclude app…",170,y+90,153,35,()=>add(false));
            refresh(null);
        }
        void Run(string note,Action work,string success,bool joining=false) {
            if(busy)return;
            busy=true;panel.Enabled=false;done.Enabled=false;
            foreach(var t in tabs)t.Enabled=false;
            Note(note);
            string activityCategory=page==3?"Sensors":"Command Center";
            main.Activity.Add(activityCategory,note);
            ThreadPool.QueueUserWorkItem(_=>{
                string error=null;
                try {work();}
                catch(System.ComponentModel.Win32Exception ex) {
                    error=ex.NativeErrorCode==1223?"Windows setup was canceled.":"Windows could not complete this action.";
                }
                catch(Exception ex) {
                    error=joining?"Check the invitation, the selected IP and TCP 47821 on both PCs.":ex.Message;
                }
                main.Post(()=>{
                    if(IsDisposed)return;
                    busy=false;panel.Enabled=true;done.Enabled=true;
                    foreach(var t in tabs)t.Enabled=true;
                    if(error==null) {
                        main.Activity.Add(activityCategory,success);
                        SelectPage(page);
                        if(page==2)main.Body.Mode(true);
                        Note(success);
                    } else {
                        main.Activity.Add(activityCategory,"The requested action failed. See Settings for details.");
                        Note(error,true);
                    }
                });
            });
        }
        void Sharing() {
            var me=mesh.Me;
            bool active=mesh.Active;
            Heading(active?"Sharing is on":me!=null?"Sharing is paused":"Share with trusted PCs",13);
            Info("Every group member can see all other members’ hardware readings, machine names, operating systems and private addresses. Only use a trusted LAN or private VPN.",49,62);
            Ui.Caption(panel,"This PC’s name",22,119,250,23);
            Ui.Caption(panel,"Local IPv4 address",335,119,235,23);
            var name=Ui.Field(panel,me==null?Environment.MachineName:me.name,22,148,290,32);
            var addresses=Mesh.Interfaces();
            if(me!=null && active && !addresses.Contains(me.host))addresses.Insert(0,me.host);
            int choice=me==null?0:Math.Max(0,addresses.IndexOf(me.host));
            var host=Ui.Select(panel,addresses.ToArray(),choice,335,148,264);
            bool ready=addresses.Count>0;
            host.Enabled=!active && ready;
            if(!ready)Note("No private IP found. Connect to your LAN or VPN and reopen Sharing.",true);
            if(mesh.Error!="")Note(mesh.Error,true);
            if(me==null) {
                Heading("Start here on one PC",201);
                Info("Create a group, then generate a one-use invitation for each other PC.",233,37);
                Ui.Button(panel,"Create group",21,276,173,38,()=>{
                    string n=name.Text,ip=host.Text;
                    Run("Starting sharing…",()=>mesh.Connect(n,ip,null),"Group created. You can now invite another machine.");
                },true).Enabled=ready;
                Heading("Already have an invitation?",343);
                Info("Paste both the address and the code. Join only groups you trust.",374,35);
                var invitation=Ui.Field(panel,"",22,415,577,256);
                invitation.AccessibleName="Address and one-time invitation code";
                Ui.Button(panel,"Join group",21,458,173,38,()=>{
                    string n=name.Text,ip=host.Text,token=invitation.Text;
                    if(token.Trim()==""){Note("Paste an invitation first.",true);return;}
                    Run("Connecting directly to the group…",()=>mesh.Connect(n,ip,token),"Connected. Each member exchanges readings directly.",true);
                },true).Enabled=ready;
                return;
            }
            Ui.Button(panel,active?"Rename":"Resume sharing",21,189,165,38,()=>{
                string n=name.Text,ip=host.Text;
                Run("Saving membership…",()=>mesh.Update(n,ip,true),"Sharing settings saved.");
            },!active).Enabled=ready;
            if(active)Ui.Button(panel,"Pause sharing",193,189,157,38,()=>
                Run("Closing connections…",mesh.Pause,"Sharing paused. Saved membership is retained."));
            Ui.Button(panel,"Leave group",451,189,149,38,()=>{
                if(Ui.Confirm(this,"Disconnect this PC and delete its saved membership?\n\nOther PCs keep their group key. To revoke an old key, create a new group and re-invite trusted PCs."))
                    Run("Leaving group…",mesh.Leave,"This PC has left the group.");
            },true).Accent=Ui.Red;
            if(active) {
                Heading("Invite another PC",251);
                Info("An invitation works once for up to 10 minutes. Share it privately. Switching tabs or closing this window cancels unused invitations.",285,53);
                var token=Ui.Field(panel,"",22,347,577);
                token.ReadOnly=true;
                token.AccessibleName="Single-use invitation";
                ActionButton copy=null,cancel=null;
                double expires=0;
                Ui.Button(panel,"New invitation",21,388,175,37,()=>{
                    try {
                        token.Text=mesh.Invite();expires=Format.Now+600;
                        copy.Enabled=cancel.Enabled=true;
                        Note("Copy only to the PC you want to add. Keep this window open.");
                    } catch(Exception ex){Note(ex.Message,true);}
                },true);
                copy=Ui.Button(panel,"Copy",203,388,109,37,()=>{
                    if(!mesh.Pending)return;
                    try {Clipboard.SetText(token.Text);Note("Invitation copied. Avoid leaving it in clipboard history.");}
                    catch(Exception){Note("Could not copy. Select the invitation and use Ctrl + C.",true);}
                });
                cancel=Ui.Button(panel,"Cancel invite",319,388,157,37,()=>{
                    mesh.CancelInvite();token.Text="";copy.Enabled=cancel.Enabled=false;Note("Invitation canceled.");
                });
                copy.Enabled=cancel.Enabled=false;
                var ttl=Ui.Caption(panel,"",488,389,110,35,13,true,Ui.Mint);
                update=()=>{
                    if(!mesh.Pending && token.Text!="") {
                        token.Text="";copy.Enabled=cancel.Enabled=false;
                        Note("Invitation used or expired.");
                    }
                    ttl.Text=mesh.Pending?TimeSpan.FromSeconds(Math.Max(0,expires-Format.Now)).ToString(@"mm\:ss")+" left":"";
                };
            } else Info("Resume to reconnect and invite another machine. To change network addresses, select a different local address before resuming.",266,76);
            Ui.Check(panel,"Share Docker names, images, IDs, status and usage with all members",22,432,585,
                mesh.ShareDocker,value=>Run("Saving Docker sharing…",()=>mesh.SetDockerSharing(value),
                    value?"Docker sharing enabled, including in the tray.":"Docker sharing disabled."));
            Info("Use TCP 47821 only on private networks. Never forward this port.",466,40);
        }
        static string Describe(int status) {return status==1?"Installed":status==0?"Missing":status==-1?"Disabled":"Unknown";}
        void Install(bool driver) {
            string prompt=driver?"Install the verified PawnIO 2.2.0 kernel driver? Keep the default restricted mode. The driver stays installed until removed in Windows Settings.":
                "Install the Pulse temperature reader as a Windows service for this account? It starts on demand, runs locally as System and stops shortly after sampling ends.";
            if(Ui.Confirm(this,prompt+"\n\nWindows will request administrator approval for this setup step."))
                Run("Waiting for Windows setup…",()=>{
                    int result=Tools.Setup(driver,main.DriverFile);
                    if(result!=0 && result!=3010)throw new IOException("Setup returned "+result+". Check the original kit and Windows permissions.");
                },"Setup completed. Follow any restart request, then allow a few seconds for fresh readings.");
        }
        void Sensors() {
            var sample=main.Body.Local;
            string cpu=sample==null?"Waiting for CPU detection…":sample.cpu.name;
            bool needs=Thermal.NeedsDriver(cpu);
            int driver=PawnInstaller.ServiceState("PawnIO"),reader=PawnInstaller.ServiceState("PulseThermalReader");
            bool checking=main.CheckingDriver;
            string installer=main.DriverFile,error=main.DriverError;
            Heading("Local temperature sensors",13);
            Ui.Caption(panel,cpu,22,51,575,30,15,true,Ui.Mint);
            var current=Info("",82,37);
            update=()=>{
                var s=main.Body.Local;
                if((sample==null && s!=null) || checking!=main.CheckingDriver ||
                    installer!=main.DriverFile || error!=main.DriverError){SelectPage(3);return;}
                if(s==null){current.Text="Waiting for readings…";return;}
                current.Text="CPU  "+Format.Temp(s.cpu.temp,o.Fahrenheit)+"      "+String.Join("     ",
                    s.drives.Take(6).Select((d,i)=>Format.Drive(d,i)+"  "+Format.Temp(d.temp,o.Fahrenheit)));
            };
            update();
            bool available=needs && driver==0;
            Info(!available?"Sensor availability depends on the processor and drive controller. A dash indicates a missing or stale reading.":
                checking?"Checking for PawnIO 2.2.0 and downloading it from the official GitHub release if needed…":
                installer!=null?"PawnIO 2.2.0 verified. Choose Install driver and keep the default restricted mode. Windows will request approval.":
                error??"If the CPU temperature stays unavailable, Pulse automatically downloads PawnIO 2.2.0 from GitHub. Installation requires your approval.",123,59);
            Ui.Caption(panel,"1    PawnIO driver",22,202,246,32,15,true);
            Ui.Caption(panel,Describe(driver),272,202,123,32,14,false,driver==1?Ui.Mint:Ui.Gold);
            Ui.Button(panel,!available?(driver==1?"Ready":"Unavailable"):checking?"Checking…":
                installer!=null?"Install driver":error!=null?"Retry download":"Get driver",412,198,186,40,()=>{
                    if(main.DriverFile!=null)Install(true);else main.PrepareDriver();
                },available && !checking).Enabled=available && !checking;
            Ui.Caption(panel,"2    Temperature service",22,251,246,32,15,true);
            Ui.Caption(panel,Describe(reader),272,251,123,32,14,false,reader==1?Ui.Mint:Ui.Gold);
            Ui.Button(panel,reader==1?"Ready":Tools.Has(Tools.Reader)?"Install service":"Kit required",412,247,186,40,()=>Install(false),reader==0 && Tools.Has(Tools.Reader))
                .Enabled=reader==0 && Tools.Has(Tools.Reader);
            Info("For offline setup, place the official PawnIO_setup.exe in the Drivers folder beside Pulse.exe. The temperature service installer is in the Windows ZIP. Pulse verifies both before use.",302,76);
            Heading("In-game overlay",389);
            Info("Select Customize to choose readings, size and position. For a missing FPS count try borderless mode and check your account’s Performance Log Users access. DirectX is built in. The optional PresentMon counter is in the kit.",426,84);
            Note("Pulse 2.1   ·   Local sensors and settings   ·   F1 for this guide");
        }
        protected override void OnFormClosing(FormClosingEventArgs e) {
            if(busy && e.CloseReason==CloseReason.UserClosing){e.Cancel=true;return;}
            base.OnFormClosing(e);
        }
        protected override bool ProcessCmdKey(ref Message m,Keys keys) {
            if(keys==Keys.Escape){Close();return true;}
            return base.ProcessCmdKey(ref m,keys);
        }
        protected override void Dispose(bool disposing) {
            if(disposing) {
                clock.Dispose();
                if(page==2)mesh.CancelInvite();
            }
            base.Dispose(disposing);
        }
    }
}
