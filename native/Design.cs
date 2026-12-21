using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Text;
using System.Windows.Forms;

namespace PulseLite {
    // The custom surfaces share one set of immutable fonts and use logical pixels.
    internal static class Ui {
        internal static float Scale=1;
        internal static readonly Color
            Bg=C(0x0c1017),Panel=C(0x151c26),Edge=C(0x293544),Raised=C(0x222e3e),
            Ink=C(0xf0f5fc),Sub=C(0xafbed2),Muted=C(0x91a3bc),Dim=C(0x39465a),
            Mint=C(0x59e2ba),Blue=C(0x74bcff),Lilac=C(0xb89aff),Gold=C(0xffc27a),
            Red=C(0xff938d),Accent=C(0x16312e),Danger=C(0x392326);
        static Color C(int hex) {return Color.FromArgb((hex>>16)&255,(hex>>8)&255,hex&255);}
        static readonly Dictionary<int,Font> fonts=new Dictionary<int,Font>();
        internal static void Initialize() {
            using(var g=Graphics.FromHwnd(IntPtr.Zero))Scale=Math.Max(1,g.DpiX/96f);
        }
        internal static int P(float n) {return (int)Math.Round(Scale*n);}
        internal static int D(int n) {return (int)Math.Round(n/Scale);}
        internal static Font FontAt(int px,bool bold=false,bool native=false) {
            int size=native?P(px):px;
            int key=bold?-size:size;
            Font f;
            if(!fonts.TryGetValue(key,out f))fonts[key]=f=new Font(bold?"Segoe UI Semibold":"Segoe UI",
                size,FontStyle.Regular,GraphicsUnit.Pixel);
            return f;
        }
        internal static void Release() {foreach(var f in fonts.Values)f.Dispose();fonts.Clear();}
        internal static void Prepare(Graphics g,float scale=0) {
            float s=scale==0?Scale:scale;
            g.ScaleTransform(s,s);
            g.SmoothingMode=SmoothingMode.AntiAlias;
            g.TextRenderingHint=TextRenderingHint.ClearTypeGridFit;
        }
        static GraphicsPath Path(float x,float y,float w,float h,float r) {
            var p=new GraphicsPath();
            float d=Math.Min(Math.Min(w,h),r*2);
            if(d<1) {p.AddRectangle(new RectangleF(x,y,w,h));return p;}
            p.AddArc(x,y,d,d,180,90);
            p.AddArc(x+w-d,y,d,d,270,90);
            p.AddArc(x+w-d,y+h-d,d,d,0,90);
            p.AddArc(x,y+h-d,d,d,90,90);
            p.CloseFigure();
            return p;
        }
        internal static void Box(Graphics g,Color fill,float x,float y,float w,float h,float radius=0,Color border=default(Color)) {
            if(w<=0 || h<=0)return;
            using(var path=Path(x,y,w,h,radius))
            using(var b=new SolidBrush(fill)) {
                g.FillPath(b,path);
                if(!border.IsEmpty)using(var pen=new Pen(border))g.DrawPath(pen,path);
            }
        }
        internal static void Line(Graphics g,Color color,float x,float y,float x2,float y2,float size=1) {
            using(var pen=new Pen(color,size))g.DrawLine(pen,x,y,x2,y2);
        }
        internal static void Dot(Graphics g,Color c,float x,float y,float r) {
            using(var b=new SolidBrush(c))g.FillEllipse(b,x-r,y-r,2*r,2*r);
        }
        internal static void Text(Graphics g,string text,Color c,int size,float x,float y,float w,float h,
                                  bool bold=false,int align=0) {
            if(w<=0 || h<=0 || String.IsNullOrEmpty(text))return;
            using(var format=new StringFormat(StringFormat.GenericTypographic))
            using(var brush=new SolidBrush(c)) {
                format.Alignment=align==1?StringAlignment.Center:align==2?StringAlignment.Far:StringAlignment.Near;
                format.LineAlignment=StringAlignment.Center;
                format.FormatFlags=StringFormatFlags.NoWrap;
                format.Trimming=StringTrimming.EllipsisCharacter;
                g.DrawString(text,FontAt(size,bold),brush,new RectangleF(x,y,w,h),format);
            }
        }
        internal static void Bar(Graphics g,Color c,int x,int y,int w,float h,double percent) {
            Box(g,Dim,x,y,w,h,h/2);
            Box(g,c,x,y,(float)Math.Min(w,w*percent/100),h,h/2);
        }
        internal static void Logo(Graphics g,int x,int y) {
            Box(g,Mint,x,y,36,36,10);
            using(var p=new Pen(Bg,2.8f){StartCap=LineCap.Round,EndCap=LineCap.Round,LineJoin=LineJoin.Round})
                g.DrawLines(p,new[]{new Point(x+4,y+18),new Point(x+10,y+18),new Point(x+15,y+8),
                    new Point(x+21,y+28),new Point(x+25,y+18),new Point(x+32,y+18)});
        }
        internal static void Chevron(Graphics g,int x,int y,bool open,Color color) {
            int ux=open?5:2,uy=open?2:5;
            using(var p=new Pen(color,1.5f))
                g.DrawLines(p,new[]{new Point(x-ux,y-uy),new Point(x+(open?0:2),y+(open?3:0)),
                    new Point(x+(open?ux:-ux),y+(open?-uy:uy))});
        }
        internal static void Glyph(Graphics g,int id,int x,int y,Color color) {
            using(var pen=new Pen(color,1.4f){LineJoin=LineJoin.Round}) {
                switch(id) {
                    case 0:
                        g.DrawRectangle(pen,x-7,y-7,14,14);
                        g.DrawRectangle(pen,x-3,y-3,6,6);
                        for(int d=-4;d<=4;d+=4)foreach(int a in new[]{-1,1}) {
                            g.DrawLine(pen,x+d,y+a*7,x+d,y+a*10);g.DrawLine(pen,x+a*7,y+d,x+a*10,y+d);
                        }
                        break;
                    case 1:
                        g.DrawRectangle(pen,x-9,y-6,18,11);
                        g.DrawEllipse(pen,x-6,y-3,5,5);
                        g.DrawEllipse(pen,x+2,y-3,5,5);
                        g.DrawLine(pen,x-5,y+8,x+3,y+8);
                        break;
                    case 2:
                        g.DrawRectangle(pen,x-9,y-5,18,10);
                        for(int i=-6;i<9;i+=4)g.DrawLine(pen,x+i,y-2,x+i,y+2);
                        g.DrawLine(pen,x-7,y+8,x+6,y+8);
                        break;
                    case 3:
                        g.DrawPolygon(pen,new[]{new Point(x-9,y+1),new Point(x-6,y-6),new Point(x+6,y-6),
                            new Point(x+9,y+1),new Point(x+9,y+6),new Point(x-9,y+6)});
                        g.DrawLine(pen,x-9,y+1,x+9,y+1);
                        Dot(g,color,x-5,y+3.5f,1);Dot(g,color,x-1,y+3.5f,1);
                        break;
                }
            }
        }
        internal static void Place(Control parent,Control control,int x,int y,int w,int h) {
            control.SetBounds(P(x),P(y),P(w),P(h));
            parent.Controls.Add(control);
        }
        internal static Label Caption(Control host,string text,int x,int y,int w,int h,int px=14,bool title=false,Color c=default(Color)) {
            var l=new Label{Text=text,Font=FontAt(px,title,true),ForeColor=c.IsEmpty?(title?Ink:Sub):c,
                TextAlign=ContentAlignment.MiddleLeft,UseMnemonic=false};
            Place(host,l,x,y,w,h);return l;
        }
        internal static ActionButton Button(Control host,string text,int x,int y,int width,int h,Action click,bool selected=false) {
            var b=new ActionButton{Text=text,Selected=selected};
            b.Click+=(s,e)=>click();
            Place(host,b,x,y,width,h);
            return b;
        }
        internal static CheckBox Check(Control host,string text,int x,int y,int width,bool value,Action<bool> onChange=null) {
            var b=new CheckBox{Text=text,ForeColor=Ink,Font=FontAt(14,false,true),Checked=value,UseMnemonic=false,
                FlatStyle=FlatStyle.Standard,CheckAlign=ContentAlignment.MiddleLeft};
            if(onChange!=null)b.CheckedChanged+=(s,e)=>onChange(b.Checked);
            Place(host,b,x,y,width,30);
            return b;
        }
        internal static Choice Select(Control host,string[] items,int index,int x,int y,int w) {
            var c=new Choice(items,index);
            Place(host,c,x,y,w,31);
            return c;
        }
        internal static TextBox Field(Control host,string text,int x,int y,int w,int max=64) {
            var box=new TextBox{Text=text,MaxLength=max,BorderStyle=BorderStyle.FixedSingle,BackColor=Raised,
                ForeColor=Ink,Font=FontAt(15,false,true)};
            Place(host,box,x,y,w,28);return box;
        }
        internal static void Window(Form form,string title) {
            form.Text=title;
            form.AutoScaleMode=AutoScaleMode.None;
            form.BackColor=Bg;form.ForeColor=Ink;
            form.StartPosition=FormStartPosition.CenterScreen;
            form.Font=FontAt(14,false,true);
            form.Icon=App.Icon;
        }
        internal static bool Confirm(IWin32Window owner,string prompt) {
            return MessageBox.Show(owner,prompt,"Pulse",MessageBoxButtons.YesNo,MessageBoxIcon.Warning,
                MessageBoxDefaultButton.Button2)==DialogResult.Yes;
        }
        internal static void Tell(IWin32Window owner,string message) {
            MessageBox.Show(owner,message,"Pulse",MessageBoxButtons.OK,MessageBoxIcon.Information);
        }
    }

    internal sealed class Choice : Button {
        readonly string[] labels;
        readonly ContextMenuStrip menu=new ContextMenuStrip();
        int selected=-1;
        internal event EventHandler SelectedIndexChanged;
        internal int SelectedIndex {
            get{return selected;}
            set {
                if(value==selected || value<0 || value>=labels.Length)return;
                selected=value;Text=labels[value];
                for(int i=0;i<labels.Length;i++)((ToolStripMenuItem)menu.Items[i]).Checked=i==value;
                if(SelectedIndexChanged!=null)SelectedIndexChanged(this,EventArgs.Empty);
                Invalidate();
            }
        }
        internal Choice(string[] items,int index) {
            labels=items;
            FlatStyle=FlatStyle.Flat;FlatAppearance.BorderSize=0;
            SetStyle(ControlStyles.UserPaint|ControlStyles.OptimizedDoubleBuffer,true);
            Cursor=Cursors.Hand;UseMnemonic=false;
            AccessibleRole=AccessibleRole.DropList;
            menu.Font=Ui.FontAt(14,false,true);
            for(int i=0;i<items.Length;i++) {
                int n=i;
                menu.Items.Add(items[i],null,(s,e)=>SelectedIndex=n);
            }
            if(items.Length>0)SelectedIndex=Math.Max(0,Math.Min(items.Length-1,index));
            else {Text="Unavailable";Enabled=false;}
        }
        protected override bool IsInputKey(Keys key) {
            return key==Keys.Up || key==Keys.Down || base.IsInputKey(key);
        }
        protected override void OnKeyDown(KeyEventArgs e) {
            if(e.KeyCode==Keys.Down || e.KeyCode==Keys.Up) {
                SelectedIndex+=(e.KeyCode==Keys.Down?1:-1);e.Handled=true;
            } else base.OnKeyDown(e);
        }
        protected override void OnClick(EventArgs e) {
            base.OnClick(e);
            if(labels.Length>0)menu.Show(this,new Point(0,Height));
        }
        protected override void OnPaint(PaintEventArgs e) {
            var g=e.Graphics;g.Clear(Parent.BackColor);Ui.Prepare(g);
            int w=Ui.D(Width),h=Ui.D(Height);
            Ui.Box(g,Ui.Raised,1,1,w-2,h-2,6,Focused&&ShowFocusCues?Ui.Mint:Ui.Dim);
            Ui.Text(g,Text,Enabled?Ui.Ink:Ui.Sub,14,11,0,w-42,h);
            Ui.Chevron(g,w-16,h/2,true,Ui.Sub);
        }
        protected override void Dispose(bool disposing){if(disposing)menu.Dispose();base.Dispose(disposing);}
    }

    internal sealed class ActionButton : Button {
        bool hot,down,selected;
        internal Color Accent=Ui.Mint;
        internal bool Selected {get{return selected;}set{if(selected!=value){selected=value;Invalidate();}}}
        internal ActionButton() {
            SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer,true);
            FlatStyle=FlatStyle.Flat;
            FlatAppearance.BorderSize=0;
            UseMnemonic=false;
            Cursor=Cursors.Hand;
        }
        protected override void OnMouseEnter(EventArgs e) {base.OnMouseEnter(e);hot=true;Invalidate();}
        protected override void OnMouseLeave(EventArgs e) {base.OnMouseLeave(e);hot=false;Invalidate();}
        protected override void OnMouseDown(MouseEventArgs e) {base.OnMouseDown(e);down=true;Invalidate();}
        protected override void OnMouseUp(MouseEventArgs e) {base.OnMouseUp(e);down=false;Invalidate();}
        protected override void OnGotFocus(EventArgs e) {base.OnGotFocus(e);Invalidate();}
        protected override void OnLostFocus(EventArgs e) {base.OnLostFocus(e);Invalidate();}
        protected override void OnPaint(PaintEventArgs e) {
            Graphics g=e.Graphics;
            g.Clear(Parent.BackColor);
            Ui.Prepare(g);
            int w=Ui.D(Width),h=Ui.D(Height);
            Color fg=Enabled ? selected?Accent:hot?Ui.Ink:Ui.Sub : Ui.Muted;
            Color bg=!Enabled?Ui.Bg:down&&hot?Ui.Dim:hot?Ui.Raised:selected?(Accent==Ui.Red?Ui.Danger:Ui.Accent):Ui.Panel;
            Ui.Box(g,bg,1,1,w-2,h-2,8,Focused&&ShowFocusCues?Ui.Mint:selected?Color.FromArgb(96,Accent):Ui.Edge);
            Ui.Text(g,Text,fg,14,3,0,w-6,h,true,1);
        }
    }
}
