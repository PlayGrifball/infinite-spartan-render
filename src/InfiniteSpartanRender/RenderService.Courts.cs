using System.Collections.Concurrent;
using System.Diagnostics;
using System.Text.Json;

namespace InfiniteSpartanRender;

// A court export waiting for a slot: its map file is on disk (MapPath), not in memory, until its run ends.
public sealed record QueuedCourt(string Id, CourtJob Court, ActivityContext Parent, string? Caller) : QueuedWork(Id, Parent, Caller);

// Court exports (POST /courts): the same queue, slots, cache and sweep as the renders.
public sealed partial class RenderService
{
    public const string CourtFailureMessage = "The court export failed; ask again, and report it if it keeps failing.";

    private readonly ConcurrentDictionary<string, JobStatus> _courts = new();

    // The failed courts whose map or radius can never give one (the script refused them, or they ran out of time):
    // asked for again, they are answered as they failed, not exported again. Forgotten with the job (Sweep), or a restart.
    private readonly ConcurrentDictionary<string, bool> _refusedCourts = new();

    private int _courtsWaiting;
    private int _courtUploads;

    // The court renderer and the game data: what the files in the courts folder were made with.
    private CacheGeneration.Generation CourtGeneration => new(_courtRenderer.Value, data.Version);

    // The court script, forge.py and rig.py (the bake helpers) beside it, the Ekur commit and the game data: a change to any changes every court id.
    private readonly Lazy<string> _courtRenderer = new(() =>
    {
        var script = options.Value.CourtScriptPath;
        var folder = Path.GetDirectoryName(script) ?? "";
        return CacheGeneration.RendererKey(FilesHash(script, Path.Combine(folder, "forge.py"), Path.Combine(folder, "rig.py"), Path.Combine(folder, "ekur.version")), data.Version);
    }, LazyThreadSafetyMode.PublicationOnly);

    // Courts have a folder of their own in the cache, so a court's id never answers for a Spartan's file.
    private string CourtFolder => Path.Combine(options.Value.CacheDirectory, CacheGeneration.CourtsFolder);

    public string CourtPath(string id) => Path.Combine(CourtFolder, id + ".glb");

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
        if (Interlocked.Increment(ref _courtsWaiting) <= Math.Max(1, options.Value.CourtMaxQueued) && _queue.Reader.Count < Math.Max(1, options.Value.MaxQueued)) return true;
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
        while (_queue.Reader.TryRead(out var work))
        {
            if (work is not QueuedCourt court) continue;
            Interlocked.Decrement(ref _courtsWaiting);
            _courts.TryRemove(court.Id, out _);
            DeleteQuietly(court.Court.Map);
        }
    }

    private void DeleteQuietly(string path)
    {
        try { File.Delete(path); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { logger.LogWarning(e, "Deleting {Path} failed", path); }
    }

    // A court asked for again is in use: its files count as new for the sweep (the counts first, so they never look
    // older than their GLB).
    private void TouchCourt(string id)
    {
        try
        {
            var now = DateTime.UtcNow;
            if (File.Exists(CourtCountsPath(id))) File.SetLastWriteTimeUtc(CourtCountsPath(id), now);
            File.SetLastWriteTimeUtc(CourtPath(id), now);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            logger.LogWarning(e, "Marking court {Id} as in use failed", id);
        }
    }

    // When the sweep takes a cache file to have been made: a court's counts are as old as their GLB while it is
    // there, so the two go in the same sweep and never the counts alone.
    private DateTime MadeAt(string file)
    {
        if (Path.GetExtension(file) == ".json" && Path.GetDirectoryName(file) == CourtFolder && Path.ChangeExtension(file, ".glb") is var glb && File.Exists(glb))
            return File.GetLastWriteTimeUtc(glb);
        return File.GetLastWriteTimeUtc(file);
    }

    // Without Forge's object list in the data folder no court can be exported.
    public bool HasForgeData => File.Exists(Path.Combine(options.Value.DataDirectory, "forge_objects.json"));

    // Done when the GLB is in the cache (survives restarts); otherwise whatever this process knows about the job.
    public CourtStatus? CourtStatusOf(string id)
    {
        if (File.Exists(CourtPath(id))) return new CourtStatus(id, JobState.Done, null, ReadCounts(id));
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
        var caller = Activity.Current?.GetTagItem(CallerKeys.SpanTag) as string;
        void Count(string outcome) => RenderTelemetry.Jobs.Add(1, new KeyValuePair<string, object?>("outcome", outcome), Caller(caller), CourtKind);
        if (File.Exists(CourtPath(id)))
        {
            Count("cached");
            TouchCourt(id);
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
        var job = new CourtJob(map, request.WholeRadius(), request.Draco, o.CourtMaxObjects, o.CourtMaxPictures, o.CourtMaxMegapixels * 1_000_000L);
        if (WriteCourtMap(id, map, request.Map ?? []) && _queue.Writer.TryWrite(new QueuedCourt(id, job, Activity.Current?.Context ?? default, caller)))
            return new CourtStatus(id, JobState.Queued, null, null);
        Interlocked.Decrement(ref _courtsWaiting);
        _courts.TryRemove(id, out _);
        DeleteQuietly(map);
        Count("rejected");
        return null;
    }

    // False when the work folder cannot take the map (a full disk): the caller is told to try again later.
    private bool WriteCourtMap(string id, string path, byte[] map)
    {
        try
        {
            Directory.CreateDirectory(CourtMapFolder);
            File.WriteAllBytes(path, map);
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
        var (id, court, parent, caller) = job;
        var final = CourtPath(id);
        // Ends in the real extension: Blender's exporter appends one when it is missing.
        var partial = Path.Combine(CourtFolder, id + ".partial.glb");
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
            finally { DeleteQuietly(court.Map); }
            // The counts first: a GLB in the cache always has them beside it
            await File.WriteAllTextAsync(CourtCountsPath(id), JsonSerializer.Serialize(counts), cancellationToken);
            File.Move(partial, final, overwrite: true);
            activity?.SetTag("court.placed", counts.Placed);
            activity?.SetTag("court.skipped", counts.Skipped);
            Record("done");
            _courts[id] = new JobStatus(id, JobState.Done, null, DateTimeOffset.UtcNow);
        }
        catch (OperationCanceledException)
        {
            File.Delete(partial);
            _courts.TryRemove(id, out _);
            Record("cancelled");
        }
        catch (CourtRefusedException e)
        {
            // The map or the data cannot give a court: the caller is told why, and it is not a failure of the service.
            // Remembered, so asking again answers the same without another export.
            logger.LogWarning(e, "Court {Id} refused", id);
            Record("refused");
            File.Delete(partial);
            _refusedCourts[id] = true;
            _courts[id] = new JobStatus(id, JobState.Failed, e.Message, DateTimeOffset.UtcNow);
        }
        catch (Exception e)
        {
            logger.LogError(e, "Court {Id} failed", id);
            activity?.SetStatus(ActivityStatusCode.Error);
            Record("failed");
            File.Delete(partial);
            _courts[id] = new JobStatus(id, JobState.Failed, CourtFailureMessage, DateTimeOffset.UtcNow);
        }
    }
}
