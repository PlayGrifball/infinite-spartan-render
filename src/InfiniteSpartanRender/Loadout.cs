using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

namespace InfiniteSpartanRender;

// A piece addressed by the game's ids, for pieces that have no name (some kits).
public sealed record PartId(int Region, int Permutation);

// Halo's body type (Small, Medium, Large) and each limb's prosthetic (None, Extremity, Half, Full; legs None or Full).
// Empty means Medium and None; an option the core has no pieces for renders as the default (see Loadout.WithBodyOf).
public abstract record BodyOptions
{
    public string? BodyType { get; init; }
    public string? LeftArm { get; init; }
    public string? RightArm { get; init; }
    public string? LeftLeg { get; init; }
    public string? RightLeg { get; init; }
}

public sealed record Loadout : BodyOptions
{
    public string Core { get; init; } = "";
    // Region (a collection name such as "helmet") to the permutation's display name; a region left out gets the core's default.
    public Dictionary<string, string>? Armor { get; init; } = new();
    // Pieces by (region id, permutation id), as in the game's customization data. A part replaces whatever `armor` or the
    // default would give for the region it sits in, and keeps all of that permutation's meshes.
    public List<PartId>? Parts { get; init; } = new();
    // A coating id from the core's stylelists; empty means the default coating.
    public string? Coating { get; init; }
    // A visor title from the catalog; empty means the core's default visor.
    public string? Visor { get; init; }
    // Ekur's Disable Damage: leaves out the 7th or 4th material zone, the layer of grime and wear.
    public bool DisableDamage { get; init; }
    public string Output { get; init; } = "png";
    // asked | background (or left out): asked says a person asked for this render and is waiting for it, so it is taken
    // before the court exports, which every other render waits behind (WorkClass). No part of the render's id: the same
    // loadout asked for both ways is one render.
    public string? Priority { get; init; }

    public const string AskedPriority = "asked";
    public const string BackgroundPriority = "background";

    // (A method: a property would be part of the request's schema.)
    public bool Asked() => Priority == AskedPriority;
    // small | full, and for a model lite: the light model (blender/lite.py), a few MB for a viewer showing several Spartans.
    public string Size { get; init; } = "small";
    // body | head: the head frames the helmet only.
    public string Framing { get; init; } = "body";
    // A StanceId from a player's action pose item; empty means the default stance.
    public int? Stance { get; init; }
    // A weapon name from the catalog, held in the right hand; empty means empty hands.
    public string? Weapon { get; init; }
    // A coating id from the weapon's stylelists; empty means the weapon's default coating.
    public string? WeaponCoating { get; init; }
    // More clips for a model: StanceIds from the catalog's poses, each clip named after its pose and holding its weapon (output glb only).
    public List<int>? ExtraPoses { get; init; }
    // Weapon name to coating id, for the weapons the extra poses hold other than Weapon (which wears WeaponCoating).
    public Dictionary<string, string>? WeaponCoatings { get; init; }

    private static readonly Regex CoatingId = new(@"^-?\d{1,12}$", RegexOptions.Compiled);

    public bool HasExtraPoses => ExtraPoses is { Count: > 0 };

    public const string Lite = "lite";
    // The first-person arms (blender/fparms.py): the player's own arm pieces on the first-person rig, holding their hammer and sword
    public const string FirstPerson = "fp";
    // The weapons the first-person arms carry, each in the coating WeaponCoatings names (Grifball's two)
    public static readonly IReadOnlyList<string> FirstPersonWeapons = ["Gravity Hammer", "Energy Sword"];

    // This Spartan's light model: one clip (the neutral pose) and, hidden, Grifball's weapons its extra poses hold (in their coatings).
    // Neither the stance nor its weapon (a theater moves it with the game's Grifball clips): a new stance is the same file.
    public Loadout AsLite() => this with { Output = "glb", Size = Lite, Framing = "body", Stance = null, Weapon = null, WeaponCoating = null };

    // This Spartan's first-person arms: no stance, held weapon, extra poses or visor (none of them shows); the hammer and the
    // sword in their coatings, from WeaponCoatings or, for the held weapon, WeaponCoating.
    public Loadout AsFirstPerson()
    {
        var coatings = new Dictionary<string, string>();
        foreach (var name in FirstPersonWeapons)
        {
            var coating = WeaponCoatings?.GetValueOrDefault(name);
            if (string.IsNullOrEmpty(coating) && name == Weapon) coating = WeaponCoating;
            if (!string.IsNullOrEmpty(coating)) coatings[name] = coating;
        }
        return this with { Output = "glb", Size = FirstPerson, Framing = "body", Stance = null, Weapon = null, WeaponCoating = null, ExtraPoses = null, Visor = null, WeaponCoatings = coatings };
    }

    public string? Validate(IReadOnlyCollection<string> cores, IReadOnlyCollection<string>? visors = null, IReadOnlyCollection<CatalogWeapon>? weapons = null,
        IReadOnlyCollection<CatalogPose>? poses = null)
    {
        if (string.IsNullOrWhiteSpace(Core) || Core.Length > 64) return "core is required (at most 64 characters)";
        if (!cores.Contains(Core)) return $"core must be one of: {string.Join(", ", cores)}";
        if (PiecesProblem() is { } pieces) return pieces;
        if (BodyProblem() is { } body) return body;
        if (!string.IsNullOrEmpty(Coating) && !CoatingId.IsMatch(Coating)) return "coating must be a numeric coating id";
        if (!string.IsNullOrEmpty(Visor) && visors is not null && !visors.Contains(Visor)) return "visor must be a title from the catalog";
        if (WeaponProblem(weapons) is { } weapon) return weapon;
        return ShapeProblem() ?? PosesProblem(poses, weapons) ?? ModelProblem(weapons);
    }

    // An extra pose costs its weapon's import and bake: a few through the API, every pose only from the pose sheet
    public const int MaxExtraPoses = 16;

    private string? ShapeProblem()
    {
        if (Output is not ("png" or "glb")) return "output must be png or glb";
        if (!string.IsNullOrEmpty(Priority) && Priority is not (AskedPriority or BackgroundPriority)) return "priority must be asked or background";
        if (Size is not ("small" or "full" or Lite or FirstPerson)) return "size must be small, full, lite or fp";
        if ((Size is Lite or FirstPerson) && Output != "glb") return $"size {Size} needs output glb";
        if (FirstPersonProblem() is { } firstPerson) return firstPerson;
        return Framing is not ("body" or "head") ? "framing must be body or head" : null;
    }

    private string? FirstPersonProblem()
    {
        if (Size != FirstPerson) return null;
        if (Stance is not null || !string.IsNullOrEmpty(Weapon) || HasExtraPoses)
            return "size fp is the first-person arms: no stance, weapon or extra poses (weaponCoatings colour its hammer and sword)";
        return WeaponCoatings is not null && WeaponCoatings.Keys.Any(k => !FirstPersonWeapons.Contains(k))
            ? $"size fp carries only these weapons: {string.Join(", ", FirstPersonWeapons)}" : null;
    }

    private string? PosesProblem(IReadOnlyCollection<CatalogPose>? poses, IReadOnlyCollection<CatalogWeapon>? weapons)
    {
        if (!HasExtraPoses) return null;
        if (Output != "glb") return "extra poses need output glb";
        if (ExtraPoses!.Count > MaxExtraPoses) return $"extra poses has at most {MaxExtraPoses} entries";
        if (poses is null) return null;
        var chosen = ExtraPoses.Select(s => poses.FirstOrDefault(p => p.Stance == s)).ToList();
        if (chosen.Any(p => p is null)) return "extra poses must be stances from the catalog's poses";
        return weapons is not null && chosen.Any(p => p!.Weapon is { } held && weapons.All(w => w.Name != held))
            ? "extra poses hold a weapon whose model is not in the data" : null;
    }

    private string? WeaponProblem(IReadOnlyCollection<CatalogWeapon>? weapons)
    {
        var weapon = weapons?.FirstOrDefault(w => w.Name == Weapon);
        if (!string.IsNullOrEmpty(Weapon) && (Weapon.Length > 64 || (weapons is not null && weapon is null))) return "weapon must be a name from the catalog";
        if (string.IsNullOrEmpty(WeaponCoating)) return null;
        if (!CoatingId.IsMatch(WeaponCoating)) return "weapon coating must be a numeric coating id";
        if (string.IsNullOrEmpty(Weapon)) return "weapon coating needs a weapon";
        // Ekur silently renders the default for a coating the weapon's stylelists lack, which would cache a wrong render under this id
        return weapon is not null && !weapon.Coatings.Contains(WeaponCoating) ? "weapon coating must be one of that weapon's coatings" : null;
    }

    private string? ModelProblem(IReadOnlyCollection<CatalogWeapon>? weapons)
    {
        if (WeaponCoatings is null || weapons is null) return null;
        if (WeaponCoatings.Count > 64) return "weapon coatings has at most 64 entries";
        foreach (var (name, coat) in WeaponCoatings)
        {
            if (weapons.FirstOrDefault(w => w.Name == name) is not { } weapon) return "weapon coatings name a weapon from the catalog";
            // An empty coating is the weapon's default, as an empty WeaponCoating is
            if (!string.IsNullOrEmpty(coat) && !weapon.Coatings.Contains(coat)) return "weapon coatings are each one of that weapon's coatings";
        }
        return null;
    }

    private string? BodyProblem()
    {
        static bool Ok(string? value, IReadOnlyList<string> options) => string.IsNullOrEmpty(value) || options.Contains(value);
        if (!Ok(BodyType, Body.BodyTypes)) return $"body type must be one of: {string.Join(", ", Body.BodyTypes)}";
        if (!Ok(LeftArm, Body.Arms) || !Ok(RightArm, Body.Arms)) return $"arms must each be one of: {string.Join(", ", Body.Arms)}";
        return !Ok(LeftLeg, Body.Legs) || !Ok(RightLeg, Body.Legs) ? $"legs must each be one of: {string.Join(", ", Body.Legs)}" : null;
    }

    // The loadout with only the body options the core has pieces for, and none that is the default: a player's Small body on
    // Yoroi (which has no body types) is the same render as Medium, so it shares its id and file.
    public Loadout WithBodyOf(CatalogBody body)
    {
        static string? Kept(string? value, IReadOnlyList<string> offered, string standard)
            => !string.IsNullOrEmpty(value) && value != standard && offered.Contains(value) ? value : null;
        return this with
        {
            BodyType = Kept(BodyType, body.BodyTypes, Body.Medium),
            LeftArm = Kept(LeftArm, body.LeftArm, Body.None),
            RightArm = Kept(RightArm, body.RightArm, Body.None),
            LeftLeg = Kept(LeftLeg, body.LeftLeg, Body.None),
            RightLeg = Kept(RightLeg, body.RightLeg, Body.None),
        };
    }

    private string? PiecesProblem()
    {
        if (Armor is null) return "armor must be an object";
        if (Armor.Count > 64) return "armor has at most 64 entries";
        foreach (var (region, permutation) in Armor)
        {
            if (region is null || permutation is null || region.Length is 0 or > 64 || permutation.Length is 0 or > 128)
                return "armor keys are 1-64 and values 1-128 characters";
        }
        if (Parts is null) return "parts must be an array";
        if (Parts.Count > 64) return "parts has at most 64 entries";
        if (Parts.Any(p => p is null)) return "parts entries must be objects with region and permutation";
        if (Parts.Select(p => p.Region).Distinct().Count() != Parts.Count) return "parts has one entry per region";
        return null;
    }

    // The same loadout always maps to the same id, whatever order the armor was sent in.
    // `renderer` names the renderer that made the file, so a changed renderer never serves files an older one made.
    public string Id(string renderer = "")
    {
        var canonical = JsonSerializer.Serialize(new
        {
            renderer,
            core = Core,
            armor = (Armor ?? new()).OrderBy(a => a.Key, StringComparer.Ordinal).Select(a => new[] { a.Key, a.Value }),
            parts = (Parts ?? new()).OrderBy(p => p.Region).Select(p => new[] { p.Region, p.Permutation }),
            coating = string.IsNullOrEmpty(Coating) ? "" : Coating,
            visor = string.IsNullOrEmpty(Visor) ? "" : Visor,
            disableDamage = DisableDamage,
            body = new[] { BodyType, LeftArm, RightArm, LeftLeg, RightLeg }.Select(b => b ?? ""),
            output = Output,
            size = Size,
            framing = Framing,
            stance = Stance,
            weapon = string.IsNullOrEmpty(Weapon) ? "" : Weapon,
            weaponCoating = string.IsNullOrEmpty(WeaponCoating) ? "" : WeaponCoating,
            extraPoses = (ExtraPoses ?? []).Distinct().Order(),
            // Only a model with extra poses, and the first-person arms, show other weapons; an empty coating is the default
            weaponCoatings = (HasExtraPoses || Size == FirstPerson ? WeaponCoatings ?? new() : new()).Where(w => !string.IsNullOrEmpty(w.Value)).OrderBy(w => w.Key, StringComparer.Ordinal).Select(w => new[] { w.Key, w.Value }),
        });
        return Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(canonical)))[..32].ToLowerInvariant();
    }
}
