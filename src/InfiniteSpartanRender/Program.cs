using System.Text.Json;
using System.Threading.RateLimiting;
using InfiniteSpartanRender;
using Microsoft.AspNetCore.Diagnostics.HealthChecks;
using Microsoft.AspNetCore.HttpOverrides;
using Microsoft.Extensions.Options;
using OpenTelemetry;
using OpenTelemetry.Metrics;
using OpenTelemetry.Resources;
using OpenTelemetry.Trace;

var builder = WebApplication.CreateBuilder(args);
builder.Services.Configure<RenderOptions>(builder.Configuration.GetSection("Render"));
// A mistyped device stops the service here, not each render
RenderDevice.Parse(builder.Configuration["Render:Device"]);
builder.Services.Configure<ForwardedHeadersOptions>(o => ForwardedHeadersSetup.Apply(o, builder.Configuration.GetSection("ForwardedHeaders")));
builder.Services.AddSingleton<GameData>();
builder.Services.AddSingleton<IBlenderRunner, BlenderRunner>();
builder.Services.AddSingleton<CatalogService>();
builder.Services.AddSingleton<CallerKeys>();
builder.Services.AddSingleton<RenderService>();
builder.Services.AddHostedService(sp => sp.GetRequiredService<RenderService>());
builder.Services.AddHealthChecks().AddCheck<ReadinessCheck>("render", tags: ["ready"]);
builder.Services.AddRateLimiter(limiter =>
{
    limiter.RejectionStatusCode = StatusCodes.Status429TooManyRequests;
    limiter.AddPolicy("submit", context => RateLimitPartition.GetFixedWindowLimiter(
        context.Connection.RemoteIpAddress?.ToString() ?? "unknown",
        _ => new FixedWindowRateLimiterOptions
        {
            PermitLimit = Math.Max(1, context.RequestServices.GetRequiredService<IOptions<RenderOptions>>().Value.SubmitsPerMinute),
            Window = TimeSpan.FromMinutes(1),
        }));
});
builder.Services.AddOpenApi("v1", ApiDocument.Configure);

// Traces (requests minus health probes, one span per render) and metrics (ASP.NET Core, runtime, the render counters)
// go out over OTLP only: the standard OTEL_* variables configure it, on when OTEL_EXPORTER_OTLP_ENDPOINT is set.
var otel = builder.Services.AddOpenTelemetry()
    .ConfigureResource(r => r.AddService(builder.Configuration["OTEL_SERVICE_NAME"] ?? "infinite-spartan-render"))
    .WithTracing(t => t
        .AddSource(RenderTelemetry.Name)
        .AddAspNetCoreInstrumentation(o => o.Filter = ctx => !ctx.Request.Path.StartsWithSegments("/health")))
    .WithMetrics(m => m
        .AddMeter(RenderTelemetry.Name)
        .AddAspNetCoreInstrumentation()
        .AddRuntimeInstrumentation());
if (!string.IsNullOrWhiteSpace(builder.Configuration["OTEL_EXPORTER_OTLP_ENDPOINT"]))
    otel.UseOtlpExporter();

var app = builder.Build();
app.UseForwardedHeaders();
app.UseRateLimiter();
app.Use(async (context, next) =>
{
    if (!context.Request.Path.StartsWithSegments("/health") && context.Request.Headers.TryGetValue(CallerKeys.Header, out var presented))
    {
        if (context.RequestServices.GetRequiredService<CallerKeys>().Match(presented.ToString()) is not { } caller)
        {
            context.Response.StatusCode = StatusCodes.Status401Unauthorized;
            return;
        }
        System.Diagnostics.Activity.Current?.SetTag(CallerKeys.SpanTag, caller);
    }
    await next();
});
app.MapOpenApi("/swagger/{documentName}/swagger.json");
app.UseSwaggerUI(o => o.SwaggerEndpoint("v1/swagger.json", "Infinite Spartan Render"));

static bool IsId(string id) => id.Length == 32 && id.All(char.IsAsciiHexDigitLower);

// /health/live runs no checks; /health/ready and /health check that a render could start. Status words only.
app.MapHealthChecks("/health/live", new HealthCheckOptions { Predicate = _ => false });
app.MapHealthChecks("/health/ready", new HealthCheckOptions { Predicate = c => c.Tags.Contains("ready") });
app.MapHealthChecks("/health");

// Ask for a render or a model; the answer is a job id, because a render takes minutes.
app.MapPost("/spartans", (Loadout loadout, RenderService service, IOptions<RenderOptions> options, HttpResponse response) =>
{
    if (service.Catalog() is var catalog && loadout.Validate(options.Value.Cores, catalog.Visors, catalog.Weapons, catalog.Poses) is { } problem) return Results.BadRequest(new ErrorResponse(problem));
    if (service.Submit(loadout) is not { } status)
    {
        response.Headers.RetryAfter = "60";
        return Results.Json(new ErrorResponse("The render queue is full; try again later."), statusCode: StatusCodes.Status503ServiceUnavailable);
    }
    return Results.Accepted($"/spartans/{status.Id}", new JobResponse(status.Id, status.State.ToString().ToLowerInvariant(), loadout.Output));
})
    .RequireRateLimiting("submit")
    .WithName("SubmitSpartan")
    .WithSummary("Ask for a render (png) or a model (glb) of a Spartan loadout")
    .Produces<JobResponse>(StatusCodes.Status202Accepted)
    .Produces<ErrorResponse>(StatusCodes.Status400BadRequest)
    .Produces(StatusCodes.Status429TooManyRequests)
    .Produces<ErrorResponse>(StatusCodes.Status503ServiceUnavailable);

// The ball of a ball game (the Grifball ball): its model as a small textured GLB, built once like the animation files.
app.MapGet("/objects/ball", (RenderService service, HttpResponse response)
    => Exported(service.Ball(), response, "ball.glb", RenderService.ObjectFailureMessage(RenderService.BallObject), "The data folder has no Forge object list (forge_objects.json), so the ball cannot be found.", "The ball is being made; ask again shortly."))
    .WithName("GetBall")
    .WithSummary("The ball of a ball game as a GLB: one node named ball, textured, centred on its origin")
    .Produces(StatusCodes.Status200OK, contentType: "model/gltf-binary")
    .Produces<ErrorResponse>(StatusCodes.Status500InternalServerError)
    .Produces<ErrorResponse>(StatusCodes.Status503ServiceUnavailable);

// The game's Thruster, the armor ability on a Grifball player's lower back: the same way.
app.MapGet("/objects/thruster", (RenderService service, HttpResponse response)
    => Exported(service.Thruster(), response, "thruster.glb", RenderService.ObjectFailureMessage(RenderService.ThrusterObject), "The data folder has no Thruster (models/1896936491.ekur).", "The Thruster is being made; ask again shortly."))
    .WithName("GetThruster")
    .WithSummary("The Thruster armor ability as a GLB: one node named thruster, textured, its lights glowing, in its own axes")
    .Produces(StatusCodes.Status200OK, contentType: "model/gltf-binary")
    .Produces<ErrorResponse>(StatusCodes.Status500InternalServerError)
    .Produces<ErrorResponse>(StatusCodes.Status503ServiceUnavailable);

// The replay's sounds: the data folder's own file, nothing to make.
app.MapGet("/objects/sounds", (RenderService service, HttpResponse response)
    => Exported(service.Sounds(), response, "sounds.glb", "The sounds could not be read.", "The data folder has no sounds (sounds/replay.glb).", "The sounds are being made; ask again shortly."))
    .WithName("GetSounds")
    .WithSummary("The weapons' own sounds as a GLB with no scene: one recording (MP3) of all of them, and where each is in it")
    .Produces(StatusCodes.Status200OK, contentType: "model/gltf-binary")
    .Produces<ErrorResponse>(StatusCodes.Status503ServiceUnavailable);

// The medals' pictures: the same way.
app.MapGet("/objects/medals", (RenderService service, HttpResponse response)
    => Exported(service.Medals(), response, "medals.glb", "The medals could not be read.", "The data folder has no medals (medals/medals.glb).", "The medals are being made; ask again shortly."))
    .WithName("GetMedals")
    .WithSummary("The game's own pictures of its medals as a GLB with no scene: one WebP of all of them, and each one's name and place in it")
    .Produces(StatusCodes.Status200OK, contentType: "model/gltf-binary")
    .Produces<ErrorResponse>(StatusCodes.Status503ServiceUnavailable);

// What a loadout may name. A core still importing is in pendingCores and joins when its import is done.
app.MapGet("/catalog", (RenderService service) => Results.Ok(service.Catalog()))
    .WithName("GetCatalog")
    .WithSummary("What a loadout may name: the cores with their pieces, the coating ids, the visor titles and the weapons.")
    .Produces<Catalog>();

app.MapGet("/spartans/{id}", (string id, RenderService service) =>
    IsId(id) && service.Status(id) is { } s
        ? Results.Ok(new JobStatusResponse(s.Id, s.State.ToString().ToLowerInvariant(), s.Error))
        : Results.NotFound(new ErrorResponse("No such job. Jobs do not survive a restart: POST the loadout again.")))
    .WithName("GetSpartanJob")
    .WithSummary("The state of a job: queued, running, done or failed")
    .Produces<JobStatusResponse>()
    .Produces<ErrorResponse>(StatusCodes.Status404NotFound);

app.MapGet("/spartans/{id}/file", (string id, bool? phone, RenderService service) =>
{
    if (!IsId(id) || service.Status(id) is not { State: JobState.Done }) return Results.NotFound();
    foreach (var (output, type) in new[] { ("png", "image/png"), ("glb", "model/gltf-binary") })
    {
        var path = service.CachedPath(id, output);
        if (!File.Exists(path)) continue;
        // A light model's phone copy; the model itself when none was made (its step failed: it says so in the log)
        if (phone == true && output == "glb" && RenderService.PhonePath(path) is var small && File.Exists(small))
            return Results.File(small, type, $"spartan-{id}.phone.glb");
        return Results.File(path, type, $"spartan-{id}.{output}");
    }
    return Results.NotFound();
})
    .WithName("GetSpartanFile")
    .WithSummary("The finished PNG or GLB; ?phone=true: a light model's copy with pictures no larger than a phone shows (the model when it has none)")
    .Produces(StatusCodes.Status200OK, contentType: "image/png", additionalContentTypes: "model/gltf-binary")
    .Produces(StatusCodes.Status404NotFound);

// One Spartan in a chosen stance and in the neutral one: a GLB and its light model, a body PNG and a headshot PNG of each.
app.MapPost("/spartan-sets", (SpartanSetRequest request, RenderService service, IOptions<RenderOptions> options, HttpResponse response) =>
{
    if (service.Catalog() is var catalog && request.Validate(options.Value.Cores, catalog.Visors, catalog.Weapons, catalog.Poses) is { } problem) return Results.BadRequest(new ErrorResponse(problem));
    if (service.SubmitSet(request) is not { } set)
    {
        response.Headers.RetryAfter = "60";
        return Results.Json(new ErrorResponse("The render queue is full; try again later."), statusCode: StatusCodes.Status503ServiceUnavailable);
    }
    return Results.Accepted($"/spartan-sets/{set.Id}", ToResponse(set));
})
    .RequireRateLimiting("submit")
    .WithName("SubmitSpartanSet")
    .WithSummary("Ask for a Spartan in a chosen stance and in the neutral one: a GLB, a body PNG and a headshot PNG of each")
    .Produces<SetResponse>(StatusCodes.Status202Accepted)
    .Produces<ErrorResponse>(StatusCodes.Status400BadRequest)
    .Produces(StatusCodes.Status429TooManyRequests)
    .Produces<ErrorResponse>(StatusCodes.Status503ServiceUnavailable);

app.MapGet("/spartan-sets/{id}", (string id, RenderService service) =>
    IsId(id) && service.SetStatus(id) is { } set
        ? Results.Ok(ToResponse(set))
        : Results.NotFound(new ErrorResponse("No such set. Sets do not survive a restart: POST the request again.")))
    .WithName("GetSpartanSet")
    .WithSummary("The state of a set and the url of each of its files")
    .Produces<SetResponse>()
    .Produces<ErrorResponse>(StatusCodes.Status404NotFound);

// The game's own third-person clips for a weapon class, as one animation-only model every Spartan model can play by
// bone name. Built once (in the render queue, so never beside a render) and kept in the cache.
app.MapGet("/spartan-animations/{weaponClass}", (string weaponClass, bool? crouch, RenderService service, HttpResponse response) =>
{
    if (!SpartanAnimations.Files.Contains(weaponClass))
        return Results.NotFound(new ErrorResponse($"No such weapon class; there are: {string.Join(", ", SpartanAnimations.Files)}."));
    return Exported(service.Animations(weaponClass, (crouch ?? false) && weaponClass != SpartanAnimations.Shared), response, $"spartan-animations-{weaponClass}{((crouch ?? false) && weaponClass != SpartanAnimations.Shared ? "-crouch" : "")}.glb", RenderService.AnimationsFailureMessage,
        "The data folder has no Spartan animations (anims/spartan_armor), so none can be exported.", "The animations are being made; ask again shortly.");
})
    .WithName("GetSpartanAnimations")
    .WithSummary("The game's own Spartan clips for a weapon class (hammer, sword, ball) as an animation-only GLB")
    .Produces(StatusCodes.Status200OK, contentType: "model/gltf-binary")
    .Produces<ErrorResponse>(StatusCodes.Status404NotFound)
    .Produces<ErrorResponse>(StatusCodes.Status500InternalServerError)
    .Produces<ErrorResponse>(StatusCodes.Status503ServiceUnavailable);

// The game's own first-person clips for a weapon class: the arms' skeleton (as a set's fp-arms model has it) and one clip
// an action, for the first-person view of a replay. Made and kept like the third-person file.
app.MapGet("/first-person-animations/{weaponClass}", (string weaponClass, RenderService service, HttpResponse response) =>
{
    if (!SpartanAnimations.WeaponClasses.Contains(weaponClass))
        return Results.NotFound(new ErrorResponse($"No such weapon class; there are: {string.Join(", ", SpartanAnimations.WeaponClasses)}."));
    return Exported(service.Animations(weaponClass, crouch: false, firstPerson: true), response, $"first-person-animations-{weaponClass}.glb", RenderService.AnimationsFailureMessage,
        "The data folder has no first-person animations (anims/spartan_fp), so none can be exported.", "The animations are being made; ask again shortly.");
})
    .WithName("GetFirstPersonAnimations")
    .WithSummary("The game's own first-person clips for a weapon class (hammer, sword, ball) as an animation-only GLB of the first-person arms' skeleton")
    .Produces(StatusCodes.Status200OK, contentType: "model/gltf-binary")
    .Produces<ErrorResponse>(StatusCodes.Status404NotFound)
    .Produces<ErrorResponse>(StatusCodes.Status500InternalServerError)
    .Produces<ErrorResponse>(StatusCodes.Status503ServiceUnavailable);

// The court of a Forge map as a model, for a replay viewer. The map file itself is posted, so the body may be tens of MB.
app.MapPost("/courts", (HttpContext context, RenderService service, IOptions<RenderOptions> options, IOptions<Microsoft.AspNetCore.Http.Json.JsonOptions> json) =>
    TakeMap(context, service, options.Value, json.Value.SerializerOptions, blend: false))
    .RequireRateLimiting("submit")
    .WithName("SubmitCourt")
    .WithSummary("Ask for the court of a Forge map as a model (glb)")
    .Accepts<CourtRequest>("application/json")
    .Produces<CourtResponse>(StatusCodes.Status202Accepted)
    .Produces<ErrorResponse>(StatusCodes.Status400BadRequest)
    .Produces<ErrorResponse>(StatusCodes.Status413PayloadTooLarge)
    .Produces(StatusCodes.Status429TooManyRequests)
    .Produces<ErrorResponse>(StatusCodes.Status503ServiceUnavailable);

app.MapGet("/courts/{id}", (string id, RenderService service) =>
    IsId(id) && !service.IsBlend(id) && service.CourtStatusOf(id) is { } court
        ? Results.Ok(CourtResponse.From(court))
        : Results.NotFound(new ErrorResponse("No such court. Jobs do not survive a restart: POST the map again.")))
    .WithName("GetCourtJob")
    .WithSummary("The state of a court: queued, running, done (with what was placed) or failed")
    .Produces<CourtResponse>()
    .Produces<ErrorResponse>(StatusCodes.Status404NotFound);

app.MapGet("/courts/{id}/file", (string id, bool? phone, RenderService service) =>
{
    if (!IsId(id) || service.IsBlend(id) || service.CourtStatusOf(id) is not { State: JobState.Done } court) return Results.NotFound();
    // A court that is fetched is in use, like one posted again: the sweep keeps it
    service.CourtFetched(court.Id, id);
    // Its phone copy, when asked and made; the court itself otherwise
    if (phone == true && File.Exists(service.CourtPhonePath(court.Id)))
        return Results.File(service.CourtPhonePath(court.Id), "model/gltf-binary", $"court-{court.Id}.phone.glb");
    return Results.File(service.CourtPath(court.Id), "model/gltf-binary", $"court-{court.Id}.glb");
})
    .WithName("GetCourtFile")
    .WithSummary("The finished GLB; ?phone=true: its copy with pictures no larger than a phone shows (the court when it has none)")
    .Produces(StatusCodes.Status200OK, contentType: "model/gltf-binary")
    .Produces(StatusCodes.Status404NotFound);

// The same map as a Blender file, for people who make things of their own with it: no viewer reads it.
app.MapPost("/blends", (HttpContext context, RenderService service, IOptions<RenderOptions> options, IOptions<Microsoft.AspNetCore.Http.Json.JsonOptions> json) =>
    TakeMap(context, service, options.Value, json.Value.SerializerOptions, blend: true))
    .RequireRateLimiting("submit")
    .WithName("SubmitBlend")
    .WithSummary("Ask for a Forge map as a Blender file (.blend), its pictures packed in it")
    .Accepts<CourtRequest>("application/json")
    .Produces<CourtResponse>(StatusCodes.Status202Accepted)
    .Produces<ErrorResponse>(StatusCodes.Status400BadRequest)
    .Produces<ErrorResponse>(StatusCodes.Status413PayloadTooLarge)
    .Produces(StatusCodes.Status429TooManyRequests)
    .Produces<ErrorResponse>(StatusCodes.Status503ServiceUnavailable);

app.MapGet("/blends/{id}", (string id, RenderService service) =>
    IsId(id) && service.IsBlend(id) && service.CourtStatusOf(id) is { } blend
        ? Results.Ok(CourtResponse.From(blend))
        : Results.NotFound(new ErrorResponse("No such Blender file. Jobs do not survive a restart: POST the map again.")))
    .WithName("GetBlendJob")
    .WithSummary("The state of a Blender file: queued, running, done (with what was placed) or failed")
    .Produces<CourtResponse>()
    .Produces<ErrorResponse>(StatusCodes.Status404NotFound);

app.MapGet("/blends/{id}/file", (string id, RenderService service) =>
{
    if (!IsId(id) || !service.IsBlend(id) || service.CourtStatusOf(id) is not { State: JobState.Done } blend) return Results.NotFound();
    service.CourtFetched(blend.Id, id);
    return Results.File(service.CourtPath(blend.Id), CourtEndpoint.BlendType, $"map-{blend.Id}.blend");
})
    .WithName("GetBlendFile")
    .WithSummary("The finished Blender file")
    .Produces(StatusCodes.Status200OK, contentType: CourtEndpoint.BlendType)
    .Produces(StatusCodes.Status404NotFound);

// A whole match as a Blender file: its replay and the models it plays with, posted as a tar (Match.cs has the names).
app.MapPost("/matches", async (HttpContext context, RenderService service, IOptions<RenderOptions> options) =>
{
    if (context.Request.ContentType?.StartsWith(MatchFiles.ContentType, StringComparison.OrdinalIgnoreCase) != true)
        return Results.Json(new ErrorResponse($"a match is posted as {MatchFiles.ContentType}"), statusCode: StatusCodes.Status415UnsupportedMediaType);
    // (a tar's own blocks beside the files)
    if (context.Features.Get<Microsoft.AspNetCore.Http.Features.IHttpMaxRequestBodySizeFeature>() is { IsReadOnly: false } limit) limit.MaxRequestBodySize = options.Value.MatchMaxBytes + 1024 * 1024;
    var (job, problem) = await service.SubmitMatchAsync(context.Request.Body, context.RequestAborted);
    if (problem is not null) return Results.BadRequest(new ErrorResponse(problem));
    if (job is not null) return Results.Accepted($"/matches/{job.Id}", new JobStatusResponse(job.Id, job.State.ToString().ToLowerInvariant(), job.Error));
    context.Response.Headers.RetryAfter = "60";
    return Results.Json(new ErrorResponse("Too many matches are waiting or being sent; try again later."), statusCode: StatusCodes.Status503ServiceUnavailable);
})
    .RequireRateLimiting("submit")
    .WithName("SubmitMatch")
    .WithSummary("Ask for a whole match as a Blender file (.blend): its replay, its map and its players' models, as a tar")
    .AddOpenApiOperationTransformer((operation, _, _) => ApiDocument.TakesAFile(operation, MatchFiles.ContentType))
    .Produces<JobStatusResponse>(StatusCodes.Status202Accepted)
    .Produces<ErrorResponse>(StatusCodes.Status400BadRequest)
    .Produces<ErrorResponse>(StatusCodes.Status415UnsupportedMediaType)
    .Produces(StatusCodes.Status429TooManyRequests)
    .Produces<ErrorResponse>(StatusCodes.Status503ServiceUnavailable);

app.MapGet("/matches/{id}", (string id, RenderService service) =>
    IsId(id) && service.MatchStatusOf(id) is { } match
        ? Results.Ok(new JobStatusResponse(match.Id, match.State.ToString().ToLowerInvariant(), match.Error))
        : Results.NotFound(new ErrorResponse("No such match. Jobs do not survive a restart, and a finished file is kept for some days: POST the match again.")))
    .WithName("GetMatchJob")
    .WithSummary("The state of a match's Blender file: queued, running, done or failed")
    .Produces<JobStatusResponse>()
    .Produces<ErrorResponse>(StatusCodes.Status404NotFound);

app.MapGet("/matches/{id}/file", (string id, RenderService service) =>
    IsId(id) && File.Exists(service.MatchPath(id))
        ? Results.File(service.MatchPath(id), CourtEndpoint.BlendType, $"match-{id}.blend", enableRangeProcessing: true)
        : Results.NotFound())
    .WithName("GetMatchFile")
    .WithSummary("The finished Blender file of a match; a part of it with a Range header")
    .Produces(StatusCodes.Status200OK, contentType: CourtEndpoint.BlendType)
    .Produces(StatusCodes.Status206PartialContent, contentType: CourtEndpoint.BlendType)
    .Produces(StatusCodes.Status404NotFound);

// Takes in a posted map (POST /courts, POST /blends) and queues it.
static async Task<IResult> TakeMap(HttpContext context, RenderService service, RenderOptions options, JsonSerializerOptions json, bool blend)
{
    IResult Busy(string message)
    {
        context.Response.Headers.RetryAfter = "60";
        return Results.Json(new ErrorResponse(message), statusCode: StatusCodes.Status503ServiceUnavailable);
    }
    // Before the map is taken in: tens of MB are not held in memory for an answer that is already known. What the
    // caller is still sending is read and thrown away first, or the answer would not reach it
    if (!service.HasForgeData)
    {
        await CourtEndpoint.DiscardAsync(context);
        return Results.Json(new ErrorResponse("The data folder has no Forge data (forge_objects.json), so no court can be exported."), statusCode: StatusCodes.Status503ServiceUnavailable);
    }
    if (!service.TryStartCourtUpload())
    {
        await CourtEndpoint.DiscardAsync(context);
        return Busy("Too many maps are being sent at once; try again later.");
    }
    try
    {
        var (request, status, problem) = await CourtEndpoint.ReadAsync(context, json, options.CourtMaxRadius);
        if (request is null) return Results.Json(new ErrorResponse(problem ?? ""), statusCode: status);
        return service.SubmitCourt(request with { Blend = blend }) is { } court
            ? Results.Accepted($"/{(blend ? "blends" : "courts")}/{court.Id}", CourtResponse.From(court))
            : Busy("The render queue is full; try again later.");
    }
    finally { service.EndCourtUpload(); }
}

// A file made once in the render queue (animations, an object): the file, or why it is not there yet and when to ask again.
static IResult Exported(AnimationsAnswer answer, HttpResponse response, string fileName, string failed, string noData, string building)
{
    if (answer.State == AnimationsState.Ready) return Results.File(answer.Path!, "model/gltf-binary", fileName);
    if (answer.State == AnimationsState.Failed) return Results.Json(new ErrorResponse(failed), statusCode: StatusCodes.Status500InternalServerError);
    if (answer.RetryAfter is { } seconds) response.Headers.RetryAfter = seconds.ToString(System.Globalization.CultureInfo.InvariantCulture);
    return Results.Json(new ErrorResponse(answer.State switch
    {
        AnimationsState.NoData => noData,
        AnimationsState.QueueFull => "The render queue is full; try again later.",
        _ => building,
    }), statusCode: StatusCodes.Status503ServiceUnavailable);
}

static SetResponse ToResponse(SpartanSetStatus set) => new(set.Id, set.State,
    set.Items.Select(i => new SetItemResponse(i.Name, i.Status.State.ToString().ToLowerInvariant(), i.Output,
        i.Name == SpartanSetRequest.PhoneModel ? $"/spartans/{i.Id}/file?phone=true" : $"/spartans/{i.Id}/file")).ToList());

app.Run();

public partial class Program;
