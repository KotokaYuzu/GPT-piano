using System.Text.Json;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

// Independent draggable score sheet window (can be moved to a second monitor or pinned side-by-side).
internal sealed class ScoreSheetWindow : Form {
    private const string Page = "https://piano.local/sheet.html";
    private readonly WebView2 view = new() { Dock = DockStyle.Fill };
    private readonly CoreWebView2Environment environment;
    private readonly string frontendFolder;
    private readonly Action<bool> onMelodyToggle;
    private bool initialized, pageReady, allowClose, positioned;
    private string latestTheme = "paper";
    private string? latestSheetJson;

    internal bool IsShown => Visible && !IsDisposed;

    internal ScoreSheetWindow(CoreWebView2Environment environment, string frontendFolder, Icon? appIcon, Action<bool> onMelodyToggle) {
        this.environment = environment;
        this.frontendFolder = frontendFolder;
        this.onMelodyToggle = onMelodyToggle;
        Text = "✨ 钢琴曲谱";
        if (appIcon != null) Icon = appIcon;
        ClientSize = new Size(640, 760);
        MinimumSize = new Size(460, 420);
        StartPosition = FormStartPosition.Manual;
        Controls.Add(view);
        FormClosing += (_, e) => {
            if (!allowClose) {
                e.Cancel = true;
                Hide();
            }
        };
    }

    internal async Task OpenOrUpdateAsync(Form anchor, string sheetJson, string theme, bool bringToFront) {
        latestSheetJson = sheetJson;
        latestTheme = string.IsNullOrEmpty(theme) ? latestTheme : theme;
        UpdateWindowTitle(sheetJson);

        if (!positioned) {
            positioned = true;
            PositionBeside(anchor);
        }

        if (!Visible && bringToFront) Show();
        if (bringToFront) {
            if (WindowState == FormWindowState.Minimized) WindowState = FormWindowState.Normal;
            Activate();
        }

        if (!initialized) {
            initialized = true;
            await view.EnsureCoreWebView2Async(environment);
            if (IsDisposed) return;
            var core = view.CoreWebView2;
            core.SetVirtualHostNameToFolderMapping("piano.local", frontendFolder, CoreWebView2HostResourceAccessKind.Deny);
            core.Settings.AreDefaultContextMenusEnabled = false;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.AreHostObjectsAllowed = false;
            core.Settings.IsZoomControlEnabled = false;
            core.NavigationStarting += (_, e) => e.Cancel = e.Uri != Page;
            core.NewWindowRequested += (_, e) => e.Handled = true;
            core.WebMessageReceived += OnSheetMessage;
            core.Navigate(Page);
        } else if (pageReady) {
            PushPayload();
        }
    }

    internal void SetTheme(string theme) {
        if (string.IsNullOrEmpty(theme)) return;
        latestTheme = theme;
        if (pageReady && !IsDisposed) {
            view.CoreWebView2?.PostWebMessageAsJson(JsonSerializer.Serialize(new { theme = latestTheme }));
        }
    }

    internal void ForceClose() {
        allowClose = true;
        if (!IsDisposed) Close();
    }

    private void PositionBeside(Form anchor) {
        var screen = Screen.FromControl(anchor).WorkingArea;
        int x = anchor.Right + 12;
        int y = Math.Max(screen.Top + 12, anchor.Top);
        // If there is a second screen to the right, let it land cleanly there; otherwise clamp on current screen.
        bool fitsAnyScreen = Screen.AllScreens.Any(s => x + Width <= s.WorkingArea.Right + 80 && x >= s.WorkingArea.Left - 80);
        if (!fitsAnyScreen) {
            x = Math.Max(screen.Left + 16, screen.Right - Width - 16);
        }
        int maxY = Math.Max(screen.Top, screen.Bottom - Height);
        y = Math.Clamp(y, screen.Top, maxY);
        Location = new Point(x, y);
    }

    private void UpdateWindowTitle(string sheetJson) {
        try {
            using var doc = JsonDocument.Parse(sheetJson);
            if (doc.RootElement.TryGetProperty("title", out var titleEl) && titleEl.GetString() is { Length: > 0 } title) {
                Text = $"{title} · ✨ 钢琴曲谱";
            }
        } catch { }
    }

    private void PushPayload() {
        if (!pageReady || IsDisposed || latestSheetJson == null) return;
        string payload = $"{{\"theme\":{JsonSerializer.Serialize(latestTheme)},\"pinned\":{(TopMost ? "true" : "false")},\"sheet\":{latestSheetJson}}}";
        view.CoreWebView2?.PostWebMessageAsJson(payload);
    }

    private void OnSheetMessage(object? sender, CoreWebView2WebMessageReceivedEventArgs e) {
        if (IsDisposed || e.Source != Page) return;
        try {
            using var msg = JsonDocument.Parse(e.WebMessageAsJson);
            var root = msg.RootElement;
            switch (root.GetProperty("op").GetString()) {
                case "ready":
                    pageReady = true;
                    PushPayload();
                    break;
                case "setPin":
                    TopMost = root.GetProperty("pinned").GetBoolean();
                    break;
                case "requestMelody":
                    onMelodyToggle(root.GetProperty("melody").GetBoolean());
                    break;
            }
        } catch { }
    }
}
