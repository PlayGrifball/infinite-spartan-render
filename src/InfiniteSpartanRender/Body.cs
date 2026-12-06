using System.Text.Json;

namespace InfiniteSpartanRender;

// What a core's body can be: Halo's body types and the prosthetic of each limb, each list starting with the default
// (Medium, None). A core lists only the options its theme gives pieces for (Yoroi, Eaglestrike and Chimera have no body types).
public sealed record CatalogBody(IReadOnlyList<string> BodyTypes, IReadOnlyList<string> LeftArm, IReadOnlyList<string> RightArm,
    IReadOnlyList<string> LeftLeg, IReadOnlyList<string> RightLeg)
{
    public static readonly CatalogBody Default = new([Body.Medium], [Body.None], [Body.None], [Body.None], [Body.None]);
}

// A core's entry in bodies.json: each option's pieces (region id, permutation id) as the core's theme gives them.
internal sealed record BodyEntry(string Core, Dictionary<string, int[][]>? BodyTypes, Dictionary<string, int[][]>? LeftArm,
    Dictionary<string, int[][]>? RightArm, Dictionary<string, int[][]>? LeftLeg, Dictionary<string, int[][]>? RightLeg);

public static class Body
{
    public const string Medium = "Medium";
    public const string None = "None";

    // Halo's names, as its customization gives a player's body (SpartanBody): the order is the order a picker shows them in
    public static readonly IReadOnlyList<string> BodyTypes = ["Small", Medium, "Large"];
    public static readonly IReadOnlyList<string> Arms = [None, "Extremity", "Half", "Full"];
    public static readonly IReadOnlyList<string> Legs = [None, "Full"];

    private static readonly JsonSerializerOptions Web = new(JsonSerializerDefaults.Web);

    // Each core's options, from bodies.json; a file that is missing or not readable gives none (every core: the default body)
    public static IReadOnlyDictionary<string, CatalogBody> Read(string path)
    {
        try
        {
            var entries = File.Exists(path) ? JsonSerializer.Deserialize<List<BodyEntry>>(File.ReadAllText(path), Web) ?? [] : [];
            return entries.Where(e => e?.Core is not null).GroupBy(e => e.Core).ToDictionary(g => g.Key, g => Options(g.First()));
        }
        catch (Exception e) when (e is JsonException or IOException or UnauthorizedAccessException) { return new Dictionary<string, CatalogBody>(); }
    }

    private static CatalogBody Options(BodyEntry e) => new(
        Offered(BodyTypes, Medium, e.BodyTypes), Offered(Arms, None, e.LeftArm), Offered(Arms, None, e.RightArm),
        Offered(Legs, None, e.LeftLeg), Offered(Legs, None, e.RightLeg));

    // The default, and each option the entry gives pieces for, in the picker's order
    private static List<string> Offered(IReadOnlyList<string> all, string standard, Dictionary<string, int[][]>? given)
        => [.. all.Where(o => o == standard || given?.GetValueOrDefault(o) is { Length: > 0 })];
}
