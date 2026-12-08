using System.Collections.Concurrent;
using System.Net.Http.Json;
using System.Text.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;

namespace InfiniteSpartanRender.Tests;

// A picture draws the waiting pictures of its set it can in one Blender run: its other framing, and an armed picture the
// unarmed neutral pose's
public class MorePicturesTests
{
    // Draws pictures (catalog builds and other runs just write their file); picture run n waits for Gates[n] when held
    private sealed class DrawsBoth : IBlenderRunner
    {
        public readonly TaskCompletionSource[] Gates = [.. Enumerable.Range(0, 4).Select(_ => new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously))];
        public readonly TaskCompletionSource[] Started = [.. Enumerable.Range(0, 4).Select(_ => new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously))];
        public readonly ConcurrentQueue<(string Core, string Framing, IReadOnlyDictionary<string, string>? More)> Runs = new();
        public bool Hold;
        public bool DrawOther = true;

        public Task RunAsync(Loadout loadout, string outputPath, CancellationToken cancellationToken)
            => RunAsync(loadout, outputPath, null, cancellationToken);

        public async Task RunAsync(Loadout loadout, string outputPath, IReadOnlyDictionary<string, string>? morePictures, CancellationToken cancellationToken)
        {
            if (loadout.Output == "png")
            {
                var n = Runs.Count;
                Runs.Enqueue((loadout.Core, loadout.Framing, morePictures));
                Started[n].TrySetResult();
                if (Hold) await Gates[n].Task.WaitAsync(cancellationToken);
            }
            await File.WriteAllTextAsync(outputPath, loadout.Framing, cancellationToken);
            if (DrawOther)
                foreach (var (name, path) in morePictures ?? new Dictionary<string, string>())
                    await File.WriteAllTextAsync(path, $"more {name}", cancellationToken);
        }
    }

    private static readonly string[] BodyOnly = ["body"];
    private static readonly string[] HeadOnly = ["head"];
    private static readonly string[] HeadAndNeutral = ["head", "neutral-body", "neutral-head"];
    private static readonly string[] SetFiles = ["body", "more head", "more neutral-body", "more neutral-head"];
    private static readonly string[] BlockerThenBody = ["Yoroi body", "Mark VII body"];
    private static readonly string[] BlockerBodyThenHead = ["Yoroi body", "Mark VII body", "Mark VII head"];

    private DrawsBoth _runner = null!;
    private string _cache = "";
    private WebApplicationFactory<Program> _factory = null!;
    private HttpClient _client = null!;

    private void Start(int maxConcurrentJobs = 1)
    {
        _runner = new DrawsBoth();
        _cache = Path.Combine(Path.GetTempPath(), "isr-" + Guid.NewGuid().ToString("N"));
        _factory = new WebApplicationFactory<Program>().WithWebHostBuilder(b =>
        {
            b.UseSetting("Render:CacheDirectory", _cache);
            b.UseSetting("Render:WarmImports", "false");
            b.UseSetting("Render:MaxConcurrentJobs", maxConcurrentJobs.ToString(System.Globalization.CultureInfo.InvariantCulture));
            b.ConfigureServices(s => s.Replace(ServiceDescriptor.Singleton<IBlenderRunner>(_runner)));
        });
        _client = _factory.CreateClient();
    }

    [TearDown]
    public void TearDown()
    {
        foreach (var gate in _runner.Gates) gate.TrySetResult();
        _client?.Dispose();
        _factory?.Dispose();
        if (Directory.Exists(_cache)) Directory.Delete(_cache, true);
    }

    private static object Picture(string framing, string core = "Mark VII", int? stance = null) =>
        new { core, coating = "1", output = "png", size = "small", framing, stance };

    private async Task<string> Submit(object body)
    {
        var response = await _client.PostAsJsonAsync("/spartans", body);
        response.EnsureSuccessStatusCode();
        return (await response.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;
    }

    private async Task<string> State(string id) => (await _client.GetFromJsonAsync<JsonElement>($"/spartans/{id}")).GetProperty("state").GetString()!;

    private async Task WaitDone(string id)
    {
        for (var i = 0; i < 100; i++)
        {
            if (await State(id) == "done") return;
            await Task.Delay(50);
        }
        Assert.Fail("render never finished");
    }

    private async Task<string> FileOf(string id) => await _client.GetStringAsync($"/spartans/{id}/file");

    private IEnumerable<string> Drawn() => _runner.Runs.Select(r => $"{r.Core} {r.Framing}");

    // Another Spartan's picture holds the slot while the body and head are queued behind it, as a set's are
    private async Task<(string Body, string Head)> QueueBehindBlocker(string headCore = "Mark VII")
    {
        _runner.Hold = true;
        var blocker = await Submit(Picture("body", core: "Yoroi"));
        await _runner.Started[0].Task.WaitAsync(TimeSpan.FromSeconds(10));
        var body = await Submit(Picture("body"));
        var head = await Submit(Picture("head", core: headCore));
        _runner.Gates[0].SetResult();
        await WaitDone(blocker);
        return (body, head);
    }

    [Test]
    public async Task AHeadWaitingBehindItsBody_IsDrawnInTheBodysRun()
    {
        Start();
        var (body, head) = await QueueBehindBlocker();
        await _runner.Started[1].Task.WaitAsync(TimeSpan.FromSeconds(10));
        var whileDrawn = await State(head);
        _runner.Gates[1].SetResult();
        await WaitDone(body);
        await WaitDone(head);
        var (headFile, bodyFile) = (await FileOf(head), await FileOf(body));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(Drawn(), Is.EqualTo(BlockerThenBody), "the head has no run of its own");
            Assert.That(_runner.Runs.Last().More?.Keys, Is.EquivalentTo(HeadOnly));
            Assert.That(whileDrawn, Is.EqualTo("running"), "the head is drawn with the body");
            Assert.That(headFile, Is.EqualTo("more head"), "the head is the body run's other framing");
            Assert.That(bodyFile, Is.EqualTo("body"));
        }
    }

    [Test]
    public async Task AnArmedBody_DrawsItsHeadAndTheNeutralPosesBodyAndHead_TheWholeSetsPictures()
    {
        Start();
        _runner.Hold = true;
        var blocker = await Submit(Picture("body", core: "Yoroi"));
        await _runner.Started[0].Task.WaitAsync(TimeSpan.FromSeconds(10));
        // A set's pictures, in its order: the stance's body and head, then the neutral pose's
        var ids = new List<string>();
        foreach (var picture in new[] { Picture("body", stance: 241202609), Picture("head", stance: 241202609), Picture("body"), Picture("head") })
            ids.Add(await Submit(picture));
        foreach (var gate in _runner.Gates) gate.TrySetResult();
        await WaitDone(blocker);
        foreach (var id in ids) await WaitDone(id);
        var files = new List<string>();
        foreach (var id in ids) files.Add(await FileOf(id));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(Drawn(), Is.EqualTo(BlockerThenBody), "one run for the set's 4 pictures");
            Assert.That(_runner.Runs.Last().More?.Keys, Is.EquivalentTo(HeadAndNeutral));
            Assert.That(files, Is.EqualTo(SetFiles));
        }
    }

    [Test]
    public async Task AnUnarmedPicture_DrawsOnlyItsOtherFraming()
    {
        Start();
        _runner.Hold = true;
        var blocker = await Submit(Picture("body", core: "Yoroi"));
        await _runner.Started[0].Task.WaitAsync(TimeSpan.FromSeconds(10));
        var neutral = await Submit(Picture("body"));
        var stance = await Submit(Picture("head", stance: 241202609));
        foreach (var gate in _runner.Gates) gate.TrySetResult();
        await WaitDone(neutral);
        await WaitDone(stance);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(_runner.Runs.ElementAt(1).More, Is.Null, "a neutral picture draws no stance: it has no weapon or stance to draw it with");
            Assert.That(await FileOf(stance), Is.EqualTo("head"));
        }
    }

    [Test]
    public async Task ThePictureOfTheNeutralStanceAskedForByItsId_IsUnarmed()
    {
        Start();
        _runner.Hold = true;
        var blocker = await Submit(Picture("body", core: "Yoroi"));
        await _runner.Started[0].Task.WaitAsync(TimeSpan.FromSeconds(10));
        var neutralById = await Submit(Picture("body", stance: SpartanSetRequest.NeutralStance));
        var neutralHead = await Submit(Picture("head"));
        foreach (var gate in _runner.Gates) gate.TrySetResult();
        await WaitDone(neutralById);
        await WaitDone(neutralHead);

        Assert.That(_runner.Runs.ElementAt(1).More, Is.Null, "the neutral stance by its id is the neutral pose: Blender draws no neutral pose after it");
    }

    [Test]
    public async Task APictureWithNothingWaiting_DrawsOnlyItself()
    {
        Start();
        await WaitDone(await Submit(Picture("body")));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(_runner.Runs.Select(r => r.Framing), Is.EqualTo(BodyOnly));
            Assert.That(_runner.Runs.Single().More, Is.Null);
        }
    }

    [Test]
    public async Task AnotherSpartansHead_IsNotTheOtherFraming()
    {
        Start();
        var (body, head) = await QueueBehindBlocker(headCore: "Mark IV");
        foreach (var gate in _runner.Gates) gate.TrySetResult();
        await WaitDone(body);
        await WaitDone(head);

        Assert.That(_runner.Runs.Select(r => r.More), Is.All.Null);
    }

    [Test]
    public async Task WhenBlenderCannotDrawTheOtherFraming_ItsOwnJobDrawsIt()
    {
        Start();
        _runner.DrawOther = false;
        var (body, head) = await QueueBehindBlocker();
        foreach (var gate in _runner.Gates) gate.TrySetResult();
        await WaitDone(body);
        await WaitDone(head);
        var headFile = await FileOf(head);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(Drawn(), Is.EqualTo(BlockerBodyThenHead));
            Assert.That(headFile, Is.EqualTo("head"));
        }
    }

    [Test]
    public async Task WithSeveralJobsAtOnce_NoPictureIsPaired()
    {
        // Two slots: the head could be taken into the other slot while the body's run draws it
        Start(maxConcurrentJobs: 2);
        _runner.Hold = true;
        var body = await Submit(Picture("body"));
        var head = await Submit(Picture("head"));
        foreach (var gate in _runner.Gates) gate.TrySetResult();
        await WaitDone(body);
        await WaitDone(head);

        Assert.That(_runner.Runs.Select(r => r.More), Is.All.Null);
    }
}
