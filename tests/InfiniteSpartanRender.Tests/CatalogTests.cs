namespace InfiniteSpartanRender.Tests;

public class CatalogTests
{
    private static CatalogCore Core(string name, params CatalogRegion[] regions) => new(name, regions);

    private static CatalogRegion Region(string kind, string key, params CatalogPiece[] pieces) => new(kind, key, 1, pieces);

    [Test]
    public void EveryCoreListsEveryCoresHelmets_ItsOwnFirstById_TheUnnamedLast()
    {
        var shared = CatalogService.ShareHelmets(
        [
            Core("Chimera", Region("REGION", "helmet", new(1, "CHIMERA"), new(2, "Geist"), new(3, null)), Region("REGION", "l_hand", new CatalogPiece(4, "Grip"))),
            Core("Mark VII", Region("REGION", "helmet", new(9, "geist"), new(5, "Hermes"), new(6, null)), Region("KIT", "helmet", new CatalogPiece(7, "Kit only"))),
        ]);

        using (Assert.EnterMultipleScope())
        {
            Assert.That(shared[0].Regions[0].Pieces, Is.EqualTo(new CatalogPiece[] { new(1, "CHIMERA"), new(2, "Geist"), new(5, "Hermes"), new(3, null) }));
            Assert.That(shared[1].Regions[0].Pieces, Is.EqualTo(new CatalogPiece[] { new(1, "CHIMERA"), new(5, "Hermes"), new(9, "geist"), new(6, null) }));
            Assert.That(shared[0].Regions[1].Pieces, Is.EqualTo(new CatalogPiece[] { new(4, "Grip") }), "only helmets are shared");
            Assert.That(shared[1].Regions[1].Pieces, Is.EqualTo(new CatalogPiece[] { new(7, "Kit only") }), "a kit's regions stay its own");
        }
    }

    [Test]
    public void ACoreWithNoHelmetRegion_IsLeftAsItIs()
    {
        var shared = CatalogService.ShareHelmets([Core("Odd", Region("REGION", "l_hand", new CatalogPiece(1, "Grip")))]);

        Assert.That(shared.Single().Regions.Single().Key, Is.EqualTo("l_hand"));
    }
}
