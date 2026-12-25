using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;
using Microsoft.AspNetCore.Http.Features;

namespace InfiniteSpartanRender;

// What POST /courts takes: a Forge map file, and how far around its court (the map's origin) to export: no radius
// is the whole map.
public sealed record CourtRequest
{
    public const int MaxMapBytes = 32 * 1024 * 1024;
    // A map's baked light probes: Sigma Stadium's are 7 MB.
    public const int MaxLightProbesBytes = 32 * 1024 * 1024;
    // What RenderOptions.CourtMaxRadius is unless set.
    public const double DefaultMaxRadius = 1000;

    // The map file (map.mvar), base64 in JSON.
    public byte[]? Map { get; init; }
    // The map's baked light probes (lightprobes.blob, which the game keeps beside the map's file), base64 in JSON. Null
    // or left out: a court without them.
    public byte[]? LightProbes { get; init; }
    // Engine units (10 ft each) around the map's origin, measured on the ground, exported in whole units
    // (WholeRadius). Null or left out: every object of the map.
    public double? Radius { get; init; }
    // Draco-compressed meshes: a file several times smaller, which a three.js GLTFLoader reads only with a DRACOLoader set.
    public bool Draco { get; init; }
    // A Blender file (.blend) in place of the GLB: what POST /blends asks for, never the body itself.
    [JsonIgnore]
    public bool Blend { get; init; }

    // The radius a court is exported at and named by: whole engine units, so 30, 30.001 and 30.002 are one court and
    // one export, not three. (A method: a property would be part of the request's schema.)
    public double? WholeRadius() => Radius is { } radius ? Math.Round(radius, MidpointRounding.AwayFromZero) : null;

    public string? Validate(double maxRadius = DefaultMaxRadius)
    {
        if (Map is not { Length: > 0 }) return "map is required: the map file (map.mvar) as base64";
        return Radius is null || (Radius >= 1 && Radius <= maxRadius) ? null
            : $"radius must be between 1 and {maxRadius.ToString(CultureInfo.InvariantCulture)} (engine units), or left out for the whole map";
    }

    // The same map, radius (in whole units) and compression always map to the same id. `renderer` names the court script, the Ekur and
    // the game data that make the file, so a change to any of them never serves a file made before it.
    public string Id(string renderer = "")
    {
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        hash.AppendData(Encoding.UTF8.GetBytes($"court\n{renderer}\n{WholeRadius()?.ToString("R", CultureInfo.InvariantCulture) ?? "whole"}\n{Draco}\n"));
        // Only a Blender file: the id of a court stays what it was
        if (Blend) hash.AppendData("blend\n"u8);
        hash.AppendData(Map ?? []);
        // Only a court that has them: the id of one without stays what it was
        if (LightProbes is { Length: > 0 } probes)
        {
            hash.AppendData("\nlight probes\n"u8);
            hash.AppendData(probes);
        }
        return Convert.ToHexString(hash.GetHashAndReset())[..32].ToLowerInvariant();
    }
}

// The job file court.py reads: where the map file is, the radius (null: the whole map) and whether to compress the meshes, and how much the
// court may be before the script refuses it (0: no limit): the map's objects within the radius, the pictures to bake
// and their pixels together. LightProbes is where the map's light probes are, null for a court without them. Blend: a Blender file, not a GLB.
public sealed record CourtJob(string Map, double? Radius, bool Draco, int MaxObjects = 0, int MaxPictures = 0, long MaxPixels = 0, string? LightProbes = null, bool Blend = false);

// What became of the map's objects within the radius: Placed are in the GLB, Skipped are the ones whose model file the
// data folder lacks, and the rest have nothing to show (Forge's own markers, such as spawns). Models is how many
// different models were read for them.
public sealed record CourtCounts(int Objects, int Placed, int Skipped, int Models)
{
    // Set when the export left none of the map's objects out: how far from the map's origin (engine units, on the
    // ground) the furthest of them is placed. Such a court is the whole map's, whatever radius was asked for, and any
    // radius that reaches as far gives the same file. Kept with the counts; not part of the API's answer.
    public double? Extent { get; init; }

    // court.py prints "ISR_COURT_WHOLE <extent>" before its summary when a radius took every object of the map.
    private static readonly Regex WholeLine = new(@"^ISR_COURT_WHOLE (\d{1,9})$", RegexOptions.Compiled, TimeSpan.FromSeconds(1));

    public static double? ParseExtent(string? line)
        => line is not null && WholeLine.Match(line) is { Success: true } m ? double.Parse(m.Groups[1].Value, CultureInfo.InvariantCulture) : null;

    // court.py prints "ISR_COURT objects <n> placed <n> skipped <n> models <n> instances <n>" once the GLB is written.
    private static readonly Regex Line = new(@"^ISR_COURT objects (\d{1,9}) placed (\d{1,9}) skipped (\d{1,9}) models (\d{1,9})( instances \d{1,9})?$", RegexOptions.Compiled, TimeSpan.FromSeconds(1));

    public static CourtCounts? Parse(string? line)
    {
        if (line is null || Line.Match(line) is not { Success: true } m) return null;
        int At(int group) => int.Parse(m.Groups[group].Value, CultureInfo.InvariantCulture);
        return new CourtCounts(At(1), At(2), At(3), At(4));
    }
}

// The map itself can never give a court (court.py prints "ISR_COURT_REFUSED <reason>": it could not be read, has
// nothing within the radius, or is more than a court may be): the reason is ours, a fixed sentence, so unlike
// Blender's own output it is shown to the caller, and the same request is not exported again.
public sealed class CourtRefusedException(string reason) : Exception(reason)
{
    public const string Prefix = "ISR_COURT_REFUSED ";
}

// An export that failed for a reason that is not the map's own (court.py prints "ISR_COURT_FAILED <reason>": the data
// folder lacks what the map needs, the map's read hung; or the export ran out of time): the reason is ours too and is
// shown to the caller, but it is a failure of the service, and the same request is tried again when asked again.
public sealed class CourtFailedException(string reason, Exception? inner = null) : Exception(reason, inner)
{
    public const string Prefix = "ISR_COURT_FAILED ";

    public static string TookTooLong(int seconds, bool wholeMap) =>
        $"The court took longer than {seconds.ToString(CultureInfo.InvariantCulture)} seconds to export: ask again, or for {(wholeMap ? "a part of the map (a radius)" : "a smaller radius")}.";
}

public sealed record CourtStatus(string Id, JobState State, string? Error, CourtCounts? Counts);

// The answer of POST /courts and GET /courts/{id}; the counts are there once the court is done.
public sealed record CourtResponse(string Id, string State, string? Error, int? Objects, int? Placed, int? Skipped, int? Models)
{
    public static CourtResponse From(CourtStatus status) => new(status.Id, status.State.ToString().ToLowerInvariant(), status.Error,
        status.Counts?.Objects, status.Counts?.Placed, status.Counts?.Skipped, status.Counts?.Models);
}

public static class CourtEndpoint
{
    // The map and its light probes as base64 (4 characters for 3 bytes) and the JSON around them.
    public const long MaxBodyBytes = (CourtRequest.MaxMapBytes + 2L) / 3 * 4 + (CourtRequest.MaxLightProbesBytes + 2L) / 3 * 4 + 4096;

    public const string BlendType = "application/x-blender";

    public const string TooLarge = "map is at most 32 MB";
    public const string ProbesTooLarge = "lightProbes is at most 32 MB";

    // Reads what is left of a request that is answered without its map and throws it away (nothing is kept in
    // memory), so the answer reaches a caller that is still sending: a server that answers and closes with the body
    // unread breaks the caller's send, and the caller sees that instead of the answer. A body longer than any map is
    // not read (its sender gets 413).
    public static async Task DiscardAsync(HttpContext context)
    {
        if (context.Request.ContentLength > MaxBodyBytes) return;
        if (context.Features.Get<IHttpMaxRequestBodySizeFeature>() is { IsReadOnly: false } limit) limit.MaxRequestBodySize = MaxBodyBytes;
        try
        {
            await context.Request.Body.CopyToAsync(Stream.Null, context.RequestAborted);
        }
        catch (Exception e) when (e is BadHttpRequestException or IOException or OperationCanceledException)
        {
            // The caller went away or sent more than a map: there is no one to answer, or the server ends it
        }
    }

    // Reads the posted request, or says why not (the status and the message). The body is read here, not bound by the
    // framework: a map is larger than the server's default body limit, and a body that is not ours gets our message.
    public static async Task<(CourtRequest? Request, int Status, string? Problem)> ReadAsync(HttpContext context, JsonSerializerOptions json, double maxRadius = CourtRequest.DefaultMaxRadius)
    {
        if (context.Request.ContentLength > MaxBodyBytes) return (null, StatusCodes.Status413PayloadTooLarge, TooLarge);
        if (context.Features.Get<IHttpMaxRequestBodySizeFeature>() is { IsReadOnly: false } limit) limit.MaxRequestBodySize = MaxBodyBytes;
        CourtRequest? request;
        try
        {
            request = await JsonSerializer.DeserializeAsync<CourtRequest>(context.Request.Body, json, context.RequestAborted);
        }
        catch (Exception e) when (e is JsonException or FormatException)
        {
            return (null, StatusCodes.Status400BadRequest, "the body must be JSON: { \"map\": \"<the map file as base64>\" }, with \"radius\": 30 for a part of the map");
        }
        catch (BadHttpRequestException e) when (e.StatusCode == StatusCodes.Status413PayloadTooLarge)
        {
            return (null, StatusCodes.Status413PayloadTooLarge, TooLarge);
        }
        if (request is null) return (null, StatusCodes.Status400BadRequest, "map is required: the map file (map.mvar) as base64");
        if (request.Map is { Length: > CourtRequest.MaxMapBytes }) return (null, StatusCodes.Status413PayloadTooLarge, TooLarge);
        if (request.LightProbes is { Length: > CourtRequest.MaxLightProbesBytes }) return (null, StatusCodes.Status413PayloadTooLarge, ProbesTooLarge);
        return request.Validate(maxRadius) is { } problem ? (null, StatusCodes.Status400BadRequest, problem) : (request, StatusCodes.Status200OK, null);
    }
}
