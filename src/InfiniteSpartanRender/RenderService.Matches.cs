using System.Collections.Concurrent;
using System.Diagnostics;
using System.Text.Json;

namespace InfiniteSpartanRender;

// A match's Blender file waiting for a slot: what it is made from is on disk (Folder) until its run ends. Since: when it was first put off for want of memory.
public sealed record QueuedMatch(string Id, string Folder, ActivityContext Parent, string? Caller, DateTimeOffset? Since = null) : QueuedWork(Id, Parent, Caller);

// A posted match taken in: its job; what is wrong with it; or neither, when it cannot be taken now.
public sealed record MatchAnswer(JobStatus? Job, string? Problem = null);

// Whole matches as Blender files (POST /matches): the same slots and queue as the renders, after every court.
public sealed partial class RenderService
{
    public const string MatchFailureMessage = "The match's Blender file could not be made; ask again, and report it if it keeps failing.";

    private readonly ConcurrentDictionary<string, JobStatus> _matches = new();
    private int _matchesWaiting;
    private int _matchUploads;

    // Every file the match is built with, and the Ekur its control rig is from
    private readonly Lazy<string> _matchRenderer = new(() =>
    {
        var folder = options.Value.MatchScripts;
        var scripts = Directory.Exists(folder) ? Directory.EnumerateFiles(folder).Order(StringComparer.Ordinal) : Enumerable.Empty<string>();
        return FilesHash([.. scripts, Path.Combine(Path.GetDirectoryName(options.Value.CourtScriptPath) ?? "", "ekur.version")]);
    }, LazyThreadSafetyMode.PublicationOnly);

    // On the cache's volume, the work too: a match is some GB while it is made
    private string MatchFolder => Path.Combine(options.Value.CacheDirectory, CacheGeneration.MatchesFolder);

    public string MatchPath(string id) => Path.Combine(MatchFolder, id + ".blend");

    // Done when the file is there (survives restarts); otherwise whatever this process knows about the job.
    public JobStatus? MatchStatusOf(string id)
        => File.Exists(MatchPath(id)) ? new JobStatus(id, JobState.Done, null, DateTimeOffset.UtcNow) : _matches.GetValueOrDefault(id);

    // Takes in a posted match (a tar) and queues it.
    public async Task<MatchAnswer> SubmitMatchAsync(Stream body, CancellationToken cancellationToken)
    {
        // One at a time, and only while there is room: hundreds of MB are not written for a match that cannot wait
        if (Volatile.Read(ref _matchesWaiting) >= Math.Max(1, options.Value.MatchMaxQueued)) return new(null);
        if (Interlocked.Increment(ref _matchUploads) > 1)
        {
            Interlocked.Decrement(ref _matchUploads);
            return new(null);
        }
        var folder = Path.Combine(MatchFolder, Guid.NewGuid().ToString("N") + ".work");
        var kept = false;
        try
        {
            Directory.CreateDirectory(folder);
            var (contents, problem) = await MatchFiles.UnpackAsync(body, folder, options.Value.MatchMaxBytes, cancellationToken);
            if (contents is null) return new(null, problem);
            var id = MatchFiles.Id(contents, _matchRenderer.Value);
            (var status, kept) = QueueMatch(id, folder);
            return new(status);
        }
        finally
        {
            Interlocked.Decrement(ref _matchUploads);
            if (!kept) DeleteFolderQuietly(folder);
        }
    }

    // The match's job, and whether it is a new one (which then has the folder)
    private (JobStatus Status, bool Queued) QueueMatch(string id, string folder)
    {
        var caller = Activity.Current?.GetTagItem(CallerKeys.SpanTag) as string;
        void Count(string outcome) => RenderTelemetry.Jobs.Add(1, new KeyValuePair<string, object?>("outcome", outcome), Caller(caller), MatchKind);
        if (File.Exists(MatchPath(id)))
        {
            Count("cached");
            return (new JobStatus(id, JobState.Done, null, DateTimeOffset.UtcNow), false);
        }
        var queued = new JobStatus(id, JobState.Queued, null, DateTimeOffset.UtcNow);
        var current = _matches.AddOrUpdate(id, queued, (_, existing) => existing.State is JobState.Queued or JobState.Running ? existing : queued);
        if (!ReferenceEquals(current, queued))
        {
            Count("joined");
            return (current, false);
        }
        Interlocked.Increment(ref _matchesWaiting);
        _work.TryAdd(new QueuedMatch(id, folder, Activity.Current?.Context ?? default, caller), WorkClass.Match);
        return (queued, true);
    }

    private static readonly KeyValuePair<string, object?> MatchKind = new("kind", "match");

    // Puts a match off while the machine has no room for it, its slot free for others meanwhile; whether it did.
    private bool PutOff(QueuedMatch job, CancellationToken cancellationToken)
    {
        var o = options.Value;
        if (!MachineMemory.Below(o.MatchNeedsMemoryMb, o.MemoryInfoPath)) return false;
        var since = job.Since ?? DateTimeOffset.UtcNow;
        if (DateTimeOffset.UtcNow - since >= TimeSpan.FromMinutes(o.MatchWaitsMinutes))
        {
            logger.LogWarning("Match {Id} given up: the machine had less than {Needed} MB left since {Since}", job.Id, o.MatchNeedsMemoryMb, since);
            Interlocked.Decrement(ref _matchesWaiting);
            _matches[job.Id] = new JobStatus(job.Id, JobState.Failed, MachineMemory.NoRoom, DateTimeOffset.UtcNow);
            RenderTelemetry.Jobs.Add(1, new KeyValuePair<string, object?>("outcome", "no_memory"), Caller(job.Caller), MatchKind);
            DeleteFolderQuietly(job.Folder);
            return true;
        }
        if (job.Since is null) logger.LogInformation("Match {Id} waits: the machine has less than {Needed} MB left", job.Id, o.MatchNeedsMemoryMb);
        _ = Again();
        return true;

        async Task Again()
        {
            try
            {
                await Task.Delay(TimeSpan.FromSeconds(Math.Max(1, o.MatchLooksSeconds)), cancellationToken);
                _work.TryAdd(job with { Since = since }, WorkClass.Match);
            }
            catch (OperationCanceledException) { }
        }
    }

    private async Task RunMatch(QueuedMatch job, CancellationToken cancellationToken)
    {
        if (PutOff(job, cancellationToken)) return;
        var (id, folder, parent, caller, _) = job;
        var partial = Path.Combine(MatchFolder, id + ".partial.blend");
        Interlocked.Decrement(ref _matchesWaiting);
        _matches[id] = new JobStatus(id, JobState.Running, null, DateTimeOffset.UtcNow);
        using var activity = RenderTelemetry.Source.StartActivity("match", ActivityKind.Internal, parent);
        if (caller is not null) activity?.SetTag(CallerKeys.SpanTag, caller);
        activity?.SetTag("render.id", id);
        activity?.SetTag("render.output", "match");
        var started = Stopwatch.GetTimestamp();
        void Record(string outcome)
        {
            RenderTelemetry.Jobs.Add(1, new KeyValuePair<string, object?>("outcome", outcome), Caller(caller), MatchKind);
            RenderTelemetry.Duration.Record(Stopwatch.GetElapsedTime(started).TotalSeconds, new KeyValuePair<string, object?>("outcome", outcome), Caller(caller), MatchKind);
            activity?.SetTag("render.outcome", outcome);
        }
        try
        {
            await runner.RunMatchAsync(new MatchJob(folder, await BlendOf(folder, cancellationToken)), partial, cancellationToken);
            File.Move(partial, MatchPath(id), overwrite: true);
            _matches[id] = new JobStatus(id, JobState.Done, null, DateTimeOffset.UtcNow);
            SweepMatches(DateTimeOffset.UtcNow);
            Record("done");
        }
        catch (OperationCanceledException)
        {
            _matches.TryRemove(id, out _);
            Record("cancelled");
        }
        catch (Exception e)
        {
            // The caller is told the reason when it is one of ours (the map's), else only that it failed
            logger.LogError(e, "Match {Id} failed", id);
            activity?.SetStatus(ActivityStatusCode.Error);
            _matches[id] = new JobStatus(id, JobState.Failed, e is CourtRefusedException or CourtFailedException ? e.Message : MatchFailureMessage, DateTimeOffset.UtcNow);
            Record("failed");
        }
        finally
        {
            DeleteQuietly(partial);
            DeleteFolderQuietly(folder);
        }
    }

    // The map's own Blender file, as POST /blends makes it: the one in the cache, or made now and kept there.
    private async Task<string> BlendOf(string folder, CancellationToken cancellationToken)
    {
        var map = Path.Combine(folder, MatchFiles.Map);
        var probes = Path.Combine(folder, MatchFiles.LightProbes);
        var id = new CourtRequest
        {
            Map = await File.ReadAllBytesAsync(map, cancellationToken),
            LightProbes = await File.ReadAllBytesAsync(probes, cancellationToken),
            Blend = true,
        }.Id(_courtRenderer.Value);
        var blend = BlendPath(id);
        if (File.Exists(blend))
        {
            TouchCourt(id);
            return blend;
        }
        var o = options.Value;
        var partial = Path.Combine(CourtFolder, id + ".match.partial.blend");
        Directory.CreateDirectory(CourtFolder);
        try
        {
            var counts = await runner.RunCourtAsync(new CourtJob(map, null, false, o.CourtMaxObjects, o.CourtMaxPictures, o.CourtMaxMegapixels * 1_000_000L, probes, true), partial, cancellationToken);
            await File.WriteAllTextAsync(CourtCountsPath(id), JsonSerializer.Serialize(counts), cancellationToken);
            File.Move(partial, blend, overwrite: true);
            return blend;
        }
        finally { DeleteQuietly(partial); }
    }

    // A finished match is kept for MatchDays, and only the newest MatchMaxKept: each is most of a GB.
    private void SweepMatches(DateTimeOffset now)
    {
        if (!Directory.Exists(MatchFolder)) return;
        var cutoff = now.AddDays(-Math.Max(1, options.Value.MatchDays)).UtcDateTime;
        var kept = new DirectoryInfo(MatchFolder).EnumerateFiles("*.blend").Where(f => !f.Name.EndsWith(".partial.blend", StringComparison.Ordinal)).OrderByDescending(f => f.LastWriteTimeUtc).ToList();
        foreach (var file in kept.Where((f, i) => i >= Math.Max(1, options.Value.MatchMaxKept) || f.LastWriteTimeUtc < cutoff))
        {
            DeleteQuietly(file.FullName);
            _matches.TryRemove(Path.GetFileNameWithoutExtension(file.Name), out _);
        }
    }

    // What matches were being made from when the last process ended: nothing would read or delete it.
    private void DropLeftoverMatches()
    {
        if (!Directory.Exists(MatchFolder)) return;
        foreach (var folder in Directory.EnumerateDirectories(MatchFolder, "*.work")) DeleteFolderQuietly(folder);
        foreach (var file in Directory.EnumerateFiles(MatchFolder, "*.partial.blend")) DeleteQuietly(file);
    }

    private void DeleteFolderQuietly(string folder)
    {
        try { if (Directory.Exists(folder)) Directory.Delete(folder, recursive: true); }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { logger.LogWarning(e, "Deleting {Path} failed", folder); }
    }
}
