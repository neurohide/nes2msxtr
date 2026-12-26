using System.ComponentModel;
using System.Runtime.CompilerServices;
using System.Security.Cryptography;

namespace Nes2MsxTr.App;

public class RomItem : INotifyPropertyChanged
{
    bool _sel;
    string _status = "";
    bool _published;
    public string Path { get; init; } = "";
    public bool IsFolder { get; init; }
    public string Name => IsFolder ? System.IO.Path.GetFileName(Path) : System.IO.Path.GetFileNameWithoutExtension(Path);
    public string Sha1 { get; init; } = "";
    public string Info { get; init; } = "";
    public bool Supported { get; init; }
    public bool Selected { get => _sel; set { _sel = value; Raise(); } }
    public string Status { get => _status; set { _status = value; Raise(); Raise(nameof(Busy)); Raise(nameof(Done)); } }
    public bool Busy => Status is "queued" or "discover" or "build";
    public bool Done => Status == "done";
    public bool Published { get => _published; set { _published = value; Raise(); Raise(nameof(PublishedMark)); } }
    public string PublishedMark => Published ? "published" : "";
    public string? BuildFolder { get; private set; }
    public bool HasBuildFolder => BuildFolder != null;
    public string? ReplayPath { get; private set; }
    public bool HasReplay => ReplayPath != null;

    int _crashes;
    /// <summary>crash-N.txt / .omr traces saved in build/&lt;game&gt;/ by a run that stopped</summary>
    public int Crashes { get => _crashes; set { _crashes = value; Raise(); Raise(nameof(FixMark)); } }
    public string FixMark => Crashes > 0 ? $"ready to fix ({Crashes})" : "";

    public void RefreshCrashes(string? root)
    {
        var dir = root == null ? null : System.IO.Path.Combine(root, "build", Name);
        BuildFolder = Directory.Exists(dir) ? dir : null;
        Raise(nameof(BuildFolder));
        Raise(nameof(HasBuildFolder));
        Crashes = BuildFolder == null ? 0 : Directory.EnumerateFiles(BuildFolder, "crash-*.txt").Count();
        ReplayPath = BuildFolder == null ? null : Directory.EnumerateFiles(BuildFolder, "crash-*.omr")
            .OrderByDescending(File.GetLastWriteTimeUtc).FirstOrDefault();
        Raise(nameof(ReplayPath));
        Raise(nameof(HasReplay));
    }

    /// <summary>File name in published/: "Bubble Bobble (USA).nes" -> bubblebobble.rom</summary>
    public string Slug
    {
        get
        {
            var n = Name; var i = n.IndexOf(" (", StringComparison.Ordinal);
            if (i > 0) n = n[..i];
            var s = new string(n.ToLowerInvariant().Where(char.IsLetterOrDigit).ToArray());
            return (s.Length > 0 ? s : "game") + ".rom";
        }
    }

    /// <summary>Folder of the ROM below the ROMs folder; "" for one directly in it.</summary>
    public string Folder { get; set; } = "";

    /// <summary>File in published/. Below a folder: same folder, whole name, so that the
    /// versions of a game don't share one ("USA/Contra (U).nes" -> USA/Contra (U).rom).</summary>
    public string Output => Folder == "" ? Slug : System.IO.Path.Combine(Folder, Name + ".rom");

    public event PropertyChangedEventHandler? PropertyChanged;
    void Raise([CallerMemberName] string? n = null) => PropertyChanged?.Invoke(this, new(n));

    public static RomItem? Load(string path)
    {
        try
        {
            var d = File.ReadAllBytes(path);
            if (d.Length < 16 || d[0] != 'N' || d[1] != 'E' || d[2] != 'S' || d[3] != 0x1A) return null;
            bool legacy = System.Text.Encoding.ASCII.GetString(d, 7, 9) is "DiskDude!" or "DisNi0330";
            int mapper = (d[6] >> 4) | (legacy ? 0 : d[7] & 0xF0);
            if ((d[7] & 12) == 8) mapper |= (d[8] & 15) << 8;
            string kind = mapper switch {
                0 => "NROM", 1 => "MMC1", 2 => "UxROM", 3 => "CNROM", 4 => "MMC3",
                7 => "AxROM", 11 => "Color Dreams", _ => $"mapper {mapper}"
            };
            return new RomItem
            {
                Path = path,
                Sha1 = Convert.ToHexString(SHA1.HashData(d)).ToLowerInvariant(),
                Info = $"{kind}, PRG {d[4] * 16}K, CHR {(d[5] == 0 ? "RAM" : d[5] * 8 + "K")}",
                Supported = mapper is 0 or 1 or 2 or 3 or 4 or 7 or 11,
            };
        }
        catch { return null; }
    }
}
