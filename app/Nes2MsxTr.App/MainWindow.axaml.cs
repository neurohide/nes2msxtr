using System.Collections.ObjectModel;
using System.Text;
using Avalonia.Controls;
using Avalonia.Platform.Storage;
using Avalonia.Threading;

namespace Nes2MsxTr.App;

public partial class MainWindow : Window
{
    readonly Deps _deps = new();
    readonly ObservableCollection<RomItem> _roms = new();
    readonly List<RomItem> _folders = new();
    readonly ObservableCollection<RomItem> _shown = new();
    string? _source, _current;
    int _scan;
    readonly StringBuilder _log = new();
    readonly DispatcherTimer _flush = new() { Interval = TimeSpan.FromMilliseconds(120) };
    readonly object _logLock = new();
    bool _logDirty, _logArmed = true, _openRequest;
    GridLength _logWidth = new(1, GridUnitType.Star);
    CancellationTokenSource? _cts;

    public MainWindow()
    {
        InitializeComponent();
        var version = GetType().Assembly.GetName().Version;
        VersionText.Text = version is null ? "" : $"v{version.Major}.{version.Minor}";
        DepList.ItemsSource = _deps.All.ToList();
        RomList.ItemsSource = _shown;
        _flush.Tick += (_, _) => FlushLog();
        // a closed games panel gives its space back
        GamesPanel.PropertyChanged += (_, e) =>
        {
            if (e.Property == SlidePanel.IsOpenProperty)
                LeftGrid.RowDefinitions[1].Height = GamesPanel.IsOpen ? new GridLength(1, GridUnitType.Star) : GridLength.Auto;
        };
        // settings / deps tabs: a click shows that pane, a click on the shown one hides it
        foreach (var (tab, pane, other) in new[] { (SettingsTab, (Control)SettingsPane, (Control)DepsPane), (DepsTab, DepsPane, SettingsPane) })
            tab.Click += (_, _) =>
            {
                pane.IsVisible = !pane.IsVisible;
                other.IsVisible = false;
                SettingsTab.Classes.Set("on", SettingsPane.IsVisible);
                DepsTab.Classes.Set("on", DepsPane.IsVisible);
            };
        SettingsTab.Classes.Add("on");
        LogToggle.Click += (_, _) => SetLog(!LogPanel.IsVisible);
        _flush.Start();

        var root = Deps.FindProject(AppContext.BaseDirectory) ?? Deps.FindProject(Environment.CurrentDirectory) ?? Deps.FromBundle();
        RootBox.Text = root ?? "";
        RomsBox.Text = root != null ? Path.Combine(root, "sourcerom") : "";
        DestBox.Text = root != null ? Path.Combine(root, "published") : "";

        RootBtn.Click += async (_, _) => { if (await PickFolder() is { } f) { RootBox.Text = f; RomsBox.Text = Path.Combine(f, "sourcerom"); DestBox.Text = Path.Combine(f, "published"); await RecheckAsync(); LoadRoms(); } };
        RomsBtn.Click += async (_, _) => { if (await PickFolder() is { } f) { RomsBox.Text = f; LoadRoms(); } };
        RootBox.LostFocus += async (_, _) => { await RecheckAsync(); LoadRoms(); };
        RomsBox.LostFocus += (_, _) => LoadRoms();
        DestBtn.Click += async (_, _) => { if (await PickFolder() is { } f) { DestBox.Text = f; LoadRoms(); } };
        DestBox.LostFocus += (_, _) => LoadRoms();
        OpenRootBtn.Click += (_, _) => OpenFolder(RootBox.Text);
        OpenRomsBtn.Click += (_, _) => OpenFolder(_current ?? RomsBox.Text);
        UpBtn.Click += (_, _) => LoadRoms(Path.GetDirectoryName(_current));
        OpenDestBtn.Click += (_, _) => OpenFolder(OutputFolder);
        CheckBtn.Click += async (_, _) => await RecheckAsync();
        InstallBtn.Click += async (_, _) => await InstallAsync();
        AllBtn.Click += (_, _) => { foreach (var r in _roms.Where(Match)) r.Selected = true; };
        FilterBox.SelectionChanged += (_, _) => Refilter();
        DiscoveryMode.SelectionChanged += (_, _) => { UpdateDiscoveryControls(); UpdateRunEnabled(); };
        UpdateDiscoveryControls();
        NoneBtn.Click += (_, _) => { foreach (var r in _roms) r.Selected = false; };
        RefreshBtn.Click += (_, _) => LoadRoms();
        CleanBuildBtn.Click += (_, _) => ClearBuild();
        RomList.AddHandler(Button.ClickEvent, (_, e) =>
        {
            if (e.Source is Button { Tag: "browse", DataContext: RomItem folder }) LoadRoms(folder.Path);
            if (e.Source is Button { Tag: "play", DataContext: RomItem r }) Play(r);
            if (e.Source is Button { Tag: "record", DataContext: RomItem recordedRom }) RecordVideo(recordedRom);
            if (e.Source is Button { Tag: "replay", DataContext: RomItem replayRom }) Replay(replayRom);
            if (e.Source is Button { Tag: "buildFolder", DataContext: RomItem game }) OpenFolder(game.BuildFolder);
        });
        ClearBtn.Click += (_, _) => { lock (_logLock) { _log.Clear(); _logDirty = true; } };
        CancelBtn.Click += (_, _) => _cts?.Cancel();
        RunBtn.Click += async (_, _) => await ConvertAsync();
        Opened += async (_, _) => { await RecheckAsync(); LoadRoms(); };
    }

    // ----- log -----
    void Log(string s)
    {
        lock (_logLock)
        {
            _log.Append(s).Append('\n');
            if (_logArmed) { _logArmed = false; _openRequest = true; }   // the next action may open it again
            if (_log.Length > 600_000) _log.Remove(0, _log.Length - 400_000);
            _logDirty = true;
        }
    }

    void SetLog(bool open)
    {
        if (open == LogPanel.IsVisible) return;
        if (!open) _logWidth = BodyGrid.ColumnDefinitions[2].Width;
        BodyGrid.ColumnDefinitions[2].Width = open ? _logWidth : new GridLength(0);
        LogPanel.IsVisible = LogSplit.IsVisible = open;
        ExpandIcon.IsVisible = !open;
        CollapseIcon.IsVisible = open;
        _logArmed = false;
    }

    void FlushLog()
    {
        if (_openRequest) { _openRequest = false; SetLog(true); }
        string text;
        lock (_logLock) { if (!_logDirty) return; _logDirty = false; text = _log.ToString(); }
        LogText.Text = text;
        if (FollowChk.IsChecked == true) Dispatcher.UIThread.Post(() => LogScroll.ScrollToEnd(), DispatcherPriority.Background);
    }

    void Ui(Action a) => Dispatcher.UIThread.Post(a);

    string? OutputFolder => !string.IsNullOrWhiteSpace(DestBox.Text) ? DestBox.Text
        : Root is { } root ? Path.Combine(root, "published") : null;

    void OpenFolder(string? folder)
    {
        if (!Directory.Exists(folder)) { Log($"Folder not found: {folder}"); return; }
        try
        {
            System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(Path.GetFullPath(folder))
                { UseShellExecute = true })?.Dispose();
        }
        catch (Exception ex) { Log($"Cannot open folder: {ex.Message}"); }
    }

    async Task<string?> PickFolder()
    {
        var r = await StorageProvider.OpenFolderPickerAsync(new FolderPickerOpenOptions { AllowMultiple = false });
        return r.Count > 0 ? r[0].TryGetLocalPath() : null;
    }

    string? Root => Directory.Exists(RootBox.Text) && File.Exists(Path.Combine(RootBox.Text!, "tools", "nes2msxtr.py")) ? RootBox.Text : null;

    // ----- dependencies -----
    async Task RecheckAsync()
    {
        _logArmed = true;
        CheckBtn.IsEnabled = InstallBtn.IsEnabled = false;
        try { await _deps.CheckAsync(Root, Log, CancellationToken.None); }
        finally { CheckBtn.IsEnabled = InstallBtn.IsEnabled = true; }
        UpdateRunEnabled();
    }

    void UpdateRunEnabled()
    {
        var core = _deps.Project.Ok == true && _deps.Python.Ok == true && _deps.Z80Asm.Ok == true;
        var needsEmulator = DiscoveryMode.SelectedIndex == 0;
        RunBtn.IsEnabled = core && (!needsEmulator || _deps.OpenMsx.Ok == true && _deps.Roms.Ok == true);
    }

    void UpdateDiscoveryControls()
    {
        var enabled = DiscoveryMode.SelectedIndex == 0;
        SecsNum.IsEnabled = PlayBox.IsEnabled = PokesBox.IsEnabled = PlayLabel.IsEnabled = PokesLabel.IsEnabled = enabled;
        RoundsNum.IsEnabled = RoundsLabel.IsEnabled = enabled;
    }

    async Task InstallAsync()
    {
        _logArmed = true;
        CheckBtn.IsEnabled = InstallBtn.IsEnabled = false;
        try { await _deps.InstallAsync(Log, CancellationToken.None); }
        finally { CheckBtn.IsEnabled = InstallBtn.IsEnabled = true; }
        await RecheckAsync();
    }

    // ----- games -----
    void LoadRoms(string? target = null)
    {
        var scan = Interlocked.Increment(ref _scan);
        _folders.Clear();
        _roms.Clear();
        _shown.Clear();
        var source = RomsBox.Text;
        if (!Directory.Exists(source))
        {
            _source = _current = null;
            CurrentFolder.Text = "Choose a ROM folder";
            UpBtn.IsEnabled = false;
            return;
        }
        source = Path.TrimEndingDirectorySeparator(Path.GetFullPath(source));
        var dir = source == _source ? target ?? _current ?? source : source;
        if (!Directory.Exists(dir)) dir = source;
        _source = source;
        _current = dir;
        CurrentFolder.Text = dir == source ? source : Path.GetRelativePath(source, dir);
        UpBtn.IsEnabled = dir != source;
        var root = Root;
        var pub = OutputFolder;
        _ = Task.Run(() =>
        {
            try
            {
                var folders = Directory.EnumerateDirectories(dir)
                    .OrderBy(f => f, StringComparer.OrdinalIgnoreCase)
                    .Select(f => new RomItem { Path = f, IsFolder = true }).ToList();
                Ui(() =>
                {
                    if (scan != _scan) return;
                    _folders.AddRange(folders);
                    foreach (var folder in folders) _shown.Add(folder);
                });
                var files = Directory.EnumerateFiles(dir)
                    .Where(f => f.EndsWith(".nes", StringComparison.OrdinalIgnoreCase))
                    .OrderBy(f => f, StringComparer.OrdinalIgnoreCase);
                foreach (var f in files)
                {
                    if (scan != Volatile.Read(ref _scan)) return;
                    var r = RomItem.Load(f);
                    if (r == null) continue;
                    if (dir != source) r.Folder = Path.GetRelativePath(source, dir);
                    r.Published = pub != null && File.Exists(Path.Combine(pub, r.Output));
                    r.RefreshCrashes(root);
                    if (!r.Supported) r.Status = "unsupported";
                    Ui(() =>
                    {
                        if (scan != _scan) return;
                        r.PropertyChanged += (_, e) => { if (e.PropertyName is nameof(RomItem.Published) or nameof(RomItem.Crashes)) Refilter(); };
                        _roms.Add(r);
                        if (Match(r)) _shown.Add(r);
                    });
                }
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                Log($"Cannot read {dir}: {ex.Message}");
            }
        });
    }

    // the status filter above the list (FilterBox: all, published, not published, ready to fix, unsupported)
    void Refilter()
    {
        var want = _folders.Concat(_roms.Where(Match)).ToList();
        if (want.SequenceEqual(_shown)) return;
        _shown.Clear();
        foreach (var r in want) _shown.Add(r);
    }

    bool Match(RomItem r) => FilterBox.SelectedIndex switch
    {
        1 => r.Published,
        2 => !r.Published,
        3 => r.Crashes > 0,
        4 => !r.Supported,
        _ => true,
    };

    // ----- conversion -----
    async Task ConvertAsync()
    {
        var root = Root;
        if (root == null) return;
        var dest = OutputFolder!;
        var todo = _roms.Where(r => r.Selected).ToList();
        if (todo.Count == 0) { Log("select at least one ROM"); return; }
        _logArmed = true;
        _cts = new CancellationTokenSource();
        var ct = _cts.Token;
        var jit = JitChk.IsChecked == true;
        RunBtn.IsEnabled = JitChk.IsEnabled = false;
        CancelBtn.IsEnabled = true; Progress.Value = 0;
        foreach (var r in todo) r.Status = "queued";
        int done = 0, failed = 0;
        try
        {
            Log(jit ? "Runtime JIT enabled for this batch" : "Runtime JIT disabled for this batch");
            foreach (var r in todo)
            {
                Log($"==== {r.Name}  sha1 {r.Sha1}");
                var ok = await ConvertOneAsync(root, dest, r, jit, ct);
                r.Status = ok ? "done" : "failed";
                r.RefreshCrashes(root);
                if (!ok) failed++;
                Progress.Value = (double)++done / todo.Count;
            }
            Log($"==== finished: {todo.Count - failed} published, {failed} failed");
        }
        catch (OperationCanceledException) { Log("==== cancelled"); foreach (var r in todo.Where(r => r.Status is "queued" or "discover" or "build")) r.Status = "cancelled"; }
        finally { CancelBtn.IsEnabled = false; RunBtn.IsEnabled = JitChk.IsEnabled = true; _cts = null; }
    }

    async Task<bool> ConvertOneAsync(string root, string destDir, RomItem r, bool jit, CancellationToken ct)
    {
        var outDir = Path.Combine(root, "build", r.Name);
        Directory.CreateDirectory(outDir);
        var py = _deps.PythonCmd;
        Task<int> Py(IEnumerable<string> a, IDictionary<string, string>? env = null) =>
            Proc.RunAsync(py[0], py.Skip(1).Concat(a), root, Log, ct, env);

        // Learn jumps only: it validates each entry with a trial build.
        if (DiscoveryMode.SelectedIndex == 0)
        {
            Ui(() => r.Status = "learn");
            var env = new Dictionary<string, string>
            {
                ["DISCOVER_PLAY"] = PlayBox.SelectedIndex == 0 ? "1" : "2",
                ["OPENMSX"] = _deps.OpenMsxPath,
                ["JIT"] = jit ? "1" : "0",
            };
            if (!string.IsNullOrWhiteSpace(PokesBox.Text)) env["DISCOVER_POKES"] = PokesBox.Text.Trim();
            var args = new List<string> { Path.Combine("tools", "learn_jumps.py"), r.Path, outDir,
                ((int)(SecsNum.Value ?? 90)).ToString(), ((int)(RoundsNum.Value ?? 3)).ToString() };
            var rc = await Py(args, env);
            if (rc != 0) Log($"learn_jumps.py exited with {rc} (continuing with saved entries)");
        }

        Ui(() => r.Status = "build");
        var build = new List<string> { Path.Combine("tools", "nes2msxtr.py"), r.Path, outDir };
        if (!jit) build.Add("--no-jit");
        if (Ram1MbChk.IsChecked == true) build.AddRange(new[] { "--ram-kb", "1024" });
        var rc2 = await Py(build);
        var built = Path.Combine(outDir, r.Name + ".rom");
        if (rc2 != 0 || !File.Exists(built)) { Log($"conversion failed (exit {rc2})"); return false; }

        var target = Path.Combine(destDir, r.Output);
        Directory.CreateDirectory(Path.GetDirectoryName(target)!);
        File.Copy(built, target, true);
        Log($"published {target}");
        Ui(() => r.Published = true);
        if (CleanChk.IsChecked == true) CleanTraces(root, outDir);
        return true;
    }

    /// <summary>Crash traces (crash-N.*) and openMSX run dumps left in the build folder.</summary>
    static readonly string[] DumpFiles =
    {
        "cpu.txt", "omsx.log", "screen.png", "video.txt", "msx_ram.bin", "msx_vars.bin", "mapper_ram.bin",
        "psg_regs.bin", "v9990_pal.bin", "v9990_regs.bin", "v9990_vram.bin",
    };

    // build/ outputs are regenerable; the discovery lists (entries.*.txt) are not
    void ClearBuild()
    {
        var build = Root is { } r0 ? Path.Combine(r0, "build") : null;
        if (build == null || !Directory.Exists(build)) { Log("no build folder"); return; }
        int n = 0;
        void Wipe(string dir)
        {
            foreach (var f in Directory.EnumerateFiles(dir))
                if (!Path.GetFileName(f).StartsWith("entries.") || !f.EndsWith(".txt")) { File.Delete(f); n++; }
            foreach (var d in Directory.EnumerateDirectories(dir)) { Directory.Delete(d, true); n++; }
        }
        try
        {
            Wipe(build);
            foreach (var d in Directory.EnumerateDirectories(build)) Wipe(d);
        }
        catch (Exception ex) { Log($"clear: {ex.Message}"); }
        Log($"cleared {n} items in build/ (entries.*.txt kept)");
        foreach (var r in _roms) r.RefreshCrashes(Root);
    }

    // make run: builds if needed, plays in openMSX with crash recording (build/<game>/crash-*)
    void Play(RomItem r) => Launch(r, recordVideo: false);

    void RecordVideo(RomItem r) => Launch(r, recordVideo: true);

    void Launch(RomItem r, bool recordVideo)
    {
        if (Root is not { } root) { Log("project folder not found"); return; }
        if (_deps.Make.Ok != true) { Log("make is required for Play/Record; install it and press Recheck"); return; }
        if (_deps.OpenMsx.Ok != true || _deps.Roms.Ok != true) { Log("openMSX and FS-A1GT/GFX9000 are required for Play/Record"); return; }
        try
        {
            var psi = new System.Diagnostics.ProcessStartInfo("make") { WorkingDirectory = root, UseShellExecute = false };
            foreach (var a in new[] { "run", $"ROM={r.Path}", $"OPENMSX={_deps.OpenMsxPath}" }) psi.ArgumentList.Add(a);
            if (Ram1MbChk.IsChecked == true) psi.ArgumentList.Add("RAM_KB=1024");
            if (recordVideo) psi.Environment["NES2MSX_VIDEO"] = "1";
            System.Diagnostics.Process.Start(psi);
            Log($"make run ROM={r.Name}{(recordVideo ? " (recording video to build/" + r.Name + ")" : "")}");
        }
        catch (Exception ex) { Log($"cannot start make: {ex.Message}"); }
    }

    void Replay(RomItem r)
    {
        if (Root is not { } root) { Log("project folder not found"); return; }
        if (r.ReplayPath is not { } replay || !File.Exists(replay)) { Log("no saved crash replay for this ROM"); return; }
        if (_deps.Make.Ok != true) { Log("make is required for replay; install it and press Recheck"); return; }
        if (_deps.OpenMsx.Ok != true || _deps.Roms.Ok != true) { Log("openMSX and FS-A1GT/GFX9000 are required for replay"); return; }
        try
        {
            var psi = new System.Diagnostics.ProcessStartInfo("make") { WorkingDirectory = root, UseShellExecute = false };
            foreach (var a in new[] { "replay", $"ROM={r.Path}", $"REPLAY={replay}", $"OPENMSX={_deps.OpenMsxPath}" }) psi.ArgumentList.Add(a);
            System.Diagnostics.Process.Start(psi);
            Log($"replaying {Path.GetFileName(replay)} for {r.Name}");
        }
        catch (Exception ex) { Log($"cannot start replay: {ex.Message}"); }
    }

    void CleanTraces(string root, string outDir)
    {
        int n = 0;
        try
        {
            foreach (var f in Directory.EnumerateFiles(outDir, "crash-*")) { File.Delete(f); n++; }
            foreach (var name in DumpFiles)
            {
                var f = Path.Combine(outDir, name);
                if (File.Exists(f)) { File.Delete(f); n++; }
            }
            foreach (var d in Directory.EnumerateDirectories(outDir, ".discover*")) { Directory.Delete(d, true); n++; }
        }
        catch (Exception ex) { Log($"cleanup: {ex.Message}"); }
        Log($"cleaned {n} trace/dump items in {Path.GetRelativePath(root, outDir)}");
    }
}
