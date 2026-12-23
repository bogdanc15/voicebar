// VoiceBar.exe: one small file that installs, connects, starts, repairs and removes VoiceBar.
//
// Quick install: three things are downloaded at the same time (the app with its own private
// Python, a small speech model, Claude Code), each checked, and VoiceBar starts as soon as they're
// there. The big speech model comes later, in the background, inside VoiceBar (packs.py).
//
// Built with the C# compiler that's part of Windows (installer\build.ps1), so it's C# 5 and WPF.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Shapes;
using System.Windows.Threading;
using Path = System.IO.Path;

[assembly: System.Reflection.AssemblyTitle("VoiceBar")]
[assembly: System.Reflection.AssemblyProduct("VoiceBar")]
[assembly: System.Reflection.AssemblyVersion("__VERSION__.0")]

static class Text
{
    static readonly Dictionary<string, string[]> T = new Dictionary<string, string[]> {
        // key                en, ro, es, fr
        {"tag",     new[]{"Your voice runs your PC.", "Vocea ta îți conduce PC-ul.", "Tu voz maneja tu PC.", "Votre voix pilote votre PC."}},
        {"install", new[]{"Install", "Instalează", "Instalar", "Installer"}},
        {"size",    new[]{"About {0} MB to start. The rest arrives while you use it.", "Cam {0} MB pentru început. Restul vine în timp ce îl folosești.", "Unos {0} MB para empezar. El resto llega mientras lo usas.", "Environ {0} Mo pour commencer. Le reste arrive pendant l'utilisation."}},
        {"app",     new[]{"VoiceBar", "VoiceBar", "VoiceBar", "VoiceBar"}},
        {"ears",    new[]{"Hearing", "Auz", "Oído", "Écoute"}},
        {"brain",   new[]{"Claude", "Claude", "Claude", "Claude"}},
        {"wait",    new[]{"Waiting", "În așteptare", "En espera", "En attente"}},
        {"done",    new[]{"Ready", "Gata", "Listo", "Prêt"}},
        {"packages",new[]{"Installing", "Se instalează", "Instalando", "Installation"}},
        {"signin",  new[]{"Connect Claude", "Conectează Claude", "Conectar Claude", "Connecter Claude"}},
        {"signin2", new[]{"Your browser opens. Approve VoiceBar there with your Claude account, then come back.", "Se deschide browserul. Aprobă acolo cu contul tău Claude, apoi revino.", "Se abre el navegador. Apruébalo con tu cuenta de Claude y vuelve.", "Votre navigateur s'ouvre. Approuvez avec votre compte Claude, puis revenez."}},
        {"signing", new[]{"Waiting for your approval in the browser", "Aștept aprobarea ta în browser", "Esperando tu aprobación en el navegador", "En attente de votre approbation"}},
        {"start",   new[]{"Start VoiceBar", "Pornește VoiceBar", "Iniciar VoiceBar", "Lancer VoiceBar"}},
        {"stop",    new[]{"Stop", "Oprește", "Detener", "Arrêter"}},
        {"running", new[]{"Listening for Ctrl + Space", "Ascultă la Ctrl + Space", "Escucha con Ctrl + Space", "À l'écoute : Ctrl + Espace"}},
        {"stopped", new[]{"VoiceBar is off", "VoiceBar este oprit", "VoiceBar está apagado", "VoiceBar est arrêté"}},
        {"repair",  new[]{"Repair", "Repară", "Reparar", "Réparer"}},
        {"folder",  new[]{"Open folder", "Deschide folderul", "Abrir carpeta", "Ouvrir le dossier"}},
        {"remove",  new[]{"Uninstall", "Dezinstalează", "Desinstalar", "Désinstaller"}},
        {"remove2", new[]{"Remove VoiceBar and everything in its folder, including your recordings and corrections?", "Ștergi VoiceBar și tot ce e în folderul lui, inclusiv înregistrările și corecturile tale?", "¿Quitar VoiceBar y todo lo de su carpeta, incluidas tus grabaciones y correcciones?", "Supprimer VoiceBar et tout son dossier, y compris vos enregistrements et corrections ?"}},
        {"failed",  new[]{"That didn't work", "Nu a mers", "No ha funcionado", "Ça n'a pas marché"}},
        {"retry",   new[]{"Try again", "Încearcă din nou", "Reintentar", "Réessayer"}},
        {"trouble", new[]{"Browser didn't open?", "Nu s-a deschis browserul?", "¿No se abrió el navegador?", "Le navigateur ne s'ouvre pas ?"}},
        {"note",    new[]{"Unofficial. Uses your own Claude plan.", "Neoficial. Folosește planul tău Claude.", "No oficial. Usa tu propio plan de Claude.", "Non officiel. Utilise votre abonnement Claude."}},
    };
    public static int Lang = Math.Max(0, Array.IndexOf(new[] { "en", "ro", "es", "fr" }, CultureInfo.CurrentUICulture.TwoLetterISOLanguageName));
    public static string Get(string key, params object[] a) { return string.Format(T[key][Lang], a); }
}

class Lane { public double Share; public string Note = ""; public bool Done; }

class Installer
{
    const string Repo = "__REPO__", UvVersion = "0.14.0";
    const string UvHash = "4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f";
    const string Small = "https://huggingface.co/Systran/faster-whisper-small/resolve/main/";
    const string SmallHash = "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671";
    const long SmallSize = 483546902;
    static readonly string[] Keep = { ".venv", "history", "config.json", "vocabulary.txt", "corrections.json",
        "learned.json", "voicebar.log", "mcp.json", ".git", "models", "python", "uv.exe", "VoiceBar.exe" };
    public readonly string Dir;
    public string LocalSource;                      // for tests: install this folder instead of the release
    public readonly Lane App = new Lane(), Ears = new Lane(), Brain = new Lane();
    readonly ManualResetEvent helper = new ManualResetEvent(false);
    readonly CancellationTokenSource stop = new CancellationTokenSource();

    public Installer(string dir) { Dir = dir; }
    public string In(params string[] p) { return Path.Combine(new[] { Dir }.Concat(p).ToArray()); }
    public bool Installed { get { return File.Exists(In("ready")) && File.Exists(In(".venv", "Scripts", "pythonw.exe")); } }

    public Task Run()
    {
        Directory.CreateDirectory(Dir);
        return Task.WhenAll(Task.Run(() => GetApp()), Task.Run(() => GetEars()), Task.Run(() => GetClaude()))
            .ContinueWith(t => { if (t.IsFaulted) throw t.Exception.Flatten().InnerExceptions[0]; File.WriteAllText(In("ready"), "ok"); });
    }
    public void Cancel() { stop.Cancel(); }

    // ---- lane 1: the app, with its own Python -------------------------------------------------
    void GetApp()
    {
        string tmp = In("setup-files");
        Directory.CreateDirectory(tmp);
        App.Note = Text.Get("packages");
        Task uv = Task.Run(() => { try {
            if (File.Exists(In("uv.exe"))) return;
            string z = Path.Combine(tmp, "uv.zip");
            Download("https://github.com/astral-sh/uv/releases/download/" + UvVersion + "/uv-x86_64-pc-windows-msvc.zip", z, 15809813, UvHash, have => App.Share = 0.12 * have / 15809813);
            using (var zip = ZipFile.OpenRead(z)) zip.Entries.First(e => e.Name == "uv.exe").ExtractToFile(In("uv.exe"), true);
        } finally { helper.Set(); } });
        string src = LocalSource;
        if (src == null)
        {
            string url;
            try { url = Regex.Match(Web().DownloadString("https://api.github.com/repos/" + Repo + "/releases/latest"), "\"zipball_url\"\\s*:\\s*\"([^\"]+)\"").Groups[1].Value; }
            catch (WebException) { url = ""; }
            if (url == "") url = "https://github.com/" + Repo + "/archive/refs/heads/main.zip";
            string z = Path.Combine(tmp, "app.zip"), un = Path.Combine(tmp, "app");
            if (File.Exists(z)) File.Delete(z);
            if (Directory.Exists(un)) Directory.Delete(un, true);
            Download(url, z, 0, null, null);
            ZipFile.ExtractToDirectory(z, un);
            src = Directory.GetDirectories(un)[0];
        }
        Copy(src, Dir, true);
        uv.Wait();
        App.Share = 0.12;
        string cache = Path.Combine(tmp, "cache");
        var env = new Dictionary<string, string> { { "UV_PYTHON_INSTALL_DIR", In("python") }, { "UV_CACHE_DIR", cache }, { "UV_LINK_MODE", "hardlink" }, { "UV_NO_PROGRESS", "1" } };
        if (!File.Exists(In(".venv", "Scripts", "python.exe")))
            using (Follow(In("python"), 66e6, 0.12, 0.35)) Must(Exec(In("uv.exe"), "venv --python 3.14 --managed-python \"" + In(".venv") + "\"", env));
        App.Share = 0.35;
        using (Follow(cache, 300e6, 0.35, 0.97))
            Must(Exec(In("uv.exe"), "pip install --python \"" + In(".venv", "Scripts", "python.exe") + "\" -r \"" + In("requirements.txt") + "\"", env));
        try { Directory.Delete(tmp, true); } catch { }
        string me = Process.GetCurrentProcess().MainModule.FileName;
        if (!string.Equals(me, In("VoiceBar.exe"), StringComparison.OrdinalIgnoreCase))
            try { File.Copy(me, In("VoiceBar.exe"), true); } catch (IOException) { }      // the installed one is open: keep it
        Finish(App);
    }

    // uv gives no total, so the bar follows how much has arrived on disk.
    Timer Follow(string dir, double size, double from, double to)
    {
        return new Timer(_ => { try { App.Share = Math.Max(App.Share, Math.Min(to, from + (to - from) * Size(dir) / size)); } catch { } }, null, 500, 700);
    }

    // ---- lane 2: a small speech model to start with -------------------------------------------
    void GetEars()
    {
        string d = In("models", "small");
        Directory.CreateDirectory(d);
        if (!File.Exists(Path.Combine(d, "ready")))
        {
            helper.WaitOne(20000);       // the small helper first, or this big file takes all its bandwidth
            foreach (string f in new[] { "config.json", "tokenizer.json", "vocabulary.txt" }) Download(Small + f, Path.Combine(d, f), 0, null, null);
            Download(Small + "model.bin", Path.Combine(d, "model.bin"), SmallSize, SmallHash, have => {
                Ears.Share = 0.99 * have / SmallSize; Ears.Note = have / 1000000 + " / " + SmallSize / 1000000 + " MB"; });
            File.WriteAllText(Path.Combine(d, "ready"), "ok");
        }
        Finish(Ears);
    }

    // ---- lane 3: Claude Code, from its own official installer --------------------------------------
    public static string ClaudePath()
    {
        string p = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".local", "bin", "claude.exe");
        if (File.Exists(p)) return p;
        foreach (string d in (Environment.GetEnvironmentVariable("PATH") ?? "").Split(';'))
            try { string q = Path.Combine(d.Trim(), "claude.exe"); if (d.Trim() != "" && File.Exists(q)) return q; } catch (ArgumentException) { }
        return null;
    }
    void GetClaude()
    {
        if (ClaudePath() == null)
        {
            Brain.Note = Text.Get("packages");
            using (var t = new Timer(_ => { Brain.Share += (0.95 - Brain.Share) * 0.02; }, null, 500, 500))
                Exec("powershell.exe", "-NoProfile -ExecutionPolicy Bypass -Command \"irm https://claude.ai/install.ps1 | iex\"", null);
            if (ClaudePath() == null) throw new Exception("Claude Code (claude.ai/install.ps1)");
        }
        Finish(Brain);
    }
    public static bool SignedIn()
    {
        string c = ClaudePath(), text;
        if (c == null) return false;
        try { text = Exec(c, "auth status", null).Item2; } catch { return false; }
        return Regex.IsMatch(text, "\"loggedIn\"\\s*:\\s*true");
    }
    // Claude's own sign-in opens the browser; nothing about the account passes through here.
    public static Process SignIn(bool visible)
    {
        return Process.Start(new ProcessStartInfo(ClaudePath(), "auth login") { UseShellExecute = false, CreateNoWindow = !visible });
    }

    // ---- running, repairing, removing ------------------------------------------------------------
    public Process[] Running()
    {
        string py = In("").TrimEnd('\\') + "\\";
        return Process.GetProcessesByName("pythonw").Where(p => {
            try { return p.MainModule.FileName.StartsWith(py, StringComparison.OrdinalIgnoreCase); } catch { return false; } }).ToArray();
    }
    public void Start()
    {
        Process.Start(new ProcessStartInfo(In(".venv", "Scripts", "pythonw.exe"), "\"" + In("voicebar.py") + "\"") { UseShellExecute = false, WorkingDirectory = Dir });
    }
    public void Stop()
    {
        foreach (var p in Running()) try { Exec("taskkill.exe", "/T /F /PID " + p.Id, null); } catch { }
    }
    public void Shortcuts(bool remove)
    {
        Exec("powershell.exe", "-NoProfile -ExecutionPolicy Bypass -File \"" + In("shortcuts.ps1") + "\"" + (remove ? " -Remove" : ""), null);
    }
    public void Remove()
    {
        Stop();
        Shortcuts(true);
        RemoveFiles();
    }
    public void RemoveFiles()
    {
        // Only a folder that VoiceBar made: never one that holds something else.
        if (!File.Exists(In("ready")) || !File.Exists(In("voicebar.py")) || Directory.Exists(In(".git"))) return;
        Process.Start(new ProcessStartInfo("cmd.exe", "/c ping -n 4 127.0.0.1 >nul & rmdir /s /q \"" + Dir + "\"") { UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Path.GetTempPath() });
    }

    // ---- helpers ---------------------------------------------------------------------------------
    static void Finish(Lane l) { l.Share = 1; l.Note = Text.Get("done"); l.Done = true; }
    static WebClient Web() { var w = new WebClient(); w.Headers.Add("User-Agent", "VoiceBar-setup"); return w; }
    static double Size(string dir) { return new DirectoryInfo(dir).EnumerateFiles("*", SearchOption.AllDirectories).Sum(f => { try { return (double)f.Length; } catch (IOException) { return 0; } }); }

    void Download(string url, string dest, long size, string sha, Action<long> progress)
    {
        if (File.Exists(dest)) return;
        string part = dest + ".part";
        for (int attempt = 0; ; attempt++)
        {
            long have = File.Exists(part) ? new FileInfo(part).Length : 0;
            if (size > 0 && have >= size) break;
            try
            {
                var req = (HttpWebRequest)WebRequest.Create(url);
                req.UserAgent = "VoiceBar-setup"; req.Timeout = 30000; req.ReadWriteTimeout = 30000;
                if (have > 0 && size > 0) req.AddRange(have); else have = 0;
                using (var res = (HttpWebResponse)req.GetResponse())
                {
                    if (res.StatusCode != HttpStatusCode.PartialContent) have = 0;
                    using (var from = res.GetResponseStream())
                    using (var to = new FileStream(part, have > 0 ? FileMode.Append : FileMode.Create))
                    {
                        var buf = new byte[1 << 17]; int n;
                        while ((n = from.Read(buf, 0, buf.Length)) > 0)
                        {
                            stop.Token.ThrowIfCancellationRequested();
                            to.Write(buf, 0, n); have += n;
                            if (progress != null) progress(have);
                        }
                    }
                }
                if (size == 0 || have >= size) break;
            }
            catch (Exception e) { if (e is OperationCanceledException || attempt >= 5) throw; Thread.Sleep(1500 * (attempt + 1)); }
        }
        if (sha != null)
        {
            string got;
            using (var f = File.OpenRead(part)) using (var h = SHA256.Create()) got = BitConverter.ToString(h.ComputeHash(f)).Replace("-", "").ToLowerInvariant();
            if (got != sha) { File.Delete(part); throw new Exception(Path.GetFileName(dest) + ": damaged download"); }
        }
        File.Move(part, dest);
    }

    static void Copy(string from, string to, bool top)
    {
        foreach (string f in Directory.GetFiles(from))
        {
            string name = Path.GetFileName(f), dest = Path.Combine(to, name);
            if (top && Keep.Contains(name) && File.Exists(dest)) continue;           // keep yours
            File.Copy(f, dest, true);
        }
        foreach (string d in Directory.GetDirectories(from))
        {
            string name = Path.GetFileName(d);
            if ((top && Keep.Contains(name)) || name == "__pycache__") continue;
            Directory.CreateDirectory(Path.Combine(to, name));
            Copy(d, Path.Combine(to, name), false);
        }
    }

    static void Must(Tuple<int, string> r)
    {
        if (r.Item1 != 0) throw new Exception(r.Item2.Trim().Split('\n').LastOrDefault(l => l.Trim() != "") ?? "error " + r.Item1);
    }
    public static Tuple<int, string> Exec(string exe, string args, Dictionary<string, string> env)
    {
        var i = new ProcessStartInfo(exe, args) { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true };
        if (env != null) foreach (var e in env) i.EnvironmentVariables[e.Key] = e.Value;
        var text = new StringBuilder();
        using (var p = new Process { StartInfo = i })
        {
            DataReceivedEventHandler add = (s, e) => { if (e.Data != null) lock (text) text.AppendLine(e.Data); };
            p.OutputDataReceived += add; p.ErrorDataReceived += add;
            p.Start(); p.BeginOutputReadLine(); p.BeginErrorReadLine(); p.WaitForExit();
            lock (text) return Tuple.Create(p.ExitCode, text.ToString());
        }
    }
}

// ---- the window ---------------------------------------------------------------------------------
class Launcher : Window
{
    const string Look = @"
<Grid xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml'
      TextElement.FontFamily='Segoe UI Variable Text, Segoe UI' TextOptions.TextFormattingMode='Ideal' UseLayoutRounding='True'>
  <Grid.Resources>
    <Style x:Key='Main' TargetType='Button'>
      <Setter Property='Foreground' Value='#FFFFFF'/><Setter Property='FontSize' Value='16'/><Setter Property='FontWeight' Value='SemiBold'/>
      <Setter Property='Cursor' Value='Hand'/><Setter Property='Background' Value='#2F6FE4'/>
      <Setter Property='Template'><Setter.Value><ControlTemplate TargetType='Button'>
        <Border x:Name='b' CornerRadius='25' Height='50' Background='{TemplateBinding Background}' BorderThickness='2' BorderBrush='Transparent'>
          <ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center'/></Border>
        <ControlTemplate.Triggers>
          <Trigger Property='IsMouseOver' Value='True'><Setter TargetName='b' Property='Background' Value='#4684F5'/></Trigger>
          <Trigger Property='IsKeyboardFocused' Value='True'><Setter TargetName='b' Property='BorderBrush' Value='#BFD6FF'/></Trigger>
          <Trigger Property='IsPressed' Value='True'><Setter TargetName='b' Property='Background' Value='#245AC0'/></Trigger>
          <Trigger Property='IsEnabled' Value='False'><Setter TargetName='b' Property='Background' Value='#2A313E'/><Setter Property='Foreground' Value='#98A0AD'/></Trigger>
        </ControlTemplate.Triggers></ControlTemplate></Setter.Value></Setter>
    </Style>
    <Style x:Key='Quiet' TargetType='Button'>
      <Setter Property='Foreground' Value='#98A0AD'/><Setter Property='FontSize' Value='13'/><Setter Property='Cursor' Value='Hand'/>
      <Setter Property='Template'><Setter.Value><ControlTemplate TargetType='Button'>
        <Border x:Name='b' Background='Transparent' CornerRadius='6' Padding='8,5'><ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center'/></Border>
        <ControlTemplate.Triggers>
          <Trigger Property='IsMouseOver' Value='True'><Setter Property='Foreground' Value='#EEF1F6'/><Setter TargetName='b' Property='Background' Value='#262D39'/></Trigger>
          <Trigger Property='IsKeyboardFocused' Value='True'><Setter Property='Foreground' Value='#EEF1F6'/><Setter TargetName='b' Property='Background' Value='#262D39'/></Trigger>
        </ControlTemplate.Triggers></ControlTemplate></Setter.Value></Setter>
    </Style>
  </Grid.Resources>
  <Border CornerRadius='24' Background='#171B22' BorderBrush='#2C3340' BorderThickness='1' Margin='24'>
    <Border.Effect><DropShadowEffect BlurRadius='32' ShadowDepth='8' Direction='270' Opacity='0.5' Color='#000000'/></Border.Effect>
  </Border>
  <Grid Margin='24' x:Name='Body'>
    <Grid.RowDefinitions><RowDefinition Height='52'/><RowDefinition Height='190'/><RowDefinition Height='*'/><RowDefinition Height='Auto'/><RowDefinition Height='48'/></Grid.RowDefinitions>
    <Border x:Name='Bar' Background='Transparent'><DockPanel Margin='22,0,10,0' LastChildFill='False'>
      <TextBlock Text='VoiceBar' Foreground='#C9D0DB' FontSize='14' FontWeight='SemiBold' VerticalAlignment='Center'/>
      <Button x:Name='Close' Style='{StaticResource Quiet}' DockPanel.Dock='Right' FontFamily='Segoe Fluent Icons, Segoe MDL2 Assets' FontSize='10' Width='34' Height='30' VerticalAlignment='Center' Content='&#xE8BB;' AutomationProperties.Name='Close'/>
      <Button x:Name='Min' Style='{StaticResource Quiet}' DockPanel.Dock='Right' FontFamily='Segoe Fluent Icons, Segoe MDL2 Assets' FontSize='10' Width='34' Height='30' VerticalAlignment='Center' Content='&#xE921;' AutomationProperties.Name='Minimize'/>
    </DockPanel></Border>
    <Canvas x:Name='Wave' Grid.Row='1' ClipToBounds='True'/>
    <StackPanel Grid.Row='2' Margin='32,14,32,0'>
      <TextBlock x:Name='Title' Foreground='#EEF1F6' FontSize='27' FontFamily='Segoe UI Variable Display, Segoe UI' FontWeight='SemiBold' TextWrapping='Wrap' LineHeight='33'/>
      <TextBlock x:Name='Sub' Foreground='#98A0AD' FontSize='14' TextWrapping='Wrap' Margin='0,10,0,0' LineHeight='21'/>
      <Grid x:Name='Lanes' Margin='0,20,0,0'>
        <Grid.ColumnDefinitions><ColumnDefinition/><ColumnDefinition Width='Auto'/></Grid.ColumnDefinitions>
        <Grid.RowDefinitions><RowDefinition Height='32'/><RowDefinition Height='32'/><RowDefinition Height='32'/></Grid.RowDefinitions>
      </Grid>
    </StackPanel>
    <Button x:Name='Go' Grid.Row='3' Style='{StaticResource Main}' Margin='32,0,32,6'/>
    <StackPanel x:Name='Foot' Grid.Row='4' Orientation='Horizontal' HorizontalAlignment='Center' VerticalAlignment='Center' Margin='0,0,0,8'/>
  </Grid>
</Grid>";
    const int Bars = 46;
    readonly Installer inst;
    readonly Rectangle[] bar = new Rectangle[Bars];
    readonly TextBlock[] name = new TextBlock[3], note = new TextBlock[3];
    readonly DispatcherTimer tick = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(33) };
    readonly bool still = !SystemParameters.ClientAreaAnimation;            // Windows' "no animations" setting
    readonly FrameworkElement root;
    string state = "";
    double shown, time;
    Process signIn;

    T Find<T>(string n) where T : class { return root.FindName(n) as T; }
    static Brush Hex(string h) { var b = (Brush)new BrushConverter().ConvertFromString(h); b.Freeze(); return b; }
    static readonly Brush Off = Hex("#2B3240"), On = Hex("#4A8BFA"), Text1 = Hex("#EEF1F6"), Dim = Hex("#98A0AD"), Bad = Hex("#F28B82"), Good = Hex("#7FD1A4");

    public Launcher(Installer i)
    {
        inst = i;
        Title = "VoiceBar"; Width = 468; Height = 628; WindowStyle = WindowStyle.None; ResizeMode = ResizeMode.CanMinimize;
        AllowsTransparency = true; Background = Brushes.Transparent; WindowStartupLocation = WindowStartupLocation.CenterScreen;
        root = (FrameworkElement)XamlReader.Parse(Look);
        Content = root;
        Find<Border>("Bar").MouseLeftButtonDown += (s, e) => DragMove();
        Find<Button>("Close").Click += (s, e) => Close();
        Find<Button>("Min").Click += (s, e) => WindowState = WindowState.Minimized;
        Find<Button>("Go").Click += (s, e) => Press();
        PreviewKeyDown += (s, e) => { if (e.Key == Key.Escape && state != "installing") Close(); };
        Closing += (s, e) => { inst.Cancel(); try { if (signIn != null && !signIn.HasExited) signIn.Kill(); } catch { } };
        var wave = Find<Canvas>("Wave");
        for (int k = 0; k < Bars; k++)
        {
            bar[k] = new Rectangle { Width = 4, RadiusX = 2, RadiusY = 2, Fill = Off };
            Canvas.SetLeft(bar[k], 32 + k * (356.0 - 4) / (Bars - 1));
            wave.Children.Add(bar[k]);
        }
        var lanes = Find<Grid>("Lanes");
        for (int k = 0; k < 3; k++)
        {
            name[k] = new TextBlock { Text = Text.Get(new[] { "app", "ears", "brain" }[k]), Foreground = Text1, FontSize = 14, VerticalAlignment = VerticalAlignment.Center };
            note[k] = new TextBlock { Foreground = Dim, FontSize = 13, VerticalAlignment = VerticalAlignment.Center, HorizontalAlignment = HorizontalAlignment.Right };
            Grid.SetRow(name[k], k); Grid.SetRow(note[k], k); Grid.SetColumn(note[k], 1);
            lanes.Children.Add(name[k]); lanes.Children.Add(note[k]);
        }
        tick.Tick += (s, e) => { time += 0.033; Draw(); };
        tick.Start();
    }

    double Share { get { return (inst.App.Share * 1.0 + inst.Ears.Share * 1.4 + inst.Brain.Share * 0.6) / 3.0; } }

    // The wave is the progress bar: it lights up from the left as things arrive.
    void Draw()
    {
        double goal = state == "installing" || state == "error" ? Share : state == "fresh" ? 0 : state == "stopped" ? 0 : 1;
        shown += (goal - shown) * (still ? 1 : 0.08);
        double move = still ? 0 : state == "running" ? 1 : state == "installing" || state == "signing" ? 0.6 : 0.25;
        for (int k = 0; k < Bars; k++)
        {
            double x = (double)k / (Bars - 1), hump = Math.Pow(Math.Sin(Math.PI * (0.06 + 0.88 * x)), 1.3);
            double voice = 0.42 + 0.33 * Math.Sin(k * 0.9) * Math.Sin(k * 0.37 + 1) + 0.25 * Math.Sin(k * 2.3);
            double h = 8 + 118 * hump * Math.Max(0.08, voice + move * 0.22 * Math.Sin(time * 3.1 + k * 0.55) + move * 0.12 * Math.Sin(time * 5.3 - k * 0.8));
            bar[k].Height = h; Canvas.SetTop(bar[k], 95 - h / 2);
            bar[k].Fill = x <= shown + 0.001 && shown > 0.004 ? (state == "error" ? Bad : On) : Off;
        }
        if (state == "installing")
        {
            var l = new[] { inst.App, inst.Ears, inst.Brain };
            for (int k = 0; k < 3; k++) { note[k].Text = l[k].Note == "" ? Text.Get("wait") : l[k].Note; note[k].Foreground = l[k].Done ? Good : Dim; }
        }
    }

    void Show(string s, string title, string sub, string go, params string[] foot)
    {
        state = s;
        Find<TextBlock>("Title").Text = title; Find<TextBlock>("Sub").Text = sub;
        Find<TextBlock>("Sub").Visibility = sub == "" ? Visibility.Collapsed : Visibility.Visible;
        Find<Grid>("Lanes").Visibility = s == "installing" ? Visibility.Visible : Visibility.Collapsed;
        var b = Find<Button>("Go");
        b.Visibility = go == "" ? Visibility.Collapsed : Visibility.Visible; b.Content = go; b.IsEnabled = true;
        var f = Find<StackPanel>("Foot"); f.Children.Clear();
        foreach (string key in foot)
        {
            if (key == "note") { f.Children.Add(new TextBlock { Text = Text.Get(key), Foreground = Dim, FontSize = 12 }); continue; }
            var q = new Button { Content = Text.Get(key), Style = (Style)root.FindResource("Quiet") };
            string k = key; q.Click += (o, e) => Link(k);
            f.Children.Add(q);
        }
        Draw();
    }

    public void State(string s, string detail)
    {
        if (s == "fresh") Show(s, Text.Get("tag"), Text.Get("size", Installer.ClaudePath() == null ? 870 : 640), Text.Get("install"), "note");
        if (s == "installing") Show(s, Text.Get("tag"), "", "", "note");
        if (s == "signin") Show(s, Text.Get("signin"), Text.Get("signin2"), Text.Get("signin"), "note");
        if (s == "signing") Show(s, Text.Get("signin"), Text.Get("signing"), "", "trouble");
        if (s == "running") Show(s, Text.Get("running"), "", Text.Get("stop"), "folder", "repair", "remove");
        if (s == "stopped") Show(s, Text.Get("stopped"), "", Text.Get("start"), "folder", "repair", "remove");
        if (s == "error") Show(s, Text.Get("failed"), detail, Text.Get("retry"), "note");
    }

    public async void Begin()
    {
        if (!inst.Installed) { State("fresh", ""); return; }
        State("stopped", "");
        if (inst.Running().Length > 0) { State("running", ""); return; }
        Find<Button>("Go").IsEnabled = false;             // while it checks the sign-in
        if (await Task.Run(() => Installer.SignedIn())) StartApp(); else State("signin", "");
    }
    void StartApp() { inst.Start(); State("running", ""); }

    async void Install()
    {
        State("installing", "");
        try { await inst.Run(); }
        catch (Exception e) { State("error", e.Message.Length > 160 ? e.Message.Substring(0, 160) : e.Message); return; }
        await Task.Run(() => inst.Shortcuts(false));
        if (await Task.Run(() => Installer.SignedIn())) StartApp(); else State("signin", "");
    }

    async void SignIn(bool visible)
    {
        State("signing", "");
        var mine = signIn = Installer.SignIn(visible);
        await Task.Run(() => mine.WaitForExit());
        if (mine != signIn) return;                       // replaced by the visible one
        if (await Task.Run(() => Installer.SignedIn())) StartApp(); else State("signin", "");
    }

    async void Press()
    {
        if (state == "fresh" || state == "error") Install();
        else if (state == "signin") SignIn(false);
        else if (state == "stopped") StartApp();
        else if (state == "running") { State("stopped", ""); await Task.Run(() => inst.Stop()); }
    }

    async void Link(string key)
    {
        if (key == "folder") Process.Start("explorer.exe", "\"" + inst.Dir + "\"");
        if (key == "trouble") { var old = signIn; signIn = null; try { if (!old.HasExited) old.Kill(); } catch { } SignIn(true); }
        if (key == "repair") { await Task.Run(() => inst.Stop()); File.Delete(inst.In("ready")); Install(); }
        if (key == "remove" && MessageBox.Show(this, Text.Get("remove2"), "VoiceBar", MessageBoxButton.YesNo, MessageBoxImage.Warning, MessageBoxResult.No) == MessageBoxResult.Yes)
        { await Task.Run(() => inst.Remove()); Close(); }
    }

    // Draw a state to a picture without opening a window (used to check the design).
    public void Picture(string s, string file)
    {
        tick.Stop();
        inst.App.Share = 0.6; inst.App.Note = Text.Get("packages"); inst.Ears.Share = 0.55; inst.Ears.Note = "266 / 483 MB";
        inst.Brain.Share = 1; inst.Brain.Done = true; inst.Brain.Note = Text.Get("done");
        State(s, "Python 3.14"); time = 1.3;
        for (int k = 0; k < 200; k++) Draw();
        root.Measure(new Size(Width, Height)); root.Arrange(new Rect(0, 0, Width, Height)); root.UpdateLayout();
        var bmp = new RenderTargetBitmap((int)Width * 2, (int)Height * 2, 192, 192, PixelFormats.Pbgra32);
        bmp.Render(root);
        var png = new PngBitmapEncoder(); png.Frames.Add(BitmapFrame.Create(bmp));
        using (var f = File.Create(file)) png.Save(f);
    }
}

static class Program
{
    [STAThread]
    static int Main(string[] a)
    {
        ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072;     // TLS 1.2
        ServicePointManager.DefaultConnectionLimit = 16;
        Func<string, string> opt = n => { int k = Array.IndexOf(a, n); return k >= 0 && k + 1 < a.Length ? a[k + 1] : null; };
        if (opt("--lang") != null) Text.Lang = int.Parse(opt("--lang"));
        string here = Path.GetDirectoryName(Process.GetCurrentProcess().MainModule.FileName);
        string dir = opt("--dir") ?? (File.Exists(Path.Combine(here, "voicebar.py")) ? here :
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "VoiceBar"));
        var inst = new Installer(dir) { LocalSource = opt("--source") };
        if (opt("--files-only") != null)          // test: only the files; no shortcuts, sign-in or start
        {
            var w = Stopwatch.StartNew(); string log = opt("--files-only");
            using (var t = new Timer(_ => File.AppendAllText(log, string.Format(CultureInfo.InvariantCulture, "{0:0}s app {1:0.00} ears {2:0.00} claude {3:0.00}\r\n", w.Elapsed.TotalSeconds, inst.App.Share, inst.Ears.Share, inst.Brain.Share)), null, 0, 3000))
                try { inst.Run().Wait(); File.AppendAllText(log, "OK in " + (int)w.Elapsed.TotalSeconds + " s\r\n"); return 0; }
                catch (Exception e) { File.AppendAllText(log, "FAILED " + e + "\r\n"); return 1; }
        }
        if (a.Contains("--files-remove")) { inst.RemoveFiles(); return 0; }      // test
        var app = new Application { ShutdownMode = ShutdownMode.OnMainWindowClose };
        var win = new Launcher(inst);
        if (opt("--picture") != null) { foreach (string s in opt("--states").Split(',')) win.Picture(s, Path.Combine(opt("--picture"), s + "_" + Text.Lang + ".png")); return 0; }
        win.Loaded += (s, e) => win.Begin();
        app.Run(win);
        return 0;
    }
}
