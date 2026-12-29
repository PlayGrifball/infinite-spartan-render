using System.Collections.Concurrent;
using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;

namespace InfiniteSpartanRender.Tests;

public class AnimationsTests
{
    private sealed class FakeRunner : IBlenderRunner
    {
        public readonly ConcurrentQueue<AnimationsJob> Asked = new();
        public int Balls;
        // What ran, in order: a render as its output, an export as its job
        public readonly ConcurrentQueue<string> Ran = new();
        public bool Fail;
        public Task? Gate;

        public Task RunAsync(Loadout loadout, string outputPath, CancellationToken cancellationToken)
        {
            Ran.Enqueue($"render {loadout.Output}");
            return File.WriteAllTextAsync(outputPath, "render", cancellationToken);
        }

        public async Task RunAnimationsAsync(AnimationsJob animations, string outputPath, CancellationToken cancellationToken)
        {
            Asked.Enqueue(animations);
            Ran.Enqueue(animations.ToString());
            if (Gate is not null) await Gate.WaitAsync(cancellationToken);
            if (Fail) throw new InvalidOperationException("blender broke");
            await File.WriteAllTextAsync(outputPath, $"{(animations.FirstPerson ? "first-person " : "")}clips of {animations.WeaponClass}{(animations.Crouch ? " crouched" : "")}", cancellationToken);
        }

        public async Task RunObjectAsync(string name, string outputPath, CancellationToken cancellationToken)
        {
            Interlocked.Increment(ref Balls);
            if (Gate is not null) await Gate.WaitAsync(cancellationToken);
            if (Fail) throw new InvalidOperationException("blender broke");
            await File.WriteAllTextAsync(outputPath, $"a {name}", cancellationToken);
        }
    }

    private string _dir = "";
    private string _cache = "";
    private FakeRunner _runner = new();
    private WebApplicationFactory<Program> _factory = null!;
    private HttpClient _client = null!;

    [SetUp]
    public void SetUp()
    {
        _dir = Directory.CreateDirectory(Path.Combine(Path.GetTempPath(), "isr-anim-" + Guid.NewGuid().ToString("N"))).FullName;
        Start(withClips: true);
    }

    private void Start(bool withClips, int maxQueued = 20, bool withForge = true, bool withFirstPerson = true, bool withThruster = true, bool withSounds = false, bool withMedals = false)
    {
        _client?.Dispose();
        _factory?.Dispose();
        _cache = Path.Combine(_dir, "cache-" + Guid.NewGuid().ToString("N"));
        var data = Directory.CreateDirectory(Path.Combine(_dir, "data-" + Guid.NewGuid().ToString("N"))).FullName;
        if (withClips) Directory.CreateDirectory(Path.Combine(data, "anims", "spartan_armor", "base"));
        if (withForge) File.WriteAllText(Path.Combine(data, "forge_objects.json"), "{}");
        if (withFirstPerson) Directory.CreateDirectory(Path.Combine(data, "anims", "spartan_fp", "base"));
        if (withThruster) File.WriteAllText(Path.Combine(Directory.CreateDirectory(Path.Combine(data, "models")).FullName, "1896936491.ekur"), "");
        if (withSounds) File.WriteAllText(Path.Combine(Directory.CreateDirectory(Path.Combine(data, "sounds")).FullName, "replay.glb"), "the sounds");
        if (withMedals) File.WriteAllText(Path.Combine(Directory.CreateDirectory(Path.Combine(data, "medals")).FullName, "medals.glb"), "the medals");
        _runner = new FakeRunner();
        _factory = new WebApplicationFactory<Program>().WithWebHostBuilder(b =>
        {
            b.UseSetting("Render:CacheDirectory", _cache);
            b.UseSetting("Render:DataDirectory", data);
            b.UseSetting("Render:WarmImports", "false");
            b.UseSetting("Render:MaxQueued", maxQueued.ToString(System.Globalization.CultureInfo.InvariantCulture));
            b.ConfigureServices(s => s.Replace(ServiceDescriptor.Singleton<IBlenderRunner>(_runner)));
        });
        _client = _factory.CreateClient();
    }

    [TearDown]
    public void TearDown()
    {
        _client.Dispose();
        _factory.Dispose();
        Directory.Delete(_dir, true);
    }

    // Asks until the answer is no longer "being made"
    private async Task<HttpResponseMessage> Finished(string path)
    {
        for (var i = 0; i < 200; i++)
        {
            var response = await _client.GetAsync(path);
            if (response.StatusCode != HttpStatusCode.ServiceUnavailable) return response;
            response.Dispose();
            await Task.Delay(20);
        }
        throw new TimeoutException($"{path} was never finished");
    }

    private static async Task Until(Func<bool> met)
    {
        for (var i = 0; i < 200 && !met(); i++) await Task.Delay(20);
        Assert.That(met(), Is.True);
    }

    private static async Task<string?> Error(HttpResponseMessage response)
        => (await response.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("error").GetString();

    [Test]
    public async Task TheFirstAsk_IsToldToAskAgain_AndThenTheFileIsServedAsAGlb()
    {
        using var first = await _client.GetAsync("/spartan-animations/hammer");
        using var done = await Finished("/spartan-animations/hammer");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(first.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
            Assert.That(first.Headers.RetryAfter?.Delta, Is.EqualTo(TimeSpan.FromSeconds(5)));
            Assert.That(await Error(first), Does.Contain("being made"));
            Assert.That(done.StatusCode, Is.EqualTo(HttpStatusCode.OK));
            Assert.That(done.Content.Headers.ContentType?.MediaType, Is.EqualTo("model/gltf-binary"));
            Assert.That(done.Content.Headers.ContentDisposition?.FileNameStar ?? done.Content.Headers.ContentDisposition?.FileName, Is.EqualTo("spartan-animations-hammer.glb"));
            Assert.That(await done.Content.ReadAsStringAsync(), Is.EqualTo("clips of hammer"));
            Assert.That(_runner.Asked, Is.EqualTo(new[] { new AnimationsJob("hammer", false) }));
        }
    }

    [Test]
    public async Task TheFile_IsMadeOnce_AndKeptInTheCacheUnderItsScriptAndDataKey()
    {
        using var done = await Finished("/spartan-animations/sword");
        using var again = await _client.GetAsync("/spartan-animations/sword");

        var files = Directory.GetFiles(Path.Combine(_cache, "animations")).Select(Path.GetFileName).ToList();
        using (Assert.EnterMultipleScope())
        {
            Assert.That(again.StatusCode, Is.EqualTo(HttpStatusCode.OK));
            Assert.That(_runner.Asked, Has.Count.EqualTo(1));
            Assert.That(files, Has.Count.EqualTo(1));
            Assert.That(files[0], Does.Match("^sword-[0-9A-F]{12}\\.glb$"));
        }
    }

    [Test]
    public async Task TheCrouchedClips_AreAFileOfTheirOwn()
    {
        using var plain = await Finished("/spartan-animations/ball");
        using var crouched = await Finished("/spartan-animations/ball?crouch=true");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(await plain.Content.ReadAsStringAsync(), Is.EqualTo("clips of ball"));
            Assert.That(await crouched.Content.ReadAsStringAsync(), Is.EqualTo("clips of ball crouched"));
            Assert.That(crouched.Content.Headers.ContentDisposition?.FileNameStar ?? crouched.Content.Headers.ContentDisposition?.FileName, Is.EqualTo("spartan-animations-ball-crouch.glb"));
            Assert.That(_runner.Asked, Is.EquivalentTo(new[] { new AnimationsJob("ball", false), new AnimationsJob("ball", true) }));
            Assert.That(Directory.GetFiles(Path.Combine(_cache, "animations")), Has.Length.EqualTo(2));
        }
    }

    [Test]
    public async Task TheSharedClips_AreAFileOfTheirOwn_WithNoCrouchedSet()
    {
        using var done = await Finished("/spartan-animations/shared?crouch=true");
        using var firstPerson = await _client.GetAsync("/first-person-animations/shared");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(done.StatusCode, Is.EqualTo(HttpStatusCode.OK));
            Assert.That(done.Content.Headers.ContentDisposition?.FileNameStar ?? done.Content.Headers.ContentDisposition?.FileName, Is.EqualTo("spartan-animations-shared.glb"));
            Assert.That(_runner.Asked, Is.EqualTo(new[] { new AnimationsJob("shared", false) }));
            Assert.That(firstPerson.StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
        }
    }

    [TestCase("rifle")]
    [TestCase("Hammer")]
    [TestCase("hammer2")]
    public async Task AnUnknownWeaponClass_IsNotFound_AndNothingIsMade(string weaponClass)
    {
        using var response = await _client.GetAsync($"/spartan-animations/{weaponClass}");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
            Assert.That(await Error(response), Does.Contain("hammer, sword, ball"));
            Assert.That(_runner.Asked, Is.Empty);
        }
    }

    [Test]
    public async Task WithoutTheClipsInTheDataFolder_TheAnswerIsUnavailable_AndNothingIsMade()
    {
        Start(withClips: false);

        using var response = await _client.GetAsync("/spartan-animations/hammer");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
            Assert.That(response.Headers.RetryAfter, Is.Null);
            Assert.That(await Error(response), Does.Contain("no Spartan animations"));
            Assert.That(_runner.Asked, Is.Empty);
        }
    }

    [Test]
    public async Task AsksWhileTheFileIsBeingMade_JoinTheOneRun()
    {
        var gate = new TaskCompletionSource();
        _runner.Gate = gate.Task;

        using var first = await _client.GetAsync("/spartan-animations/hammer");
        await Until(() => !_runner.Asked.IsEmpty);
        using var second = await _client.GetAsync("/spartan-animations/hammer");
        gate.SetResult();
        using var done = await Finished("/spartan-animations/hammer");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(second.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
            Assert.That(second.Headers.RetryAfter?.Delta, Is.EqualTo(TimeSpan.FromSeconds(5)));
            Assert.That(done.StatusCode, Is.EqualTo(HttpStatusCode.OK));
            Assert.That(_runner.Asked, Has.Count.EqualTo(1));
        }
    }

    [Test]
    public async Task AFailedRun_IsAnsweredAsAnError_AndNotRunAgainAtOnce()
    {
        _runner.Fail = true;

        using var failed = await Finished("/spartan-animations/hammer");
        using var again = await _client.GetAsync("/spartan-animations/hammer");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(failed.StatusCode, Is.EqualTo(HttpStatusCode.InternalServerError));
            Assert.That(await Error(failed), Is.EqualTo(RenderService.AnimationsFailureMessage));
            Assert.That(again.StatusCode, Is.EqualTo(HttpStatusCode.InternalServerError));
            Assert.That(_runner.Asked, Has.Count.EqualTo(1));
            Assert.That(Directory.GetFiles(Path.Combine(_cache, "animations")), Is.Empty);
        }
    }

    [Test]
    public async Task AFullQueue_IsAnsweredUnavailable_WithAMinuteToWait()
    {
        Start(withClips: true, maxQueued: 1);
        var gate = new TaskCompletionSource();
        _runner.Gate = gate.Task;

        // The hammer's run holds the slot, the sword's waits in the queue of one, the ball's finds it full
        using var running = await _client.GetAsync("/spartan-animations/hammer");
        await Until(() => !_runner.Asked.IsEmpty);
        using var waiting = await _client.GetAsync("/spartan-animations/sword");
        using var refused = await _client.GetAsync("/spartan-animations/ball");
        gate.SetResult();
        using var ball = await Finished("/spartan-animations/ball");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(waiting.Headers.RetryAfter?.Delta, Is.EqualTo(TimeSpan.FromSeconds(5)));
            Assert.That(refused.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
            Assert.That(refused.Headers.RetryAfter?.Delta, Is.EqualTo(TimeSpan.FromSeconds(60)));
            Assert.That(await Error(refused), Does.Contain("queue is full"));
            // Refused, not remembered: asked again once there is room, it is made
            Assert.That(ball.StatusCode, Is.EqualTo(HttpStatusCode.OK));
        }
    }

    [Test]
    public async Task ARenderAndAnAnimationExport_ShareTheOneSlot()
    {
        var gate = new TaskCompletionSource();
        _runner.Gate = gate.Task;

        using var animations = await _client.GetAsync("/spartan-animations/hammer");
        await Until(() => !_runner.Asked.IsEmpty);
        using var posted = await _client.PostAsJsonAsync("/spartans", new { core = "Mark VII", output = "png" });
        var id = (await posted.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString();
        await Task.Delay(100);
        var whileExporting = (await _client.GetFromJsonAsync<JsonElement>($"/spartans/{id}")).GetProperty("state").GetString();
        gate.SetResult();
        using var done = await Finished("/spartan-animations/hammer");

        Assert.That(whileExporting, Is.EqualTo("queued"));
    }

    [Test]
    public async Task TheBall_IsMadeOnce_ServedAsAGlb_AndKeptInItsOwnFolderUnderItsScriptAndDataKey()
    {
        using var first = await _client.GetAsync("/objects/ball");
        using var done = await Finished("/objects/ball");
        using var again = await _client.GetAsync("/objects/ball");

        var files = Directory.GetFiles(Path.Combine(_cache, "objects")).Select(Path.GetFileName).ToList();
        using (Assert.EnterMultipleScope())
        {
            Assert.That(first.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
            Assert.That(first.Headers.RetryAfter?.Delta, Is.EqualTo(TimeSpan.FromSeconds(5)));
            Assert.That(await Error(first), Does.Contain("being made"));
            Assert.That(done.StatusCode, Is.EqualTo(HttpStatusCode.OK));
            Assert.That(done.Content.Headers.ContentType?.MediaType, Is.EqualTo("model/gltf-binary"));
            Assert.That(done.Content.Headers.ContentDisposition?.FileNameStar ?? done.Content.Headers.ContentDisposition?.FileName, Is.EqualTo("ball.glb"));
            Assert.That(await done.Content.ReadAsStringAsync(), Is.EqualTo("a ball"));
            Assert.That(again.StatusCode, Is.EqualTo(HttpStatusCode.OK));
            Assert.That(_runner.Balls, Is.EqualTo(1));
            Assert.That(_runner.Asked, Is.Empty, "no animation export");
            Assert.That(files, Has.Count.EqualTo(1));
            Assert.That(files[0], Does.Match("^object-ball-[0-9A-F]{12}\\.glb$"));
        }
    }

    [Test]
    public async Task WithoutForgeDataInTheDataFolder_TheBallIsUnavailable_AndNothingIsMade()
    {
        Start(withClips: true, withForge: false);

        using var response = await _client.GetAsync("/objects/ball");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
            Assert.That(response.Headers.RetryAfter, Is.Null);
            Assert.That(await Error(response), Does.Contain("forge_objects.json"));
            Assert.That(_runner.Balls, Is.Zero);
        }
    }

    [Test]
    public async Task TheThruster_IsAnObjectLikeTheBall_WithAFileOfItsOwn()
    {
        using var ball = await Finished("/objects/ball");
        using var done = await Finished("/objects/thruster");

        var files = Directory.GetFiles(Path.Combine(_cache, "objects")).Select(Path.GetFileName).Order().ToList();
        using (Assert.EnterMultipleScope())
        {
            Assert.That(done.StatusCode, Is.EqualTo(HttpStatusCode.OK));
            Assert.That(done.Content.Headers.ContentDisposition?.FileNameStar ?? done.Content.Headers.ContentDisposition?.FileName, Is.EqualTo("thruster.glb"));
            Assert.That(await done.Content.ReadAsStringAsync(), Is.EqualTo("a thruster"));
            Assert.That(await ball.Content.ReadAsStringAsync(), Is.EqualTo("a ball"));
            Assert.That(files, Has.Count.EqualTo(2));
            Assert.That(files[1], Does.Match("^object-thruster-[0-9A-F]{12}\\.glb$"));
        }
    }

    [Test]
    public async Task WithoutTheThrustersModelInTheDataFolder_ItIsUnavailable()
    {
        Start(withClips: true, withThruster: false);

        using var response = await _client.GetAsync("/objects/thruster");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
            Assert.That(response.Headers.RetryAfter, Is.Null);
            Assert.That(await Error(response), Does.Contain("1896936491.ekur"));
            Assert.That(_runner.Balls, Is.Zero);
        }
    }

    [Test]
    public async Task TheSounds_AreTheDataFoldersOwnFile_AnsweredWithoutARun()
    {
        Start(withClips: true, withSounds: true);

        using var response = await _client.GetAsync("/objects/sounds");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.OK));
            Assert.That(response.Content.Headers.ContentType?.MediaType, Is.EqualTo("model/gltf-binary"));
            Assert.That(await response.Content.ReadAsStringAsync(), Is.EqualTo("the sounds"));
            Assert.That(_runner.Balls, Is.Zero);
        }
    }

    [Test]
    public async Task TheMedals_AreTheDataFoldersOwnFile_AndUnavailableWithoutIt()
    {
        using var none = await _client.GetAsync("/objects/medals");
        var said = await Error(none);
        Start(withClips: true, withMedals: true);

        using var response = await _client.GetAsync("/objects/medals");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(none.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
            Assert.That(said, Does.Contain("medals/medals.glb"));
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.OK));
            Assert.That(response.Content.Headers.ContentType?.MediaType, Is.EqualTo("model/gltf-binary"));
            Assert.That(await response.Content.ReadAsStringAsync(), Is.EqualTo("the medals"));
            Assert.That(_runner.Balls, Is.Zero);
        }
    }

    [Test]
    public async Task WithoutSoundsInTheDataFolder_TheyAreUnavailable()
    {
        using var response = await _client.GetAsync("/objects/sounds");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
            Assert.That(response.Headers.RetryAfter, Is.Null);
            Assert.That(await Error(response), Does.Contain("sounds/replay.glb"));
        }
    }

    [Test]
    public async Task AsksWhileTheBallIsBeingMade_JoinTheOneRun_AndAFailedRunIsAnsweredAsAnError()
    {
        var gate = new TaskCompletionSource();
        _runner.Gate = gate.Task;
        _runner.Fail = true;

        using var first = await _client.GetAsync("/objects/ball");
        await Until(() => _runner.Balls > 0);
        using var second = await _client.GetAsync("/objects/ball");
        gate.SetResult();
        using var failed = await Finished("/objects/ball");
        using var again = await _client.GetAsync("/objects/ball");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(second.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
            Assert.That(failed.StatusCode, Is.EqualTo(HttpStatusCode.InternalServerError));
            Assert.That(await Error(failed), Is.EqualTo(RenderService.ObjectFailureMessage(RenderService.BallObject)));
            Assert.That(again.StatusCode, Is.EqualTo(HttpStatusCode.InternalServerError));
            Assert.That(_runner.Balls, Is.EqualTo(1));
            Assert.That(Directory.GetFiles(Path.Combine(_cache, "objects")), Is.Empty);
        }
    }

    [Test]
    public async Task TheBallWaitsInTheSameQueueAsTheAnimationFiles_WhichCanFillIt()
    {
        Start(withClips: true, maxQueued: 1);
        var gate = new TaskCompletionSource();
        _runner.Gate = gate.Task;

        using var running = await _client.GetAsync("/spartan-animations/hammer");
        await Until(() => !_runner.Asked.IsEmpty);
        using var waiting = await _client.GetAsync("/spartan-animations/sword");
        using var refused = await _client.GetAsync("/objects/ball");
        gate.SetResult();
        using var done = await Finished("/objects/ball");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(refused.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
            Assert.That(refused.Headers.RetryAfter?.Delta, Is.EqualTo(TimeSpan.FromSeconds(60)));
            Assert.That(done.StatusCode, Is.EqualTo(HttpStatusCode.OK));
        }
    }

    [Test]
    public void ARunnerThatExportsNoObject_SaysSo()
    {
        IBlenderRunner runner = new RendersOnly();

        Assert.That(() => runner.RunObjectAsync("thruster", "out.glb", CancellationToken.None), Throws.TypeOf<NotSupportedException>().With.Message.Contains("thruster"));
    }

    [Test]
    public async Task Blender_RunsTheCourtScript_ToldToExportOneObjectAlone([Values("ball", "thruster")] string name)
    {
        var blender = Path.Combine(_dir, "blender");
        await File.WriteAllTextAsync(blender, "#!/bin/sh\nfor last; do :; done\necho \"$5\" > \"$last\"\ncat \"$7\" >> \"$last\"\n");
#pragma warning disable CA1416 // The stand-in Blender is a shell script: these tests run on Linux only, as the service does
        File.SetUnixFileMode(blender, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);
#pragma warning restore CA1416
        var options = Microsoft.Extensions.Options.Options.Create(new RenderOptions
        {
            BlenderPath = blender,
            CourtScriptPath = "/scripts/court.py",
            DataDirectory = Directory.CreateDirectory(Path.Combine(_dir, "empty")).FullName,
            WorkDirectory = Path.Combine(_dir, "work"),
        });
        var output = Path.Combine(_dir, name + ".glb");

        await new BlenderRunner(options, new GameData(options)).RunObjectAsync(name, output, CancellationToken.None);

        var lines = await File.ReadAllLinesAsync(output);
        using (Assert.EnterMultipleScope())
        {
            Assert.That(lines[0], Is.EqualTo("/scripts/court.py"));
            Assert.That(lines[1], Is.EqualTo($$"""{"Object":"{{name}}"}"""));
            Assert.That(Directory.GetDirectories(Path.Combine(_dir, "work")), Is.Empty);
        }
    }

    [Test]
    public async Task TheFirstPersonClips_AreAFileOfTheirOwn_MadeOnceAndServedAsAGlb()
    {
        using var first = await _client.GetAsync("/first-person-animations/hammer");
        using var done = await Finished("/first-person-animations/hammer");
        using var thirdPerson = await Finished("/spartan-animations/hammer");
        using var again = await _client.GetAsync("/first-person-animations/hammer");

        var files = Directory.GetFiles(Path.Combine(_cache, "animations")).Select(Path.GetFileName).Order().ToList();
        using (Assert.EnterMultipleScope())
        {
            Assert.That(first.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
            Assert.That(first.Headers.RetryAfter?.Delta, Is.EqualTo(TimeSpan.FromSeconds(5)));
            Assert.That(done.StatusCode, Is.EqualTo(HttpStatusCode.OK));
            Assert.That(done.Content.Headers.ContentType?.MediaType, Is.EqualTo("model/gltf-binary"));
            Assert.That(done.Content.Headers.ContentDisposition?.FileNameStar ?? done.Content.Headers.ContentDisposition?.FileName, Is.EqualTo("first-person-animations-hammer.glb"));
            Assert.That(await done.Content.ReadAsStringAsync(), Is.EqualTo("first-person clips of hammer"));
            Assert.That(await thirdPerson.Content.ReadAsStringAsync(), Is.EqualTo("clips of hammer"));
            Assert.That(again.StatusCode, Is.EqualTo(HttpStatusCode.OK));
            Assert.That(_runner.Asked, Is.EquivalentTo(new[] { new AnimationsJob("hammer", false, FirstPerson: true), new AnimationsJob("hammer", false) }));
            Assert.That(files, Has.Count.EqualTo(2));
            Assert.That(files[0], Does.Match("^fp-hammer-[0-9A-F]{12}\\.glb$"));
        }
    }

    [TestCase("rifle")]
    [TestCase("Sword")]
    public async Task AnUnknownWeaponClass_HasNoFirstPersonClips(string weaponClass)
    {
        using var response = await _client.GetAsync($"/first-person-animations/{weaponClass}");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
            Assert.That(await Error(response), Does.Contain("hammer, sword, ball"));
            Assert.That(_runner.Asked, Is.Empty);
        }
    }

    [Test]
    public async Task WithoutTheFirstPersonClipsInTheDataFolder_TheAnswerIsUnavailable_AndNothingIsMade()
    {
        Start(withClips: true, withFirstPerson: false);

        using var response = await _client.GetAsync("/first-person-animations/ball");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
            Assert.That(response.Headers.RetryAfter, Is.Null);
            Assert.That(await Error(response), Does.Contain("no first-person animations"));
            Assert.That(_runner.Asked, Is.Empty);
        }
    }

    [Test]
    public async Task AFirstPersonExport_IsTakenBeforeARenderAPersonAskedFor()
    {
        var gate = new TaskCompletionSource();
        _runner.Gate = gate.Task;

        // The sword's clips hold the slot; an asked render waits, then the first-person clips are asked for
        using var holding = await _client.GetAsync("/spartan-animations/sword");
        await Until(() => !_runner.Asked.IsEmpty);
        using var posted = await _client.PostAsJsonAsync("/spartans", new { core = "Mark VII", output = "png", priority = "asked" });
        using var firstPerson = await _client.GetAsync("/first-person-animations/sword");
        gate.SetResult();
        using var done = await Finished("/first-person-animations/sword");
        await Until(() => _runner.Ran.Count == 3);

        Assert.That(_runner.Ran, Is.EqualTo(new[]
        {
            new AnimationsJob("sword", false).ToString(),
            new AnimationsJob("sword", false, FirstPerson: true).ToString(),
            "render png",
        }));
    }
    [Test]
    public void ARunnerThatExportsNoAnimations_SaysSo()
    {
        IBlenderRunner runner = new RendersOnly();

        Assert.That(() => runner.RunAnimationsAsync(new AnimationsJob("hammer", false), "out.glb", CancellationToken.None),
            Throws.TypeOf<NotSupportedException>());
    }

    private sealed class RendersOnly : IBlenderRunner
    {
        public Task RunAsync(Loadout loadout, string outputPath, CancellationToken cancellationToken) => Task.CompletedTask;
    }

    [Test]
    public async Task Blender_RunsTheAnimationScript_WithTheJobAsAFile()
    {
        var blender = Path.Combine(_dir, "blender");
        // Writes the script's path and the job file's contents to the output (the last argument)
        await File.WriteAllTextAsync(blender, "#!/bin/sh\nfor last; do :; done\necho \"$5\" > \"$last\"\ncat \"$7\" >> \"$last\"\n");
#pragma warning disable CA1416 // The stand-in Blender is a shell script: these tests run on Linux only, as the service does
        File.SetUnixFileMode(blender, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);
#pragma warning restore CA1416
        var options = Microsoft.Extensions.Options.Options.Create(new RenderOptions
        {
            BlenderPath = blender,
            AnimationsScriptPath = "/scripts/gameplay.py",
            DataDirectory = Directory.CreateDirectory(Path.Combine(_dir, "empty")).FullName,
            WorkDirectory = Path.Combine(_dir, "work"),
        });
        var output = Path.Combine(_dir, "out.glb");

        var runner = new BlenderRunner(options, new GameData(options));
        await runner.RunAnimationsAsync(new AnimationsJob("sword", true), output, CancellationToken.None);
        var lines = await File.ReadAllLinesAsync(output);
        await runner.RunAnimationsAsync(new AnimationsJob("ball", false, FirstPerson: true), output, CancellationToken.None);
        var firstPerson = await File.ReadAllLinesAsync(output);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(lines[0], Is.EqualTo("/scripts/gameplay.py"));
            // The third-person job as before: no FirstPerson in it
            Assert.That(lines[1], Is.EqualTo("""{"WeaponClass":"sword","Crouch":true}"""));
            Assert.That(firstPerson[1], Is.EqualTo("""{"WeaponClass":"ball","Crouch":false,"FirstPerson":true}"""));
            Assert.That(Directory.GetDirectories(Path.Combine(_dir, "work")), Is.Empty);
        }
    }
}
