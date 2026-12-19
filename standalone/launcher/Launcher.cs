// 智慧树助手 · 单文件启动器
// ---------------------------------------------------------------------------
// 为什么需要它：
//   直接 PyInstaller 打单 exe 有两个实际麻烦：
//     1) 每次启动都要把 40+ MB 解压到 %TEMP%，慢
//     2) 未签名的单文件 PE 容易被 Smart App Control 直接拦掉
//   所以改成"外壳 exe + 内嵌 zip"：
//     · 首次运行解压到 %LOCALAPPDATA%\ZHS-Assistant\_runtime\（只解一次）
//     · 之后直接复用，启动速度和文件夹版一样
//     · 客户端仍然只有一个 .exe 文件对外
//
// 编译：
//   csc /target:winexe /out:智慧树助手.exe /resource:payload.zip,payload.zip Launcher.cs
// ---------------------------------------------------------------------------
using System;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;

static class Launcher
{
    const string AppName = "ZHS-Assistant";

    [STAThread]
    static int Main(string[] args)
    {
        try
        {
            string baseDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                AppName);
            string runtimeDir = Path.Combine(baseDir, "_runtime");
            string versionFile = Path.Combine(runtimeDir, ".version");
            string want = PayloadVersion();
            string have = File.Exists(versionFile) ? File.ReadAllText(versionFile).Trim() : "";

            // 解压（首次，或版本变了）
            if (!Directory.Exists(runtimeDir) || have != want || !File.Exists(Path.Combine(runtimeDir, "runtime", "pythonw.exe")))
            {
                Splash("正在准备运行环境，第一次启动需要十几秒……");
                if (Directory.Exists(runtimeDir))
                {
                    try { Directory.Delete(runtimeDir, true); } catch { }
                }
                Directory.CreateDirectory(runtimeDir);
                string zipPath = Path.Combine(baseDir, "payload.zip");
                using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
                {
                    if (s == null) { Fail("安装包损坏：找不到内嵌资源。"); return 2; }
                    using (FileStream fs = File.Create(zipPath)) { s.CopyTo(fs); }
                }
                try
                {
                    ZipFile.ExtractToDirectory(zipPath, runtimeDir);
                }
                catch (Exception ex)
                {
                    Fail("解压失败：" + ex.Message);
                    return 3;
                }
                finally
                {
                    try { File.Delete(zipPath); } catch { }
                }
                File.WriteAllText(versionFile, want);
                CloseSplash();
            }

            // 把用户数据（config/bank）放在 _runtime 外面，升级不会丢
            string py = Path.Combine(runtimeDir, "runtime", "pythonw.exe");
            string script = Path.Combine(runtimeDir, "zhs_desktop.py");
            if (!File.Exists(py) || !File.Exists(script))
            {
                Fail("运行环境不完整，请删除后重试：\n" + runtimeDir);
                return 4;
            }

            var psi = new ProcessStartInfo(py, "\"" + script + "\"");
            psi.WorkingDirectory = runtimeDir;
            psi.UseShellExecute = false;
            foreach (string a in args) psi.Arguments += " " + a;
            Process p = Process.Start(psi);
            return p == null ? 5 : 0;
        }
        catch (Exception ex)
        {
            Fail("启动失败：" + ex.Message);
            return 1;
        }
    }

    static string PayloadVersion()
    {
        try
        {
            Assembly a = Assembly.GetExecutingAssembly();
            object[] attrs = a.GetCustomAttributes(typeof(AssemblyInformationalVersionAttribute), false);
            if (attrs.Length > 0)
                return ((AssemblyInformationalVersionAttribute)attrs[0]).InformationalVersion;
            return a.GetName().Version.ToString();
        }
        catch { return "0"; }
    }

    static SplashForm _splash;

    static void Splash(string text)
    {
        var t = new Thread(() =>
        {
            _splash = new SplashForm(text);
            Application.Run(_splash);
        });
        t.SetApartmentState(ApartmentState.STA);
        t.IsBackground = true;
        t.Start();
        Thread.Sleep(120);
    }

    static void CloseSplash()
    {
        try
        {
            if (_splash != null && _splash.IsHandleCreated)
                _splash.BeginInvoke(new Action(() => _splash.Close()));
        }
        catch { }
    }

    static void Fail(string msg)
    {
        MessageBox.Show(msg, "智慧树助手", MessageBoxButtons.OK, MessageBoxIcon.Error);
    }
}

class SplashForm : Form
{
    public SplashForm(string text)
    {
        Text = "智慧树助手";
        FormBorderStyle = FormBorderStyle.None;
        StartPosition = FormStartPosition.CenterScreen;
        Size = new System.Drawing.Size(360, 110);
        BackColor = System.Drawing.Color.FromArgb(24, 28, 40);
        ShowInTaskbar = true;
        TopMost = true;

        var label = new Label();
        label.Text = text;
        label.ForeColor = System.Drawing.Color.FromArgb(220, 226, 240);
        label.Dock = DockStyle.Fill;
        label.TextAlign = System.Drawing.ContentAlignment.MiddleCenter;
        label.Font = new System.Drawing.Font("Microsoft YaHei UI", 9.5f);
        Controls.Add(label);
    }
}
