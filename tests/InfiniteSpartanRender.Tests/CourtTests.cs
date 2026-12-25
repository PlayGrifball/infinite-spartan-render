using System.Diagnostics.Metrics;
using System.Net;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;

namespace InfiniteSpartanRender.Tests;

public class CourtTests
{
    private sealed class FakeRunner : IBlenderRunner
    {
        public int Calls;
        public int Running;
        public int MostAtOnce;
        public int Cancelled;
        public bool Fail;
        // The export writes its phone copy beside the court, as court.py does (post.phone_path)
        public bool Phone;
        public string? Refuse;
        public string? FailWith;
        public readonly System.Collections.Concurrent.ConcurrentQueue<string> Order = new();
        public Task? Gate;
        public string? LastPath;
        public CourtCounts Counts = new(215, 111, 17, 35);
        public readonly System.Collections.Concurrent.ConcurrentBag<(CourtJob Job, byte[] Map)> Courts = new();
        // The light probes each court was given, in the order they ran
        public readonly System.Collections.Concurrent.ConcurrentQueue<byte[]?> LightProbes = new();

        private async Task Work(CancellationToken cancellationToken)
        {
            Interlocked.Increment(ref Calls);
            var now = Interlocked.Increment(ref Running);
            InterlockedMax(ref MostAtOnce, now);
            try
            {
                if (Gate is not null) await Gate.WaitAsync(cancellationToken);
                await Task.Delay(20, cancellationToken);
            }
            catch (OperationCanceledException)
            {
                Interlocked.Increment(ref Cancelled);
                throw;
            }
            finally { Interlocked.Decrement(ref Running); }
        }

        private static void InterlockedMax(ref int target, int value)
        {
            int seen;
            while ((seen = Volatile.Read(ref target)) < value && Interlocked.CompareExchange(ref target, value, seen) != seen) { }
        }

        public async Task RunAsync(Loadout loadout, string outputPath, CancellationToken cancellationToken)
        {
            await Work(cancellationToken);
            Order.Enqueue($"spartan {loadout.Output} {loadout.Framing}");
            await File.WriteAllTextAsync(outputPath, "spartan", cancellationToken);
        }

        public async Task RunAnimationsAsync(AnimationsJob animations, string outputPath, CancellationToken cancellationToken)
        {
            await Work(cancellationToken);
            Order.Enqueue("animations");
            await File.WriteAllTextAsync(outputPath, "clips", cancellationToken);
        }

        public async Task<CourtCounts> RunCourtAsync(CourtJob court, string outputPath, CancellationToken cancellationToken)
        {
            Courts.Add((court, await File.ReadAllBytesAsync(court.Map, cancellationToken)));
            LightProbes.Enqueue(court.LightProbes is { } probes ? await File.ReadAllBytesAsync(probes, cancellationToken) : null);
            LastPath = outputPath;
            if (Phone) await File.WriteAllTextAsync(RenderService.PhonePath(outputPath), "phone court", cancellationToken);
            await Work(cancellationToken);
            Order.Enqueue($"court {court.Radius}");
            if (Refuse is not null) throw new CourtRefusedException(Refuse);
            if (FailWith is not null) throw new CourtFailedException(FailWith);
            if (Fail) throw new InvalidOperationException("blender broke");
            await File.WriteAllTextAsync(outputPath, $"court {court.Radius} {court.Draco}", cancellationToken);
            return Counts;
        }
    }

    private static readonly byte[] MapBytes = Encoding.UTF8.GetBytes("a forge map");

    private string _dir = "";
    private string _cache = "";
    private string _work = "";
    private string _data = "";
    private readonly Dictionary<string, string> _settings = new();
    private FakeRunner _runner = new();
    private WebApplicationFactory<Program> _factory = null!;
    private HttpClient _client = null!;

    [SetUp]
    public void SetUp()
    {
        _settings.Clear();
        _dir = Path.Combine(Path.GetTempPath(), "isr-court-" + Guid.NewGuid().ToString("N"));
        _cache = Path.Combine(_dir, "cache");
        _work = Path.Combine(_dir, "work");
        _data = Directory.CreateDirectory(Path.Combine(_dir, "data")).FullName;
        File.WriteAllText(Path.Combine(_data, "forge_objects.json"), "{}");
        _runner = new FakeRunner();
        Start();
    }

    // The service again, over the same cache, work and data folders: a restart.
    private void Start()
    {
        _client?.Dispose();
        _factory?.Dispose();
        _factory = Factory();
        _client = _factory.CreateClient();
    }

    private WebApplicationFactory<Program> Factory() =>
        new WebApplicationFactory<Program>().WithWebHostBuilder(b =>
        {
            b.UseSetting("Render:CacheDirectory", _cache);
            b.UseSetting("Render:WorkDirectory", _work);
            b.UseSetting("Render:DataDirectory", _data);
            b.UseSetting("Render:WarmImports", "false");
            b.UseSetting("Render:ApiKeys:0:Name", "grif-test");
            b.UseSetting("Render:ApiKeys:0:Key", "test-secret");
            foreach (var (k, v) in _settings) b.UseSetting(k, v);
            b.ConfigureServices(s => s.Replace(ServiceDescriptor.Singleton<IBlenderRunner>(_runner)));
        });

    [TearDown]
    public void TearDown()
    {
        _client.Dispose();
        _factory.Dispose();
        if (Directory.Exists(_dir)) Directory.Delete(_dir, true);
    }

    private static object Whole(byte[]? map = null) => new { map = Convert.ToBase64String(map ?? MapBytes) };

    private static object Body(byte[]? map = null, double radius = 30, bool draco = false) =>
        new { map = Convert.ToBase64String(map ?? MapBytes), radius, draco };

    private static StringContent Json(string json) => new(json, Encoding.UTF8, "application/json");

    private async Task<string> Post(object? body = null) =>
        (await (await _client.PostAsJsonAsync("/courts", body ?? Body())).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;

    private async Task<JsonElement> WhenIn(string id, string wanted)
    {
        for (var i = 0; i < 200; i++)
        {
            var doc = await _client.GetFromJsonAsync<JsonElement>($"/courts/{id}");
            if (doc.GetProperty("state").GetString() == wanted) return doc;
            await Task.Delay(20);
        }
        throw new TimeoutException($"the court never was {wanted}");
    }

    private static (int?, int?, int?, int?) CountsOf(JsonElement court)
    {
        static int? At(JsonElement e, string name) => e.GetProperty(name).ValueKind == JsonValueKind.Null ? null : e.GetProperty(name).GetInt32();
        return (At(court, "objects"), At(court, "placed"), At(court, "skipped"), At(court, "models"));
    }

    [Test]
    public async Task APostedMap_IsAccepted_ExportedAndServedAsGltfBinary()
    {
        var response = await _client.PostAsJsonAsync("/courts", Body());
        var accepted = await response.Content.ReadFromJsonAsync<JsonElement>();
        var id = accepted.GetProperty("id").GetString()!;

        var done = await WhenIn(id, "done");
        var file = await _client.GetAsync($"/courts/{id}/file");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.Accepted));
            Assert.That(response.Headers.Location!.ToString(), Is.EqualTo($"/courts/{id}"));
            Assert.That(accepted.GetProperty("state").GetString(), Is.EqualTo("queued"));
            Assert.That(CountsOf(accepted), Is.EqualTo(((int?)null, (int?)null, (int?)null, (int?)null)), "nothing is placed before the export");
            Assert.That(CountsOf(done), Is.EqualTo(((int?)215, (int?)111, (int?)17, (int?)35)));
            Assert.That(done.GetProperty("error").ValueKind, Is.EqualTo(JsonValueKind.Null));
            Assert.That(file.StatusCode, Is.EqualTo(HttpStatusCode.OK));
            Assert.That(file.Content.Headers.ContentType!.MediaType, Is.EqualTo("model/gltf-binary"));
            Assert.That(await file.Content.ReadAsStringAsync(), Is.EqualTo("court 30 False"));
        }
    }

    private async Task<string> PostBlend(object? body = null) =>
        (await (await _client.PostAsJsonAsync("/blends", body ?? Whole())).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;

    private async Task BlendDone(string id)
    {
        for (var i = 0; i < 200; i++)
        {
            if ((await _client.GetFromJsonAsync<JsonElement>($"/blends/{id}")).GetProperty("state").GetString() == "done") return;
            await Task.Delay(20);
        }
        throw new TimeoutException("the Blender file never was done");
    }

    [Test]
    public async Task AMapPostedForABlenderFile_IsExportedAsOne_AndServedAsOne()
    {
        var response = await _client.PostAsJsonAsync("/blends", Whole());
        var id = (await response.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;
        await BlendDone(id);
        var file = await _client.GetAsync($"/blends/{id}/file");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.Accepted));
            Assert.That(response.Headers.Location!.ToString(), Is.EqualTo($"/blends/{id}"));
            Assert.That(_runner.Courts.Single().Job.Blend, Is.True);
            Assert.That(_runner.LastPath, Does.EndWith(".blend"), "Blender's own extension");
            Assert.That(file.Content.Headers.ContentType!.MediaType, Is.EqualTo("application/x-blender"));
            Assert.That(file.Content.Headers.ContentDisposition!.FileName, Is.EqualTo($"map-{id}.blend"));
            Assert.That(CourtFiles(), Is.EquivalentTo(new[] { id + ".blend", id + ".json" }));
        }
    }

    [Test]
    public async Task ABlenderFileAndACourtOfOneMap_AreTwoFiles_AndNeitherAnswersForTheOther()
    {
        _runner.Counts = new CourtCounts(215, 111, 17, 35) { Extent = 400 };
        var court = await Post(Whole());
        await WhenIn(court, "done");
        var blend = await PostBlend();
        await BlendDone(blend);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(blend, Is.Not.EqualTo(court));
            foreach (var path in new[] { $"/courts/{blend}", $"/courts/{blend}/file", $"/blends/{court}", $"/blends/{court}/file" })
                Assert.That((await _client.GetAsync(path)).StatusCode, Is.EqualTo(HttpStatusCode.NotFound), path);
        }
    }

    [Test]
    public async Task ABodyThatSaysBlend_IsStillACourt()
    {
        var id = await Post(new { map = Convert.ToBase64String(MapBytes), blend = true });
        await WhenIn(id, "done");

        Assert.That(_runner.Courts.Single().Job.Blend, Is.False);
    }

    [Test]
    public async Task ABlenderFileDoneBeforeARestart_IsStillServed_AndNotMadeAgain()
    {
        var id = await PostBlend();
        await BlendDone(id);
        Start();

        using (Assert.EnterMultipleScope())
        {
            Assert.That((await _client.GetAsync($"/blends/{id}/file")).StatusCode, Is.EqualTo(HttpStatusCode.OK));
            Assert.That(await PostBlend(), Is.EqualTo(id));
            Assert.That(_runner.Calls, Is.EqualTo(1));
        }
    }

    [Test]
    public async Task TheSweep_DropsAnOldBlenderFileWithItsCounts_AndNeverTheCountsBeforeIt()
    {
        var id = await PostBlend();
        await BlendDone(id);
        var service = _factory.Services.GetRequiredService<RenderService>();
        File.SetLastWriteTimeUtc(Path.Combine(_cache, "courts", id + ".json"), DateTime.UtcNow.AddDays(-40));
        service.Sweep(DateTimeOffset.UtcNow);
        Assert.That(CourtFiles(), Is.EquivalentTo(new[] { id + ".blend", id + ".json" }));

        foreach (var file in Directory.GetFiles(Path.Combine(_cache, "courts"), id + ".*")) File.SetLastWriteTimeUtc(file, DateTime.UtcNow.AddDays(-40));
        service.Sweep(DateTimeOffset.UtcNow);
        Assert.That(CourtFiles(), Is.Empty);
    }

    [Test]
    public async Task APartOfAMap_IsABlenderFileOfItsOwn()
    {
        _runner.Counts = new CourtCounts(215, 111, 17, 35) { Extent = 400 };
        var part = await PostBlend(Body(radius: 20));
        await BlendDone(part);
        var whole = await PostBlend();
        await BlendDone(whole);

        Assert.That((part == whole, _runner.Calls), Is.EqualTo((false, 2)));
    }

    [Test]
    public async Task TheRunnerIsGivenTheMapAsAFile_TheRadiusAndTheCompression_AndTheFileGoesAfterTheRun()
    {
        var id = await Post(Body(radius: 20.5, draco: true));
        await WhenIn(id, "done");

        var (job, map) = _runner.Courts.Single();

        using (Assert.EnterMultipleScope())
        {
            Assert.That(map, Is.EqualTo(MapBytes));
            Assert.That(job.Radius, Is.EqualTo(21), "the radius in whole units");
            Assert.That(job.Draco, Is.True);
            Assert.That((job.MaxObjects, job.MaxPictures, job.MaxPixels), Is.EqualTo((10000, 1000, 512_000_000L)), "what a court may be, for the script to refuse more");
            Assert.That(job.Map, Does.StartWith(_work));
            Assert.That(File.Exists(job.Map), Is.False, "the map is kept only until its run ends");
            Assert.That(_runner.LastPath, Does.EndWith(".glb"), "Blender's exporter appends the extension when it is missing");
        }
    }

    [Test]
    public async Task LightProbes_AreGivenToTheRunnerAsAFile_AndMakeACourtOfItsOwn()
    {
        byte[] probes = [7, 8, 9];
        var id = await Post(new { map = Convert.ToBase64String(MapBytes), radius = 30, lightProbes = Convert.ToBase64String(probes) });
        await WhenIn(id, "done");
        var without = await Post(Body(radius: 30));
        await WhenIn(without, "done");
        var empty = await Post(new { map = Convert.ToBase64String(MapBytes), radius = 30, lightProbes = "" });
        var given = _runner.Courts.Select(court => court.Job.LightProbes).Single(path => path is not null);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(_runner.LightProbes, Is.EqualTo(new byte[]?[] { probes, null }));
            Assert.That(given, Does.StartWith(_work));
            Assert.That(File.Exists(given), Is.False, "they go with the map when the run ends");
            Assert.That(without, Is.Not.EqualTo(id));
            Assert.That(empty, Is.EqualTo(without), "none posted and an empty text are the same court");
        }
    }

    [Test]
    public async Task LightProbesOverTheLimit_Get413_WithoutExporting()
    {
        var response = await _client.PostAsync("/courts", Json($$"""{"map":"{{Convert.ToBase64String(MapBytes)}}","lightProbes":"{{Convert.ToBase64String(new byte[CourtRequest.MaxLightProbesBytes + 1])}}"}"""));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.RequestEntityTooLarge));
            Assert.That((await response.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("error").GetString(), Is.EqualTo(CourtEndpoint.ProbesTooLarge));
            Assert.That(_runner.Calls, Is.Zero);
        }
    }

    [Test]
    public async Task RadiusLeftOutOrNull_IsTheWholeMap_OneCourtOfItsOwn()
    {
        var id = await Post(new { map = Convert.ToBase64String(MapBytes) });
        await WhenIn(id, "done");

        var again = await _client.PostAsync("/courts", Json($$"""{"map":"{{Convert.ToBase64String(MapBytes)}}","radius":null}"""));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(_runner.Courts.Single().Job.Radius, Is.Null, "no radius for the script: every object of the map");
            Assert.That((await again.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString(), Is.EqualTo(id));
            Assert.That(_runner.Calls, Is.EqualTo(1));
            Assert.That(await Post(Body(radius: 30)), Is.Not.EqualTo(id), "a part of the map is another court");
        }
    }

    [Test]
    public async Task TheSameMapTwice_IsExportedOnce_AndAnsweredDoneWithItsCounts()
    {
        var id = await Post();
        await WhenIn(id, "done");

        var second = await (await _client.PostAsJsonAsync("/courts", Body())).Content.ReadFromJsonAsync<JsonElement>();

        using (Assert.EnterMultipleScope())
        {
            Assert.That(second.GetProperty("id").GetString(), Is.EqualTo(id));
            Assert.That(second.GetProperty("state").GetString(), Is.EqualTo("done"));
            Assert.That(CountsOf(second), Is.EqualTo(((int?)215, (int?)111, (int?)17, (int?)35)));
            Assert.That(_runner.Calls, Is.EqualTo(1));
        }
    }

    [Test]
    public async Task ACourtDoneBeforeARestart_IsStillDone_WithItsCountsAndItsFile()
    {
        var id = await Post();
        await WhenIn(id, "done");

        Start();
        var after = await _client.GetFromJsonAsync<JsonElement>($"/courts/{id}");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(await Post(), Is.EqualTo(id), "the id is the same in every process");
            Assert.That(after.GetProperty("state").GetString(), Is.EqualTo("done"));
            Assert.That(CountsOf(after), Is.EqualTo(((int?)215, (int?)111, (int?)17, (int?)35)));
            Assert.That((await _client.GetAsync($"/courts/{id}/file")).StatusCode, Is.EqualTo(HttpStatusCode.OK));
            Assert.That(_runner.Calls, Is.EqualTo(1));
        }
    }

    [Test]
    public async Task ACourtWhoseCountsWereLost_IsStillDone_WithoutThem()
    {
        var id = await Post();
        await WhenIn(id, "done");
        await File.WriteAllTextAsync(Path.Combine(_cache, "courts", id + ".json"), "not json");

        var court = await _client.GetFromJsonAsync<JsonElement>($"/courts/{id}");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(court.GetProperty("state").GetString(), Is.EqualTo("done"));
            Assert.That(CountsOf(court), Is.EqualTo(((int?)null, (int?)null, (int?)null, (int?)null)));
        }
    }

    [Test]
    public async Task AnotherMapRadiusOrCompression_IsAnotherCourt()
    {
        _settings["Render:CourtMaxQueued"] = "4";
        Start();
        var ids = new[]
        {
            await Post(),
            await Post(Body(map: Encoding.UTF8.GetBytes("another map"))),
            await Post(Body(radius: 20)),
            await Post(Body(draco: true)),
        };

        using (Assert.EnterMultipleScope())
        {
            Assert.That(ids.Distinct().Count(), Is.EqualTo(4));
            Assert.That(ids, Has.All.Match("^[0-9a-f]{32}$"));
        }
    }

    [TestCase("court.py")]
    [TestCase("forge.py")]
    [TestCase("telescope.py")]
    [TestCase("retile.py", Description = "a module only another module imports")]
    [TestCase("machines.json", Description = "a list a module names")]
    [TestCase("optimize/optimize.mjs")]
    [TestCase("optimize/pack.mjs")]
    [TestCase("optimize/package-lock.json")]
    [TestCase("ekur.version")]
    [TestCase("spartan.py", false, Description = "nothing of a court's")]
    public async Task AChangedCourtScript_OrAnotherEkur_ChangesTheId_SoOldFilesAreNotServed(string file, bool changes = true)
    {
        var scripts = Directory.CreateDirectory(Path.Combine(_dir, "scripts")).FullName;
        Directory.CreateDirectory(Path.Combine(scripts, "optimize"));
        foreach (var (name, text) in new[]
        {
            ("court.py", "import os\nimport forge\nimport telescope as pieces, os\nSTEP = \"optimize.mjs\"\n"), ("forge.py", "LIST = \"machines.json\"\n"),
            ("telescope.py", "def later():\n    from retile import apply\n"), ("retile.py", "import forge\n"), ("machines.json", "{}"), ("spartan.py", "1"), ("ekur.version", "1"),
            ("optimize/optimize.mjs", "import { pack } from './pack.mjs';\n"), ("optimize/pack.mjs", "1"), ("optimize/package-lock.json", "{}"),
        }) await File.WriteAllTextAsync(Path.Combine(scripts, name), text);
        _settings["Render:CourtScriptPath"] = Path.Combine(scripts, "court.py");
        Start();
        var before = await Post();

        await File.AppendAllTextAsync(Path.Combine(scripts, file), "\n");
        Start();
        var after = await Post();

        Assert.That(after, changes ? Is.Not.EqualTo(before) : Is.EqualTo(before));
    }

    [Test]
    public async Task ChangedGameData_ChangesTheId()
    {
        var before = await Post();

        await File.WriteAllTextAsync(Path.Combine(_data, "forge_materials.json"), "{}");
        Start();

        Assert.That(await Post(), Is.Not.EqualTo(before));
    }

    [TestCase("""{"map":"not base64!","radius":30}""", Description = "bad base64")]
    [TestCase("""{"radius":30}""", Description = "no map")]
    [TestCase("""{"map":"","radius":30}""", Description = "an empty map")]
    [TestCase("""{"map":null}""")]
    [TestCase("""{"map":"YQ==","radius":0}""")]
    [TestCase("""{"map":"YQ==","radius":0.5}""")]
    [TestCase("""{"map":"YQ==","radius":-30}""")]
    [TestCase("""{"map":"YQ==","radius":1000.5}""")]
    [TestCase("""{"map":"YQ==","radius":"wide"}""")]
    [TestCase("""{"map":"YQ==","draco":"yes"}""")]
    [TestCase("null")]
    [TestCase("not json")]
    [TestCase("")]
    public async Task AnInvalidRequest_Gets400WithAMessage_WithoutExporting(string json)
    {
        var response = await _client.PostAsync("/courts", Json(json));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.BadRequest));
            Assert.That((await response.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("error").GetString(), Is.Not.Empty);
            Assert.That(_runner.Calls, Is.Zero);
            Assert.That(Directory.Exists(Path.Combine(_work, "courts")), Is.False, "no map is kept for a refused request");
        }
    }

    [TestCase(1)]
    [TestCase(1000)]
    public async Task TheSmallestAndTheLargestRadius_AreAccepted(double radius)
    {
        Assert.That((await _client.PostAsJsonAsync("/courts", Body(radius: radius))).StatusCode, Is.EqualTo(HttpStatusCode.Accepted));
    }

    [Test]
    public async Task TheLargestRadius_IsWhatTheServiceIsSetTo()
    {
        _settings["Render:CourtMaxRadius"] = "40";
        Start();

        var over = await _client.PostAsJsonAsync("/courts", Body(radius: 41));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(over.StatusCode, Is.EqualTo(HttpStatusCode.BadRequest));
            Assert.That((await over.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("error").GetString(), Is.EqualTo("radius must be between 1 and 40 (engine units), or left out for the whole map"));
            Assert.That((await _client.PostAsJsonAsync("/courts", Body(radius: 40))).StatusCode, Is.EqualTo(HttpStatusCode.Accepted));
        }
    }

    [Test]
    public async Task RadiiOfTheSameWholeUnit_AreOneCourt_ExportedOnce()
    {
        var id = await Post(Body(radius: 30));
        await WhenIn(id, "done");

        var others = new[] { await Post(Body(radius: 30.001)), await Post(Body(radius: 30.4)), await Post(Body(radius: 29.5)) };

        using (Assert.EnterMultipleScope())
        {
            Assert.That(others, Is.All.EqualTo(id), "a radius a hair apart is no new court to export");
            Assert.That(_runner.Calls, Is.EqualTo(1));
            Assert.That(_runner.Courts.Single().Job.Radius, Is.EqualTo(30));
            Assert.That(await Post(Body(radius: 31)), Is.Not.EqualTo(id));
        }
    }

    [Test]
    public async Task OnlyAFewCourtsWaitAtOnce_TheNextGets503_AndARenderIsStillTaken()
    {
        var gate = new TaskCompletionSource();
        _runner.Gate = gate.Task;
        var running = await Post();
        await WhenIn(running, "running");
        var waiting = new[] { await _client.PostAsJsonAsync("/courts", Body(radius: 20)), await _client.PostAsJsonAsync("/courts", Body(radius: 21)) };

        var refused = await _client.PostAsJsonAsync("/courts", Body(radius: 22));
        var maps = Directory.GetFiles(Path.Combine(_work, "courts")).Length;
        var joined = await _client.PostAsJsonAsync("/courts", Body(radius: 21));
        var spartan = await _client.PostAsJsonAsync("/spartans", new { core = "Mark VII", armor = new Dictionary<string, string>(), output = "png", size = "small" });
        gate.SetResult();
        await WhenIn(running, "done");
        for (var i = 0; i < 200 && _runner.Calls < 4; i++) await Task.Delay(20);
        var later = await _client.PostAsJsonAsync("/courts", Body(radius: 22));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(waiting.Select(w => w.StatusCode), Is.All.EqualTo(HttpStatusCode.Accepted), "two may wait (CourtMaxQueued)");
            Assert.That(refused.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
            Assert.That(refused.Headers.RetryAfter, Is.Not.Null);
            Assert.That(maps, Is.EqualTo(3), "no map is written for the court that cannot wait");
            Assert.That(joined.StatusCode, Is.EqualTo(HttpStatusCode.Accepted), "a court already waiting is joined, not counted again");
            Assert.That(spartan.StatusCode, Is.EqualTo(HttpStatusCode.Accepted), "the renders' queue is not the courts' to fill");
            Assert.That(later.StatusCode, Is.EqualTo(HttpStatusCode.Accepted), "there is room again once the waiting courts ran");
        }
    }

    [Test]
    public async Task OnlyAFewMapsAreReadAtOnce_TheNextGets503WithoutBeingRead()
    {
        var service = _factory.Services.GetRequiredService<RenderService>();
        using (Assert.EnterMultipleScope())
        {
            Assert.That(service.TryStartCourtUpload(), Is.True);
            Assert.That(service.TryStartCourtUpload(), Is.True);
            Assert.That(service.TryStartCourtUpload(), Is.False, "two at once (CourtMaxUploads)");
        }

        var busy = await _client.PostAsync("/courts", Json("not json"));
        service.EndCourtUpload();
        var taken = await _client.PostAsJsonAsync("/courts", Body());
        service.EndCourtUpload();

        using (Assert.EnterMultipleScope())
        {
            Assert.That(busy.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable), "answered without the body being looked at");
            Assert.That(busy.Headers.RetryAfter, Is.Not.Null);
            Assert.That(taken.StatusCode, Is.EqualTo(HttpStatusCode.Accepted));
            Assert.That(service.TryStartCourtUpload(), Is.True, "a request gives its place back when it ends");
        }
    }

    [Test]
    public async Task AMapOneByteOverTheLimit_Gets413_WithoutExporting()
    {
        var response = await _client.PostAsync("/courts", Json($$"""{"map":"{{Convert.ToBase64String(new byte[CourtRequest.MaxMapBytes + 1])}}"}"""));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.RequestEntityTooLarge));
            Assert.That((await response.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("error").GetString(), Is.EqualTo(CourtEndpoint.TooLarge));
            Assert.That(_runner.Calls, Is.Zero);
        }
    }

    [Test]
    public async Task ABodyLargerThanAnyMap_Gets413_WithoutBeingRead()
    {
        var response = await _client.PostAsync("/courts", Json(new string(' ', (int)CourtEndpoint.MaxBodyBytes + 1)));

        Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.RequestEntityTooLarge));
    }

    [Test]
    public async Task ACourtIsQueued_ThenRunning_ThenDone()
    {
        var gate = new TaskCompletionSource();
        _runner.Gate = gate.Task;
        var first = await Post();
        await WhenIn(first, "running");
        var second = await Post(Body(radius: 20));

        var waiting = await _client.GetFromJsonAsync<JsonElement>($"/courts/{second}");
        var early = await _client.GetAsync($"/courts/{first}/file");
        gate.SetResult();
        await WhenIn(first, "done");
        await WhenIn(second, "done");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(waiting.GetProperty("state").GetString(), Is.EqualTo("queued"));
            Assert.That(early.StatusCode, Is.EqualTo(HttpStatusCode.NotFound), "no file until the court is done");
            Assert.That(_runner.MostAtOnce, Is.EqualTo(1));
        }
    }

    [Test]
    public async Task TheSameMapAgainWhileItRuns_JoinsTheRun()
    {
        var gate = new TaskCompletionSource();
        _runner.Gate = gate.Task;
        var id = await Post();
        await WhenIn(id, "running");

        var again = await (await _client.PostAsJsonAsync("/courts", Body())).Content.ReadFromJsonAsync<JsonElement>();
        gate.SetResult();
        await WhenIn(id, "done");

        using (Assert.EnterMultipleScope())
        {
            Assert.That((again.GetProperty("id").GetString(), again.GetProperty("state").GetString()), Is.EqualTo((id, "running")));
            Assert.That(_runner.Calls, Is.EqualTo(1));
        }
    }

    [Test]
    public async Task ACourtAndASpartan_NeverRunAtOnce()
    {
        var gate = new TaskCompletionSource();
        _runner.Gate = gate.Task;
        var court = await Post();
        // Running before the Spartan is asked for: a render waiting when the slot is taken would go first
        await WhenIn(court, "running");
        var spartan = await _client.PostAsJsonAsync("/spartans", new { core = "Mark VII", armor = new Dictionary<string, string>(), output = "png", size = "small" });
        var spartanId = (await spartan.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;
        var other = await Post(Body(radius: 20));
        await Task.Delay(100);

        var spartanWhileTheCourtRuns = (await _client.GetFromJsonAsync<JsonElement>($"/spartans/{spartanId}")).GetProperty("state").GetString();
        gate.SetResult();
        await WhenIn(court, "done");
        await WhenIn(other, "done");
        for (var i = 0; i < 200 && !File.Exists(Path.Combine(_cache, spartanId + ".png")); i++) await Task.Delay(20);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(spartanWhileTheCourtRuns, Is.EqualTo("queued"));
            Assert.That(File.Exists(Path.Combine(_cache, spartanId + ".png")), Is.True);
            Assert.That(_runner.Calls, Is.EqualTo(3));
            Assert.That(_runner.MostAtOnce, Is.EqualTo(1), "one slot for renders and courts");
        }
    }

    private Task<HttpResponseMessage> Spartan(string? priority, string output = "png") =>
        _client.PostAsJsonAsync("/spartans", new { core = "Mark VII", armor = new Dictionary<string, string>(), output, size = "small", priority });

    private static async Task<string> IdOf(HttpResponseMessage response) => (await response.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;

    private async Task WhenRan(int jobs)
    {
        for (var i = 0; i < 300 && _runner.Order.Count < jobs; i++) await Task.Delay(20);
    }

    [Test]
    public async Task AFreedSlot_TakesAnAnimationFile_ThenASpartanAPersonAskedFor_ThenACourt_ThenTheOtherSpartans()
    {
        Directory.CreateDirectory(Path.Combine(_data, "anims", "spartan_armor"));
        var gate = new TaskCompletionSource();
        _runner.Gate = gate.Task;
        await WhenIn(await Post(), "running");
        // Asked for in the opposite order of their classes
        await Spartan(null);
        await Spartan("background", "glb");
        await Post(Body(radius: 20));
        var asked = await _client.PostAsJsonAsync("/spartans", new { core = "Mark VII", armor = new Dictionary<string, string>(), output = "png", size = "small", framing = "head", priority = "asked" });
        var animations = await _client.GetAsync("/spartan-animations/hammer");

        gate.SetResult();
        await WhenRan(6);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(asked.StatusCode, Is.EqualTo(HttpStatusCode.Accepted));
            Assert.That(animations.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable), "being made: ask again");
            Assert.That(_runner.Order, Is.EqualTo(ByClass), "a map goes before every Spartan but the ones a person is waiting for; the two background ones in the order they came");
        }
    }

    private static readonly string[] ByClass = ["court 30", "animations", "spartan png head", "court 20", "spartan png body", "spartan glb body"];

    [Test]
    public async Task ASpartanWaitingInTheBackground_ThatAPersonThenAsksFor_GoesBeforeTheCourts_AndIsStillOneRender()
    {
        var gate = new TaskCompletionSource();
        _runner.Gate = gate.Task;
        await WhenIn(await Post(), "running");
        var background = await IdOf(await Spartan(null));
        await Post(Body(radius: 20));

        var asked = await IdOf(await Spartan("asked"));
        gate.SetResult();
        await WhenRan(3);
        await Task.Delay(100);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(asked, Is.EqualTo(background), "how it is asked for is no part of what is rendered");
            Assert.That(_runner.Order, Is.EqualTo(RaisedSpartanThenCourt));
        }
    }

    private static readonly string[] RaisedSpartanThenCourt = ["court 30", "spartan png body", "court 20"];

    [Test]
    public async Task APriorityThatIsNeitherAskedNorBackground_Is400()
    {
        var response = await Spartan("urgent");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.BadRequest));
            Assert.That(await response.Content.ReadAsStringAsync(), Does.Contain("priority must be asked or background"));
        }
    }

    [Test]
    public async Task TheQueueDepth_CountsTheWaitingCourtsToo()
    {
        var gate = new TaskCompletionSource();
        _runner.Gate = gate.Task;
        await WhenIn(await Post(), "running");
        await Post(Body(radius: 20));
        await Post(Body(radius: 10));

        var depth = _factory.Services.GetRequiredService<RenderService>().QueueDepth;
        gate.SetResult();

        Assert.That(depth, Is.EqualTo(2));
    }

    [Test]
    public async Task AFailedExport_ReportsAGeneralError_KeepsNothing_AndCanBeAskedAgain()
    {
        _runner.Fail = true;
        var id = await Post();
        var failed = await WhenIn(id, "failed");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(failed.GetProperty("error").GetString(), Is.EqualTo(RenderService.CourtFailureMessage));
            Assert.That((await _client.GetAsync($"/courts/{id}/file")).StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
            Assert.That(CourtFiles(), Is.Empty);
            Assert.That(Directory.GetFiles(Path.Combine(_work, "courts")), Is.Empty);
        }

        _runner.Fail = false;
        await Post();
        Assert.That(CountsOf(await WhenIn(id, "done")).Item2, Is.EqualTo(111));
    }

    // The courts in the cache, without their folder's generation marker.
    // Without the folder's marker, which is written beside its place first
    private string[] CourtFiles() =>
        Directory.GetFiles(Path.Combine(_cache, "courts")).Select(f => Path.GetFileName(f)!).Where(f => f is not (CacheGeneration.MarkerName or CacheGeneration.MarkerName + ".partial")).ToArray();

    [Test]
    public async Task ARefusedMapAskedForAgain_IsAnsweredAsItFailed_WithoutAnotherExport()
    {
        _runner.Refuse = "The map has no objects within the radius.";
        var id = await Post();
        await WhenIn(id, "failed");

        var again = await _client.PostAsJsonAsync("/courts", Body());
        var answer = await again.Content.ReadFromJsonAsync<JsonElement>();
        await Task.Delay(100);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(again.StatusCode, Is.EqualTo(HttpStatusCode.Accepted));
            Assert.That((answer.GetProperty("id").GetString(), answer.GetProperty("state").GetString()), Is.EqualTo((id, "failed")));
            Assert.That(answer.GetProperty("error").GetString(), Is.EqualTo("The map has no objects within the radius."));
            Assert.That(_runner.Calls, Is.EqualTo(1), "the same map and radius would be refused the same");
            Assert.That(Directory.GetFiles(Path.Combine(_work, "courts")), Is.Empty);
            Assert.That(await Post(Body(radius: 20)), Is.Not.EqualTo(id), "another radius is another court, and is tried");
        }
    }

    [Test]
    public async Task AnExportThatFailedForAReasonThatIsNotTheMaps_IsToldToTheCaller_CountedAsAFailure_AndTriedAgainWhenAskedAgain()
    {
        var outcomes = new List<string>();
        using var listener = new MeterListener();
        listener.InstrumentPublished = (i, l) => { if (i.Meter.Name == RenderTelemetry.Name && i.Name == "spartan_render.jobs") l.EnableMeasurementEvents(i); };
        listener.SetMeasurementEventCallback<long>((_, _, tags, _) => { lock (outcomes) outcomes.Add(tags.ToArray().Single(x => x.Key == "outcome").Value!.ToString()!); });
        listener.Start();
        _runner.FailWith = CourtFailedException.TookTooLong(1800, wholeMap: false);
        var id = await Post();
        var failed = await WhenIn(id, "failed");

        _runner.FailWith = null;
        var again = await Post();
        var done = await WhenIn(id, "done");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(failed.GetProperty("error").GetString(), Is.EqualTo("The court took longer than 1800 seconds to export: ask again, or for a smaller radius."));
            Assert.That(again, Is.EqualTo(id));
            Assert.That(CountsOf(done).Item2, Is.EqualTo(111), "a hung Blender on a good map is not held against the map for a day");
            Assert.That(_runner.Calls, Is.EqualTo(2));
            lock (outcomes) Assert.That(outcomes, Is.EqualTo(FailedThenDone), "a timeout is a failure the alert counts, not a refusal");
        }
    }

    private static readonly string[] FailedThenDone = ["failed", "done"];

    [Test]
    public async Task ARefusal_IsForgottenWithItsJob_ADayLater()
    {
        _runner.Refuse = "The map has no objects within the radius.";
        var id = await Post();
        await WhenIn(id, "failed");

        _factory.Services.GetRequiredService<RenderService>().Sweep(DateTimeOffset.UtcNow.AddDays(2));
        _runner.Refuse = null;
        await Post();

        Assert.That(CountsOf(await WhenIn(id, "done")).Item2, Is.EqualTo(111));
    }

    [Test]
    public async Task ARefusedMap_FailsWithTheScriptsOwnReason_AndIsNotCountedAsAFailure()
    {
        var outcomes = new List<(string Outcome, string Kind)>();
        using var listener = new MeterListener();
        listener.InstrumentPublished = (i, l) => { if (i.Meter.Name == RenderTelemetry.Name && i.Name == "spartan_render.jobs") l.EnableMeasurementEvents(i); };
        listener.SetMeasurementEventCallback<long>((_, _, tags, _) =>
        {
            var t = tags.ToArray();
            lock (outcomes) outcomes.Add((t.Single(x => x.Key == "outcome").Value!.ToString()!, t.SingleOrDefault(x => x.Key == "kind").Value?.ToString() ?? ""));
        });
        listener.Start();
        _runner.Refuse = "None of the map's objects within the radius has anything to show.";

        var failed = await WhenIn(await Post(), "failed");

        Assert.That(failed.GetProperty("error").GetString(), Is.EqualTo("None of the map's objects within the radius has anything to show."));
        lock (outcomes) Assert.That(outcomes, Is.EqualTo(new[] { ("refused", "court") }));
    }

    private static readonly string[] DoneThenCached = ["done court grif-test", "cached court none"];

    [Test]
    public async Task CourtsAreCounted_ByOutcome_AsCourts_UnderTheCallersName()
    {
        var counted = new List<string>();
        using var listener = new MeterListener();
        listener.InstrumentPublished = (i, l) => { if (i.Meter.Name == RenderTelemetry.Name && i.Name == "spartan_render.jobs") l.EnableMeasurementEvents(i); };
        listener.SetMeasurementEventCallback<long>((_, _, tags, _) =>
        {
            var t = tags.ToArray().ToDictionary(x => x.Key, x => x.Value?.ToString());
            lock (counted) counted.Add($"{t["outcome"]} {t.GetValueOrDefault("kind")} {t["caller"]}");
        });
        listener.Start();
        var request = new HttpRequestMessage(HttpMethod.Post, "/courts") { Content = JsonContent.Create(Body()) };
        request.Headers.Add(CallerKeys.Header, "test-secret");

        var id = (await (await _client.SendAsync(request)).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;
        await WhenIn(id, "done");
        await Post();
        // The file is in the cache a moment before its run is counted
        for (var i = 0; i < 100; i++)
        {
            lock (counted) if (counted.Count >= 2) break;
            await Task.Delay(20);
        }

        lock (counted) Assert.That(counted, Is.EquivalentTo(DoneThenCached));
    }

    [Test]
    public async Task AKeyThatMatchesNone_Is401_OnEveryCourtRoute_AndNoKeyIsAllowed()
    {
        var id = new string('a', 32);
        async Task<HttpStatusCode> With(string key, HttpMethod method, string path)
        {
            var request = new HttpRequestMessage(method, path);
            if (method == HttpMethod.Post) request.Content = JsonContent.Create(Body());
            request.Headers.Add(CallerKeys.Header, key);
            return (await _client.SendAsync(request)).StatusCode;
        }

        using (Assert.EnterMultipleScope())
        {
            Assert.That(await With("nope", HttpMethod.Post, "/courts"), Is.EqualTo(HttpStatusCode.Unauthorized));
            Assert.That(await With("nope", HttpMethod.Get, $"/courts/{id}"), Is.EqualTo(HttpStatusCode.Unauthorized));
            Assert.That(await With("nope", HttpMethod.Get, $"/courts/{id}/file"), Is.EqualTo(HttpStatusCode.Unauthorized));
            Assert.That(_runner.Calls, Is.Zero);
            Assert.That(await With("test-secret", HttpMethod.Post, "/courts"), Is.EqualTo(HttpStatusCode.Accepted));
            Assert.That((await _client.PostAsJsonAsync("/courts", Body(radius: 20))).StatusCode, Is.EqualTo(HttpStatusCode.Accepted));
        }
    }

    [Test]
    public async Task WithoutForgeDataInTheDataFolder_ACourtGets503()
    {
        File.Delete(Path.Combine(_data, "forge_objects.json"));

        var response = await _client.PostAsJsonAsync("/courts", Body());
        var unread = await _client.PostAsync("/courts", Json("not json"));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
            Assert.That(await response.Content.ReadAsStringAsync(), Does.Contain("forge_objects.json"));
            Assert.That(unread.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable), "said before the body is read: a map is not taken in for nothing");
            Assert.That(_runner.Calls, Is.Zero);
        }
    }

    [Test]
    public async Task AWorkFolderThatCannotTakeTheMap_Gets503WithRetryAfter_AndKeepsNoJob()
    {
        // A file where the maps' folder would be: writing a map there fails as it does on a full disk
        Directory.CreateDirectory(_work);
        await File.WriteAllTextAsync(Path.Combine(_work, "courts"), "");

        var response = await _client.PostAsJsonAsync("/courts", Body());
        File.Delete(Path.Combine(_work, "courts"));
        var id = await Post();

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
            Assert.That(response.Headers.RetryAfter, Is.Not.Null);
            Assert.That(CountsOf(await WhenIn(id, "done")).Item2, Is.EqualTo(111), "the place it took is free again, and the court can be asked for again");
            Assert.That(_runner.Calls, Is.EqualTo(1));
        }
    }

    [Test]
    public async Task MapsLeftByAnEarlierRun_AreDeletedAtStartup()
    {
        var left = Path.Combine(Directory.CreateDirectory(Path.Combine(_work, "courts")).FullName, new string('a', 32) + ".mvar");
        await File.WriteAllTextAsync(left, "a map whose job died with its process");

        Start();
        await _client.GetAsync("/health/live");

        Assert.That(File.Exists(left), Is.False);
    }

    [Test]
    public async Task AtShutdown_TheRunningCourtIsCancelled_AndNoWaitingCourtLeavesItsMap_AndBothCanBeAskedAgain()
    {
        _runner.Gate = new TaskCompletionSource().Task;
        var running = await Post();
        await WhenIn(running, "running");
        var waiting = await Post(Body(radius: 20));
        var mapsBefore = Directory.GetFiles(Path.Combine(_work, "courts")).Length;

        await _factory.Services.GetRequiredService<Microsoft.Extensions.Hosting.IHost>().StopAsync();
        var mapsAfter = Directory.GetFiles(Path.Combine(_work, "courts"));
        var files = CourtFiles();
        _runner.Gate = null;
        Start();
        var unknown = new[] { await _client.GetAsync($"/courts/{running}"), await _client.GetAsync($"/courts/{waiting}") };
        var again = new[] { await Post(), await Post(Body(radius: 20)) };
        await WhenIn(running, "done");
        await WhenIn(waiting, "done");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(mapsBefore, Is.EqualTo(2));
            Assert.That(_runner.Cancelled, Is.EqualTo(1), "the export under way is stopped");
            Assert.That(mapsAfter, Is.Empty, "neither the stopped court's map nor the waiting one's is left");
            Assert.That(files, Is.Empty, "no half-written court in the cache");
            Assert.That(unknown.Select(u => u.StatusCode), Is.All.EqualTo(HttpStatusCode.NotFound), "jobs do not survive a restart");
            Assert.That(again, Is.EqualTo(new[] { running, waiting }));
        }
    }

    [Test]
    public async Task AFullQueue_Gets503WithRetryAfter_AndKeepsNoMap()
    {
        var gate = new TaskCompletionSource();
        _runner.Gate = gate.Task;
        _settings["Render:MaxQueued"] = "1";
        Start();

        var running = await Post();
        await WhenIn(running, "running");
        var queued = await _client.PostAsJsonAsync("/courts", Body(radius: 20));
        var rejected = await _client.PostAsJsonAsync("/courts", Body(radius: 40));
        var maps = Directory.GetFiles(Path.Combine(_work, "courts")).Length;
        gate.SetResult();

        using (Assert.EnterMultipleScope())
        {
            Assert.That(queued.StatusCode, Is.EqualTo(HttpStatusCode.Accepted));
            Assert.That(rejected.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
            Assert.That(rejected.Headers.RetryAfter, Is.Not.Null);
            Assert.That(maps, Is.EqualTo(2), "the running court's and the queued one's");
        }
    }

    [Test]
    public async Task TooManySubmitsFromOneAddress_Get429()
    {
        _settings["Render:SubmitsPerMinute"] = "2";
        Start();

        var codes = new List<HttpStatusCode>();
        for (var i = 0; i < 3; i++) codes.Add((await _client.PostAsJsonAsync("/courts", Body(radius: 10 + i))).StatusCode);

        Assert.That(codes[2], Is.EqualTo(HttpStatusCode.TooManyRequests));
    }

    [Test]
    public async Task AnUnknownCourt_Is404_AndTellsTheClientToPostAgain()
    {
        var id = new string('a', 32);

        var response = await _client.GetAsync($"/courts/{id}");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
            Assert.That(await response.Content.ReadAsStringAsync(), Does.Contain("POST the map again"));
            Assert.That((await _client.GetAsync($"/courts/{id}/file")).StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
        }
    }

    [Test]
    public async Task AnIdWithPathCharacters_IsNeverReadFromTheCache()
    {
        Directory.CreateDirectory(Path.Combine(_cache, "courts"));
        await File.WriteAllTextAsync(Path.Combine(_cache, "secret.glb"), "x");

        using (Assert.EnterMultipleScope())
        {
            Assert.That((await _client.GetAsync("/courts/..%2Fsecret")).StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
            Assert.That((await _client.GetAsync("/courts/..%2Fsecret/file")).StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
        }
    }

    [Test]
    public async Task ACourtsId_IsNoSpartanJob_AndASpartansIdIsNoCourt()
    {
        var court = await Post();
        await WhenIn(court, "done");
        var spartan = (await (await _client.PostAsJsonAsync("/spartans", new { core = "Mark VII", armor = new Dictionary<string, string>(), output = "glb", size = "small" }))
            .Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;
        for (var i = 0; i < 200 && !File.Exists(Path.Combine(_cache, spartan + ".glb")); i++) await Task.Delay(20);

        using (Assert.EnterMultipleScope())
        {
            Assert.That((await _client.GetAsync($"/spartans/{court}")).StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
            Assert.That((await _client.GetAsync($"/spartans/{court}/file")).StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
            Assert.That((await _client.GetAsync($"/courts/{spartan}")).StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
            Assert.That((await _client.GetAsync($"/courts/{spartan}/file")).StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
        }
    }

    [Test]
    public async Task TheSweep_DropsOldCourts_WithTheirCounts_AndKeepsNewOnes()
    {
        var fresh = await Post();
        var old = await Post(Body(radius: 20));
        await WhenIn(fresh, "done");
        await WhenIn(old, "done");
        foreach (var file in Directory.GetFiles(Path.Combine(_cache, "courts"), old + ".*")) File.SetLastWriteTimeUtc(file, DateTime.UtcNow.AddDays(-40));

        _factory.Services.GetRequiredService<RenderService>().Sweep(DateTimeOffset.UtcNow);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(CourtFiles(), Is.EquivalentTo(new[] { fresh + ".glb", fresh + ".json" }));
            Assert.That((await _client.GetAsync($"/courts/{fresh}/file")).StatusCode, Is.EqualTo(HttpStatusCode.OK));
        }
    }

    [Test]
    public async Task ACourtsPhoneCopy_IsServedToAPhone_AndTheCourtWhenThereIsNone()
    {
        _runner.Phone = true;
        var id = await Post();
        await WhenIn(id, "done");
        _runner.Phone = false;
        var plain = await Post(Body(radius: 20));
        await WhenIn(plain, "done");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(await _client.GetStringAsync($"/courts/{id}/file?phone=true"), Is.EqualTo("phone court"));
            Assert.That(await _client.GetStringAsync($"/courts/{id}/file"), Is.EqualTo("court 30 False"));
            Assert.That(await _client.GetStringAsync($"/courts/{plain}/file?phone=true"), Is.EqualTo("court 20 False"), "its step failed: a phone still gets a court");
            Assert.That(CourtFiles(), Does.Contain(id + ".phone.glb").And.Not.Contain(plain + ".phone.glb"));
        }
    }

    [Test]
    public async Task AFailedCourt_LeavesNoPhoneCopyBehind()
    {
        _runner.Phone = true;
        _runner.Fail = true;
        var id = await Post();
        await WhenIn(id, "failed");

        Assert.That(Directory.GetFiles(Path.Combine(_cache, "courts"), "*.phone.glb"), Is.Empty);
    }

    [Test]
    public async Task ACourtsPhoneCopy_GoesWithItsCourt_InTheSweep()
    {
        _runner.Phone = true;
        var kept = await Post();
        var old = await Post(Body(radius: 20));
        await WhenIn(kept, "done");
        await WhenIn(old, "done");
        // A court asked for again is touched, its copy is not: the copy is as old as its court
        Age(kept, ".phone.glb");
        foreach (var file in Directory.GetFiles(Path.Combine(_cache, "courts"), old + ".*")) File.SetLastWriteTimeUtc(file, DateTime.UtcNow.AddDays(-40));

        _factory.Services.GetRequiredService<RenderService>().Sweep(DateTimeOffset.UtcNow);

        Assert.That(CourtFiles(), Is.EquivalentTo(new[] { kept + ".glb", kept + ".json", kept + ".phone.glb" }));
    }

    private void Age(string id, string extension) => File.SetLastWriteTimeUtc(Path.Combine(_cache, "courts", id + extension), DateTime.UtcNow.AddDays(-40));

    [Test]
    public async Task ACourtAskedForAgain_IsInUse_AndKeptByTheSweep()
    {
        var id = await Post();
        await WhenIn(id, "done");
        Age(id, ".glb");
        Age(id, ".json");

        await Post();
        _factory.Services.GetRequiredService<RenderService>().Sweep(DateTimeOffset.UtcNow);

        Assert.That(CourtFiles(), Is.EquivalentTo(new[] { id + ".glb", id + ".json" }));
    }

    [Test]
    public async Task ACourtWhoseFileIsFetched_IsInUse_AndKeptByTheSweep()
    {
        var id = await Post();
        await WhenIn(id, "done");
        Age(id, ".glb");
        Age(id, ".json");

        var fetched = await _client.GetAsync($"/courts/{id}/file");
        _factory.Services.GetRequiredService<RenderService>().Sweep(DateTimeOffset.UtcNow);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(fetched.StatusCode, Is.EqualTo(HttpStatusCode.OK));
            Assert.That(CourtFiles(), Is.EquivalentTo(new[] { id + ".glb", id + ".json" }), "a viewer that only ever fetches the file keeps it");
        }
    }

    [Test]
    public async Task FetchingACourtsFile_MarksItAtMostOnceADay()
    {
        var id = await Post();
        await WhenIn(id, "done");
        var glb = Path.Combine(_cache, "courts", id + ".glb");
        var hoursAgo = DateTime.UtcNow.AddHours(-5);
        File.SetLastWriteTimeUtc(glb, hoursAgo);

        await _client.GetAsync($"/courts/{id}/file");

        Assert.That(File.GetLastWriteTimeUtc(glb), Is.EqualTo(hoursAgo).Within(TimeSpan.FromSeconds(1)), "marked within the day: serving it writes nothing");
    }

    [Test]
    public async Task ARadiusThatLeavesNoneOfTheMapOut_IsTheWholeMapsCourt_OneIdOneExportAndOneFile()
    {
        // What the script says of a radius that took every object: how far out the furthest is placed
        _runner.Counts = _runner.Counts with { Extent = 310 };
        var asked = await Post(Body(radius: 1000));
        var done = await WhenIn(asked, "done");
        var whole = done.GetProperty("id").GetString()!;

        var withoutARadius = await _client.PostAsJsonAsync("/courts", Whole());
        var answer = await withoutARadius.Content.ReadFromJsonAsync<JsonElement>();
        var byTheRadiusAgain = await Post(Body(radius: 1000));
        var byALargerPart = await Post(Body(radius: 400));
        await Task.Delay(100);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(whole, Is.Not.EqualTo(asked), "the court is known by the whole map's id once it is done");
            Assert.That((answer.GetProperty("id").GetString(), answer.GetProperty("state").GetString()), Is.EqualTo((whole, "done")), "the site that leaves the radius out gets the same court");
            Assert.That(CountsOf(answer).Item2, Is.EqualTo(111));
            Assert.That(byTheRadiusAgain, Is.EqualTo(whole));
            Assert.That(byALargerPart, Is.EqualTo(whole), "any radius that reaches as far as the map does");
            Assert.That(_runner.Calls, Is.EqualTo(1), "one export");
            Assert.That(CourtFiles().Where(f => f.EndsWith(".glb", StringComparison.Ordinal)), Is.EqualTo(new[] { whole + ".glb" }), "one file");
            Assert.That(await (await _client.GetAsync($"/courts/{asked}/file")).Content.ReadAsStringAsync(), Is.EqualTo(await (await _client.GetAsync($"/courts/{whole}/file")).Content.ReadAsStringAsync()),
                "the id the radius was first answered with still serves it");
            Assert.That(await Post(Body(radius: 300)), Is.Not.EqualTo(whole), "a radius the map reaches beyond is a part of it: another court");
        }
    }

    [Test]
    public async Task TheWholeMapAskedForFirst_AnswersForEveryRadiusThatReachesAsFar_AfterARestartToo()
    {
        _runner.Counts = _runner.Counts with { Extent = 310 };
        var whole = await Post(Whole());
        await WhenIn(whole, "done");
        Start();

        var byRadius = await Post(Body(radius: 1000));
        var asked = await _client.GetFromJsonAsync<JsonElement>($"/courts/{byRadius}");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(byRadius, Is.EqualTo(whole));
            Assert.That(asked.GetProperty("state").GetString(), Is.EqualTo("done"));
            Assert.That(_runner.Calls, Is.EqualTo(1));
            Assert.That(_runner.Courts.Single().Job.Radius, Is.Null);
            Assert.That(await Post(Body(radius: 1000, draco: true)), Is.Not.EqualTo(whole), "compressed is another file");
        }
    }

    [Test]
    public async Task ARadiusThatLeftSomeOfTheMapOut_IsItsOwnCourt()
    {
        var part = await Post(Body(radius: 1000));
        await WhenIn(part, "done");

        var whole = await Post(Whole());
        await WhenIn(whole, "done");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(whole, Is.Not.EqualTo(part), "the script did not say the radius took every object");
            Assert.That(_runner.Calls, Is.EqualTo(2));
            Assert.That((await _client.GetFromJsonAsync<JsonElement>($"/courts/{part}")).GetProperty("id").GetString(), Is.EqualTo(part));
        }
    }

    [Test]
    public async Task ACourtNamedByARadius_IsKeptByTheSweepWhileItIsFetched_AndForgottenWithItsFile()
    {
        _runner.Counts = _runner.Counts with { Extent = 310 };
        var asked = await Post(Body(radius: 1000));
        var whole = (await WhenIn(asked, "done")).GetProperty("id").GetString()!;
        foreach (var file in new[] { whole + ".glb", whole + ".json", asked + ".whole" }) File.SetLastWriteTimeUtc(Path.Combine(_cache, "courts", file), DateTime.UtcNow.AddDays(-40));
        var service = _factory.Services.GetRequiredService<RenderService>();

        await _client.GetAsync($"/courts/{asked}/file");
        service.Sweep(DateTimeOffset.UtcNow);
        var kept = CourtFiles();
        File.Delete(Path.Combine(_cache, "courts", whole + ".glb"));
        service.Sweep(DateTimeOffset.UtcNow.AddDays(2));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(kept, Is.EquivalentTo(new[] { whole + ".glb", whole + ".json", asked + ".whole" }));
            Assert.That((await _client.GetAsync($"/courts/{asked}")).StatusCode, Is.EqualTo(HttpStatusCode.NotFound), "without the whole map's file the name answers for nothing");
            Assert.That((await _client.GetAsync($"/courts/{asked}/file")).StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
        }
    }

    [Test]
    public async Task ADamagedNameFile_NamesNoCourt()
    {
        var id = await Post();
        await WhenIn(id, "done");
        var other = new string('a', 32);
        await File.WriteAllTextAsync(Path.Combine(_cache, "courts", other + ".whole"), "../" + id);

        Assert.That((await _client.GetAsync($"/courts/{other}")).StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
    }

    [Test]
    public async Task A503SentBeforeTheMapIsRead_ReachesACallerThatSendsAFullSizeMap_OnARealServer()
    {
        // Kestrel itself, not the test server: the answer is written while the request's body is still unread
        File.Delete(Path.Combine(_data, "forge_objects.json"));
        using var factory = Factory();
        factory.UseKestrel(0);
        factory.StartServer();
        using var client = factory.CreateClient();
        var body = Encoding.ASCII.GetBytes($$"""{"map":"{{Convert.ToBase64String(new byte[CourtRequest.MaxMapBytes])}}"}""");

        for (var i = 0; i < 5; i++)
        {
            using var content = new ByteArrayContent(body);
            content.Headers.ContentType = new("application/json");
            using var response = await client.PostAsync("/courts", content);

            var said = await response.Content.ReadAsStringAsync();

            Assert.That((response.StatusCode, said.Contains("forge_objects.json", StringComparison.Ordinal)), Is.EqualTo((HttpStatusCode.ServiceUnavailable, true)), $"request {i}: {said}");
        }
    }

    [Test]
    public async Task ACourtsCounts_AreNeverSweptBeforeItsGlb()
    {
        var id = await Post();
        await WhenIn(id, "done");
        Age(id, ".json");

        _factory.Services.GetRequiredService<RenderService>().Sweep(DateTimeOffset.UtcNow);

        Assert.That(CountsOf(await _client.GetFromJsonAsync<JsonElement>($"/courts/{id}")).Item2, Is.EqualTo(111), "the counts are as old as the GLB they are of");
    }

    [Test]
    public async Task TheSweep_NeverDropsAGenerationMarker()
    {
        var id = await Post();
        await WhenIn(id, "done");
        var markers = new[] { Path.Combine(_cache, CacheGeneration.MarkerName), Path.Combine(_cache, "courts", CacheGeneration.MarkerName) };
        foreach (var marker in markers) File.SetLastWriteTimeUtc(marker, DateTime.UtcNow.AddDays(-40));

        _factory.Services.GetRequiredService<RenderService>().Sweep(DateTimeOffset.UtcNow);
        Start();
        await Post();

        using (Assert.EnterMultipleScope())
        {
            Assert.That(markers.Select(File.Exists), Is.All.True, "without its marker a folder's files are taken for another generation's at the next start");
            Assert.That(_runner.Calls, Is.EqualTo(1), "the court made before the restart is still served");
        }
    }

    private string Scripts()
    {
        var scripts = Directory.CreateDirectory(Path.Combine(_dir, "scripts")).FullName;
        foreach (var name in new[] { "spartan.py", "court.py", "forge.py", "rig.py", "ekur.version" }) File.WriteAllText(Path.Combine(scripts, name), "1");
        _settings["Render:ScriptPath"] = Path.Combine(scripts, "spartan.py");
        File.WriteAllText(Path.Combine(scripts, "court.py"), "import forge\n");
        _settings["Render:CourtScriptPath"] = Path.Combine(scripts, "court.py");
        return scripts;
    }

    [Test]
    public async Task AChangedSpartanScript_KeepsTheCourts()
    {
        var scripts = Scripts();
        Start();
        var id = await Post();
        await WhenIn(id, "done");

        await File.WriteAllTextAsync(Path.Combine(scripts, "spartan.py"), "2");
        Start();
        var after = await Post();
        await Task.Delay(200);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(after, Is.EqualTo(id));
            Assert.That(CourtFiles(), Is.EquivalentTo(new[] { id + ".glb", id + ".json" }), "the Spartans' generation is not the courts'");
            Assert.That(_runner.Calls, Is.EqualTo(1));
        }
    }

    [Test]
    public async Task AChangedCourtScript_DropsTheCourtsMadeBeforeIt_AtTheNextStart()
    {
        var scripts = Scripts();
        Start();
        var id = await Post();
        await WhenIn(id, "done");

        await File.WriteAllTextAsync(Path.Combine(scripts, "forge.py"), "2");
        Start();
        for (var i = 0; i < 200 && CourtFiles().Length > 0; i++) await Task.Delay(20);

        Assert.That(CourtFiles(), Is.Empty, "no id reaches them any more: they go now, not after CacheDays");
    }

    [Test]
    public async Task WhatTheCourtScriptKeepsBetweenExports_GoesWithTheCourts_WhenTheScriptChanges()
    {
        var scripts = Scripts();
        Start();
        await WhenIn(await Post(), "done");
        // forge.measures_file: the models' measures, in the courts' own folder
        var measures = Path.Combine(_cache, "courts", "measures.json");
        await File.WriteAllTextAsync(measures, "{}");

        await File.WriteAllTextAsync(Path.Combine(scripts, "court.py"), "2");
        Start();
        for (var i = 0; i < 200 && File.Exists(measures); i++) await Task.Delay(20);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(File.Exists(measures), Is.False, "measures taken by another script are not read by this one");
            Assert.That((await _client.GetAsync("/courts/measures")).StatusCode, Is.EqualTo(HttpStatusCode.NotFound), "it is no court");
        }
    }

    [Test]
    public async Task ARunnerThatExportsNoCourts_FailsTheCourt()
    {
        _client.Dispose();
        await _factory.DisposeAsync();
        _factory = new WebApplicationFactory<Program>().WithWebHostBuilder(b =>
        {
            b.UseSetting("Render:CacheDirectory", _cache);
            b.UseSetting("Render:WorkDirectory", _work);
            b.UseSetting("Render:DataDirectory", _data);
            b.UseSetting("Render:WarmImports", "false");
            b.ConfigureServices(s => s.Replace(ServiceDescriptor.Singleton<IBlenderRunner>(new SpartansOnly())));
        });
        _client = _factory.CreateClient();

        var failed = await WhenIn(await Post(), "failed");

        Assert.That(failed.GetProperty("error").GetString(), Is.EqualTo(RenderService.CourtFailureMessage));
    }

    private sealed class SpartansOnly : IBlenderRunner
    {
        public Task RunAsync(Loadout loadout, string outputPath, CancellationToken cancellationToken) => File.WriteAllTextAsync(outputPath, "x", cancellationToken);
    }
}

public class CourtRequestTests
{
    private static CourtRequest Court(string map = "a forge map", double radius = 30, bool draco = false) =>
        new() { Map = Encoding.UTF8.GetBytes(map), Radius = radius, Draco = draco };

    [Test]
    public void TheSameMapRadiusAndCompression_AlwaysHaveTheSameId()
    {
        var first = Court().Id("r");
        var again = Court().Id("r");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(again, Is.EqualTo(first));
            Assert.That(Court().Id("r"), Does.Match("^[0-9a-f]{32}$"));
            // Written down: an id that changed by accident would export every court again
            Assert.That(Court().Id(), Is.EqualTo("924393dafb87267511724283551b0559"));
        }
    }

    [Test]
    public void TheMapTheRadiusTheCompressionAndTheRenderer_EachChangeTheId()
    {
        var ids = new[] { Court().Id("r"), Court(map: "another").Id("r"), Court(radius: 30.5).Id("r"), Court(draco: true).Id("r"), Court().Id("s") };

        Assert.That(ids.Distinct().Count(), Is.EqualTo(ids.Length));
    }

    [Test]
    public void ARadiusIsWrittenTheSameInEveryCulture()
    {
        var before = System.Globalization.CultureInfo.CurrentCulture;
        try
        {
            var invariant = Court(radius: 20.5).Id();
            System.Globalization.CultureInfo.CurrentCulture = new System.Globalization.CultureInfo("de-DE");

            using (Assert.EnterMultipleScope())
            {
                Assert.That(Court(radius: 20.5).Id(), Is.EqualTo(invariant));
                Assert.That(Court(radius: 2000).Validate(), Is.EqualTo("radius must be between 1 and 1000 (engine units), or left out for the whole map"));
                Assert.That(Court(radius: 2000).Validate(1500.5), Does.StartWith("radius must be between 1 and 1500.5 (engine units)"));
            }
        }
        finally { System.Globalization.CultureInfo.CurrentCulture = before; }
    }

    [Test]
    public void AMapAndARadiusInRange_AreValid_AndNoRadiusIsTheWholeMap()
    {
        var whole = new CourtRequest { Map = Encoding.UTF8.GetBytes("a forge map") };
        using (Assert.EnterMultipleScope())
        {
            Assert.That(Court().Validate(), Is.Null);
            Assert.That((whole.Radius, whole.WholeRadius(), whole.Validate()), Is.EqualTo(((double?)null, (double?)null, (string?)null)));
            Assert.That(whole.Id("r"), Is.EqualTo(new CourtRequest { Map = Encoding.UTF8.GetBytes("a forge map") }.Id("r")), "the whole map has one id");
            Assert.That(new[] { Court(radius: 1).Id("r"), Court(radius: 30).Id("r"), Court(radius: 1000).Id("r") }, Has.None.EqualTo(whole.Id("r")));
            Assert.That(new CourtRequest().Validate(), Does.Contain("map is required"));
            Assert.That(Court(radius: double.NaN).Validate(), Does.Contain("radius"));
        }
    }

    [TestCase(30, 30)]
    [TestCase(30.001, 30)]
    [TestCase(29.5, 30)]
    [TestCase(30.5, 31)]
    [TestCase(1.4, 1)]
    public void ACourtIsExportedAndNamedByItsRadiusInWholeUnits(double radius, double whole)
    {
        using (Assert.EnterMultipleScope())
        {
            Assert.That(Court(radius: radius).WholeRadius(), Is.EqualTo(whole));
            Assert.That(Court(radius: radius).Id("r"), Is.EqualTo(Court(radius: whole).Id("r")));
        }
    }

    private sealed class Limit : Microsoft.AspNetCore.Http.Features.IHttpMaxRequestBodySizeFeature
    {
        public bool IsReadOnly => false;
        public long? MaxRequestBodySize { get; set; } = 1000;
    }

    // What the server's body reader does once a body without a declared length (chunked) passes the limit
    private sealed class TooLongAfter(byte[] start) : MemoryStream(start)
    {
        public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellationToken = default)
        {
            var read = await base.ReadAsync(buffer, cancellationToken);
            return read > 0 ? read : throw new Microsoft.AspNetCore.Http.BadHttpRequestException("Request body too large.", 413);
        }
    }

    [Test]
    public async Task ABodyOfNoDeclaredLength_IsReadUnderTheMapsLimit_AndIs413OnceItPassesIt()
    {
        var limit = new Limit();
        var context = new Microsoft.AspNetCore.Http.DefaultHttpContext();
        context.Features.Set<Microsoft.AspNetCore.Http.Features.IHttpMaxRequestBodySizeFeature>(limit);
        context.Request.Body = new TooLongAfter(Encoding.UTF8.GetBytes("""{"map":"YWJj"""));

        var (request, status, problem) = await CourtEndpoint.ReadAsync(context, new JsonSerializerOptions(JsonSerializerDefaults.Web));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(limit.MaxRequestBodySize, Is.EqualTo(CourtEndpoint.MaxBodyBytes), "the server's own limit is the default 30 MB, under a map's");
            Assert.That(context.Request.ContentLength, Is.Null);
            Assert.That((request, status, problem), Is.EqualTo(((CourtRequest?)null, 413, CourtEndpoint.TooLarge)));
        }
    }

    [TestCase("ISR_COURT objects 215 placed 111 skipped 17 models 35 instances 156", 215, 111, 17, 35)]
    [TestCase("ISR_COURT objects 1 placed 1 skipped 0 models 1", 1, 1, 0, 1)]
    public void TheScriptsSummaryLine_IsParsed(string line, int objects, int placed, int skipped, int models)
    {
        Assert.That(CourtCounts.Parse(line), Is.EqualTo(new CourtCounts(objects, placed, skipped, models)));
    }

    [TestCase(null)]
    [TestCase("")]
    [TestCase("ISR_COURT placed 1")]
    [TestCase("ISR_COURT objects a placed 1 skipped 0 models 1")]
    [TestCase("ISR_COURT objects -1 placed 1 skipped 0 models 1")]
    [TestCase("ISR_COURT objects 1 placed 1 skipped 0 models 1 and more")]
    [TestCase("x ISR_COURT objects 1 placed 1 skipped 0 models 1")]
    public void ALineThatIsNotTheSummary_IsIgnored(string? line)
    {
        Assert.That(CourtCounts.Parse(line), Is.Null);
    }
}

// Its stand-in for Blender is a shell script
[System.Runtime.Versioning.UnsupportedOSPlatform("windows")]
public class CourtRunnerTests
{
    private string _dir = "";

    [SetUp]
    public void SetUp() => _dir = Directory.CreateDirectory(Path.Combine(Path.GetTempPath(), "isr-court-run-" + Guid.NewGuid().ToString("N"))).FullName;

    [TearDown]
    public void TearDown() => Directory.Delete(_dir, true);

    // A stand-in for Blender: a shell script given Blender's arguments ($5 the script, $7 the job file, $8 the output)
    private BlenderRunner RunnerFor(string script, int timeoutSeconds = 30)
    {
        var path = Path.Combine(_dir, "blender");
        File.WriteAllText(path, "#!/bin/sh\n" + script + "\n");
        File.SetUnixFileMode(path, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);
        var options = Microsoft.Extensions.Options.Options.Create(new RenderOptions
        {
            BlenderPath = path,
            ScriptPath = "/scripts/spartan.py",
            CourtScriptPath = "/scripts/court.py",
            CacheDirectory = Path.Combine(_dir, "cache"),
            DataDirectory = Directory.CreateDirectory(Path.Combine(_dir, "data")).FullName,
            WorkDirectory = Path.Combine(_dir, "work"),
            TimeoutSeconds = 30,
            CourtTimeoutSeconds = timeoutSeconds,
        });
        return new BlenderRunner(options, new GameData(options));
    }

    private CourtJob Job => new(Path.Combine(_dir, "map.mvar"), 20.5, true, 3000, 300, 128_000_000);

    [Test]
    public async Task TheWholeMap_IsAJobWithoutARadius()
    {
        var seen = Path.Combine(_dir, "seen.txt");
        var runner = RunnerFor($"cat \"$7\" > '{seen}'; echo glb > \"$8\"; echo ISR_COURT objects 9 placed 5 skipped 2 models 3 instances 7");

        await runner.RunCourtAsync(Job with { Radius = null }, Path.Combine(_dir, "out.glb"), CancellationToken.None);

        Assert.That(JsonElement.Parse(await File.ReadAllTextAsync(seen)).GetProperty("Radius").ValueKind, Is.EqualTo(JsonValueKind.Null));
    }

    [Test]
    public async Task BlenderRunsTheCourtScript_WithTheJobFileAndTheOutput_AndTheDataFolder()
    {
        var output = Path.Combine(_dir, "out.glb");
        var seen = Path.Combine(_dir, "seen.txt");
        var runner = RunnerFor($"echo \"$1 $2 $3 $4 $5 $6 $ISR_DATA\" > '{seen}'; cat \"$7\" >> '{seen}'; echo >> '{seen}'; echo \"$ISR_COURT_CACHE\" >> '{seen}'; echo glb > \"$8\"; echo ISR_COURT objects 9 placed 5 skipped 2 models 3 instances 7");

        var counts = await runner.RunCourtAsync(Job, output, CancellationToken.None);

        var lines = await File.ReadAllLinesAsync(seen);
        var job = JsonElement.Parse(lines[1]);
        using (Assert.EnterMultipleScope())
        {
            Assert.That(counts, Is.EqualTo(new CourtCounts(9, 5, 2, 3)));
            Assert.That(lines[0], Is.EqualTo($"-b --factory-startup --python-use-system-env --python /scripts/court.py -- {Path.Combine(_dir, "data")}"));
            Assert.That(lines[2], Is.EqualTo(Path.Combine(_dir, "cache", "courts")), "what the script keeps between exports is in the courts' own folder, which goes when the court scripts change");
            Assert.That(job.GetProperty("Map").GetString(), Is.EqualTo(Path.Combine(_dir, "map.mvar")));
            Assert.That((job.GetProperty("Radius").GetDouble(), job.GetProperty("Draco").GetBoolean()), Is.EqualTo((20.5, true)));
            Assert.That((job.GetProperty("MaxObjects").GetInt32(), job.GetProperty("MaxPictures").GetInt32(), job.GetProperty("MaxPixels").GetInt64()), Is.EqualTo((3000, 300, 128_000_000L)));
            Assert.That(File.Exists(output), Is.True);
            Assert.That(Directory.GetDirectories(Path.Combine(_dir, "work")), Is.Empty);
        }
    }

    [Test]
    public async Task ARefusal_IsThrownWithTheScriptsReason_NotBlendersOutput()
    {
        var runner = RunnerFor("echo Traceback and paths; echo ISR_COURT_REFUSED The map file could not be read as a Forge map.; exit 1");

        var e = await Assert.ThrowsAsync<CourtRefusedException>(() => runner.RunCourtAsync(Job, Path.Combine(_dir, "out.glb"), CancellationToken.None));

        Assert.That(e!.Message, Is.EqualTo("The map file could not be read as a Forge map."));
    }

    [Test]
    public async Task ABlenderThatDiesWithoutARefusal_ThrowsWithItsOutput()
    {
        var runner = RunnerFor("echo out of memory; exit 137");

        var e = await Assert.ThrowsAsync<InvalidOperationException>(() => runner.RunCourtAsync(Job, Path.Combine(_dir, "out.glb"), CancellationToken.None));

        Assert.That(e!.Message, Does.Contain("exited with 137").And.Contain("out of memory"));
    }

    [Test]
    public async Task ACourtWrittenWithoutItsSummary_IsAFailure()
    {
        var runner = RunnerFor("echo glb > \"$8\"");

        await Assert.ThrowsAsync<InvalidOperationException>(() => runner.RunCourtAsync(Job, Path.Combine(_dir, "out.glb"), CancellationToken.None));
    }

    [Test]
    public async Task AFailureTheScriptGivesAReasonFor_IsThrownWithThatReason_AndIsNoRefusal()
    {
        var runner = RunnerFor("echo Traceback and paths; echo ISR_COURT_FAILED None of the models of the map\\'s objects are in the data folder.; exit 1");

        var e = await Assert.ThrowsAsync<CourtFailedException>(() => runner.RunCourtAsync(Job, Path.Combine(_dir, "out.glb"), CancellationToken.None));

        Assert.That(e!.Message, Is.EqualTo("None of the models of the map's objects are in the data folder."));
    }

    [Test]
    public async Task ARadiusThatTookEveryObject_IsAnsweredWithHowFarTheMapReaches()
    {
        var whole = await RunnerFor("echo glb > \"$8\"; echo ISR_COURT_WHOLE 310; echo ISR_COURT objects 9 placed 5 skipped 2 models 3 instances 7")
            .RunCourtAsync(Job, Path.Combine(_dir, "out.glb"), CancellationToken.None);
        var part = await RunnerFor("echo glb > \"$8\"; echo ISR_COURT objects 9 placed 5 skipped 2 models 3 instances 7")
            .RunCourtAsync(Job, Path.Combine(_dir, "part.glb"), CancellationToken.None);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(whole, Is.EqualTo(new CourtCounts(9, 5, 2, 3) { Extent = 310 }));
            Assert.That(part.Extent, Is.Null);
            Assert.That(CourtCounts.ParseExtent("ISR_COURT_WHOLE"), Is.Null);
            Assert.That(CourtCounts.ParseExtent("ISR_COURT_WHOLE -3"), Is.Null);
            Assert.That(CourtCounts.ParseExtent(null), Is.Null);
        }
    }

    [Test]
    public async Task ACourtThatRunsLongerThanACourtMay_IsKilled_AndFails_SoItIsTriedAgainWhenAskedAgain()
    {
        var runner = RunnerFor("exec sleep 30", timeoutSeconds: 1);
        var started = System.Diagnostics.Stopwatch.GetTimestamp();

        var e = await Assert.ThrowsAsync<CourtFailedException>(() => runner.RunCourtAsync(Job, Path.Combine(_dir, "out.glb"), CancellationToken.None));
        var whole = await Assert.ThrowsAsync<CourtFailedException>(() => runner.RunCourtAsync(Job with { Radius = null }, Path.Combine(_dir, "out.glb"), CancellationToken.None));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(whole!.Message, Is.EqualTo("The court took longer than 1 seconds to export: ask again, or for a part of the map (a radius)."), "a whole map is not told of a radius it did not send");
            Assert.That(e!.Message, Is.EqualTo("The court took longer than 1 seconds to export: ask again, or for a smaller radius."));
            Assert.That(System.Diagnostics.Stopwatch.GetElapsedTime(started), Is.LessThan(TimeSpan.FromSeconds(25)), "the court's own time, well under a render's");
        }
    }

    [Test]
    public async Task ACourtThatIsCancelled_IsNotRefused()
    {
        var runner = RunnerFor("exec sleep 30");
        using var stop = new CancellationTokenSource(TimeSpan.FromMilliseconds(300));
        var cancelled = false;

        try { await runner.RunCourtAsync(Job, Path.Combine(_dir, "out.glb"), stop.Token); }
        catch (OperationCanceledException) { cancelled = true; }

        Assert.That(cancelled, Is.True, "a shutdown is no reason the map can never give a court");
    }

    [Test]
    public async Task TheCourtsPhases_AreRecordedAsCourt()
    {
        var seen = new List<(string Phase, string Output, double Seconds)>();
        using var listener = new MeterListener();
        listener.InstrumentPublished = (i, l) => { if (i.Meter.Name == RenderTelemetry.Name && i.Name == "spartan_render.phase_duration") l.EnableMeasurementEvents(i); };
        listener.SetMeasurementEventCallback<double>((_, value, tags, _) =>
        {
            var t = tags.ToArray();
            lock (seen) seen.Add((t.Single(x => x.Key == "phase").Value!.ToString()!, t.Single(x => x.Key == "output").Value!.ToString()!, value));
        });
        listener.Start();
        var runner = RunnerFor("echo ISR_PHASE map 0.9; echo ISR_PHASE import 14.3; echo glb > \"$8\"; echo ISR_COURT objects 1 placed 1 skipped 0 models 1 instances 1");

        await runner.RunCourtAsync(Job, Path.Combine(_dir, "out.glb"), CancellationToken.None);

        lock (seen) Assert.That(seen.Where(s => s.Output == "court"), Is.EquivalentTo(new[] { ("map", "court", 0.9), ("import", "court", 14.3) }));
    }
}

public class WorkQueueTests
{
    private static QueuedJob Job(string id) => new(id, new Loadout(), default, null);

    private static QueuedCourt Court(string id) => new(id, new CourtJob(id, null, false), default, null);

    [Test]
    public void TheFirstOfTheHighestClassIsTaken_AndWithinAClassTheOneThatCameFirst()
    {
        var queue = new WorkQueue();
        queue.TryAdd(Job("b1"), WorkClass.Background);
        queue.TryAdd(Court("c1"), WorkClass.Court);
        queue.TryAdd(Job("a1"), WorkClass.Asked);
        queue.TryAdd(Job("b2"), WorkClass.Background);
        queue.TryAdd(new QueuedAnimations("n1", new AnimationsJob("hammer", false), null, default, null), WorkClass.Animations);
        queue.TryAdd(Job("a2"), WorkClass.Asked);

        var taken = Enumerable.Range(0, 7).Select(_ => queue.Take()?.Id).ToList();

        Assert.That(taken, Is.EqualTo(new[] { "n1", "a1", "a2", "c1", "b1", "b2", null }));
    }

    private static readonly string[] AskedThenRaisedThenBackground = ["a1", "b2", "b1"];
    private static readonly string[] BothCourts = ["c1", "c2"];

    [Test]
    public void ABackgroundJobIsRaisedOnce_BehindTheAskedOnesAlreadyWaiting()
    {
        var queue = new WorkQueue();
        queue.TryAdd(Job("b1"), WorkClass.Background);
        queue.TryAdd(Job("b2"), WorkClass.Background);
        queue.TryAdd(Job("a1"), WorkClass.Asked);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(queue.Raise("b2"), Is.True);
            Assert.That(queue.Raise("b2"), Is.False, "it is asked for already");
            Assert.That(queue.Raise("a1"), Is.False);
            Assert.That(queue.Raise("gone"), Is.False);
            Assert.That(queue.Count, Is.EqualTo(3));
            Assert.That(Enumerable.Range(0, 3).Select(_ => queue.Take()?.Id), Is.EqualTo(AskedThenRaisedThenBackground));
        }
    }

    [Test]
    public async Task OnlySoManyRendersWait_TheCourtsHaveALimitOfTheirOwn_AndAWaitEndsForEachJobAdded()
    {
        var queue = new WorkQueue();

        using (Assert.EnterMultipleScope())
        {
            Assert.That(queue.TryAdd(Job("b1"), WorkClass.Background, most: 2), Is.True);
            Assert.That(queue.TryAdd(Court("c1"), WorkClass.Court), Is.True);
            Assert.That(queue.TryAdd(Job("a1"), WorkClass.Asked, most: 2), Is.True);
            Assert.That(queue.TryAdd(Job("a2"), WorkClass.Asked, most: 2), Is.False, "two renders wait already; the court is not one of them");
            Assert.That(queue.TryAdd(Court("c2"), WorkClass.Court, most: 2), Is.True);
            Assert.That(queue.TakeCourts().Select(c => c.Id), Is.EqualTo(BothCourts));
            Assert.That(queue.Count, Is.EqualTo(2));
        }
        using var soon = new CancellationTokenSource(TimeSpan.FromSeconds(5));
        for (var i = 0; i < 4; i++) await queue.WaitAsync(soon.Token);
        Assert.That(new[] { queue.Take()?.Id, queue.Take()?.Id, queue.Take()?.Id }, Is.EqualTo(new[] { "a1", "b1", null }), "a court taken away leaves a wait that finds nothing");
    }

    [Test]
    public void HowARenderIsAskedFor_IsNoPartOfItsId_AndASetCarriesItToItsSixRenders()
    {
        var loadout = new Loadout { Core = "Mark VII" };
        var set = new SpartanSetRequest { Core = "Mark VII", Stance = 1 };

        using (Assert.EnterMultipleScope())
        {
            Assert.That((loadout with { Priority = "asked" }).Id("r"), Is.EqualTo(loadout.Id("r")));
            Assert.That((loadout with { Priority = "background" }).Id("r"), Is.EqualTo(loadout.Id("r")));
            Assert.That((set with { Priority = "asked" }).Id("r"), Is.EqualTo(set.Id("r")));
            Assert.That((set with { Priority = "asked" }).Items().Select(i => i.Loadout.Asked()), Is.All.True);
            Assert.That(set.Items().Select(i => i.Loadout.Asked()), Is.All.False);
            Assert.That((loadout with { Priority = "background" }).Asked(), Is.False);
            Assert.That((loadout with { Priority = "now" }).Validate(["Mark VII"]), Is.EqualTo("priority must be asked or background"));
            Assert.That((set with { Priority = "now" }).Validate(["Mark VII"]), Is.EqualTo("priority must be asked or background"));
            Assert.That((loadout with { Priority = "" }).Validate(["Mark VII"]), Is.Null);
        }
    }
}
