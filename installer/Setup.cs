// VoiceBar setup.exe: downloads the latest VoiceBar release from GitHub, unpacks it
// into a folder (keeping your settings if it's already installed), then runs
// setup.ps1, which installs Python/Claude Code, signs you in to Claude and adds the
// desktop shortcut. Build: installer\build.ps1
using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Text.RegularExpressions;

[assembly: System.Reflection.AssemblyTitle("VoiceBar Setup")]
[assembly: System.Reflection.AssemblyProduct("VoiceBar")]
[assembly: System.Reflection.AssemblyVersion("1.1.1.0")]

static class Setup
{
    const string Repo = "__REPO__";
    // Your own files: never replaced when reinstalling or updating.
    static readonly string[] Keep = { ".venv", "history", "config.json", "vocabulary.txt",
        "corrections.json", "learned.json", "voicebar.log", "mcp.json", ".git" };

    static int Main(string[] args)
    {
        Console.Title = "VoiceBar Setup";
        Console.ForegroundColor = ConsoleColor.Cyan;
        Console.WriteLine("VoiceBar: voice control for your PC, powered by your Claude subscription");
        Console.WriteLine("(unofficial; not made by Anthropic)\n");
        Console.ResetColor();
        try
        {
            ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072; // TLS 1.2
            string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                      "Programs", "VoiceBar");
            if (args.Length > 0) dir = args[0];
            else
            {
                Console.WriteLine("Install folder: " + dir);
                Console.Write("Press Enter to use it, or type another folder: ");
                string answer = (Console.ReadLine() ?? "").Trim().Trim('"');
                if (answer.Length > 0) dir = Path.GetFullPath(answer);
            }
            Directory.CreateDirectory(dir);

            Console.WriteLine("\nFinding the latest version...");
            string url, version;
            using (var web = Client())
            {
                try
                {
                    string json = web.DownloadString("https://api.github.com/repos/" + Repo + "/releases/latest");
                    url = Regex.Match(json, "\"zipball_url\"\\s*:\\s*\"([^\"]+)\"").Groups[1].Value;
                    version = Regex.Match(json, "\"tag_name\"\\s*:\\s*\"([^\"]+)\"").Groups[1].Value;
                }
                catch (WebException)
                {
                    url = "https://github.com/" + Repo + "/archive/refs/heads/main.zip";
                    version = "latest code";
                }
            }
            Console.WriteLine("Downloading VoiceBar " + version + "...");
            string tmp = Path.Combine(Path.GetTempPath(), "VoiceBar-setup-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(tmp);
            string zip = Path.Combine(tmp, "voicebar.zip");
            using (var web = Client()) web.DownloadFile(url, zip);
            string unpacked = Path.Combine(tmp, "src");
            ZipFile.ExtractToDirectory(zip, unpacked);
            string src = Directory.GetDirectories(unpacked)[0]; // GitHub wraps it in one folder

            Console.WriteLine("Installing to " + dir + "...");
            CopyApp(src, dir, src);
            try { Directory.Delete(tmp, true); } catch { }

            Console.WriteLine("\nSetting up (Python, Claude Code, your Claude sign-in, speech model)...");
            var p = Process.Start(new ProcessStartInfo("powershell.exe",
                "-NoProfile -ExecutionPolicy Bypass -File \"" + Path.Combine(dir, "setup.ps1") + "\"")
            { UseShellExecute = false, WorkingDirectory = dir });
            p.WaitForExit();
            Pause();
            return p.ExitCode;
        }
        catch (Exception e)
        {
            Console.ForegroundColor = ConsoleColor.Red;
            Console.WriteLine("\nSetup failed: " + e.Message);
            Console.ResetColor();
            Console.WriteLine("Check your internet connection and run setup.exe again.");
            Pause();
            return 1;
        }
    }

    static WebClient Client()
    {
        var w = new WebClient();
        w.Headers.Add("User-Agent", "VoiceBar-setup");
        return w;
    }

    static void CopyApp(string from, string to, string root)
    {
        foreach (string f in Directory.GetFiles(from))
        {
            string name = Path.GetFileName(f);
            string dest = Path.Combine(to, name);
            bool top = string.Equals(from, root, StringComparison.OrdinalIgnoreCase);
            if (top && Array.IndexOf(Keep, name) >= 0 && File.Exists(dest)) continue; // keep yours
            File.Copy(f, dest, true);
        }
        foreach (string d in Directory.GetDirectories(from))
        {
            string name = Path.GetFileName(d);
            if (string.Equals(from, root, StringComparison.OrdinalIgnoreCase) && Array.IndexOf(Keep, name) >= 0) continue;
            string dest = Path.Combine(to, name);
            Directory.CreateDirectory(dest);
            CopyApp(d, dest, root);
        }
    }

    static void Pause()
    {
        Console.WriteLine("\nPress any key to close this window.");
        try { Console.ReadKey(true); } catch { }
    }
}
