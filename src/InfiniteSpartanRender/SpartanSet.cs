using System.Security.Cryptography;
using System.Text;

namespace InfiniteSpartanRender;

// One Spartan: a body PNG and a headshot PNG in a chosen stance and in the neutral one, its first-person arms (a GLB), one GLB with the game rig and both poses as animation clips (neutral, stance),
// that GLB's light model (the neutral pose only, holding Grifball's hammer and sword) and the light model's phone copy (its pictures small, written beside it
// by the same run: an item of the set, not a render of its own). The body (BodyOptions) is the same in all of them.
public sealed record SpartanSetRequest : BodyOptions
{
    public const int NeutralStance = -1258174396;
    public const string Model = "glb";
    public const string LiteModel = "glb-lite";
    // The light model with pictures no larger than a phone shows (blender/optimize/phone.mjs): the light model's job's
    // file, ?phone=true (RenderService.PhonePath)
    public const string PhoneModel = "glb-phone";
    public const string FirstPersonArms = "fp-arms";

    public string Core { get; init; } = "";
    public Dictionary<string, string>? Armor { get; init; } = new();
    public List<PartId>? Parts { get; init; } = new();
    public string? Coating { get; init; }
    public string? Visor { get; init; }
    public bool DisableDamage { get; init; }
    // A StanceId from a player's action pose item.
    public int? Stance { get; init; }
    // The weapon the stance holds (and its coating): in the stance renders and the GLB's stance clip, never in the neutral pose.
    public string? Weapon { get; init; }
    public string? WeaponCoating { get; init; }
    // More clips for the model: stances from the catalog's poses, each holding its weapon in the coating WeaponCoatings names.
    public List<int>? ExtraPoses { get; init; }
    public Dictionary<string, string>? WeaponCoatings { get; init; }
    public string Size { get; init; } = "small";
    // asked | background (or left out), as Loadout.Priority: each of an asked set's seven renders is taken before the court exports.
    public string? Priority { get; init; }

    // The seven renders: body and head by pose, the first-person arms, the one GLB, and its light model (after it: the
    // GLB's run writes both); then the light model's phone copy, the light model's file (?phone=true), not a render.
    // A chosen stance equal to the neutral one is the neutral one.
    public IReadOnlyList<(string Name, Loadout Loadout)> Items()
    {
        int? chosen = Stance == NeutralStance ? null : Stance;
        var shared = new Loadout { Core = Core, Armor = Armor, Parts = Parts, Coating = Coating, Visor = Visor, DisableDamage = DisableDamage, Size = Size, Priority = Priority,
            BodyType = BodyType, LeftArm = LeftArm, RightArm = RightArm, LeftLeg = LeftLeg, RightLeg = RightLeg };
        var armed = shared with { Stance = chosen, Weapon = Weapon, WeaponCoating = WeaponCoating };
        var items = new List<(string, Loadout)>();
        foreach (var (pose, basis) in new[] { ("stance", armed), ("neutral", shared) })
        {
            items.Add(($"{pose}-body", basis with { Output = "png", Framing = "body" }));
            items.Add(($"{pose}-head", basis with { Output = "png", Framing = "head" }));
        }
        // The arms take the set's weapon coatings and, when the stance holds the hammer or the sword, its coating
        items.Add((FirstPersonArms, (shared with { Weapon = Weapon, WeaponCoating = WeaponCoating, WeaponCoatings = WeaponCoatings }).AsFirstPerson()));
        var withPoses = armed with { ExtraPoses = ExtraPoses, WeaponCoatings = WeaponCoatings };
        items.Add((Model, withPoses with { Output = "glb" }));
        var lite = withPoses.AsLite();
        items.Add((LiteModel, lite));
        items.Add((PhoneModel, lite));
        return items;
    }

    public string? Validate(IReadOnlyCollection<string> cores, IReadOnlyCollection<string>? visors = null, IReadOnlyCollection<CatalogWeapon>? weapons = null,
        IReadOnlyCollection<CatalogPose>? poses = null)
    {
        if (Stance is null) return "stance is required";
        var items = Items();
        // The stance renders carry the weapon; the model also the extra poses and their weapon coatings
        return items[0].Loadout.Validate(cores, visors, weapons, poses) ?? items.First(i => i.Name == Model).Loadout.Validate(cores, visors, weapons, poses);
    }

    // The set with only the body options the core has (Loadout.WithBodyOf): a body the core cannot show is the default's set
    public SpartanSetRequest WithBodyOf(CatalogBody body)
    {
        var kept = new Loadout { BodyType = BodyType, LeftArm = LeftArm, RightArm = RightArm, LeftLeg = LeftLeg, RightLeg = RightLeg }.WithBodyOf(body);
        return this with { BodyType = kept.BodyType, LeftArm = kept.LeftArm, RightArm = kept.RightArm, LeftLeg = kept.LeftLeg, RightLeg = kept.RightLeg };
    }

    public string Id(string renderer = "") => Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(string.Join(',', Items().Select(i => i.Loadout.Id(renderer))))))[..32].ToLowerInvariant();
}

public sealed record SpartanSetItem(string Name, string Id, string Output, JobStatus Status);

public sealed record SpartanSetStatus(string Id, string State, IReadOnlyList<SpartanSetItem> Items);
