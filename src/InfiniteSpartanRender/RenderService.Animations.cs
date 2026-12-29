using System.Collections.Concurrent;
using System.Diagnostics;

namespace InfiniteSpartanRender;

// An animation export waiting for a slot; with no job it is an object's model (GET /objects/ball, GET /objects/thruster), named
// by `Object`, which waits and is kept the same way.
public sealed record QueuedAnimations(string Id, AnimationsJob? Animations, string? Object, ActivityContext Parent, string? Caller) : QueuedWork(Id, Parent, Caller);

// The game's own clips for a weapon class (GET /spartan-animations/{weaponClass}): made once, in the same queue and
// slots as the renders, and kept in the cache under the same sweep.
// An object's model (GET /objects/ball, GET /objects/thruster) is made and kept the same way: it is one more file of the same kind.
public sealed partial class RenderService
{
    public const string AnimationsFailureMessage = "Making the animations failed; ask again in a minute, and report it if it keeps failing.";
    public const string BallObject = "ball";
    public const string ThrusterObject = "thruster";

    public static string ObjectFailureMessage(string name) => $"Making the {name} failed; ask again in a minute, and report it if it keeps failing.";

    // How long a failed export stands before asking again tries once more
    private static readonly TimeSpan AnimationsRetry = TimeSpan.FromMinutes(1);

    private static readonly KeyValuePair<string, object?> AnimationsKind = new("kind", "animations");

    private readonly ConcurrentDictionary<string, JobStatus> _animations = new();

    // The export script, gameplay.py, vecmath.py and firstperson.py beside it, the ragdoll and the game data: a change to any makes every file again.
    private readonly Lazy<string> _animationsRenderer = new(() =>
    {
        var script = options.Value.AnimationsScriptPath;
        var folder = Path.GetDirectoryName(script) ?? "";
        return CacheGeneration.RendererKey(FilesHash(script, Path.Combine(folder, "gameplay.py"), Path.Combine(folder, "vecmath.py"), Path.Combine(folder, "firstperson.py"), Path.Combine(options.Value.DataDirectory, CacheGeneration.RagdollFile)), data.Version);
    }, LazyThreadSafetyMode.PublicationOnly);

    // An object is made by the court script (court.py, with forge.py, rig.py, coating.py and hardlight.py beside it) and the game data.
    private readonly Lazy<string> _objectsRenderer = new(() =>
    {
        var script = options.Value.CourtScriptPath;
        var folder = Path.GetDirectoryName(script) ?? "";
        return CacheGeneration.RendererKey(FilesHash(script, Path.Combine(folder, "forge.py"), Path.Combine(folder, "rig.py"), Path.Combine(folder, "coating.py"), Path.Combine(folder, "hardlight.py")), data.Version);
    }, LazyThreadSafetyMode.PublicationOnly);

    // An object's file name starts with this (not "ball-": those are the animations of the ball weapon class) and it is kept in a folder of its own.
    private const string ObjectPrefix = "object-";

    // A folder of their own in the cache, so no render id answers for one.
    private string AnimationsFolder => Path.Combine(options.Value.CacheDirectory, "animations");

    private string ObjectsFolder => Path.Combine(options.Value.CacheDirectory, "objects");

    private string FolderOf(string id) => id.StartsWith(ObjectPrefix, StringComparison.Ordinal) ? ObjectsFolder : AnimationsFolder;

    private string AnimationsPath(string id) => Path.Combine(FolderOf(id), id + ".glb");

    // Without the Spartan's clips in the data folder none can be exported.
    public bool HasAnimationData => Directory.Exists(Path.Combine(options.Value.DataDirectory, "anims", "spartan_armor"));

    // Without Forge's object list the ball's model cannot be found.
    public bool HasBallData => File.Exists(Path.Combine(options.Value.DataDirectory, "forge_objects.json"));

    // The Thruster's model (its tag's id), which a data folder made before its recipe had that step lacks.
    public bool HasThrusterData => File.Exists(Path.Combine(options.Value.DataDirectory, "models", "1896936491.ekur"));

    // The first-person clips are a folder of their own.
    public bool HasFirstPersonAnimationData => Directory.Exists(Path.Combine(options.Value.DataDirectory, "anims", "spartan_fp"));

    // The file when it is in the cache; otherwise the export is queued (once, however many ask) and the caller asks again.
    // firstPerson: the class's first-person clips (GET /first-person-animations), a file of their own ("fp-" before its name).
    public AnimationsAnswer Animations(string weaponClass, bool crouch, bool firstPerson = false) => firstPerson
        ? Exported($"fp-{weaponClass}-{_animationsRenderer.Value}", HasFirstPersonAnimationData, new AnimationsJob(weaponClass, false, FirstPerson: true))
        : Exported($"{weaponClass}{(crouch ? "-crouch" : "")}-{_animationsRenderer.Value}", HasAnimationData, new AnimationsJob(weaponClass, crouch));

    // The ball's model (GET /objects/ball), the same way, and the Thruster's (GET /objects/thruster).
    public AnimationsAnswer Ball() => ExportedObject(BallObject, HasBallData);

    public AnimationsAnswer Thruster() => ExportedObject(ThrusterObject, HasThrusterData);

    // The replay's sounds (GET /objects/sounds): the data folder's recipe makes the file whole, so it is answered from there.
    public AnimationsAnswer Sounds() => OwnFile("sounds", "replay.glb");

    // The medals' pictures (GET /objects/medals), the same way.
    public AnimationsAnswer Medals() => OwnFile("medals", "medals.glb");

    private AnimationsAnswer OwnFile(string folder, string name)
    {
        var path = Path.Combine(options.Value.DataDirectory, folder, name);
        return File.Exists(path) ? new(AnimationsState.Ready, Path.GetFullPath(path)) : new(AnimationsState.NoData);
    }

    private AnimationsAnswer ExportedObject(string name, bool hasData) => Exported($"{ObjectPrefix}{name}-{_objectsRenderer.Value}", hasData, null, name);

    private static KeyValuePair<string, object?> KindOf(string? name) => name is null ? AnimationsKind : new("kind", name);

    private AnimationsAnswer Exported(string id, bool hasData, AnimationsJob? job, string? name = null)
    {
        var kind = KindOf(name);
        var caller = Activity.Current?.GetTagItem(CallerKeys.SpanTag) as string;
        void Count(string outcome) => RenderTelemetry.Jobs.Add(1, new KeyValuePair<string, object?>("outcome", outcome), Caller(caller), kind);
        if (File.Exists(AnimationsPath(id)))
        {
            Count("cached");
            return new(AnimationsState.Ready, AnimationsPath(id));
        }
        if (!hasData) return new(AnimationsState.NoData);

        var now = DateTimeOffset.UtcNow;
        var queued = new JobStatus(id, JobState.Queued, null, now);
        var current = _animations.AddOrUpdate(id, queued, (_, existing) => StillStands(existing, now) ? existing : queued);
        if (!ReferenceEquals(current, queued))
        {
            if (current.State == JobState.Failed) return new(AnimationsState.Failed);
            Count("joined");
            return new(AnimationsState.Building, RetryAfter: 5);
        }
        if (_work.TryAdd(new QueuedAnimations(id, job, name, Activity.Current?.Context ?? default, caller), WorkClass.Animations, MostRenders))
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
        var (id, animations, name, parent, caller) = job;
        var folder = FolderOf(id);
        var kind = KindOf(name);
        var partial = Path.Combine(folder, id + ".partial.glb");
        _animations[id] = new JobStatus(id, JobState.Running, null, DateTimeOffset.UtcNow);
        using var activity = RenderTelemetry.Source.StartActivity(name ?? "animations", ActivityKind.Internal, parent);
        if (caller is not null) activity?.SetTag(CallerKeys.SpanTag, caller);
        activity?.SetTag("render.id", id);
        activity?.SetTag("render.output", name ?? "animations");
        var started = Stopwatch.GetTimestamp();
        void Record(string outcome)
        {
            RenderTelemetry.Jobs.Add(1, new KeyValuePair<string, object?>("outcome", outcome), Caller(caller), kind);
            RenderTelemetry.Duration.Record(Stopwatch.GetElapsedTime(started).TotalSeconds, new KeyValuePair<string, object?>("outcome", outcome), Caller(caller), kind);
            activity?.SetTag("render.outcome", outcome);
        }
        try
        {
            Directory.CreateDirectory(folder);
            await (animations is null ? runner.RunObjectAsync(name!, partial, cancellationToken) : runner.RunAnimationsAsync(animations, partial, cancellationToken));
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
            logger.LogError(e, "Export {Id} failed", id);
            activity?.SetStatus(ActivityStatusCode.Error);
            Record("failed");
            File.Delete(partial);
            _animations[id] = new JobStatus(id, JobState.Failed, name is null ? AnimationsFailureMessage : ObjectFailureMessage(name), DateTimeOffset.UtcNow);
        }
    }
}
