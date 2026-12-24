using Microsoft.Extensions.Options;

namespace InfiniteSpartanRender.Tests;

// court.py in real Blender with the real Ekur, on the in-cluster runner (ISR_INTEGRATION=1), which mounts the service's
// data volume (Forge data included). The CI job downloads a Grifball map and names it by ISR_COURT_MAP, so the exports
// run there; elsewhere, without a map, they are ignored.
[TestFixture]
[Category("Integration")]
public class CourtIntegrationTests
{
    private string _work = "";
    private string _script = "";

    [OneTimeSetUp]
    public void SetUp()
    {
        if (Environment.GetEnvironmentVariable("ISR_INTEGRATION") != "1")
            Assert.Ignore("Needs Blender and Ekur: set ISR_INTEGRATION=1 on the in-cluster runner.");

        _work = Directory.CreateDirectory(Path.Combine(Path.GetTempPath(), "isr-court-integration-" + Guid.NewGuid().ToString("N"))).FullName;
        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        while (dir is not null && !File.Exists(Path.Combine(dir.FullName, "InfiniteSpartanRender.slnx"))) dir = dir.Parent;
        Assert.That(dir, Is.Not.Null, "InfiniteSpartanRender.slnx not found above the test output");
        _script = Path.Combine(dir!.FullName, "blender", "court.py");
    }

    [OneTimeTearDown]
    public void TearDown()
    {
        if (_work.Length > 0 && Directory.Exists(_work)) Directory.Delete(_work, recursive: true);
    }

    private BlenderRunner RunnerFor(string data)
    {
        var options = Options.Create(new RenderOptions
        {
            CourtScriptPath = _script,
            DataDirectory = data,
            WorkDirectory = Path.Combine(_work, "render"),
            CacheDirectory = Path.Combine(_work, "cache"),
            TimeoutSeconds = 600,
            CourtTimeoutSeconds = 600,
        });
        return new BlenderRunner(options, new GameData(options));
    }

    private async Task<string> NotAMap()
    {
        var map = Path.Combine(_work, "not-a-map.mvar");
        await File.WriteAllTextAsync(map, "not a forge map");
        return map;
    }

    [Test]
    public async Task ADataFolderWithoutForgeData_Fails_AsTheDataFoldersNotTheMaps()
    {
        var data = Directory.CreateDirectory(Path.Combine(_work, "no-forge")).FullName;
        var map = await NotAMap();

        var e = await Assert.ThrowsAsync<CourtFailedException>(() => RunnerFor(data).RunCourtAsync(new CourtJob(map, 30, false), Path.Combine(_work, "none.glb"), CancellationToken.None));

        Assert.That(e!.Message, Does.Contain("forge_objects.json"));
    }

    [Test]
    public async Task AFileEkurCannotReadAsAForgeMap_IsRefused()
    {
        // Past the data check, so Ekur is enabled and its map reader, model importer and constants are found by name
        var data = Directory.CreateDirectory(Path.Combine(_work, "forge-only")).FullName;
        await File.WriteAllTextAsync(Path.Combine(data, "forge_objects.json"), """{"objects":{}}""");
        var map = await NotAMap();

        var e = await Assert.ThrowsAsync<CourtRefusedException>(() => RunnerFor(data).RunCourtAsync(new CourtJob(map, 30, false), Path.Combine(_work, "unread.glb"), CancellationToken.None));

        // Ekur's reader either trips on bytes that are no map or reads them as a map of nothing: refused either way
        Assert.That(e!.Message, Is.EqualTo("The map file could not be read as a Forge map.").Or.EqualTo("The map has no objects within the radius."));
    }

    // The ball (GET /objects/ball), made from the Forge data alone: pictured for a person to look at
    [Test]
    public async Task TheBall_IsExportedAndPictured()
    {
        var data = new RenderOptions().DataDirectory;
        if (!File.Exists(Path.Combine(data, "forge_objects.json")))
            Assert.Ignore("Needs the Forge data (forge_objects.json) in the data folder.");
        var output = Path.Combine(_work, "ball.glb");

        await RunnerFor(data).RunObjectAsync(RenderService.BallObject, output, CancellationToken.None);

        Assert.That(System.Text.Encoding.ASCII.GetString((await File.ReadAllBytesAsync(output))[..4]), Is.EqualTo("glTF"));
        ModelPictures.Keep(output);
        await ModelPictures.PictureAsync(_work, output, "ball");
    }

    // The Thruster (GET /objects/thruster), where the data folder has it
    [Test]
    public async Task TheThruster_IsExportedAndPictured()
    {
        var data = new RenderOptions().DataDirectory;
        if (!File.Exists(Path.Combine(data, "models", "1896936491.ekur")))
            Assert.Ignore("Needs the Thruster's model (models/1896936491.ekur) in the data folder.");
        var output = Path.Combine(_work, "thruster.glb");

        await RunnerFor(data).RunObjectAsync(RenderService.ThrusterObject, output, CancellationToken.None);

        Assert.That(System.Text.Encoding.ASCII.GetString((await File.ReadAllBytesAsync(output))[..4]), Is.EqualTo("glTF"));
        ModelPictures.Keep(output);
        await ModelPictures.PictureAsync(_work, output, "thruster");
    }

    // The data folder and the map of a whole export, where the runner has them.
    private static (string Data, string Map) ForgeDataAndAMap()
    {
        var data = new RenderOptions().DataDirectory;
        var map = Environment.GetEnvironmentVariable("ISR_COURT_MAP");
        if (string.IsNullOrEmpty(map) || !File.Exists(map) || !File.Exists(Path.Combine(data, "forge_objects.json")))
            Assert.Ignore("Needs the Forge data in the data folder (the runner has it, the same volume as the service) and a map file named by ISR_COURT_MAP (the CI job downloads one).");
        return (data, map!);
    }

    [Test]
    public async Task AWholeMap_IsExported_AndItsModelsMeasuresAreKeptForTheNextExport()
    {
        var (data, map) = ForgeDataAndAMap();
        var measures = Path.Combine(_work, "cache", "courts", "measures.json");
        File.Delete(measures);
        var runner = RunnerFor(data);

        // No radius: every object of the map, which is what a replay viewer is given
        var whole = await runner.RunCourtAsync(new CourtJob(map, null, false), Path.Combine(_work, "whole.glb"), CancellationToken.None);
        var written = File.Exists(measures) ? File.GetLastWriteTimeUtc(measures) : (DateTime?)null;
        var kept = written is null ? "" : await File.ReadAllTextAsync(measures);
        // A part of it next: the models beyond the radius are measured from the file, not read again
        var part = await runner.RunCourtAsync(new CourtJob(map, 30, false), Path.Combine(_work, "part.glb"), CancellationToken.None);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(whole.Placed, Is.GreaterThan(part.Placed), "the whole map holds more than its court");
            Assert.That(whole.Extent, Is.Not.Null, "a whole map says how far it reaches, so a radius that large is known to be it");
            Assert.That(written, Is.Not.Null, "the first export keeps what it measured");
            Assert.That(System.Text.Json.JsonElement.Parse(kept).EnumerateObject().Count(), Is.GreaterThanOrEqualTo(whole.Models));
            Assert.That(System.Text.Json.JsonElement.Parse(await File.ReadAllTextAsync(measures)).EnumerateObject().Select(m => m.Name),
                Is.SupersetOf(System.Text.Json.JsonElement.Parse(kept).EnumerateObject().Select(m => m.Name)), "the second export read them and kept them");
            Assert.That(Directory.GetFiles(Path.GetDirectoryName(measures)!, "*.partial"), Is.Empty);
            Assert.That(System.Text.Encoding.ASCII.GetString(await File.ReadAllBytesAsync(Path.Combine(_work, "whole.glb")), 0, 4), Is.EqualTo("glTF"));
        }
    }

    private const string CoatingExtension = "PLAYGRIFBALL_infinite_coating";

    private static int BakedSet(System.Text.Json.JsonElement material)
        => material.GetProperty("pbrMetallicRoughness").GetProperty("baseColorTexture").TryGetProperty("texCoord", out var t) ? t.GetInt32() : 0;

    // The near surfaces' coatings (blender/coating.py, forge.coated): a Forge block is Ekur's layered shader, so the court's
    // floor and walls carry one, its pictures read through the game's UV1 and its swatches (the floor's tiles) through UV0,
    // both on every primitive that wears it, beside the bake's set its baked pictures still read
    private static void AssertCourtCoatings(System.Text.Json.JsonElement gltf, List<System.Text.Json.JsonElement> materials, List<System.Text.Json.JsonElement> primitives)
    {
        var textures = gltf.GetProperty("textures").GetArrayLength();
        var coated = materials.Select((m, i) => (m, i)).Where(x => x.m.TryGetProperty("extensions", out var e) && e.TryGetProperty(CoatingExtension, out _)).ToList();
        using var scope = Assert.EnterMultipleScope();
        Assert.That(coated, Is.Not.Empty, "the court's floor and walls wear their coatings");
        Assert.That(gltf.GetProperty("extensionsUsed").EnumerateArray().Select(e => e.GetString()), Does.Contain(CoatingExtension));
        foreach (var (material, index) in coated)
        {
            var name = material.GetProperty("name").GetString();
            var ext = material.GetProperty("extensions").GetProperty(CoatingExtension);
            var sets = new[] { ext.GetProperty("texCoord").GetInt32(), ext.GetProperty("swatchTexCoord").GetInt32(), BakedSet(material) };
            Assert.That(sets.Distinct().Count(), Is.EqualTo(3), $"{name}: its pictures, its swatches and its bake each read their own set");
            var worn = primitives.Where(p => p.TryGetProperty("material", out var m) && m.GetInt32() == index).ToList();
            Assert.That(worn, Is.Not.Empty, $"{name} is worn");
            Assert.That(worn.All(p => sets.All(s => p.GetProperty("attributes").TryGetProperty($"TEXCOORD_{s}", out _))), Is.True, $"{name}: every set on every primitive");
            Assert.That(name, Does.Match(@"\|coating:\d+$"));
            Assert.That(ext.GetProperty("zones").GetArrayLength(), Is.EqualTo(8));
            Assert.That(ext.GetProperty("zones")[0].GetProperty("gradient").GetInt32(), Is.InRange(0, textures - 1), $"{name}: zone 1's swatch");
        }
    }

    private const string HardLightExtension = "PLAYGRIFBALL_hard_light";
    private static readonly string[] HardLightSlots = ["pattern", "circuits", "energy", "uvd", "edgeNoise", "border"];
    private static readonly string[] LightBeamSlots = ["diffuse1", "diffuse2", "mask", "alpha", "uvd"];
    private static readonly string[] HardLightSets = ["texCoord", "texCoord1", "scaleTexCoord"];

    // A light bridge's panels (blender/hardlight.py): each material named for a hard light carries it, with its fields
    // and pictures, and every primitive that wears it has the three sets it is read through
    private static void AssertHardLights(List<System.Text.Json.JsonElement> materials, List<System.Text.Json.JsonElement> primitives)
    {
        using var scope = Assert.EnterMultipleScope();
        foreach (var (material, index) in materials.Select((m, i) => (m, i)).Where(x => x.m.GetProperty("name").GetString()!.Contains("|hardlight:")))
        {
            var name = material.GetProperty("name").GetString();
            Assert.That(material.TryGetProperty("extensions", out var e) && e.TryGetProperty(HardLightExtension, out _), Is.True, $"{name} carries its hard light");
            if (!material.TryGetProperty("extensions", out var extensions) || !extensions.TryGetProperty(HardLightExtension, out var ext)) continue;
            var slots = ext.GetProperty("shader").GetString() == "lightBeam" ? LightBeamSlots : HardLightSlots;
            Assert.That(ext.GetProperty("textures").EnumerateObject().Select(t => t.Name), Is.EquivalentTo(slots), $"{name}: its pictures");
            var sets = HardLightSets.Select(k => $"TEXCOORD_{ext.GetProperty(k).GetInt32()}").ToList();
            var worn = primitives.Where(p => p.TryGetProperty("material", out var m) && m.GetInt32() == index).ToList();
            Assert.That(worn.All(p => sets.All(s => p.GetProperty("attributes").TryGetProperty(s, out _))), Is.True, $"{name}: every set on every primitive");
        }
    }

    [Test]
    public async Task AForgeMap_IsExportedAsAGlb_WithWhatWasPlaced()
    {
        var (data, map) = ForgeDataAndAMap();
        var output = Path.Combine(_work, "court.glb");

        var counts = await RunnerFor(data).RunCourtAsync(new CourtJob(map, 30, false), output, CancellationToken.None);

        var bytes = await File.ReadAllBytesAsync(output);
        using (Assert.EnterMultipleScope())
        {
            Assert.That(System.Text.Encoding.ASCII.GetString(bytes, 0, 4), Is.EqualTo("glTF"));
            // The JSON chunk comes first: 12 bytes of header, then the chunk's length and type
            var gltf = System.Text.Json.JsonElement.Parse(System.Text.Encoding.UTF8.GetString(bytes, 20, BitConverter.ToInt32(bytes, 12)));
            var materials = gltf.GetProperty("materials").EnumerateArray().ToList();
            var textured = materials.Select((m, i) => (m, i)).Where(x => x.m.TryGetProperty("pbrMetallicRoughness", out var pbr) && pbr.TryGetProperty("baseColorTexture", out _)).Select(x => x.i).ToHashSet();
            var primitives = gltf.GetProperty("meshes").EnumerateArray().SelectMany(m => m.GetProperty("primitives").EnumerateArray()).ToList();
            // The court's materials are baked into pictures: JPEGs (a cut-out's is a PNG, for its alpha), read through the one set of texture coordinates
            var kinds = gltf.GetProperty("images").EnumerateArray().Select(i => i.GetProperty("mimeType").GetString()).ToList();
            Assert.That(kinds, Has.Some.EqualTo("image/jpeg"));
            Assert.That(kinds, Is.All.AnyOf("image/jpeg", "image/png"));
            Assert.That(textured, Is.Not.Empty);
            Assert.That(primitives.Where(p => p.TryGetProperty("material", out var m) && textured.Contains(m.GetInt32())), Is.Not.Empty.And.All.Matches<System.Text.Json.JsonElement>(
                p => p.GetProperty("attributes").TryGetProperty($"TEXCOORD_{BakedSet(materials[p.GetProperty("material").GetInt32()])}", out _)));
            AssertCourtCoatings(gltf, materials, primitives);
            AssertHardLights(materials, primitives);
            // Every material that glows by a picture has the factor that lets it show
            Assert.That(materials.Where(m => m.TryGetProperty("emissiveTexture", out _)), Is.All.Matches<System.Text.Json.JsonElement>(m => m.TryGetProperty("emissiveFactor", out _)));
            // Nothing a viewer cannot read: no number that is not finite reaches the file
            Assert.That(gltf.GetRawText(), Does.Not.Contain("NaN").And.Not.Contain("Infinity"));
            Assert.That(counts.Placed, Is.GreaterThan(0));
            Assert.That(counts.Placed + counts.Skipped, Is.LessThanOrEqualTo(counts.Objects));
            Assert.That(counts.Models, Is.GreaterThan(0));
        }
        // For a person to look at, once the export is known to be right: the court from above one side
        ModelPictures.Keep(output);
        await ModelPictures.PictureAsync(_work, output, "court", "court");
    }
}
