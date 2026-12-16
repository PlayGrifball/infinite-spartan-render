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

    // The court script, forge.py and rig.py (the bake helpers) beside it, the Ekur commit and the game data: a change to any changes every court id.
    private readonly Lazy<string> _courtRenderer = new(() =>
    {
        var script = options.Value.CourtScriptPath;
        var folder = Path.GetDirectoryName(script) ?? "";
        return CacheGeneration.RendererKey(FilesHash(script, Path.Combine(folder, "forge.py"), Path.Combine(folder, "rig.py"), Path.Combine(folder, "ekur.version")), data.Version);
    }, LazyThreadSafetyMode.PublicationOnly);

    // Courts have a folder of their own in the cache, so a court's id never answers for a Spartan's file.
    private string CourtFolder => Path.Combine(options.Value.CacheDirectory, "courts");

    public string CourtPath(string id) => Path.Combine(CourtFolder, id + ".glb");

    // What the export placed, kept beside the GLB so a court done before a restart still says it.
    private string CourtCountsPath(string id) => Path.Combine(CourtFolder, id + ".json");

    // A queued court's map file, in the work folder until its run ends.
    private string CourtMapPath(string id) => Path.Combine(options.Value.WorkDirectory, "courts", id + ".mvar");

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

    // Null when the queue is full.
    public CourtStatus? SubmitCourt(CourtRequest request)
    {
        var id = request.Id(_courtRenderer.Value);
        var caller = Activity.Current?.GetTagItem(CallerKeys.SpanTag) as string;
        void Count(string outcome) => RenderTelemetry.Jobs.Add(1, new KeyValuePair<string, object?>("outcome", outcome), Caller(caller), CourtKind);
        if (File.Exists(CourtPath(id)))
        {
            Count("cached");
            return CourtStatusOf(id);
        }

        var queued = new JobStatus(id, JobState.Queued, null, DateTimeOffset.UtcNow);
        var current = _courts.AddOrUpdate(id, queued, (_, existing) => existing.State is JobState.Queued or JobState.Running ? existing : queued);
        if (!ReferenceEquals(current, queued))
        {
            Count("joined");
            return new CourtStatus(id, current.State, current.Error, null);
        }
        var map = CourtMapPath(id);
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(map)!);
            File.WriteAllBytes(map, request.Map ?? []);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            _courts.TryRemove(id, out _);
            if (File.Exists(map)) File.Delete(map);
            throw;
        }
        if (_queue.Writer.TryWrite(new QueuedCourt(id, new CourtJob(map, request.Radius, request.Draco), Activity.Current?.Context ?? default, caller)))
            return new CourtStatus(id, JobState.Queued, null, null);
        _courts.TryRemove(id, out _);
        File.Delete(map);
        Count("rejected");
        return null;
    }

    private static readonly KeyValuePair<string, object?> CourtKind = new("kind", "court");

    private async Task RunCourt(QueuedCourt job, CancellationToken cancellationToken)
    {
        var (id, court, parent, caller) = job;
        var final = CourtPath(id);
        // Ends in the real extension: Blender's exporter appends one when it is missing.
        var partial = Path.Combine(CourtFolder, id + ".partial.glb");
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
            finally { File.Delete(court.Map); }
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
            // The map or the data cannot give a court: the caller is told why, and it is not a failure of the service
            logger.LogWarning(e, "Court {Id} refused", id);
            Record("refused");
            File.Delete(partial);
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
