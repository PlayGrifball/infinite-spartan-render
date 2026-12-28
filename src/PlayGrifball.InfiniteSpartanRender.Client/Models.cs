namespace PlayGrifball.InfiniteSpartanRender.Client;

/// <summary>A piece by the game's ids: the model region id and the permutation id.</summary>
public sealed record SpartanPart(int Region, int Permutation);

/// <summary>A body type and prosthetics, as Halo's customization names them; left out is the default body (Medium, no prosthetics).</summary>
public abstract record SpartanBodyOptions
{
    /// <summary>Halo's body type: <c>Small</c>, <c>Medium</c> or <c>Large</c>; null or empty is Medium. A core without body types (see <see cref="SpartanCatalogCore.Body"/>) renders Medium.</summary>
    public string? BodyType { get; init; }

    /// <summary>The left arm's prosthetic: <c>None</c>, <c>Extremity</c> (hand), <c>Half</c> (forearm) or <c>Full</c>; null or empty is None.</summary>
    public string? LeftArm { get; init; }

    /// <summary>The right arm's prosthetic, as <see cref="LeftArm"/>.</summary>
    public string? RightArm { get; init; }

    /// <summary>The left leg's prosthetic: <c>None</c> or <c>Full</c>; null or empty is None.</summary>
    public string? LeftLeg { get; init; }

    /// <summary>The right leg's prosthetic, as <see cref="LeftLeg"/>.</summary>
    public string? RightLeg { get; init; }
}

/// <summary>What to render: a core, its armor pieces and coating, its body, and how.</summary>
public sealed record SpartanLoadout : SpartanBodyOptions
{
    /// <summary>The armor core, e.g. <c>Mark VII</c>.</summary>
    public required string Core { get; init; }

    /// <summary>Region (e.g. <c>helmet</c>) to permutation name; a region left out gets the core's default piece.</summary>
    public IDictionary<string, string> Armor { get; init; } = new Dictionary<string, string>();

    /// <summary>Pieces by region id and permutation id, for pieces with no name (some kits); one per region. They win over <see cref="Armor"/>.</summary>
    public IList<SpartanPart> Parts { get; init; } = new List<SpartanPart>();

    /// <summary>A coating id; null or empty is the default coating.</summary>
    public string? Coating { get; init; }

    /// <summary>A visor title from the catalog's <c>visors</c>; null or empty is the core's default visor.</summary>
    public string? Visor { get; init; }

    /// <summary>Leaves out the 7th or 4th material zone, the layer of grime and wear on armor, for a cleaner look.</summary>
    public bool DisableDamage { get; init; }

    /// <summary><c>png</c> or <c>glb</c>.</summary>
    public string Output { get; init; } = "png";

    /// <summary>
    /// <c>small</c> or <c>full</c>; a <c>glb</c> can also be <see cref="Lite"/>: the light model, for a viewer that shows several
    /// Spartans at once (a few MB: about 19,000 triangles in one skinned mesh, one small texture atlas, the <c>stance</c> clip only).
    /// It carries its stance's weapon and the weapons of <c>ExtraPoses</c> (in <c>WeaponCoatings</c>), each a node under the right-hand grip bone whose
    /// <c>extras</c> (three.js: <c>userData</c>) say <c>{ "weapon": name }</c>, hidden (scale 0) until a viewer shows it.
    /// </summary>
    public string Size { get; init; } = "small";

    /// <summary>The <see cref="Size"/> of the light model.</summary>
    public const string Lite = "lite";

    /// <summary>
    /// The <see cref="Size"/> of the first-person arms (a <c>glb</c>): the loadout's own arm pieces on the game's first-person rig, holding its
    /// Gravity Hammer and Energy Sword (hidden; coloured by <c>WeaponCoatings</c>), for the clips of the first-person animations. No stance,
    /// weapon or extra poses.
    /// </summary>
    public const string FirstPerson = "fp";

    /// <summary><c>body</c> or <c>head</c> (the head frames the helmet).</summary>
    public string Framing { get; init; } = "body";

    /// <summary>A StanceId from a player's action pose item; null is the default relaxed stance.</summary>
    public int? Stance { get; init; }

    /// <summary>A weapon name from the catalog's <c>weapons</c>, held in the right hand; null or empty is empty hands.</summary>
    public string? Weapon { get; init; }

    /// <summary>A coating id from the weapon's <c>coatings</c>; null or empty is the weapon's default coating. Needs <see cref="Weapon"/>.</summary>
    public string? WeaponCoating { get; init; }

    /// <summary>More clips for a <c>glb</c>: stance ids from the catalog's <c>poses</c>, each clip named after its pose and holding its weapon.</summary>
    public IList<int>? ExtraPoses { get; init; }

    /// <summary>Weapon name to coating id, for the weapons the extra poses hold (other than <see cref="Weapon"/>, which wears <see cref="WeaponCoating"/>).</summary>
    public IDictionary<string, string>? WeaponCoatings { get; init; }

    /// <summary>
    /// <see cref="SpartanPriority.Asked"/> when a person asked for this render and is waiting for it: it is taken before the court exports.
    /// Null or <see cref="SpartanPriority.Background"/> (a re-render nobody waits for) is taken after them. It does not change the job's id.
    /// </summary>
    public string? Priority { get; init; }
}

/// <summary>The values of a Spartan request's <c>Priority</c>.</summary>
public static class SpartanPriority
{
    /// <summary>A person asked for the render and is waiting for it: before the court exports.</summary>
    public const string Asked = "asked";

    /// <summary>Nobody is waiting for the render: after the court exports. The same as leaving the priority out.</summary>
    public const string Background = "background";
}

/// <summary>A render job: <see cref="State"/> is queued, running, done or failed.</summary>
public sealed record SpartanJob(string Id, string State, string? Output = null, string? Error = null)
{
    public bool IsDone => State == "done";
    public bool IsFailed => State == "failed";
}

/// <summary>A Spartan in a chosen stance and in the neutral one: a GLB, a body PNG and a headshot of each.</summary>
public sealed record SpartanSetRequest : SpartanBodyOptions
{
    public required string Core { get; init; }
    public IDictionary<string, string> Armor { get; init; } = new Dictionary<string, string>();
    public IList<SpartanPart> Parts { get; init; } = new List<SpartanPart>();
    public string? Coating { get; init; }
    /// <summary>A visor title from the catalog; null or empty is the core's default visor.</summary>
    public string? Visor { get; init; }
    /// <summary>Leaves out the grime and wear zone, for a cleaner look.</summary>
    public bool DisableDamage { get; init; }

    /// <summary>A StanceId from a player's action pose item (required by the API).</summary>
    public required int Stance { get; init; }

    /// <summary>The weapon the stance holds, from the catalog: in the stance renders and the GLB's stance clip, never in the neutral pose.</summary>
    public string? Weapon { get; init; }

    /// <summary>A coating id from the weapon's <c>coatings</c>; null or empty is its default coating.</summary>
    public string? WeaponCoating { get; init; }

    /// <summary>More clips for the GLB: stance ids from the catalog's <c>poses</c>, each clip named after its pose and holding its weapon.</summary>
    public IList<int>? ExtraPoses { get; init; }

    /// <summary>Weapon name to coating id, for the weapons the extra poses hold.</summary>
    public IDictionary<string, string>? WeaponCoatings { get; init; }

    public string Size { get; init; } = "small";

    /// <summary><see cref="SpartanPriority.Asked"/> when a person asked for this set and is waiting for it (see <see cref="SpartanLoadout.Priority"/>).</summary>
    public string? Priority { get; init; }
}

/// <summary>
/// One of the files of a set: <see cref="Name"/> is glb, glb-lite (<see cref="LiteModel"/>: the GLB's light model, itself a GLB),
/// glb-phone (<see cref="PhoneModel"/>: the light model with pictures no larger than a phone shows), fp-arms (<see cref="FirstPersonArms"/>: the first-person arms, a GLB), stance-body, stance-head, neutral-body or neutral-head.
/// </summary>
public sealed record SpartanSetItem(string Name, string State, string Output, string Url)
{
    /// <summary>The <see cref="Name"/> of a set's light model. A service older than the light model has no such item.</summary>
    public const string LiteModel = "glb-lite";

    /// <summary>The <see cref="Name"/> of a set's light model with phone-sized pictures. A service older than it has no such item.</summary>
    public const string PhoneModel = "glb-phone";

    /// <summary>The <see cref="Name"/> of a set's first-person arms. A service older than the arms has no such item.</summary>
    public const string FirstPersonArms = "fp-arms";
}

/// <summary>A set's state is the worst of its items: failed, else done when all are, else running or queued.</summary>
public sealed record SpartanSet(string Id, string State, IReadOnlyList<SpartanSetItem> Items)
{
    public bool IsDone => State == "done";
    public bool IsFailed => State == "failed";
}

/// <summary>A piece of a region: <see cref="Name"/> goes in <see cref="SpartanLoadout.Armor"/>; with no name (some kits) use <see cref="SpartanPart"/> by region and permutation id.</summary>
public sealed record SpartanCatalogPiece(int Permutation, string? Name);

/// <summary>A region of a core. <see cref="Key"/> is the <see cref="SpartanLoadout.Armor"/> key; <see cref="Kind"/> is REGION, or KIT for a kit's own regions.</summary>
public sealed record SpartanCatalogRegion(string Kind, string Key, int Region, IReadOnlyList<SpartanCatalogPiece> Pieces);

/// <summary>A core: its regions, and the body types and prosthetics it can show (null from a service older than body options).</summary>
public sealed record SpartanCatalogCore(string Name, IReadOnlyList<SpartanCatalogRegion> Regions, SpartanCatalogBody? Body = null);

/// <summary>
/// What a core's body can be, each list starting with the default (<c>Medium</c>, <c>None</c>): only the options its armor has pieces for.
/// Any of Halo's values is accepted for any core; one the core lacks renders as the default.
/// </summary>
public sealed record SpartanCatalogBody(IReadOnlyList<string> BodyTypes, IReadOnlyList<string> LeftArm, IReadOnlyList<string> RightArm,
    IReadOnlyList<string> LeftLeg, IReadOnlyList<string> RightLeg);

/// <summary>
/// A weapon a stance can hold. <see cref="Tags"/> are the action pose <c>weaponTagId</c>s that mean it; <see cref="CoreType"/> is the Halo
/// weapon core (e.g. <c>WeaponCommando</c>) whose equipped theme gives its coating, null when the weapon has none; <see cref="Coatings"/> are its coating ids.
/// </summary>
public sealed record SpartanCatalogWeapon(string Name, string? CoreType, IReadOnlyList<int> Tags, IReadOnlyList<string> Coatings);

/// <summary>A pose a GLB can carry as a clip named <see cref="Name"/>: its stance id, and the weapon it holds (null for empty hands).</summary>
public sealed record SpartanCatalogPose(string Name, int Stance, string? Weapon);

/// <summary>What a loadout may name. <see cref="PendingCores"/> are still importing and join when their import is done.</summary>
public sealed record SpartanCatalog(IReadOnlyList<SpartanCatalogCore> Cores, IReadOnlyList<string> Coatings, IReadOnlyList<string> Visors, IReadOnlyList<string> PendingCores,
    IReadOnlyList<SpartanCatalogWeapon>? Weapons = null, IReadOnlyList<SpartanCatalogPose>? Poses = null);

/// <summary>What to export: a Forge map file, whole, or as far around its court (the map's origin) as <see cref="Radius"/> says.</summary>
public sealed record ForgeCourtRequest
{
    /// <summary>The map file (<c>map.mvar</c>), at most 32 MB; sent as base64.</summary>
    public required byte[] Map { get; init; }

    /// <summary>
    /// The map's baked light probes (<c>lightprobes.blob</c>, kept beside the map's file), at most 32 MB; sent as base64. Null (the
    /// default) for a map without them: the court then has no <c>lightProbes</c> in its environment. An older API leaves them out.
    /// </summary>
    [System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    public byte[]? LightProbes { get; init; }

    /// <summary>
    /// Null (the default): the whole map. Else engine units (10 ft each) around the map's origin, measured on the ground,
    /// 1 to 1000 unless the API is set otherwise; the API exports in whole units, so 30 and 30.2 are the same court.
    /// </summary>
    public double? Radius { get; init; }

    /// <summary>Draco-compressed meshes: a file several times smaller, which a three.js <c>GLTFLoader</c> reads only with a <c>DRACOLoader</c> set.</summary>
    public bool Draco { get; init; }
}

/// <summary>
/// A court export: <see cref="State"/> is queued, running, done or failed. A court the API refused before (the map or the radius can never
/// give one: <see cref="Error"/> says why) is failed in the answer to the submit itself. Once done, of the map's <see cref="Objects"/> within the radius
/// <see cref="Placed"/> are in the GLB and <see cref="Skipped"/> are not because the API's game data lacks their model (the rest have nothing
/// to show); <see cref="Models"/> is how many different models were read for them.
/// </summary>
public sealed record ForgeCourtJob(string Id, string State, string? Error = null, int? Objects = null, int? Placed = null, int? Skipped = null, int? Models = null)
{
    /// <summary>The GLB is ready (<see cref="InfiniteSpartanRenderClient.GetCourtFileAsync"/>).</summary>
    public bool IsDone => State == "done";

    /// <summary>The export failed; <see cref="Error"/> says why.</summary>
    public bool IsFailed => State == "failed";
}

/// <summary>A whole match being made into a Blender file: <see cref="State"/> is queued, running, done or failed.</summary>
public sealed record MatchBlendJob(string Id, string State, string? Error = null)
{
    /// <summary>The file is ready (<see cref="InfiniteSpartanRenderClient.OpenMatchFileAsync"/>).</summary>
    public bool IsDone => State == "done";

    /// <summary>It could not be made; <see cref="Error"/> says why.</summary>
    public bool IsFailed => State == "failed";
}
