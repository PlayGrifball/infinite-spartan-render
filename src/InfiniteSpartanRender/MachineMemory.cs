using System.Globalization;

namespace InfiniteSpartanRender;

// The memory the whole machine has left, not the container: a container's limit can be more than its machine has free, and a machine
// that runs out ends other programs, or stops answering, before the limit is reached.
public static class MachineMemory
{
    public const string RanLow = "The server ran low on memory, and this was stopped to keep it running; ask again later.";
    public const string NoRoom = "The server had no memory to spare for a match for a long while; ask again later.";

    private const string Line = "MemAvailable:";

    // What `path` (/proc/meminfo) says new work could take, in MB; null where the system does not say (then nothing waits or stops for it)
    public static long? AvailableMb(string path)
    {
        try
        {
            var line = File.ReadLines(path).FirstOrDefault(l => l.StartsWith(Line, StringComparison.Ordinal));
            var kilobytes = line?[Line.Length..].Trim().Split(' ')[0];
            return long.TryParse(kilobytes, NumberStyles.None, CultureInfo.InvariantCulture, out var kb) ? kb / 1024 : null;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException)
        {
            return null;
        }
    }

    // Whether the machine has less than `mb` left; 0 asks for nothing
    public static bool Below(long mb, string path) => mb > 0 && AvailableMb(path) < mb;
}
