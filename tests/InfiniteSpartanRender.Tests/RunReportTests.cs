using System.Diagnostics;
using System.Diagnostics.Metrics;
using Microsoft.Extensions.Logging;

namespace InfiniteSpartanRender.Tests;

[TestFixture]
public class RunReportTests
{
    private const long Megabyte = 1024 * 1024;

    [Test]
    public void APhaseLineWithItsMemory_IsParsed()
    {
        var parsed = PhaseTiming.TryParse("ISR_PHASE export 41.10 memory=300 peak=900 pictures=48 card=7", out var phase, out var seconds, out var memory);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(parsed, Is.True);
            Assert.That((phase, seconds), Is.EqualTo(("export", 41.1)));
            Assert.That(memory, Is.EqualTo(new PhaseMemory(300, 900, 48, 7)));
        }
    }

    [Test]
    public void APhaseLineWithoutMemory_IsStillAPhase()
    {
        var parsed = PhaseTiming.TryParse("ISR_PHASE bake 1.5", out _, out _, out var memory);

        Assert.That((parsed, memory), Is.EqualTo((true, (PhaseMemory?)null)));
    }

    [Test]
    public void ABakeLine_IsParsedWithItsParts()
    {
        var bake = BakeTiming.Parse("ISR_BAKE gpu DIFFUSE 1024 0.520 draw=0.300 read=0.050")!;

        using (Assert.EnterMultipleScope())
        {
            Assert.That((bake.Device, bake.Pass, bake.Side, bake.Seconds), Is.EqualTo(("gpu", "diffuse", 1024, 0.52)));
            Assert.That(bake.Parts, Is.EquivalentTo(new Dictionary<string, double> { ["draw"] = 0.3, ["read"] = 0.05 }));
            Assert.That(BakeTiming.Parse("ISR_BAKE cpu NORMAL 512 0.400")!.Parts, Is.Empty);
        }
    }

    [TestCase("ISR_BAKE tpu DIFFUSE 1024 0.5")]
    [TestCase("ISR_BAKE gpu DIFFUSE 1024")]
    [TestCase("ISR_BAKED_ON_CPU EMIT a material")]
    [TestCase("ISR_PHASE bake 0.5")]
    public void AnythingElse_IsNoBake(string line) => Assert.That(BakeTiming.Parse(line), Is.Null);

    [Test]
    public void ARun_IsToldInOneLine_WithWhereItsTimeAndMemoryWent()
    {
        var log = new ListLogger();
        var report = new RunReport("court", null, log);
        report.Phase("bake", 10, new(1000 * Megabyte, 1500 * Megabyte, 400 * Megabyte, 2000 * Megabyte));
        report.Phase("bake", 5, new(900 * Megabyte, 1000 * Megabyte, 500 * Megabyte, 100 * Megabyte));
        report.Phase("export", 41, new(3000 * Megabyte, 3500 * Megabyte, 0, 0));
        report.Bake(new("gpu", "diffuse", 1024, 0.5, new Dictionary<string, double> { ["draw"] = 0.3, ["read"] = 0.1 }));
        report.Bake(new("cpu", "normal", 512, 2, new Dictionary<string, double>()));

        report.Tell("exited with 0");

        Assert.That(log.Lines, Has.Count.EqualTo(1));
        Assert.That(log.Lines[0], Does.StartWith("Blender court exited with 0 after ")
            .And.Contain("Seconds by stage: export 41.0, bake 15.0.")
            .And.Contain("Memory at most 3500 MB, in export; pictures 500 MB, graphics card 2000 MB.")
            .And.Contain("Baked: 1 on the cpu in 2.0 s, 1 on the gpu in 0.5 s.")
            .And.Contain("On the card: draw 0.3, read 0.1"));
    }

    [Test]
    public void AStagesMemory_AndABakesParts_AreRecorded()
    {
        var seen = new List<string>();
        using var listener = new MeterListener();
        listener.InstrumentPublished = (instrument, l) => { if (instrument.Meter.Name == RenderTelemetry.Name) l.EnableMeasurementEvents(instrument); };
        listener.SetMeasurementEventCallback<long>((i, value, tags, _) => Note(i, value, tags));
        listener.SetMeasurementEventCallback<double>((i, value, tags, _) => Note(i, value, tags));
        listener.Start();
        var report = new RunReport("report-test", null, new ListLogger());

        report.Phase("export", 2, new(1, 20, 3, 4));
        report.Bake(new("gpu", "emit", 256, 0.5, new Dictionary<string, double> { ["draw"] = 0.25 }));

        Assert.That(string.Join('\n', seen.Order(StringComparer.Ordinal)), Is.EqualTo(string.Join('\n',
            "spartan_render.bake_duration 0.5 gpu emit 256", "spartan_render.bake_part_duration 0.25 draw 256", "spartan_render.phase_card_memory 4 export",
            "spartan_render.phase_duration 2 export", "spartan_render.phase_memory 20 export", "spartan_render.phase_pictures 3 export")));

        void Note(Instrument instrument, IFormattable value, ReadOnlySpan<KeyValuePair<string, object?>> tags)
        {
            var labels = tags.ToArray();
            // Other tests' renders are recorded at the same time
            if (!labels.Contains(new("output", "report-test"))) return;
            lock (seen) seen.Add($"{instrument.Name} {value.ToString(null, System.Globalization.CultureInfo.InvariantCulture)} {string.Join(' ', labels.Where(t => t.Key != "output").Select(t => t.Value))}");
        }
    }

    [Test]
    public void TheTrace_HasEachStagesMemory_AndTheRunsPeak()
    {
        using var span = new Activity("render").Start();
        var report = new RunReport("png", span, new ListLogger());
        report.Phase("export", 2, new(1, 20, 3, 4));
        report.Tell("exited with 0");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(span.Events.Single().Tags, Does.Contain(new KeyValuePair<string, object?>("memory.peak", 20L)));
            Assert.That(span.GetTagItem("render.memory.peak"), Is.EqualTo(20L));
            Assert.That(span.GetTagItem("render.memory.peak_phase"), Is.EqualTo("export"));
        }
    }

    private sealed class ListLogger : ILogger
    {
        public List<string> Lines { get; } = [];

        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;

        public bool IsEnabled(LogLevel logLevel) => true;

        public void Log<TState>(LogLevel logLevel, EventId eventId, TState state, Exception? exception, Func<TState, Exception?, string> formatter)
            => Lines.Add(formatter(state, exception));
    }
}
