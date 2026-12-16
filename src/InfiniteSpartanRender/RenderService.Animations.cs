using System.Collections.Concurrent;
using System.Diagnostics;

namespace InfiniteSpartanRender;

// An animation export waiting for a slot.
public sealed record QueuedAnimations(string Id, AnimationsJob Animations, ActivityContext Parent, string? Caller) : QueuedWork(Id, Parent, Caller);

// The game's own clips for a weapon class (GET /spartan-animations/{weaponClass}): made once, in the same queue and
// slots as the renders, and kept in the cache under the same sweep.
public sealed partial class RenderService
{
    public const string AnimationsFailureMessage = "Making the animations failed; ask again in a minute, and report it if it keeps failing.";

    // How long a failed export stands before asking again tries once more
    private static readonly TimeSpan AnimationsRetry = TimeSpan.FromMinutes(1);

    private static readonly KeyValuePair<string, object?> AnimationsKind = new("kind", "animations");

    private readonly ConcurrentDictionary<string, JobStatus> _animations = new();

    // The export script, vecmath.py beside it and the game data: a change to any makes every file again.
    private readonly Lazy<string> _animationsRenderer = new(() =>
    {
        var script = options.Value.AnimationsScriptPath;
        var folder = Path.GetDirectoryName(script) ?? "";
        return CacheGeneration.RendererKey(FilesHash(script, Path.Combine(folder, "vecmath.py")), data.Version);
    }, LazyThreadSafetyMode.PublicationOnly);

    // A folder of their own in the cache, so no render id answers for one.
    private string AnimationsFolder => Path.Combine(options.Value.CacheDirectory, "animations");

    private string AnimationsPath(string id) => Path.Combine(AnimationsFolder, id + ".glb");

    // Without the Spartan's clips in the data folder none can be exported.
    public bool HasAnimationData => Directory.Exists(Path.Combine(options.Value.DataDirectory, "anims", "spartan_armor"));

    // The file when it is in the cache; otherwise the export is queued (once, however many ask) and the caller asks again.
    public AnimationsAnswer Animations(string weaponClass, bool crouch)
    {
        var id = $"{weaponClass}{(crouch ? "-crouch" : "")}-{_animationsRenderer.Value}";
        var caller = Activity.Current?.GetTagItem(CallerKeys.SpanTag) as string;
        void Count(string outcome) => RenderTelemetry.Jobs.Add(1, new KeyValuePair<string, object?>("outcome", outcome), Caller(caller), AnimationsKind);
        if (File.Exists(AnimationsPath(id)))
        {
            Count("cached");
            return new(AnimationsState.Ready, AnimationsPath(id));
        }
        if (!HasAnimationData) return new(AnimationsState.NoData);

        var now = DateTimeOffset.UtcNow;
        var queued = new JobStatus(id, JobState.Queued, null, now);
        var current = _animations.AddOrUpdate(id, queued, (_, existing) => StillStands(existing, now) ? existing : queued);
        if (!ReferenceEquals(current, queued))
        {
            if (current.State == JobState.Failed) return new(AnimationsState.Failed);
            Count("joined");
            return new(AnimationsState.Building, RetryAfter: 5);
        }
        if (_work.TryAdd(new QueuedAnimations(id, new AnimationsJob(weaponClass, crouch), Activity.Current?.Context ?? default, caller), WorkClass.Animations, MostRenders))
            return new(AnimationsState.Building, RetryAfter: 5);
        _animations.TryRemove(id, out _);
        Count("rejected");
        return new(AnimationsState.QueueFull, RetryAfter: 60);
    }

    // An export waiting or running is joined; a failed one stands for a while, then is tried again; a done one whose
    // file is gone (swept) is made again.
    private static bool StillStands(JobStatus existing, DateTimeOffset now) => existing.State switch
    {
        JobState.Queued or JobState.Running => true,
        JobState.Failed => now - existing.At < AnimationsRetry,
        _ => false,
    };

    private async Task RunAnimations(QueuedAnimations job, CancellationToken cancellationToken)
    {
        var (id, animations, parent, caller) = job;
        var partial = Path.Combine(AnimationsFolder, id + ".partial.glb");
        _animations[id] = new JobStatus(id, JobState.Running, null, DateTimeOffset.UtcNow);
        using var activity = RenderTelemetry.Source.StartActivity("animations", ActivityKind.Internal, parent);
        if (caller is not null) activity?.SetTag(CallerKeys.SpanTag, caller);
        activity?.SetTag("render.id", id);
        activity?.SetTag("render.output", "animations");
        var started = Stopwatch.GetTimestamp();
        void Record(string outcome)
        {
            RenderTelemetry.Jobs.Add(1, new KeyValuePair<string, object?>("outcome", outcome), Caller(caller), AnimationsKind);
            RenderTelemetry.Duration.Record(Stopwatch.GetElapsedTime(started).TotalSeconds, new KeyValuePair<string, object?>("outcome", outcome), Caller(caller), AnimationsKind);
            activity?.SetTag("render.outcome", outcome);
        }
        try
        {
            Directory.CreateDirectory(AnimationsFolder);
            await runner.RunAnimationsAsync(animations, partial, cancellationToken);
            File.Move(partial, AnimationsPath(id), overwrite: true);
            Record("done");
            _animations[id] = new JobStatus(id, JobState.Done, null, DateTimeOffset.UtcNow);
        }
        catch (OperationCanceledException)
        {
            File.Delete(partial);
            _animations.TryRemove(id, out _);
            Record("cancelled");
        }
        catch (Exception e)
        {
            logger.LogError(e, "Animations {Id} failed", id);
            activity?.SetStatus(ActivityStatusCode.Error);
            Record("failed");
            File.Delete(partial);
            _animations[id] = new JobStatus(id, JobState.Failed, AnimationsFailureMessage, DateTimeOffset.UtcNow);
        }
    }
}
