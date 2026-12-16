# Infinite Spartan Render

A small web API that renders a Halo Infinite Spartan, or exports it as a 3D model, from a loadout. It runs
[Ekur](https://github.com/TheHaloArchive/ekur) inside headless Blender 5.0.1 (Cycles, CPU) and caches every result.

The game data (models, materials, bitmaps) is not in this repository or image: mount an Ekur data folder read-only at
`/data`, and a writable volume at `/cache`.

## API

A render takes minutes, so requests are jobs.

```
POST /spartans
{
  "core": "Mark VII",
  "armor": { "helmet": "<permutation name>", "<region>": "<permutation name>" },
  "parts": [ { "region": -592012529, "permutation": 1704860283 } ],   // optional: pieces by the game's ids
  "coating": "1120495519",
  "visor": "2024 FaZE Launch",
  "bodyType": "Small",  // optional: Small | Medium | Large; left out = Medium
  "leftArm": "Half",    // optional prosthetics: arms None | Extremity | Half | Full, legs (leftLeg, rightLeg) None | Full; left out = None
  "output": "png",     // png | glb
  "size": "small",     // small | full; a glb can also be lite, the light model (below)
  "framing": "body",   // body | head (head frames the helmet)
  "stance": 39388885,  // optional StanceId of a player's action pose; left out = the default relaxed stance
  "weapon": "VK78 Commando Rifle",   // optional, a name from the catalog's `weapons`, held in the right hand
  "weaponCoating": "-976095822"      // optional, one of that weapon's `coatings`; left out = its default coating
}
-> 202 { "id": "...", "state": "queued", "output": "png" }

GET /spartans/{id}        -> { "id", "state": queued|running|done|failed, "error" }
GET /spartans/{id}/file   -> the PNG or GLB (404 until done)
```

A whole Spartan, in a chosen stance and in the neutral one, is one request:

```
POST /spartan-sets
{ "core": "Mark VII", "armor": {}, "coating": "1120495519", "stance": 39388885, "weapon": "VK78 Commando Rifle", "size": "small" }   // stance is required
-> 202 { "id", "state", "items": [ { "name", "state", "output", "url" } ] }

GET /spartan-sets/{id}    -> the same; state is the worst of the six: failed, else done when all are, else running or queued
```

The six items are `glb`, `glb-lite`, `stance-body`, `stance-head`, `neutral-body` and `neutral-head`; the GLB is one skinned model with the game rig and three animation clips: `neutral` and `stance` (the game's full animations, at 30 frames a second; a PNG shows the first frame) and our own, scripted here: `Floss` (`blender/floss.py`) and `Dab`, `Salute` (held still), `Wave`, `Teabag`, `Twerk`, `Nod`, `Clap` and `Impatient` (`blender/clips.py`, a table of key poses each), so anyone can pose it or add their own animations; each
`url` is a `/spartans/{id}/file`. They are ordinary jobs (the same cache, queue and limits), so a set whose pieces were
rendered before costs nothing, and a GLB takes minutes. Sets, like jobs, do not survive a restart: post again.

The game's own third-person clips, for a viewer that moves many Spartans, are one file a weapon class instead of a
part of every model:

```
GET /spartan-animations/{weaponClass}          // hammer | sword | ball; ?crouch=true adds the crouched clips
-> 200 model/gltf-binary
-> 503 { "error" } with Retry-After while the file is being made (once; ask again), or when the queue is full
-> 503 { "error" } without Retry-After when the data folder has no animations; 404 for another weapon class; 500 when making it failed
```

The GLB has no mesh: the armature and the 120 bones every Spartan model has (the same names, rest pose and scale as a
Spartan GLB, facing +X with +Y up) and one animation a clip, named as the game names it (`mode:weapon_class:action`):
`combat:hammer:idle`, `locomote_run_front` and the other seven directions, `locomote_walk_*`,
`sprint:hammer:move_front_fast`, `turn_left`, `turn_right`, `airborne_arc`, `land_hard`, `crouch:hammer:slide`,
`dodge_front|back|left|right` (the thruster), `combat:any:airborne_dead` and `landing_dead`, and the melee clips
`melee_lunge`, `melee_lunge_unaimed`, `melee_lunge_airborne`, `melee_dash`, `melee_strike_dash`, `ready`, `put_away`
(the ball has `melee_strike_1` and `throw_ball` of its own). Tracks are named by bone, so a clip plays on any Spartan
model: in three.js, `new AnimationMixer(spartan.scene).clipAction(clip)`. Each animation's `extras` (three.js:
`clip.userData`) say what it is:

| field | |
|---|---|
| `layer` | `base`: a whole-body pose. `replacement`: played over a base clip; it has tracks only for the bones it takes over, and the others go on playing the base clip |
| `loop` | whether the clip repeats; its last key is its first pose again |
| `upperBodyOnly` | a replacement that leaves the pelvis and the legs to the base clip |
| `duration` | seconds |
| `speed`, `direction` | the clip's travel over the ground, taken out of it (the Spartan stays over its origin; the viewer moves the model): metres a second, and degrees to the left of straight ahead (0 forward, 90 left, 180 back, -90 right; absent when it stays in place) |
| `turn` | degrees the clip turns the Spartan to the left, taken out of it likewise (absent when it does not turn) |

The scene's `extras` have `weaponClass`, `crouch`, `frameRate` (30, what the game's frames are taken to be), `lowerBodyBones`
(the bones `upperBodyOnly` is about) and `missing` (clips the data folder lacks, left out). The clips come from
`<data folder>/anims/spartan_armor/{base,replacement}/anim_<id>_*.ekuranim`, `<id>` being the 32-bit MurmurHash3 of the
clip's name (`blender/gameplay.py`). The repeated last frame of a game clip is dropped, a bone that stays at its rest pose
has no track, a track that never changes has one key, and slow clips are keyed further apart (never more than half a
degree from the game's pose). The file is made in the render queue (never beside a render) and kept as
`<cache>/animations/<weaponClass>[-crouch]-<key>.glb`, the key covering the script and the game data. The game's aim
overlays (additive poses by pitch and yaw) are not exported yet.

`GET /catalog` lists what a loadout may name:

```
{ "cores": [ { "name": "Mark VII", "regions": [ { "kind": "REGION", "key": "helmet", "region": -592012529,
                "pieces": [ { "permutation": 123, "name": "Mark VII" }, { "permutation": 456, "name": null } ] } ],
               "body": { "bodyTypes": [ "Small", "Medium", "Large" ], "leftArm": [ "None", "Extremity", "Half", "Full" ],
                         "rightArm": [ "..." ], "leftLeg": [ "None", "Full" ], "rightLeg": [ "..." ] } } ],
  "coatings": [ "-1973444192", "..." ],   // style ids, the `coating` field
  "visors": [ "...titles..." ],
  "weapons": [ { "name": "VK78 Commando Rifle", "coreType": "WeaponCommando", "tags": [ -40348340 ], "coatings": [ "..." ] } ],
  "poses": [ { "name": "Captain's Pride", "stance": -1420523120, "weapon": "Energy Sword" } ],
  "pendingCores": [ "Chimera" ] }          // still importing; they join when their import is done
```

Shoulder pads are listed under `l_shoulder_pad` and `r_shoulder_pad`, and a core's chest, wrist, hip and helmet attachments under
`chest_attachment`, `wrist_attachment`, `hip_attachment` and `helmet_attachment` (their ids stand for the name only: ask for them in `armor`,
not `parts`); a loadout without one wears none. Every core's `helmet` region lists every core's helmets: one the core's import lacks is borrowed
from a core that has it (which makes that core's import first, if none is saved).

A piece of a REGION with a `name` goes in `armor` under its region `key` (a KIT region's pieces go in `parts`); a piece with `name` null (some kits) goes in `parts` by
`region` and `permutation`. `kind` is REGION, or KIT for a kit's own regions. A core's entry is written by the start-up
warm-up from its saved import, so right after a start some cores are in `pendingCores`.

The id is a hash of the loadout and of the Blender script, so asking again returns the cached file, and a changed script never serves files an older one made. `parts` addresses a piece by the game's model region id and permutation id, for pieces that have no name (some kits). One
entry per region; it wins over `armor` for that region, and a part that matches no mesh fails the render. A region left out of `armor` gets the core's
default piece; `coating` left out gets the default coating; `visor` left out gets the core's default visor, and a title not in the catalog's `visors` is refused.

A body type and the prosthetics are Halo's own options (the names its customization gives a player's `SpartanBody`), and a set
gives them to all six renders. Each core's theme says which pieces each option puts in place of the base body (Medium, no
prosthetics): `blender/bodies.json`, taken from the nine themes' `CoreRegionData` (`BodyTypeSmallOverrides`,
`BodyTypeLargeOverrides`, `Prosthetic{Left,Right}{Arm,Leg}Overrides`; the themes are named in each entry). The body type goes first,
then each limb, so a prosthetic wins a region both name (a full arm takes the shoulder) and replaces the glove; permutation 0 empties a
region. A piece the data folder lacks leaves the base piece (Ekur's own vanity import does the same): Rakshasa's and HAZMAT's body
types each miss three, Mark IV's half arms and hands one each. Yoroi, Eaglestrike and Chimera have no body types. A core's
`body` in the catalog lists only what it has; any of Halo's values is accepted for any core, and one the core lacks is the default
render (the same id and file), so a client can send a player's body as Halo gives it.

Before a clip of ours changes, look at it from every side: `blender/clip_review.py` takes a GLB the service made and writes one sheet a clip (front, back, left, right and top views of frames spread over it, each arm and the shoulder armour painted a flat colour), and the `clip-review` label on a PR runs it in CI (`clip-review.yml`).

A stance holds a weapon: the action pose item's `weaponTagId` is one of a catalog weapon's `tags`, and that weapon's `coreType` names the
player's Halo weapon core whose equipped theme gives its coating (null for weapons with no customization). `weapon` puts it in the right hand;
in a set it is in the stance renders and the GLB's `stance` clip only, never in the neutral pose. The list is `blender/weapons.json`;
a weapon is in the catalog once its model is in the data folder.

A `glb` (or a set's GLB) can carry more clips: `extraPoses` lists stance ids from the catalog's `poses` (`blender/poses.json`), and each
clip is named after its pose and holds that pose's weapon, in the coating `weaponCoatings` (weapon name to coating id) gives it, else its
default. Each weapon is baked once per coating and reused. Every clip is a whole animation, so each extra pose
adds time to a model even with its weapon baked: with the stance and seven extra poses, keying and exporting take about
a minute.

| size  | png                    | glb                                              |
|-------|------------------------|--------------------------------------------------|
| small | 700x1000, 48 samples   | textures at most 1024 px                         |
| full  | 2100x3000, 128 samples | original textures                                |
| lite  | -                      | the light model: one mesh, one atlas, one clip   |

The light model (`"output": "glb", "size": "lite"`, and a set's `glb-lite` item) is the same Spartan for a viewer that shows
several at once, where the model's 100,000 and more triangles, dozens of skinned meshes and around a hundred textures each
are too much: about 22,000 triangles (19,000 for the Spartan, 3,000 for the weapon in its hands), 2 to 3 MB. Each part
is welded and decimated (`blender/lite.py`: inside its UV islands first, across their borders only for what is still over
its budget; no part of the Spartan goes below 150 triangles, none of the weapon below 60; an energy sword's blade keeps half
of its own, outside the budget), the Spartan's parts are joined into one
skinned mesh named `Spartan` and the weapon's into one named after the weapon, on the same grip bone; both wear one
material whose textures are one 1024 px atlas a map (colour, roughness and metal, normals, and light when a part glows),
each part's baked textures scaled to a square of at most 256 px in it, the black a bake leaves between UV islands filled
from its surroundings. The skeleton is the model's, bone for bone, in
the same place and scale, and the only clip is `stance` (the neutral stance when none was chosen), holding the weapon and
keyed every second frame (15 a second).
It is plain glTF 2.0 with JPEG textures: no mesh or texture compression to decode. An energy sword's blade stays its own
mesh with the model's `PLAYGRIFBALL_energy_sword` extension. From a few metres it reads as the model; up close its
silhouette is coarser (most on a weapon's thin parts) and its textures softer. It is a job like any other, with its own
id and file; a model's run writes its waiting light model too (the scene is built and baked: about ten seconds more),
which is how a set makes it, and asked for alone it reuses the model's baked textures.

A PNG has a transparent background (RGBA); the scene is still lit by the grey world.

## Settings (`Render:` section / `Render__X` environment)

`BlenderPath`, `ScriptPath`, `AnimationsScriptPath` (`/app/blender/gameplay.py`), `CacheDirectory` (`/cache`), `WorkDirectory` (`/tmp/render`), `MaxConcurrentJobs` (1; a
render needs several GB of RAM), `MaxQueued` (20; more gets 503), `SubmitsPerMinute` (60 per address; more gets 429),
`CacheDays` (30; older results are deleted), `TimeoutSeconds` (1800), `WarmImports` (true), `Cores`, `WeaponsPath`, `PosesPath`,
`BodiesPath` (`/app/blender/bodies.json`).

Jobs are held in memory: after a restart an unfinished job answers 404 and the client posts the loadout again (finished
results are still in the cache). A render that cannot load all its materials fails rather than being cached degraded.

## Not done yet

- GLB output is untested against real data: Blender's glTF exporter only reads Principled shaders, and Ekur's layered
  materials may need baking first.
- No listing of the pieces and coatings a core has, and no gamertag input.
- Only the default pose and camera.

Licensed MIT; Ekur is GPL-3.0 and is fetched at image build time.

## Operations

- **Swagger**: `/swagger` (OpenAPI 3.2 at `/swagger/v1/swagger.json`).
- **Health**: `/health/live` runs no checks; `/health/ready` checks that Blender, the mounted data (`Render:DataDirectory`) and a writable cache are there.
- **Telemetry**: metrics and traces go out over OTLP only, configured by the standard `OTEL_*` variables and on when `OTEL_EXPORTER_OTLP_ENDPOINT` is set. Metrics: `spartan_render.jobs` (by `outcome`: done, failed, cancelled, cached, rejected, joined; an animation export also has `kind`: animations), `spartan_render.duration` (seconds), `spartan_render.queue_depth`, `spartan_render.phase_duration` (seconds, by `phase`: import, materials, pose, mesh, bake, export, lite, scene, render, and `output`; a bake is one sample per mesh and texture, so sum it); the same stages are events on the `render` span; each render is one `render` span.
- **Client address**: behind a proxy, set `ForwardedHeaders:KnownIPNetworks` (or `KnownProxies`, `ForwardedForHeaderName`) so the submit rate limit counts real clients.
- **Helm chart**: `charts/infinite-spartan-render` (one replica, Recreate, read-only root, the game data PVC mounted read-only at `/data`, a cache PVC, NetworkPolicy, Traefik IngressRoute, PrometheusRule). CI lints, unit-tests and schema-checks it.

## .NET client

`PlayGrifball.InfiniteSpartanRender.Client` (`src/PlayGrifball.InfiniteSpartanRender.Client`, see its README) is a typed
`HttpClient` for this API. It is published to nuget.org and GitHub Packages with each release whose commit changed the
client, at the release's version (`publish.yml`, called by `helm-chart.yml`).

Importing a core takes minutes and does not depend on the loadout or stance, so the imported scene is saved as
`<cache>/imports/<core>-<key>.blend` (the key covers the core, Blender and the Ekur manifest) and later jobs for that
core open it. A GLB's baked textures depend neither on the stance nor on the rest of the loadout: each armor piece's
are kept in `<cache>/bakes/<key>/`, the key being the piece (its object, region and permutation), the core, the
coating, the visor, damage, its texture size and the Blender script; a held weapon's per weapon and coating. A GLB in
another stance, or with another helmet, loads every piece it shares with an earlier one and bakes only the rest. The service warms every core in `Cores` at startup (one at a time, in a job slot) and daily, so the first request
for a core does not wait for its import (a core already saved is only touched, with no import or open); `WarmImports` (default true) turns that off. The game data joins every key: its
files' paths, sizes and times, hashed once at startup, are part of the render ids and of the import and bake keys, so a
changed data folder never reuses an old file (restart the service after changing it). Files made with another
renderer or other data are deleted at startup instead of waiting: `<cache>/generation.json` records the renderer
and the data the cache was made with, and when either differs the old renders, bakes and catalogs go at once, the
imported cores too when the data changed; after each warm that opens every core in `Cores`, those cores' imports under
older keys (another Blender or Ekur) go as well. Files not written for `CacheDays` are swept.

The stance is a Halo animation: a player's `actionPosePath` item (gateway `gamecms/item`) carries a `StanceId`, and
the file `anim_<StanceId>_*.ekuranim` must be in `<data folder>/stances/`. A GLB keeps the
skeleton and the whole animation; its textures are baked.
