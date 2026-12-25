// Siqqis Pet launcher — minimal WinExe.
//
// Why this exists: the wscript/.vbs route produced unstable exit codes and
// scared the user with dialog boxes. This is a plain WinExe (no console window)
// that launches the repo's electron with CreateProcess DETACHED_PROCESS, so the
// pet never hangs off a console and dies with it.
//
// Behaviour:
//   1. Find repo root (walk up from the exe looking for package.json + apps/pet/main.js).
//   2. If this repo's electron is already running -> exit silently (idempotent).
//   3. CreateProcess electron.exe "." with DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP.
//   4. Poll up to 20s until electron processes appear -> exit 0.
//   5. On any failure: append detail to logs/launcher.log and show one plain-language
//      MessageBox (no error codes). PET_LAUNCHER_TEST=1 suppresses the box (for tests).
//
// Build: tools\launcher\build.cmd  (csc.exe from .NET Framework 4.x, no SDK needed)

using System;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

class PetLauncher
{
    const int DETACHED_PROCESS = 0x00000008;
    const int CREATE_NEW_PROCESS_GROUP = 0x00000200;
    const int CREATE_UNICODE_ENVIRONMENT = 0x00000400;

    static readonly Encoding Utf8Bom = new UTF8Encoding(true);
    static string root;
    static string electron;
    static string logPath;

    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    struct STARTUPINFO
    {
        public int cb;
        public string lpReserved;
        public string lpDesktop;
        public string lpTitle;
        public int dwX, dwY, dwXSize, dwYSize, dwXCountChars, dwYCountChars, dwFillAttribute, dwFlags;
        public short wShowWindow, cbReserved2;
        public IntPtr lpReserved2, hStdInput, hStdOutput, hStdError;
    }

    [StructLayout(LayoutKind.Sequential)]
    struct PROCESS_INFORMATION
    {
        public IntPtr hProcess;
        public IntPtr hThread;
        public int dwProcessId;
        public int dwThreadId;
    }

    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
    static extern bool CreateProcess(
        string lpApplicationName, string lpCommandLine,
        IntPtr lpProcessAttributes, IntPtr lpThreadAttributes,
        bool bInheritHandles, int dwCreationFlags,
        IntPtr lpEnvironment, string lpCurrentDirectory,
        ref STARTUPINFO lpStartupInfo, out PROCESS_INFORMATION lpProcessInformation);

    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool CloseHandle(IntPtr hObject);

    [STAThread]
    static int Main(string[] args)
    {
        bool quiet = Environment.GetEnvironmentVariable("PET_LAUNCHER_TEST") == "1";
        string failMsg = null;
        int code;

        // Serialize double-clicks: two launchers racing would spawn two pets.
        // Scope note: the mutex guards only the start race. It is released before any
        // failure popup — a modal box holding the mutex would silently block every
        // later double-click until dismissed.
        bool createdNew;
        using (var mutex = new Mutex(true, @"Local\SiqqisPetLauncher", out createdNew))
        {
            if (!createdNew)
            {
                string earlyRoot = FindRoot();
                if (earlyRoot != null)
                {
                    logPath = Path.Combine(earlyRoot, "logs", "launcher.log");
                    Log("another launcher instance is starting; exit 0");
                }
                return 0;
            }

            try
            {
                code = Run(out failMsg);
            }
            finally
            {
                try { mutex.ReleaseMutex(); } catch { }
            }
        }

        if (failMsg != null && !quiet)
        {
            try { MessageBox.Show(failMsg, "桌宠启动器", MessageBoxButtons.OK, MessageBoxIcon.Warning); }
            catch { }
        }
        return code;
    }

    static int Run(out string failMsg)
    {
        failMsg = null;

        root = FindRoot();
        if (root == null)
        {
            failMsg = "找不到桌宠仓库。\n\n请把 硅炁桌宠.exe 放回桌宠文件夹再双击。";
            Log("FAIL: " + failMsg.Replace("\n", " "));
            return 1;
        }

        electron = Path.Combine(root, "node_modules", "electron", "dist", "electron.exe");
        logPath = Path.Combine(root, "logs", "launcher.log");
        Log("start | root=" + root);

        if (!File.Exists(electron))
        {
            Log("missing electron.exe at " + electron);
            failMsg = "桌宠的依赖还没装好。\n\n请先在桌宠文件夹里运行 npm install，装好后再双击。";
            Log("FAIL: " + failMsg.Replace("\n", " "));
            return 1;
        }

        int already = PetProcessCount();
        if (already > 0)
        {
            Log("already running (" + already + " processes); nothing to do");
            return 0;
        }

        // start_pet.cmd clears this; inherited, electron degrades to plain node and main.js dies.
        Environment.SetEnvironmentVariable("ELECTRON_RUN_AS_NODE", null);
        Environment.SetEnvironmentVariable("SIQQIS_PET_PORT", null);
        LoadEnvFile(root);

        var sw = Stopwatch.StartNew();
        if (!Launch())
        {
            failMsg = "桌宠没能启动。\n\n详细原因已写进 logs\\launcher.log。";
            Log("FAIL: " + failMsg.Replace("\n", " "));
            return 1;
        }

        int count = 0;
        while (sw.ElapsedMilliseconds < 20000)
        {
            Thread.Sleep(200);
            count = PetProcessCount();
            if (count > 0) break;
        }

        if (count == 0)
        {
            Log("timeout: no electron process appeared within 20s");
            failMsg = "桌宠没能启动。\n\n详细原因已写进 logs\\launcher.log。";
            Log("FAIL: " + failMsg.Replace("\n", " "));
            return 1;
        }

        Log("ok | " + count + " processes | " + sw.ElapsedMilliseconds + "ms");
        return 0;
    }

    // Optional launcher.env (repo root, KEY=VALUE per line, # comments): lets a dev machine
// wire the pet to a real SIQQIS_CORE instance (e.g. PET_ENGINE_PORT=8099) instead of the
// bundled isolated engine. System environment wins when the key is already set.
    static void LoadEnvFile(string repoRoot)
    {
        try
        {
            string envFile = Path.Combine(repoRoot, "launcher.env");
            if (!File.Exists(envFile)) return;
            foreach (var raw in File.ReadAllLines(envFile))
            {
                string line = raw.Trim();
                if (line.Length == 0 || line.StartsWith("#")) continue;
                int eq = line.IndexOf('=');
                if (eq <= 0) continue;
                string key = line.Substring(0, eq).Trim();
                string val = line.Substring(eq + 1).Trim();
                if (key.Length == 0) continue;
                if (Environment.GetEnvironmentVariable(key) == null)
                {
                    Environment.SetEnvironmentVariable(key, val);
                    Log("env | " + key + "=" + val);
                }
            }
        }
        catch (Exception e)
        {
            Log("env file error: " + e.Message);
        }
    }

    static string FindRoot()
    {
        var dir = new DirectoryInfo(AppDomain.CurrentDomain.BaseDirectory);
        for (int i = 0; i < 4 && dir != null; i++)
        {
            if (File.Exists(Path.Combine(dir.FullName, "package.json")) &&
                File.Exists(Path.Combine(dir.FullName, "apps", "pet", "main.js")))
            {
                return dir.FullName;
            }
            dir = dir.Parent;
        }
        return null;
    }

    static int PetProcessCount()
    {
        int n = 0;
        Process[] procs;
        try { procs = Process.GetProcessesByName("electron"); }
        catch { return 0; }

        foreach (var p in procs)
        {
            try
            {
                string path = p.MainModule.FileName;
                if (string.Equals(path, electron, StringComparison.OrdinalIgnoreCase)) n++;
            }
            catch { } // other users' processes: not ours
            finally { p.Dispose(); }
        }
        return n;
    }

    static bool Launch()
    {
        var si = new STARTUPINFO();
        si.cb = Marshal.SizeOf(typeof(STARTUPINFO));
        PROCESS_INFORMATION pi;

        string cmd = "\"" + electron + "\" .";
        bool ok = CreateProcess(
            electron, cmd,
            IntPtr.Zero, IntPtr.Zero, false,
            DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_UNICODE_ENVIRONMENT,
            IntPtr.Zero, root,
            ref si, out pi);

        if (!ok)
        {
            Log("CreateProcess failed, win32 error=" + Marshal.GetLastWin32Error());
            return false;
        }

        CloseHandle(pi.hProcess);
        CloseHandle(pi.hThread);
        Log("spawned electron pid=" + pi.dwProcessId);
        return true;
    }

    static void Log(string msg)
    {
        try
        {
            string dir = Path.GetDirectoryName(logPath);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);

            var fi = new FileInfo(logPath);
            if (fi.Exists && fi.Length > 1024 * 1024) File.WriteAllText(logPath, "", Utf8Bom);

            string line = DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss.fff") + "  " + msg + Environment.NewLine;
            File.AppendAllText(logPath, line, Utf8Bom);
        }
        catch { } // logging must never take the launcher down
    }
}
