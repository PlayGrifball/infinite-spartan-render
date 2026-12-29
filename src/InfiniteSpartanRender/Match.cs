using System.Formats.Tar;
using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;

namespace InfiniteSpartanRender;

// What a match's Blender file is made from: the folder POST /matches was unpacked to, and the map's own Blender file.
public sealed record MatchJob(string Folder, string Blend);

// What POST /matches takes: a tar (application/x-tar) of the match's replay and the models it plays with, by fixed names.
public static partial class MatchFiles
{
    public const string ContentType = "application/x-tar";
    public const string Map = "map.mvar";
    public const string LightProbes = "lightprobes.blob";

    // Every match has these (the light probes too: what is no part of the map is lit by them alone); what else it may have; and a player's three models, by the player's id in the replay.
    private static readonly string[] Needed =
    [
        "replay.json", Map, LightProbes, "court.glb", "ball.glb", "clips-hammer.glb", "clips-sword.glb", "clips-ball.glb", "fpclips-hammer.glb", "fpclips-sword.glb", "fpclips-ball.glb",
    ];

    private static readonly string[] Optional = ["clips-shared.glb", "thruster.glb", "sounds.glb", "medals.glb", "goals.json"];
    private static readonly string[] Models = ["full", "lite", "fp"];

    [GeneratedRegex(@"^(?<model>full|lite|fp)-(?<player>\d{1,3})\.glb$", RegexOptions.ExplicitCapture, 1000)]
    private static partial Regex Player();

    // Unpacks a posted match into `folder` as it comes in (hundreds of MB, never in memory): what it is (the same files
    // always give the same), or what is wrong with it.
    public static async Task<(string? Contents, string? Problem)> UnpackAsync(Stream body, string folder, long mostBytes, CancellationToken cancellationToken)
    {
        var hashes = new SortedDictionary<string, string>(StringComparer.Ordinal);
        var left = mostBytes;
        try
        {
            await using var tar = new TarReader(body, leaveOpen: true);
            while (await tar.GetNextEntryAsync(copyData: false, cancellationToken) is { } entry)
            {
                if (entry.EntryType is TarEntryType.GlobalExtendedAttributes) continue;
                var name = entry.Name;
                // Only names of ours: none of them leads out of the folder
                if (entry.EntryType is not (TarEntryType.RegularFile or TarEntryType.V7RegularFile) || !IsOurs(name) || hashes.ContainsKey(name))
                    return (null, $"a match has no file \"{Shown(name)}\", or has it twice");
                left -= entry.Length;
                if (left < 0) return (null, $"a match is at most {(mostBytes / 1024 / 1024).ToString(CultureInfo.InvariantCulture)} MB");
                hashes[name] = await KeepAsync(entry.DataStream ?? Stream.Null, Path.Combine(folder, name), cancellationToken);
            }
        }
        catch (Exception e) when (e is InvalidDataException or EndOfStreamException or FormatException)
        {
            return (null, "the body must be a whole tar file");
        }
        return Missing(hashes.Keys) is { } missing ? (null, $"the match lacks {missing}")
            : (string.Concat(hashes.Select(f => $"{f.Key}\t{f.Value}\n")), null);
    }

    private static bool IsOurs(string name) => Needed.Contains(name) || Optional.Contains(name) || Player().IsMatch(name);

    private static string Shown(string name) => new([.. name.Take(60).Where(c => !char.IsControl(c))]);

    private static string? Missing(SortedDictionary<string, string>.KeyCollection names)
    {
        if (Needed.FirstOrDefault(name => !names.Contains(name)) is { } needed) return needed;
        var players = names.Select(name => Player().Match(name)).Where(m => m.Success).Select(m => m.Groups["player"].Value).ToHashSet();
        return players.Count == 0 ? "its players' models (full-<id>.glb, lite-<id>.glb and fp-<id>.glb)"
            : players.SelectMany(id => Models.Select(model => $"{model}-{id}.glb")).FirstOrDefault(name => !names.Contains(name));
    }

    private static async Task<string> KeepAsync(Stream data, string path, CancellationToken cancellationToken)
    {
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        await using var file = File.Create(path);
        var buffer = new byte[81920];
        int read;
        while ((read = await data.ReadAsync(buffer, cancellationToken)) > 0)
        {
            hash.AppendData(buffer, 0, read);
            await file.WriteAsync(buffer.AsMemory(0, read), cancellationToken);
        }
        return Convert.ToHexString(hash.GetHashAndReset());
    }

    // The same match made by the same scripts always maps to the same id.
    public static string Id(string contents, string renderer)
        => Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes($"match\n{renderer}\n{contents}")))[..32].ToLowerInvariant();
}
