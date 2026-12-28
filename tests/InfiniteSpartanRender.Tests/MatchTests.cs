using System.Formats.Tar;
using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;
using Microsoft.Extensions.Options;

namespace InfiniteSpartanRender.Tests;

// POST /matches: a tar in, a Blender file out
public class MatchTests
{
    private sealed class FakeRunner : IBlenderRunner
    {
        public readonly System.Collections.Concurrent.ConcurrentQueue<(string[] Files, string Blend)> Matches = new();
        public readonly System.Collections.Concurrent.ConcurrentQueue<CourtJob> Courts = new();
        public Task? Gate;
        public Exception? Fail;
        public string? RefuseMap;

        public Task RunAsync(Loadout loadout, string outputPath, CancellationToken cancellationToken) => File.WriteAllTextAsync(outputPath, "spartan", cancellationToken);

        public async Task<CourtCounts> RunCourtAsync(CourtJob court, string outputPath, CancellationToken cancellationToken)
        {
            Courts.Enqueue(court);
            if (RefuseMap is not null) throw new CourtRefusedException(RefuseMap);
            await File.WriteAllTextAsync(outputPath, "the map", cancellationToken);
            return new CourtCounts(3, 2, 1, 1);
        }

        public async Task RunMatchAsync(MatchJob match, string outputPath, CancellationToken cancellationToken)
        {
            Matches.Enqueue(([.. Directory.EnumerateFiles(match.Folder).Select(f => Path.GetFileName(f)!).Order(StringComparer.Ordinal)], await File.ReadAllTextAsync(match.Blend, cancellationToken)));
            if (Gate is not null) await Gate.WaitAsync(cancellationToken);
            if (Fail is not null) throw Fail;
            await File.WriteAllTextAsync(outputPath, "a whole match", cancellationToken);
        }
    }

    private static readonly string[] Files =
    [
        "replay.json", "map.mvar", "lightprobes.blob", "court.glb", "ball.glb", "thruster.glb", "sounds.glb", "clips-hammer.glb", "clips-sword.glb", "clips-ball.glb", "clips-shared.glb",
        "fpclips-hammer.glb", "fpclips-sword.glb", "fpclips-ball.glb", "full-0.glb", "lite-0.glb", "fp-0.glb", "full-12.glb", "lite-12.glb", "fp-12.glb",
    ];

    private string _dir = "";
    private readonly Dictionary<string, string> _settings = [];
    private FakeRunner _runner = new();
    private WebApplicationFactory<Program> _factory = null!;
    private HttpClient _client = null!;

    [SetUp]
    public void SetUp()
    {
        _dir = Path.Combine(Path.GetTempPath(), "isr-match-" + Guid.NewGuid().ToString("N"));
        _runner = new FakeRunner();
        _settings.Clear();
        Directory.CreateDirectory(_dir);
        MachineHas(32000);
        Start();
    }

    private void Start()
    {
        _client?.Dispose();
        _factory?.Dispose();
        _factory = new WebApplicationFactory<Program>().WithWebHostBuilder(b =>
        {
            b.UseSetting("Render:CacheDirectory", Path.Combine(_dir, "cache"));
            b.UseSetting("Render:WorkDirectory", Path.Combine(_dir, "work"));
            b.UseSetting("Render:DataDirectory", Path.Combine(_dir, "data"));
            b.UseSetting("Render:WarmImports", "false");
            b.UseSetting("Render:MemoryInfoPath", MemoryFile);
            b.UseSetting("Render:MatchLooksSeconds", "1");
            foreach (var (name, value) in _settings) b.UseSetting(name, value);
            b.ConfigureServices(s => s.Replace(ServiceDescriptor.Singleton<IBlenderRunner>(_runner)));
        });
        _client = _factory.CreateClient();
    }

    [TearDown]
    public void TearDown()
    {
        _client.Dispose();
        _factory.Dispose();
        if (Directory.Exists(_dir)) Directory.Delete(_dir, true);
    }

    private string MemoryFile => Path.Combine(_dir, "meminfo");

    private void MachineHas(int mb) => File.WriteAllText(MemoryFile, $"MemTotal:       64000000 kB\nMemFree:          100000 kB\nMemAvailable:   {mb * 1024} kB\n");

    private string MatchFolder => Path.Combine(_dir, "cache", "matches");

    private static byte[] Tar(IEnumerable<string> names, string say = "")
    {
        var into = new MemoryStream();
        using (var tar = new TarWriter(into, TarEntryFormat.Pax, leaveOpen: true))
            foreach (var name in names)
                tar.WriteEntry(new PaxTarEntry(TarEntryType.RegularFile, name) { DataStream = new MemoryStream(Encoding.UTF8.GetBytes(name + say)) });
        return into.ToArray();
    }

    private async Task<HttpResponseMessage> Post(byte[] body, string type = "application/x-tar")
    {
        using var content = new ByteArrayContent(body);
        content.Headers.ContentType = new MediaTypeHeaderValue(type);
        return await _client.PostAsync("/matches", content);
    }

    private static async Task<string> IdOf(HttpResponseMessage response) => (await response.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;

    private static async Task<string> ErrorOf(HttpResponseMessage response) => (await response.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("error").GetString()!;

    private async Task<JsonElement> Ended(string id)
    {
        for (var i = 0; i < 400; i++)
        {
            var job = await _client.GetFromJsonAsync<JsonElement>($"/matches/{id}");
            if (job.GetProperty("state").GetString() is "done" or "failed") return job;
            await Task.Delay(20);
        }
        throw new TimeoutException("the match never ended");
    }

    private static async Task Eventually(Func<bool> it)
    {
        for (var i = 0; i < 400 && !it(); i++) await Task.Delay(20);
        Assert.That(it(), Is.True);
    }

    [Test]
    public async Task APostedMatch_IsMadeFromItsFilesAndItsMapsBlenderFile_AndServed()
    {
        var answer = await Post(Tar(Files));
        var id = await IdOf(answer);
        var job = await Ended(id);
        var file = await _client.GetAsync($"/matches/{id}/file");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(answer.StatusCode, Is.EqualTo(HttpStatusCode.Accepted));
            Assert.That(answer.Headers.Location?.ToString(), Is.EqualTo($"/matches/{id}"));
            Assert.That(job.GetProperty("state").GetString(), Is.EqualTo("done"));
            Assert.That(_runner.Matches.Single().Files, Is.EquivalentTo(Files));
            Assert.That(_runner.Matches.Single().Blend, Is.EqualTo("the map"));
            Assert.That(_runner.Courts.Single().Blend, Is.True);
            Assert.That(_runner.Courts.Single().LightProbes, Does.EndWith("lightprobes.blob"));
            Assert.That(await file.Content.ReadAsStringAsync(), Is.EqualTo("a whole match"));
            Assert.That(file.Content.Headers.ContentType?.MediaType, Is.EqualTo("application/x-blender"));
        }
        await Eventually(() => !Directory.EnumerateDirectories(MatchFolder).Any());
    }

    [Test]
    public async Task APartOfTheFile_IsServedForARange()
    {
        var id = await IdOf(await Post(Tar(Files)));
        await Ended(id);
        using var request = new HttpRequestMessage(HttpMethod.Get, $"/matches/{id}/file");
        request.Headers.Range = new RangeHeaderValue(2, 6);

        var part = await _client.SendAsync(request);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(part.StatusCode, Is.EqualTo(HttpStatusCode.PartialContent));
            Assert.That(await part.Content.ReadAsStringAsync(), Is.EqualTo("whole"));
        }
    }

    [Test]
    public async Task TheSameMatchAgain_IsNotMadeAgain_NorAfterARestart_AndAnotherOfTheSameMapReusesTheMapsFile()
    {
        var id = await IdOf(await Post(Tar(Files)));
        await Ended(id);
        Start();

        var again = await IdOf(await Post(Tar(Files.Reverse())));
        // Another replay on the same map: the map's bytes are the same
        var names = Files.Where(f => f is not ("thruster.glb" or "sounds.glb")).ToArray();
        var other = await IdOf(await Post(Tar(names)));
        await Ended(other);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(again, Is.EqualTo(id), "the order of the files is nothing to it");
            Assert.That(other, Is.Not.EqualTo(id));
            Assert.That(_runner.Matches, Has.Count.EqualTo(2));
            Assert.That(_runner.Courts, Has.Count.EqualTo(1));
        }
    }

    [Test]
    public async Task AMatchPostedWhileItIsMade_JoinsTheOneBeingMade()
    {
        var gate = new TaskCompletionSource();
        _runner.Gate = gate.Task;
        var id = await IdOf(await Post(Tar(Files)));
        await Eventually(() => !_runner.Matches.IsEmpty);

        var joined = await Post(Tar(Files));
        var state = (await joined.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("state").GetString();
        gate.SetResult();
        await Ended(id);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(state, Is.EqualTo("running"));
            Assert.That(_runner.Matches, Has.Count.EqualTo(1));
        }
    }

    [Test]
    public async Task MoreMatchesThanMayWait_AreAskedToComeBack()
    {
        _settings["Render:MatchMaxQueued"] = "1";
        Start();
        var gate = new TaskCompletionSource();
        _runner.Gate = gate.Task;
        await Post(Tar(Files));
        await Eventually(() => !_runner.Matches.IsEmpty);
        await Post(Tar(Files, "second"));

        var third = await Post(Tar(Files, "third"));
        gate.SetResult();

        using (Assert.EnterMultipleScope())
        {
            Assert.That(third.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
            Assert.That(third.Headers.RetryAfter?.Delta, Is.EqualTo(TimeSpan.FromMinutes(1)));
        }
    }

    [TestCase("replay.json", "the match lacks replay.json")]
    [TestCase("map.mvar", "the match lacks map.mvar")]
    [TestCase("lightprobes.blob", "the match lacks lightprobes.blob")]
    [TestCase("lite-12.glb", "the match lacks lite-12.glb")]
    public async Task AMatchWithoutAFileItNeeds_IsRefused(string missing, string said)
    {
        var answer = await Post(Tar(Files.Where(f => f != missing)));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(answer.StatusCode, Is.EqualTo(HttpStatusCode.BadRequest));
            Assert.That(await ErrorOf(answer), Is.EqualTo(said));
            Assert.That(Directory.EnumerateDirectories(MatchFolder), Is.Empty, "nothing of it is kept");
        }
    }

    [Test]
    public async Task AMatchWithoutPlayers_IsRefused()
        => Assert.That(await ErrorOf(await Post(Tar(Files.Where(f => !f.Contains("-0.") && !f.Contains("-12."))))), Does.StartWith("the match lacks its players' models"));

    [TestCase("../out.glb")]
    [TestCase("/etc/passwd")]
    [TestCase("full-0.glb/../../x")]
    [TestCase("notes.txt")]
    [TestCase("replay.json")]
    public async Task AFileThatIsNoneOfOurs_OrIsThereTwice_IsRefused_AndNotWritten(string name)
    {
        var answer = await Post(Tar([.. Files, name]));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(answer.StatusCode, Is.EqualTo(HttpStatusCode.BadRequest));
            Assert.That(await ErrorOf(answer), Does.Contain(name));
            Assert.That(Directory.EnumerateFileSystemEntries(MatchFolder), Is.Empty);
        }
    }

    [Test]
    public async Task ALinkInTheTar_IsRefused()
    {
        var into = new MemoryStream();
        await using (var tar = new TarWriter(into, TarEntryFormat.Pax, leaveOpen: true))
            await tar.WriteEntryAsync(new PaxTarEntry(TarEntryType.SymbolicLink, "replay.json") { LinkName = "/etc/passwd" });

        Assert.That((await Post(into.ToArray())).StatusCode, Is.EqualTo(HttpStatusCode.BadRequest));
    }

    [Test]
    public async Task ABodyThatIsNoTar_IsRefused()
    {
        var broken = Tar(Files)[..3000];
        using (Assert.EnterMultipleScope())
        {
            Assert.That(await ErrorOf(await Post(broken)), Is.EqualTo("the body must be a whole tar file"));
            Assert.That((await Post(Tar(Files), "application/json")).StatusCode, Is.EqualTo(HttpStatusCode.UnsupportedMediaType));
        }
    }

    [Test]
    public async Task AMatchLargerThanOneMayBe_IsRefused()
    {
        _settings["Render:MatchMaxBytes"] = "100";
        Start();

        Assert.That(await ErrorOf(await Post(Tar(Files))), Does.StartWith("a match is at most"));
    }

    [Test]
    public async Task AMatchThatFails_SaysOnlyThatItFailed_AndIsMadeAgainWhenPostedAgain()
    {
        _runner.Fail = new InvalidOperationException("a path nobody should see");
        var id = await IdOf(await Post(Tar(Files)));
        var failed = await Ended(id);
        _runner.Fail = null;
        await Eventually(() => !Directory.EnumerateDirectories(MatchFolder).Any());
        await Post(Tar(Files));
        await Eventually(() => File.Exists(Path.Combine(MatchFolder, id + ".blend")));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(failed.GetProperty("state").GetString(), Is.EqualTo("failed"));
            Assert.That(failed.GetProperty("error").GetString(), Is.EqualTo(RenderService.MatchFailureMessage));
        }
    }

    [Test]
    public async Task AMatchWaits_UntilTheMachineHasRoomForIt_AndHoldsNobodyUpMeanwhile()
    {
        MachineHas(5000);
        var id = await IdOf(await Post(Tar(Files)));
        await Task.Delay(1500);
        var waiting = (await _client.GetFromJsonAsync<JsonElement>($"/matches/{id}")).GetProperty("state").GetString();
        var madeMeanwhile = _runner.Matches.Count;
        using var render = await _client.PostAsJsonAsync("/spartans", new { core = "Mark VII" });
        var renderId = await IdOf(render);
        await Eventually(() => Directory.EnumerateFiles(Path.Combine(_dir, "cache"), renderId + "*").Any());
        MachineHas(12000);
        var ended = await Ended(id);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(waiting, Is.EqualTo("queued"));
            Assert.That(madeMeanwhile, Is.Zero);
            Assert.That(ended.GetProperty("state").GetString(), Is.EqualTo("done"));
        }
    }

    [Test]
    public async Task AMatchTheMachineNeverHasRoomFor_IsGivenUp_AndLeavesNothing()
    {
        _settings["Render:MatchWaitsMinutes"] = "0";
        Start();
        MachineHas(5000);
        var failed = await Ended(await IdOf(await Post(Tar(Files))));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(failed.GetProperty("state").GetString(), Is.EqualTo("failed"));
            Assert.That(failed.GetProperty("error").GetString(), Is.EqualTo(MachineMemory.NoRoom));
            Assert.That(_runner.Matches, Is.Empty);
            Assert.That(Directory.EnumerateDirectories(MatchFolder), Is.Empty);
        }
    }

    [TestCase("MemTotal: 5 kB\nMemAvailable:    2048000 kB\n", 2000L)]
    [TestCase("MemTotal: 5 kB\n", null)]
    [TestCase("MemAvailable: lots\n", null)]
    [TestCase(null, null)]
    public void TheMachinesMemory_IsRead_WhereTheSystemSays(string? says, long? mb)
    {
        if (says is null) File.Delete(MemoryFile);
        else File.WriteAllText(MemoryFile, says);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(MachineMemory.AvailableMb(MemoryFile), Is.EqualTo(mb));
            Assert.That(MachineMemory.Below(2001, MemoryFile), Is.EqualTo(mb is not null));
            Assert.That(MachineMemory.Below(0, MemoryFile), Is.False);
        }
    }

    [Test]
    public async Task AMapThatGivesNoFile_SaysWhy()
    {
        _runner.RefuseMap = "The map could not be read.";
        var failed = await Ended(await IdOf(await Post(Tar(Files))));

        Assert.That(failed.GetProperty("error").GetString(), Is.EqualTo("The map could not be read."));
    }

    [Test]
    public async Task FinishedFiles_GoByTheirAge_AndOnlyTheNewestAreKept()
    {
        _settings["Render:MatchMaxKept"] = "2";
        Start();
        Directory.CreateDirectory(MatchFolder);
        var ids = Enumerable.Range(0, 4).Select(i => new string((char)('a' + i), 32)).ToArray();
        for (var i = 0; i < 4; i++)
        {
            await File.WriteAllTextAsync(Path.Combine(MatchFolder, ids[i] + ".blend"), "x");
            File.SetLastWriteTimeUtc(Path.Combine(MatchFolder, ids[i] + ".blend"), DateTime.UtcNow.AddDays(i == 0 ? -8 : -i));
        }
        var service = _factory.Services.GetRequiredService<RenderService>();

        service.Sweep(DateTimeOffset.UtcNow);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(Directory.EnumerateFiles(MatchFolder).Select(Path.GetFileNameWithoutExtension), Is.EquivalentTo(new[] { ids[1], ids[2] }));
            Assert.That((await _client.GetAsync($"/matches/{ids[0]}")).StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
            Assert.That((await _client.GetAsync($"/matches/{ids[0]}/file")).StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
        }
    }

    [Test]
    public async Task WhatWasLeftHalfMade_GoesAtTheNextStart_AndFinishedFilesStay()
    {
        var work = Directory.CreateDirectory(Path.Combine(MatchFolder, "x.work")).FullName;
        await File.WriteAllTextAsync(Path.Combine(MatchFolder, "y.partial.blend"), "half");
        var done = Path.Combine(MatchFolder, new string('a', 32) + ".blend");
        await File.WriteAllTextAsync(done, "whole");
        // (made with another renderer: a finished match is what someone is fetching all the same)
        await File.WriteAllTextAsync(Path.Combine(_dir, "cache", CacheGeneration.MarkerName), """{"Renderer":"another","Data":"another"}""");

        Start();
        await _client.GetAsync("/health/live");
        await Eventually(() => CacheGeneration.Recorded(Path.Combine(_dir, "cache"))?.Renderer != "another");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(Directory.Exists(work), Is.False);
            Assert.That(Directory.EnumerateFiles(MatchFolder), Is.EqualTo(new[] { done }));
        }
    }
}

// The three steps of a match, with shell scripts in the programs' places
[System.Runtime.Versioning.UnsupportedOSPlatform("windows")]
public class MatchRunnerTests
{
    private string _dir = "";

    [SetUp]
    public void SetUp() => _dir = Directory.CreateDirectory(Path.Combine(Path.GetTempPath(), "isr-matchrun-" + Guid.NewGuid().ToString("N"))).FullName;

    [TearDown]
    public void TearDown() => Directory.Delete(_dir, true);

    private string Script(string name, string script)
    {
        var path = Path.Combine(_dir, name);
        File.WriteAllText(path, "#!/bin/sh\n" + script + "\n");
        File.SetUnixFileMode(path, UnixFileMode.UserRead | UnixFileMode.UserWrite | UnixFileMode.UserExecute);
        return path;
    }

    [Test]
    public async Task AMatchIsRecorded_Packed_AndBuiltIntoTheMapsFile()
    {
        var folder = Directory.CreateDirectory(Path.Combine(_dir, "job")).FullName;
        var output = Path.Combine(_dir, "out.blend");
        var told = Path.Combine(_dir, "told.txt");
        var options = Options.Create(new RenderOptions
        {
            NodePath = Script("node", $"echo node \"$@\" >> {told}; echo made > match.json"),
            // The last argument is the rig when the movement is packed, and the file to make when the match is built
            BlenderPath = Script("blender", $"echo blender \"$@\" >> {told}; for last; do :; done; case \"$last\" in *.blend) [ \"$last\" = {output} ] && echo done > \"$last\" || echo made > movement.npz;; esac"),
            MatchScripts = "/theater",
            EkurAssets = "/assets",
            CacheDirectory = Path.Combine(_dir, "cache"),
            WorkDirectory = Path.Combine(_dir, "work"),
            DataDirectory = Directory.CreateDirectory(Path.Combine(_dir, "data")).FullName,
        });

        await new BlenderRunner(options, new GameData(options)).RunMatchAsync(new MatchJob(folder, "/maps/map.blend"), output, CancellationToken.None);

        const string blender = "blender -b --factory-startup --python-use-system-env --enable-autoexec";
        Assert.That(await File.ReadAllLinesAsync(told), Is.EqualTo(new[]
        {
            "node /theater/record.mjs",
            $"{blender} --python-exit-code 3 --python /theater/pack.py -- /assets/purp.blend",
            $"{blender} /maps/map.blend --python-exit-code 3 --python /theater/match.py -- /assets/purp.blend {output}",
        }));
    }

    [Test]
    public async Task AStep_IsStopped_WhenTheMachineRunsLowOnMemory()
    {
        var memory = Path.Combine(_dir, "meminfo");
        await File.WriteAllTextAsync(memory, "MemAvailable: 9000000 kB\n");
        var still = Path.Combine(_dir, "still.txt");
        var options = Options.Create(new RenderOptions
        {
            NodePath = Script("node", $"echo 'MemAvailable: 1000000 kB' > {memory}; sleep 20; echo here > {still}; echo made > match.json"),
            CacheDirectory = Path.Combine(_dir, "cache"),
            WorkDirectory = Path.Combine(_dir, "work"),
            DataDirectory = Directory.CreateDirectory(Path.Combine(_dir, "data")).FullName,
            MemoryInfoPath = memory,
        });
        var began = System.Diagnostics.Stopwatch.GetTimestamp();

        Assert.That(() => new BlenderRunner(options, new GameData(options)).RunMatchAsync(new MatchJob(_dir, "/maps/map.blend"), Path.Combine(_dir, "out.blend"), CancellationToken.None),
            Throws.TypeOf<CourtFailedException>().With.Message.EqualTo(MachineMemory.RanLow));
        using (Assert.EnterMultipleScope())
        {
            Assert.That(System.Diagnostics.Stopwatch.GetElapsedTime(began), Is.LessThan(TimeSpan.FromSeconds(15)));
            Assert.That(File.Exists(still), Is.False);
        }
    }

    [Test]
    public void AStepThatDoesNotWriteWhatItShould_EndsTheMatch()
    {
        var options = Options.Create(new RenderOptions
        {
            NodePath = Script("node", "echo FAILED no model of player 3"),
            BlenderPath = Script("blender", "exit 1"),
            CacheDirectory = Path.Combine(_dir, "cache"),
            WorkDirectory = Path.Combine(_dir, "work"),
            DataDirectory = Directory.CreateDirectory(Path.Combine(_dir, "data")).FullName,
        });

        Assert.That(() => new BlenderRunner(options, new GameData(options)).RunMatchAsync(new MatchJob(_dir, "/maps/map.blend"), Path.Combine(_dir, "out.blend"), CancellationToken.None),
            Throws.InvalidOperationException.With.Message.Contains("no model of player 3"));
    }
}
