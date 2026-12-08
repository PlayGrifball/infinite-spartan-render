using System.Collections.Concurrent;
using System.Net.Http.Json;
using System.Text.Json;
using Microsoft.AspNetCore.Hosting;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.DependencyInjection.Extensions;

namespace InfiniteSpartanRender.Tests;

// A picture whose other framing (body or head) waits in the queue draws both in one Blender run
public class BothFramingsTests
{
    private sealed class DrawsBoth : IBlenderRunner
    {
        public readonly TaskCompletionSource Gate = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public readonly TaskCompletionSource Started = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public readonly ConcurrentQueue<(string Framing, string? Other)> Runs = new();
        public bool Hold;
        public bool DrawOther = true;

        public Task RunAsync(Loadout loadout, string outputPath, CancellationToken cancellationToken)
            => RunAsync(loadout, outputPath, null, cancellationToken);

        public async Task RunAsync(Loadout loadout, string outputPath, string? otherFramingPath, CancellationToken cancellationToken)
        {
            Runs.Enqueue((loadout.Framing, otherFramingPath));
            Started.TrySetResult();
            if (Hold) await Gate.Task.WaitAsync(cancellationToken);
            await File.WriteAllTextAsync(outputPath, loadout.Framing, cancellationToken);
            if (otherFramingPath is not null && DrawOther)
                await File.WriteAllTextAsync(otherFramingPath, "other", cancellationToken);
        }
    }

    private readonly DrawsBoth _runner = new();
    private string _cache = "";
    private WebApplicationFactory<Program> _factory = null!;
    private HttpClient _client = null!;

    [SetUp]
    public void SetUp()
    {
        _cache = Path.Combine(Path.GetTempPath(), "isr-" + Guid.NewGuid().ToString("N"));
        _factory = new WebApplicationFactory<Program>().WithWebHostBuilder(b =>
        {
            b.UseSetting("Render:CacheDirectory", _cache);
            b.UseSetting("Render:WarmImports", "false");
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

    private static object Picture(string framing, string core = "Mark VII") =>
        new { core, coating = "1", output = "png", size = "small", framing };

    private async Task<string> Submit(object body)
    {
        var response = await _client.PostAsJsonAsync("/spartans", body);
        response.EnsureSuccessStatusCode();
        return (await response.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetString()!;
    }

    private async Task WaitDone(string id)
    {
        for (var i = 0; i < 100; i++)
        {
            if ((await _client.GetFromJsonAsync<JsonElement>($"/spartans/{id}")).GetProperty("state").GetString() == "done") return;
            await Task.Delay(50);
        }
        Assert.Fail("render never finished");
    }

    private async Task<string> FileOf(string id) => await _client.GetStringAsync($"/spartans/{id}/file");

    [Test]
    public async Task AHeadWaitingBehindItsBody_IsDrawnInTheBodysRun()
    {
        _runner.Hold = true;
        var body = await Submit(Picture("body"));
        await _runner.Started.Task.WaitAsync(TimeSpan.FromSeconds(10));
        var head = await Submit(Picture("head"));
        _runner.Gate.SetResult();
        await WaitDone(body);
        await WaitDone(head);

        var (headFile, bodyFile) = (await FileOf(head), await FileOf(body));
        using (Assert.EnterMultipleScope())
        {
            Assert.That(_runner.Runs.Select(r => r.Framing), Is.EqualTo(new[] { "body" }), "one Blender run");
            Assert.That(_runner.Runs.Single().Other, Is.Not.Null);
            Assert.That(headFile, Is.EqualTo("other"), "the head is the body run's other framing");
            Assert.That(bodyFile, Is.EqualTo("body"));
        }
    }

    [Test]
    public async Task APictureWithNothingWaiting_DrawsOnlyItself()
    {
        var body = await Submit(Picture("body"));
        await WaitDone(body);

        Assert.That(_runner.Runs.Single(), Is.EqualTo(("body", (string?)null)));
    }

    [Test]
    public async Task AnotherSpartansHead_IsNotTheOtherFraming()
    {
        _runner.Hold = true;
        var body = await Submit(Picture("body"));
        await _runner.Started.Task.WaitAsync(TimeSpan.FromSeconds(10));
        var head = await Submit(Picture("head", core: "Yoroi"));
        _runner.Gate.SetResult();
        await WaitDone(body);
        await WaitDone(head);

        Assert.That(_runner.Runs.Select(r => r.Other), Is.EqualTo(new string?[] { null, null }));
    }

    [Test]
    public async Task WhenBlenderCannotDrawTheOtherFraming_ItsOwnJobDrawsIt()
    {
        _runner.Hold = true;
        _runner.DrawOther = false;
        var body = await Submit(Picture("body"));
        await _runner.Started.Task.WaitAsync(TimeSpan.FromSeconds(10));
        var head = await Submit(Picture("head"));
        _runner.Gate.SetResult();
        await WaitDone(body);
        await WaitDone(head);

        var headFile = await FileOf(head);
        using (Assert.EnterMultipleScope())
        {
            Assert.That(_runner.Runs.Select(r => r.Framing), Is.EqualTo(new[] { "body", "head" }));
            Assert.That(headFile, Is.EqualTo("head"));
        }
    }
}
