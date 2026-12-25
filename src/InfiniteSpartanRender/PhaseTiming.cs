using System.Globalization;
using System.Text.RegularExpressions;

namespace InfiniteSpartanRender;

// The scripts print "ISR_PHASE <name> <seconds> memory=<bytes> peak=<bytes> pictures=<bytes> card=<bytes>" as each stage ends
// (blender/telemetry.py; a script without the memory leaves it out); the names are a fixed short list (metric labels).
public static partial class PhaseTiming
{
    [GeneratedRegex(@"^ISR_PHASE ([a-z_]{1,24}) (\d+(?:\.\d+)?)(?: memory=(\d{1,15}) peak=(\d{1,15}) pictures=(\d{1,15}) card=(\d{1,15}))?$", RegexOptions.None, 1000)]
    private static partial Regex Line();

    public static bool TryParse(string? line, out string phase, out double seconds) => TryParse(line, out phase, out seconds, out _);

    public static bool TryParse(string? line, out string phase, out double seconds, out PhaseMemory? memory)
    {
        phase = "";
        seconds = 0;
        memory = null;
        if (line is null || Line().Match(line) is not { Success: true } m) return false;
        phase = m.Groups[1].Value;
        seconds = double.Parse(m.Groups[2].Value, CultureInfo.InvariantCulture);
        if (m.Groups[3].Success) memory = new(Bytes(3), Bytes(4), Bytes(5), Bytes(6));
        return true;

        long Bytes(int group) => long.Parse(m.Groups[group].Value, CultureInfo.InvariantCulture);
    }
}

// Blender's memory as a stage ended, in bytes: held then, at its highest within the stage, what of it is pictures, and
// what is in use of the graphics card's.
public sealed record PhaseMemory(long Held, long Peak, long Pictures, long Card);

// "ISR_BAKE <gpu|cpu> <pass> <side> <seconds> <part>=<seconds> ...": one texture baked, and what its time went into on the card.
public sealed partial record BakeTiming(string Device, string Pass, int Side, double Seconds, IReadOnlyDictionary<string, double> Parts)
{
    [GeneratedRegex(@"^ISR_BAKE (gpu|cpu) ([A-Z]{1,16}) (\d{1,5}) (\d+(?:\.\d+)?)((?: [a-z]{1,16}=\d+(?:\.\d+)?){0,12})$", RegexOptions.None, 1000)]
    private static partial Regex Line();

    public static BakeTiming? Parse(string line)
    {
        if (Line().Match(line) is not { Success: true } m) return null;
        var parts = m.Groups[5].Value.Split(' ', StringSplitOptions.RemoveEmptyEntries).Select(p => p.Split('='))
            .ToDictionary(p => p[0], p => Seconds(p[1]), StringComparer.Ordinal);
        return new(m.Groups[1].Value, m.Groups[2].Value.ToLowerInvariant(), int.Parse(m.Groups[3].Value, CultureInfo.InvariantCulture), Seconds(m.Groups[4].Value), parts);

        static double Seconds(string value) => double.Parse(value, CultureInfo.InvariantCulture);
    }
}
