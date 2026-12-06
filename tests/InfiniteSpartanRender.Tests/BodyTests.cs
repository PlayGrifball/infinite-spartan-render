namespace InfiniteSpartanRender.Tests;

public class BodyTests
{
    private string _file = "";

    [SetUp]
    public void SetUp() => _file = Path.Combine(Path.GetTempPath(), $"isr-bodies-{Guid.NewGuid():N}.json");

    [TearDown]
    public void TearDown() => File.Delete(_file);

    private const string Bodies = """
        [
          {"core":"A","bodyTypes":{"Small":[[1,2]],"Large":[[1,3]]},"leftArm":{"Extremity":[[5,6]],"Full":[[5,7]]},"rightArm":{"Half":[[8,9]]},"leftLeg":{"Full":[[4,4]]},"rightLeg":{}},
          {"core":"B","bodyTypes":{},"leftArm":{"Full":[]}}
        ]
        """;

    [Test]
    public void ACoresOptions_AreTheDefaultThenTheOnesItsThemeGivesPiecesFor_InThePickersOrder()
    {
        File.WriteAllText(_file, Bodies);

        var bodies = Body.Read(_file);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(Joined(bodies["A"].BodyTypes), Is.EqualTo("Small,Medium,Large"));
            Assert.That(Joined(bodies["A"].LeftArm), Is.EqualTo("None,Extremity,Full"));
            Assert.That(Joined(bodies["A"].RightArm), Is.EqualTo("None,Half"));
            Assert.That(Joined(bodies["A"].LeftLeg), Is.EqualTo("None,Full"));
            Assert.That(Joined(bodies["A"].RightLeg), Is.EqualTo("None"));
            Assert.That(bodies["B"], Is.EqualTo(CatalogBody.Default).Using<CatalogBody>(Same), "an option with no pieces is not offered");
        }
    }

    [Test]
    public void AMissingOrBrokenFile_OffersEveryCoreTheDefaultBodyOnly()
    {
        Assert.That(Body.Read(_file), Is.Empty);
        File.WriteAllText(_file, "{not json");
        Assert.That(Body.Read(_file), Is.Empty);
    }

    [Test]
    public void TheShippedTable_GivesEveryCoreProsthetics_AndBodyTypesToTheSixThatHaveThem()
    {
        var root = new DirectoryInfo(TestContext.CurrentContext.TestDirectory);
        while (root is not null && !File.Exists(Path.Combine(root.FullName, "InfiniteSpartanRender.slnx"))) root = root.Parent;
        var bodies = Body.Read(Path.Combine(root!.FullName, "blender", "bodies.json"));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(bodies.Keys, Is.EquivalentTo(new RenderOptions().Cores));
            foreach (var (core, body) in bodies)
            {
                Assert.That(body.LeftArm, Is.EqualTo(Body.Arms), core);
                Assert.That(body.RightArm, Is.EqualTo(Body.Arms), core);
                Assert.That(body.LeftLeg, Is.EqualTo(Body.Legs), core);
                Assert.That(body.RightLeg, Is.EqualTo(Body.Legs), core);
                var sized = core is not ("Yoroi" or "Eaglestrike" or "Chimera");
                Assert.That(Joined(body.BodyTypes), Is.EqualTo(sized ? "Small,Medium,Large" : "Medium"), core);
            }
        }
    }

    [Test]
    public void ALoadoutKeeps_OnlyTheBodyOptionsTheCoreHas_AndNoDefaults()
    {
        File.WriteAllText(_file, Bodies);
        var a = Body.Read(_file)["A"];
        var loadout = new Loadout { Core = "A", BodyType = "Large", LeftArm = "Half", RightArm = "Half", LeftLeg = "None", RightLeg = "Full" };

        var kept = loadout.WithBodyOf(a);

        using (Assert.EnterMultipleScope())
        {
            Assert.That((kept.BodyType, kept.LeftArm, kept.RightArm, kept.LeftLeg, kept.RightLeg), Is.EqualTo(("Large", (string?)null, "Half", (string?)null, (string?)null)));
            Assert.That((loadout with { BodyType = "Medium" }).WithBodyOf(a).BodyType, Is.Null, "Medium is the default");
            Assert.That(loadout.WithBodyOf(CatalogBody.Default).Id(), Is.EqualTo(new Loadout { Core = "A" }.Id()), "a body the core cannot show is the default render");
        }
    }

    [TestCase("Huge", null, null)]
    [TestCase(null, "Leg", null)]
    [TestCase(null, null, "Half")]
    [TestCase("small", null, null)]
    public void ABodyOptionThatIsNotHalos_IsRefused(string? bodyType, string? arm, string? leg)
    {
        var loadout = new Loadout { Core = "Mark VII", BodyType = bodyType, RightArm = arm, LeftLeg = leg };

        Assert.That(loadout.Validate(["Mark VII"]), Is.Not.Null);
    }

    [Test]
    public void HalosBodyOptions_AreAccepted_AndChangeTheId()
    {
        var loadout = new Loadout { Core = "Mark VII", BodyType = "Small", LeftArm = "Extremity", RightArm = "Full", LeftLeg = "Full", RightLeg = "None" };

        using (Assert.EnterMultipleScope())
        {
            Assert.That(loadout.Validate(["Mark VII"]), Is.Null);
            Assert.That(loadout.Id(), Is.Not.EqualTo((loadout with { LeftArm = "Half" }).Id()));
            Assert.That(loadout.Id(), Is.Not.EqualTo((loadout with { BodyType = null }).Id()));
        }
    }

    [Test]
    public void ASet_GivesItsBodyToAllFiveRenders()
    {
        var set = new SpartanSetRequest { Core = "Mark VII", Stance = 1, BodyType = "Large", LeftArm = "Full", RightArm = "Half", LeftLeg = "Full", RightLeg = "Full" };

        Assert.That(set.Items().Select(i => (i.Loadout.BodyType, i.Loadout.LeftArm, i.Loadout.RightArm, i.Loadout.LeftLeg, i.Loadout.RightLeg)),
            Is.All.EqualTo(("Large", "Full", "Half", "Full", "Full")));
    }

    private static string Joined(IEnumerable<string> options) => string.Join(",", options);

    private static bool Same(CatalogBody x, CatalogBody y)
        => x.BodyTypes.SequenceEqual(y.BodyTypes) && x.LeftArm.SequenceEqual(y.LeftArm) && x.RightArm.SequenceEqual(y.RightArm)
           && x.LeftLeg.SequenceEqual(y.LeftLeg) && x.RightLeg.SequenceEqual(y.RightLeg);
}
