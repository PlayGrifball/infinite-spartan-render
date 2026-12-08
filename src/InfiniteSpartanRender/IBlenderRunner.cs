using System.Diagnostics;
using System.Text.Json;
using Microsoft.Extensions.Options;

namespace InfiniteSpartanRender;

public interface IBlenderRunner
{
    // Writes the render (or model) for the loadout to outputPath, or throws with Blender's last output.
    Task RunAsync(Loadout loadout, string outputPath, CancellationToken cancellationToken);

    // A picture, and the same pose in the other framing (body or head) to otherFramingPath when it can be drawn: one
    // run spares the other picture's job Blender's start, the import and the materials. A runner that cannot draws only
    // the picture asked for.
    Task RunAsync(Loadout loadout, string outputPath, string? otherFramingPath, CancellationToken cancellationToken)
        => RunAsync(loadout, outputPath, cancellationToken);
}

public sealed class RenderOptions
{
    public string BlenderPath { get; set; } = "/opt/blender/blender";
    public string ScriptPath { get; set; } = "/app/blender/spartan.py";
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
    public int MaxConcurrentJobs { get; set; } = 1;
    public int MaxQueued { get; set; } = 20;
    // Callers that send their key in X-Api-Key are named in the telemetry; a key that matches none is refused (401), no key is allowed.
    public List<CallerKey> ApiKeys { get; set; } = [];
    public int SubmitsPerMinute { get; set; } = 60;
    public int CacheDays { get; set; } = 30;
    public int TimeoutSeconds { get; set; } = 1800;
    // Import every core in the background at startup and daily, so no request waits for a first import.
    public bool WarmImports { get; set; } = true;
    public string[] Cores { get; set; } = ["Mark VII", "Mark V [B]", "Yoroi", "Eaglestrike", "Rakshasa", "Chimera", "Mirage IIC", "HAZMAT", "Mark IV"];
}

public sealed class BlenderRunner(IOptions<RenderOptions> options, GameData data) : IBlenderRunner
{
    // Blender's Python ignores PYTHON* variables unless told otherwise; with them, PYTHONPYCACHEPREFIX can move the
    // bytecode off a read-only root instead of each import trying to mkdir __pycache__ beside the add-on.
    public static string[] Arguments(string scriptPath, string loadoutPath, string outputPath, string? otherFramingPath = null) =>
        otherFramingPath is null
            ? ["-b", "--factory-startup", "--python-use-system-env", "--python", scriptPath, "--", loadoutPath, outputPath]
            : ["-b", "--factory-startup", "--python-use-system-env", "--python", scriptPath, "--", loadoutPath, outputPath, otherFramingPath];

    public Task RunAsync(Loadout loadout, string outputPath, CancellationToken cancellationToken)
        => RunAsync(loadout, outputPath, null, cancellationToken);

    public async Task RunAsync(Loadout loadout, string outputPath, string? otherFramingPath, CancellationToken cancellationToken)
    {
        var o = options.Value;
        var work = Path.Combine(o.WorkDirectory, Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(work);
        try
        {
            var loadoutPath = Path.Combine(work, "loadout.json");
            await File.WriteAllTextAsync(loadoutPath, JsonSerializer.Serialize(loadout), cancellationToken);

            var start = new ProcessStartInfo(o.BlenderPath)
            {
                RedirectStandardOutput = true,
                RedirectStandardError = true,
            };
            foreach (var arg in Arguments(o.ScriptPath, loadoutPath, outputPath, otherFramingPath))
                start.ArgumentList.Add(arg);
            start.Environment["HOME"] = work;
            start.Environment["ISR_DATA"] = o.DataDirectory;
            start.Environment["ISR_WEAPONS"] = o.WeaponsPath;
            start.Environment["ISR_POSES"] = o.PosesPath;
            start.Environment["ISR_BODIES"] = o.BodiesPath;
            start.Environment["ISR_IMPORT_CACHE"] = Path.Combine(o.CacheDirectory, "imports");
            start.Environment["ISR_BAKE_CACHE"] = Path.Combine(o.CacheDirectory, "bakes");
            start.Environment["ISR_DATA_VERSION"] = data.Version;

            using var process = Process.Start(start) ?? throw new InvalidOperationException("Blender did not start");
            var tail = new Queue<string>();
            var span = Activity.Current;
            // The picture asked for is written once its render phase ends (the other framing's are other_*)
            var drawn = false;
            void Keep(string? line)
            {
                if (line is null) return;
                if (PhaseTiming.TryParse(line, out var phase, out var seconds))
                {
                    RenderTelemetry.PhaseDuration.Record(seconds, new KeyValuePair<string, object?>("phase", phase), new KeyValuePair<string, object?>("output", loadout.Output));
                    span?.AddEvent(new ActivityEvent($"phase {phase}", tags: new ActivityTagsCollection { ["seconds"] = seconds }));
                    if (phase == "render") lock (tail) drawn = true;
                    return;
                }
                lock (tail) { tail.Enqueue(line); if (tail.Count > 30) tail.Dequeue(); }
            }
            process.OutputDataReceived += (_, e) => Keep(e.Data);
            process.ErrorDataReceived += (_, e) => Keep(e.Data);
            process.BeginOutputReadLine();
            process.BeginErrorReadLine();

            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            var limit = TimeoutFor(o.TimeoutSeconds, otherFramingPath);
            timeout.CancelAfter(TimeSpan.FromSeconds(limit));
            try
            {
                await process.WaitForExitAsync(timeout.Token);
            }
            catch (OperationCanceledException)
            {
                process.Kill(entireProcessTree: true);
                if (cancellationToken.IsCancellationRequested) throw;
                throw new TimeoutException($"Blender did not finish in {limit} seconds");
            }

            bool pictureDone;
            string text;
            lock (tail) (pictureDone, text) = (drawn, string.Join('\n', tail));
            CheckExit(process.ExitCode, outputPath, otherFramingPath, pictureDone, text);
        }
        finally
        {
            try { Directory.Delete(work, recursive: true); }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
        }
    }

    // A run that draws the other framing too draws two pictures
    private static int TimeoutFor(int seconds, string? otherFramingPath) => otherFramingPath is null ? seconds : 2 * seconds;

    // Throws unless the picture asked for was written. Blender dying on the other framing, after the picture asked for
    // was drawn, leaves that picture standing: the other framing's half-written file goes, and its own job draws it.
    private static void CheckExit(int exitCode, string outputPath, string? otherFramingPath, bool pictureDone, string tail)
    {
        if (exitCode != 0 && otherFramingPath is not null && pictureDone && File.Exists(outputPath))
        {
            File.Delete(otherFramingPath);
            return;
        }
        if (exitCode != 0 || !File.Exists(outputPath))
            throw new InvalidOperationException($"Blender exited with {exitCode}: {tail}");
    }
}
