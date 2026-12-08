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

    [Test]
    public async Task TheOpenApiDocument_NamesTheApi_ItsOperations_AndItsSchemas()
    {
        var doc = await OpenApiDocument();

        Assert.That(doc.GetProperty("openapi").GetString(), Does.StartWith("3.2"));
        Assert.That(doc.GetProperty("info").GetProperty("title").GetString(), Is.EqualTo("Infinite Spartan Render"));
        Assert.That(doc.GetProperty("info").GetProperty("version").GetString(), Is.EqualTo("v1"));
        Assert.That(doc.TryGetProperty("servers", out var servers) && servers.GetArrayLength() > 0, Is.False);

        var operations = doc.GetProperty("paths").EnumerateObject()
            .SelectMany(path => path.Value.EnumerateObject().Select(op =>
                $"{op.Name} {path.Name} {op.Value.GetProperty("operationId").GetString()}: {op.Value.GetProperty("summary").GetString()}"));
        Assert.That(operations, Is.EquivalentTo(new[]
        {
            "post /spartans SubmitSpartan: Ask for a render (png) or a model (glb) of a Spartan loadout",
            "get /catalog GetCatalog: What a loadout may name: the cores with their pieces, the coating ids, the visor titles and the weapons.",
            "get /spartans/{id} GetSpartanJob: The state of a job: queued, running, done or failed",
            "get /spartans/{id}/file GetSpartanFile: The finished PNG or GLB",
            "post /spartan-sets SubmitSpartanSet: Ask for a Spartan in a chosen stance and in the neutral one: a GLB, a body PNG and a headshot PNG of each",
            "get /spartan-sets/{id} GetSpartanSet: The state of a set and the url of each of its five files",
        }));

        var schemas = doc.GetProperty("components").GetProperty("schemas");
        Assert.That(schemas.EnumerateObject().Select(s => s.Name), Is.EquivalentTo(new[]
        {
            "Catalog", "CatalogBody", "CatalogCore", "CatalogPiece", "CatalogPose", "CatalogRegion", "CatalogWeapon",
            "ErrorResponse", "JobResponse", "JobStatusResponse", "Loadout", "PartId", "SetItemResponse", "SetResponse",
            "SpartanSetRequest",
        }.Select(name => "InfiniteSpartanRender." + name)));
        Assert.That(Descendants(doc).Where(p => p.Name == "$ref").Select(p => p.Value.GetString()!.Split('/')[^1]),
            Is.SubsetOf(schemas.EnumerateObject().Select(s => s.Name)));
    }

    [TestCase("/spartans", "InfiniteSpartanRender.Loadout")]
    [TestCase("/spartan-sets", "InfiniteSpartanRender.SpartanSetRequest")]
    public async Task TheOpenApiDocument_DescribesWhatIsPosted_AndAnswered(string path, string schema)
    {
        var post = (await OpenApiDocument()).GetProperty("paths").GetProperty(path).GetProperty("post");

        var body = post.GetProperty("requestBody");
        Assert.That(body.GetProperty("required").GetBoolean(), Is.True);
        Assert.That(body.GetProperty("content").EnumerateObject().Select(c => c.Name), Is.EqualTo(new[] { "application/json" }));
        Assert.That(body.GetProperty("content").GetProperty("application/json").GetProperty("schema").GetProperty("$ref").GetString(),
            Is.EqualTo("#/components/schemas/" + schema));
        Assert.That(post.GetProperty("responses").EnumerateObject().Select(r => r.Name), Is.EquivalentTo(new[] { "202", "400", "429", "503" }));
    }

    [Test]
    public async Task TheOpenApiDocument_CallsANumberANumber()
    {
        var doc = await OpenApiDocument();
        var schemas = doc.GetProperty("components").GetProperty("schemas");
        var loadout = schemas.GetProperty("InfiniteSpartanRender.Loadout").GetProperty("properties");

        Assert.That(loadout.EnumerateObject().Select(p => p.Name), Is.EquivalentTo(new[]
        {
            "bodyType", "leftArm", "rightArm", "leftLeg", "rightLeg", "core", "armor", "parts", "coating", "visor",
            "disableDamage", "output", "size", "framing", "stance", "weapon", "weaponCoating", "extraPoses", "weaponCoatings",
            "hasExtraPoses",
        }));
        Assert.That(Types(loadout.GetProperty("stance")), Is.EquivalentTo(new[] { "integer", "null" }));
        Assert.That(loadout.GetProperty("stance").GetProperty("format").GetString(), Is.EqualTo("int32"));
        Assert.That(Types(loadout.GetProperty("extraPoses").GetProperty("items")), Is.EqualTo(new[] { "integer" }));
        Assert.That(Types(schemas.GetProperty("InfiniteSpartanRender.PartId").GetProperty("properties").GetProperty("region")), Is.EqualTo(new[] { "integer" }));
        Assert.That(loadout.GetProperty("hasExtraPoses").GetProperty("readOnly").GetBoolean(), Is.True);
        Assert.That(loadout.GetProperty("core").TryGetProperty("readOnly", out _), Is.False);
        Assert.That(Descendants(doc).Where(p => p.Name == "pattern"), Is.Empty);
    }

    [Test]
    public async Task SwaggerUi_ShowsTheDocument()
    {
        using var factory = Factory("/nonexistent/blender", withData: false);
        var client = factory.CreateClient();

        Assert.That((await client.GetAsync("/swagger/index.html")).StatusCode, Is.EqualTo(HttpStatusCode.OK));
        Assert.That(await client.GetStringAsync("/swagger/index.js"), Does.Contain("v1/swagger.json").And.Contain("Infinite Spartan Render"));
    }

    private async Task<JsonElement> OpenApiDocument()
    {
        using var factory = Factory("/nonexistent/blender", withData: false);
        var doc = await factory.CreateClient().GetFromJsonAsync<JsonElement>("/swagger/v1/swagger.json");
        // The whole document in the test log, to read what a change did to it
        await TestContext.Progress.WriteLineAsync(doc.GetRawText());
        return doc;
    }

    private static string?[] Types(JsonElement schema) => schema.GetProperty("type") is { ValueKind: JsonValueKind.Array } types
        ? [.. types.EnumerateArray().Select(t => t.GetString())]
        : [schema.GetProperty("type").GetString()];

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
