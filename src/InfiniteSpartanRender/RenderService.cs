using System.Collections.Concurrent;
using System.Diagnostics;
using Microsoft.Extensions.Options;

namespace InfiniteSpartanRender;

public enum JobState { Queued, Running, Done, Failed }

public sealed record JobStatus(string Id, JobState State, string? Error, DateTimeOffset At);

// A job waiting for a slot, with the request that asked for it: its span is the render span's parent, and Caller is the
// name of the API key the request carried (null: none), so the render shows in the caller's trace and metrics.
// What waits in the queue for a slot: a render (QueuedJob), a court export (QueuedCourt) or an animation export
// (QueuedAnimations). One set of slots for all three, so no two of them ever run at once, and one queue that orders
// them by class (WorkQueue).
public abstract record QueuedWork(string Id, ActivityContext Parent, string? Caller);

public sealed record QueuedJob(string Id, Loadout Loadout, ActivityContext Parent, string? Caller) : QueuedWork(Id, Parent, Caller);

public sealed partial class RenderService(IBlenderRunner runner, IOptions<RenderOptions> options, CatalogService catalog, GameData data, ILogger<RenderService> logger) : BackgroundService
{
    // What clients see of a failure; Blender's own output goes to the log only.
    public const string FailureMessage = "The render failed; ask again, and report it if it keeps failing.";

    // The jobs waiting for a slot. A freed slot takes an animation file first, then a Spartan a person asked for, then
    // a court, then any other Spartan; at most MaxQueued renders and animation files wait, and CourtMaxQueued courts.
    private readonly WorkQueue _work = new();
    private readonly ConcurrentDictionary<string, JobStatus> _jobs = new();

    public int QueueDepth => _work.Count;

    private int MostRenders => Math.Max(1, options.Value.MaxQueued);

    private string PathFor(string id, string output) => Path.Combine(options.Value.CacheDirectory, $"{id}.{output}");

    public string CachedPath(string id, string output) => PathFor(id, output);

    // A model's phone copy, beside it (blender/post.py phone_path): x.glb -> x.phone.glb, a run's x.partial.glb -> x.partial.phone.glb
    public static string PhonePath(string path) => Path.ChangeExtension(path, ".phone.glb");

    // A run's phone copy, put beside its model's final file before the model is (a model in the cache has its copy beside
    // it, when one was made); or, when the model is not kept, removed.
    private static void KeepPhone(string partial, string final, bool keep)
    {
        var made = PhonePath(partial);
        if (!File.Exists(made)) return;
        if (keep) File.Move(made, PhonePath(final), overwrite: true);
        else File.Delete(made);
    }

    // When this process started: an imported core the warm has not touched since was saved under a key no longer in use.
    private readonly DateTime _started = DateTime.UtcNow;

    // The Blender scripts and the Ekur they run (its commit, which the image writes next to them) are the renderer, and
    // the game data (its files' paths, sizes and times, CacheGeneration.DataVersion) joins them: any change to either
    // changes every id, so old files are never served. Read once, at startup; a failed read is retried on the next use.
    private readonly Lazy<CacheGeneration.Generation> _generation = new(() =>
    {
        var version = data.Version;
        var script = options.Value.ScriptPath;
        var folder = Path.GetDirectoryName(script) ?? "";
        var renderer = File.Exists(script) ? CacheGeneration.RendererKey(FilesHash(script, Path.Combine(folder, "rig.py"), Path.Combine(folder, "floss.py"), Path.Combine(folder, "clips.py"), Path.Combine(folder, "lite.py"), Path.Combine(folder, "fparms.py"), Path.Combine(folder, "firstperson.py"), Path.Combine(folder, "gameplay.py"), Path.Combine(folder, "vecmath.py"), Path.Combine(folder, "post.py"), Path.Combine(folder, "coating.py"), Path.Combine(folder, "optimize", "spartan.mjs"), Path.Combine(folder, "optimize", "extensions.mjs"), Path.Combine(folder, "optimize", "phone.mjs"), Path.Combine(folder, "optimize", "pictures.mjs"), Path.Combine(folder, "optimize", "pack.mjs"), Path.Combine(folder, "optimize", "optimize.mjs"), Path.Combine(folder, "optimize", "package-lock.json"), Path.Combine(folder, "ekur.version"), options.Value.BodiesPath), version) : "";
        return new(renderer, version);
    }, LazyThreadSafetyMode.PublicationOnly);

    public Catalog Catalog() => catalog.Get(_generation.Value.Renderer);

    // A model with extra poses names its clips after the poses and holds their weapons: the pose and weapon lists join its renderer
    private readonly Lazy<string> _poses = new(() => FilesHash(options.Value.PosesPath, options.Value.WeaponsPath));

    // The files that exist, hashed together (each one's path between them, so contents cannot run into each other)
    private static string FilesHash(params string[] paths)
        => Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(
            paths.Where(File.Exists).SelectMany(p => System.Text.Encoding.UTF8.GetBytes(Path.GetFileName(p) + "\n").Concat(File.ReadAllBytes(p))).ToArray()))[..12];

    // A held weapon's own entry joins the renderer, so a changed entry renders the loadouts holding it again, and no other
    private string IdOf(Loadout loadout)
    {
        loadout = loadout.WithBodyOf(catalog.BodyOf(loadout.Core));
        var renderer = string.IsNullOrEmpty(loadout.Weapon) ? _generation.Value.Renderer : $"{_generation.Value.Renderer}|{catalog.WeaponIdentity(loadout.Weapon)}";
        // The first-person arms hold the hammer and the sword: the weapon list joins their renderer too
        return loadout.Id(loadout.HasExtraPoses || loadout.Size == Loadout.FirstPerson ? $"{renderer}|poses {_poses.Value}" : renderer);
    }

    // Done when the file is in the cache (survives restarts); otherwise whatever this process knows about the job.
    // A job lost to a restart is unknown here: the client posts the loadout again.
    public JobStatus? Status(string id)
    {
        foreach (var output in new[] { "png", "glb" })
            if (File.Exists(PathFor(id, output))) return new JobStatus(id, JobState.Done, null, DateTimeOffset.UtcNow);
        return _jobs.TryGetValue(id, out var status) ? status : null;
    }

    // Null when the queue is full.
    public JobStatus? Submit(Loadout loadout)
    {
        // Only the body options the core has: the render and its id are the same as the default's for the rest
        loadout = loadout.WithBodyOf(catalog.BodyOf(loadout.Core));
        // A light model shows neither a stance nor its weapon: asked for with them, it is the one without (the file a model's run writes)
        if (loadout.Size == Loadout.Lite) loadout = loadout.AsLite();
        var id = IdOf(loadout);
        if (File.Exists(PathFor(id, loadout.Output)))
        {
            RenderTelemetry.Jobs.Add(1, new KeyValuePair<string, object?>("outcome", "cached"), Caller(Activity.Current?.GetTagItem(CallerKeys.SpanTag) as string));
            return new JobStatus(id, JobState.Done, null, DateTimeOffset.UtcNow);
        }

        var queued = new JobStatus(id, JobState.Queued, null, DateTimeOffset.UtcNow);
        var caller = Activity.Current?.GetTagItem(CallerKeys.SpanTag) as string;
        var current = _jobs.AddOrUpdate(id, queued, (_, existing) => existing.State is JobState.Queued or JobState.Running ? existing : queued);
        if (!ReferenceEquals(current, queued))
        {
            // The same render waiting as a background one is now one a person waits for
            if (loadout.Asked()) _work.Raise(id);
            RenderTelemetry.Jobs.Add(1, new KeyValuePair<string, object?>("outcome", "joined"), Caller(caller));
            return current;
        }
        if (_work.TryAdd(new QueuedJob(id, loadout, Activity.Current?.Context ?? default, caller), loadout.Asked() ? WorkClass.Asked : WorkClass.Background, MostRenders)) return current;
        _jobs.TryRemove(id, out _);
        RenderTelemetry.Jobs.Add(1, new KeyValuePair<string, object?>("outcome", "rejected"), Caller(caller));
        return null;
    }

    private readonly ConcurrentDictionary<string, SpartanSetRequest> _sets = new();

    // Null when the queue cannot take the whole set; what was queued still renders.
    public SpartanSetStatus? SubmitSet(SpartanSetRequest request)
    {
        request = request.WithBodyOf(catalog.BodyOf(request.Core));
        var id = request.Id(_generation.Value.Renderer);
        // An item that is another's file (the phone copy) is not a render of its own
        foreach (var (_, loadout) in request.Items().DistinctBy(i => i.Loadout))
            if (Submit(loadout) is null) return null;
        _sets[id] = request;
        return SetStatus(id);
    }

    public SpartanSetStatus? SetStatus(string id)
    {
        if (!_sets.TryGetValue(id, out var request)) return null;
        var items = request.Items()
            .Select(i => (i.Name, i.Loadout, Id: IdOf(i.Loadout)))
            .Select(i => new SpartanSetItem(i.Name, i.Id, i.Loadout.Output,
                Status(i.Id) ?? new JobStatus(i.Id, JobState.Failed, FailureMessage, DateTimeOffset.UtcNow)))
            .ToList();
        var state = items.Any(i => i.Status.State == JobState.Failed) ? JobState.Failed
            : items.All(i => i.Status.State == JobState.Done) ? JobState.Done
            : items.Any(i => i.Status.State != JobState.Queued) ? JobState.Running
            : JobState.Queued;
        return new SpartanSetStatus(id, state.ToString().ToLowerInvariant(), items);
    }

    // Drops cache files past CacheDays and finished job records past a day.
    public void Sweep(DateTimeOffset now)
    {
        SweepMatches(now);
        var cutoff = now.AddDays(-Math.Max(1, options.Value.CacheDays)).UtcDateTime;
        if (Directory.Exists(options.Value.CacheDirectory))
            // Never the generation markers: without one, the next start takes every file for another generation's
            foreach (var file in Directory.EnumerateFiles(options.Value.CacheDirectory, "*", SearchOption.AllDirectories))
                if (Path.GetFileName(file) != CacheGeneration.MarkerName && MadeAt(file) < cutoff) File.Delete(file);
        foreach (var jobs in new[] { _jobs, _courts, _animations, _matches })
            foreach (var (id, status) in jobs)
                if (status.State is JobState.Done or JobState.Failed && status.At < now.AddDays(-1) && jobs.TryRemove(id, out _)) _refusedCourts.TryRemove(id, out _);
    }

    // Before the API listens: nothing is waiting yet, so every map in the work folder is a leftover.
    public override Task StartAsync(CancellationToken cancellationToken)
    {
        DropLeftoverCourtMaps();
        DropLeftoverMatches();
        return base.StartAsync(cancellationToken);
    }

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        // Off the host's startup path: walking the data and emptying the cache can take a while, and the API listens meanwhile.
        await Task.Yield();
        RenderTelemetry.Meter.CreateObservableGauge("spartan_render.queue_depth", () => QueueDepth, description: "Renders waiting for a slot");
        Directory.CreateDirectory(options.Value.CacheDirectory);
        DropOtherGenerations();
        var slots = new SemaphoreSlim(Math.Max(1, options.Value.MaxConcurrentJobs));
        var running = new List<Task>();
        using var sweeper = new PeriodicTimer(TimeSpan.FromHours(1));
        _ = Task.Run(async () =>
        {
            try
            {
                while (await sweeper.WaitForNextTickAsync(stoppingToken)) Sweep(DateTimeOffset.UtcNow);
            }
            catch (OperationCanceledException) { }
        }, stoppingToken);

        if (options.Value.WarmImports) _ = Task.Run(() => WarmImports(slots, stoppingToken), CancellationToken.None);

        try
        {
            while (true)
            {
                // Wait for a job, then take a slot before taking it, so waiting jobs stay in the queue and an idle service holds no slot (the warm-up needs one).
                // Which job is decided once the slot is free (WorkQueue.Take), not when one arrived.
                await _work.WaitAsync(stoppingToken);
                await slots.WaitAsync(stoppingToken);
                if (_work.Take() is not { } item) { slots.Release(); continue; }
                running.RemoveAll(t => t.IsCompleted);
                running.Add(Task.Run(async () =>
                {
                    try { await Run(item, stoppingToken); }
                    finally { slots.Release(); }
                }, CancellationToken.None));
            }
        }
        catch (OperationCanceledException) { }
        await Task.WhenAll(running);
        DropWaitingCourts();
    }

    private Task Run(QueuedWork work, CancellationToken cancellationToken) => work switch
    {
        QueuedJob job => RunJob(job, cancellationToken),
        QueuedAnimations animations => RunAnimations(animations, cancellationToken),
        QueuedCourt court => RunCourt(court, cancellationToken),
        QueuedMatch match => RunMatch(match, cancellationToken),
        _ => Task.CompletedTask,
    };

    // Files made with another renderer or other data are never served again: delete them now instead of after CacheDays.
    // The courts have a generation of their own: their renderer is the court script's, not the Spartans'.
    private void DropOtherGenerations()
    {
        try
        {
            var dropped = CacheGeneration.Apply(options.Value.CacheDirectory, _generation.Value);
            if (dropped > 0 && logger.IsEnabled(LogLevel.Information))
                logger.LogInformation("Dropped {Count} cache files made with another renderer or other game data", dropped);
        }
        catch (Exception e)
        {
            // Never fatal: the files it would drop are unreachable anyway, and the 30-day sweep still drops them.
            logger.LogError(e, "Dropping cache files made with another renderer or other game data failed");
        }
        try
        {
            var dropped = CacheGeneration.ApplyCourts(options.Value.CacheDirectory, CourtGeneration);
            if (dropped > 0 && logger.IsEnabled(LogLevel.Information))
                logger.LogInformation("Dropped {Count} courts made with another court renderer or other game data", dropped);
        }
        catch (Exception e)
        {
            logger.LogError(e, "Dropping courts made with another court renderer or other game data failed");
        }
    }

    // Opens each core once so its imported scene is saved before a request needs it; one core at a time, holding a
    // slot like any job. Daily, so the files are touched and the sweep never drops a core in use.
    private async Task WarmImports(SemaphoreSlim slots, CancellationToken cancellationToken)
    {
        try
        {
            using var daily = new PeriodicTimer(TimeSpan.FromDays(1));
            do
            {
                var warmed = 0;
                foreach (var core in options.Value.Cores)
                {
                    await slots.WaitAsync(cancellationToken);
                    var marker = PathFor("warm-" + Guid.NewGuid().ToString("N") + ".partial", "warm");
                    try
                    {
                        await runner.RunAsync(new Loadout { Core = core, Output = "warm" }, marker, cancellationToken);
                        await WriteCatalog(core, cancellationToken);
                        warmed++;
                    }
                    catch (OperationCanceledException) { throw; }
                    catch (Exception e) { logger.LogError(e, "Warming the import of {Core} failed", core); }
                    finally { File.Delete(marker); slots.Release(); }
                }
                // Every core in Cores opened, so each one's import under the current key was written or touched since the start.
                if (warmed > 0 && warmed == options.Value.Cores.Length) DropStaleImports();
            }
            while (await daily.WaitForNextTickAsync(cancellationToken));
        }
        catch (OperationCanceledException) { }
    }

    private void DropStaleImports()
    {
        try
        {
            var dropped = CacheGeneration.DropStaleImports(options.Value.CacheDirectory, _started, options.Value.Cores);
            if (dropped > 0 && logger.IsEnabled(LogLevel.Information))
                logger.LogInformation("Dropped {Count} imported cores saved under keys no longer in use", dropped);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            logger.LogError(e, "Dropping stale imported cores failed");
        }
    }

    // The core's pieces, read from its saved import (quick once the import exists), kept for GET /catalog. Made again with every warm: an updated Ekur or Blender may have changed them.
    private async Task WriteCatalog(string core, CancellationToken cancellationToken)
    {
        var final = catalog.PathFor(core, _generation.Value.Renderer);
        var partial = final + ".partial.json";
        Directory.CreateDirectory(Path.GetDirectoryName(final)!);
        try
        {
            await runner.RunAsync(new Loadout { Core = core, Output = "catalog" }, partial, cancellationToken);
            File.Move(partial, final, overwrite: true);
        }
        finally { File.Delete(partial); }
    }

    private static KeyValuePair<string, object?> Caller(string? caller) => new("caller", caller ?? "none");

    // More of a picture's set its run can draw (name to the loadout): the same pose in the other framing, and - for an
    // armed picture (a stance or a weapon) - the unarmed neutral pose's body and head, the set's other two pictures.
    // A model's run can write its light model: the scene is built and baked already.
    internal static IEnumerable<(string Name, Loadout Loadout)> MorePictures(Loadout loadout)
    {
        if (loadout.Output == "glb" && loadout.Size is not (Loadout.Lite or Loadout.FirstPerson)) yield return ("lite", loadout.AsLite());
        if (loadout.Output != "png") yield break;
        yield return (loadout.Framing == "head" ? "body" : "head", loadout with { Framing = loadout.Framing == "head" ? "body" : "head" });
        // The neutral stance by its id is the neutral pose, as a set takes it
        if ((loadout.Stance is null || loadout.Stance == SpartanSetRequest.NeutralStance) && string.IsNullOrEmpty(loadout.Weapon)) yield break;
        var neutral = loadout with { Stance = null, Weapon = null, WeaponCoating = null };
        foreach (var framing in new[] { "body", "head" })
            yield return ($"neutral-{framing}", neutral with { Framing = framing });
    }

    // The jobs of the more pictures (or a model's light model) waiting in the queue (name to job id), each marked running
    // while this run draws it: one Blender run spares them Blender's start, the import and the materials. None with
    // several slots (a job could be taken into another meanwhile). Their files have the job's own extension.
    private Dictionary<string, string> ClaimMorePictures(string id, Loadout loadout)
    {
        var claimed = new Dictionary<string, string>();
        if (options.Value.MaxConcurrentJobs > 1) return claimed;
        foreach (var (name, more) in MorePictures(loadout))
        {
            var other = IdOf(more);
            if (other != id && !claimed.ContainsValue(other) && _jobs.TryGetValue(other, out var status) && status.State == JobState.Queued
                && !File.Exists(PathFor(other, loadout.Output)) && _jobs.TryUpdate(other, status with { State = JobState.Running, At = DateTimeOffset.UtcNow }, status))
                claimed[name] = other;
        }
        return claimed;
    }

    // Each claimed job whose picture was drawn gets its file; the rest wait in the queue again, for their own runs. How
    // many were kept.
    private int KeepMorePictures(string id, Dictionary<string, string> claimed, bool drawn, string output)
    {
        var kept = 0;
        foreach (var other in claimed.Values)
        {
            var partial = PathFor(other + ".partial", output);
            try
            {
                var keep = drawn && File.Exists(partial);
                KeepPhone(partial, PathFor(other, output), keep);
                if (keep) File.Move(partial, PathFor(other, output), overwrite: true);
                else File.Delete(partial);
            }
            catch (IOException e)
            {
                logger.LogWarning(e, "Keeping the picture {Other} drawn with {Id} failed: its own job draws it", other, id);
            }
            if (File.Exists(PathFor(other, output))) kept++;
            else if (_jobs.TryGetValue(other, out var status) && status.State == JobState.Running)
                _jobs.TryUpdate(other, status with { State = JobState.Queued, At = DateTimeOffset.UtcNow }, status);
        }
        return kept;
    }

    private async Task RunJob(QueuedJob job, CancellationToken cancellationToken)
    {
        var (id, loadout, parent, caller) = job;
        var final = PathFor(id, loadout.Output);
        if (File.Exists(final))
        {
            // Drawn meanwhile in the run of another picture of its set
            RenderTelemetry.Jobs.Add(1, new KeyValuePair<string, object?>("outcome", "drawn_with_other"), Caller(caller));
            _jobs[id] = new JobStatus(id, JobState.Done, null, DateTimeOffset.UtcNow);
            return;
        }
        _jobs[id] = new JobStatus(id, JobState.Running, null, DateTimeOffset.UtcNow);
        var claimed = ClaimMorePictures(id, loadout);
        // Ends in the real extension: Blender and its exporters append one when it is missing.
        var partial = PathFor(id + ".partial", loadout.Output);
        using var activity = RenderTelemetry.Source.StartActivity("render", ActivityKind.Internal, parent);
        if (caller is not null) activity?.SetTag(CallerKeys.SpanTag, caller);
        activity?.SetTag("render.id", id);
        activity?.SetTag("render.core", loadout.Core);
        activity?.SetTag("render.output", loadout.Output);
        activity?.SetTag("render.size", loadout.Size);
        var started = Stopwatch.GetTimestamp();
        void Record(string outcome)
        {
            RenderTelemetry.Jobs.Add(1, new KeyValuePair<string, object?>("outcome", outcome), Caller(caller));
            RenderTelemetry.Duration.Record(Stopwatch.GetElapsedTime(started).TotalSeconds, new KeyValuePair<string, object?>("outcome", outcome), Caller(caller));
            activity?.SetTag("render.outcome", outcome);
        }
        try
        {
            await runner.RunAsync(loadout, partial, claimed.Count == 0 ? null : claimed.ToDictionary(c => c.Key, c => PathFor(c.Value + ".partial", loadout.Output)), cancellationToken);
            KeepPhone(partial, final, keep: true);
            File.Move(partial, final, overwrite: true);
            // Their jobs, still in the queue, find their files and are done; a picture Blender did not draw, its job draws
            activity?.SetTag("render.more", KeepMorePictures(id, claimed, drawn: true, loadout.Output));
            Record("done");
            _jobs[id] = new JobStatus(id, JobState.Done, null, DateTimeOffset.UtcNow);
        }
        catch (OperationCanceledException)
        {
            File.Delete(partial);
            KeepPhone(partial, final, keep: false);
            KeepMorePictures(id, claimed, drawn: false, loadout.Output);
            _jobs.TryRemove(id, out _);
            Record("cancelled");
        }
        catch (Exception e)
        {
            logger.LogError(e, "Render {Id} failed", id);
            activity?.SetStatus(ActivityStatusCode.Error);
            Record("failed");
            File.Delete(partial);
            KeepPhone(partial, final, keep: false);
            KeepMorePictures(id, claimed, drawn: false, loadout.Output);
            _jobs[id] = new JobStatus(id, JobState.Failed, FailureMessage, DateTimeOffset.UtcNow);
        }
    }
}
