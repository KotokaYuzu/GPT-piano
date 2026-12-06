using System.Diagnostics;
using System.Text;
using System.Runtime.InteropServices;
using System.Text.Json;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal static class Program {
    [STAThread]
    internal static void Main(string[] args) {
        if (args.Contains("--verify-desktop")) File.AppendAllText(Path.Combine(AppContext.BaseDirectory,"verify-start.log"), "Main: " + string.Join(" ", args) + Environment.NewLine);
        try {
            ApplicationConfiguration.Initialize();
            Application.Run(new PianoWindow(args.Contains("--verify-desktop")));
        } catch (Exception error) {
            File.AppendAllText(Path.Combine(Path.GetTempPath(), "StarryPiano-desktop-startup.log"), error.ToString() + Environment.NewLine);
            if (!args.Contains("--verify-desktop")) MessageBox.Show(error.Message, "✨ 钢琴演奏");
            Environment.ExitCode = 1;
        }
    }
}

internal sealed class PianoWindow : Form {
    [DllImport("user32.dll")]
    private static extern bool AllowSetForegroundWindow(int processId);
    [DllImport("user32.dll")]
    private static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr window);

    private const string Page = "https://piano.local/index.html";
    private readonly WebView2 view = new() { Dock = DockStyle.Fill };
    private readonly SemaphoreSlim writeGate = new(1);
    private static readonly string runtime = Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, ".."));
    private readonly string root = Path.GetFullPath(Path.Combine(runtime, ".."));
    private readonly bool verify;
    private string data = "";
    private Process? engine;
    private Task? reader;
    private bool closing, closedEngine;
    private string? spectrumPath;
    private string spectrumMode = "builtin";
    private bool spectrumEnabled = true;
    private CancellationTokenSource? spectrumStop;
    private Task spectrumWorker = Task.CompletedTask;
    private int[]? pendingSpectrum;
    private readonly System.Windows.Forms.Timer spectrumTimer = new() { Interval = 25 };
    private readonly PianoSynth synth;
    private CoreWebView2Environment? webEnv;
    private ScoreSheetWindow? sheetWindow;

    internal PianoWindow(bool verify) {
        this.verify = verify;
        synth = new PianoSynth(Log);
        Text = verify ? "✨ 钢琴演奏 · 自动验收（会自动关闭）" : "✨ 钢琴演奏";
        Icon = Icon.ExtractAssociatedIcon(Environment.ProcessPath!);
        Size available = Screen.PrimaryScreen?.WorkingArea.Size ?? new Size(1366,768);
        ClientSize = new Size(Math.Min(1480, available.Width-60), Math.Min(920, available.Height-75));
        MinimumSize = new Size(760, 525);
        StartPosition = FormStartPosition.CenterScreen;
        Controls.Add(view);
        Shown += async (_, _) => await InitializeAsync();
        FormClosing += CloseEngine;
        Resize += (_, _) => UpdateSpectrumCapture();
        spectrumTimer.Tick += (_, _) => {
            if (Interlocked.Exchange(ref pendingSpectrum, null) is { } levels)
                view.CoreWebView2?.PostWebMessageAsJson(JsonSerializer.Serialize(new { @event = "audioSpectrum", data = levels }));
        };
    }

    private async Task InitializeAsync() {
        try {
            if (verify) File.AppendAllText(Path.Combine(root,"verify-start.log"), "Shown" + Environment.NewLine);
            string local = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "StarryPiano");
            data = verify ? Path.Combine(root,"artifacts", "verify-"+Environment.ProcessId, "data") : Path.Combine(root,"data");
            try {
                Directory.CreateDirectory(data);
                using var probe = new FileStream(Path.Combine(data, Guid.NewGuid().ToString("N")), FileMode.CreateNew,
                    FileAccess.Write, FileShare.None, 1, FileOptions.DeleteOnClose);
            } catch (Exception error) when (error is IOException or UnauthorizedAccessException) {
                data = Path.Combine(local,"data");
                Directory.CreateDirectory(data);
            }
            var start = new ProcessStartInfo(Path.Combine(runtime,"engine","PianoEngine.exe")) {
                UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = root,
                RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
                StandardInputEncoding = new UTF8Encoding(false), StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8
            };
            start.ArgumentList.Add(data);
            engine = Process.Start(start) ?? throw new InvalidOperationException("无法启动演奏引擎。");
            engine.ErrorDataReceived += (_, e) => { if (e.Data != null) Log(e.Data); };
            engine.BeginErrorReadLine();
            var environment = await CoreWebView2Environment.CreateAsync(userDataFolder: Path.Combine(data, "WebView2"));
            if (closing) return;
            webEnv = environment;
            await view.EnsureCoreWebView2Async(environment);
            if (closing) return;
            var core = view.CoreWebView2;
            core.SetVirtualHostNameToFolderMapping("piano.local", Path.Combine(runtime,"frontend"), CoreWebView2HostResourceAccessKind.Deny);
            core.Settings.AreDefaultContextMenusEnabled = false;
            core.Settings.AreDevToolsEnabled = verify;
            core.Settings.AreHostObjectsAllowed = false;
            core.Settings.IsZoomControlEnabled = false;
            core.NavigationStarting += (_, e) => e.Cancel = e.Uri != Page;
            core.NewWindowRequested += (_, e) => e.Handled = true;
            core.WebMessageReceived += OnMessage;
            if (verify) await core.AddScriptToExecuteOnDocumentCreatedAsync("window.verifyDesktop = true");
            reader = ReadEngine(engine);
            _ = InitSynthAsync();
            core.Navigate(Page);
        } catch (Exception error) {
            if (closing) return;
            Log(error.ToString());
            if (verify) File.AppendAllText(Path.Combine(root,"verify-start.log"), error.ToString() + Environment.NewLine);
            if (!verify) MessageBox.Show(this, $"无法打开演奏台。请检查 Microsoft Edge WebView2 运行时。\n\n{error.Message}", Text);
            Close();
        }
    }

    private async Task InitSynthAsync() {
        string sf2 = Path.Combine(runtime, "soundfont", "SalC5Light.sf2");
        if (!File.Exists(sf2)) {
            string fallback = Path.Combine(AppContext.BaseDirectory, "soundfont", "SalC5Light.sf2");
            if (File.Exists(fallback)) sf2 = fallback;
        }
        await synth.InitializeAsync(sf2);
        if (closing) return;
        BeginInvoke(() => {
            if (closing) return;
            UpdateSpectrumCapture();
            view.CoreWebView2?.PostWebMessageAsJson(JsonSerializer.Serialize(new {
                @event = "synthStatus",
                data = new { ready = synth.Ready, name = synth.SoundFontName, error = synth.LoadError }
            }));
        });
    }

    private async Task ReadEngine(Process process) {
        try {
            while (await process.StandardOutput.ReadLineAsync() is { } line) {
                if (closing) continue;
                using var packet = JsonDocument.Parse(line);
                var rootEl = packet.RootElement;
                if (rootEl.TryGetProperty("synth", out var synthOp)) {
                    DispatchEngineSynth(synthOp.GetString(), rootEl);
                    continue;
                }
                if (rootEl.TryGetProperty("focusWindow", out var window) && GetForegroundWindow() == Handle)
                    SetForegroundWindow(new IntPtr(window.GetInt64()));
                view.CoreWebView2.PostWebMessageAsJson(line);
            }
            if (!closing) view.CoreWebView2.PostWebMessageAsJson("{\"event\":\"engineClosed\"}");
        } catch (Exception error) { if (!closing) Log(error.ToString()); }
    }

    private void DispatchEngineSynth(string? op, JsonElement packet) {
        switch (op) {
            case "on":
                synth.NoteOn(packet.GetProperty("midi").GetInt32(), packet.GetProperty("vel").GetInt32(), isAuto: true);
                break;
            case "off":
                synth.NoteOff(packet.GetProperty("midi").GetInt32(), isAuto: true);
                break;
            case "pedal":
                synth.SetSustain(packet.GetProperty("on").GetBoolean(), isAuto: true);
                break;
            case "vol":
                // UI synthVolume is authoritative during built-in playback so seeking never resets live volume.
                break;
            case "reset":
                synth.ResetAutoPlay();
                break;
        }
    }

    private async Task SendAsync(string json) {
        await writeGate.WaitAsync();
        try {
            var pipe = (engine ?? throw new InvalidOperationException("演奏引擎尚未启动。")).StandardInput;
            await pipe.WriteLineAsync(json);
            await pipe.FlushAsync();
        } finally { writeGate.Release(); }
    }

    private void Reply(long id, object? result = null, string? error = null) {
        if (!closing) view.CoreWebView2.PostWebMessageAsJson(error == null
            ? JsonSerializer.Serialize(new { id, result }) : JsonSerializer.Serialize(new { id, error }));
    }
    private async void OnMessage(object? sender, CoreWebView2WebMessageReceivedEventArgs e) {
        if (closing || e.Source != Page) return;
        long id = 0;
        try {
            using var message = JsonDocument.Parse(e.WebMessageAsJson);
            var request = message.RootElement;
            id = request.TryGetProperty("id", out var idEl) ? idEl.GetInt64() : 0;
            var args = request.TryGetProperty("args", out var argsEl) ? argsEl : default;
            switch (request.GetProperty("op").GetString()) {
                case "synthNoteOn":
                    synth.NoteOn(args.GetProperty("midi").GetInt32(),
                        args.TryGetProperty("velocity", out var velEl) ? velEl.GetInt32() : 82, isAuto: false);
                    if (id != 0) Reply(id, true);
                    break;
                case "synthNoteOff":
                    synth.NoteOff(args.GetProperty("midi").GetInt32(), isAuto: false);
                    if (id != 0) Reply(id, true);
                    break;
                case "synthSustain":
                    synth.SetSustain(args.GetProperty("on").GetBoolean(), isAuto: false,
                        affectAuto: !args.TryGetProperty("momentary", out var momEl) || !momEl.GetBoolean());
                    if (id != 0) Reply(id, true);
                    break;
                case "synthVolume":
                    synth.SetVolume(args.GetProperty("volume").GetInt32());
                    if (id != 0) Reply(id, true);
                    break;
                case "synthPanic":
                    synth.AllNotesOff(args.ValueKind == JsonValueKind.Object && args.TryGetProperty("immediate", out var immEl) && immEl.GetBoolean());
                    if (id != 0) Reply(id, true);
                    break;
                case "synthStatus":
                    Reply(id, new { ready = synth.Ready, name = synth.SoundFontName, error = synth.LoadError });
                    break;
                case "audioSpectrum":
                    spectrumMode = args.TryGetProperty("mode", out var modeEl) && modeEl.GetString() == "builtin" ? "builtin" : "freepiano";
                    spectrumEnabled = !args.TryGetProperty("enabled", out var enEl) || enEl.GetBoolean();
                    var path = args.TryGetProperty("path", out var pathEl) ? pathEl.GetString() : null;
                    spectrumPath = !string.IsNullOrEmpty(path) && Path.IsPathFullyQualified(path) &&
                        string.Equals(Path.GetFileName(path), "freepiano.exe", StringComparison.OrdinalIgnoreCase) ? path : null;
                    UpdateSpectrumCapture();
                    Reply(id, true);
                    break;
                case "toggleFloatingPiano":
                    await SendAsync(e.WebMessageAsJson);
                    break;
                case "start": case "seek": case "open":
                    // Transfer the foreground grant from the clicked UI to its transport.
                    if (engine is { HasExited: false }) AllowSetForegroundWindow(engine.Id);
                    await SendAsync(request.GetRawText());
                    break;
                case "init": case "plan": case "stop": case "hold": case "manualNotes": case "scoreSheet": case "removeSong": case "listRemoved": case "restoreRemoved": case "forgetRemoved":
                    await SendAsync(request.GetRawText());
                    break;
                case "openSheetWindow":
                    if (webEnv == null) throw new InvalidOperationException("窗口环境尚未就绪。");
                    string sheetJson = args.GetProperty("sheet").GetRawText();
                    string theme = args.TryGetProperty("theme", out var thEl) ? (thEl.GetString() ?? "paper") : "paper";
                    bool bring = !args.TryGetProperty("bringToFront", out var bEl) || bEl.GetBoolean();
                    if (!bring && (sheetWindow == null || !sheetWindow.IsShown)) {
                        Reply(id, false);
                        break;
                    }
                    sheetWindow ??= new ScoreSheetWindow(
                        webEnv,
                        Path.Combine(runtime, "frontend"),
                        Icon,
                        melody => BeginInvoke(() => {
                            if (!closing) view.CoreWebView2?.PostWebMessageAsJson(JsonSerializer.Serialize(new { @event = "sheetMelodyRequest", data = melody }));
                        }));
                    await sheetWindow.OpenOrUpdateAsync(this, sheetJson, theme, bring);
                    Reply(id, true);
                    break;
                case "syncSheetTheme":
                    if (args.TryGetProperty("theme", out var syncTh) && syncTh.GetString() is { } tName)
                        sheetWindow?.SetTheme(tName);
                    if (id != 0) Reply(id, true);
                    break;
                case "pickFiles":
                    using (var dialog = new OpenFileDialog { Multiselect = true, Filter = "曲谱文件|*.mid;*.midi;*.json", Title = "导入曲谱" }) {
                        if (dialog.ShowDialog(this) == DialogResult.OK)
                            await ImportAsync(id, dialog.FileNames);
                        else Reply(id);
                    }
                    break;
                case "dropFiles":
                    var files = e.AdditionalObjects.OfType<CoreWebView2File>().Select(file => file.Path).ToArray();
                    await ImportAsync(id, files);
                    break;
                case "pickOutput":
                    using (var dialog = new OpenFileDialog { Filter = "FreePiano|freepiano.exe", Title = "选择 freepiano.exe" }) {
                        if (dialog.ShowDialog(this) == DialogResult.OK)
                            await SendAsync(JsonSerializer.Serialize(new { id, op = "path", args = new { path = dialog.FileName } }));
                        else Reply(id);
                    }
                    break;
                case "external":
                    if (!Uri.TryCreate(args.GetProperty("url").GetString(), UriKind.Absolute, out var uri) || uri.Scheme is not ("http" or "https"))
                        throw new InvalidOperationException("谱源链接无效。");
                    Process.Start(new ProcessStartInfo(uri.AbsoluteUri) { UseShellExecute = true });
                    Reply(id, true);
                    break;
                case "verifyImport" when verify:
                    await ImportAsync(id, [Path.Combine(root,"示例曲谱.json")]);
                    break;
                case "verifySpectrumFrame" when verify:
                    var screenshotFolder = Path.Combine(root, "artifacts");
                    Directory.CreateDirectory(screenshotFolder);
                    await using (var screenshot = File.Create(Path.Combine(screenshotFolder, "desktop-spectrum.png")))
                        await view.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png, screenshot);
                    Reply(id, true);
                    break;
                case "verifyReport" when verify:
                    string artifacts = Path.Combine(root,"artifacts");
                    Directory.CreateDirectory(artifacts);
                    await using (var file = File.Create(Path.Combine(artifacts,"desktop-ui.png")))
                        await view.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,file);
                    await File.WriteAllTextAsync(Path.Combine(artifacts,"desktop-smoke.json"),args.GetRawText());
                    Reply(id,true);
                    Close();
                    break;
                default: throw new InvalidOperationException("无法识别的操作。");
            }
        } catch (Exception error) { Reply(id,error: error.Message); }
    }

    private string? activeSpectrumKey;
    private void UpdateSpectrumCapture() {
        bool visible = !closing && WindowState != FormWindowState.Minimized;
        bool useBuiltin = visible && spectrumEnabled && spectrumMode == "builtin" && synth.Ready;
        string? loopbackPath = visible && spectrumEnabled && spectrumMode == "freepiano" ? spectrumPath : null;
        string? nextKey = useBuiltin ? "builtin" : loopbackPath;
        if (string.Equals(activeSpectrumKey, nextKey, StringComparison.OrdinalIgnoreCase)) return;
        activeSpectrumKey = nextKey;

        spectrumTimer.Stop();
        synth.SetSpectrumSink(null);
        spectrumStop?.Cancel();
        var previousStop = spectrumStop;
        var previousWorker = spectrumWorker;
        var nextStop = spectrumStop = loopbackPath == null ? null : new CancellationTokenSource();
        Interlocked.Exchange(ref pendingSpectrum, null);

        if (useBuiltin) {
            synth.SetSpectrumSink(levels => {
                if (!closing) Interlocked.Exchange(ref pendingSpectrum, levels);
            });
            spectrumTimer.Start();
            spectrumWorker = Task.Run(async () => {
                try { await previousWorker; }
                finally { previousStop?.Dispose(); }
            });
            return;
        }

        spectrumWorker = Task.Run(async () => {
            try { await previousWorker; }
            finally { previousStop?.Dispose(); }
            Interlocked.Exchange(ref pendingSpectrum, null);
            if (loopbackPath == null || nextStop!.IsCancellationRequested) return;
            try {
                await AudioSpectrum.RunAsync(loopbackPath, levels => {
                    if (!nextStop.IsCancellationRequested) Interlocked.Exchange(ref pendingSpectrum, levels);
                }, Log, nextStop.Token);
            } catch (Exception error) { Log("FreePiano spectrum: " + error.Message); }
        });
        if (loopbackPath != null && OperatingSystem.IsWindowsVersionAtLeast(10, 0, 20348)) spectrumTimer.Start();
    }

    private Task ImportAsync(long id, string[] paths) => SendAsync(JsonSerializer.Serialize(new { id, op = "import", args = new { paths } }));

    private async void CloseEngine(object? sender, FormClosingEventArgs e) {
        if (closedEngine) return;
        e.Cancel = true;
        if (closing) return;
        closing = true;
        UpdateSpectrumCapture();
        spectrumTimer.Dispose();
        sheetWindow?.ForceClose();
        synth.Dispose();
        if (engine is { HasExited: false } process) {
            try { await SendAsync("{\"op\":\"shutdown\"}"); }
            catch (IOException) { }
            process.StandardInput.Close();
            await process.WaitForExitAsync();
        }
        if (reader != null) await reader;
        engine?.Dispose();
        closedEngine = true;
        Close();
    }

    private void Log(string detail) {
        try { File.AppendAllText(Path.Combine(data,"desktop.log"), detail + Environment.NewLine,Encoding.UTF8); }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }
}
