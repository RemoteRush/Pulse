using System;
using System.Drawing;
using System.Windows.Forms;
using System.Threading;
using System.Runtime.InteropServices;

namespace PulseLite {
    internal static class OpacityProbe {
        [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point point);
        [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
        [DllImport("user32.dll")] static extern int GetGuiResources(IntPtr process,int kind);
        [DllImport("gdi32.dll")] static extern bool BitBlt(IntPtr dest,int dx,int dy,int w,int h,IntPtr source,int x,int y,uint mode);
        [STAThread]
        static void Main() {
            SetProcessDPIAware();
            Ui.Initialize();
            var o=new Options{Corner=2};
            var bg=Color.FromArgb(148,200,240);
            var handle=System.Diagnostics.Process.GetCurrentProcess().Handle;
            using(var panel=new Form{FormBorderStyle=FormBorderStyle.None,BackColor=bg,
                Location=new Point(Screen.PrimaryScreen.Bounds.Left,Screen.PrimaryScreen.Bounds.Bottom-Ui.P(80)),
                StartPosition=FormStartPosition.Manual,
                TopMost=true,Width=Ui.P(440),Height=Ui.P(80),ShowInTaskbar=false})
            using(var window=new Overlay()) {
                panel.Show();
                Application.DoEvents();
                window.RefreshData(o,null,144,false);
                window.Show();
                foreach(int opacity in Options.Opacities) {
                    o.OverlayOpacity=opacity;
                    window.RefreshData(o,null,144,false);
                    for(int i=0;i<7;i++){Application.DoEvents();Thread.Sleep(25);}
                    if(!window.Layered)throw new Exception("No per-pixel alpha");
                    var point=new Point(window.Left+Ui.P(4),window.Top+Ui.P(14));
                    if(WindowFromPoint(point)!=panel.Handle)throw new Exception("Click-through failed");
                    using(var bitmap=new Bitmap(window.Width,window.Height))
                    using(var g=Graphics.FromImage(bitmap)) {
                        using(var desktop=Graphics.FromHwnd(IntPtr.Zero)) {
                            var source=desktop.GetHdc();
                            var dest=g.GetHdc();
                            try {
                                if(!BitBlt(dest,0,0,window.Width,window.Height,source,window.Left,window.Top,0x40CC0020))
                                    throw new Exception("Capture failed");
                            } finally {g.ReleaseHdc(dest);desktop.ReleaseHdc(source);}
                        }
                        Color value=bitmap.GetPixel(Ui.P(4),Ui.P(14));
                        Console.WriteLine("Opacity "+opacity+" pixel "+value);
                        int alpha=(255*opacity+50)/100;
                        int red=(bg.R*(255-alpha)+Ui.Bg.R*alpha)/255;
                        if(Math.Abs(value.R-red)>3)throw new Exception("Opacity mismatch");
                        bool bright=false;
                        for(int x=0;x<bitmap.Width;x++)for(int y=0;y<bitmap.Height;y++)
                            if(bitmap.GetPixel(x,y).R>222)bright=true;
                        if(!bright)throw new Exception("Text faded");
                        bitmap.Save("lite-"+opacity+".png",System.Drawing.Imaging.ImageFormat.Png);
                    }
                }
                int before=GetGuiResources(handle,0);
                for(int i=0;i<280;i++) {
                    o.OverlayOpacity=Options.Opacities[i%4];
                    window.RefreshData(o,null,110+i,false);
                }
                int after=GetGuiResources(handle,0);
                if(after>before+2)throw new Exception("GDI objects leaked");
                Console.WriteLine("PASS opacity, text, click-through, GDI objects "+before+" -> "+after);
            }
            Ui.Release();
        }
    }
}
