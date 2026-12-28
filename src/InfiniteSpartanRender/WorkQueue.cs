using System.Threading.Channels;

namespace InfiniteSpartanRender;

// What a freed slot takes first: an animation file (seconds, and a viewer waits for it), then a Spartan a person asked
// for, then a court (minutes), then a match's Blender file (minutes more), then every other Spartan (a re-render nobody
// is waiting on).
public enum WorkClass { Animations, Asked, Court, Match, Background }

// The jobs waiting for a slot, by class: the first of the highest class that has any is taken, and within a class
// the one that came first. Nothing that runs is interrupted.
public sealed class WorkQueue
{
    private readonly Lock _lock = new();
    private readonly LinkedList<QueuedWork>[] _waiting = [new(), new(), new(), new(), new()];
    // One token for each job added: what WaitAsync waits for. A job taken away otherwise (TakeCourts) leaves its
    // token behind, and Take then answers null once.
    private readonly Channel<bool> _added = Channel.CreateUnbounded<bool>();

    public int Count { get { lock (_lock) return _waiting.Sum(jobs => jobs.Count); } }

    // The renders and animation files waiting: every class but the courts and the matches, which have limits of their own.
    private int Renders => _waiting.Sum(jobs => jobs.Count) - _waiting[(int)WorkClass.Court].Count - _waiting[(int)WorkClass.Match].Count;

    // False when `most` renders and animation files already wait (0: no limit here).
    public bool TryAdd(QueuedWork work, WorkClass kind, int most = 0)
    {
        lock (_lock)
        {
            if (most > 0 && kind is not (WorkClass.Court or WorkClass.Match) && Renders >= most) return false;
            _waiting[(int)kind].AddLast(work);
        }
        return _added.Writer.TryWrite(true);
    }

    public async Task WaitAsync(CancellationToken cancellationToken) => await _added.Reader.ReadAsync(cancellationToken);

    public QueuedWork? Take()
    {
        lock (_lock)
        {
            foreach (var jobs in _waiting)
            {
                if (jobs.First is not { } first) continue;
                jobs.RemoveFirst();
                return first.Value;
            }
        }
        return null;
    }

    // A Spartan waiting as a background render that a person now asks for waits among the asked ones, behind those
    // already there. False when it is not waiting in the background (it runs, is done, or was asked for before).
    public bool Raise(string id)
    {
        lock (_lock)
        {
            var background = _waiting[(int)WorkClass.Background];
            for (var node = background.First; node is not null; node = node.Next)
            {
                if (node.Value.Id != id) continue;
                background.Remove(node);
                _waiting[(int)WorkClass.Asked].AddLast(node.Value);
                return true;
            }
        }
        return false;
    }

    // Every court still waiting, taken out (at shutdown: they never run).
    public IReadOnlyList<QueuedCourt> TakeCourts()
    {
        lock (_lock)
        {
            var courts = _waiting[(int)WorkClass.Court].OfType<QueuedCourt>().ToList();
            _waiting[(int)WorkClass.Court].Clear();
            return courts;
        }
    }
}
