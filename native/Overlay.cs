using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.Drawing.Text;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Windows.Forms;

namespace PulseLite {
    // No game injection. This is a topmost, click-through, nonactivating desktop window.
    internal sealed class Strip {
        sealed class Group {
            internal string Name;
            internal Color Color;
            internal int Label,Width;
            internal List<KeyValuePair<string,int>> Cells=new List<KeyValuePair<string,int>>();
            internal Group(string name,Color color,int label) {
                Name=name;Color=color;Width=Label=label;
            }
            internal Group Add(bool show,string value,int width) {
                if(show){Cells.Add(new KeyValuePair<string,int>(value,width));Width+=width;}
                return this;
            }
        }
        readonly List<Group> groups=new List<Group>();
        internal const int Height=28;
        internal static float Zoom(Options o) {return Ui.Scale*(o.Size==0?.85f:o.Size==1?1.2f:1.45f);}
        internal int Width {get;private set;}
        internal int Extra {get;private set;}
        internal int Opacity {get;private set;}
        internal string Identity {get;private set;}
        internal Strip(Options o,Snapshot data,int frames,bool paused,int limit) {
            var cpu=data==null?new Device():data.cpu;
            var gpu=data==null?new Device():data.Busiest();
            var ram=data==null?null:data.ram;
            if(paused)groups.Add(new Group("Paused",Ui.Gold,48));
            if(o.Has(0))groups.Add(new Group("FPS",Ui.Gold,25)
                .Add(true,frames<=0?"—":frames.ToString(),frames>=1000?36:31));
            if(o.Has(1)||o.Has(2))groups.Add(new Group("GPU",Ui.Blue,30)
                .Add(o.Has(1),Format.Percent(gpu.load),40)
                .Add(o.Has(2),Format.Temp(gpu.temp,o.Fahrenheit),44));
            if(o.Has(3)||o.Has(4))groups.Add(new Group("CPU",Ui.Mint,29)
                .Add(o.Has(3),Format.Percent(cpu.load),40)
                .Add(o.Has(4),Format.Temp(cpu.temp,o.Fahrenheit),44));
            if(o.Has(5)||o.Has(6)) {
                string used=ram==null?"—":(ram.used/Format.GiB).ToString("0.0")+" GiB";
                groups.Add(new Group("RAM",Ui.Lilac,32)
                    .Add(o.Has(6),ram==null?"—":Format.Percent(ram.load),40)
                    .Add(o.Has(5),used,used.Length>9?84:69));
            }
            if((o.Has(7)||o.Has(8)) && data!=null) {
                for(int i=0;i<data.drives.Length;i++) {
                    var device=data.drives[i];
                    if(o.Hidden.Contains(device.id))continue;
                    string label=Format.Drive(device,i);
                    groups.Add(new Group(label,Ui.Gold,label.Length<3?21:33)
                        .Add(o.Has(7),Format.Percent(device.load),40)
                        .Add(o.Has(8),Format.Temp(device.temp,o.Fahrenheit),44));
                }
            }
            if(groups.Count==0)groups.Add(new Group("Drives",Ui.Gold,42).Add(true,"—",22));
            Width=16+groups.Sum(c=>c.Width)+13*(groups.Count-1);
            while(groups.Count>1 && Width+(Extra>0?42:0)>limit) {
                int i=groups.Count-1;
                Width-=groups[i].Width+13;
                groups.RemoveAt(i);
                Extra++;
            }
            if(Extra>0)Width+=42;
            Opacity=o.OverlayOpacity;
            var b=new StringBuilder().Append(Width).Append('/').Append(Extra).Append('/').Append(Opacity);
            foreach(var group in groups) {
                b.Append('/').Append(group.Name);
                foreach(var cell in group.Cells)b.Append(' ').Append(cell.Key);
            }
            Identity=b.ToString();
        }
        internal void Paint(Graphics g) {
            g.TextRenderingHint=TextRenderingHint.AntiAliasGridFit;
            int alpha=(255*Opacity+50)/100;
            Ui.Box(g,Color.FromArgb(alpha,Ui.Bg),0,0,Width,Height);
            Ui.Line(g,Ui.Dim,0,0,Width,0);
            Ui.Line(g,Ui.Dim,0,Height-1,Width,Height-1);
            Ui.Line(g,Ui.Dim,0,0,0,Height);
            Ui.Line(g,Ui.Dim,Width-1,0,Width-1,Height);
            int x=9;
            foreach(var item in groups) {
                if(x>9) {
                    Ui.Line(g,Ui.Dim,x+4,6,x+4,22);
                    x+=13;
                }
                if(Opacity<100)Ui.Text(g,item.Name,Color.Black,12,x,1,item.Label,Height,true);
                Ui.Text(g,item.Name,item.Color,12,x,0,item.Label,Height,true);
                x+=item.Label;
                foreach(var cell in item.Cells) {
                    if(Opacity<100)Ui.Text(g,cell.Key,Color.Black,14,x,1,cell.Value,Height,true,1);
                    Ui.Text(g,cell.Key,Ui.Ink,14,x,0,cell.Value,Height,true,1);
                    x+=cell.Value;
                }
            }
            if(Extra>0)Ui.Text(g,"+"+Extra,Ui.Sub,12,x+1,0,40,Height,true,1);
        }
    }
    internal sealed class Overlay : Form {
        Strip strip;
        float factor;
        bool fallback;
        [StructLayout(LayoutKind.Sequential,Pack=1)]
        struct Blend {internal byte Operation,Flags,Alpha,Format;}
        [DllImport("user32.dll",SetLastError=true)]
        static extern bool UpdateLayeredWindow(IntPtr window,IntPtr dest,ref Point at,ref Size size,
            IntPtr source,ref Point origin,uint key,ref Blend blend,uint flags);
        [DllImport("gdi32.dll")] static extern IntPtr CreateCompatibleDC(IntPtr dc);
        [DllImport("gdi32.dll")] static extern IntPtr CreateBitmap(int width,int height,uint planes,uint bits,IntPtr pixels);
        [DllImport("gdi32.dll")] static extern IntPtr SelectObject(IntPtr dc,IntPtr obj);
        [DllImport("gdi32.dll")] static extern bool DeleteObject(IntPtr obj);
        [DllImport("gdi32.dll")] static extern bool DeleteDC(IntPtr dc);
        internal Overlay() {
            AutoScaleMode=AutoScaleMode.None;
            FormBorderStyle=FormBorderStyle.None;
            StartPosition=FormStartPosition.Manual;
            TopMost=true;ShowInTaskbar=false;DoubleBuffered=true;
            BackColor=Ui.Bg;
        }
        protected override bool ShowWithoutActivation {get{return true;}}
        protected override CreateParams CreateParams {
            get {
                var cp=base.CreateParams;
                cp.ExStyle|=0x080800a0; // NOACTIVATE | LAYERED | TOOLWINDOW | TRANSPARENT
                return cp;
            }
        }
        protected override void WndProc(ref Message m) {
            if(m.Msg==0x84){m.Result=new IntPtr(-1);return;}
            base.WndProc(ref m);
        }
        internal void RefreshData(Options o,Snapshot sample,int fps,bool paused,GameWindow game=null) {
            var screens=Screen.AllScreens;
            var screen=o.Screen>0 && o.Screen<=screens.Length?screens[o.Screen-1]:Screen.PrimaryScreen;
            if(screen==null)return;
            var bounds=game!=null && o.Screen==0?game.ScreenBounds:screen.Bounds;
            float scale=Strip.Zoom(o);
            int pad=Ui.P(2);
            var value=new Strip(o,sample,fps,paused,(int)((bounds.Width-2*pad)/scale));
            int w=(int)Math.Ceiling(value.Width*scale),h=(int)Math.Ceiling(Strip.Height*scale);
            int x=o.Corner%2==0?bounds.Left+pad:bounds.Right-pad-w;
            int y=o.Corner<2?bounds.Top+pad:bounds.Bottom-pad-h;
            var rect=new Rectangle(x,y,w,h);
            bool change=strip==null || value.Identity!=strip.Identity || factor!=scale || Bounds!=rect;
            factor=scale;strip=value;
            if(Bounds!=rect)Bounds=rect;
            if(change)Present();
        }
        internal bool Layered {get{return !fallback;}}
        void Present() {
            if(strip==null || Width<=0 || Height<=0)return;
            if(!fallback) {
                using(var bitmap=new Bitmap(Width,Height,PixelFormat.Format32bppPArgb)) {
                    using(var g=Graphics.FromImage(bitmap)) {
                        Ui.Prepare(g,factor);
                        strip.Paint(g);
                    }
                    var dc=CreateCompatibleDC(IntPtr.Zero);
                    if(dc!=IntPtr.Zero)try {
                        // GetHbitmap composites against a second background on some GDI+
                        // versions. Preserve the exact premultiplied channels from the strip.
                        var pixels=bitmap.LockBits(new Rectangle(Point.Empty,bitmap.Size),
                            ImageLockMode.ReadOnly,PixelFormat.Format32bppPArgb);
                        IntPtr h;
                        try {h=CreateBitmap(Width,Height,1,32,pixels.Scan0);}
                        finally {bitmap.UnlockBits(pixels);}
                        try {
                            var old=SelectObject(dc,h);
                            if(old!=IntPtr.Zero)try {
                                Point at=Location,origin=Point.Empty;
                                Size size=Size;
                                var blend=new Blend{Alpha=255,Format=1};
                                if(UpdateLayeredWindow(Handle,IntPtr.Zero,ref at,ref size,
                                    dc,ref origin,0,ref blend,2))return;
                            } finally {SelectObject(dc,old);}
                        } finally {DeleteObject(h);}
                    } finally {DeleteDC(dc);}
                }
                fallback=true;
            }
            // Low-color desktops can reject per-pixel alpha. Keep the strip readable.
            Opacity=strip.Opacity/100.0;
            Invalidate();
        }
        protected override void OnShown(EventArgs e) {
            base.OnShown(e);
            Present();
        }
        protected override void OnPaint(PaintEventArgs e) {
            if(strip==null || !fallback)return;
            Ui.Prepare(e.Graphics,factor);
            strip.Paint(e.Graphics);
        }
    }
}
