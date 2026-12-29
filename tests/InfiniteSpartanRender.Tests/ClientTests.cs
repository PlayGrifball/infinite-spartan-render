using System.Net;
using Microsoft.Extensions.DependencyInjection;
using System.Text;
using System.Text.Json;
using PlayGrifball.InfiniteSpartanRender.Client;
using ClientSetRequest = PlayGrifball.InfiniteSpartanRender.Client.SpartanSetRequest;

namespace InfiniteSpartanRender.Tests;

public class ClientTests
{
    private sealed class Stub(Func<HttpRequestMessage, string?, HttpResponseMessage> answer) : HttpMessageHandler
    {
        public readonly List<(HttpMethod Method, string Path, string? Body)> Requests = new();

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            var body = request.Content is null ? null : await request.Content.ReadAsStringAsync(cancellationToken);
            Requests.Add((request.Method, request.RequestUri!.PathAndQuery, body));
            return answer(request, body);
        }
    }

    private static HttpResponseMessage Reply(HttpStatusCode code, string json) =>
        new(code) { Content = new StringContent(json, Encoding.UTF8, "application/json") };

    private static InfiniteSpartanRenderClient ClientFor(Stub stub) =>
        new(new HttpClient(stub) { BaseAddress = new Uri("http://spartan.test/") });

    [Test]
    public async Task Submit_PostsTheLoadoutAsCamelCaseJson_AndReadsTheJob()
    {
        var stub = new Stub((_, _) => Reply(HttpStatusCode.Accepted, """{"id":"abc","state":"queued","output":"glb"}"""));

        var job = await ClientFor(stub).SubmitAsync(new SpartanLoadout { Core = "Mark VII", Output = "glb", Stance = 7, Armor = { ["helmet"] = "Mk 7" }, Parts = { new SpartanPart(-592012529, 1704860283) } });

        Assert.That(job, Is.EqualTo(new SpartanJob("abc", "queued", "glb")));
        var sent = stub.Requests.Single();
        Assert.That((sent.Method, sent.Path), Is.EqualTo((HttpMethod.Post, "/spartans")));
        var body = JsonDocument.Parse(sent.Body!).RootElement;
        Assert.That(body.GetProperty("core").GetString(), Is.EqualTo("Mark VII"));
        Assert.That(body.GetProperty("output").GetString(), Is.EqualTo("glb"));
        Assert.That(body.GetProperty("stance").GetInt32(), Is.EqualTo(7));
        Assert.That(body.GetProperty("armor").GetProperty("helmet").GetString(), Is.EqualTo("Mk 7"));
        var part = body.GetProperty("parts").EnumerateArray().Single();
        Assert.That((part.GetProperty("region").GetInt32(), part.GetProperty("permutation").GetInt32()), Is.EqualTo((-592012529, 1704860283)));
    }

    [Test]
    public async Task AMatch_IsPostedAsATar_AskedAfter_AndOpenedInParts()
    {
        var stub = new Stub((request, _) => request.RequestUri!.AbsolutePath switch
        {
            "/matches" => Reply(HttpStatusCode.Accepted, """{"id":"m1","state":"queued","error":null}"""),
            "/matches/m1" => Reply(HttpStatusCode.OK, """{"id":"m1","state":"done","error":null}"""),
            "/matches/m1/file" => new HttpResponseMessage(HttpStatusCode.PartialContent) { Content = new StringContent(request.Headers.Range!.ToString()) },
            _ => Reply(HttpStatusCode.NotFound, """{"error":"No such match."}"""),
        });
        var client = ClientFor(stub);

        var posted = await client.SubmitMatchAsync(new MemoryStream(Encoding.UTF8.GetBytes("a tar")));
        var job = await client.GetMatchAsync("m1");
        using var part = await client.OpenMatchFileAsync("m1", new System.Net.Http.Headers.RangeHeaderValue(5, null));

        using (Assert.EnterMultipleScope())
        {
            Assert.That((posted.Id, posted.IsDone, posted.IsFailed), Is.EqualTo(("m1", false, false)));
            Assert.That(stub.Requests[0], Is.EqualTo((HttpMethod.Post, "/matches", "a tar")));
            Assert.That(job?.IsDone, Is.True);
            Assert.That(await part.Content.ReadAsStringAsync(), Is.EqualTo("bytes=5-"));
            Assert.That(await client.GetMatchAsync("gone"), Is.Null);
            Assert.That(() => client.OpenMatchFileAsync("gone"), Throws.TypeOf<SpartanRenderException>().With.Message.EqualTo("No such match."));
        }
    }

    [Test]
    public async Task GetCatalog_ReadsCoresPiecesCoatingsVisorsWeaponsAndPoses()
    {
        var stub = new Stub((_, _) => Reply(HttpStatusCode.OK, """{"cores":[{"name":"Mark VII","regions":[{"kind":"KIT","key":"helmet","region":-5,"pieces":[{"permutation":7,"name":null}]}]}],"coatings":["-1"],"visors":["V"],"pendingCores":["Yoroi"],"weapons":[{"name":"VK78 Commando Rifle","coreType":"WeaponCommando","tags":[-40348340],"coatings":["5"]}],"poses":[{"name":"Captain's Pride","stance":11,"weapon":"Energy Sword"}]}"""));

        var catalog = await ClientFor(stub).GetCatalogAsync();

        var region = catalog.Cores.Single().Regions.Single();
        using (Assert.EnterMultipleScope())
        {
            Assert.That(stub.Requests.Single().Path, Is.EqualTo("/catalog"));
            Assert.That((region.Kind, region.Key, region.Region, region.Pieces.Single()), Is.EqualTo(("KIT", "helmet", -5, new SpartanCatalogPiece(7, null))));
            Assert.That((catalog.Coatings, catalog.Visors, catalog.PendingCores), Is.EqualTo((new[] { "-1" }, new[] { "V" }, new[] { "Yoroi" })));
            var weapon = catalog.Weapons!.Single();
            Assert.That((weapon.Name, weapon.CoreType, weapon.Tags.Single(), weapon.Coatings.Single()), Is.EqualTo(("VK78 Commando Rifle", "WeaponCommando", -40348340, "5")));
            Assert.That(catalog.Poses!.Single(), Is.EqualTo(new SpartanCatalogPose("Captain's Pride", 11, "Energy Sword")));
        }
    }

    private static readonly string[] BodyFields = ["bodyType", "leftArm", "rightArm", "leftLeg", "rightLeg"];

    [Test]
    public async Task ALoadoutsBody_IsSent_AndACoresBodyOptionsAreRead()
    {
        var stub = new Stub((r, _) => r.Method == HttpMethod.Get
            ? Reply(HttpStatusCode.OK, """{"cores":[{"name":"Mark VII","regions":[],"body":{"bodyTypes":["Small","Medium"],"leftArm":["None","Full"],"rightArm":["None"],"leftLeg":["None","Full"],"rightLeg":["None"]}},{"name":"Old","regions":[]}],"coatings":[],"visors":[],"pendingCores":[]}""")
            : Reply(HttpStatusCode.Accepted, """{"id":"abc","state":"queued","output":"png"}"""));
        var client = ClientFor(stub);

        await client.SubmitAsync(new SpartanLoadout { Core = "Mark VII", BodyType = "Small", LeftArm = "Extremity", RightArm = "Half", LeftLeg = "Full", RightLeg = "None" });
        var catalog = await client.GetCatalogAsync();

        var sent = JsonDocument.Parse(stub.Requests[0].Body!).RootElement;
        var body = catalog.Cores[0].Body!;
        using (Assert.EnterMultipleScope())
        {
            Assert.That(string.Join(",", BodyFields.Select(p => sent.GetProperty(p).GetString())), Is.EqualTo("Small,Extremity,Half,Full,None"));
            Assert.That(string.Join("|", new[] { body.BodyTypes, body.LeftArm, body.LeftLeg }.Select(o => string.Join(",", o))), Is.EqualTo("Small,Medium|None,Full|None,Full"));
            Assert.That(catalog.Cores[1].Body, Is.Null, "a service older than body options sends none");
        }
    }

    [Test]
    public async Task ARenderAPersonAskedFor_IsSentWithItsPriority_AndOneNobodyWaitsForWithout()
    {
        var stub = new Stub((_, _) => Reply(HttpStatusCode.Accepted, """{"id":"abc","state":"queued","output":"png","items":[]}"""));
        var client = ClientFor(stub);

        await client.SubmitAsync(new SpartanLoadout { Core = "Mark VII", Priority = SpartanPriority.Asked });
        await client.SubmitSetAsync(new PlayGrifball.InfiniteSpartanRender.Client.SpartanSetRequest { Core = "Mark VII", Stance = 1, Priority = SpartanPriority.Asked });
        await client.SubmitAsync(new SpartanLoadout { Core = "Mark VII" });

        var sent = stub.Requests.Select(r => JsonElement.Parse(r.Body!).GetProperty("priority")).ToList();
        using (Assert.EnterMultipleScope())
        {
            Assert.That(sent.Take(2).Select(p => p.GetString()), Is.All.EqualTo("asked"));
            Assert.That(sent[2].ValueKind, Is.EqualTo(JsonValueKind.Null), "left out is a background render");
            Assert.That(SpartanPriority.Background, Is.EqualTo("background"));
        }
    }

    [Test]
    public async Task ABadLoadout_ThrowsWithTheApisMessage()
    {
        var stub = new Stub((_, _) => Reply(HttpStatusCode.BadRequest, """{"error":"core must be one of: Mark VII"}"""));

        var e = (await Assert.ThrowsAsync<SpartanRenderException>(() => ClientFor(stub).SubmitAsync(new SpartanLoadout { Core = "Nope" })))!;

        Assert.That(e.StatusCode, Is.EqualTo(HttpStatusCode.BadRequest));
        Assert.That(e.Message, Is.EqualTo("core must be one of: Mark VII"));
    }

    [Test]
    public async Task AFullQueue_ThrowsWithTheRetryAfter()
    {
        var stub = new Stub((_, _) =>
        {
            var r = Reply(HttpStatusCode.ServiceUnavailable, """{"error":"The render queue is full; try again later."}""");
            r.Headers.RetryAfter = new System.Net.Http.Headers.RetryConditionHeaderValue(TimeSpan.FromSeconds(60));
            return r;
        });

        var e = (await Assert.ThrowsAsync<SpartanRenderException>(() => ClientFor(stub).SubmitAsync(new SpartanLoadout { Core = "Mark VII" })))!;

        Assert.That(e.StatusCode, Is.EqualTo(HttpStatusCode.ServiceUnavailable));
        Assert.That(e.RetryAfter, Is.EqualTo(TimeSpan.FromSeconds(60)));
    }

    [Test]
    public async Task AnUnknownJob_IsNull()
    {
        var stub = new Stub((_, _) => Reply(HttpStatusCode.NotFound, """{"error":"No such job."}"""));

        Assert.That(await ClientFor(stub).GetJobAsync("gone"), Is.Null);
    }

    [Test]
    public async Task Wait_PollsUntilTheJobIsDone()
    {
        var states = new Queue<string>(["running", "running", "done"]);
        var stub = new Stub((_, _) => Reply(HttpStatusCode.OK, $$"""{"id":"abc","state":"{{states.Dequeue()}}"}"""));

        var job = await ClientFor(stub).WaitAsync(new SpartanJob("abc", "queued"), TimeSpan.FromMilliseconds(1));

        Assert.That(job.IsDone, Is.True);
        Assert.That(stub.Requests, Has.Count.EqualTo(3));
    }

    [Test]
    public async Task Wait_ThrowsWhenTheApiForgotTheJob()
    {
        var stub = new Stub((_, _) => Reply(HttpStatusCode.NotFound, """{"error":"No such job."}"""));

        var e = (await Assert.ThrowsAsync<SpartanRenderException>(() => ClientFor(stub).WaitAsync(new SpartanJob("abc", "queued"), TimeSpan.FromMilliseconds(1))))!;

        Assert.That(e.StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
    }

    [Test]
    public async Task Render_SubmitsWaitsAndDownloadsTheFile()
    {
        var stub = new Stub((r, _) => r.RequestUri!.AbsolutePath switch
        {
            "/spartans" => Reply(HttpStatusCode.Accepted, """{"id":"abc","state":"queued","output":"png"}"""),
            "/spartans/abc" => Reply(HttpStatusCode.OK, """{"id":"abc","state":"done"}"""),
            "/spartans/abc/file" => new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent([1, 2, 3]) },
            _ => new HttpResponseMessage(HttpStatusCode.NotFound),
        });

        var file = await ClientFor(stub).RenderAsync(new SpartanLoadout { Core = "Mark VII" }, TimeSpan.FromMilliseconds(1));

        Assert.That(file, Is.EqualTo(new byte[] { 1, 2, 3 }));
    }

    [Test]
    public async Task Render_ThrowsWhenTheJobFails()
    {
        var stub = new Stub((r, _) => r.Method == HttpMethod.Post
            ? Reply(HttpStatusCode.Accepted, """{"id":"abc","state":"queued","output":"png"}""")
            : Reply(HttpStatusCode.OK, """{"id":"abc","state":"failed","error":"The render failed; ask again."}"""));

        var e = (await Assert.ThrowsAsync<SpartanRenderException>(() => ClientFor(stub).RenderAsync(new SpartanLoadout { Core = "Mark VII" }, TimeSpan.FromMilliseconds(1))))!;

        Assert.That(e.Message, Is.EqualTo("The render failed; ask again."));
    }

    [Test]
    public async Task ASet_IsSubmittedPolledAndItsItemsDownloadedByUrl()
    {
        const string items = """[{"name":"glb","state":"done","output":"glb","url":"/spartans/f1/file"}]""";
        var stub = new Stub((r, _) => r.RequestUri!.AbsolutePath switch
        {
            "/spartan-sets" => Reply(HttpStatusCode.Accepted, $$"""{"id":"s1","state":"running","items":{{items}}}"""),
            "/spartan-sets/s1" => Reply(HttpStatusCode.OK, $$"""{"id":"s1","state":"done","items":{{items}}}"""),
            "/spartans/f1/file" => new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent([9]) },
            _ => new HttpResponseMessage(HttpStatusCode.NotFound),
        });
        var client = ClientFor(stub);

        var set = await client.WaitAsync(await client.SubmitSetAsync(new ClientSetRequest { Core = "Mark VII", Stance = 39388885 }), TimeSpan.FromMilliseconds(1));

        Assert.That(set.IsDone, Is.True);
        Assert.That(await client.GetFileAsync(set.Items[0]), Is.EqualTo(new byte[] { 9 }));
        Assert.That(JsonDocument.Parse(stub.Requests[0].Body!).RootElement.GetProperty("stance").GetInt32(), Is.EqualTo(39388885));
    }

    private static HttpResponseMessage BeingMade(int retryAfterSeconds)
    {
        var response = Reply(HttpStatusCode.ServiceUnavailable, """{"error":"The animations are being made; ask again shortly."}""");
        response.Headers.RetryAfter = new System.Net.Http.Headers.RetryConditionHeaderValue(TimeSpan.FromSeconds(retryAfterSeconds));
        return response;
    }

    [Test]
    public async Task SpartanAnimations_AreAskedForAgainWhileTheApiMakesThem_ThenDownloaded()
    {
        var asked = 0;
        var stub = new Stub((_, _) => ++asked < 3 ? BeingMade(0) : new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent([7, 8]) });

        var file = await ClientFor(stub).GetSpartanAnimationsAsync("hammer");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(file, Is.EqualTo(new byte[] { 7, 8 }));
            Assert.That(stub.Requests.Select(r => (r.Method, r.Path)), Is.EqualTo(Enumerable.Repeat((HttpMethod.Get, "/spartan-animations/hammer"), 3)));
        }
    }

    [Test]
    public async Task TheBall_IsAskedForAgainWhileTheApiMakesIt_ThenDownloaded()
    {
        var asked = 0;
        var stub = new Stub((_, _) => ++asked < 2 ? BeingMade(0) : new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent([3, 4]) });

        var file = await ClientFor(stub).GetBallAsync();

        using (Assert.EnterMultipleScope())
        {
            Assert.That(file, Is.EqualTo(new byte[] { 3, 4 }));
            Assert.That(stub.Requests.Select(r => (r.Method, r.Path)), Is.EqualTo(Enumerable.Repeat((HttpMethod.Get, "/objects/ball"), 2)));
        }
    }

    [Test]
    public async Task TheMedals_AreDownloaded()
    {
        var stub = new Stub((_, _) => new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent([8, 9]) });

        var file = await ClientFor(stub).GetMedalsAsync();

        using (Assert.EnterMultipleScope())
        {
            Assert.That(file, Is.EqualTo(new byte[] { 8, 9 }));
            Assert.That(stub.Requests.Select(r => (r.Method, r.Path)), Is.EqualTo(new[] { (HttpMethod.Get, "/objects/medals") }));
        }
    }

    [Test]
    public async Task TheSounds_AreDownloaded()
    {
        var stub = new Stub((_, _) => new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent([6, 7]) });

        var file = await ClientFor(stub).GetSoundsAsync();

        using (Assert.EnterMultipleScope())
        {
            Assert.That(file, Is.EqualTo(new byte[] { 6, 7 }));
            Assert.That(stub.Requests.Select(r => (r.Method, r.Path)), Is.EqualTo(new[] { (HttpMethod.Get, "/objects/sounds") }));
        }
    }

    [Test]
    public async Task FirstPersonAnimations_AreAskedForAgainWhileTheApiMakesThem_ThenDownloaded()
    {
        var asked = 0;
        var stub = new Stub((_, _) => ++asked < 2 ? BeingMade(0) : new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent([5]) });

        var file = await ClientFor(stub).GetFirstPersonAnimationsAsync("sword");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(file, Is.EqualTo(new byte[] { 5 }));
            Assert.That(stub.Requests.Select(r => (r.Method, r.Path)), Is.EqualTo(Enumerable.Repeat((HttpMethod.Get, "/first-person-animations/sword"), 2)));
        }
    }

    [Test]
    public async Task SpartanAnimations_WithTheCrouchedClips_AreAskedForByTheQuery()
    {
        var stub = new Stub((_, _) => new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent([1]) });

        await ClientFor(stub).GetSpartanAnimationsAsync("sword", crouch: true);

        Assert.That(stub.Requests.Single().Path, Is.EqualTo("/spartan-animations/sword?crouch=true"));
    }

    [Test]
    public async Task SpartanAnimations_StopWaiting_WhenTheApiAsksForLongerThanTheCallerWillWait()
    {
        var stub = new Stub((_, _) => BeingMade(60));

        var e = (await Assert.ThrowsAsync<SpartanRenderException>(() => ClientFor(stub).GetSpartanAnimationsAsync("hammer", wait: TimeSpan.FromSeconds(1))))!;

        using (Assert.EnterMultipleScope())
        {
            Assert.That((e.StatusCode, e.RetryAfter), Is.EqualTo((HttpStatusCode.ServiceUnavailable, (TimeSpan?)TimeSpan.FromSeconds(60))));
            Assert.That(stub.Requests, Has.Count.EqualTo(1));
        }
    }

    [TestCase(HttpStatusCode.NotFound, "No such weapon class; there are: hammer, sword, ball.")]
    [TestCase(HttpStatusCode.ServiceUnavailable, "The data folder has no Spartan animations (anims/spartan_armor), so none can be exported.")]
    [TestCase(HttpStatusCode.InternalServerError, "Making the animations failed; ask again in a minute, and report it if it keeps failing.")]
    public async Task SpartanAnimations_ThatWillNotComeByAskingAgain_ThrowAtOnce(HttpStatusCode code, string message)
    {
        var stub = new Stub((_, _) => Reply(code, JsonSerializer.Serialize(new { error = message })));

        var e = (await Assert.ThrowsAsync<SpartanRenderException>(() => ClientFor(stub).GetSpartanAnimationsAsync("rifle")))!;

        using (Assert.EnterMultipleScope())
        {
            Assert.That((e.StatusCode, e.Message), Is.EqualTo((code, message)));
            Assert.That(stub.Requests, Has.Count.EqualTo(1));
        }
    }

    [Test]
    public async Task ACourtsLightProbes_AreSentAsBase64BesideItsMap()
    {
        var stub = new Stub((_, _) => Reply(HttpStatusCode.Accepted, """{"id":"c1","state":"queued"}"""));

        await ClientFor(stub).SubmitCourtAsync(new ForgeCourtRequest { Map = [1, 2, 3], LightProbes = [4, 5, 6] });

        Assert.That(JsonElement.Parse(stub.Requests[0].Body!).GetProperty("lightProbes").GetString(), Is.EqualTo("BAUG"));
    }

    [Test]
    public async Task ACourt_IsSubmittedWithItsMapAsBase64_PolledAndDownloaded()
    {
        var stub = new Stub((r, _) => r.RequestUri!.AbsolutePath switch
        {
            "/courts" => Reply(HttpStatusCode.Accepted, """{"id":"c1","state":"queued","error":null,"objects":null,"placed":null,"skipped":null,"models":null}"""),
            "/courts/c1" => Reply(HttpStatusCode.OK, """{"id":"c1","state":"done","error":null,"objects":215,"placed":111,"skipped":17,"models":35}"""),
            "/courts/c1/file" => new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent([7, 8]) },
            _ => new HttpResponseMessage(HttpStatusCode.NotFound),
        });
        var client = ClientFor(stub);

        var queued = await client.SubmitCourtAsync(new ForgeCourtRequest { Map = [1, 2, 3], Radius = 20.5, Draco = true });
        var done = await client.WaitAsync(queued, TimeSpan.FromMilliseconds(1));
        var file = await client.GetCourtFileAsync(done.Id);

        var sent = JsonElement.Parse(stub.Requests[0].Body!);
        using (Assert.EnterMultipleScope())
        {
            Assert.That((stub.Requests[0].Method, stub.Requests[0].Path), Is.EqualTo((HttpMethod.Post, "/courts")));
            Assert.That(sent.GetProperty("map").GetString(), Is.EqualTo("AQID"));
            Assert.That(sent.TryGetProperty("lightProbes", out _), Is.False, "nothing is said of light probes the map has not");
            Assert.That((sent.GetProperty("radius").GetDouble(), sent.GetProperty("draco").GetBoolean()), Is.EqualTo((20.5, true)));
            Assert.That(queued, Is.EqualTo(new ForgeCourtJob("c1", "queued")));
            Assert.That(done, Is.EqualTo(new ForgeCourtJob("c1", "done", null, 215, 111, 17, 35)));
            Assert.That((done.IsDone, done.IsFailed), Is.EqualTo((true, false)));
            Assert.That(file, Is.EqualTo(new byte[] { 7, 8 }));
        }
    }

    [Test]
    public async Task ACourt_IsTheWholeMapUnlessARadiusIsSet()
    {
        var stub = new Stub((_, _) => Reply(HttpStatusCode.Accepted, """{"id":"c1","state":"queued"}"""));

        await ClientFor(stub).SubmitCourtAsync(new ForgeCourtRequest { Map = [1] });

        var sent = JsonElement.Parse(stub.Requests.Single().Body!);
        Assert.That((sent.GetProperty("radius").ValueKind, sent.GetProperty("draco").GetBoolean()), Is.EqualTo((JsonValueKind.Null, false)));
    }

    [Test]
    public async Task ACourtTheApiRefusedBefore_ComesBackFailedFromTheSubmit_AndIsNotPolled()
    {
        var reason = "The map has 4000 objects within the radius, more than the 3000 a court may have: ask for a smaller radius.";
        var stub = new Stub((_, _) => Reply(HttpStatusCode.Accepted, $$"""{"id":"c1","state":"failed","error":"{{reason}}"}"""));
        var client = ClientFor(stub);

        var court = await client.WaitAsync(await client.SubmitCourtAsync(new ForgeCourtRequest { Map = [1], Radius = 100 }), TimeSpan.FromMilliseconds(1));

        using (Assert.EnterMultipleScope())
        {
            Assert.That((court.IsFailed, court.Error), Is.EqualTo((true, reason)));
            Assert.That(stub.Requests, Has.Count.EqualTo(1), "the answer is already final");
        }
    }

    [Test]
    public async Task AFailedCourt_CarriesTheApisReason()
    {
        var stub = new Stub((_, _) => Reply(HttpStatusCode.OK, """{"id":"c1","state":"failed","error":"The map file could not be read as a Forge map."}"""));

        var court = await ClientFor(stub).WaitAsync(new ForgeCourtJob("c1", "running"), TimeSpan.FromMilliseconds(1));

        Assert.That((court.IsFailed, court.Error), Is.EqualTo((true, "The map file could not be read as a Forge map.")));
    }

    [Test]
    public async Task AnUnknownCourt_IsNull_AndWaitingOnItThrows()
    {
        var stub = new Stub((_, _) => Reply(HttpStatusCode.NotFound, """{"error":"No such court."}"""));
        var client = ClientFor(stub);

        var e = (await Assert.ThrowsAsync<SpartanRenderException>(() => client.WaitAsync(new ForgeCourtJob("gone", "queued"), TimeSpan.FromMilliseconds(1))))!;

        using (Assert.EnterMultipleScope())
        {
            Assert.That(await client.GetCourtAsync("gone"), Is.Null);
            Assert.That(e.StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
        }
    }

    [Test]
    public async Task ACourtTheApiRefuses_ThrowsWithItsStatusAndMessage()
    {
        var stub = new Stub((_, _) => Reply(HttpStatusCode.RequestEntityTooLarge, """{"error":"map is at most 32 MB"}"""));

        var e = (await Assert.ThrowsAsync<SpartanRenderException>(() => ClientFor(stub).SubmitCourtAsync(new ForgeCourtRequest { Map = [1] })))!;

        Assert.That((e.StatusCode, e.Message), Is.EqualTo((HttpStatusCode.RequestEntityTooLarge, "map is at most 32 MB")));
    }

    [Test]
    public async Task ACourtFileThatIsNotThere_Throws()
    {
        var stub = new Stub((_, _) => new HttpResponseMessage(HttpStatusCode.NotFound));

        var e = (await Assert.ThrowsAsync<SpartanRenderException>(() => ClientFor(stub).GetCourtFileAsync("c1")))!;

        Assert.That(e.StatusCode, Is.EqualTo(HttpStatusCode.NotFound));
    }

    [Test]
    public async Task TheServiceCollectionExtension_BuildsAClientAtTheConfiguredAddress()
    {
        var services = new ServiceCollection();
        services.AddInfiniteSpartanRenderClient(o => o.BaseAddress = new Uri("http://spartan.test/"))
            .ConfigurePrimaryHttpMessageHandler(() => new Stub((_, _) => Reply(HttpStatusCode.NotFound, "{}")));
        using var provider = services.BuildServiceProvider();

        var client = provider.GetRequiredService<InfiniteSpartanRenderClient>();

        Assert.That(await client.GetJobAsync("x"), Is.Null);
    }
}
