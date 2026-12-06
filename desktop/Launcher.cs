using System;
using System.Diagnostics;
using System.IO;
using System.Text.RegularExpressions;
using System.Windows.Forms;

internal static class Launcher {
    [STAThread]
    private static void Main(string[] args) {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        try {
            string host = Path.Combine(root, "desktop-runtime", "host", "PianoDesktop.exe");
            // Versioned runtimes let a release be installed while the old app is open.
            string selection = Path.Combine(root, "desktop-runtime-current.txt");
            if (File.Exists(selection)) {
                string folder = File.ReadAllText(selection).Trim();
                if (Regex.IsMatch(folder, @"\Adesktop-runtime-[a-z0-9-]+\z")) {
                    string candidate = Path.Combine(root, folder, "host", "PianoDesktop.exe");
                    if (File.Exists(candidate)) host = candidate;
                }
            }
            var start = new ProcessStartInfo(host) { WorkingDirectory = root, UseShellExecute = false };
            if (Array.IndexOf(args, "--verify-desktop") >= 0) start.Arguments = "--verify-desktop";
            using (var process = Process.Start(start)) {
                if (process == null) throw new InvalidOperationException("无法启动窗口。");
                if (start.Arguments.Length != 0) { process.WaitForExit(); Environment.ExitCode = process.ExitCode; }
            }
        } catch (Exception error) {
            MessageBox.Show("无法启动 ✨ 钢琴演奏。请保留 desktop-runtime 文件夹。\n\n" + error.Message, "✨ 钢琴演奏");
        }
    }
}
