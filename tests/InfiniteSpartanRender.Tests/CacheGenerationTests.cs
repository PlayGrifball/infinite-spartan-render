namespace InfiniteSpartanRender.Tests;

public class CacheGenerationTests
{
    private string _dir = "";
    private string _cache = "";
    private string _data = "";

    [SetUp]
    public void SetUp()
    {
        _dir = Directory.CreateDirectory(Path.Combine(Path.GetTempPath(), "isr-gen-" + Guid.NewGuid().ToString("N"))).FullName;
        _cache = Directory.CreateDirectory(Path.Combine(_dir, "cache")).FullName;
        _data = Directory.CreateDirectory(Path.Combine(_dir, "data")).FullName;
    }

    [TearDown]
    public void TearDown() => Directory.Delete(_dir, true);

    private string Put(string relative, string content = "x")
    {
        var path = Path.Combine(_cache, relative);
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllText(path, content);
        return path;
    }

    private static readonly CacheGeneration.Generation Current = new("renderer-a", "data-a");

    [Test]
    public void TheDataVersion_IsTheSame_ForTheSameFiles()
    {
        File.WriteAllText(Path.Combine(_data, "globals.json"), "{}");

        var first = CacheGeneration.DataVersion(_data);
        var second = CacheGeneration.DataVersion(_data);

        Assert.That(second, Is.EqualTo(first).And.Not.Empty);
    }

    [Test]
    public void TheDataVersion_Changes_WhenAFileIsAddedChangedOrTouched()
    {
        var file = Path.Combine(_data, "materials", "1.json");
        Directory.CreateDirectory(Path.GetDirectoryName(file)!);
        File.WriteAllText(file, "{}");
        var before = CacheGeneration.DataVersion(_data);

        File.WriteAllText(Path.Combine(_data, "globals.json"), "{}");
        var added = CacheGeneration.DataVersion(_data);
        File.WriteAllText(file, "{\"a\":1}");
        var changed = CacheGeneration.DataVersion(_data);
        File.SetLastWriteTimeUtc(file, DateTime.UtcNow.AddDays(-3));
        var touched = CacheGeneration.DataVersion(_data);

        Assert.That(new[] { before, added, changed, touched }.Distinct().Count(), Is.EqualTo(4));
    }

    [Test]
    public void TheDataVersion_IgnoresLostAndFound()
    {
        File.WriteAllText(Path.Combine(_data, "globals.json"), "{}");
        var before = CacheGeneration.DataVersion(_data);
        Directory.CreateDirectory(Path.Combine(_data, "lost+found"));
        File.WriteAllText(Path.Combine(_data, "lost+found", "#123"), "x");

        Assert.That(CacheGeneration.DataVersion(_data), Is.EqualTo(before));
    }

    [Test]
    public void TheDataVersion_IgnoresTheRagdoll_WhichNoRenderHas()
    {
        File.WriteAllText(Path.Combine(_data, "globals.json"), "{}");
        var before = CacheGeneration.DataVersion(_data);
        File.WriteAllText(Path.Combine(_data, "spartan_ragdoll.json"), "{}");

        Assert.That(CacheGeneration.DataVersion(_data), Is.EqualTo(before));
    }

    [Test]
    public void TheDataVersion_OfAMissingFolder_IsEmpty()
    {
        Assert.That(CacheGeneration.DataVersion(Path.Combine(_dir, "missing")), Is.Empty);
    }

    [Test]
    public void TheRendererKey_Changes_WithTheScriptsOrTheData()
    {
        var key = CacheGeneration.RendererKey("scripts-a", "data-a");

        using (Assert.EnterMultipleScope())
        {
            Assert.That(CacheGeneration.RendererKey("scripts-a", "data-a"), Is.EqualTo(key));
            Assert.That(CacheGeneration.RendererKey("scripts-b", "data-a"), Is.Not.EqualTo(key));
            Assert.That(CacheGeneration.RendererKey("scripts-a", "data-b"), Is.Not.EqualTo(key));
            Assert.That(key, Has.Length.EqualTo(12));
        }
    }

    // What is beside the court script and no part of a court
    private static readonly string[] NotACourts =
    [
        "bake.py", "bodies.json", "clip_review.py", "clips.py", "environment_dump.py", "clouds.py", "cubemap.py", "bc6h.py", "display.py", "stars.py",
        "firstperson.py", "floss.py", "fparms.py", "gameplay.py", "lite.py", "model_view.py", "playerclips.py", "pose_sheet.py", "poses.json", "spartan.py", "vecmath.py",
        "weapon-poses.json", "weapons.json", "optimize/package.json", "optimize/pictures.mjs", "optimize/plain.mjs", "optimize/spartan.mjs",
    ];

    // Every script and list in the repository is one a court is made with or one named here: a new file fails this until
    // the court script uses it (then its changes make new courts) or it is said to be no part of one
    [Test]
    public void EveryScriptFile_ShapesTheCourts_OrIsSaidNotTo()
    {
        var root = new DirectoryInfo(TestContext.CurrentContext.TestDirectory);
        while (root is not null && !File.Exists(Path.Combine(root.FullName, "blender", "court.py"))) root = root.Parent;
        var blender = Path.Combine(root!.FullName, "blender");
        var all = Directory.EnumerateFiles(blender).Concat(Directory.EnumerateFiles(Path.Combine(blender, "optimize")))
            .Select(file => Path.GetRelativePath(blender, file))
            .Where(file => Path.GetExtension(file) is ".py" or ".json" or ".mjs" && !file.EndsWith(".test.mjs", StringComparison.Ordinal));

        var courts = CacheGeneration.ScriptFiles(Path.Combine(blender, "court.py")).Where(file => file != "ekur.version");

        Assert.That(courts.Concat(NotACourts), Is.EquivalentTo(all));
    }

    [Test]
    public void AMissingScript_HasNoFiles() => Assert.That(CacheGeneration.ScriptFiles(Path.Combine(_dir, "missing.py")), Is.Empty);

    [Test]
    public void AFirstStart_DropsRendersBakesAndCatalogs_KeepsImportedCores_AndRecordsTheGeneration()
    {
        var render = Put(new string('0', 32) + ".png");
        var bake = Put(Path.Combine("bakes", "abc", "body.png"));
        var catalog = Put(Path.Combine("catalog", "x-Mark-VII.json"));
        var import = Put(Path.Combine("imports", "mark-vii-1234.blend"));

        CacheGeneration.Apply(_cache, Current);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(File.Exists(render), Is.False);
            Assert.That(File.Exists(bake), Is.False);
            Assert.That(File.Exists(catalog), Is.False);
            Assert.That(File.Exists(import), Is.True);
            Assert.That(CacheGeneration.Recorded(_cache), Is.EqualTo(Current));
        }
    }

    [Test]
    public void TheSameGeneration_DropsNothing()
    {
        CacheGeneration.Apply(_cache, Current);
        var render = Put(new string('0', 32) + ".png");
        var bake = Put(Path.Combine("bakes", "abc", "body.png"));
        var import = Put(Path.Combine("imports", "mark-vii-1234.blend"));

        CacheGeneration.Apply(_cache, Current);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(File.Exists(render), Is.True);
            Assert.That(File.Exists(bake), Is.True);
            Assert.That(File.Exists(import), Is.True);
        }
    }

    [Test]
    public void ANewRenderer_DropsRendersAndBakes_ButKeepsImportedCores()
    {
        CacheGeneration.Apply(_cache, Current);
        var render = Put(new string('0', 32) + ".glb");
        var bake = Put(Path.Combine("bakes", "abc", "body.png"));
        var import = Put(Path.Combine("imports", "mark-vii-1234.blend"));

        CacheGeneration.Apply(_cache, Current with { Renderer = "renderer-b" });

        using (Assert.EnterMultipleScope())
        {
            Assert.That(File.Exists(render), Is.False);
            Assert.That(File.Exists(bake), Is.False);
            Assert.That(File.Exists(import), Is.True);
            Assert.That(CacheGeneration.Recorded(_cache)!.Renderer, Is.EqualTo("renderer-b"));
        }
    }

    [Test]
    public void NewData_DropsImportedCoresToo()
    {
        CacheGeneration.Apply(_cache, Current);
        var render = Put(new string('0', 32) + ".png");
        var import = Put(Path.Combine("imports", "mark-vii-1234.blend"));

        CacheGeneration.Apply(_cache, Current with { Data = "data-b" });

        using (Assert.EnterMultipleScope())
        {
            Assert.That(File.Exists(render), Is.False);
            Assert.That(File.Exists(import), Is.False);
        }
    }

    [Test]
    public void TheCachesOwnFolders_AreKept_EmptiedNotDeleted()
    {
        Put(Path.Combine("bakes", "abc", "body.png"));
        Directory.CreateDirectory(Path.Combine(_cache, "lost+found"));

        CacheGeneration.Apply(_cache, Current);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(Directory.Exists(Path.Combine(_cache, "bakes")), Is.True);
            Assert.That(Directory.EnumerateFileSystemEntries(Path.Combine(_cache, "bakes")), Is.Empty);
            Assert.That(Directory.Exists(Path.Combine(_cache, "lost+found")), Is.True);
        }
    }

    private string Import(string name, DateTime written)
    {
        var path = Put(Path.Combine("imports", name));
        File.SetLastWriteTimeUtc(path, written);
        return path;
    }

    [Test]
    public void AfterTheWarm_AWarmedCoresImportsUnderOtherKeys_AreDropped()
    {
        var start = DateTime.UtcNow;
        var stale = Import("mark-vii-0123456789abcdef.blend", start.AddMinutes(-5));
        var warmed = Import("mark-vii-fedcba9876543210.blend", start.AddMinutes(1));

        var dropped = CacheGeneration.DropStaleImports(_cache, start, ["Mark VII"]);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(dropped, Is.EqualTo(1));
            Assert.That(File.Exists(stale), Is.False);
            Assert.That(File.Exists(warmed), Is.True);
        }
    }

    [Test]
    public void AfterTheWarm_ImportsOfCoresOutsideTheWarm_AreKept()
    {
        var start = DateTime.UtcNow;
        Import("mark-vii-fedcba9876543210.blend", start.AddMinutes(1));
        var donor = Import("chimera-0123456789abcdef.blend", start.AddMinutes(-5));

        CacheGeneration.DropStaleImports(_cache, start, ["Mark VII"]);

        Assert.That(File.Exists(donor), Is.True);
    }

    [Test]
    public void AfterTheWarm_ACoreWithNoCurrentImport_KeepsWhatItHas()
    {
        var start = DateTime.UtcNow;
        var only = Import("mark-vii-0123456789abcdef.blend", start.AddMinutes(-5));

        var dropped = CacheGeneration.DropStaleImports(_cache, start, ["Mark VII"]);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(dropped, Is.Zero);
            Assert.That(File.Exists(only), Is.True);
        }
    }

    [Test]
    public void AfterTheWarm_ACoreNamePrefixOfAnother_TouchesOnlyItsOwnImports()
    {
        var start = DateTime.UtcNow;
        Import("mark-v-b-fedcba9876543210.blend", start.AddMinutes(1));
        var other = Import("mark-vii-0123456789abcdef.blend", start.AddMinutes(-5));

        CacheGeneration.DropStaleImports(_cache, start, ["Mark V [B]"]);

        Assert.That(File.Exists(other), Is.True);
    }

    [TestCase("Mark VII", "mark-vii")]
    [TestCase("Mark V [B]", "mark-v-b")]
    [TestCase("Mirage IIC", "mirage-iic")]
    [TestCase("HAZMAT", "hazmat")]
    public void AnImportsName_IsTheCoreAsSpartanPyWritesIt(string core, string slug)
    {
        Assert.That(CacheGeneration.ImportSlug(core), Is.EqualTo(slug));
    }

    [Test]
    public void AnUnreadableRecord_CountsAsNoRecord()
    {
        Put(CacheGeneration.MarkerName, "not json");
        var render = Put(new string('0', 32) + ".png");

        CacheGeneration.Apply(_cache, Current);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(File.Exists(render), Is.False);
            Assert.That(CacheGeneration.Recorded(_cache), Is.EqualTo(Current));
        }
    }

    private static readonly CacheGeneration.Generation Courts = new("court-renderer-a", "data-a");

    private string CourtsFolder => Path.Combine(_cache, CacheGeneration.CourtsFolder);

    [Test]
    public void ANewSpartanRenderer_OrAFirstStart_LeavesTheCourtsAlone()
    {
        CacheGeneration.ApplyCourts(_cache, Courts);
        var court = Put(Path.Combine("courts", new string('c', 32) + ".glb"));
        var counts = Put(Path.Combine("courts", new string('c', 32) + ".json"));

        var first = CacheGeneration.Apply(_cache, Current);
        var render = Put(new string('0', 32) + ".png");
        var next = CacheGeneration.Apply(_cache, Current with { Renderer = "renderer-b" });

        using (Assert.EnterMultipleScope())
        {
            Assert.That((first, next), Is.EqualTo((0, 1)), "the render, and no court");
            Assert.That(File.Exists(render), Is.False);
            Assert.That(File.Exists(court) && File.Exists(counts), Is.True, "a court is not made by the Spartans' scripts");
            Assert.That(CacheGeneration.Recorded(CourtsFolder), Is.EqualTo(Courts));
        }
    }

    [Test]
    public void TheCourts_HaveAGenerationOfTheirOwn_RecordedInTheirFolder()
    {
        var dropped = CacheGeneration.ApplyCourts(_cache, Courts);
        var court = Put(Path.Combine("courts", new string('c', 32) + ".glb"));
        var counts = Put(Path.Combine("courts", new string('c', 32) + ".json"));
        var render = Put(new string('0', 32) + ".png");

        var same = CacheGeneration.ApplyCourts(_cache, Courts);

        using (Assert.EnterMultipleScope())
        {
            Assert.That((dropped, same), Is.EqualTo((0, 0)));
            Assert.That(CacheGeneration.Recorded(CourtsFolder), Is.EqualTo(Courts));
            Assert.That(CacheGeneration.Recorded(_cache), Is.Null, "not the Spartans' marker");
            Assert.That(File.Exists(court) && File.Exists(counts) && File.Exists(render), Is.True);
        }
    }

    [TestCase("court-renderer-b", "data-a", Description = "another court script or Ekur")]
    [TestCase("court-renderer-a", "data-b", Description = "other game data")]
    public void AnotherCourtRendererOrOtherData_DropsEveryCourt_AndNothingElse(string renderer, string data)
    {
        CacheGeneration.ApplyCourts(_cache, Courts);
        var court = Put(Path.Combine("courts", new string('c', 32) + ".glb"));
        var counts = Put(Path.Combine("courts", new string('c', 32) + ".json"));
        var render = Put(new string('0', 32) + ".png");
        var import = Put(Path.Combine("imports", "mark-vii-1234.blend"));

        var dropped = CacheGeneration.ApplyCourts(_cache, new(renderer, data));

        using (Assert.EnterMultipleScope())
        {
            Assert.That(dropped, Is.EqualTo(2));
            Assert.That(File.Exists(court) || File.Exists(counts), Is.False, "no id reaches them any more");
            Assert.That(File.Exists(render) && File.Exists(import), Is.True);
            Assert.That(CacheGeneration.Recorded(CourtsFolder), Is.EqualTo(new CacheGeneration.Generation(renderer, data)));
        }
    }

    [Test]
    public void CourtsMadeBeforeTheirFolderHadAMarker_AreDropped()
    {
        var court = Put(Path.Combine("courts", new string('c', 32) + ".glb"));

        var dropped = CacheGeneration.ApplyCourts(_cache, Courts);

        Assert.That((dropped, File.Exists(court)), Is.EqualTo((1, false)), "what made them is not known");
    }
}
