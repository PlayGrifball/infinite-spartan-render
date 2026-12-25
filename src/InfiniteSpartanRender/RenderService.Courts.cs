using System.Collections.Concurrent;
using System.Diagnostics;
using System.Text.Json;

namespace InfiniteSpartanRender;

// A court export waiting for a slot: its map file is on disk (MapPath), not in memory, until its run ends. WholeId is
// the id of the same map's whole court when this one was asked for by a radius.
public sealed record QueuedCourt(string Id, CourtJob Court, ActivityContext Parent, string? Caller, string? WholeId = null) : QueuedWork(Id, Parent, Caller);

// Court exports (POST /courts): the same slots, queue, cache and sweep as the renders.
public sealed partial class RenderService
{
    public const string CourtFailureMessage = "The court export failed; ask again, and report it if it keeps failing.";

    private readonly ConcurrentDictionary<string, JobStatus> _courts = new();

    // The failed courts whose map can never give one (the script refused them: the map could not be read, has
    // nothing within the radius, or is more than a court may be): asked for again, they are answered as they failed,
    // not exported again. Forgotten with the job (Sweep), or a restart. A court that failed for another reason (the
    // data folder, a hung Blender, the time it took) is not among them: it is tried again.
    private readonly ConcurrentDictionary<string, bool> _refusedCourts = new();

    private int _courtsWaiting;
    private int _courtUploads;

    // The court renderer and the game data: what the files in the courts folder were made with.
    private CacheGeneration.Generation CourtGeneration => new(_courtRenderer.Value, data.Version);

    // Every file the court script uses (CacheGeneration.ScriptFiles), the Ekur commit and the game data: a change to any changes every court id.
    private readonly Lazy<string> _courtRenderer = new(() =>
    {
        var script = options.Value.CourtScriptPath;
        var folder = Path.GetDirectoryName(script) ?? "";
        return CacheGeneration.RendererKey(FilesHash([.. CacheGeneration.ScriptFiles(script).Select(file => Path.Combine(folder, file))]), data.Version);
    }, LazyThreadSafetyMode.PublicationOnly);

    // Courts have a folder of their own in the cache, so a court's id never answers for a Spartan's file.
    private string CourtFolder => Path.Combine(options.Value.CacheDirectory, CacheGeneration.CourtsFolder);

    // A court's file; for an id POST /blends gave, the Blender file. The two never share an id (CourtRequest.Id).
    public string CourtPath(string id) => IsBlend(id) ? BlendPath(id) : Path.Combine(CourtFolder, id + ".glb");

    private string BlendPath(string id) => Path.Combine(CourtFolder, id + ".blend");

    // The Blender files this process was asked for: one not made yet is known by nothing else.
    private readonly ConcurrentDictionary<string, bool> _blends = new();

    // Whether an id is a Blender file's (POST /blends), not a court's.
    public bool IsBlend(string id) => _blends.ContainsKey(id) || File.Exists(BlendPath(id));

    // Its phone copy (pictures no larger than a phone shows), when the export made one
    public string CourtPhonePath(string id) => PhonePath(CourtPath(id));

    // What the export placed, kept beside the GLB so a court done before a restart still says it.
    private string CourtCountsPath(string id) => Path.Combine(CourtFolder, id + ".json");

    // A queued court's map file, in the work folder until its run ends.
    private string CourtMapPath(string id) => Path.Combine(CourtMapFolder, id + ".mvar");

    private string CourtMapFolder => Path.Combine(options.Value.WorkDirectory, "courts");

    // A request's map may be read only while fewer than CourtMaxUploads are: each is in memory until it is on disk.
    // True when this one may; it then ends with EndCourtUpload.
    public bool TryStartCourtUpload()
    {
        if (Interlocked.Increment(ref _courtUploads) <= Math.Max(1, options.Value.CourtMaxUploads)) return true;
        Interlocked.Decrement(ref _courtUploads);
        return false;
    }

    public void EndCourtUpload() => Interlocked.Decrement(ref _courtUploads);

    // A place among the courts waiting for a slot; given back when the court's run starts, or it never does.
    private bool TryTakeCourtPlace()
    {
        if (Interlocked.Increment(ref _courtsWaiting) <= Math.Max(1, options.Value.CourtMaxQueued) && QueueDepth < Math.Max(1, options.Value.MaxQueued)) return true;
        Interlocked.Decrement(ref _courtsWaiting);
        return false;
    }

    // The maps of courts that were waiting when the last process ended: their jobs are gone, so nothing would read
    // or delete them.
    private void DropLeftoverCourtMaps()
    {
        try
        {
            if (Directory.Exists(CourtMapFolder)) Directory.Delete(CourtMapFolder, recursive: true);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            logger.LogWarning(e, "Deleting the maps of courts left waiting by an earlier run failed");
        }
    }

    // At shutdown: the courts still waiting never run, so their maps go and their jobs are forgotten.
    private void DropWaitingCourts()
    {
        foreach (var court in _work.TakeCourts())
        {
            Interlocked.Decrement(ref _courtsWaiting);
            _courts.TryRemove(court.Id, out _);
            DeleteCourtInput(court.Court);
        }
    }

    // What a court is made from, in the work folder: its map file, and its light probes when it has them.
    private void DeleteCourtInput(CourtJob court)
    {
        DeleteQuietly(court.Map);
        if (court.LightProbes is { } probes) DeleteQuietly(probes);
    }

    private void DeleteQuietly(string path)
    {
        try { File.Delete(path); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { logger.LogWarning(e, "Deleting {Path} failed", path); }
    }

    // A court asked for again is in use: its files count as new for the sweep (the counts first, so they never look
    // older than their GLB). `asked` is the id it was asked for by, when that only names it (CourtNamePath).
    private void TouchCourt(string id, string? asked = null)
    {
        try
        {
            var now = DateTime.UtcNow;
            if (asked is not null && asked != id && File.Exists(CourtNamePath(asked))) File.SetLastWriteTimeUtc(CourtNamePath(asked), now);
            if (File.Exists(CourtCountsPath(id))) File.SetLastWriteTimeUtc(CourtCountsPath(id), now);
            File.SetLastWriteTimeUtc(CourtPath(id), now);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            logger.LogWarning(e, "Marking court {Id} as in use failed", id);
        }
    }

    // A court whose file is fetched is in use as well, not only one that is posted again. Marked at most once a day:
    // serving a file seldom writes.
    public void CourtFetched(string id, string? asked = null)
    {
        try
        {
            if (File.GetLastWriteTimeUtc(CourtPath(id)) < DateTime.UtcNow.AddDays(-1)) TouchCourt(id, asked);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            logger.LogWarning(e, "Marking court {Id} as in use failed", id);
        }
    }

    // A court asked for by a radius that left none of the map's objects out is the whole map's court: its file is
    // kept as that one's, and this file, named after the id it was asked for by, holds the whole court's id.
    private string CourtNamePath(string id) => Path.Combine(CourtFolder, id + ".whole");

    // The court that answers for an id: itself, or the whole map's court it was found to be while that one's file lasts.
    private string CourtFor(string id)
    {
        try
        {
            var name = CourtNamePath(id);
            if (!File.Exists(CourtPath(id)) && File.Exists(name) && File.ReadAllText(name).Trim() is { Length: 32 } whole
                && whole.All(char.IsAsciiHexDigitLower) && File.Exists(CourtPath(whole))) return whole;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            logger.LogWarning(e, "Reading what court {Id} names failed", id);
        }
        return id;
    }

    // Whether the whole map's court answers for a radius: one export found the radius (or a smaller one) to leave
    // nothing out, or the whole map was exported and reaches no further than the radius.
    private bool IsWholeMap(string id, string wholeId, double radius)
        => CourtFor(id) == wholeId || (File.Exists(CourtPath(wholeId)) && ReadCounts(wholeId)?.Extent <= radius);

    // When the sweep takes a cache file to have been made: a court's counts, and a model's phone copy, are as old as
    // their GLB while it is there, so they go in the same sweep and never alone.
    private DateTime MadeAt(string file)
    {
        if (file.EndsWith(".phone.glb", StringComparison.Ordinal) && file[..^".phone.glb".Length] + ".glb" is var model && File.Exists(model))
            return File.GetLastWriteTimeUtc(model);
        if (Path.GetExtension(file) == ".json" && Path.GetDirectoryName(file) == CourtFolder && CourtPath(Path.GetFileNameWithoutExtension(file)) is var made && File.Exists(made))
            return File.GetLastWriteTimeUtc(made);
        return File.GetLastWriteTimeUtc(file);
    }

    // Without Forge's object list in the data folder no court can be exported.
    public bool HasForgeData => File.Exists(Path.Combine(options.Value.DataDirectory, "forge_objects.json"));

    // Done when the GLB is in the cache (survives restarts); otherwise whatever this process knows about the job.
    // A court that turned out to be its whole map's answers as that court, under that court's id.
    public CourtStatus? CourtStatusOf(string id)
    {
        var kept = CourtFor(id);
        if (File.Exists(CourtPath(kept))) return new CourtStatus(kept, JobState.Done, null, ReadCounts(kept));
        return _courts.TryGetValue(id, out var status) ? new CourtStatus(id, status.State, status.Error, null) : null;
    }

    private CourtCounts? ReadCounts(string id)
    {
        try { return JsonSerializer.Deserialize<CourtCounts>(File.ReadAllText(CourtCountsPath(id))); }
        catch (Exception e) when (e is IOException or JsonException or UnauthorizedAccessException) { return null; }
    }

    // Null when it cannot be taken now: as many courts wait as may (CourtMaxQueued), the queue is full, or the map
    // could not be written to the work folder.
    public CourtStatus? SubmitCourt(CourtRequest request)
    {
        var id = request.Id(_courtRenderer.Value);
        var asked = id;
        if (request.Blend) _blends[id] = true;
        string? wholeId = null;
        // (not of a Blender file: a part of a map is a file of its own)
        if (!request.Blend && request.WholeRadius() is { } radius)
        {
            // A radius known to leave none of the map out is the whole map: one court, one export and one file
            wholeId = (request with { Radius = null }).Id(_courtRenderer.Value);
            if (IsWholeMap(id, wholeId, radius)) id = wholeId;
        }
        var caller = Activity.Current?.GetTagItem(CallerKeys.SpanTag) as string;
        void Count(string outcome) => RenderTelemetry.Jobs.Add(1, new KeyValuePair<string, object?>("outcome", outcome), Caller(caller), CourtKind);
        if (File.Exists(CourtPath(id)))
        {
            Count("cached");
            TouchCourt(id, asked);
            return CourtStatusOf(id);
        }

        var queued = new JobStatus(id, JobState.Queued, null, DateTimeOffset.UtcNow);
        var current = _courts.AddOrUpdate(id, queued, (_, existing) => existing.State is JobState.Queued or JobState.Running || _refusedCourts.ContainsKey(id) ? existing : queued);
        if (!ReferenceEquals(current, queued))
        {
            Count(current.State == JobState.Failed ? "refused_before" : "joined");
            return new CourtStatus(id, current.State, current.Error, null);
        }
        // Room first: a map is tens of MB, not written for a court that cannot wait
        if (!TryTakeCourtPlace())
        {
            _courts.TryRemove(id, out _);
            Count("rejected");
            return null;
        }
        var o = options.Value;
        var map = CourtMapPath(id);
        var job = new CourtJob(map, request.WholeRadius(), request.Draco, o.CourtMaxObjects, o.CourtMaxPictures, o.CourtMaxMegapixels * 1_000_000L,
            request.LightProbes is { Length: > 0 } ? map + ".lightprobes" : null, request.Blend);
        if (WriteCourtInput(id, job, request) && _work.TryAdd(new QueuedCourt(id, job, Activity.Current?.Context ?? default, caller, wholeId), WorkClass.Court))
            return new CourtStatus(id, JobState.Queued, null, null);
        Interlocked.Decrement(ref _courtsWaiting);
        _courts.TryRemove(id, out _);
        DeleteCourtInput(job);
        Count("rejected");
        return null;
    }

    // False when the work folder cannot take the map (a full disk): the caller is told to try again later.
    private bool WriteCourtInput(string id, CourtJob job, CourtRequest request)
    {
        try
        {
            Directory.CreateDirectory(CourtMapFolder);
            File.WriteAllBytes(job.Map, request.Map ?? []);
            if (job.LightProbes is { } probes) File.WriteAllBytes(probes, request.LightProbes ?? []);
            return true;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            logger.LogError(e, "Writing the map of court {Id} to the work folder failed", id);
            return false;
        }
    }

    private static readonly KeyValuePair<string, object?> CourtKind = new("kind", "court");

    private async Task RunCourt(QueuedCourt job, CancellationToken cancellationToken)
    {
        var (id, court, parent, caller, wholeId) = job;
        // Ends in the real extension: Blender's exporter appends one when it is missing.
        var partial = Path.Combine(CourtFolder, id + (court.Blend ? ".partial.blend" : ".partial.glb"));
        Interlocked.Decrement(ref _courtsWaiting);
        _courts[id] = new JobStatus(id, JobState.Running, null, DateTimeOffset.UtcNow);
        using var activity = RenderTelemetry.Source.StartActivity("court", ActivityKind.Internal, parent);
        if (caller is not null) activity?.SetTag(CallerKeys.SpanTag, caller);
        activity?.SetTag("render.id", id);
        activity?.SetTag("render.output", "court");
        var started = Stopwatch.GetTimestamp();
        void Record(string outcome)
        {
            RenderTelemetry.Jobs.Add(1, new KeyValuePair<string, object?>("outcome", outcome), Caller(caller), CourtKind);
            RenderTelemetry.Duration.Record(Stopwatch.GetElapsedTime(started).TotalSeconds, new KeyValuePair<string, object?>("outcome", outcome), Caller(caller), CourtKind);
            activity?.SetTag("render.outcome", outcome);
        }
        try
        {
            Directory.CreateDirectory(CourtFolder);
            CourtCounts counts;
            // The map goes as soon as Blender has read it, whatever became of the run
            try { counts = await runner.RunCourtAsync(court, partial, cancellationToken); }
            finally { DeleteCourtInput(court); }
            // A radius that left none of the map out made the whole map's court: it is kept as that one, which this
            // id then names, so the whole map asked for by any radius that large, or by none, is one file
            var kept = wholeId is not null && counts.Extent is not null ? wholeId : id;
            // The counts first: a GLB in the cache always has them beside it
            await File.WriteAllTextAsync(CourtCountsPath(kept), JsonSerializer.Serialize(counts), cancellationToken);
            KeepPhone(partial, CourtPath(kept), keep: true);
            File.Move(partial, CourtPath(kept), overwrite: true);
            if (kept != id) await File.WriteAllTextAsync(CourtNamePath(id), kept, cancellationToken);
            activity?.SetTag("court.whole", counts.Extent is not null);
            activity?.SetTag("court.placed", counts.Placed);
            activity?.SetTag("court.skipped", counts.Skipped);
            Record("done");
            _courts[id] = new JobStatus(id, JobState.Done, null, DateTimeOffset.UtcNow);
        }
        catch (OperationCanceledException)
        {
            File.Delete(partial);
            KeepPhone(partial, partial, keep: false);
            _courts.TryRemove(id, out _);
            Record("cancelled");
        }
        catch (CourtRefusedException e)
        {
            // The map cannot give a court: the caller is told why, and it is not a failure of the service.
            // Remembered, so asking again answers the same without another export.
            logger.LogWarning(e, "Court {Id} refused", id);
            Record("refused");
            File.Delete(partial);
            KeepPhone(partial, partial, keep: false);
            _refusedCourts[id] = true;
            _courts[id] = new JobStatus(id, JobState.Failed, e.Message, DateTimeOffset.UtcNow);
        }
        catch (Exception e)
        {
            // A failure of the service, counted as one and never remembered: asking again exports again. The caller
            // is told the reason when it is one of ours (the data folder, the time it took), else only that it failed.
            logger.LogError(e, "Court {Id} failed", id);
            activity?.SetStatus(ActivityStatusCode.Error);
            Record("failed");
            File.Delete(partial);
            KeepPhone(partial, partial, keep: false);
            _courts[id] = new JobStatus(id, JobState.Failed, e is CourtFailedException ? e.Message : CourtFailureMessage, DateTimeOffset.UtcNow);
        }
    }
}
