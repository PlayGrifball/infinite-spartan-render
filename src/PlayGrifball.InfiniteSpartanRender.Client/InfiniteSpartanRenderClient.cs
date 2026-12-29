using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;

namespace PlayGrifball.InfiniteSpartanRender.Client;

/// <summary>The API refused or could not answer: <see cref="StatusCode"/> 400 (invalid loadout or court request), 404 (no such weapon class), 413 (map too large), 429 (rate limit), 503 (queue full, too many courts waiting or maps being sent, no Forge data for a court, or no animations in the game data).</summary>
public sealed class SpartanRenderException(HttpStatusCode statusCode, string message, TimeSpan? retryAfter = null) : Exception(message)
{
    public HttpStatusCode StatusCode { get; } = statusCode;

    /// <summary>How long the API asked to wait before trying again, when it said.</summary>
    public TimeSpan? RetryAfter { get; } = retryAfter;
}

/// <summary>Calls the Infinite Spartan Render API. A render takes minutes, so asking returns a job to wait on.</summary>
public sealed class InfiniteSpartanRenderClient(HttpClient http)
{
    private static readonly JsonSerializerOptions Json = new(JsonSerializerDefaults.Web);

    /// <summary>Asks for a render; an identical earlier request is answered from the API's cache.</summary>
    public async Task<SpartanJob> SubmitAsync(SpartanLoadout loadout, CancellationToken cancellationToken = default)
    {
        using var response = await http.PostAsJsonAsync("spartans", loadout, Json, cancellationToken);
        return await ReadAsync<SpartanJob>(response, cancellationToken);
    }

    /// <summary>The job's state, or null when the API does not know it (jobs do not survive an API restart: submit again).</summary>
    public async Task<SpartanJob?> GetJobAsync(string id, CancellationToken cancellationToken = default)
    {
        using var response = await http.GetAsync($"spartans/{Uri.EscapeDataString(id)}", cancellationToken);
        return response.StatusCode == HttpStatusCode.NotFound ? null : await ReadAsync<SpartanJob>(response, cancellationToken);
    }

    /// <summary>Polls until the job is done or failed.</summary>
    public async Task<SpartanJob> WaitAsync(SpartanJob job, TimeSpan? pollEvery = null, CancellationToken cancellationToken = default)
    {
        while (!job.IsDone && !job.IsFailed)
        {
            await Task.Delay(pollEvery ?? TimeSpan.FromSeconds(5), cancellationToken);
            job = await GetJobAsync(job.Id, cancellationToken)
                ?? throw new SpartanRenderException(HttpStatusCode.NotFound, "The API no longer knows this job (it restarted): submit the loadout again.");
        }
        return job;
    }

    /// <summary>The finished PNG or GLB of a done job.</summary>
    public async Task<byte[]> GetFileAsync(string id, CancellationToken cancellationToken = default) =>
        await DownloadAsync($"spartans/{Uri.EscapeDataString(id)}/file", cancellationToken);

    /// <summary>The finished file of a set's item.</summary>
    public async Task<byte[]> GetFileAsync(SpartanSetItem item, CancellationToken cancellationToken = default) =>
        await DownloadAsync(item.Url.TrimStart('/'), cancellationToken);

    /// <summary>Submits, waits and downloads: the file for one loadout.</summary>
    public async Task<byte[]> RenderAsync(SpartanLoadout loadout, TimeSpan? pollEvery = null, CancellationToken cancellationToken = default)
    {
        var job = await WaitAsync(await SubmitAsync(loadout, cancellationToken), pollEvery, cancellationToken);
        if (job.IsFailed) throw new SpartanRenderException(HttpStatusCode.InternalServerError, job.Error ?? "The render failed.");
        return await GetFileAsync(job.Id, cancellationToken);
    }

    /// <summary>What a loadout may name: the cores with their pieces, the coating ids and the visor titles.</summary>
    public async Task<SpartanCatalog> GetCatalogAsync(CancellationToken cancellationToken = default)
    {
        using var response = await http.GetAsync("catalog", cancellationToken);
        return await ReadAsync<SpartanCatalog>(response, cancellationToken);
    }

    /// <summary>Asks for the files of a Spartan: body and head in a stance and in the neutral one, one rigged GLB, its light model and that model's phone copy, and its first-person arms.</summary>
    public async Task<SpartanSet> SubmitSetAsync(SpartanSetRequest request, CancellationToken cancellationToken = default)
    {
        using var response = await http.PostAsJsonAsync("spartan-sets", request, Json, cancellationToken);
        return await ReadAsync<SpartanSet>(response, cancellationToken);
    }

    /// <summary>The set's state, or null when the API does not know it.</summary>
    public async Task<SpartanSet?> GetSetAsync(string id, CancellationToken cancellationToken = default)
    {
        using var response = await http.GetAsync($"spartan-sets/{Uri.EscapeDataString(id)}", cancellationToken);
        return response.StatusCode == HttpStatusCode.NotFound ? null : await ReadAsync<SpartanSet>(response, cancellationToken);
    }

    /// <summary>Polls until the whole set is done or failed.</summary>
    public async Task<SpartanSet> WaitAsync(SpartanSet set, TimeSpan? pollEvery = null, CancellationToken cancellationToken = default)
    {
        while (!set.IsDone && !set.IsFailed)
        {
            await Task.Delay(pollEvery ?? TimeSpan.FromSeconds(10), cancellationToken);
            set = await GetSetAsync(set.Id, cancellationToken)
                ?? throw new SpartanRenderException(HttpStatusCode.NotFound, "The API no longer knows this set (it restarted): submit it again.");
        }
        return set;
    }

    /// <summary>
    /// The game's own third-person Spartan clips for a weapon class ("hammer", "sword" or "ball") as one animation-only GLB:
    /// the skeleton every Spartan model shares and the clips under their game names, to play on any Spartan model by bone name.
    /// The API makes the file once; while it does, this waits and asks again, for at most <paramref name="wait"/> (five minutes when not given).
    /// </summary>
    public Task<byte[]> GetSpartanAnimationsAsync(string weaponClass, bool crouch = false, TimeSpan? wait = null, CancellationToken cancellationToken = default)
        => GetMadeFileAsync($"spartan-animations/{Uri.EscapeDataString(weaponClass)}{(crouch ? "?crouch=true" : "")}", wait, cancellationToken);

    /// <summary>
    /// The ball of a ball game as a small textured GLB with one node named "ball", centred on its origin (the model the game gives the ball; a viewer scales and moves it).
    /// The API makes the file once; while it does, this waits and asks again, for at most <paramref name="wait"/> (five minutes when not given).
    /// </summary>
    public Task<byte[]> GetBallAsync(TimeSpan? wait = null, CancellationToken cancellationToken = default)
        => GetMadeFileAsync("objects/ball", wait, cancellationToken);

    /// <summary>
    /// The Thruster, the armor ability on a Grifball player's lower back, as a small textured GLB with one node named "thruster" in its own axes. Made once, like the ball. Throws RenderServiceException on failure and TimeoutException when it is not made within the time to wait.
    /// </summary>
    public Task<byte[]> GetThrusterAsync(TimeSpan? wait = null, CancellationToken cancellationToken = default)
        => GetMadeFileAsync("objects/thruster", wait, cancellationToken);

    /// <summary>
    /// The weapons' own sounds, for a replay: a GLB with no scene, whose binary chunk is one MP3 of every recording and whose "extras.sounds" says where each is ("events": a name to a list of layers, each a list of [from, seconds] to pick one of). Throws RenderServiceException when the API's data folder has none.
    /// </summary>
    public Task<byte[]> GetSoundsAsync(CancellationToken cancellationToken = default)
        => GetMadeFileAsync("objects/sounds", null, cancellationToken);

    /// <summary>
    /// The game's own pictures of its medals: a GLB with no scene, whose one image is a WebP of all of them side by side and whose "extras.medals" has their "size" in pixels, how many "columns" there are and the "list", in the order of the game's own medal list: each medal's "name", "difficulty" and "frame" (its place, row by row), or null for one without. Throws RenderServiceException when the API's data folder has none.
    /// </summary>
    public Task<byte[]> GetMedalsAsync(CancellationToken cancellationToken = default)
        => GetMadeFileAsync("objects/medals", null, cancellationToken);

    /// <summary>
    /// The game's own first-person clips for a weapon class ("hammer", "sword" or "ball") as one animation-only GLB: the
    /// skeleton of the first-person arms (a set's "fp-arms" model) and one clip an action ("hold", "melee_strike_1", ...),
    /// to play on any player's arms by bone name. Made once, waited for as <see cref="GetSpartanAnimationsAsync"/> is.
    /// </summary>
    public Task<byte[]> GetFirstPersonAnimationsAsync(string weaponClass, TimeSpan? wait = null, CancellationToken cancellationToken = default)
        => GetMadeFileAsync($"first-person-animations/{Uri.EscapeDataString(weaponClass)}", wait, cancellationToken);

    private async Task<byte[]> GetMadeFileAsync(string path, TimeSpan? wait, CancellationToken cancellationToken)
    {
        var until = DateTimeOffset.UtcNow + (wait ?? TimeSpan.FromMinutes(5));
        while (true)
        {
            using var response = await http.GetAsync(path, cancellationToken);
            if (response.IsSuccessStatusCode) return await response.Content.ReadAsByteArrayAsync(cancellationToken);
            var failure = await FailureAsync(response, cancellationToken);
            // Being made, or the queue is full: the API says how long to wait. Anything else will not get better by asking again.
            if (failure.StatusCode != HttpStatusCode.ServiceUnavailable || failure.RetryAfter is not { } delay || DateTimeOffset.UtcNow + delay > until) throw failure;
            await Task.Delay(delay, cancellationToken);
        }
    }

    /// <summary>Asks for the court of a Forge map as a GLB; the same map and radius again are answered from the API's cache.</summary>
    public async Task<ForgeCourtJob> SubmitCourtAsync(ForgeCourtRequest request, CancellationToken cancellationToken = default)
    {
        using var response = await http.PostAsJsonAsync("courts", request, Json, cancellationToken);
        return await ReadAsync<ForgeCourtJob>(response, cancellationToken);
    }

    /// <summary>The court's state, or null when the API does not know it (jobs do not survive an API restart: submit again).</summary>
    public async Task<ForgeCourtJob?> GetCourtAsync(string id, CancellationToken cancellationToken = default)
    {
        using var response = await http.GetAsync($"courts/{Uri.EscapeDataString(id)}", cancellationToken);
        return response.StatusCode == HttpStatusCode.NotFound ? null : await ReadAsync<ForgeCourtJob>(response, cancellationToken);
    }

    /// <summary>Polls until the court is done or failed.</summary>
    public async Task<ForgeCourtJob> WaitAsync(ForgeCourtJob job, TimeSpan? pollEvery = null, CancellationToken cancellationToken = default)
    {
        while (!job.IsDone && !job.IsFailed)
        {
            await Task.Delay(pollEvery ?? TimeSpan.FromSeconds(5), cancellationToken);
            job = await GetCourtAsync(job.Id, cancellationToken)
                ?? throw new SpartanRenderException(HttpStatusCode.NotFound, "The API no longer knows this court (it restarted): submit the map again.");
        }
        return job;
    }

    /// <summary>The finished GLB of a done court.</summary>
    public async Task<byte[]> GetCourtFileAsync(string id, CancellationToken cancellationToken = default) =>
        await DownloadAsync($"courts/{Uri.EscapeDataString(id)}/file", cancellationToken);

    /// <summary>A finished court's phone copy: its pictures no larger than a phone shows (the court itself when the export
    /// made none).</summary>
    public async Task<byte[]> GetCourtPhoneFileAsync(string id, CancellationToken cancellationToken = default) =>
        await DownloadAsync($"courts/{Uri.EscapeDataString(id)}/file?phone=true", cancellationToken);

    /// <summary>
    /// Asks for a whole match as a Blender file. <paramref name="tar"/> is the match as a tar of its replay, its map and its players' models (the API's README has the names), sent as it is
    /// read; the same match again is answered from the API's cache. It takes some ten minutes to make. Throws <see cref="SpartanRenderException"/> with 503 while others wait.
    /// </summary>
    public async Task<MatchBlendJob> SubmitMatchAsync(Stream tar, CancellationToken cancellationToken = default)
    {
        using var content = new StreamContent(tar);
        content.Headers.ContentType = new("application/x-tar");
        using var response = await http.PostAsync("matches", content, cancellationToken);
        return await ReadAsync<MatchBlendJob>(response, cancellationToken);
    }

    /// <summary>The state of a match's Blender file, or null when the API does not know it (it restarted, or no longer keeps the file: submit again).</summary>
    public async Task<MatchBlendJob?> GetMatchAsync(string id, CancellationToken cancellationToken = default)
    {
        using var response = await http.GetAsync($"matches/{Uri.EscapeDataString(id)}", cancellationToken);
        return response.StatusCode == HttpStatusCode.NotFound ? null : await ReadAsync<MatchBlendJob>(response, cancellationToken);
    }

    /// <summary>
    /// The finished Blender file of a match (most of a GB) as the API answers it, its body not read yet; with <paramref name="range"/>, that part of it (206). The caller disposes of it.
    /// </summary>
    public async Task<HttpResponseMessage> OpenMatchFileAsync(string id, RangeHeaderValue? range = null, CancellationToken cancellationToken = default)
    {
        using var request = new HttpRequestMessage(HttpMethod.Get, $"matches/{Uri.EscapeDataString(id)}/file");
        request.Headers.Range = range;
        var response = await http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, cancellationToken);
        if (response.IsSuccessStatusCode) return response;
        using (response) throw await FailureAsync(response, cancellationToken);
    }

    private async Task<byte[]> DownloadAsync(string path, CancellationToken cancellationToken)
    {
        using var response = await http.GetAsync(path, cancellationToken);
        if (!response.IsSuccessStatusCode) throw await FailureAsync(response, cancellationToken);
        return await response.Content.ReadAsByteArrayAsync(cancellationToken);
    }

    private static async Task<T> ReadAsync<T>(HttpResponseMessage response, CancellationToken cancellationToken)
    {
        if (!response.IsSuccessStatusCode) throw await FailureAsync(response, cancellationToken);
        return await response.Content.ReadFromJsonAsync<T>(Json, cancellationToken)
            ?? throw new SpartanRenderException(response.StatusCode, "The API answered with an empty body.");
    }

    private static async Task<SpartanRenderException> FailureAsync(HttpResponseMessage response, CancellationToken cancellationToken)
    {
        string? message = null;
        try
        {
            var body = await response.Content.ReadFromJsonAsync<JsonElement>(Json, cancellationToken);
            if (body.ValueKind == JsonValueKind.Object && body.TryGetProperty("error", out var error)) message = error.GetString();
        }
        catch (JsonException) { }
        var retry = response.Headers.RetryAfter?.Delta;
        return new SpartanRenderException(response.StatusCode, message ?? $"The API answered {(int)response.StatusCode} {response.ReasonPhrase}.", retry);
    }
}
