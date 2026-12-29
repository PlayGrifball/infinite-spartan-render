using System.Diagnostics.Metrics;
using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.HttpOverrides;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;

namespace InfiniteSpartanRender.Tests;

public class HostingTests
{
    private sealed class OkRunner : IBlenderRunner
    {
        public Task RunAsync(Loadout loadout, string outputPath, CancellationToken cancellationToken) =>
            File.WriteAllTextAsync(outputPath, "x", cancellationToken);
    }

    private string _dir = "";

    [SetUp]
    public void SetUp() => _dir = Path.Combine(Path.GetTempPath(), "isr-host-" + Guid.NewGuid().ToString("N"));

    [TearDown]
    public void TearDown()
    {
        if (Directory.Exists(_dir)) Directory.Delete(_dir, true);
    }

    private WebApplicationFactory<Program> Factory(string blender, bool withData) =>
        new WebApplicationFactory<Program>().WithWebHostBuilder(b =>
        {
            Directory.CreateDirectory(Path.Combine(_dir, "data"));
            if (withData) File.WriteAllText(Path.Combine(_dir, "data", "customization_globals.json"), "{}");
            b.UseSetting("Render:CacheDirectory", Path.Combine(_dir, "cache"));
            b.UseSetting("Render:DataDirectory", Path.Combine(_dir, "data"));
            b.UseSetting("Render:BlenderPath", blender);
            b.ConfigureServices(s => s.Replace(ServiceDescriptor.Singleton<IBlenderRunner>(new OkRunner())));
        });

    [Test]
    public async Task Live_IsHealthy_EvenWhenNothingIsMounted()
    {
        using var factory = Factory("/nonexistent/blender", withData: false);
        var response = await factory.CreateClient().GetAsync("/health/live");
        Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.OK));
    }

    [Test]
    public async Task Ready_IsUnhealthy_WithoutBlender()
    {
        using var factory = Factory("/nonexistent/blender", withData: true);
        var response = await factory.CreateClient().GetAsync("/health/ready");
        Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
    }

    [Test]
    public async Task Ready_IsUnhealthy_WithoutTheData()
    {
        var blender = Path.Combine(_dir, "blender");
        Directory.CreateDirectory(_dir);
        await File.WriteAllTextAsync(blender, "");
        using var factory = Factory(blender, withData: false);
        var response = await factory.CreateClient().GetAsync("/health/ready");
        Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
    }

    [Test]
    public async Task Ready_IsHealthy_WithBlenderDataAndAWritableCache()
    {
        var blender = Path.Combine(_dir, "blender");
        Directory.CreateDirectory(_dir);
        await File.WriteAllTextAsync(blender, "");
        using var factory = Factory(blender, withData: true);
        var response = await factory.CreateClient().GetAsync("/health/ready");
        Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.OK));
    }

    private static readonly string[] Operations =
    [
        "post /spartans SubmitSpartan: Ask for a render (png) or a model (glb) of a Spartan loadout",
        "get /catalog GetCatalog: What a loadout may name: the cores with their pieces, the coating ids, the visor titles and the weapons.",
        "get /spartans/{id} GetSpartanJob: The state of a job: queued, running, done or failed",
        "get /spartans/{id}/file GetSpartanFile: The finished PNG or GLB; ?phone=true: a light model's copy with pictures no larger than a phone shows (the model when it has none)",
        "post /spartan-sets SubmitSpartanSet: Ask for a Spartan in a chosen stance and in the neutral one: a GLB, a body PNG and a headshot PNG of each",
        "get /spartan-sets/{id} GetSpartanSet: The state of a set and the url of each of its files",
        "post /courts SubmitCourt: Ask for the court of a Forge map as a model (glb)",
        "get /courts/{id} GetCourtJob: The state of a court: queued, running, done (with what was placed) or failed",
        "get /courts/{id}/file GetCourtFile: The finished GLB; ?phone=true: its copy with pictures no larger than a phone shows (the court when it has none)",
        "post /blends SubmitBlend: Ask for a Forge map as a Blender file (.blend), its pictures packed in it",
        "get /blends/{id} GetBlendJob: The state of a Blender file: queued, running, done (with what was placed) or failed",
        "get /blends/{id}/file GetBlendFile: The finished Blender file",
        "post /matches SubmitMatch: Ask for a whole match as a Blender file (.blend): its replay, its map and its players' models, as a tar",
        "get /matches/{id} GetMatchJob: The state of a match's Blender file: queued, running, done or failed",
        "get /matches/{id}/file GetMatchFile: The finished Blender file of a match; a part of it with a Range header",
        "get /spartan-animations/{weaponClass} GetSpartanAnimations: The game's own Spartan clips for a weapon class (hammer, sword, ball) as an animation-only GLB",
        "get /objects/ball GetBall: The ball of a ball game as a GLB: one node named ball, textured, centred on its origin",
        "get /objects/thruster GetThruster: The Thruster armor ability as a GLB: one node named thruster, textured, its lights glowing, in its own axes",
        "get /objects/sounds GetSounds: The weapons' own sounds as a GLB with no scene: one recording (MP3) of all of them, and where each is in it",
        "get /objects/medals GetMedals: The game's own pictures of its medals as a GLB with no scene: one WebP of all of them, and each one's name and place in it",
        "get /first-person-animations/{weaponClass} GetFirstPersonAnimations: The game's own first-person clips for a weapon class (hammer, sword, ball) as an animation-only GLB of the first-person arms' skeleton",
    ];

    // Each schema's properties: T[] a list, {T} a dictionary, ? may be null
    private static readonly Dictionary<string, string> Schemas = new()
    {
        ["Catalog"] = "coatings:string[] cores:CatalogCore[] pendingCores:string[] poses:CatalogPose[] visors:string[] weapons:CatalogWeapon[]",
        ["CatalogBody"] = "bodyTypes:string[] leftArm:string[] leftLeg:string[] rightArm:string[] rightLeg:string[]",
        ["CatalogCore"] = "body:CatalogBody? name:string regions:CatalogRegion[]",
        ["CatalogPiece"] = "name:string? permutation:integer",
        ["CatalogPose"] = "name:string stance:integer weapon:string?",
        ["CatalogRegion"] = "key:string kind:string pieces:CatalogPiece[] region:integer",
        ["CatalogWeapon"] = "coatings:string[] coreType:string? name:string tags:integer[]",
        ["CourtRequest"] = "draco:boolean lightProbes:string? map:string? radius:number?",
        ["CourtResponse"] = "error:string? id:string models:integer? objects:integer? placed:integer? skipped:integer? state:string",
        ["ErrorResponse"] = "error:string",
        ["JobResponse"] = "id:string output:string state:string",
        ["JobStatusResponse"] = "error:string? id:string state:string",
        ["Loadout"] = "armor:{string}? bodyType:string? coating:string? core:string disableDamage:boolean extraPoses:integer[]? framing:string hasExtraPoses:boolean leftArm:string? leftLeg:string? output:string parts:PartId[]? priority:string? rightArm:string? rightLeg:string? size:string stance:integer? visor:string? weapon:string? weaponCoating:string? weaponCoatings:{string}?",
        ["PartId"] = "permutation:integer region:integer",
        ["SetItemResponse"] = "name:string output:string state:string url:string",
        ["SetResponse"] = "id:string items:SetItemResponse[] state:string",
        ["SpartanSetRequest"] = "armor:{string}? bodyType:string? coating:string? core:string disableDamage:boolean extraPoses:integer[]? leftArm:string? leftLeg:string? parts:PartId[]? priority:string? rightArm:string? rightLeg:string? size:string stance:integer? visor:string? weapon:string? weaponCoating:string? weaponCoatings:{string}?",
    };

    private static readonly string[] JsonOnly = ["application/json"];
    private static readonly string[] SubmitAnswers = ["202", "400", "429", "503"];
    private static readonly string[] PartIdRequired = ["region", "permutation"];

    [Test]
    public async Task TheOpenApiDocument_NamesTheApi_AndItsOperations()
    {
        var doc = await OpenApiDocument();
        var operations = doc.GetProperty("paths").EnumerateObject()
            .SelectMany(path => path.Value.EnumerateObject().Select(op =>
                $"{op.Name} {path.Name} {op.Value.GetProperty("operationId").GetString()}: {op.Value.GetProperty("summary").GetString()}"));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(doc.GetProperty("openapi").GetString(), Does.StartWith("3.2"));
            Assert.That(doc.GetProperty("info").GetProperty("title").GetString(), Is.EqualTo("Infinite Spartan Render"));
            Assert.That(doc.GetProperty("info").GetProperty("version").GetString(), Is.EqualTo("v1"));
            Assert.That(doc.TryGetProperty("servers", out var servers) && servers.GetArrayLength() > 0, Is.False);
            Assert.That(operations, Is.EquivalentTo(Operations));
        }
    }

    [Test]
    public async Task TheOpenApiDocument_KeepsTheSchemas_AndCallsANumberANumber()
    {
        var doc = await OpenApiDocument();
        var schemas = doc.GetProperty("components").GetProperty("schemas");
        var described = schemas.EnumerateObject().ToDictionary(
            schema => schema.Name.Replace("InfiniteSpartanRender.", ""),
            schema => string.Join(' ', schema.Value.GetProperty("properties").EnumerateObject()
                .OrderBy(p => p.Name, StringComparer.Ordinal).Select(p => $"{p.Name}:{Shape(p.Value)}")));
        var loadout = schemas.GetProperty("InfiniteSpartanRender.Loadout").GetProperty("properties");

        using (Assert.EnterMultipleScope())
        {
            // Named by the type's full name, and every reference leads to one
            Assert.That(schemas.EnumerateObject().Select(s => s.Name), Is.EquivalentTo(Schemas.Keys.Select(name => "InfiniteSpartanRender." + name)));
            Assert.That(Descendants(doc).Where(p => p.Name == "$ref").Select(p => p.Value.GetString()!.Split('/')[^1]).Distinct(),
                Is.SubsetOf(schemas.EnumerateObject().Select(s => s.Name)));
            Assert.That(described, Is.EquivalentTo(Schemas));
            Assert.That(loadout.GetProperty("stance").GetProperty("format").GetString(), Is.EqualTo("int32"));
            Assert.That(Descendants(doc).Where(p => p.Name == "pattern"), Is.Empty);
            Assert.That(loadout.GetProperty("hasExtraPoses").GetProperty("readOnly").GetBoolean(), Is.True);
            Assert.That(loadout.GetProperty("core").TryGetProperty("readOnly", out _), Is.False);
            // A record's constructor parameters are required; a loadout's properties all have defaults
            Assert.That(schemas.GetProperty("InfiniteSpartanRender.PartId").GetProperty("required").EnumerateArray().Select(r => r.GetString()),
                Is.EquivalentTo(PartIdRequired));
            Assert.That(schemas.GetProperty("InfiniteSpartanRender.Loadout").TryGetProperty("required", out _), Is.False);
        }
    }

    [TestCase("/spartans", "InfiniteSpartanRender.Loadout")]
    [TestCase("/spartan-sets", "InfiniteSpartanRender.SpartanSetRequest")]
    public async Task TheOpenApiDocument_DescribesWhatIsPosted_AndAnswered(string path, string schema)
    {
        var post = (await OpenApiDocument()).GetProperty("paths").GetProperty(path).GetProperty("post");
        var body = post.GetProperty("requestBody");
        var content = body.GetProperty("content");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(body.GetProperty("required").GetBoolean(), Is.True);
            Assert.That(content.EnumerateObject().Select(c => c.Name), Is.EqualTo(JsonOnly));
            Assert.That(content.GetProperty("application/json").GetProperty("schema").GetProperty("$ref").GetString(),
                Is.EqualTo("#/components/schemas/" + schema));
            Assert.That(post.GetProperty("responses").EnumerateObject().Select(r => r.Name), Is.EquivalentTo(SubmitAnswers));
        }
    }

    private static readonly string[] AnimationsAnswers = ["200", "404", "500", "503"];
    private static readonly string[] AnimationsParameters = ["path weaponClass required", "query crouch optional"];

    [Test]
    public async Task TheOpenApiDocument_DescribesTheAnimationsRoute_ItsParametersAndAnswers()
    {
        var get = (await OpenApiDocument()).GetProperty("paths").GetProperty("/spartan-animations/{weaponClass}").GetProperty("get");
        var parameters = get.GetProperty("parameters").EnumerateArray().Select(p =>
            $"{p.GetProperty("in").GetString()} {p.GetProperty("name").GetString()} {(p.TryGetProperty("required", out var r) && r.GetBoolean() ? "required" : "optional")}");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(parameters, Is.EquivalentTo(AnimationsParameters));
            Assert.That(get.GetProperty("responses").EnumerateObject().Select(r => r.Name), Is.EquivalentTo(AnimationsAnswers));
            Assert.That(get.GetProperty("responses").GetProperty("503").GetProperty("content").GetProperty("application/json").GetProperty("schema").GetProperty("$ref").GetString(),
                Is.EqualTo("#/components/schemas/InfiniteSpartanRender.ErrorResponse"));
        }
    }

    private static readonly string[] CourtAnswers = ["202", "400", "413", "429", "503"];

    [Test]
    public async Task TheOpenApiDocument_DescribesACourtRequest_ItsMapAsBase64_AndItsAnswers()
    {
        var doc = await OpenApiDocument();
        var post = doc.GetProperty("paths").GetProperty("/courts").GetProperty("post");
        var content = post.GetProperty("requestBody").GetProperty("content");
        var request = doc.GetProperty("components").GetProperty("schemas").GetProperty("InfiniteSpartanRender.CourtRequest").GetProperty("properties");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(content.EnumerateObject().Select(c => c.Name), Is.EqualTo(JsonOnly));
            Assert.That(content.GetProperty("application/json").GetProperty("schema").GetProperty("$ref").GetString(),
                Is.EqualTo("#/components/schemas/InfiniteSpartanRender.CourtRequest"));
            Assert.That(request.GetProperty("map").GetProperty("format").GetString(), Is.EqualTo("byte"));
            Assert.That(post.GetProperty("responses").EnumerateObject().Select(r => r.Name), Is.EquivalentTo(CourtAnswers));
            Assert.That(post.GetProperty("responses").GetProperty("202").GetProperty("content").GetProperty("application/json").GetProperty("schema").GetProperty("$ref").GetString(),
                Is.EqualTo("#/components/schemas/InfiniteSpartanRender.CourtResponse"));
        }
    }

    private static readonly string[] MatchAnswers = ["202", "400", "415", "429", "503"];

    [Test]
    public async Task TheOpenApiDocument_DescribesAMatch_AsATarSentAsItIs()
    {
        var post = (await OpenApiDocument()).GetProperty("paths").GetProperty("/matches").GetProperty("post");
        var content = post.GetProperty("requestBody").GetProperty("content").EnumerateObject().Single();

        using (Assert.EnterMultipleScope())
        {
            Assert.That(post.GetProperty("requestBody").GetProperty("required").GetBoolean(), Is.True);
            Assert.That(content.Name, Is.EqualTo("application/x-tar"));
            Assert.That(content.Value.GetProperty("schema").GetProperty("format").GetString(), Is.EqualTo("binary"));
            Assert.That(post.GetProperty("responses").EnumerateObject().Select(r => r.Name), Is.EquivalentTo(MatchAnswers));
        }
    }

    [Test]
    public async Task SwaggerUi_ShowsTheDocument()
    {
        using var factory = Factory("/nonexistent/blender", withData: false);
        var client = factory.CreateClient();

        var page = await client.GetAsync("/swagger/index.html");
        var script = await client.GetStringAsync("/swagger/index.js");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(page.StatusCode, Is.EqualTo(HttpStatusCode.OK));
            Assert.That(script, Does.Contain("v1/swagger.json").And.Contain("Infinite Spartan Render"));
        }
    }

    private async Task<JsonElement> OpenApiDocument()
    {
        using var factory = Factory("/nonexistent/blender", withData: false);
        return await factory.CreateClient().GetFromJsonAsync<JsonElement>("/swagger/v1/swagger.json");
    }

    private static string Shape(JsonElement schema)
    {
        if (schema.TryGetProperty("$ref", out var reference)) return reference.GetString()!.Split('.')[^1];
        if (schema.TryGetProperty("oneOf", out var choices) || schema.TryGetProperty("anyOf", out choices))
        {
            var shapes = choices.EnumerateArray().Select(Shape).ToList();
            return string.Join('|', shapes.Where(s => s != "null")) + (shapes.Contains("null") ? "?" : "");
        }
        var types = schema.GetProperty("type") is { ValueKind: JsonValueKind.Array } many
            ? many.EnumerateArray().Select(t => t.GetString()!).ToList()
            : [schema.GetProperty("type").GetString()!];
        var type = string.Join('|', types.Where(t => t != "null"));
        if (type == "array") type = Shape(schema.GetProperty("items")) + "[]";
        if (type == "object" && schema.TryGetProperty("additionalProperties", out var values)) type = "{" + Shape(values) + "}";
        if (type.Length == 0) return "null";
        return types.Contains("null") ? type + "?" : type;
    }

    private static IEnumerable<JsonProperty> Descendants(JsonElement element) => element.ValueKind switch
    {
        JsonValueKind.Object => element.EnumerateObject().SelectMany(p => Descendants(p.Value).Prepend(p)),
        JsonValueKind.Array => element.EnumerateArray().SelectMany(Descendants),
        _ => [],
    };

    [Test]
    public async Task RendersAreCounted_ByOutcome()
    {
        var counts = new Dictionary<string, long>();
        using var listener = new MeterListener();
        listener.InstrumentPublished = (instrument, l) =>
        {
            if (instrument.Meter.Name == RenderTelemetry.Name) l.EnableMeasurementEvents(instrument);
        };
        listener.SetMeasurementEventCallback<long>((instrument, value, tags, _) =>
        {
            if (instrument.Name != "spartan_render.jobs") return;
            var outcome = tags.ToArray().Single(t => t.Key == "outcome").Value!.ToString()!;
            lock (counts) counts[outcome] = counts.GetValueOrDefault(outcome) + value;
        });
        listener.Start();

        using var factory = Factory("/nonexistent/blender", withData: false);
        var client = factory.CreateClient();
        var body = new { core = "Mark VII", armor = new Dictionary<string, string>(), coating = "1", output = "png", size = "small" };

        var first = await client.PostAsJsonAsync("/spartans", body);
        var id = (await first.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;
        for (var i = 0; i < 100 && !File.Exists(Path.Combine(_dir, "cache", $"{id}.png")); i++) await Task.Delay(20);
        await client.PostAsJsonAsync("/spartans", body);

        listener.RecordObservableInstruments();
        lock (counts)
        {
            Assert.That(counts.GetValueOrDefault("done"), Is.EqualTo(1));
            Assert.That(counts.GetValueOrDefault("cached"), Is.EqualTo(1));
        }
    }

    [Test]
    public void ForwardedHeaders_TrustOnlyTheConfiguredNetworks()
    {
        var config = new ConfigurationBuilder().AddInMemoryCollection(new Dictionary<string, string?>
        {
            ["KnownIPNetworks:0"] = "10.42.0.0/16",
            ["KnownIPNetworks:1"] = "not-a-network",
            ["KnownProxies:0"] = "192.168.1.1",
            ["ForwardLimit"] = "2",
        }).Build();
        var options = new ForwardedHeadersOptions();
        var defaults = options.KnownIPNetworks.Count;

        ForwardedHeadersSetup.Apply(options, config);

        Assert.That(options.KnownIPNetworks, Has.Count.EqualTo(defaults + 1));
        Assert.That(options.KnownIPNetworks.Select(n => n.ToString()), Does.Contain("10.42.0.0/16"));
        Assert.That(options.KnownProxies.Select(p => p.ToString()), Does.Contain("192.168.1.1"));
        Assert.That(options.ForwardLimit, Is.EqualTo(2));
    }
}
