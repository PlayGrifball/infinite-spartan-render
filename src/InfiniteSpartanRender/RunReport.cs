using System.Diagnostics;
using System.Globalization;

namespace InfiniteSpartanRender;

// What one Blender run says of its stages, its memory and its bakes, for the metrics, the trace and the log. Told by
// Blender's output threads.
public sealed partial class RunReport(string output, Activity? span, ILogger logger)
{
    private readonly Lock _lock = new();
    private readonly Dictionary<string, double> _phases = [];
    private readonly Dictionary<string, (int Count, double Seconds)> _bakes = [];
    private readonly Dictionary<string, double> _parts = [];
    private readonly Stopwatch _time = Stopwatch.StartNew();
    private (string Phase, long Bytes) _peak = ("", 0);
    private long _pictures;
    private long _card;

    public void Phase(string phase, double seconds, PhaseMemory? memory)
    {
        KeyValuePair<string, object?>[] labels = [new("phase", phase), new("output", output)];
        RenderTelemetry.PhaseDuration.Record(seconds, labels);
        var tags = new ActivityTagsCollection { ["seconds"] = seconds };
        if (memory is not null)
        {
            RenderTelemetry.PhaseMemory.Record(memory.Peak, labels);
            RenderTelemetry.PhasePictures.Record(memory.Pictures, labels);
            RenderTelemetry.PhaseCardMemory.Record(memory.Card, labels);
            tags["memory.held"] = memory.Held;
            tags["memory.peak"] = memory.Peak;
            tags["memory.pictures"] = memory.Pictures;
            tags["memory.card"] = memory.Card;
        }
        span?.AddEvent(new ActivityEvent($"phase {phase}", tags: tags));
        lock (_lock)
        {
            _phases[phase] = _phases.GetValueOrDefault(phase) + seconds;
            if (memory is null) return;
            if (memory.Peak > _peak.Bytes) _peak = (phase, memory.Peak);
            _pictures = Math.Max(_pictures, memory.Pictures);
            _card = Math.Max(_card, memory.Card);
        }
    }

    public void Bake(BakeTiming bake)
    {
        RenderTelemetry.BakeDuration.Record(bake.Seconds, new("device", bake.Device), new("pass", bake.Pass), new("side", bake.Side), new("output", output));
        foreach (var (part, seconds) in bake.Parts)
            RenderTelemetry.BakePartDuration.Record(seconds, new("part", part), new("side", bake.Side), new("output", output));
        lock (_lock)
        {
            var (count, seconds) = _bakes.GetValueOrDefault(bake.Device);
            _bakes[bake.Device] = (count + 1, seconds + bake.Seconds);
            foreach (var (part, took) in bake.Parts) _parts[part] = _parts.GetValueOrDefault(part) + took;
        }
    }

    // One line for the whole run, once it ended, however it did
    public void Tell(string outcome)
    {
        lock (_lock)
        {
            span?.SetTag("render.memory.peak", _peak.Bytes);
            span?.SetTag("render.memory.peak_phase", _peak.Phase);
            if (!logger.IsEnabled(LogLevel.Information)) return;
            var bakes = string.Join(", ", _bakes.OrderBy(b => b.Key, StringComparer.Ordinal).Select(b => $"{b.Value.Count} on the {b.Key} in {Number(b.Value.Seconds)} s"));
            var (seconds, phases, parts) = (_time.Elapsed.TotalSeconds, Listed(_phases), Listed(_parts));
            var (peak, pictures, card) = (Megabytes(_peak.Bytes), Megabytes(_pictures), Megabytes(_card));
            LogRun(logger, output, outcome, seconds, phases, peak, _peak.Phase, pictures, card, bakes, parts);
        }
    }

    private static string Listed(Dictionary<string, double> seconds)
        => string.Join(", ", seconds.OrderByDescending(s => s.Value).Select(s => $"{s.Key} {Number(s.Value)}"));

    private static string Number(double seconds) => seconds.ToString("0.0", CultureInfo.InvariantCulture);

    private static long Megabytes(long bytes) => bytes / (1024 * 1024);

    [LoggerMessage(Level = LogLevel.Information, Message = "Blender {Output} {Outcome} after {Seconds:0.0} s. Seconds by stage: {Phases}. Memory at most {PeakMegabytes} MB, in {PeakPhase}; pictures {PicturesMegabytes} MB, graphics card {CardMegabytes} MB. Baked: {Bakes}. On the card: {CardParts}")]
    private static partial void LogRun(ILogger logger, string output, string outcome, double seconds, string phases, long peakMegabytes, string peakPhase, long picturesMegabytes, long cardMegabytes, string bakes, string cardParts);
}
