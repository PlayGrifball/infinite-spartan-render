using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;

namespace InfiniteSpartanRender.Tests;

public class ApiTests
{
    private sealed class FakeRunner : IBlenderRunner
    {
        public int Calls;
        public bool Fail;
        public bool FailWarm;
        // A light model's run writes its phone copy beside it, as spartan.py does (post.phone_path)
        public bool Phone = true;
        public readonly System.Collections.Concurrent.ConcurrentBag<string> Warmed = new();

        public Task? Gate;
        public string? LastPath;
        public readonly System.Collections.Concurrent.ConcurrentBag<Loadout> Loadouts = new();

        public async Task RunAsync(Loadout loadout, string outputPath, CancellationToken cancellationToken)
        {
            Interlocked.Increment(ref Calls);
            Loadouts.Add(loadout);
            if (loadout.Output == "warm")
            {
                if (FailWarm) throw new InvalidOperationException("warm broke");
                Warmed.Add(loadout.Core);
                await File.WriteAllTextAsync(outputPath, "warm", cancellationToken);
                return;
            }
            if (loadout.Output == "catalog")
            {
                await File.WriteAllTextAsync(outputPath, """{"name":"x","regions":[{"kind":"REGION","key":"helmet","region":-5,"pieces":[{"permutation":7,"name":"Mk 7"},{"permutation":-9,"name":null}]}]}""", cancellationToken);
                return;
            }
            LastPath = outputPath;
            if (Gate is not null) await Gate.WaitAsync(cancellationToken);
            await Task.Delay(20, cancellationToken);
            if (Phone && loadout.Size == Loadout.Lite) await File.WriteAllTextAsync(RenderService.PhonePath(outputPath), "glbphone", cancellationToken);
            if (Fail) throw new InvalidOperationException("blender broke");
            await File.WriteAllTextAsync(outputPath, loadout.Output + loadout.Size, cancellationToken);
        }
    }

    private string _cache = "";
    private readonly Dictionary<string, string> _settings = new();
    private bool _failWarm;
    private FakeRunner _runner = new();
    private WebApplicationFactory<Program> _factory = null!;
    private HttpClient _client = null!;

    [SetUp]
    public void SetUp()
    {
        _settings.Clear();
        _failWarm = false;
        Start();
    }

    private void Start()
    {
        _client?.Dispose();
        _factory?.Dispose();
        _cache = Path.Combine(Path.GetTempPath(), "isr-" + Guid.NewGuid().ToString("N"));
        _runner = new FakeRunner { FailWarm = _failWarm };
        _factory = new WebApplicationFactory<Program>().WithWebHostBuilder(b =>
        {
            b.UseSetting("Render:CacheDirectory", _cache);
            b.UseSetting("Render:WarmImports", "false");
            foreach (var (k, v) in _settings) b.UseSetting(k, v);
            b.ConfigureServices(s => s.Replace(ServiceDescriptor.Singleton<IBlenderRunner>(_runner)));
        });
        _client = _factory.CreateClient();
    }

    [TearDown]
    public void TearDown()
    {
        _client.Dispose();
        _factory.Dispose();
        if (Directory.Exists(_cache)) Directory.Delete(_cache, true);
    }

    private static object Body(string output = "png", string size = "small", string core = "Mark VII", string coating = "1120495519") =>
        new { core, armor = new Dictionary<string, string> { ["helmet"] = "Mk 7" }, coating, output, size };

    private async Task<string> StateOf(string id, string wanted)
    {
        for (var i = 0; i < 100; i++)
        {
            var doc = await _client.GetFromJsonAsync<JsonElement>($"/spartans/{id}");
            var state = doc.GetProperty("state").GetString()!;
            if (state == wanted) return state;
            await Task.Delay(20);
        }
        return "timeout";
    }

    [Test]
    public async Task APostedLoadout_IsAccepted_RendersAndServesTheFile()
    {
        var response = await _client.PostAsJsonAsync("/spartans", Body());
        Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.Accepted));
        var id = (await response.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;

        Assert.That(await StateOf(id, "done"), Is.EqualTo("done"));
        var file = await _client.GetAsync($"/spartans/{id}/file");
        Assert.That(file.StatusCode, Is.EqualTo(HttpStatusCode.OK));
        Assert.That(file.Content.Headers.ContentType!.MediaType, Is.EqualTo("image/png"));
        Assert.That(await file.Content.ReadAsStringAsync(), Is.EqualTo("pngsmall"));
    }

    [Test]
    public async Task AGlbRequest_IsServedAsGltfBinary()
    {
        var id = (await (await _client.PostAsJsonAsync("/spartans", Body("glb", "full"))).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;
        await StateOf(id, "done");

        var file = await _client.GetAsync($"/spartans/{id}/file");

        Assert.That(file.Content.Headers.ContentType!.MediaType, Is.EqualTo("model/gltf-binary"));
        Assert.That(await file.Content.ReadAsStringAsync(), Is.EqualTo("glbfull"));
    }

    [Test]
    public async Task TheSameLoadoutTwice_RendersOnce()
    {
        var first = await (await _client.PostAsJsonAsync("/spartans", Body())).Content.ReadFromJsonAsync<JsonElement>();
        var id = first.GetProperty("id").GetString()!;
        await StateOf(id, "done");

        var second = await (await _client.PostAsJsonAsync("/spartans", Body())).Content.ReadFromJsonAsync<JsonElement>();

        Assert.That(second.GetProperty("id").GetString(), Is.EqualTo(id));
        Assert.That(second.GetProperty("state").GetString(), Is.EqualTo("done"));
        Assert.That(_runner.Calls, Is.EqualTo(1));
    }

    [Test]
    public async Task SmallAndFull_AreDifferentJobs()
    {
        var small = await (await _client.PostAsJsonAsync("/spartans", Body(size: "small"))).Content.ReadFromJsonAsync<JsonElement>();
        var full = await (await _client.PostAsJsonAsync("/spartans", Body(size: "full"))).Content.ReadFromJsonAsync<JsonElement>();

        Assert.That(small.GetProperty("id").GetString(), Is.Not.EqualTo(full.GetProperty("id").GetString()));
    }

    [Test]
    public async Task AFailedRender_ReportsTheError_AndCanBeRetried()
    {
        _runner.Fail = true;
        var id = (await (await _client.PostAsJsonAsync("/spartans", Body())).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;
        Assert.That(await StateOf(id, "failed"), Is.EqualTo("failed"));
        var status = await _client.GetFromJsonAsync<JsonElement>($"/spartans/{id}");
        Assert.That(status.GetProperty("error").GetString(), Is.EqualTo(RenderService.FailureMessage));
        Assert.That((await _client.GetAsync($"/spartans/{id}/file")).StatusCode, Is.EqualTo(HttpStatusCode.NotFound));

        _runner.Fail = false;
        await _client.PostAsJsonAsync("/spartans", Body());
        Assert.That(await StateOf(id, "done"), Is.EqualTo("done"));
    }

    [TestCase("""{"core":"","output":"png","size":"small"}""")]
    [TestCase("""{"core":"Mark VII","output":"obj","size":"small"}""")]
    [TestCase("""{"core":"Mark VII","output":"png","size":"huge"}""")]
    [TestCase("""{"core":"Mark VII","output":"png","size":"lite"}""", Description = "the light model is a model")]
    [TestCase("""{"core":"Mark VII","coating":"1; rm -rf /","output":"png","size":"small"}""")]
    [TestCase("""{"core":"Mark VII","coating":"12345678901234","output":"png","size":"small"}""")]
    [TestCase("""{"core":"Mark VII","framing":"legs"}""")]
    [TestCase("""{"core":"Mark VII","stance":"1; rm -rf /"}""")]
    public async Task AnInvalidLoadout_Gets400_WithoutRendering(string json)
    {
        var response = await _client.PostAsync("/spartans", new StringContent(json, System.Text.Encoding.UTF8, "application/json"));

        Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.BadRequest));
        Assert.That(_runner.Calls, Is.EqualTo(0));
    }

    private static object SetBody(int? stance = 39388885, string core = "Mark VII") =>
        new { core, armor = new Dictionary<string, string> { ["helmet"] = "Mk 7" }, coating = "1120495519", stance, size = "small" };

    private async Task<JsonElement> SetWhenDone(string id)
    {
        for (var i = 0; i < 200; i++)
        {
            var doc = await _client.GetFromJsonAsync<JsonElement>($"/spartan-sets/{id}");
            if (doc.GetProperty("state").GetString() is "done" or "failed") return doc;
            await Task.Delay(20);
        }
        throw new TimeoutException("the set never finished");
    }

    private static readonly string[] SetItems = ["glb", "glb-lite", "glb-phone", "fp-arms", "stance-body", "stance-head", "neutral-body", "neutral-head"];

    [Test]
    public async Task ASet_RendersOneGlbItsLightModelAndFourPngs_InTheStanceAndTheNeutralPose()
    {
        var response = await _client.PostAsJsonAsync("/spartan-sets", SetBody());
        Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.Accepted));
        var id = (await response.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;

        var set = await SetWhenDone(id);

        var items = set.GetProperty("items").EnumerateArray().ToDictionary(i => i.GetProperty("name").GetString()!);
        using (Assert.EnterMultipleScope())
        {
            Assert.That(set.GetProperty("state").GetString(), Is.EqualTo("done"));
            Assert.That(items.Keys, Is.EquivalentTo(SetItems));
            Assert.That(items.Values.Select(i => i.GetProperty("url").GetString()).Distinct().Count(), Is.EqualTo(8));
            Assert.That(items["glb-phone"].GetProperty("url").GetString(), Is.EqualTo(items["glb-lite"].GetProperty("url").GetString() + "?phone=true"),
                "the phone copy is the light model's job's file, not a render of its own");
        }
        foreach (var item in items.Values)
            Assert.That((await _client.GetAsync(item.GetProperty("url").GetString())).StatusCode, Is.EqualTo(HttpStatusCode.OK));
        using (Assert.EnterMultipleScope())
        {
            Assert.That(items["glb-lite"].GetProperty("output").GetString(), Is.EqualTo("glb"));
            var lite = await _client.GetAsync(items["glb-lite"].GetProperty("url").GetString());
            Assert.That(lite.Content.Headers.ContentType!.MediaType, Is.EqualTo("model/gltf-binary"));
            Assert.That(await lite.Content.ReadAsStringAsync(), Is.EqualTo("glblite"), "the light model is its own file");
            Assert.That(await _client.GetStringAsync(items["glb-phone"].GetProperty("url").GetString()), Is.EqualTo("glbphone"));
            Assert.That(await _client.GetStringAsync(items["glb"].GetProperty("url").GetString()), Is.EqualTo("glbsmall"), "the model is as it was");
        }
        Assert.That(_runner.Calls, Is.EqualTo(7));
    }

    [Test]
    public async Task ALightModelWithoutAPhoneCopy_IsGivenToAPhone_AndOtherFilesIgnoreThePhoneAsk()
    {
        _runner.Phone = false;
        var id = (await (await _client.PostAsJsonAsync("/spartan-sets", SetBody())).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;
        var items = (await SetWhenDone(id)).GetProperty("items").EnumerateArray().ToDictionary(i => i.GetProperty("name").GetString()!, i => i.GetProperty("url").GetString()!);

        using (Assert.EnterMultipleScope())
        {
            // Its step failed (the log says so): a phone still gets a model
            Assert.That(await _client.GetStringAsync(items["glb-phone"]), Is.EqualTo("glblite"));
            Assert.That(await _client.GetStringAsync(items["glb"] + "?phone=true"), Is.EqualTo("glbsmall"));
            Assert.That(await _client.GetStringAsync(items["stance-body"] + "?phone=true"), Is.EqualTo("pngsmall"));
        }
    }

    [Test]
    public async Task ALightModelAskedForWithAStance_IsTheSameJobAsWithout()
    {
        var bare = await (await _client.PostAsJsonAsync("/spartans", new { core = "Mark VII", output = "glb", size = "lite" })).Content.ReadFromJsonAsync<JsonElement>();
        var posed = await (await _client.PostAsJsonAsync("/spartans", new { core = "Mark VII", output = "glb", size = "lite", stance = 5 })).Content.ReadFromJsonAsync<JsonElement>();

        // A light model shows neither (Loadout.AsLite): one file, the one a model's run writes too
        Assert.That(posed.GetProperty("id").GetString(), Is.EqualTo(bare.GetProperty("id").GetString()));
    }

    [Test]
    public async Task AFailedLightModelRun_LeavesNoPhoneCopyBehind()
    {
        _runner.Fail = true;
        var id = (await (await _client.PostAsJsonAsync("/spartans", new { core = "Mark VII", output = "glb", size = "lite" })).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;
        var state = await StateOf(id, "failed");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(state, Is.EqualTo("failed"));
            Assert.That(Directory.GetFiles(_cache, "*.phone.glb", SearchOption.AllDirectories), Is.Empty);
        }
    }

    [Test]
    public async Task AVisorOutsideTheCatalog_IsRefused_AndOneInsideIsRendered()
    {
        var assets = Scratch();
        await File.WriteAllTextAsync(Path.Combine(assets, "all_visors.json"), """{"Alpha":{}}""");
        _settings["Render:EkurAssets"] = assets;
        Start();

        var refused = await _client.PostAsJsonAsync("/spartan-sets", new { core = "Mark VII", stance = 1, visor = "Nope" });
        var set = await _client.PostAsJsonAsync("/spartan-sets", new { core = "Mark VII", stance = 1, visor = "Alpha" });
        var loadout = await _client.PostAsJsonAsync("/spartans", new { core = "Mark VII", visor = "Nope" });

        using (Assert.EnterMultipleScope())
        {
            Assert.That(refused.StatusCode, Is.EqualTo(HttpStatusCode.BadRequest));
            Assert.That(set.StatusCode, Is.EqualTo(HttpStatusCode.Accepted));
            Assert.That(loadout.StatusCode, Is.EqualTo(HttpStatusCode.BadRequest));
        }
    }

    [Test]
    public async Task ASetsNeutralItems_UseTheDefaultStance_AndItsOtherItemsTheChosenOne()
    {
        var id = (await (await _client.PostAsJsonAsync("/spartan-sets", SetBody(5))).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;
        await SetWhenDone(id);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(_runner.Loadouts.Count(l => l.Stance is null), Is.EqualTo(4), "the neutral pictures, the first-person arms and the light model");
            Assert.That(_runner.Loadouts.Count(l => l.Stance == 5), Is.EqualTo(3));
            Assert.That(_runner.Loadouts.Count(l => l.Output == "glb"), Is.EqualTo(3));
            Assert.That(_runner.Loadouts.Count(l => l.Size == "fp"), Is.EqualTo(1));
            Assert.That(_runner.Loadouts.Count(l => l.Size == "lite"), Is.EqualTo(1));
            Assert.That(_runner.Loadouts.Count(l => l.Framing == "head"), Is.EqualTo(2));
        }
    }

    [Test]
    public async Task ASetPostedTwice_RendersOnce()
    {
        var id = (await (await _client.PostAsJsonAsync("/spartan-sets", SetBody())).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;
        await SetWhenDone(id);

        var again = await (await _client.PostAsJsonAsync("/spartan-sets", SetBody())).Content.ReadFromJsonAsync<JsonElement>();

        Assert.That(again.GetProperty("id").GetString(), Is.EqualTo(id));
        Assert.That(again.GetProperty("state").GetString(), Is.EqualTo("done"));
        Assert.That(_runner.Calls, Is.EqualTo(7));
    }

    [Test]
    public async Task ASetWithAFailedRender_IsFailed()
    {
        _runner.Fail = true;
        var id = (await (await _client.PostAsJsonAsync("/spartan-sets", SetBody())).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;

        Assert.That((await SetWhenDone(id)).GetProperty("state").GetString(), Is.EqualTo("failed"));
    }

    [TestCase("""{"core":"Mark VII"}""", Description = "no stance")]
    [TestCase("""{"core":"Mark VII","stance":"1; rm -rf /"}""")]
    [TestCase("""{"core":"Nope","stance":1}""")]
    [TestCase("""{"core":"Mark VII","stance":1,"size":"huge"}""")]
    [TestCase("""{"core":"Mark VII","stance":1,"size":"lite"}""", Description = "a set's size is its pictures' and its model's; the light model is always in it")]
    public async Task AnInvalidSet_Gets400_WithoutRendering(string json)
    {
        var response = await _client.PostAsync("/spartan-sets", new StringContent(json, System.Text.Encoding.UTF8, "application/json"));

        Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.BadRequest));
        Assert.That(_runner.Calls, Is.EqualTo(0));
    }

    [Test]
    public async Task AChangedRenderScript_ChangesTheId_SoOldFilesAreNotServed()
    {
        var script = Path.Combine(Path.GetTempPath(), "isr-script-" + Guid.NewGuid().ToString("N") + ".py");
        try
        {
            await File.WriteAllTextAsync(script, "print(1)");
            _settings["Render:ScriptPath"] = script;
            Start();
            var before = (await (await _client.PostAsJsonAsync("/spartans", Body())).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString();

            await File.WriteAllTextAsync(script, "print(2)");
            Start();
            var after = (await (await _client.PostAsJsonAsync("/spartans", Body())).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString();

            Assert.That(after, Is.Not.EqualTo(before));
        }
        finally
        {
            File.Delete(script);
        }
    }

    [TestCase("rig.py")]
    [TestCase("floss.py")]
    [TestCase("clips.py")]
    [TestCase("vecmath.py")]
    public async Task AChangedScriptBesideTheRenderScript_ChangesTheId_SoOldFilesAreNotServed(string file)
    {
        // The floss and the maths under it decide what every GLB holds, as the rig helpers do
        var folder = Scratch();
        await File.WriteAllTextAsync(Path.Combine(folder, "spartan.py"), "print(1)");
        await File.WriteAllTextAsync(Path.Combine(folder, file), "a = 1");
        _settings["Render:ScriptPath"] = Path.Combine(folder, "spartan.py");
        Start();
        var before = (await (await _client.PostAsJsonAsync("/spartans", Body())).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString();

        await File.WriteAllTextAsync(Path.Combine(folder, file), "a = 2");
        Start();
        var after = (await (await _client.PostAsJsonAsync("/spartans", Body())).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString();

        Assert.That(after, Is.Not.EqualTo(before));
    }

    [Test]
    public async Task AnotherEkur_ChangesTheId_SoOldFilesAreNotServed()
    {
        // The image writes the Ekur commit it built next to the scripts: an Ekur-only change renders everything again
        var folder = Scratch();
        await File.WriteAllTextAsync(Path.Combine(folder, "spartan.py"), "print(1)");
        await File.WriteAllTextAsync(Path.Combine(folder, "ekur.version"), "aaaa");
        _settings["Render:ScriptPath"] = Path.Combine(folder, "spartan.py");
        Start();
        var before = (await (await _client.PostAsJsonAsync("/spartans", Body())).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString();

        await File.WriteAllTextAsync(Path.Combine(folder, "ekur.version"), "bbbb");
        Start();
        var after = (await (await _client.PostAsJsonAsync("/spartans", Body())).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString();

        Assert.That(after, Is.Not.EqualTo(before));
    }

    [Test]
    public async Task AChangedWeaponEntry_ChangesTheIdOfTheLoadoutsHoldingIt_AndNoOther()
    {
        var folder = Scratch();
        var data = Scratch();
        Directory.CreateDirectory(Path.Combine(data, "models"));
        await File.WriteAllTextAsync(Path.Combine(data, "models", "a.ekur"), "x");
        await File.WriteAllTextAsync(Path.Combine(data, "models", "b.ekur"), "x");
        var weapons = Path.Combine(folder, "weapons.json");
        await File.WriteAllTextAsync(Path.Combine(folder, "spartan.py"), "print(1)");
        await File.WriteAllTextAsync(weapons, """[{"name":"A","model":"a","coreType":null,"tags":[],"stylelists":[]},{"name":"B","model":"b","coreType":null,"tags":[],"stylelists":[]}]""");
        _settings["Render:ScriptPath"] = Path.Combine(folder, "spartan.py");
        _settings["Render:WeaponsPath"] = weapons;
        _settings["Render:DataDirectory"] = data;
        Start();
        var before = await IdsAsync();

        await File.WriteAllTextAsync(weapons, """[{"name":"A","model":"b","coreType":null,"tags":[],"stylelists":[]},{"name":"B","model":"b","coreType":null,"tags":[],"stylelists":[]}]""");
        Start();
        var after = await IdsAsync();

        using (Assert.EnterMultipleScope())
        {
            Assert.That(after.Empty, Is.EqualTo(before.Empty), "an empty-handed loadout keeps its files");
            Assert.That(after.B, Is.EqualTo(before.B), "a weapon whose entry did not change keeps its files");
            Assert.That(after.A, Is.Not.EqualTo(before.A), "the changed weapon is rendered again");
        }

        async Task<(string? Empty, string? A, string? B)> IdsAsync()
        {
            async Task<string?> IdOf(object body) => (await (await _client.PostAsJsonAsync("/spartans", body)).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString();
            return (await IdOf(Body()), await IdOf(WithWeapon("A")), await IdOf(WithWeapon("B")));
        }
    }

    [Test]
    public async Task AChangedPoseList_ChangesTheIdOfTheModelsWithExtraPoses_AndNoOther()
    {
        var folder = Scratch();
        var poses = Path.Combine(folder, "poses.json");
        await File.WriteAllTextAsync(Path.Combine(folder, "spartan.py"), "print(1)");
        await File.WriteAllTextAsync(poses, """[{"pose":"A","stance":1,"weaponTag":null}]""");
        _settings["Render:ScriptPath"] = Path.Combine(folder, "spartan.py");
        _settings["Render:PosesPath"] = poses;
        var data = Scratch();
        Directory.CreateDirectory(Path.Combine(data, "stances"));
        await File.WriteAllTextAsync(Path.Combine(data, "stances", "anim_1_1.ekuranim"), "x");
        _settings["Render:DataDirectory"] = data;
        Start();
        var before = await IdsAsync();

        await File.WriteAllTextAsync(poses, """[{"pose":"A2","stance":1,"weaponTag":null}]""");
        Start();
        var after = await IdsAsync();

        using (Assert.EnterMultipleScope())
        {
            Assert.That(after.Model, Is.EqualTo(before.Model), "a model of the stance alone keeps its file");
            Assert.That(after.Extra, Is.Not.EqualTo(before.Extra), "a model with extra poses is made again (a clip is named after its pose)");
        }

        async Task<(string? Model, string? Extra)> IdsAsync()
        {
            async Task<string?> IdOf(object body) => (await (await _client.PostAsJsonAsync("/spartans", body)).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString();
            return (await IdOf(Body(output: "glb")), await IdOf(new { core = "Mark VII", armor = new Dictionary<string, string> { ["helmet"] = "Mk 7" }, coating = "1120495519", output = "glb", size = "small", extraPoses = PoseOne }));
        }
    }

    private static readonly int[] PoseOne = [1];

    private static object WithWeapon(string weapon) =>
        new { core = "Mark VII", armor = new Dictionary<string, string> { ["helmet"] = "Mk 7" }, coating = "1120495519", output = "png", size = "small", weapon };

    [Test]
    public async Task AnUnknownSet_Is404()
    {
        Assert.That((await _client.GetAsync("/spartan-sets/nope")).StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
        Assert.That((await _client.GetAsync("/spartan-sets/" + new string('a', 32))).StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
    }

    [Test]
    public async Task AnUnknownJob_Is404()
    {
        Assert.That((await _client.GetAsync("/spartans/nope")).StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
        Assert.That((await _client.GetAsync("/spartans/nope/file")).StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
    }

    [Test]
    public async Task AnIdWithPathCharacters_IsNeverReadFromTheCache()
    {
        Directory.CreateDirectory(_cache);
        await File.WriteAllTextAsync(Path.Combine(_cache, "x.png"), "secret");

        var response = await _client.GetAsync("/spartans/..%2Fx/file");

        Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
    }
    [Test]
    public async Task TheRunnerIsGivenAPathWithTheRealExtension()
    {
        var png = (await (await _client.PostAsJsonAsync("/spartans", Body())).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;
        await StateOf(png, "done");
        Assert.That(_runner.LastPath, Does.EndWith(".png"));

        var glb = (await (await _client.PostAsJsonAsync("/spartans", Body("glb"))).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;
        await StateOf(glb, "done");
        Assert.That(_runner.LastPath, Does.EndWith(".glb"));
    }

    [TestCase("""{"core":"Mark VII","armor":null}""")]
    [TestCase("""{"core":"Mark VII","armor":{"helmet":null}}""")]
    [TestCase("""{"core":"Not A Core"}""")]
    public async Task NullOrUnknownMembers_Get400_NotAServerError(string json)
    {
        var response = await _client.PostAsync("/spartans", new StringContent(json, System.Text.Encoding.UTF8, "application/json"));

        Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.BadRequest));
        Assert.That(_runner.Calls, Is.EqualTo(0));
    }

    [Test]
    public async Task AFullQueue_Gets503WithRetryAfter()
    {
        var gate = new TaskCompletionSource();
        _runner.Gate = gate.Task;
        _settings["Render:MaxQueued"] = "1";
        _settings["Render:MaxConcurrentJobs"] = "1";
        Start();
        _runner.Gate = gate.Task;

        var running = (await (await _client.PostAsJsonAsync("/spartans", Body(core: "Yoroi"))).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;
        await StateOf(running, "running");
        var queued = await _client.PostAsJsonAsync("/spartans", Body(core: "Chimera"));
        var rejected = await _client.PostAsJsonAsync("/spartans", Body(core: "HAZMAT"));

        Assert.That(queued.StatusCode, Is.EqualTo(HttpStatusCode.Accepted));
        Assert.That(rejected.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
        Assert.That(rejected.Headers.RetryAfter, Is.Not.Null);
        gate.SetResult();
    }

    [Test]
    public async Task TooManySubmitsFromOneAddress_Get429()
    {
        _settings["Render:SubmitsPerMinute"] = "2";
        Start();

        var codes = new List<HttpStatusCode>();
        for (var i = 0; i < 3; i++)
            codes.Add((await _client.PostAsJsonAsync("/spartans", Body(coating: i.ToString()))).StatusCode);

        Assert.That(codes[2], Is.EqualTo(HttpStatusCode.TooManyRequests));
    }

    [Test]
    public async Task WhenEnabled_TheServiceImportsEveryCore_BeforeAnyoneAsks()
    {
        _settings["Render:WarmImports"] = "true";
        Start();

        // The last core counts before its marker file is removed
        for (var i = 0; i < 100 && (_runner.Warmed.Count < new RenderOptions().Cores.Length || Directory.EnumerateFiles(_cache, "*warm*").Any()); i++) await Task.Delay(50);

        Assert.That(_runner.Warmed.OrderBy(c => c), Is.EqualTo(new RenderOptions().Cores.OrderBy(c => c)));
        Assert.That(Directory.EnumerateFiles(_cache, "*warm*"), Is.Empty, "the marker files are removed");
    }

    private async Task<string> BodiesFile(string json = """[{"core":"Mark VII","bodyTypes":{"Small":[[1,2]]},"leftArm":{"Full":[[3,4]]}}]""")
    {
        var file = Path.Combine(Scratch(), "bodies.json");
        await File.WriteAllTextAsync(file, json);
        return file;
    }

    private static object BodyLoadout(string core, string? bodyType = null, string? leftArm = null) =>
        new { core, armor = new Dictionary<string, string>(), output = "png", size = "small", bodyType, leftArm };

    private async Task<string> IdOf(object body)
    {
        var response = await _client.PostAsJsonAsync("/spartans", body);
        Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.Accepted), await response.Content.ReadAsStringAsync());
        return (await response.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;
    }

    [Test]
    public async Task ABodyTheCoreHas_IsRendered_AndOneItLacks_IsTheDefaultRender()
    {
        _settings["Render:BodiesPath"] = await BodiesFile();
        Start();

        var plain = await IdOf(BodyLoadout("Mark VII"));
        var small = await IdOf(BodyLoadout("Mark VII", "Small", "Full"));
        var large = await IdOf(BodyLoadout("Mark VII", "Large", "Half"));
        var yoroi = await IdOf(BodyLoadout("Yoroi"));
        var smallYoroi = await IdOf(BodyLoadout("Yoroi", "Small", "Full"));
        await StateOf(smallYoroi, "done");
        await StateOf(small, "done");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(small, Is.Not.EqualTo(plain));
            Assert.That(large, Is.EqualTo(plain), "Mark VII has no Large or Half here: the default render");
            Assert.That(smallYoroi, Is.EqualTo(yoroi), "a core with no body pieces renders the default body");
            var rendered = _runner.Loadouts.Where(l => l.Output == "png").ToList();
            Assert.That(rendered.Single(l => l.Core == "Mark VII" && l.BodyType is not null), Has.Property("BodyType").EqualTo("Small").And.Property("LeftArm").EqualTo("Full"));
            Assert.That(rendered.Where(l => l.Core == "Yoroi").Select(l => (l.BodyType, l.LeftArm)), Is.All.EqualTo(((string?)null, (string?)null)), "Blender is given only what the core has");
        }
    }

    [TestCase("""{"core":"Mark VII","bodyType":"Huge"}""")]
    [TestCase("""{"core":"Mark VII","rightArm":"Leg"}""")]
    [TestCase("""{"core":"Mark VII","leftLeg":"Half"}""")]
    public async Task ABodyOptionThatIsNotHalos_Gets400(string json)
    {
        var response = await _client.PostAsync("/spartans", new StringContent(json, System.Text.Encoding.UTF8, "application/json"));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.BadRequest));
            Assert.That(_runner.Calls, Is.Zero);
        }
    }

    [Test]
    public async Task TheCatalog_ListsEachCoresBodyOptions()
    {
        _settings["Render:BodiesPath"] = await BodiesFile();
        _settings["Render:WarmImports"] = "true";
        Start();
        JsonElement catalog = default;
        for (var i = 0; i < 100; i++)
        {
            catalog = await _client.GetFromJsonAsync<JsonElement>("/catalog");
            if (catalog.GetProperty("pendingCores").GetArrayLength() == 0) break;
            await Task.Delay(50);
        }

        JsonElement BodyOf(string core) => catalog.GetProperty("cores").EnumerateArray().First(c => c.GetProperty("name").GetString() == core).GetProperty("body");
        static string Names(JsonElement list) => string.Join(",", list.EnumerateArray().Select(e => e.GetString()));
        using (Assert.EnterMultipleScope())
        {
            Assert.That(Names(BodyOf("Mark VII").GetProperty("bodyTypes")), Is.EqualTo("Small,Medium"));
            Assert.That(Names(BodyOf("Mark VII").GetProperty("leftArm")), Is.EqualTo("None,Full"));
            Assert.That(Names(BodyOf("Yoroi").GetProperty("bodyTypes")), Is.EqualTo("Medium"));
            Assert.That(Names(BodyOf("Yoroi").GetProperty("rightLeg")), Is.EqualTo("None"));
        }
    }

    [Test]
    public async Task AChangedBodyTable_ChangesEveryId_SoOldFilesAreNotServed()
    {
        var folder = Scratch();
        await File.WriteAllTextAsync(Path.Combine(folder, "spartan.py"), "print(1)");
        var bodies = await BodiesFile();
        _settings["Render:ScriptPath"] = Path.Combine(folder, "spartan.py");
        _settings["Render:BodiesPath"] = bodies;
        Start();
        var before = await IdOf(BodyLoadout("Yoroi"));

        await File.WriteAllTextAsync(bodies, """[{"core":"Mark VII","bodyTypes":{"Small":[[1,5]]}}]""");
        Start();

        Assert.That(await IdOf(BodyLoadout("Yoroi")), Is.Not.EqualTo(before));
    }

    [Test]
    public async Task ASetWithABodyTheCoreLacks_IsTheSameSetAsTheDefault()
    {
        _settings["Render:BodiesPath"] = await BodiesFile();
        Start();
        object Set(string? bodyType) => new { core = "Yoroi", armor = new Dictionary<string, string>(), stance = 39388885, size = "small", bodyType };

        var plain = (await (await _client.PostAsJsonAsync("/spartan-sets", Set(null))).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString();
        var small = (await (await _client.PostAsJsonAsync("/spartan-sets", Set("Small"))).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString();

        Assert.That(small, Is.EqualTo(plain));
    }

    [Test]
    public async Task ASetsBody_ReachesAllSevenRenders()
    {
        _settings["Render:BodiesPath"] = await BodiesFile();
        Start();
        var body = new { core = "Mark VII", armor = new Dictionary<string, string>(), stance = 39388885, size = "small", bodyType = "Small", leftArm = "Full" };

        var id = (await (await _client.PostAsJsonAsync("/spartan-sets", body)).Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;
        await SetWhenDone(id);

        Assert.That(_runner.Loadouts.Where(l => l.Output is "png" or "glb").Select(l => (l.BodyType, l.LeftArm)), Has.Exactly(7).EqualTo(("Small", "Full")));
    }

    private string Scratch()
    {
        var folder = Path.Combine(Path.GetTempPath(), "isr-data-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(folder);
        return folder;
    }

    [Test]
    public async Task TheCatalog_ListsWhatWarmedCoresCanWear_AndTheCoatingsAndVisors()
    {
        var data = Scratch();
        var assets = Scratch();
        Directory.CreateDirectory(Path.Combine(data, "stylelists"));
        await File.WriteAllTextAsync(Path.Combine(data, "stylelists", "a.json"), """{"styles":{"-5":{},"12":{}}}""");
        await File.WriteAllTextAsync(Path.Combine(data, "stylelists", "b.json"), """{"styles":{"12":{},"3":{}},"other":1}""");
        await File.WriteAllTextAsync(Path.Combine(data, "stylelists", "c.json"), """{"nothing":1}""");
        await File.WriteAllTextAsync(Path.Combine(assets, "all_visors.json"), """{"Zed":{},"Alpha":{}}""");
        _settings["Render:WarmImports"] = "true";
        _settings["Render:DataDirectory"] = data;
        _settings["Render:EkurAssets"] = assets;
        Start();
        for (var i = 0; i < 100 && _runner.Warmed.Count < new RenderOptions().Cores.Length; i++) await Task.Delay(50);
        JsonElement catalog = default;
        for (var i = 0; i < 100; i++)
        {
            catalog = (await _client.GetFromJsonAsync<JsonElement>("/catalog"));
            if (catalog.GetProperty("pendingCores").GetArrayLength() == 0) break;
            await Task.Delay(50);
        }

        var core = catalog.GetProperty("cores").EnumerateArray().First(c => c.GetProperty("name").GetString() == "Mark VII");
        var region = core.GetProperty("regions")[0];
        using (Assert.EnterMultipleScope())
        {
            Assert.That(catalog.GetProperty("pendingCores").GetArrayLength(), Is.Zero);
            Assert.That(catalog.GetProperty("cores").GetArrayLength(), Is.EqualTo(new RenderOptions().Cores.Length));
            Assert.That((region.GetProperty("kind").GetString(), region.GetProperty("key").GetString(), region.GetProperty("region").GetInt32()), Is.EqualTo(("REGION", "helmet", -5)));
            Assert.That(region.GetProperty("pieces")[0].GetProperty("name").GetString(), Is.EqualTo("Mk 7"));
            Assert.That(region.GetProperty("pieces")[1].GetProperty("name").ValueKind, Is.EqualTo(JsonValueKind.Null), "a piece with no name is reached by its ids");
            Assert.That(catalog.GetProperty("coatings").EnumerateArray().Select(c => c.GetString()), Is.EqualTo(new[] { "-5", "12", "3" }));
            Assert.That(catalog.GetProperty("visors").EnumerateArray().Select(c => c.GetString()), Is.EqualTo(new[] { "Alpha", "Zed" }));
        }
    }

    [Test]
    public async Task TheCatalog_BeforeAnyImport_ListsEveryCoreAsPending_AndNoCoatingsWithoutData()
    {
        _settings["Render:DataDirectory"] = Path.Combine(Path.GetTempPath(), "isr-missing-" + Guid.NewGuid().ToString("N"));
        _settings["Render:EkurAssets"] = Path.Combine(Path.GetTempPath(), "isr-missing-" + Guid.NewGuid().ToString("N"));
        Start();

        var catalog = await _client.GetFromJsonAsync<JsonElement>("/catalog");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(catalog.GetProperty("cores").GetArrayLength(), Is.Zero);
            Assert.That(catalog.GetProperty("pendingCores").GetArrayLength(), Is.EqualTo(new RenderOptions().Cores.Length));
            Assert.That(catalog.GetProperty("coatings").GetArrayLength(), Is.Zero);
            Assert.That(catalog.GetProperty("visors").GetArrayLength(), Is.Zero);
            Assert.That(catalog.GetProperty("weapons").GetArrayLength(), Is.Zero);
        }
    }

    [Test]
    public async Task TheCatalog_TreatsABrokenCoreFileAsPending()
    {
        Start();
        var path = _factory.Services.GetRequiredService<CatalogService>().PathFor("Mark VII", "");
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        await File.WriteAllTextAsync(path, "{not json");

        var catalog = await _client.GetFromJsonAsync<JsonElement>("/catalog");

        Assert.That(catalog.GetProperty("pendingCores").EnumerateArray().Select(c => c.GetString()), Does.Contain("Mark VII"));
    }

    [Test]
    public async Task AWarm_MakesTheCatalogAgain_SoAnUpdatedEkurOrBlenderIsNotListedStale()
    {
        var cache = Path.Combine(Path.GetTempPath(), "isr-cache-" + Guid.NewGuid().ToString("N"));
        _settings["Render:CacheDirectory"] = cache;
        _settings["Render:WarmImports"] = "true";
        var path = new CatalogService(Microsoft.Extensions.Options.Options.Create(new RenderOptions { CacheDirectory = cache })).PathFor("Mark VII", "");
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        await File.WriteAllTextAsync(path, """{"name":"Mark VII","regions":[]}""");
        Start();
        for (var i = 0; i < 100 && _runner.Warmed.Count < new RenderOptions().Cores.Length; i++) await Task.Delay(50);
        for (var i = 0; i < 100 && !_runner.Loadouts.Any(l => l.Output == "catalog" && l.Core == "Mark VII"); i++) await Task.Delay(50);

        Assert.That(_runner.Loadouts.Count(l => l.Output == "catalog" && l.Core == "Mark VII"), Is.EqualTo(1));
    }

    [Test]
    public async Task TheCatalog_ReadsCoatingsAndVisorsAgain_WhenTheirFilesAppearLater()
    {
        var data = Scratch();
        var assets = Scratch();
        _settings["Render:DataDirectory"] = data;
        _settings["Render:EkurAssets"] = assets;
        Start();
        var before = await _client.GetFromJsonAsync<JsonElement>("/catalog");
        Directory.CreateDirectory(Path.Combine(data, "stylelists"));
        await File.WriteAllTextAsync(Path.Combine(data, "stylelists", "a.json"), """{"styles":{"7":{}}}""");
        await File.WriteAllTextAsync(Path.Combine(assets, "all_visors.json"), """{"Alpha":{}}""");

        var after = await _client.GetFromJsonAsync<JsonElement>("/catalog");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(before.GetProperty("coatings").GetArrayLength(), Is.Zero);
            Assert.That(after.GetProperty("coatings").EnumerateArray().Select(c => c.GetString()), Is.EqualTo(new[] { "7" }));
            Assert.That(after.GetProperty("visors").EnumerateArray().Select(c => c.GetString()), Is.EqualTo(new[] { "Alpha" }));
        }
    }

    [Test]
    public async Task TheCatalog_SkipsAMalformedStylelist_AndAMalformedVisorFile_InsteadOfFailing()
    {
        var data = Scratch();
        var assets = Scratch();
        Directory.CreateDirectory(Path.Combine(data, "stylelists"));
        await File.WriteAllTextAsync(Path.Combine(data, "stylelists", "a.json"), """{"styles":{"7":{}}}""");
        await File.WriteAllTextAsync(Path.Combine(data, "stylelists", "b.json"), "{truncated");
        await File.WriteAllTextAsync(Path.Combine(assets, "all_visors.json"), "{truncated");
        _settings["Render:DataDirectory"] = data;
        _settings["Render:EkurAssets"] = assets;
        Start();

        var response = await _client.GetAsync("/catalog");
        var catalog = await response.Content.ReadFromJsonAsync<JsonElement>();

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(System.Net.HttpStatusCode.OK));
            Assert.That(catalog.GetProperty("coatings").EnumerateArray().Select(c => c.GetString()), Is.EqualTo(new[] { "7" }));
            Assert.That(catalog.GetProperty("visors").GetArrayLength(), Is.Zero);
        }
    }

    private static readonly int[] CommandoTags = [-40348340];
    private static readonly string[] CommandoCoatings = ["-2", "5", "9"];
    private static readonly string[] JustTheSword = ["Energy Sword"];

    private static async Task<string> WeaponsFile(string folder)
    {
        var path = Path.Combine(folder, "weapons.json");
        await File.WriteAllTextAsync(path, """
            [
              {"name": "VK78 Commando Rifle", "model": "commando", "coreType": "WeaponCommando", "tags": [-40348340], "stylelists": [11, 12]},
              {"name": "Energy Sword", "model": "energy_sword", "coreType": null, "tags": [44604, 1341363070], "stylelists": [13]}
            ]
            """);
        return path;
    }

    [Test]
    public async Task TheCatalog_ListsTheWeaponsWhoseModelIsInTheData_WithTheirTagsAndTheCoatingsOfTheirStylelists()
    {
        var data = Scratch();
        Directory.CreateDirectory(Path.Combine(data, "models"));
        Directory.CreateDirectory(Path.Combine(data, "stylelists"));
        await File.WriteAllTextAsync(Path.Combine(data, "models", "commando.ekur"), "x");
        await File.WriteAllTextAsync(Path.Combine(data, "stylelists", "11.json"), """{"styles":{"5":{},"-2":{}}}""");
        await File.WriteAllTextAsync(Path.Combine(data, "stylelists", "12.json"), """{"styles":{"5":{},"9":{}}}""");
        await File.WriteAllTextAsync(Path.Combine(data, "stylelists", "13.json"), """{"styles":{"8":{}}}""");
        _settings["Render:DataDirectory"] = data;
        _settings["Render:WeaponsPath"] = await WeaponsFile(Scratch());
        Start();

        var weapons = (await _client.GetFromJsonAsync<JsonElement>("/catalog")).GetProperty("weapons");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(weapons.GetArrayLength(), Is.EqualTo(1), "the sword's model is not in the data");
            Assert.That(weapons[0].GetProperty("name").GetString(), Is.EqualTo("VK78 Commando Rifle"));
            Assert.That(weapons[0].GetProperty("coreType").GetString(), Is.EqualTo("WeaponCommando"));
            Assert.That(weapons[0].GetProperty("tags").EnumerateArray().Select(t => t.GetInt32()), Is.EqualTo(CommandoTags));
            Assert.That(weapons[0].GetProperty("coatings").EnumerateArray().Select(c => c.GetString()), Is.EqualTo(CommandoCoatings));
        }
    }

    [Test]
    public async Task TheCatalog_ListsThePosesWhoseStanceIsInTheData_WithTheWeaponEachHolds()
    {
        var folder = Scratch();
        var poses = Path.Combine(folder, "poses.json");
        await File.WriteAllTextAsync(poses, """[{"pose":"Captain's Pride","stance":11,"weaponTag":44604},{"pose":"Wave","stance":12,"weaponTag":null},{"pose":"Odd","stance":13,"weaponTag":9},{"pose":"Gone","stance":-14,"weaponTag":null}]""");
        var data = Scratch();
        Directory.CreateDirectory(Path.Combine(data, "stances"));
        foreach (var stance in new[] { 11, 12, 13 })
            await File.WriteAllTextAsync(Path.Combine(data, "stances", $"anim_{stance}_1.ekuranim"), "x");
        var service = new CatalogService(Microsoft.Extensions.Options.Options.Create(new RenderOptions { CacheDirectory = Scratch(), DataDirectory = data, EkurAssets = Scratch(), WeaponsPath = await WeaponsFile(Scratch()), PosesPath = poses }));

        var listed = service.Get("").Poses;

        Assert.That(listed, Is.EqualTo(new[] { new CatalogPose("Captain's Pride", 11, "Energy Sword"), new CatalogPose("Wave", 12, null), new CatalogPose("Odd", 13, null) }));
    }

    [Test]
    public async Task TheCatalog_ListsNoWeapons_WhenTheWeaponsFileIsMalformed()
    {
        var file = Path.Combine(Scratch(), "weapons.json");
        await File.WriteAllTextAsync(file, "[{truncated");
        var service = new CatalogService(Microsoft.Extensions.Options.Options.Create(new RenderOptions { CacheDirectory = Scratch(), DataDirectory = Scratch(), EkurAssets = Scratch(), WeaponsPath = file }));

        Assert.That(service.Get("").Weapons, Is.Empty);
    }

    [Test]
    public async Task TheCatalog_AddsAWeapon_WhenItsModelIsCopiedIntoTheData()
    {
        var data = Scratch();
        Directory.CreateDirectory(Path.Combine(data, "models"));
        var service = new CatalogService(Microsoft.Extensions.Options.Options.Create(new RenderOptions { CacheDirectory = Scratch(), DataDirectory = data, EkurAssets = Scratch(), WeaponsPath = await WeaponsFile(Scratch()) }));
        var before = service.Get("");
        await File.WriteAllTextAsync(Path.Combine(data, "models", "energy_sword.ekur"), "x");

        var after = service.Get("");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(before.Weapons, Is.Empty);
            Assert.That(after.Weapons.Select(w => w.Name), Is.EqualTo(JustTheSword));
        }
    }

    [Test]
    public async Task TheCatalog_IsNotBuiltAgain_WhileNoFileChanged_ButIsWhenOneDoes()
    {
        var data = Scratch();
        var service = new CatalogService(Microsoft.Extensions.Options.Options.Create(new RenderOptions { CacheDirectory = Scratch(), DataDirectory = data, EkurAssets = Scratch() }));
        var first = service.Get("");
        var second = service.Get("");
        Directory.CreateDirectory(Path.Combine(data, "stylelists"));
        await File.WriteAllTextAsync(Path.Combine(data, "stylelists", "a.json"), """{"styles":{"7":{}}}""");
        var third = service.Get("");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(second, Is.SameAs(first));
            Assert.That(third, Is.Not.SameAs(first));
            Assert.That(third.Coatings, Is.EqualTo(new[] { "7" }));
        }
    }

    [Test]
    public async Task AFailedWarm_DoesNotStopTheServiceRendering()
    {
        _settings["Render:WarmImports"] = "true";
        _failWarm = true;
        Start();

        var response = await _client.PostAsJsonAsync("/spartans", Body());
        var id = (await response.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;

        Assert.That(await StateOf(id, "done"), Is.EqualTo("done"));
    }

    [Test]
    public async Task TheSweep_DropsOldCacheFiles_AndKeepsNewOnes()
    {
        Directory.CreateDirectory(_cache);
        var old = Path.Combine(_cache, new string('0', 32) + ".png");
        var fresh = Path.Combine(_cache, new string('1', 32) + ".png");
        await File.WriteAllTextAsync(old, "x");
        await File.WriteAllTextAsync(fresh, "x");
        File.SetLastWriteTimeUtc(old, DateTime.UtcNow.AddDays(-40));

        _factory.Services.GetRequiredService<RenderService>().Sweep(DateTimeOffset.UtcNow);

        Assert.That(File.Exists(old), Is.False);
        Assert.That(File.Exists(fresh), Is.True);
    }

    [Test]
    public async Task TheSweep_DropsOldImportedCores_InTheImportsFolder()
    {
        var imports = Path.Combine(_cache, "imports");
        Directory.CreateDirectory(imports);
        var old = Path.Combine(imports, "mark-vii-aaaa.blend");
        var fresh = Path.Combine(imports, "yoroi-bbbb.blend");
        await File.WriteAllTextAsync(old, "x");
        await File.WriteAllTextAsync(fresh, "x");
        File.SetLastWriteTimeUtc(old, DateTime.UtcNow.AddDays(-40));

        _factory.Services.GetRequiredService<RenderService>().Sweep(DateTimeOffset.UtcNow);

        Assert.That(File.Exists(old), Is.False);
        Assert.That(File.Exists(fresh), Is.True);
    }

    [Test]
    public async Task AnUnknownJob_TellsTheClientToPostAgain()
    {
        var response = await _client.GetAsync("/spartans/" + new string('a', 32));

        Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
        Assert.That(await response.Content.ReadAsStringAsync(), Does.Contain("POST the loadout again"));
    }
}

public class LoadoutTests
{
    [Test]
    public void ArmorOrder_DoesNotChangeTheId()
    {
        var a = new Loadout { Core = "Mark VII", Armor = new() { ["helmet"] = "a", ["chest"] = "b" } };
        var b = new Loadout { Core = "Mark VII", Armor = new() { ["chest"] = "b", ["helmet"] = "a" } };

        Assert.That(a.Id(), Is.EqualTo(b.Id()));
    }

    [Test]
    public void PartOrder_DoesNotChangeTheId()
    {
        var a = new Loadout { Core = "Mark VII", Parts = new() { new(1, 2), new(3, 4) } };
        var b = new Loadout { Core = "Mark VII", Parts = new() { new(3, 4), new(1, 2) } };

        Assert.That(a.Id(), Is.EqualTo(b.Id()));
    }

    [Test]
    public void ADifferentPart_ChangesTheId()
    {
        Assert.That(new Loadout { Core = "x", Parts = new() { new(1, 2) } }.Id(), Is.Not.EqualTo(new Loadout { Core = "x", Parts = new() { new(1, 3) } }.Id()));
        Assert.That(new Loadout { Core = "x", Parts = new() { new(1, 2) } }.Id(), Is.Not.EqualTo(new Loadout { Core = "x" }.Id()));
    }

    [Test]
    public void PartsWithNegativeIds_AreValid()
    {
        var loadout = new Loadout { Core = "x", Parts = new() { new(-592012529, 1704860283), new(5, -189225007) } };

        Assert.That(loadout.Validate(new[] { "x" }), Is.Null);
    }

    [Test]
    public void TwoPartsInOneRegion_AreRefused()
    {
        var loadout = new Loadout { Core = "x", Parts = new() { new(1, 2), new(1, 3) } };

        Assert.That(loadout.Validate(new[] { "x" }), Does.Contain("one entry per region"));
    }

    [Test]
    public void TooManyParts_AreRefused()
    {
        var loadout = new Loadout { Core = "x", Parts = Enumerable.Range(0, 65).Select(i => new PartId(i, 1)).ToList() };

        Assert.That(loadout.Validate(new[] { "x" }), Does.Contain("at most 64"));
    }

    [Test]
    public void NullParts_AreRefused()
    {
        Assert.That(new Loadout { Core = "x", Parts = null }.Validate(new[] { "x" }), Does.Contain("parts must be an array"));
    }

    [Test]
    public void ASetPassesItsPartsToEveryItem()
    {
        var set = new SpartanSetRequest { Core = "x", Stance = 7, Parts = new() { new(1, 2) } };

        Assert.That(set.Items().Select(i => i.Loadout.Parts), Has.All.EqualTo(new List<PartId> { new(1, 2) }));
    }

    private static readonly string[] OnlyX = { "x" };
    private static readonly string[] JustAlpha = { "Alpha" };
    private static readonly string[] JustBeta = { "Beta" };

    [Test]
    public void ADifferentVisor_ChangesTheId()
    {
        using (Assert.EnterMultipleScope())
        {
            Assert.That(new Loadout { Core = "x", Visor = "A" }.Id(), Is.Not.EqualTo(new Loadout { Core = "x", Visor = "B" }.Id()));
            Assert.That(new Loadout { Core = "x", Visor = "" }.Id(), Is.EqualTo(new Loadout { Core = "x" }.Id()), "no visor and an empty one are the same loadout");
        }
    }

    [Test]
    public void AVisor_MustBeInTheCatalog_WhenTheCatalogIsGiven()
    {
        var loadout = new Loadout { Core = "x", Visor = "Nope" };

        using (Assert.EnterMultipleScope())
        {
            Assert.That(loadout.Validate(OnlyX, JustAlpha), Does.Contain("visor must be a title from the catalog"));
            Assert.That((loadout with { Visor = "Alpha" }).Validate(OnlyX, JustAlpha), Is.Null);
            Assert.That((loadout with { Visor = null }).Validate(OnlyX, JustAlpha), Is.Null, "no visor is the core's default");
        }
    }

    [Test]
    public void ASetPassesItsVisorToEveryItemButTheFirstPersonArms_AndChecksItAgainstTheCatalog()
    {
        var set = new SpartanSetRequest { Core = "x", Stance = 7, Visor = "Alpha" };

        using (Assert.EnterMultipleScope())
        {
            // No visor shows in the first person
            Assert.That(set.Items().Where(i => i.Name != "fp-arms").Select(i => i.Loadout.Visor), Has.All.EqualTo("Alpha"));
            Assert.That(set.Items().Single(i => i.Name == "fp-arms").Loadout.Visor, Is.Null);
            Assert.That(set.Validate(OnlyX, JustAlpha), Is.Null);
            Assert.That(set.Validate(OnlyX, JustBeta), Does.Contain("visor"));
            Assert.That(set.Id(), Is.Not.EqualTo((set with { Visor = "Beta" }).Id()));
        }
    }

    private static readonly CatalogWeapon[] JustCommando = [new("VK78 Commando Rifle", "WeaponCommando", [-40348340], ["-976095822", "5", "6"])];

    [Test]
    public void AWeapon_MustBeInTheCatalog_AndItsCoatingIsANumericIdThatNeedsAWeapon()
    {
        var loadout = new Loadout { Core = "x", Weapon = "VK78 Commando Rifle", WeaponCoating = "-976095822" };

        using (Assert.EnterMultipleScope())
        {
            Assert.That(loadout.Validate(OnlyX, null, JustCommando), Is.Null);
            Assert.That((loadout with { Weapon = "Nope" }).Validate(OnlyX, null, JustCommando), Does.Contain("weapon must be a name from the catalog"));
            Assert.That((loadout with { WeaponCoating = "red" }).Validate(OnlyX, null, JustCommando), Does.Contain("weapon coating must be a numeric coating id"));
            Assert.That((loadout with { WeaponCoating = "1120495519" }).Validate(OnlyX, null, JustCommando), Does.Contain("weapon coating must be one of that weapon's coatings"));
            Assert.That((loadout with { Weapon = null }).Validate(OnlyX, null, JustCommando), Does.Contain("weapon coating needs a weapon"));
            Assert.That(new Loadout { Core = "x" }.Validate(OnlyX, null, JustCommando), Is.Null, "no weapon is empty hands");
        }
    }

    [Test]
    public void ADifferentWeaponOrWeaponCoating_ChangesTheId()
    {
        var commando = new Loadout { Core = "x", Weapon = "VK78 Commando Rifle" };

        using (Assert.EnterMultipleScope())
        {
            Assert.That(commando.Id(), Is.Not.EqualTo(new Loadout { Core = "x" }.Id()));
            Assert.That(commando.Id(), Is.Not.EqualTo((commando with { Weapon = "Energy Sword" }).Id()));
            Assert.That(commando.Id(), Is.Not.EqualTo((commando with { WeaponCoating = "7" }).Id()));
            Assert.That(new Loadout { Core = "x", Weapon = "" }.Id(), Is.EqualTo(new Loadout { Core = "x" }.Id()), "no weapon and an empty one are the same loadout");
        }
    }

    [Test]
    public void ASetGivesItsWeaponToTheStanceRendersAndTheGlb_NotToTheNeutralOnes()
    {
        var set = new SpartanSetRequest { Core = "x", Stance = 7, Weapon = "VK78 Commando Rifle", WeaponCoating = "5" };

        var items = set.Items().ToDictionary(i => i.Name, i => i.Loadout);

        using (Assert.EnterMultipleScope())
        {
            foreach (var name in new[] { "stance-body", "stance-head", "glb" })
                Assert.That((items[name].Weapon, items[name].WeaponCoating), Is.EqualTo(("VK78 Commando Rifle", "5")), name);
            // The light model carries Grifball's weapons alone, never the stance's
            foreach (var name in new[] { "neutral-body", "neutral-head", "glb-lite", "glb-phone" })
                Assert.That((items[name].Weapon, items[name].WeaponCoating), Is.EqualTo(((string?)null, (string?)null)), name);
            Assert.That(set.Validate(OnlyX, null, JustCommando), Is.Null);
            Assert.That((set with { Weapon = "Nope" }).Validate(OnlyX, null, JustCommando), Does.Contain("weapon"));
            Assert.That(set.Id(), Is.Not.EqualTo((set with { WeaponCoating = "6" }).Id()));
        }
    }

    [Test]
    public void ASetsLightModel_IsItsModelInSizeLite_TheSameWhateverTheSetsSize_AndCarriesTheModelsExtraPoses()
    {
        var set = new SpartanSetRequest { Core = "x", Stance = 7, Weapon = "VK78 Commando Rifle", Coating = "3", BodyType = "Small", Size = "full" };

        var items = set.Items();
        var lite = items.Single(i => i.Name == "glb-lite").Loadout;
        var model = items.Single(i => i.Name == "glb").Loadout;

        using (Assert.EnterMultipleScope())
        {
            Assert.That(items[^2].Name, Is.EqualTo("glb-lite"), "after the model, whose run writes it");
            Assert.That(items[^1], Is.EqualTo(("glb-phone", lite)), "its phone copy: the light model's job's file, not a render of its own");
            // Neither the stance nor its weapon: the light model shows the neutral pose and Grifball's weapons
            Assert.That(lite, Is.EqualTo(model with { Size = "lite", Stance = null, Weapon = null, WeaponCoating = null }));
            Assert.That(lite, Is.EqualTo(model.AsLite()));
            Assert.That(lite.Id(), Is.Not.EqualTo(model.Id()));
            Assert.That((set with { Size = "small" }).Items()[^2].Loadout.Id(), Is.EqualTo(lite.Id()));
            var posed = (set with { ExtraPoses = SwordPose, WeaponCoatings = new() { ["Energy Sword"] = "9" } }).Items();
            Assert.That(posed[^2].Loadout.ExtraPoses, Is.EqualTo(SwordPose), "the light model carries the weapons of the extra poses");
            Assert.That(posed[^2].Loadout.WeaponCoatings, Is.EqualTo(new Dictionary<string, string> { ["Energy Sword"] = "9" }), "in their coatings");
            Assert.That(posed[^2].Loadout, Is.EqualTo(posed.Single(i => i.Name == "glb").Loadout with { Size = "lite", Stance = null, Weapon = null, WeaponCoating = null }));
            Assert.That(posed[^2].Loadout.Id(), Is.Not.EqualTo(lite.Id()), "a stored light model without them is made again");
            Assert.That(lite.Validate(OnlyX, null, JustCommando), Is.Null);
        }
    }

    private static readonly CatalogWeapon[] HammerAndSword = [new("Gravity Hammer", "WeaponGravityHammer", [32486], ["1", "2"]), new("Energy Sword", null, [44604], ["9"])];

    [Test]
    public void ASetsFirstPersonArms_AreItsArmorWithoutStanceOrVisor_HoldingTheHammerAndTheSwordInTheirCoatings()
    {
        var set = new SpartanSetRequest
        {
            Core = "x", Armor = new() { ["glove"] = "G" }, Coating = "3", Visor = "V", BodyType = "Small", RightArm = "Full", Stance = 7, Size = "full",
            Weapon = "Gravity Hammer", WeaponCoating = "2", ExtraPoses = SwordPose, WeaponCoatings = new() { ["Energy Sword"] = "9", ["VK78 Commando Rifle"] = "5" },
        };

        var items = set.Items();
        var arms = items.Single(i => i.Name == "fp-arms").Loadout;

        using (Assert.EnterMultipleScope())
        {
            Assert.That(items, Has.Count.EqualTo(8));
            Assert.That(items.Select(i => i.Loadout).Distinct().Count(), Is.EqualTo(7), "seven renders: the phone copy is the light model's");
            Assert.That(items[^2].Name, Is.EqualTo("glb-lite"));
            Assert.That((arms.Output, arms.Size, arms.Framing), Is.EqualTo(("glb", "fp", "body")));
            Assert.That((arms.Core, arms.Armor, arms.Coating, arms.BodyType, arms.RightArm), Is.EqualTo(("x", set.Armor, "3", "Small", "Full")));
            Assert.That((arms.Stance, arms.Weapon, arms.WeaponCoating, arms.ExtraPoses, arms.Visor), Is.EqualTo(((int?)null, (string?)null, (string?)null, (List<int>?)null, (string?)null)));
            // The held hammer's coating, the sword's from the list; no other weapon
            Assert.That(arms.WeaponCoatings, Is.EquivalentTo(new Dictionary<string, string> { ["Gravity Hammer"] = "2", ["Energy Sword"] = "9" }));
            Assert.That(arms.Validate(OnlyX, null, HammerAndSword), Is.Null);
            // Neither the stance, the visor nor another weapon's coating makes other arms
            Assert.That((set with { Stance = 8, Visor = null, ExtraPoses = null }).Items().Single(i => i.Name == "fp-arms").Loadout.Id(), Is.EqualTo(arms.Id()));
            Assert.That((set with { WeaponCoatings = new() { ["Energy Sword"] = "8" } }).Items().Single(i => i.Name == "fp-arms").Loadout.Id(), Is.Not.EqualTo(arms.Id()));
            Assert.That((set with { WeaponCoating = "1" }).Items().Single(i => i.Name == "fp-arms").Loadout.Id(), Is.Not.EqualTo(arms.Id()));
            Assert.That((set with { Coating = "4" }).Items().Single(i => i.Name == "fp-arms").Loadout.Id(), Is.Not.EqualTo(arms.Id()));
        }
    }

    [Test]
    public void ASetWithoutWeaponCoatings_GivesItsArmsTheDefaultHammerAndSword()
    {
        var arms = new SpartanSetRequest { Core = "x", Stance = 7, Weapon = "VK78 Commando Rifle", WeaponCoating = "5" }.Items().Single(i => i.Name == "fp-arms").Loadout;

        using (Assert.EnterMultipleScope())
        {
            Assert.That(arms.WeaponCoatings, Is.Empty);
            Assert.That(arms.Id(), Is.EqualTo(new Loadout { Core = "x", Output = "glb", Size = "fp" }.Id()));
        }
    }

    [Test]
    public void SizeFp_IsAModel_WithNoStanceWeaponOrExtraPoses_AndOnlyTheHammersAndTheSwordsCoatings()
    {
        var arms = new Loadout { Core = "x", Output = "glb", Size = "fp", WeaponCoatings = new() { ["Energy Sword"] = "9" } };

        using (Assert.EnterMultipleScope())
        {
            Assert.That(arms.Validate(OnlyX, null, HammerAndSword), Is.Null);
            Assert.That((arms with { Output = "png" }).Validate(OnlyX), Is.EqualTo("size fp needs output glb"));
            Assert.That((arms with { Stance = 1 }).Validate(OnlyX), Does.StartWith("size fp is the first-person arms"));
            Assert.That((arms with { Weapon = "Gravity Hammer" }).Validate(OnlyX, null, HammerAndSword), Does.StartWith("size fp is the first-person arms"));
            Assert.That((arms with { ExtraPoses = [11] }).Validate(OnlyX), Does.StartWith("size fp is the first-person arms"));
            Assert.That((arms with { WeaponCoatings = new() { ["VK78 Commando Rifle"] = "5" } }).Validate(OnlyX), Is.EqualTo("size fp carries only these weapons: Gravity Hammer, Energy Sword"));
            Assert.That((arms with { WeaponCoatings = new() { ["Energy Sword"] = "1" } }).Validate(OnlyX, null, HammerAndSword), Does.Contain("one of that weapon's coatings"));
            // The arms' coatings are part of the id, as a model's with extra poses are
            Assert.That(arms.Id(), Is.Not.EqualTo((arms with { WeaponCoatings = null }).Id()));
        }
    }

    [Test]
    public void SizeLite_IsForAModel_AndMayHaveExtraPoses()
    {
        var lite = new Loadout { Core = "x", Output = "glb", Size = "lite" };

        using (Assert.EnterMultipleScope())
        {
            Assert.That(lite.Validate(OnlyX), Is.Null);
            Assert.That((lite with { Output = "png" }).Validate(OnlyX), Is.EqualTo("size lite needs output glb"));
            Assert.That((lite with { ExtraPoses = [11] }).Validate(OnlyX), Is.Null);
            Assert.That((lite with { ExtraPoses = [11] }).Validate(OnlyX, null, CommandoAndSword, TwoPoses), Is.Null);
            Assert.That((lite with { ExtraPoses = [13] }).Validate(OnlyX, null, CommandoAndSword, TwoPoses), Does.Contain("extra poses must be stances"));
            Assert.That((lite with { Size = "tiny" }).Validate(OnlyX), Is.EqualTo("size must be small, full, lite or fp"));
            Assert.That((lite with { Size = "full", Framing = "head" }).AsLite(), Is.EqualTo(lite));
            var posed = lite with { ExtraPoses = [11], WeaponCoatings = new() { ["A"] = "1" } };
            Assert.That((posed with { Size = "full", Framing = "head" }).AsLite(), Is.EqualTo(posed), "it keeps the poses and the coatings");
            Assert.That(posed.Id(), Is.Not.EqualTo(lite.Id()));
            // Another stance, or another weapon in it, is the same light model: one file, not another render
            Assert.That((posed with { Stance = 7, Weapon = "VK78 Commando Rifle", WeaponCoating = "3" }).AsLite().Id(), Is.EqualTo(posed.Id()));
        }
    }

    private static readonly CatalogWeapon[] CommandoAndSword = [.. JustCommando, new("Energy Sword", null, [44604], ["9"])];
    private static readonly CatalogPose[] TwoPoses = [new("Captain's Pride", 11, "Energy Sword"), new("Wave", 12, null)];
    private static readonly List<int> SwordPose = [11];

    [Test]
    public void ExtraPoses_AreForAModel_FromThePoseList_AndEachWeaponCoatingMustBeOneOfThatWeaponsCoatings()
    {
        var model = new Loadout { Core = "x", Output = "glb", ExtraPoses = [11, 12], WeaponCoatings = new() { ["Energy Sword"] = "9", ["VK78 Commando Rifle"] = "5" } };

        using (Assert.EnterMultipleScope())
        {
            Assert.That(model.Validate(OnlyX, null, CommandoAndSword, TwoPoses), Is.Null);
            Assert.That((model with { Output = "png" }).Validate(OnlyX, null, CommandoAndSword, TwoPoses), Does.Contain("extra poses need output glb"));
            Assert.That((model with { ExtraPoses = [13] }).Validate(OnlyX, null, CommandoAndSword, TwoPoses), Does.Contain("extra poses must be stances from the catalog's poses"));
            Assert.That((model with { ExtraPoses = [.. Enumerable.Range(0, 17)] }).Validate(OnlyX, null, CommandoAndSword, null), Does.Contain("at most 16"));
            Assert.That((model with { ExtraPoses = [14] }).Validate(OnlyX, null, CommandoAndSword, [.. TwoPoses, new("Noble Justice", 14, "M247 HMG")]), Does.Contain("extra poses hold a weapon whose model is not in the data"));
            Assert.That((model with { WeaponCoatings = new() { ["Energy Sword"] = "" } }).Validate(OnlyX, null, CommandoAndSword, TwoPoses), Is.Null, "an empty coating is the default");
            Assert.That((model with { WeaponCoatings = new() { ["Nope"] = "9" } }).Validate(OnlyX, null, CommandoAndSword, TwoPoses), Does.Contain("weapon coatings name a weapon from the catalog"));
            Assert.That((model with { WeaponCoatings = new() { ["Energy Sword"] = "5" } }).Validate(OnlyX, null, CommandoAndSword, TwoPoses), Does.Contain("weapon coatings are each one of that weapon's coatings"));
            Assert.That((model with { WeaponCoatings = null, ExtraPoses = null }).Validate(OnlyX, null, CommandoAndSword, TwoPoses), Is.Null);
        }
    }

    [Test]
    public void ExtraPosesAndTheWeaponCoatings_ChangeTheId_WhateverTheOrder()
    {
        var model = new Loadout { Core = "x", Output = "glb", ExtraPoses = [1, 2], WeaponCoatings = new() { ["A"] = "1", ["B"] = "2" } };

        using (Assert.EnterMultipleScope())
        {
            Assert.That(model.Id(), Is.Not.EqualTo((model with { ExtraPoses = [1] }).Id()));
            Assert.That(model.Id(), Is.EqualTo((model with { ExtraPoses = [2, 1] }).Id()));
            Assert.That(model.Id(), Is.Not.EqualTo((model with { WeaponCoatings = new() { ["A"] = "1" } }).Id()));
            Assert.That(model.Id(), Is.EqualTo((model with { WeaponCoatings = new() { ["B"] = "2", ["A"] = "1" } }).Id()));
            Assert.That(new Loadout { Core = "x", WeaponCoatings = new(), ExtraPoses = [] }.Id(), Is.EqualTo(new Loadout { Core = "x" }.Id()), "empty lists are no extras");
            Assert.That(new Loadout { Core = "x", WeaponCoatings = new() { ["A"] = "1" } }.Id(), Is.EqualTo(new Loadout { Core = "x" }.Id()), "weapon coatings only matter with extra poses");
            Assert.That(model.Id(), Is.EqualTo((model with { WeaponCoatings = new() { ["A"] = "1", ["B"] = "2", ["C"] = "" } }).Id()), "an empty coating is the default");
        }
    }

    [Test]
    public void ASetGivesItsExtraPosesAndTheWeaponCoatingsToItsModelAndItsLightModelOnly()
    {
        var set = new SpartanSetRequest { Core = "x", Stance = 7, ExtraPoses = SwordPose, WeaponCoatings = new() { ["Energy Sword"] = "9" } };

        var items = set.Items().ToDictionary(i => i.Name, i => i.Loadout);

        using (Assert.EnterMultipleScope())
        {
            foreach (var name in new[] { "glb", "glb-lite" })
                Assert.That((items[name].ExtraPoses, items[name].WeaponCoatings), Is.EqualTo((set.ExtraPoses, set.WeaponCoatings)), name);
            foreach (var name in new[] { "stance-body", "stance-head", "neutral-body", "neutral-head" })
                Assert.That((items[name].ExtraPoses, items[name].WeaponCoatings), Is.EqualTo(((List<int>?)null, (Dictionary<string, string>?)null)), name);
            Assert.That(set.Validate(OnlyX, null, CommandoAndSword, TwoPoses), Is.Null);
            Assert.That((set with { WeaponCoatings = new() { ["Nope"] = "1" } }).Validate(OnlyX, null, CommandoAndSword, TwoPoses), Does.Contain("weapon coatings"));
            Assert.That((set with { ExtraPoses = [13] }).Validate(OnlyX, null, CommandoAndSword, TwoPoses), Does.Contain("extra poses"));
        }
    }

    [Test]
    public void ADifferentCoating_ChangesTheId()
    {
        Assert.That(new Loadout { Core = "x", Coating = "1" }.Id(), Is.Not.EqualTo(new Loadout { Core = "x", Coating = "2" }.Id()));
    }

    [Test]
    public void ADifferentFraming_ChangesTheId()
    {
        Assert.That(new Loadout { Core = "x", Framing = "body" }.Id(), Is.Not.EqualTo(new Loadout { Core = "x", Framing = "head" }.Id()));
    }

    [Test]
    public void ADifferentStance_ChangesTheId()
    {
        Assert.That(new Loadout { Core = "x", Stance = 1 }.Id(), Is.Not.EqualTo(new Loadout { Core = "x", Stance = 2 }.Id()));
    }

    [Test]
    public void NoStance_IsTheDefaultStance()
    {
        Assert.That(new Loadout { Core = "x" }.Id(), Is.EqualTo(new Loadout { Core = "x", Stance = null }.Id()));
    }
}

public class BlenderRunnerTests
{
    private string _dir = "";

    [SetUp]
    public void SetUp() => _dir = Directory.CreateDirectory(Path.Combine(Path.GetTempPath(), "isr-run-" + Guid.NewGuid().ToString("N"))).FullName;

    [TearDown]
    public void TearDown() => Directory.Delete(_dir, true);

    [Test]
    public void Blender_runs_the_script_in_the_background_with_the_loadout_and_output()
    {
        var args = BlenderRunner.Arguments("/app/blender/spartan.py", "/w/loadout.json", "/w/out.png");

        Assert.That(string.Join(' ', args),
            Is.EqualTo("-b --factory-startup --python-use-system-env --python /app/blender/spartan.py -- /w/loadout.json /w/out.png"));
    }

    [Test]
    public void Blender_is_given_the_more_pictures_as_name_equals_file_after_the_output()
    {
        var more = new Dictionary<string, string> { ["neutral-head"] = "/w/nh.png", ["head"] = "/w/head.png", ["neutral-body"] = "/w/nb.png" };
        var args = BlenderRunner.Arguments("/app/blender/spartan.py", "/w/loadout.json", "/w/out.png", more);

        Assert.That(string.Join(' ', args),
            Is.EqualTo("-b --factory-startup --python-use-system-env --python /app/blender/spartan.py -- /w/loadout.json /w/out.png head=/w/head.png neutral-body=/w/nb.png neutral-head=/w/nh.png"));
    }

    [Test]
    public async Task BlenderIsToldWhereToKeepImportedCoresAndBakedTextures_UnderTheCache()
    {
        var output = Path.Combine(_dir, "out.png");
        var runner = RunnerFor("for last; do :; done; echo \"$ISR_IMPORT_CACHE $ISR_BAKE_CACHE\" > \"$last\"", cache: Path.Combine(_dir, "cache"));

        await runner.RunAsync(Mark7, output, CancellationToken.None);

        Assert.That((await File.ReadAllTextAsync(output)).Trim(), Is.EqualTo($"{Path.Combine(_dir, "cache", "imports")} {Path.Combine(_dir, "cache", "bakes")}"));
    }

    [Test]
    public async Task BlenderIsToldTheDataVersion_SoItsImportAndBakeKeysChangeWithTheData()
    {
        var data = Directory.CreateDirectory(Path.Combine(_dir, "data")).FullName;
        await File.WriteAllTextAsync(Path.Combine(data, "globals.json"), "{}");
        var output = Path.Combine(_dir, "out.png");
        var runner = RunnerFor("for last; do :; done; echo \"$ISR_DATA_VERSION\" > \"$last\"", data: data);

        await runner.RunAsync(Mark7, output, CancellationToken.None);

        Assert.That((await File.ReadAllTextAsync(output)).Trim(), Is.EqualTo(CacheGeneration.DataVersion(data)).And.Not.Empty);
    }

    [Test]
    public async Task APictureDrawnBeforeBlenderDiesOnAMorePicture_IsStillDone()
    {
        var output = Path.Combine(_dir, "out.png");
        var other = Path.Combine(_dir, "head.png");
        // The picture asked for is drawn (its render phase ends), then Blender dies drawing the head
        var runner = RunnerFor("echo x > \"$8\"; echo \"ISR_PHASE render 1.0\"; echo half > \"${9#head=}\"; exit 137");

        await runner.RunAsync(Mark7, output, Head(other), CancellationToken.None);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(File.Exists(output), Is.True);
            Assert.That(File.Exists(other), Is.False, "a half-drawn other framing is dropped: its own job draws it");
        }
    }

    [Test]
    public async Task APictureBlenderDiesOnBeforeItsRenderEnds_Fails()
    {
        var output = Path.Combine(_dir, "out.png");
        var runner = RunnerFor("echo x > \"$8\"; exit 137");

        await Assert.ThrowsAsync<InvalidOperationException>(() => runner.RunAsync(Mark7, output, Head(Path.Combine(_dir, "head.png")), CancellationToken.None));
    }

    [Test]
    public async Task EachMorePicturesTime_StartsWhenThePictureAskedForIsDrawn()
    {
        var output = Path.Combine(_dir, "out.png");
        var head = Path.Combine(_dir, "head.png");
        // 1.5 s to the picture asked for, 1.5 s more to the head: past the 2 s limit, within it plus the head's own 2 s
        var runner = RunnerFor("sleep 1.5; echo x > \"$8\"; echo \"ISR_PHASE render 1.0\"; sleep 1.5; echo y > \"${9#head=}\"; echo \"ISR_DRAWN head\"", timeoutSeconds: 2);

        await runner.RunAsync(Mark7, output, Head(head), CancellationToken.None);

        Assert.That(File.Exists(head), Is.True);
    }

    [Test]
    public async Task ThePictureAskedFor_HasNoMoreTimeForTheMorePictures()
    {
        var runner = RunnerFor("sleep 2.5; echo x > \"$8\"", timeoutSeconds: 2);

        await Assert.ThrowsAsync<TimeoutException>(() => runner.RunAsync(Mark7, Path.Combine(_dir, "out.png"), Head(Path.Combine(_dir, "head.png")), CancellationToken.None));
    }

    [Test]
    public async Task APictureDrawnBeforeBlenderHangsOnAMorePicture_IsStillDone()
    {
        var output = Path.Combine(_dir, "out.png");
        var head = Path.Combine(_dir, "head.png");
        var runner = RunnerFor("echo x > \"$8\"; echo \"ISR_PHASE render 1.0\"; echo half > \"${9#head=}\"; sleep 10", timeoutSeconds: 1);

        await runner.RunAsync(Mark7, output, Head(head), CancellationToken.None);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(File.Exists(output), Is.True);
            Assert.That(File.Exists(head), Is.False, "the half-drawn head is dropped: its own job draws it");
        }
    }

    [Test]
    public async Task WhenBlenderDiesOnAMorePicture_TheOnesAlreadyDrawnStay()
    {
        var output = Path.Combine(_dir, "out.png");
        var more = new Dictionary<string, string> { ["head"] = Path.Combine(_dir, "head.png"), ["neutral-body"] = Path.Combine(_dir, "nb.png") };
        // Arguments come sorted: $9 the head, ${10} the neutral body
        var runner = RunnerFor("echo x > \"$8\"; echo \"ISR_PHASE render 1.0\"; echo y > \"${9#head=}\"; echo \"ISR_DRAWN head\"; echo half > \"${10#neutral-body=}\"; exit 137");

        await runner.RunAsync(Mark7, output, more, CancellationToken.None);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(File.Exists(more["head"]), Is.True, "drawn before Blender died");
            Assert.That(File.Exists(more["neutral-body"]), Is.False);
        }
    }

    private static Dictionary<string, string> Head(string path) => new() { ["head"] = path };

    [Test]
    public async Task AModelWrittenBeforeBlenderDiesOnItsLightModel_IsStillDone()
    {
        var output = Path.Combine(_dir, "out.glb");
        var lite = Path.Combine(_dir, "lite.glb");
        // The model asked for is written (its export phase ends), then Blender dies making the light model
        var runner = RunnerFor("echo x > \"$8\"; echo \"ISR_PHASE export 1.0\"; echo half > \"${9#lite=}\"; exit 137");

        await runner.RunAsync(Mark7 with { Output = "glb" }, output, new Dictionary<string, string> { ["lite"] = lite }, CancellationToken.None);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(File.Exists(output), Is.True);
            Assert.That(File.Exists(lite), Is.False, "a half-written light model is dropped: its own job makes it");
        }
    }

    [Test]
    public async Task AModelsLightModel_HasItsOwnTime_AndStaysWhenItIsWritten()
    {
        var output = Path.Combine(_dir, "out.glb");
        var lite = Path.Combine(_dir, "lite.glb");
        // 1.5 s to the model, 1.5 s more to the light model: past the 2 s limit, within it plus the light model's own 2 s
        var runner = RunnerFor("sleep 1.5; echo x > \"$8\"; echo \"ISR_PHASE export 1.0\"; sleep 1.5; echo y > \"${9#lite=}\"; echo \"ISR_PHASE lite 1.0\"; echo \"ISR_DRAWN lite\"", timeoutSeconds: 2);

        await runner.RunAsync(Mark7 with { Output = "glb" }, output, new Dictionary<string, string> { ["lite"] = lite }, CancellationToken.None);

        Assert.That(File.Exists(lite), Is.True);
    }

    private BlenderRunner RunnerFor(string script, int timeoutSeconds = 30, string cache = "/cache", string? data = null, string device = RenderDevice.Auto)
    {
        data ??= Directory.CreateDirectory(Path.Combine(_dir, "empty-data")).FullName;
        var path = Path.Combine(_dir, "blender");
        File.WriteAllText(path, "#!/bin/sh\n" + script + "\n");
        File.SetUnixFileMode(path, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);
        var options = Microsoft.Extensions.Options.Options.Create(new RenderOptions
        {
            BlenderPath = path,
            CacheDirectory = cache,
            DataDirectory = data,
            WorkDirectory = Path.Combine(_dir, "work"),
            TimeoutSeconds = timeoutSeconds,
            Device = device,
        });
        return new BlenderRunner(options, new GameData(options));
    }

    // Blender with a graphics driver that kills it: it writes its picture on the CPU alone, and each run's device to a file
    private string DiesOnTheCard => $"for last; do :; done; echo $ISR_DEVICE >> '{Runs}'; [ \"$ISR_DEVICE\" = cpu ] && echo done > \"$last\" && exit 0; echo ISR_GPU starting; exit 139";

    private string Runs => Path.Combine(_dir, "runs.txt");

    // The devices the runs were told to use, in order
    private async Task<string> DevicesOfRuns() => string.Join(' ', await File.ReadAllLinesAsync(Runs));

    [Test]
    public async Task ARunThatDiesOnTheGraphicsCard_IsMadeAgainOnTheCpu()
    {
        var output = Path.Combine(_dir, "out.png");

        await RunnerFor(DiesOnTheCard).RunAsync(Mark7, output, CancellationToken.None);

        var devices = await DevicesOfRuns();
        using (Assert.EnterMultipleScope())
        {
            Assert.That(File.Exists(output), Is.True);
            Assert.That(devices, Is.EqualTo("auto cpu"));
        }
    }

    [Test]
    public async Task ToldToUseTheGraphicsCard_ARunThatDiesOnItFails()
    {
        var runner = RunnerFor(DiesOnTheCard, device: RenderDevice.Gpu);

        Assert.That(async () => await runner.RunAsync(Mark7, Path.Combine(_dir, "out.png"), CancellationToken.None), Throws.InvalidOperationException.With.Message.Contains("139"));
        Assert.That(await DevicesOfRuns(), Is.EqualTo("gpu"));
    }

    [Test]
    public async Task ARunThatFailsWithoutAGraphicsCard_IsNotMadeTwice()
    {
        var runner = RunnerFor($"echo $ISR_DEVICE >> '{Runs}'; echo no such piece; exit 1");

        Assert.That(async () => await runner.RunAsync(Mark7, Path.Combine(_dir, "out.png"), CancellationToken.None), Throws.InvalidOperationException);
        Assert.That(await DevicesOfRuns(), Is.EqualTo("auto"));
    }

    [TestCase(null, "auto")]
    [TestCase("", "auto")]
    [TestCase(" GPU ", "gpu")]
    [TestCase("cpu", "cpu")]
    public void TheDevice_IsReadWithoutCase_AndIsAutoWhenLeftOut(string? value, string device)
        => Assert.That(RenderDevice.Parse(value), Is.EqualTo(device));

    [Test]
    public void ADeviceThatIsNone_IsAnError()
        => Assert.That(() => RenderDevice.Parse("cuda"), Throws.InvalidOperationException.With.Message.Contains("cuda"));

    private static Loadout Mark7 => new() { Core = "Mark VII" };

    [Test]
    public async Task ABlenderThatWritesTheOutput_Succeeds_AndLeavesNoWorkDirectory()
    {
        var output = Path.Combine(_dir, "out.png");
        var runner = RunnerFor("for last; do :; done; echo done > \"$last\"");

        await runner.RunAsync(Mark7, output, CancellationToken.None);

        Assert.That(File.Exists(output), Is.True);
        Assert.That(Directory.GetDirectories(Path.Combine(_dir, "work")), Is.Empty);
    }

    [TestCase("ISR_PHASE bake 12.50", "bake", 12.5)]
    [TestCase("ISR_PHASE import 0.01", "import", 0.01)]
    public void APhaseLine_IsParsed(string line, string phase, double seconds)
    {
        Assert.That(PhaseTiming.TryParse(line, out var p, out var s), Is.True);
        Assert.That((p, s), Is.EqualTo((phase, seconds)));
    }

    [TestCase("")]
    [TestCase("MATS 4 missing []")]
    [TestCase("ISR_PHASE bake")]
    [TestCase("ISR_PHASE bake abc")]
    [TestCase("ISR_PHASE bake -1")]
    [TestCase("ISR_PHASE Bake-Helmet 1")]
    [TestCase("ISR_PHASE bake 1 extra")]
    public void ALineThatIsNotAPhase_IsIgnored(string line)
    {
        Assert.That(PhaseTiming.TryParse(line, out _, out _), Is.False);
    }

    [Test]
    public async Task EachPhaseBlenderReports_IsRecordedByPhaseAndOutput_AndKeptOutOfTheErrorTail()
    {
        var seen = new List<(string Phase, string Output, double Seconds)>();
        using var listener = new System.Diagnostics.Metrics.MeterListener();
        listener.InstrumentPublished = (i, l) => { if (i.Meter.Name == RenderTelemetry.Name && i.Name == "spartan_render.phase_duration") l.EnableMeasurementEvents(i); };
        listener.SetMeasurementEventCallback<double>((_, value, tags, _) =>
        {
            lock (seen) seen.Add((tags.ToArray().Single(t => t.Key == "phase").Value!.ToString()!, tags.ToArray().Single(t => t.Key == "output").Value!.ToString()!, value));
        });
        listener.Start();
        var runner = RunnerFor("echo ISR_PHASE import 1.5; echo ISR_PHASE bake 7; echo not a phase; exit 4");

        var e = await Assert.ThrowsAsync<InvalidOperationException>(() => runner.RunAsync(Mark7 with { Output = "glb" }, Path.Combine(_dir, "out.glb"), CancellationToken.None));

        lock (seen) Assert.That(seen, Is.EquivalentTo(new[] { ("import", "glb", 1.5), ("bake", "glb", 7.0) }));
        Assert.That(e!.Message, Does.Contain("not a phase").And.Not.Contain("ISR_PHASE"));
    }

    [Test]
    public async Task ABlenderThatExitsNonZero_ThrowsWithItsOutput()
    {
        var runner = RunnerFor("echo something broke; exit 3");

        var e = await Assert.ThrowsAsync<InvalidOperationException>(() => runner.RunAsync(Mark7, Path.Combine(_dir, "out.png"), CancellationToken.None));

        Assert.That(e!.Message, Does.Contain("exited with 3").And.Contain("something broke"));
    }

    [Test]
    public async Task ABlenderThatExitsZeroWithoutTheFile_Throws()
    {
        var runner = RunnerFor("exit 0");

        await Assert.ThrowsAsync<InvalidOperationException>(() => runner.RunAsync(Mark7, Path.Combine(_dir, "out.png"), CancellationToken.None));
    }

    [Test]
    public async Task ABlenderThatRunsTooLong_IsKilled_AsATimeout()
    {
        var runner = RunnerFor("exec sleep 30", timeoutSeconds: 1);

        await Assert.ThrowsAsync<TimeoutException>(() => runner.RunAsync(Mark7, Path.Combine(_dir, "out.png"), CancellationToken.None));
    }

    [Test]
    public async Task AShutdown_IsACancellation_NotATimeout()
    {
        var runner = RunnerFor("exec sleep 30");
        using var cts = new CancellationTokenSource(TimeSpan.FromMilliseconds(500));

        await Assert.CatchAsync<OperationCanceledException>(() => runner.RunAsync(Mark7, Path.Combine(_dir, "out.png"), cts.Token));
    }
}
