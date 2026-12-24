using System.Text.Json.Serialization;

namespace InfiniteSpartanRender;

// What playerclips.py is asked for: the clips of one weapon class, with or without the crouched ones; or, FirstPerson, the
// first-person clips of the class (firstperson.py), which have no crouched set of their own.
public sealed record AnimationsJob(string WeaponClass, bool Crouch,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)] bool FirstPerson = false);

public static class SpartanAnimations
{
    // The weapon classes gameplay.py knows the clips of (its WEAPON_CLASSES; firstperson.py's GRAPHS has the same).
    public static readonly IReadOnlyList<string> WeaponClasses = ["hammer", "sword", "ball"];

    // Beside them, for the third-person clips alone: what every Spartan does whatever they hold (the recorded deaths, the
    // lean) and how their ragdoll is made (playerclips.py's SHARED).
    public const string Shared = "shared";

    // What GET /spartan-animations has a file for.
    public static readonly IReadOnlyList<string> Files = [.. WeaponClasses, Shared];
}

public enum AnimationsState { Ready, Building, QueueFull, NoData, Failed }

// What GET /spartan-animations finds: the file when it is Ready, otherwise why not and how many seconds to wait
// before asking again (null: asking again soon will not help).
public sealed record AnimationsAnswer(AnimationsState State, string? Path = null, int? RetryAfter = null);
