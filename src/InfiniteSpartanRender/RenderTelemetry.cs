using System.Diagnostics;
using System.Diagnostics.Metrics;

namespace InfiniteSpartanRender;

// One ActivitySource and Meter for the service; exported over OTLP when OTEL_EXPORTER_OTLP_ENDPOINT is set.
public static class RenderTelemetry
{
    public const string Name = "InfiniteSpartanRender";

    public static readonly ActivitySource Source = new(Name);
    public static readonly Meter Meter = new(Name);

    // outcome: done, failed, cached (answered from the cache), joined (the same loadout was already queued or running), rejected (queue full). caller: the name of the API key the request carried, or none.
    public static readonly Counter<long> Jobs = Meter.CreateCounter<long>("spartan_render.jobs", description: "Render requests by outcome");

    // phase: import, materials, pose, mesh, bake, export, scene, render (a bake is recorded once per mesh and texture).
    public static readonly Histogram<double> PhaseDuration = Meter.CreateHistogram<double>("spartan_render.phase_duration", unit: "s", description: "Time one stage of a render took, by phase and output");

    // Bytes, so with bounds of their own: the default ones end at 10,000
    private static readonly InstrumentAdvice<long> Megabytes = new() { HistogramBucketBoundaries = [.. new long[] { 128, 256, 512, 1024, 1536, 2048, 3072, 4096, 5120, 6144, 8192, 10240, 12288, 16384 }.Select(m => m * 1024 * 1024)] };
    private static readonly InstrumentAdvice<double> BakeSeconds = new() { HistogramBucketBoundaries = [0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1, 1.5, 2, 3, 5, 10, 30] };

    // Blender's own memory at its highest within a stage; the pictures it held as the stage ended; the graphics card's memory in use then.
    public static readonly Histogram<long> PhaseMemory = Meter.CreateHistogram("spartan_render.phase_memory", unit: "By", description: "Blender's highest memory within one stage of a render, by phase and output", advice: Megabytes);
    public static readonly Histogram<long> PhasePictures = Meter.CreateHistogram("spartan_render.phase_pictures", unit: "By", description: "Memory of the pictures Blender held as a stage ended, by phase and output", advice: Megabytes);
    public static readonly Histogram<long> PhaseCardMemory = Meter.CreateHistogram("spartan_render.phase_card_memory", unit: "By", description: "The graphics card's memory in use as a stage ended, by phase and output", advice: Megabytes);

    // device: gpu, cpu. pass: diffuse, roughness, normal, emit. part (on the card): mesh, draw, read, margin, store.
    public static readonly Histogram<double> BakeDuration = Meter.CreateHistogram("spartan_render.bake_duration", unit: "s", description: "Time one texture took to bake, by device, pass, side and output", advice: BakeSeconds);
    public static readonly Histogram<double> BakePartDuration = Meter.CreateHistogram("spartan_render.bake_part_duration", unit: "s", description: "Time one part of a bake on the graphics card took, by part, side and output", advice: BakeSeconds);

    public static readonly Histogram<double> Duration = Meter.CreateHistogram<double>("spartan_render.duration", unit: "s", description: "Time a render took, by outcome");
}
