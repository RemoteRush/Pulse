using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Diagnostics;
using System.Security.Cryptography;
using System.Windows.Forms;
using System.Runtime.InteropServices;
using Microsoft.Win32;

[assembly: DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
[assembly: System.Reflection.AssemblyTitle("Uninstall Pulse")]
[assembly: System.Reflection.AssemblyProduct("Pulse removal tool")]
[assembly: System.Reflection.AssemblyVersion("1.1.0.0")]
internal static class UninstallPulse {
    const string title="Uninstall Pulse";
    static readonly string root=AppDomain.CurrentDomain.BaseDirectory;
    static bool Same(string a,string b){return String.Equals(a,b,StringComparison.OrdinalIgnoreCase);}
    static bool Verified(string path,string digest) {
        if(!File.Exists(path))return false;
        if((File.GetAttributes(path)&FileAttributes.ReparsePoint)!=0)return false;
        for(var dir=new FileInfo(path).Directory;dir!=null;dir=dir.Parent)
            if((dir.Attributes&FileAttributes.ReparsePoint)!=0)return false;
        using(var stream=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.Read))
        using(var sha=SHA256.Create()) {
            return stream.Length<64000000 && Same(BitConverter.ToString(sha.ComputeHash(stream)).Replace("-",""),digest);
        }
    }
    static bool NativeLogin(string command,string exe) {
        return Same(command,"\""+exe+"\" --tray") || Same(command,"\""+exe+"\" --login-dashboard");
    }
    static bool Login(string exe,bool lite,bool apply) {
        if(lite) {

#if TEST_FIXTURE
            string value=Path.Combine(root,"fixture-run-value.txt");
            if(!File.Exists(value) || !NativeLogin(File.ReadAllText(value),exe))return false;
            if(apply)File.Delete(value);
            return true;
#else
            using(var key=Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run",apply)) {
                if(key==null || !NativeLogin(key.GetValue("Pulse Lite",null,RegistryValueOptions.DoNotExpandEnvironmentNames) as string,exe))return false;
                if(apply)key.DeleteValue("Pulse Lite",false);
                return true;
            }
#endif
        }
#if TEST_FIXTURE
        string folder=root;
#else
        string folder=Environment.GetFolderPath(Environment.SpecialFolder.Startup);
#endif
        if(String.IsNullOrEmpty(folder))return false;
        string path=Path.Combine(folder,"Pulse Monitor.lnk");
        if(!File.Exists(path)||(File.GetAttributes(path)&FileAttributes.ReparsePoint)!=0)return false;
        dynamic shell=Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell",true));
        dynamic shortcut=shell.CreateShortcut(path);
        bool owned=Same((string)shortcut.TargetPath,exe) && ((string)shortcut.Arguments=="--tray" || (string)shortcut.Arguments=="--login-dashboard") &&
            (string)shortcut.Description=="Pulse Monitor - background metrics";
        if(apply && owned)File.Delete(path);
        return owned;
    }
    static string Profile(bool lite) {
#if TEST_FIXTURE
        string local=Path.Combine(root,"fixture-profile");
#else
        string local=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
#endif
        if(String.IsNullOrEmpty(local))throw new IOException("Cannot find this user's settings.");
        return Path.Combine(local,lite?"PulseLite":"PulseMonitor");
    }
    static string InspectProfile(bool lite,Dictionary<string,string> reviewed) {
        try {
            string directory=Profile(lite);
            if(!Directory.Exists(directory))return "";
            if(!Components.Plain(directory))return "Linked profile folder. No personal data will be erased.";
            if(lite) {
                string cache=Path.Combine(directory,"PawnIO-2.2.0-setup.exe");
                if(Verified(cache,ComponentPins.PawnIO))reviewed[cache]=ComponentPins.PawnIO;
            }
            string[] names=lite?new[]{"settings.ini","command-center.bin","activity.log"}:
                new[]{"preferences.json","group.json","activity.json"};
            foreach(string name in names) {
                string path=Path.Combine(directory,name);
                if(!File.Exists(path))continue;
                if(!Components.Plain(path))return "A linked profile file was detected.";
                using(var file=File.OpenRead(path))
                using(var sha=SHA256.Create()) {
                    if(file.Length>131072)return "The profile contains an unexpectedly large file.";
                    reviewed[path]=BitConverter.ToString(sha.ComputeHash(file)).Replace("-","");
                }
            }
            return null;
        } catch(Exception){return "Could not verify this user's profile.";}
    }
    static bool AnotherLogin(bool lite,string exe) {
#if TEST_FIXTURE
        return File.Exists(Path.Combine(root,"other-login.fixture"));
#else
        using(var key=Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Run")) {
            string command=key==null?null:key.GetValue("Pulse Lite",null,RegistryValueOptions.DoNotExpandEnvironmentNames) as string;
            if(!String.IsNullOrEmpty(command) && (!lite || !NativeLogin(command,exe)))return true;
        }
        string startup=Environment.GetFolderPath(Environment.SpecialFolder.Startup);
        if(String.IsNullOrEmpty(startup))return true;
        return File.Exists(Path.Combine(startup,"Pulse Monitor.lnk")) && (lite || !Login(exe,false,false));
#endif
    }
    static void AssessShared(RemovalPlan plan,bool lite,string exe) {
        try {
#if TEST_FIXTURE
            plan.ReaderHold=null;
            plan.DriverHold=File.Exists(Path.Combine(root,"other-app.fixture"))?"Another app may need PawnIO.":null;
#else
            plan.ReaderHold=Components.CheckReader();
            plan.DriverHold=Components.CheckDriver();
            if(plan.DriverHold==null && Components.OtherConsumer())plan.DriverHold="Another installed or running app may need PawnIO.";
#endif
            if(AnotherLogin(lite,exe)) {
                if(plan.ReaderHold==null)plan.ReaderHold="Another Pulse startup entry depends on the reader.";
                if(plan.DriverHold==null)plan.DriverHold="Another Pulse startup entry is present.";
            }
            if(plan.DriverHold==null && !String.IsNullOrEmpty(plan.ReaderHold))
                plan.DriverHold="The shared temperature service must be removed first.";
        } catch(Exception) {
            plan.ReaderHold=plan.DriverHold="Could not confirm shared component usage.";
        }
    }
    static int Shared(RemovalPlan plan) {
        if(!plan.Driver && !plan.Reader)return 0;
#if TEST_FIXTURE
        if(File.Exists(Path.Combine(root,"cancel.fixture")))return Components.Cancel;
        if(File.Exists(Path.Combine(root,"busy.fixture")))return Components.ReaderKept|Components.DriverKept;
        return (plan.Reader?Components.ReaderGone:0)|(plan.Driver?Components.DriverGone:0);
#else
        string action=plan.Reader?(plan.Driver?"both":"reader"):"pawnio";
        string folder=Path.Combine(Path.GetTempPath(),"Pulse-"+Guid.NewGuid().ToString("N"));
        string path=Path.Combine(folder,"PulseComponentRemoval.exe");
        if(!Components.Plain(Path.GetTempPath().TrimEnd('\\')))throw new IOException("A local temporary folder is required.");
        Directory.CreateDirectory(folder);
        try {
            if(!Components.Plain(folder))throw new IOException("Unexpected temporary folder.");
            using(var source=typeof(UninstallPulse).Assembly.GetManifestResourceStream("PulseComponentRemoval.exe"))
            using(var file=new FileStream(path,FileMode.CreateNew,FileAccess.Write,FileShare.None))source.CopyTo(file);
            using(Components.Locked(path,Release.Helper))
            using(var process=Process.Start(new ProcessStartInfo(path,action) {
                Verb="runas",UseShellExecute=true,WorkingDirectory=Environment.SystemDirectory
            })) {
                if(process==null)return Components.Cancel;
                process.WaitForExit();
                int result=process.ExitCode;
                if(result<=0 || result>127)throw new IOException("The shared component check stopped unexpectedly.");
                return result;
            }
        } catch(System.ComponentModel.Win32Exception e) {
            if(e.NativeErrorCode==1223)return Components.Cancel;
            throw;
        } finally {
            try {if(Components.Plain(folder)){File.Delete(path);Directory.Delete(folder,false);}}
            catch(IOException){}catch(UnauthorizedAccessException){}
        }
#endif
    }
    static void EmptyFolder(string path) {
        try {
            if(Directory.Exists(path) && Components.Plain(path) && !Directory.EnumerateFileSystemEntries(path).Any())
                Directory.Delete(path,false);
        } catch(IOException){}catch(UnauthorizedAccessException){}
    }
    static int RemoveReviewed(Dictionary<string,string> files,string except) {
        int kept=0;
        foreach(var pair in files)if(!Same(pair.Key,except)) {
            try {if(Verified(pair.Key,pair.Value))File.Delete(pair.Key);else kept++;}
            catch(IOException){kept++;}catch(UnauthorizedAccessException){kept++;}
        }
        return kept;
    }
    static int Apply(RemovalPlan plan,bool lite,string exe,Dictionary<string,string> files,
                     Dictionary<string,string> profile,bool login,int changed,out string summary) {
        summary="Cancelled. No files were removed.";
        string app=Path.GetFileNameWithoutExtension(exe);
#if !TEST_FIXTURE
        foreach(var process in Process.GetProcessesByName(app))using(process) {
            try {
                if(plan.Profile || Same(process.MainModule.FileName,exe))
                    throw new IOException("Choose Quit in the "+app+" tray menu and try again.");
            } catch(InvalidOperationException){}
            catch(System.ComponentModel.Win32Exception) {
                throw new IOException("A running "+app+" could not be checked. Quit it first.");
            }
        }
        if((plan.Reader || plan.Driver) && Components.PulseBusy())
            throw new IOException("Quit all copies of Pulse and Pulse Lite before removing shared components.");
#endif
        if(!Verified(exe,files[exe]))throw new IOException("The executable changed. Nothing was removed.");
        int result;
        using(var locked=new FileStream(exe,FileMode.Open,FileAccess.Read,FileShare.None)) {
            if((plan.Reader || plan.Driver) && AnotherLogin(lite,exe))
                throw new IOException("Another startup entry was found. Shared components are still needed.");
            result=Shared(plan);
        }
        if((result&Components.Cancel)!=0)return 0;
        var report=new List<string>();
        if((result&Components.ReaderGone)!=0)report.Add("Removed the temperature service.");
        if((result&Components.DriverGone)!=0)report.Add("Removed PawnIO.");
        if((result&Components.ReaderKept)!=0)report.Add("Temperature service removal was blocked or could not be verified.");
        if((result&Components.DriverKept)!=0)report.Add("PawnIO removal was blocked or could not be verified.");
        if((result&Components.Failed)!=0)report.Add("Check shared components in Windows before retrying.");
        if((result&Components.Restart)!=0)report.Add("Restart Windows to finish removing PawnIO.");
        if((result&(Components.ReaderKept|Components.DriverKept|Components.Failed))!=0)
            report.Add("A component may still be in use. Other apps were not stopped.");
#if !TEST_FIXTURE
        if(plan.Profile && Components.Running(app))throw new IOException("Pulse restarted. Your profile was kept.\n"+String.Join("\n",report));
#endif
        if(!Verified(exe,files[exe]))throw new IOException("The app changed. It was kept.\n"+String.Join("\n",report));
        try {File.Delete(exe);}
        catch(Exception e){throw new IOException(e.Message+"\n"+String.Join("\n",report));}
        report.Insert(0,"Removed "+plan.Name+".");
        int skipped=RemoveReviewed(files,exe);
        if(skipped+changed>0)report.Add("Changed or locked app files kept: "+(skipped+changed)+".");
        bool loginFailed=false;
        if(login) {
            try {if(Login(exe,lite,true))report.Add("Removed the matching login entry.");}
            catch(Exception){report.Add("Could not remove the startup entry. Check Windows Startup apps.");loginFailed=true;}
        }
        if(plan.Profile) {
            int kept=RemoveReviewed(profile,null);
            skipped+=kept;
            EmptyFolder(Profile(lite));
            report.Add(kept==0?"Erased the reviewed settings and saved group membership.":
                "Some settings changed or were locked and could not be erased.");
        }
        foreach(string folder in new[]{"Drivers","Sensors","FrameRate"}) {
            string path=Path.Combine(root,folder);
            if(files.Keys.Any(x=>Same(Path.GetDirectoryName(x),path)))EmptyFolder(path);
        }
        summary=String.Join("\n",report)+"\n\nYou can delete this uninstaller after closing it.";
        return skipped==0 && !loginFailed && (result&(Components.ReaderKept|Components.DriverKept|Components.Failed))==0?0:2;
    }
#if TEST_FIXTURE
    static void Prepare(Control c) {
        var handle=c.Handle;
        c.PerformLayout();
        foreach(Control child in c.Controls)Prepare(child);
    }
#endif
    static int Run(string[] args) {
        bool lite=File.Exists(Path.Combine(root,"PulseLite.exe"));
        if(lite==File.Exists(Path.Combine(root,"Pulse.exe")) || !Components.Plain(root))
            throw new IOException("Place this uninstaller in a local folder containing exactly one Pulse.exe or PulseLite.exe.");
        string app=lite?"PulseLite.exe":"Pulse.exe",exe=Path.Combine(root,app);
        var files=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
        var profile=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
        int changed=0;
        var versions=lite?new[]{Release.Lite,Release.GraphLite,Release.CycleLite,Release.RecoveryLite,Release.CaptureLite,Release.NativeLite,Release.ClassicLite,Release.PreparedLite,Release.SessionLite,Release.OverlayLite,Release.PriorLite,Release.PreviousLite}
                         :new[]{Release.Full,Release.GraphFull,Release.CycleFull,Release.RecoveryFull,Release.CaptureFull,Release.NativeFull,Release.ClassicFull,Release.ActivityFull,Release.PreparedFull,Release.SessionFull,Release.OverlayFull,Release.PriorFull,Release.PreviousFull};
        string[] records=versions.FirstOrDefault(v=>Verified(exe,v.First(x=>Same(x.Substring(65),app)).Substring(0,64)));
        if(records==null)throw new IOException("The executable does not match a supported release. Nothing was removed.");
        if(records==Release.Full || records==Release.GraphFull || records==Release.CycleFull || records==Release.RecoveryFull || records==Release.CaptureFull || records==Release.NativeFull)lite=true; // The native primary build uses the Lite profile and Run entry.
        foreach(string record in records) {
            string file=Path.GetFullPath(Path.Combine(root,record.Substring(65)));
            if(!file.StartsWith(root,StringComparison.OrdinalIgnoreCase))throw new IOException("Invalid package path.");
            if(Verified(file,record.Substring(0,64)))files.Add(file,record.Substring(0,64));
            else if(File.Exists(file))changed++;
        }
        if(!files.ContainsKey(exe))throw new IOException("The executable does not match a supported release. Nothing was removed.");
        string guide=Path.Combine(root,"UNINSTALL.txt");
        if(Verified(guide,Release.Guide))files.Add(guide,Release.Guide);
        bool login=false,loginUnknown=false;
        try {login=Login(exe,lite,false);}
        catch(Exception){loginUnknown=true;}
        var plan=new RemovalPlan {
            Name=app=="PulseLite.exe"?"Pulse Lite":"Pulse",Folder=root,
            Summary=files.Count+" verified app file"+(files.Count==1?"":"s")+
                (login?" and the matching login entry":"")+" will be removed."+
                (loginUnknown?" Disable Start at login first. Windows blocked the check.":"")+
                (changed>0?" Changed files kept: "+changed+".":""),
            ProfileHold=InspectProfile(lite,profile)
        };
        AssessShared(plan,lite,exe);
#if TEST_FIXTURE
        if(!File.Exists(Path.Combine(root,"disposable.fixture")))throw new Exception("Fixture only");
        if(args.Length>0 && args[0]=="--render") {
            using(var dialog=new RemovalDialog(plan)) {
                dialog.SelectAll(true);
                Prepare(dialog);
                using(var image=new System.Drawing.Bitmap(dialog.Width,dialog.Height)) {
                    dialog.DrawToBitmap(image,new System.Drawing.Rectangle(0,0,image.Width,image.Height));
                    image.Save(Path.Combine(root,"dialog.png"));
                }
            }
            return 0;
        }
        if(File.Exists(Path.Combine(root,"full.fixture"))) {
            plan.Profile=plan.ProfileHold==null;
            plan.Reader=plan.ReaderHold==null;
            plan.Driver=plan.DriverHold==null;
        }
#endif
        if(args.Length>0) {Console.WriteLine(plan.Review());return 0;}
#if !TEST_FIXTURE
        using(var dialog=new RemovalDialog(plan))
            if(dialog.ShowDialog()!=DialogResult.OK)return 0;
        string report="";
        int status=1;
        using(var progress=new Form{Text=title,StartPosition=FormStartPosition.CenterScreen,ControlBox=false,
            FormBorderStyle=FormBorderStyle.FixedDialog,ClientSize=new System.Drawing.Size(442,100)}) {
            progress.Controls.Add(new Label{Text=plan.Reader || plan.Driver?
                "Checking shared components. The temperature service can take a few seconds to go idle…":"Removing the selected files…",
                Dock=DockStyle.Fill,Padding=new Padding(14),TextAlign=System.Drawing.ContentAlignment.MiddleLeft});
            progress.Controls.Add(new ProgressBar{Dock=DockStyle.Bottom,Style=ProgressBarStyle.Marquee});
            progress.Shown+=async (s,e)=>{
                try {
                    status=await System.Threading.Tasks.Task.Run(()=>Apply(plan,lite,exe,files,profile,login,changed,out report));
                } catch(Exception ex){report=ex.Message;status=1;}
                progress.Close();
            };
            progress.ShowDialog();
        }
        MessageBox.Show(report,title,MessageBoxButtons.OK,status==0?MessageBoxIcon.Information:MessageBoxIcon.Warning);
        return status;
#else
        string report;
        int status=Apply(plan,lite,exe,files,profile,login,changed,out report);
        Console.WriteLine(report);
        return status;
#endif
    }
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [STAThread] static int Main(string[] args) {
        try {
            if(args.Length==0 || args[0]=="--render") {
                SetProcessDPIAware();
                Application.EnableVisualStyles();
            }
            return Run(args);
        } catch(Exception e) {
#if TEST_FIXTURE
            Console.WriteLine(e.Message);
#else
            if(args.Length>0)Console.WriteLine(e.Message);else MessageBox.Show(e.Message,title,MessageBoxButtons.OK,MessageBoxIcon.Information);
#endif
            return 1;
        }
    }
}
