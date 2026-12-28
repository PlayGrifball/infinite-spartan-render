using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace InfiniteSpartanRender;

// What the cache's files were made with: the renderer (the Blender scripts and the Ekur commit) and the game data.
// Render ids and the import and bake keys cover both, so files made with another renderer or other data are never
// served again; at startup they are deleted at once instead of waiting CacheDays.
public static partial class CacheGeneration
{
    public const string MarkerName = "generation.json";

    // The courts' folder in the cache. Its files are made by the court renderer, so it has a marker of its own
    // (ApplyCourts) and the Spartans' generation (Apply) leaves it alone.
    public const string CourtsFolder = "courts";

    // The matches' folder in the cache (POST /matches): finished files that people are fetching, each named by what it was
    // made from and with. A new renderer or new data leaves them: they go by their age (RenderService.SweepMatches).
    public const string MatchesFolder = "matches";

    public sealed record Generation(string Renderer, string Data);

    // The Spartans' ragdoll in the data folder. Only the clip files have it (RenderService.Animations), so it is no part of
    // the data's identity below: adding or changing it makes those files again and no render.
    public const string RagdollFile = "spartan_ragdoll.json";

    // The game data's identity: every file's path, size and modification time, hashed together, so a rebuild, a copy
    // or an edit changes it without reading any file's contents. Empty for a missing folder.
    public static string DataVersion(string dataDirectory)
    {
        if (!Directory.Exists(dataDirectory)) return "";
        var lines = new DirectoryInfo(dataDirectory)
            .EnumerateFiles("*", new EnumerationOptions { RecurseSubdirectories = true, AttributesToSkip = 0, IgnoreInaccessible = true })
            .Select(f => (Path: Path.GetRelativePath(dataDirectory, f.FullName), f.Length, f.LastWriteTimeUtc.Ticks))
            .Where(f => !f.Path.StartsWith("lost+found" + Path.DirectorySeparatorChar, StringComparison.Ordinal))
            .Where(f => f.Path != RagdollFile)
            .OrderBy(f => f.Path, StringComparer.Ordinal)
            .Select(f => $"{f.Path}\t{f.Length}\t{f.Ticks}\n");
        return Hash(string.Concat(lines))[..16];
    }

    // The renderer part of every render id and catalog name: the scripts and the data together.
    public static string RendererKey(string scripts, string data) => Hash(scripts + "\n" + data)[..12];

    // Every file that shapes what a script makes: the script, the modules beside it that it imports, theirs in turn, and
    // the scripts and lists they name (a name in quotes: "optimize.mjs", "machines.json"), the optimisation step's pinned
    // modules when one of its scripts is among them, and the Ekur commit. Found by reading the files, so a new module is
    // covered once it is used. Their paths from the script's folder, in order.
    public static IReadOnlyList<string> ScriptFiles(string script)
    {
        const string optimize = "optimize";
        if (!File.Exists(script)) return [];
        var folder = Path.GetDirectoryName(Path.GetFullPath(script))!;
        var found = new SortedSet<string>(StringComparer.Ordinal);
        var left = new Queue<string>([Path.GetFileName(script), "ekur.version"]);
        while (left.TryDequeue(out var file))
        {
            var path = Path.Combine(folder, file);
            if (!File.Exists(path) || !found.Add(file)) continue;
            var python = file.EndsWith(".py", StringComparison.Ordinal);
            if (!python && !file.EndsWith(".mjs", StringComparison.Ordinal)) continue;
            var text = File.ReadAllText(path);
            var names = QuotedFile().Matches(text).Select(m => m.Groups["name"].Value);
            if (python) names = names.Concat(PythonImport().Matches(text).SelectMany(m => ModulesOf(m.Groups["names"].Value)));
            else left.Enqueue(Path.Combine(optimize, "package-lock.json"));
            foreach (var name in names)
            {
                left.Enqueue(name);
                left.Enqueue(Path.Combine(optimize, name));
            }
        }
        return [.. found];
    }

    // "a, b as c" -> a.py, b.py
    private static IEnumerable<string> ModulesOf(string names) => names.Split(',').Select(n => n.Trim().Split(' ')[0] + ".py");

    // import a, b as c    from a import b
    [GeneratedRegex(@"^[ \t]*(?:from[ \t]+(?<names>\w+)[ \t]+import\b|import[ \t]+(?<names>\w[\w \t,]*))", RegexOptions.Multiline | RegexOptions.ExplicitCapture, 1000)]
    private static partial Regex PythonImport();

    // "machines.json"    './pack.mjs'
    [GeneratedRegex("""["'](?:\./)?(?<name>[\w-]+\.(?:py|mjs|json))["']""", RegexOptions.ExplicitCapture, 1000)]
    private static partial Regex QuotedFile();

    private static string Hash(string text) => Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(text)));

    public static Generation? Recorded(string cacheDirectory)
    {
        try { return JsonSerializer.Deserialize<Generation>(File.ReadAllText(Path.Combine(cacheDirectory, MarkerName))); }
        catch (Exception e) when (e is IOException or JsonException or UnauthorizedAccessException) { return null; }
    }

    // Deletes what the current generation can no longer use, then records it: the renders, bakes and catalogs when
    // the renderer or the data changed (or nothing was recorded), the imported cores too when the data changed (their
    // keys do not cover the scripts, so a new renderer keeps them). Returns how many files went.
    public static int Apply(string cacheDirectory, Generation current)
    {
        var recorded = Recorded(cacheDirectory);
        if (recorded == current) return 0;
        var dropImports = recorded is not null && recorded.Data != current.Data;
        var dropped = 0;
        foreach (var file in Directory.EnumerateFiles(cacheDirectory))
        {
            if (Path.GetFileName(file) == MarkerName) continue;
            File.Delete(file);
            dropped++;
        }
        foreach (var directory in Directory.EnumerateDirectories(cacheDirectory))
        {
            var name = Path.GetFileName(directory);
            if (name is "lost+found" or CourtsFolder or MatchesFolder || (name == "imports" && !dropImports)) continue;
            dropped += Empty(directory);
        }
        Record(cacheDirectory, current);
        return dropped;
    }

    // The same for the courts, by the court renderer and the game data: a changed court script (or Ekur, or data)
    // drops every court at once, and a changed Spartan script none. Returns how many files went.
    public static int ApplyCourts(string cacheDirectory, Generation current)
    {
        var folder = Path.Combine(cacheDirectory, CourtsFolder);
        Directory.CreateDirectory(folder);
        if (Recorded(folder) == current) return 0;
        var dropped = 0;
        foreach (var file in Directory.EnumerateFiles(folder))
        {
            if (Path.GetFileName(file) == MarkerName) continue;
            File.Delete(file);
            dropped++;
        }
        Record(folder, current);
        return dropped;
    }

    private static void Record(string directory, Generation current)
    {
        var marker = Path.Combine(directory, MarkerName);
        File.WriteAllText(marker + ".partial", JsonSerializer.Serialize(current));
        File.Move(marker + ".partial", marker, overwrite: true);
    }

    // After a warm that opened every core in Cores: each one's import under the current key was written or touched since
    // the service started, so its other imports (<core>-<key>.blend, the name spartan.py gives them) were saved under keys
    // no longer in use (another Blender, Ekur or data). Only cores that were warmed, and only when the warm left a current
    // import: an import of a core outside Cores (a helmet donor) is the sweep's. Returns how many went.
    public static int DropStaleImports(string cacheDirectory, DateTime startedUtc, IEnumerable<string> cores)
    {
        var imports = Path.Combine(cacheDirectory, "imports");
        if (!Directory.Exists(imports)) return 0;
        var files = Directory.EnumerateFiles(imports).Select(Path.GetFileName).OfType<string>().ToList();
        var dropped = 0;
        foreach (var core in cores)
        {
            var pattern = new Regex("^" + Regex.Escape(ImportSlug(core)) + "-[0-9a-f]{16}\\.blend$", RegexOptions.None, TimeSpan.FromSeconds(1));
            var mine = files.Where(name => pattern.IsMatch(name)).Select(name => Path.Combine(imports, name)).ToList();
            if (!mine.Exists(path => File.GetLastWriteTimeUtc(path) >= startedUtc)) continue;
            foreach (var stale in mine.Where(path => File.GetLastWriteTimeUtc(path) < startedUtc))
            {
                File.Delete(stale);
                dropped++;
            }
        }
        return dropped;
    }

    // A core's name as spartan.py's cached_import writes it: lower case, runs of other characters as one hyphen.
    public static string ImportSlug(string core)
        => Regex.Replace(core.ToLowerInvariant(), "[^a-z0-9]+", "-", RegexOptions.None, TimeSpan.FromSeconds(1)).Trim('-');

    private static int Empty(string directory)
    {
        var files = Directory.EnumerateFiles(directory, "*", SearchOption.AllDirectories).Count();
        foreach (var file in Directory.EnumerateFiles(directory)) File.Delete(file);
        foreach (var sub in Directory.EnumerateDirectories(directory)) Directory.Delete(sub, true);
        return files;
    }
}
