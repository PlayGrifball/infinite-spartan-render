using System.Diagnostics;
using System.Text.Json;
using Microsoft.Extensions.Options;

namespace InfiniteSpartanRender;

public interface IBlenderRunner
{
    // Writes the render (or model) for the loadout to outputPath, or throws with Blender's last output.
    Task RunAsync(Loadout loadout, string outputPath, CancellationToken cancellationToken);

    // A picture, and more of its set's pictures (name to file: head or body, the same pose's other framing; neutral-body
    // and neutral-head, the unarmed neutral pose's, for an armed picture) as far as they can be drawn: one run spares their
    // jobs Blender's start, the import and the materials. A model's more file is lite, its light model. A runner that
    // cannot draws only the picture asked for.
    Task RunAsync(Loadout loadout, string outputPath, IReadOnlyDictionary<string, string>? morePictures, CancellationToken cancellationToken)
        => RunAsync(loadout, outputPath, cancellationToken);

    // Writes the game's own clips for a weapon class to outputPath (an animation-only GLB). A runner that exports no
    // animations throws.
    Task RunAnimationsAsync(AnimationsJob animations, string outputPath, CancellationToken cancellationToken)
        => throw new NotSupportedException("This runner exports no animations.");

    // Writes an object's model (a GLB; "ball": GET /objects/ball, "thruster": GET /objects/thruster) to outputPath. A runner
    // that exports none throws.
    Task RunObjectAsync(string name, string outputPath, CancellationToken cancellationToken)
        => throw new NotSupportedException($"This runner exports no {name}.");
    // Writes the court of the job's map file to outputPath (a GLB) and answers what it placed; throws
    // CourtRefusedException when the map can never give one, and CourtFailedException when the export failed for a
    // reason the caller is told (the data folder, the time it took). A runner that exports no courts throws.
    Task<CourtCounts> RunCourtAsync(CourtJob court, string outputPath, CancellationToken cancellationToken)
        => throw new NotSupportedException("This runner exports no courts.");

    // Writes a whole match to outputPath (a .blend) from the job's folder and the map's Blender file. A runner that makes
    // none throws.
    Task RunMatchAsync(MatchJob match, string outputPath, CancellationToken cancellationToken)
        => throw new NotSupportedException("This runner makes no matches.");
}

public sealed class RenderOptions
{
    public string BlenderPath { get; set; } = "/opt/blender/blender";
    public string ScriptPath { get; set; } = "/app/blender/spartan.py";
    // Exports the game's own clips for a weapon class (GET /spartan-animations/{weaponClass}); vecmath.py beside it joins it.
    public string AnimationsScriptPath { get; set; } = "/app/blender/playerclips.py";
    // Exports a Forge map's court (POST /courts); forge.py and rig.py beside it join it.
    public string CourtScriptPath { get; set; } = "/app/blender/court.py";
    public string CacheDirectory { get; set; } = "/cache";
    public string DataDirectory { get; set; } = "/data";
    public string EkurAssets { get; set; } = "/opt/ekur/assets";
    // The weapons a stance can hold: name, model file, Halo weapon core type, the action pose weaponTagIds that mean it, its stylelists.
    public string WeaponsPath { get; set; } = "/app/blender/weapons.json";
    // The poses an all-poses model carries: title, stance id and the weaponTagId each holds.
    public string PosesPath { get; set; } = "/app/blender/poses.json";
    // Each core's body types and prosthetics: the pieces its theme puts in place of the base body.
    public string BodiesPath { get; set; } = "/app/blender/bodies.json";
    public string WorkDirectory { get; set; } = "/tmp/render";
    // What bakes textures and draws the still pictures: "auto" (the graphics card when the container has one, else the CPU; a run
    // that dies on the card is made again on the CPU), "gpu" (an error without one) or "cpu". gpubake.py reads it.
    public string Device { get; set; } = RenderDevice.Auto;
    public int MaxConcurrentJobs { get; set; } = 1;
    public int MaxQueued { get; set; } = 20;
    // Callers that send their key in X-Api-Key are named in the telemetry; a key that matches none is refused (401), no key is allowed.
    public List<CallerKey> ApiKeys { get; set; } = [];
    public int SubmitsPerMinute { get; set; } = 60;
    public int CacheDays { get; set; } = 30;
    public int TimeoutSeconds { get; set; } = 1800;
    // Court exports (POST /courts). One export is kept within what a whole Forge map needs: the largest radius asked
    // for by number (engine units), the map's objects to place, the pictures baked for them and those pictures' pixels
    // together (in millions), and the time one export may take. A court beyond any of them fails with the reason; one
    // the map itself is too much for is not exported again when asked again, one that ran out of time is.
    public double CourtMaxRadius { get; set; } = CourtRequest.DefaultMaxRadius;
    public int CourtMaxObjects { get; set; } = 10000;
    public int CourtMaxPictures { get; set; } = 1000;
    public int CourtMaxMegapixels { get; set; } = 512;
    public int CourtTimeoutSeconds { get; set; } = 1800;
    // Courts waiting for a slot (the one being exported is not counted): a court takes a minute or more, so only a
    // few may stand in the renders' way. And the maps being read from their requests at once: each is held in
    // memory, up to three times its size, until it is written to the work folder.
    public int CourtMaxQueued { get; set; } = 2;
    public int CourtMaxUploads { get; set; } = 2;
    // Matches as Blender files (POST /matches): the scripts (match.py, pack.py and the recorder built from Grif's replay,
    // record.mjs) and the Node that runs the recorder; how much one may be posted as, how many may wait, how long each of its
    // steps may take; and how long, and how many, finished files are kept (each is most of a GB).
    public string MatchScripts { get; set; } = "/app/blender/theater";
    public string NodePath { get; set; } = "node";
    public long MatchMaxBytes { get; set; } = 1024L * 1024 * 1024;
    public int MatchMaxQueued { get; set; } = 2;
    public int MatchTimeoutSeconds { get; set; } = 1800;
    public int MatchDays { get; set; } = 7;
    public int MatchMaxKept { get; set; } = 8;
    // The machine's own memory, in MB (0: do not look). A match starts once it has MatchNeedsMemoryMb left, looking every MatchLooksSeconds and
    // giving up after MatchWaitsMinutes; any run of Blender or Node is stopped when less than StopBelowMemoryMb is left.
    public int MatchNeedsMemoryMb { get; set; } = 9000;
    public int MatchLooksSeconds { get; set; } = 30;
    public int MatchWaitsMinutes { get; set; } = 60;
    public int StopBelowMemoryMb { get; set; } = 1536;
    public string MemoryInfoPath { get; set; } = "/proc/meminfo";
    // Import every core in the background at startup and daily, so no request waits for a first import.
    public bool WarmImports { get; set; } = true;
    public string[] Cores { get; set; } = ["Mark VII", "Mark V [B]", "Yoroi", "Eaglestrike", "Rakshasa", "Chimera", "Mirage IIC", "HAZMAT", "Mark IV"];
}

// The values of Render:Device
public static class RenderDevice
{
    public const string Auto = "auto";
    public const string Gpu = "gpu";
    public const string Cpu = "cpu";

    // The setting as gpubake.py reads it; empty is auto, anything unknown an error at startup rather than in each render
    public static string Parse(string? value) => value?.Trim().ToLowerInvariant() switch
    {
        null or "" or Auto => Auto,
        Gpu => Gpu,
        Cpu => Cpu,
        _ => throw new InvalidOperationException($"Render:Device is '{value}': auto, gpu or cpu"),
    };
}

public sealed class BlenderRunner(IOptions<RenderOptions> options, GameData data, ILogger<BlenderRunner>? logger = null) : IBlenderRunner
{
    // Blender's Python ignores PYTHON* variables unless told otherwise; with them, PYTHONPYCACHEPREFIX can move the
    // bytecode off a read-only root instead of each import trying to mkdir __pycache__ beside the add-on.
    public static string[] Arguments(string scriptPath, string loadoutPath, string outputPath, IReadOnlyDictionary<string, string>? morePictures = null) =>
        ["-b", "--factory-startup", "--python-use-system-env", "--python", scriptPath, "--", loadoutPath, outputPath,
            .. (morePictures ?? new Dictionary<string, string>()).OrderBy(p => p.Key, StringComparer.Ordinal).Select(p => $"{p.Key}={p.Value}")];

    public Task RunAsync(Loadout loadout, string outputPath, CancellationToken cancellationToken)
        => RunAsync(loadout, outputPath, null, cancellationToken);

    public Task RunAsync(Loadout loadout, string outputPath, IReadOnlyDictionary<string, string>? morePictures, CancellationToken cancellationToken)
        => RunBlenderAsync(options.Value.ScriptPath, "loadout.json", JsonSerializer.Serialize(loadout), outputPath, morePictures, loadout.Output, null, options.Value.TimeoutSeconds, cancellationToken);

    public async Task<CourtCounts> RunCourtAsync(CourtJob court, string outputPath, CancellationToken cancellationToken)
    {
        var said = new CourtLines();
        var seconds = Math.Max(1, options.Value.CourtTimeoutSeconds);
        try
        {
            await RunBlenderAsync(options.Value.CourtScriptPath, "court.json", JsonSerializer.Serialize(court), outputPath, null, "court", said.Read, seconds, cancellationToken);
        }
        catch (InvalidOperationException) when (said.Refused is { } reason)
        {
            throw new CourtRefusedException(reason);
        }
        catch (InvalidOperationException) when (said.Failed is { } reason)
        {
            throw new CourtFailedException(reason);
        }
        catch (TimeoutException e)
        {
            // A hung Blender or a loaded machine, as far as anyone knows: a failure, which may be asked again
            throw new CourtFailedException(CourtFailedException.TookTooLong(seconds, court.Radius is null), e);
        }
        var counts = said.Counts ?? throw new InvalidOperationException("Blender wrote a court without saying what it placed");
        return counts with { Extent = said.Extent };
    }

    // What court.py says besides its phases: why it refused or failed, that it took the whole map, or what it placed
    // (written by Blender's output threads).
    private sealed class CourtLines
    {
        private readonly Lock _lock = new();
        private CourtCounts? _counts;
        private string? _refused;
        private string? _failed;
        private double? _extent;

        public CourtCounts? Counts { get { lock (_lock) return _counts; } }

        public string? Refused { get { lock (_lock) return _refused; } }

        public string? Failed { get { lock (_lock) return _failed; } }

        public double? Extent { get { lock (_lock) return _extent; } }

        public void Read(string line)
        {
            lock (_lock)
            {
                if (line.StartsWith(CourtRefusedException.Prefix, StringComparison.Ordinal)) _refused = line[CourtRefusedException.Prefix.Length..].Trim();
                else if (line.StartsWith(CourtFailedException.Prefix, StringComparison.Ordinal)) _failed = line[CourtFailedException.Prefix.Length..].Trim();
                else if (CourtCounts.ParseExtent(line) is { } extent) _extent = extent;
                else if (CourtCounts.Parse(line) is { } counts) _counts = counts;
            }
        }
    }

    public Task RunAnimationsAsync(AnimationsJob animations, string outputPath, CancellationToken cancellationToken)
        => RunBlenderAsync(options.Value.AnimationsScriptPath, "animations.json", JsonSerializer.Serialize(animations), outputPath, null, "animations", null, options.Value.TimeoutSeconds, cancellationToken);

    // The court script told to export one object alone: its own model, at the origin
    public Task RunObjectAsync(string name, string outputPath, CancellationToken cancellationToken)
        => RunBlenderAsync(options.Value.CourtScriptPath, $"{name}.json", JsonSerializer.Serialize(new { Object = name }), outputPath, null, name, null, Math.Max(1, options.Value.CourtTimeoutSeconds), cancellationToken);

    // A match in three steps, each run in its folder: what it is made of (its movement by the site's own replay scene, in Node), the movement as the
    // control rig has it, and all of it built into the map's file. On the device of the settings alone: only the lake's bed is drawn.
    public async Task RunMatchAsync(MatchJob match, string outputPath, CancellationToken cancellationToken)
    {
        var o = options.Value;
        var (folder, blend) = match;
        var rig = Path.Combine(o.EkurAssets, "purp.blend");
        Task Step(string program, string made, params string[] arguments)
            => RunProcessAsync(program, _ => arguments, made, null, "match", null, Math.Max(1, o.MatchTimeoutSeconds), RenderDevice.Parse(o.Device), cancellationToken, folder);
        await Step(o.NodePath, Path.Combine(folder, "match.json"), Path.Combine(o.MatchScripts, "record.mjs"));
        string[] blender = ["-b", "--factory-startup", "--python-use-system-env", "--enable-autoexec"];
        string[] Script(string name) => ["--python-exit-code", "3", "--python", Path.Combine(o.MatchScripts, name), "--", rig];
        await Step(o.BlenderPath, Path.Combine(folder, "movement.npz"), [.. blender, .. Script("pack.py")]);
        await Step(o.BlenderPath, outputPath, [.. blender, blend, .. Script("match.py"), outputPath]);
    }

    // One Blender run of a script: the job (a loadout, a court, or what animations to export) is written to a file in a work
    // folder of its own, and the script writes outputPath. `output` labels its phases; `said` is given every line that is not a phase.
    // On "auto", a run that died with a graphics card in use is made once more on the CPU: a driver can take Blender down,
    // which no script can catch.
    private async Task RunBlenderAsync(string scriptPath, string jobFile, string job, string outputPath, IReadOnlyDictionary<string, string>? morePictures,
        string output, Action<string>? said, int timeoutSeconds, CancellationToken cancellationToken)
    {
        var device = RenderDevice.Parse(options.Value.Device);
        var card = new CardLines(said);
        try
        {
            await RunOnceAsync(scriptPath, jobFile, job, outputPath, morePictures, output, card.Read, timeoutSeconds, device, cancellationToken);
        }
        catch (InvalidOperationException) when (device == RenderDevice.Auto && card.MayHaveKilledIt)
        {
            await RunOnceAsync(scriptPath, jobFile, job, outputPath, morePictures, output, said, timeoutSeconds, RenderDevice.Cpu, cancellationToken);
        }
    }

    // What a run says of the graphics card (written by Blender's output threads), and passes on to `said`
    private sealed class CardLines(Action<string>? said)
    {
        private volatile bool _used;
        private volatile bool _explained;

        // It was in use, and the script itself gave no reason to stop (the CPU would give the same one)
        public bool MayHaveKilledIt => _used && !_explained;

        public void Read(string line)
        {
            if (line.StartsWith("ISR_GPU ", StringComparison.Ordinal)) _used = true;
            if (line.StartsWith(CourtRefusedException.Prefix, StringComparison.Ordinal) || line.StartsWith(CourtFailedException.Prefix, StringComparison.Ordinal)) _explained = true;
            said?.Invoke(line);
        }
    }

    private Task RunOnceAsync(string scriptPath, string jobFile, string job, string outputPath, IReadOnlyDictionary<string, string>? morePictures,
        string output, Action<string>? said, int timeoutSeconds, string device, CancellationToken cancellationToken)
        => RunProcessAsync(options.Value.BlenderPath, work =>
        {
            var loadoutPath = Path.Combine(work, jobFile);
            File.WriteAllText(loadoutPath, job);
            return Arguments(scriptPath, loadoutPath, outputPath, morePictures);
        }, outputPath, morePictures, output, said, timeoutSeconds, device, cancellationToken);

    // Runs a program, which has to write outputPath, in a work folder of its own (its HOME), which `arguments` may put files in;
    // it is started in `folder`, or where the service is.
    private async Task RunProcessAsync(string program, Func<string, IEnumerable<string>> arguments, string outputPath, IReadOnlyDictionary<string, string>? morePictures,
        string output, Action<string>? said, int timeoutSeconds, string device, CancellationToken cancellationToken, string? folder = null)
    {
        var o = options.Value;
        var work = Path.Combine(o.WorkDirectory, Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(work);
        try
        {
            var start = new ProcessStartInfo(program)
            {
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                WorkingDirectory = folder ?? "",
            };
            foreach (var arg in arguments(work))
                start.ArgumentList.Add(arg);
            start.Environment["HOME"] = work;
            start.Environment["ISR_DATA"] = o.DataDirectory;
            start.Environment["ISR_DEVICE"] = device;
            // The graphics driver keeps each shader it makes here: made anew in each run, they take longer than the bakes
            start.Environment["MESA_SHADER_CACHE_DIR"] = Path.Combine(o.CacheDirectory, "shaders");
            start.Environment["ISR_WEAPONS"] = o.WeaponsPath;
            start.Environment["ISR_POSES"] = o.PosesPath;
            start.Environment["ISR_BODIES"] = o.BodiesPath;
            start.Environment["ISR_IMPORT_CACHE"] = Path.Combine(o.CacheDirectory, "imports");
            start.Environment["ISR_BAKE_CACHE"] = Path.Combine(o.CacheDirectory, "bakes");
            // The courts' own folder: what court.py keeps between exports goes with the courts when their scripts change
            start.Environment["ISR_COURT_CACHE"] = Path.Combine(o.CacheDirectory, CacheGeneration.CourtsFolder);
            start.Environment["ISR_DATA_VERSION"] = data.Version;

            using var process = Process.Start(start) ?? throw new InvalidOperationException("Blender did not start");
            var tail = new Queue<string>();
            var report = new RunReport(output, Activity.Current, logger ?? Microsoft.Extensions.Logging.Abstractions.NullLogger<BlenderRunner>.Instance);
            // The run gets one picture's time; the more pictures theirs once the picture asked for is drawn
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            timeout.CancelAfter(TimeSpan.FromSeconds(timeoutSeconds));
            var run = new RunState(morePictures, report, said, () => ExtendFor(timeout, timeoutSeconds * (morePictures?.Count ?? 0)));
            process.OutputDataReceived += (_, e) => run.Read(e.Data);
            process.ErrorDataReceived += (_, e) => run.Read(e.Data);
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();
            GoesFirst(process);
            using var low = CancellationTokenSource.CreateLinkedTokenSource(timeout.Token);
            using var looking = new Timer(_ => { if (MachineMemory.Below(o.StopBelowMemoryMb, o.MemoryInfoPath)) CancelQuietly(low); }, null, LookEvery, LookEvery);

            try
            {
                await process.WaitForExitAsync(low.Token);
            }
            catch (OperationCanceledException)
            {
                process.Kill(entireProcessTree: true);
                if (!timeout.IsCancellationRequested)
                {
                    report.Tell("was stopped: the machine ran low on memory");
                    throw new CourtFailedException(MachineMemory.RanLow);
                }
                report.Tell("was stopped");
                if (cancellationToken.IsCancellationRequested) throw;
                // Blender hung on a more picture, after the picture asked for: that picture stands
                if (run.Stands(outputPath)) return;
                throw new TimeoutException($"Blender did not finish in time ({timeoutSeconds} seconds a picture)");
            }

            report.Tell($"exited with {process.ExitCode}");
            if (process.ExitCode == 0 && File.Exists(outputPath)) return;
            // Blender died on a more picture, after the picture asked for: that picture stands
            if (process.ExitCode != 0 && run.Stands(outputPath)) return;
            throw new InvalidOperationException($"Blender exited with {process.ExitCode}: {run.TailText()}");
        }
        finally
        {
            try { Directory.Delete(work, recursive: true); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }

    // Memory can go in seconds
    private static readonly TimeSpan LookEvery = TimeSpan.FromSeconds(1);

    private static void CancelQuietly(CancellationTokenSource source)
    {
        try { source.Cancel(); }
        catch (ObjectDisposedException) { }
    }

    // Should the machine run out all the same, this is what the system ends, not another program on it
    private static void GoesFirst(Process process)
    {
        try { File.WriteAllText($"/proc/{process.Id}/oom_score_adj", "1000"); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or InvalidOperationException) { }
    }

    private static void ExtendFor(CancellationTokenSource timeout, int seconds)
    {
        try { if (seconds > 0) timeout.CancelAfter(TimeSpan.FromSeconds(seconds)); }
        catch (ObjectDisposedException) { }
    }

    // What a run's output says (written by Blender's output threads, read after it ends): whether the picture asked for
    // was drawn (its render phase ended; the more pictures' are other_*) or the model written (its export phase ended; its
    // light model's is lite), which more pictures were (ISR_DRAWN name), and the last lines, for a failure's message.
    private sealed class RunState(IReadOnlyDictionary<string, string>? morePictures, RunReport report, Action<string>? said, Action pictureDrawn)
    {
        private readonly Lock _lock = new();
        private readonly Queue<string> _tail = new();
        private readonly HashSet<string> _drawnMore = [];
        private bool _drawn;

        // A phase is timed (the picture asked for is drawn when its render ends), a more picture drawn is noted, any
        // other line is kept for a failure's message
        public void Read(string? line)
        {
            if (line is null) return;
            if (BakeTiming.Parse(line) is { } bake)
            {
                report.Bake(bake);
                return;
            }
            if (PhaseTiming.TryParse(line, out var phase, out var seconds, out var memory))
            {
                report.Phase(phase, seconds, memory);
                if (phase is not ("render" or "export")) return;
                lock (_lock) _drawn = true;
                pictureDrawn();
                return;
            }
            said?.Invoke(line);
            lock (_lock)
            {
                if (line.StartsWith("ISR_DRAWN ", StringComparison.Ordinal)) _drawnMore.Add(line["ISR_DRAWN ".Length..].Trim());
                else { _tail.Enqueue(line); if (_tail.Count > 30) _tail.Dequeue(); }
            }
        }

        public string TailText() { lock (_lock) return string.Join('\n', _tail); }

        // After Blender died or hung: the picture asked for stands when it was drawn and more pictures were asked for.
        // The more pictures not drawn go (one may be half written): their jobs draw them.
        public bool Stands(string outputPath)
        {
            lock (_lock)
            {
                if (!_drawn || morePictures is not { Count: > 0 } || !File.Exists(outputPath)) return false;
                foreach (var (name, path) in morePictures)
                    if (!_drawnMore.Contains(name)) File.Delete(path);
                return true;
            }
        }
    }
}
