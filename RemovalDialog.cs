using System;
using System.Drawing;
using System.Windows.Forms;

internal sealed class RemovalPlan {
    internal bool Profile,Reader,Driver;
    internal string Name,Folder,Summary,ReaderHold,DriverHold,ProfileHold;
    internal bool All {get{return (Profile || Reader || Driver) && (Profile || ProfileHold!=null) &&
        (Reader || ReaderHold!=null) && (Driver || DriverHold!=null);}}
    internal static string Detail(string hold,string ready) {
        return hold==null?ready:hold==""?"Not installed.":hold;
    }
    internal string Review() {
        return "Remove "+Name+" from this folder?\n\n"+Folder+"\n\n"+Summary+
            "\n\nSettings and saved group membership: "+(ProfileHold==""?"none found":Detail(ProfileHold,Profile?"erase":"keep"))+
            "\nTemperature service: "+Detail(ReaderHold,Reader?"remove if idle":"keep")+
            "\nPawnIO: "+Detail(DriverHold,Driver?"remove only if unused":"keep");
    }
}

internal sealed class RemovalDialog : Form {
    static readonly Color Background=Color.FromArgb(13,18,26),PanelColor=Color.FromArgb(23,32,45),
        Light=Color.FromArgb(236,243,250),Muted=Color.FromArgb(169,188,208),
        Mint=Color.FromArgb(100,229,194),Red=Color.FromArgb(255,153,144);
    readonly RemovalPlan plan;
    readonly CheckBox profile,reader,driver;
    readonly Button basic,all,remove;
    readonly Label hint;
    readonly Panel content;
    readonly float scale;
    int P(int px){return (int)Math.Round(px*scale);}
    T Place<T>(T control,int x,int y,int width,int height) where T:Control {
        control.SetBounds(P(x),P(y),P(width),P(height));
        content.Controls.Add(control);
        return control;
    }
    Label TextAt(string value,int x,int y,int width,int height,int size,Color color,bool bold=false) {
        var label=new Label{Text=value,ForeColor=color,UseMnemonic=false,AutoEllipsis=true,
            TextAlign=ContentAlignment.MiddleLeft,Font=new Font("Segoe UI",P(size),
            bold?FontStyle.Bold:FontStyle.Regular,GraphicsUnit.Pixel)};
        return Place(label,x,y,width,height);
    }
    Button ActionAt(string value,int x,int y,int width) {
        var button=new Button{Text=value,FlatStyle=FlatStyle.Flat,ForeColor=Light,BackColor=PanelColor,
            UseVisualStyleBackColor=false,Cursor=Cursors.Hand};
        button.FlatAppearance.BorderSize=0;
        return Place(button,x,y,width,39);
    }
    CheckBox Option(string title,string hold,string detail,int y) {
        var box=Place(new CheckBox{Text=title,Enabled=hold==null,ForeColor=Light,BackColor=PanelColor,
            UseVisualStyleBackColor=false,Padding=new Padding(P(12),0,0,0)},22,y,522,35);
        var label=TextAt(RemovalPlan.Detail(hold,detail),22,y+35,522,32,13,
            hold!=null && hold!=""?Red:Muted);
        label.BackColor=PanelColor;
        label.Padding=new Padding(P(32),0,0,P(6));
        if(hold!=null) {
            // Disabled checkbox text uses the system colors. Draw an accessible
            // summary on the dark surface instead of hiding the reason for a hold.
            box.Visible=false;
            var caption=TextAt(title+(hold==""?"":"   ·   Kept"),22,y,522,35,14,Muted,true);
            caption.BackColor=PanelColor;caption.Padding=new Padding(P(12),0,0,0);
        }
        return box;
    }
    internal RemovalDialog(RemovalPlan options) {
        plan=options;
        using(var g=Graphics.FromHwnd(IntPtr.Zero))scale=Math.Max(1,g.DpiX/96f);
        AutoScaleMode=AutoScaleMode.None;
        Text="Uninstall "+plan.Name;
        Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        StartPosition=FormStartPosition.CenterScreen;FormBorderStyle=FormBorderStyle.FixedDialog;
        MaximizeBox=false;MinimizeBox=false;BackColor=Background;ForeColor=Light;
        Font=new Font("Segoe UI",P(14),GraphicsUnit.Pixel);
        var screen=Screen.PrimaryScreen.WorkingArea;
        ClientSize=new Size(Math.Min(P(586),screen.Width-30),Math.Min(P(575),screen.Height-P(65)));
        AutoScroll=true;
        content=new Panel{Size=new Size(P(566),P(575)),BackColor=Background};
        Controls.Add(content);
        TextAt("PULSE    /    UNINSTALL",22,13,510,23,12,Mint,true);
        TextAt("Remove "+plan.Name,21,38,520,40,24,Light,true);
        var path=TextAt(plan.Folder,22,79,522,25,13,Muted);
        path.AccessibleName=plan.Folder;
        TextAt(plan.Summary,22,105,522,53,14,Light);
        basic=ActionAt("App only",22,166,254);
        all=ActionAt("Remove everything",286,166,258);
        profile=Option("Erase my settings and Command Center membership",plan.ProfileHold==""?"No profile found for this user.":plan.ProfileHold,
            "For this edition on your account. You’ll need to rejoin your group.",217);
        reader=Option("Remove the shared temperature service",plan.ReaderHold,
            "For all users. The reader must be idle and no other Pulse can be using it.",292);
        driver=Option("Remove PawnIO only if unused",plan.DriverHold,
            "For all users. Keep it if another app needs it, even when closed.",367);
        hint=TextAt("",22,440,522,58,13,Muted);
        var cancel=ActionAt("Cancel",237,511,125);
        cancel.DialogResult=DialogResult.Cancel;CancelButton=cancel;
        remove=ActionAt("Uninstall",374,511,170);
        remove.BackColor=Red;remove.ForeColor=Background;
        basic.Click+=(s,e)=>SelectAll(false);
        all.Click+=(s,e)=>SelectAll(true);
        profile.CheckedChanged+=(s,e)=>Sync();
        reader.CheckedChanged+=(s,e)=>{if(!reader.Checked)driver.Checked=false;Sync();};
        driver.CheckedChanged+=(s,e)=>{if(driver.Checked && reader.Enabled)reader.Checked=true;Sync();};
        remove.Click+=(s,e)=>{
            Sync();
            if(MessageBox.Show(this,plan.Review()+"\n\nProceed with removal?",Text,
                MessageBoxButtons.YesNo,MessageBoxIcon.Warning,MessageBoxDefaultButton.Button2)==DialogResult.Yes)
                DialogResult=DialogResult.OK;
        };
        Shown+=(s,e)=>cancel.Focus();
        Sync();
    }
    internal void SelectAll(bool full) {
        profile.Checked=full && profile.Enabled;
        reader.Checked=full && reader.Enabled;
        driver.Checked=full && driver.Enabled;
        Sync();
    }
    void Sync() {
        plan.Profile=profile.Checked;plan.Reader=reader.Checked;plan.Driver=driver.Checked;
        bool minimal=!plan.Profile && !plan.Reader && !plan.Driver;
        basic.BackColor=minimal?Mint:PanelColor;basic.ForeColor=minimal?Background:Light;
        all.BackColor=plan.All?Mint:PanelColor;all.ForeColor=plan.All?Background:Light;
        all.Enabled=profile.Enabled || reader.Enabled || driver.Enabled;
        hint.Text=plan.Reader || plan.Driver?
            "Windows will ask for administrator approval. Quit both editions first. Shared components stay installed if a safety check fails.":
            plan.Profile?"Erasing these settings is permanent. Other files and shared components will stay in place.":
            "Your settings, saved group membership and shared components will stay in place. Quit this copy from the tray before uninstalling.";
    }
}
