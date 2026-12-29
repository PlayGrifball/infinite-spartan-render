# Infinite Spartan Render

A small web API that renders a Halo Infinite Spartan, or exports it as a 3D model, from a loadout, and exports the court of a
Forge map as a 3D model. It runs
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
  "priority": "asked",  // optional: asked = a person is waiting for this render; background or left out = nobody is (see The queue)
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

GET /spartan-sets/{id}    -> the same; state is the worst of the seven: failed, else done when all are, else running or queued
```

The eight items are `glb`, `glb-lite`, `glb-phone` (the light model's phone copy, below), `fp-arms` (the first-person arms, see First person), `stance-body`, `stance-head`, `neutral-body` and `neutral-head`; the GLB is one skinned model with the game rig and three animation clips: `neutral` and `stance` (the game's full animations, at 30 frames a second; a PNG shows the first frame) and our own, scripted here: `Floss` (`blender/floss.py`) and `Dab`, `Salute` (held still), `Wave`, `Teabag`, `Twerk`, `Nod`, `Clap` and `Impatient` (`blender/clips.py`, a table of key poses each), so anyone can pose it or add their own animations; each
`url` is a `/spartans/{id}/file`. They are ordinary jobs (the same cache, queue and limits), so a set whose pieces were
rendered before costs nothing, and a GLB takes minutes. Sets, like jobs, do not survive a restart: post again.

The game's own third-person clips, for a viewer that moves many Spartans, are one file a weapon class instead of a
part of every model:

```
GET /spartan-animations/{weaponClass}          // hammer | sword | ball; ?crouch=true adds the crouched clips; or shared: what no weapon changes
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
(the ball has `melee_strike_1` and `throw_ball` of its own), `idle_reset` (settling the feet after a stop),
`locomote_walk_inplace`, `locomote_walkslow_*`, and the aim overlays `aim_still_up`, `aim_airborne_arc_up` and
`aim_locomote_run_front|back|left|right_up`. Tracks are named by bone, so a clip plays on any Spartan
model: in three.js, `new AnimationMixer(spartan.scene).clipAction(clip)`. Each animation's `extras` (three.js:
`clip.userData`) say what it is:

| field | |
|---|---|
| `layer` | `base`: a whole-body pose. `replacement`: played over a base clip; it has tracks only for the bones it takes over, and the others go on playing the base clip. `overlay`: poses to choose among, one a key, each bone's key a turn (and a move) to put after its own in the clip under it: `rotation * key` |
| `loop` | whether the clip repeats; its last key is its first pose again |
| `upperBodyOnly` | a replacement that leaves the pelvis and the legs to the base clip |
| `duration` | seconds |
| `speed`, `direction` | the clip's travel over the ground, taken out of it (the Spartan stays over its origin; the viewer moves the model): metres a second, and degrees to the left of straight ahead (0 forward, 90 left, 180 back, -90 right; absent when it stays in place) |
| `aims` | an overlay's keys in order: the degrees to the left and up each aims (or, for the lean, speeds up) |
| `travels`, `ragdoll`, `drops` | a recorded death: its travel over the ground is left on the root bone `b_pedestal`; the seconds at which the game's ragdoll takes over (where the clip ends) and the weapon is let go |
| `turn` | degrees the clip turns the Spartan to the left, taken out of it likewise (absent when it does not turn) |

The scene's `extras` have `weaponClass`, `crouch`, `frameRate` (30, what the game's frames are taken to be), `lowerBodyBones`
(the bones `upperBodyOnly` is about) and `missing` (clips the data folder lacks, left out). The clips come from
`<data folder>/anims/spartan_armor/{base,replacement}/anim_<id>_*.ekuranim`, `<id>` being the 32-bit MurmurHash3 of the
clip's name (`blender/gameplay.py`). The repeated last frame of a game clip is dropped, a bone that stays at its rest pose
has no track, a track that never changes has one key, and slow clips are keyed further apart (never more than half a
degree from the game's pose). The file is made in the render queue (never beside a render) and kept as
`<cache>/animations/<weaponClass>[-crouch]-<key>.glb`, the key covering the script and the game data. 

`/spartan-animations/shared` is one more such file, for every weapon: the sixteen recorded deaths,
`death:<soft|hard>:<front|left|right|back>:<gut|head>` (the game's own names for them are not known; the words are what its
animation graph plays them for), and `lean:any`, the overlay of speeding up and braking. Its scene's extras also have
`ragdoll` (the data folder's `spartan_ragdoll.json`, absent and named in `missing` when it has none; it is part of no other key, so adding it makes no Spartan or court again: the game's own physics model of a Spartan in metres, kilograms and degrees):

| field | |
|---|---|
| `bodies` | sixteen rigid bodies, each in its bone's own axes: `bone`, `mass`, `center` of mass, `inertia` about it, `drag` (linear, angular), and `balls`, the spheres `[x, y, z, radius]` its shape is spanned by (a capsule's two ends; a hull's outermost corners) |
| `joints` | ball joints: `bone` hangs from `to` at the point `at` in the latter's axes, with the axes `along` and `side` in each of the two bones, and limits `twist`, `cone`, `plane` (least, most) |
| `hinges` | knees and elbows: the same axes, `bend` (least, most) |
| `pairs` | the bodies, by index, that stop each other |

Sizes: hammer 1.87 MB, sword 1.67 MB, ball 1.56 MB, shared 0.77 MB.

The ball of a ball game (Forge's Generic Ball, the Grifball ball) is a model of its own, for a viewer that draws it where the film has it:

```
GET /objects/ball
-> 200 model/gltf-binary
-> 503 { "error" } with Retry-After while the file is being made (once; ask again), or when the queue is full
-> 503 { "error" } without Retry-After when the data folder has no Forge object list; 500 when making it failed
```

The GLB is the game's own ball model (3,920 triangles, one mesh of three primitives, about 165 KB) with its materials baked into
256 px textures (the light model's tile size) as the courts' are, plain glTF with JPEG textures. The scene has a node `court`
(it carries the game's unit, 3.048, and the turn into y-up) whose one child is the node `ball`: `scene.getObjectByName("ball")`.
The ball is about 0.30 m across, centred on its origin, its band along the equator (y up). It is made by the court script told to
export the ball alone (`blender/court.py`, a job `{ "Object": "ball" }`: the ball placed at the origin as a map would place it, then
the court's own materials and export), in the render queue with the animation files (first in line, as they are) and kept as
`<cache>/objects/object-ball-<key>.glb`, the key covering the court script, `forge.py`, `rig.py` and the game data. A court
leaves the map's ball out, as before.

`GET /objects/thruster` is the game's Thruster, the armor ability on a Grifball player's lower back, answered, made and kept
the same way (`{ "Object": "thruster" }`): 1,660 triangles in one mesh with one material, about 145 KB, its node named
`thruster`, in its own axes (its long side across, its lights on top) and at its real size, 0.35 m wide. Its two lights are the
material's emission (`KHR_materials_emissive_strength`): in the game an effect draws them. The game hangs it on a Spartan's
`b_pelvis` at the body's marker `equipment`. It is not one of Forge's objects: a data folder without its model answers 503
without Retry-After.

`GET /objects/sounds` is the weapons' own sounds for a replay (the Gravity Hammer's swing and blast, the Energy Sword's lunge,
the drawing of each), the data folder's `sounds/replay.glb` as it is: a GLB with no scene, whose binary chunk is one MP3 of
every recording. `extras.sounds` says where each is: `{ "type": "audio/mpeg", "events": { "hammerBlast": [ [ [from, seconds],
... ], ... ] } }`, an event's layers (which sound together), each a list of recordings to pick one of. Like the models, the sounds
are the game's: they are made from your own copy and are not in this repository. 503 without Retry-After when the data folder has none.

`GET /objects/medals` is the game's own pictures of its medals, the same way (`medals/medals.glb`): a GLB with no scene whose one image is a WebP
of all of them side by side, and whose `extras.medals` has their `size`, the `columns` and the `list` (name, difficulty and place of each), in the order
a film names medals by.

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
gives them to all seven renders. Each core's theme says which pieces each option puts in place of the base body (Medium, no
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
default. The light model (below) carries those weapons too, hidden, but not the clips. Each weapon is baked once per coating and reused. Every clip is a whole animation, so each extra pose
adds time to a model even with its weapon baked: with the stance and seven extra poses, keying and exporting take about
a minute.

| size  | png                    | glb                                              |
|-------|------------------------|--------------------------------------------------|
| small | 700x1000, 48 samples   | textures at most 1024 px                         |
| full  | 2100x3000, 128 samples | original textures                                |
| lite  | -                      | the light model: one mesh, one atlas, one clip   |

**The light model is compressed, and has a phone copy.** After the export, Node runs `blender/optimize/spartan.mjs` on it (as
the court's step, in the same image): its meshes are compressed with `EXT_meshopt_compression` by meshopt's filters (no
quantizing, which would move an animated node's mesh onto a new nameless child: a viewer finds a weapon by its node), about
half the file, and a copy whose pictures are 128 px at most (`blender/optimize/phone.mjs`, a box filter; a phone shows a
Spartan's pictures at that size) is written beside it, `x.phone.glb`: a phone never downloads, or decodes, a 2048 px atlas
it would only shrink (eight decoded at once were more memory than a phone's tab has). The copy is the set's `glb-phone`
item: the light model's job's file with `?phone=true`, not a render of its own. The `PLAYGRIFBALL_energy_sword` extension
is kept through both. A step that fails never fails the light model: the plain file stays (`ISR_LITE_OPTIMIZE_FAILED` in
the log) and `?phone=true` gives the light model itself.

**A Spartan's PNG pictures are lossless WebP.** Last, Node runs `blender/optimize/pictures.mjs` over the models the job
wrote (the model with its light model, or the first-person arms): each PNG becomes a lossless WebP, every channel of every
pixel as it was, where that is smaller, under `EXT_texture_webp`, which three.js's `GLTFLoader` reads. Textures keep their
numbers and all else is copied byte for byte; JPEG pictures, and the phone copy, stay as they are. A step that fails keeps
the plain files (`ISR_PICTURES_OPTIMIZE_FAILED` in the log).

The light model (`"output": "glb", "size": "lite"`, and a set's `glb-lite` item) is the same Spartan for a viewer that shows
several at once, where the model's 100,000 and more triangles, dozens of skinned meshes and around a hundred textures each
are too much: about 50,000 triangles for the Spartan (`lite.TRIANGLES`) and, for each weapon it carries, about 8,000
(`lite.WEAPON_TRIANGLES`; an energy sword's blade is outside that budget). With its coatings (Coatings) a Mark VII with
the hammer and the sword is about 24 MB, its phone copy about 1.5 MB. Each part
is welded and decimated (`blender/lite.py`: inside its UV islands first, across their borders only for what is still over
its budget; no part of the Spartan goes below 150 triangles, none of a weapon below 60; an energy sword's blade keeps half
of its own, outside the budget), the Spartan's parts are joined into one
skinned mesh named `Spartan` and each weapon's into one named after the weapon; all wear one
material whose textures are one 1024 px atlas a map (colour, roughness and metal, normals, and light when a part glows),
each part's baked textures scaled to a square of at most 256 px in it, the black a bake leaves between UV islands filled
from its surroundings. The skeleton is the model's, bone for bone, in
the same place and scale, and the only clip is `stance` (the neutral stance when none was chosen), holding the weapon and
keyed every second frame (15 a second).

*Weapons and clip.* The light model is a theater's, and a theater moves it with the game's Grifball clips: its one clip is
the `neutral` pose (shown only until those arrive), and it carries Grifball's weapons alone, the hammer and the sword,
each placed in the hand by the first pose of `extraPoses` that holds it (a request's `extraPoses` and
`weaponCoatings`: Grifball's hammer and sword are the poses that hold them), in the coating the request gives it. The
stance's own weapon (a rifle, say) is not carried: no Grifball player holds it. Each is one node under the right-hand
grip bone `b_r_grip`:

| | |
|---|---|
| node name | `weapon:<weapon name>`, e.g. `weapon:Gravity Hammer`, `weapon:Energy Sword` (a loader may rewrite a node's name: three.js turns it into `weaponGravity_Hammer`) |
| `extras` (three.js: `node.userData`) | `{ "weapon": "<weapon name>" }`: the name as the catalog's `weapons` gives it. **Find a weapon by this**, `scene.traverse(o => o.userData.weapon === "Gravity Hammer")`, never by node name |
| children | the weapon's mesh (named after the weapon) and, for an energy sword, its blade mesh with the `PLAYGRIFBALL_energy_sword` extension |
| at rest | scale 0: hidden. Its translation and rotation are where the hand holds it, the same as in the full model's clip for that pose |
| shown | scale (1, 1, 1): a viewer hides a weapon with `node.visible = false` and shows one with `node.visible = true; node.scale.set(1, 1, 1)`. The `neutral` clip shows none |

A viewer that shows one weapon at a time (the hammer or the sword the film names, none for the ball carrier) hides every
node whose `userData.weapon` is set, then shows the one it wants. `extraPoses` and `weaponCoatings` are part of the light model's id, so a Spartan asked for with other poses or
coatings is another file. Each weapon's textures share the atlas (a weapon's tiles are the same size as the Spartan's parts').

Its meshes are compressed: a viewer needs a meshopt decoder (`EXT_meshopt_compression` is required; three.js:
`GLTFLoader.setMeshoptDecoder(MeshoptDecoder)`). Its baked atlases are JPEG; its coatings' pictures PNG and JPEG. An energy sword's blade stays its own
mesh with the model's `PLAYGRIFBALL_energy_sword` extension. From a few metres it reads as the model; up close its
silhouette is coarser (most on a weapon's thin parts) and its textures softer. It is a job like any other, with its own
id and file; a model's run writes its waiting light model too (the scene is built and baked: about ten seconds more),
which is how a set makes it, and asked for alone it reuses the model's baked textures.

A PNG has a transparent background (RGBA); the scene is still lit by the grey world.


## Coatings

A part's look is baked into one picture per map (the GLB's plain material: for any glTF viewer, and a phone's small
copy), but Halo Infinite draws its armour coatings per pixel: up to 7 zones and grime, each a small pattern picture and
detail normal map tiled over the part, placed by the part's masks. Baked at 512 px, a chest plate keeps a few pixels of
a pattern the game draws sharp at any distance. So each model (`glb`, `glb-lite`, `fp-arms`) also carries its parts'
coatings in the `PLAYGRIFBALL_infinite_coating` material extension (`blender/coating.py`), for a viewer to draw them
as the game does (Grif's `infiniteCoating.ts` is a port of Ekur's Halo Infinite Shader node groups):

| key | |
|---|---|
| `texCoord` | the texture coordinate set the coating is read through: the game's `UV0`, kept beside the bake unwrap. Blender's exporter writes every UV layer, layer i as `TEXCOORD_i`, so it is `UV0`'s place among the mesh's layers |
| `swatchTexCoord` | a court's only: the set the swatches are read through when it is another than `texCoord`'s (below) |
| `grimeTexCoord` | a court's only: the set a scaled block's grime is read through (below), and what says how much each of its faces is stretched; a mesh without it is not scaled, its grime is read through `texCoord`'s |
| `textures` | the part's `asg` (ambient occlusion, scratches, grime), `mask0` and `mask1` (zones 2-4, 5-7) and `normal`, as texture indices |
| `density`, `offset` | the part's texel density (how often a swatch repeats over `UV0`) and offset |
| `grime`, `scratch`, `ao`, `detailNormals` | the coating's grime and scratch amounts, the AO strength, and whether the swatches' normal maps are drawn |
| `zones` | 8: zones 1-7, then grime; each null (unused) or its `gradient` and `normal` swatch textures, their scales, its ramp colours (`top`, `mid`, `bot`), roughness (`roughness`, `roughnessBlack`, `roughnessWhite`), `metallic`, scratch colour, metallic and roughness, `emissive` and whether it is `on` |

Which coating a face wears is kept through the bake and the light model's and the arms' joins as a face attribute
(`isr_coating`), and each model's material is split by it before export: `<material>|coating:<n>` wears coating n.
The pictures are Ekur's own files, scaled: masks at 512, normal maps at 1024 and swatches at 512, in every model (the
light model is a desktop's: a phone takes its copy, which has no coating). Normal maps are JPEG; masks and swatch patterns
stay PNG, their channels being data each of their own that JPEG's colour subsampling would blur together. A court's
swatch normal maps are PNG too (`coating.COURT_JPEG_KINDS`): Blender's JPEG is 4:2:0 at any quality, which lost a third
to two thirds of the red channel's signal in a panel's engraved lines and a floor's seams.

A court carries the coatings of its baked surfaces whose nearest object stands within 60 m of the court's centre, and
of those further out that fill a view from the court (`forge.coated`, `forge.fills_view`: a surface that earns the
largest picture a far surface may have, as wide as half its distance; a map's towers, 117 m tall and 113 m off, whose
engraved panels are a swatch's normal map the game repeats over them, which no bake of them holds): a Forge block is the layered shader too, and its look is mostly a swatch the game repeats about once a
meter (the floor's tiles, each with its groove), which a bake of a floor 94 m long spreads a few texels over and draws as
one flat grey. A Forge object's own pictures (masks, ASG, normal map) unwrap all of it once through its `UV1`, which
Ekur's Forge import makes the layer a material reads; its swatches name `UV0`. So a coated court mesh keeps `UV0`,
`UV1` and the bake's layer, in that order: `swatchTexCoord` 0, `texCoord` 1, the bake 2. A court's masks are kept at
1024 (one picture holds a whole block's trims), and so is the grime's normal map of a surface that only fills a view
(`Table.once`), which the game reads once over all of it: a tower's engraved panels are that; its phone copy leaves the coatings out with their pictures.

A scaled block repeats its swatches by its size, not by its mesh's (`blender/retile.py`): the game's vertex shader hands
on the lengths the object's matrix gives a corner's tangent and bitangent, and the layered shader reads its swatches at
`(UV0 - 0.5) * lengths + 0.5` (exact). A court's floor, a block scaled 0.72 by 0.97, so has square panels an engine unit
a side, where the mesh scaled as it is would show them 0.72 by 0.97 of a unit. A layer of an object's material can leave
an axis unscaled (`uvScaleOption`); the file has one set of coordinates for all layers, scaled as the first layer's is
(`retile.option`). So each scaled object that wears a coating gets a mesh of its own. Its grime is
read through `UV1` scaled so too, which the mesh keeps as a fourth layer (`coating.GRIME_UV`, `retile.grimed`:
`grimeTexCoord` 3). A block the game builds piece by piece has that layer as well (`telescope.apply`). Set against `UV1`
it also says how much each face is stretched, whatever the grime: the shader makes the frame its swatches' normals are
read in from `UV0` as the mesh has it, unscaled, and divides both of its axes by the longer one's length, so along the
axis stretched the most the normals tilt less (exact).

## Hard light

A Forge light bridge (the court's see-through walls) is two layers the game draws with shaders Ekur has no reader
for: the panel's hard light (shader 1814234000) and a light beam added over it (1924643363). Without more, each is one
flat see-through colour (`forge.bridge_look`, `forge.beam_look`, from the dump tool's probe). Their materials also carry
the `PLAYGRIFBALL_hard_light` extension (`blender/hardlight.py`), for a viewer to draw them as the game does (Grif's
`hardLight.ts` ports both shaders' forward passes, read from their bytecode: the `shbc` tags the dump tool's probe writes
at `--probe-depth 1`, whose `$Globals` layout names every field):

| key | |
|---|---|
| `shader` | `hardLight` or `lightBeam` |
| `texCoord`, `texCoord1`, `scaleTexCoord` | the sets the layer is read through: UV0, UV1 and the object's scales per face (a beam reads UV0 alone, which all three name) |
| `values` | the shader's fields by their names in its buffer (`forge.HARD_LIGHT_FIELDS`, `forge.LIGHT_BEAM_FIELDS`), each a list of numbers |
| `textures` | its pictures by slot: `pattern`, `circuits`, `energy`, `uvd`, `edgeNoise`, `border`; a beam's `diffuse1`, `diffuse2`, `mask`, `alpha`, `uvd` |

The hard light tiles its pattern, circuits and energy as large as the object is scaled: the shader scales UV0 about its
middle by the two of the object's scales the face spans (`hardlight.face_scale`). That is per face and per placed object,
so each hard light panel has a mesh of its own, with the two scales as a UV layer. The game's colours are before its
camera's exposure, which the file does not carry. The phone copy leaves the extension out.

## Water

A Forge water plane's shader (-1926097993) does more than a glTF material can: it shows what lies under the water. The
flat look stays in the material (`forge.water_look`, see "Courts"); beside it a court's environment carries `water`
(`water.py`): for each water material (`surfaces[].material`, the material's name in the file) every field the
shader's pixel pass reads (`values`, under the shader's own names; `forge.WATER_FIELDS` has their offsets in its
buffer) and its four pictures as PNG data URIs (`pictures`: the waves' two normal layers, the noise that warps them,
the caustics), with how each is stored (`curves`, the bitmap tags' curve byte: the noise is sRGB, the others linear)
and the unit of its distances and speeds (`unitMeters`).

Exact (the pixel shader's bytecode, shbc -1053425405; D is the water's depth at the pixel along the view, in units):

- It writes an opaque surface: its own light, and the normal and roughness the game's reflection pass takes afterwards
  (the shader itself reflects nothing; its foam is its only surface colour, and a water plane has `foamAmount` 0).
- What is under it: the scene's colour behind the pixel, x (1 + caustics) x (1 - `surface_porosity`). The refraction's
  shift is at most 1 / (1280 x distance) of the picture's width, less than a pixel beyond a unit from the camera.
- Its fog colour: 0.5 x lerp(`fog_color_top`, `fog_color_btm`, saturate(`fog_blend_scale` x D + `fog_blend_bias`)),
  lit by the sun, the lights and the sky as an opaque surface is.
- cloudy = lerp(under, fog colour x light, k), k = saturate(`fog_opacity` x D)^`fog_opacity_blend` (+
  `fog_top_down_modifier` x n.v); clear = under x lerp(1, fog colour, saturate(`fog_opacity` x
  saturate(`fog_opacity_blend` x D))); the water is lerp(clear, cloudy, `fog_cloudiness`) x (1 -
  `surface_energy_loss`), plus the lights' highlights.
- Far from the camera (`vista_fade_distance`: from 60 to 150 units) it fades to its "vista": the depth to (1 - the
  global water depth picture) x `vistaWaterDepth` and what is under it to `vista_fallback_color` x light; there the
  Fresnel term is taken off it.
- Caustics: two samples of the caustics picture over the bed's own position (x `caustics_texture_transform`, one
  mirrored about a half), scrolled by 0.1 x `caustics_speed` and the noise x `caustics_noise_offset_multiplier`; their
  sum x `caustics_color` x light x `caustics_opacity` x saturate(`caustics_depth_falloff` x D) / (1 + `fog_opacity` x D).
- Waves: the two normal pictures at the world position x their transforms, scrolled by `waterLayer1_scrolling` and
  `waterLayer2_scrolling` x `water_normal_scrolling_speed`, cross-faded by a triangle wave of period 1 / (0.05 x
  `flow_blend_period`) s, their place warped by the noise (0.02 x `normalWarpIntensity`); as strong as
  `water_normalIntensity` x lerp(`normalIntensityNear`, `normalIntensityFar`, by the distance from
  `normalIntensityStart` to `normalIntensityEnd`) x saturate(D / `waterEdgeFadeNormal`).

Not read: the unit of the shader's clock (taken as seconds) and what the game's reflection pass does with the water.

## First person

A replay's first-person view, as the game's theater shows it: the watched player's own arms (their gloves, lower and
upper arms, shoulders and pads in their coating), their Gravity Hammer or Energy Sword in those hands, and the game's
own first-person animations. Two files: the clips, one a weapon class, and the arms, one a player (a set's `fp-arms`).

```
GET /first-person-animations/{weaponClass}     // hammer | sword | ball
-> 200 model/gltf-binary
-> 503 { "error" } with Retry-After while the file is being made (once; ask again), or when the queue is full
-> 503 { "error" } without Retry-After when the data folder has no first-person animations; 404 for another weapon class; 500 when making it failed
```

Made and kept like `/spartan-animations` (the render queue's first class, `<cache>/animations/fp-<weaponClass>-<key>.glb`,
the key covering `playerclips.py`, `gameplay.py`, `firstperson.py`, `vecmath.py` and the game data). Hammer 628 KB, sword 625 KB, ball 370 KB.

**The skeleton.** No mesh: the node `spartan_fp_Armature` (scale 3.048, Halo units to metres) and the 80 bones of the game's
first-person model `spartan_fp` (`b_pedestal` the root, `b_base`, the arms and fingers, `b_camera_control`, `b_aim_pitch`,
`b_aim_yaw`) plus the weapon's root `b_c_root` under `b_r_hand`: the same names, hierarchy, rest pose and scale as the
`fp-arms` model, so `new AnimationMixer(arms.scene).clipAction(clip)` plays a clip on any player's arms. The files name
the weapon's root by the hash of its name only (439055045, MurmurHash3 of `b_c_root`). The clips also key the weapon's
own bones under it, but never move them (each stays at its parent): they are the weapon's business, so they are left out
and each weapon hangs from `b_c_root` at its model's own origin. The root faces +X with +Y up, as the third-person file.

**The camera.** `b_camera_control` is the eye: put the camera at its world position and turn it so the camera looks along
the bone's +X with the bone's +Z up (three.js: `camera.quaternion = boneWorldQuaternion * q`, `q` the rotation whose
matrix has the columns (0, -1, 0), (0, 0, 1), (-1, 0, 0)), and place the arms' root where the player's eye is, turned to
where they look. The clips move the bone a little (a strike's shake, a landing's dip): following it is the game's camera
motion. The data has no first-person field of view; the pictures use 78 degrees across, the game's default field of view.

**The clips**, each named by its action (the game's name is `first_person:<action>`, its file
`anims/spartan_fp/<base|overlay>/anim_<hash>_<graph>.ekuranim`), with `extras` (three.js `clip.userData`): `layer`
(`base`: a whole pose; `overlay`: added over a base clip; `rest`), `loop`, `duration` (seconds; 30 frames a second):

| clip | layer | what for |
|---|---|---|
| `rest` | rest | every bone at its rest pose, one key each: the reference an overlay is added to, `AnimationUtils.makeClipAdditive(overlay, 0, rest)`, then played with `blendMode = AdditiveAnimationBlendMode` |
| `hold` | base, loop | standing with the weapon: the last pose of `ready`, held (one key a bone). **Ours, not a game clip**: every strike, lunge, dash, evade, clamber and slide starts and ends at this pose, while the game's `idle` of the hammer and the ball is a fidget at a raised pose. `extras.from` is `ready`. Crossfade (about 0.15 s) between it and an action |
| `idle` | base, loop | the game's idle loop: the sword's is its stance (at the `hold` pose); the hammer's holds the hammer high across the face and the ball's raises the ball (both fidgets, 9 s and 6.7 s) |
| `moving`, `crouch` | overlay, loop | walking, crouching |
| `sprint_enter`, `sprint_loop` (loop), `sprint_exit` | base | sprint |
| `slide_enter`, `slide_loop` (loop), `slide_exit` | base | slide |
| `evade_front`, `evade_back`, `evade_left`, `evade_right` | base | thruster |
| `clamber` | base | mantling a ledge |
| `land_soft`, `land_hard` | overlay | landing |
| `melee_strike_1`, `melee_strike_2` | base | a strike (the hammer's swing; the ball's punch) |
| `melee_lunge`, `melee_lunge_airborne`, `melee_lunge_unaimed`, `melee_lunge_unaimed_airborne` | base | a melee lunge at a target, in the air, without one |
| `melee_dash`, `melee_dash_airborne` | base | the dash before a lunge |
| `melee_clang` | base | two melee weapons meeting |
| `ready`, `ready_initial` | base | drawing the weapon; at spawn |
| `put_away` | base | lowering it |
| `throw_weapon` | base | throwing the ball |

The scene's `extras` have `weaponClass`, `firstPerson` (true), `graph`, `frameRate` (30), `camera` (`b_camera_control`),
`weaponRoot` (`b_c_root`) and `missing`: the hammer and the sword have no `throw_weapon`; the ball has no
lunges, dashes, `melee_clang` or `ready_initial`. Left out: `throw_grenade` (no grenades in Grifball),
`look` (the aim, which the camera gives), `weapon_empty`, and the clips whose names are unknown (55 of the hammer's 85,
51 of the sword's 81, 50 of the ball's 71; among them loops at the `hold` pose and the strikes' recoveries). The hammer's
strikes and lunges move alike (one swing); a strike ends near `hold`, a viewer crossfades back.

**Which clips a class plays.** Each weapon has a first-person animation graph (`firstperson.GRAPHS`): the hammer
`storm_fp_gravity_hammer` (-1925568172), the sword `storm_fp_energy_sword` (-308155202), and the ball its own
(943299552). The ball's is read from the game: the weapon tag whose model is the generic ball's (weap 1379616328, class
`ball`, render model 359243980) depends on that graph. The oddball weapon has another (`storm_fp_skull`, -2077786621), whose
hand closes round a skull: the ball hung at the wrist on it. Other graphs (`storm_fp_carriable`, a flag's) carry other objects.

**The arms.** A set's `fp-arms` item, or `POST /spartans` with `"output": "glb", "size": "fp"` (no stance, weapon or extra
poses; `weaponCoatings` names the hammer's and the sword's coatings, nothing else). A set gives its arms its core, armor,
parts, coating, body type and prosthetics, and the hammer's and the sword's coatings from `weaponCoatings` (or, when the
stance holds one of them, `weaponCoating`); no visor or stance, so a player's arms are one file whatever their stance.

- *Pieces.* The loadout's pieces are chosen as for its third-person model, then each region the first-person model has
  (`l_hand`, `r_hand` (the gloves), `l_lower_arm`, `r_lower_arm`, the upper arms, `l_shoulder`, `r_shoulder`,
  `l_shoulder_pad`, `r_shoulder_pad`, and a prosthetic's own joints) shows the first-person piece with the same region
  and permutation ids (`blender/fparms.py`). A pad that is an attachment (Mark VII's) is matched by its name. The
  first-person model lacks some pieces: it has every Mark VII glove and lower arm and those of the other cores, but
  only 24 left and 22 right shoulder pads (some cores' own and the kits'), none of Mark VII's attachment pads. **Rule**:
  a piece it lacks shows the core's default piece of that region, and when it lacks that too, nothing (the log says
  `FP no piece`); a Mark VII, Yoroi or Mark V [B] wears no pads in first person.
- *Look.* The pieces take the loadout's coating through Ekur's material pipeline as the armor does, are baked and joined
  into one skinned mesh named `Arms` on one atlas a map (colour, roughness and metal, normals, light), each piece's square
  at most 256 px (the light model's tile size).
- *Weapons.* The Gravity Hammer and the Energy Sword, in their coatings, each one node under `b_c_root`, named and marked
  as in the light model (`weapon:Gravity Hammer` with `extras: { "weapon": "Gravity Hammer" }`; find it by
  `userData.weapon`), scale 0 at rest, shown with `visible = true; scale.set(1, 1, 1)`. The node is at the weapon's origin,
  so when a clip moves `b_c_root` the weapon swings in the hands. A weapon keeps up to 12,000 triangles (the hammer
  12,000, the sword's handle 4,900) and the sword's two blade meshes half of their own (5,100, `PLAYGRIFBALL_energy_sword`,
  as in the other models); the arms keep every triangle up to 60,000. The ball is not
  in the file: a viewer hangs the ball's model (`GET /objects/ball`, centred on its origin) from `b_c_root` the same way:
  the ball's own model has its centre at its origin, and in the ball's clips the hand lies round it there.
- *Size.* Mark VII with Capaxx gloves 2.8 MB (44,300 triangles), Yoroi 2.7 MB (38,300), Mark V [B] 3.1 MB (47,800), of
  which the arms are 16,300 to 25,800 triangles, the hammer 12,000 and the sword 10,000; the textures (about 850 KB) are
  a 1024 px atlas a map and the blade's pictures. A run takes about 100 s with the core imported (four minutes with its import).

```js
const arms = await loader.loadAsync(setItem("fp-arms").url), clips = await loader.loadAsync("/first-person-animations/hammer");
const mixer = new THREE.AnimationMixer(arms.scene), clip = name => clips.animations.find(a => a.name === name);
arms.scene.traverse(o => { if (o.userData.weapon) { const on = o.userData.weapon === "Gravity Hammer"; o.visible = on; o.scale.setScalar(on ? 1 : 0); } });
mixer.clipAction(clip("hold")).play();   // then crossfade to clip("melee_strike_1") when the film says the player struck
```

## Courts

A Halo Infinite Forge map as a GLB, whole or only around its court, for a replay viewer (three.js). The caller posts the map file itself
(`map.mvar`, as the game's UGC storage serves it); the service downloads nothing.

```
POST /courts
{
  "map": "<the map file, base64>",   // at most 32 MB decoded; more gets 413
  "lightProbes": "<base64>",         // optional: the map's lightprobes.blob, at most 32 MB decoded (see "Light probes")
  "radius": 30,                      // optional: only this far around the map's origin, in engine units (10 ft each), 1 to 1000; left out or null = the whole map
  "draco": false                     // optional: Draco-compressed meshes (see below)
}
-> 202 { "id": "...", "state": "queued" }

GET /courts/{id}        -> { "id", "state": queued|running|done|failed, "error", "objects", "placed", "skipped", "models" }
GET /courts/{id}/file   -> the GLB, model/gltf-binary (404 until done); ?phone=true: its phone copy (pictures 256 px at
                           most, written beside it by the court's step), or the court when the step made none
```

A court is a job like a render: the one slot (a court and a Spartan never run at once), the same
limits (`MaxQueued`, `SubmitsPerMinute`, 503 and 429), the same optional `X-Api-Key`, and the same cache and sweep
(`<cache>/courts/`).

**A Blender file.** `POST /blends` takes the same body and makes the same map as a `.blend`, for people who make things of their
own with it; `GET /blends/{id}` and `GET /blends/{id}/file` answer as a court's do (`application/x-blender`). It is a job like a
court, with the same limits, queue and cache, and an id of its own. Every piece is an object of its own, at its place and size,
and every picture is packed in the file (`blender/blendfile.py`), with a sun where the map's level has it. Its pieces wear
the materials Ekur makes of the game's own, not the pictures the GLB has of them, and its rocks the game's layers. The court's see-through
walls are drawn as the game draws them: the light bridge's two shaders and the glass pane's opacity, ported to Blender's nodes with
the game's own fields and pictures (`blender/walls.py`), moving with the file's time. The sky and the sun are the game's, worked out from
the level's and the map's settings, and the file's view has the game's exposure and grade as its curves (`blender/gamesky.py`). A Forge block (the
floor, the towers, a court's lines and posts) is drawn as the game's own shader for it works it out (`blender/blocks.py`, the
website's rule), not as Ekur's graph does, which mixes layers as armor's and puts a glowing layer out under another. What a surface
mirrors goes by the direction: dark where a map's cliffs stand, bright above them. Every solid surface goes through one node group, "distance haze": the game's atmospheric fog by the distance from the camera, on the mean
of the views all round. Water shows what is
under it as deep water does, without the game's caustics and shallows, and its waves move; a waterfall's long streaks are the
game's own shader (`blender/moving.py`), without its steam and splashes; the scoreboard shows no score yet, with its teams'
emblems (`blender/boards.py`). `draco` changes nothing in it.

Post the map's `lightProbes` with it (Light probes, below): they are most of the game's look. With them every surface has, through one node
group ("baked light"), the light the map's own probes give its place by the way it faces (`blender/probelight.py`), mirrors its surroundings as
the game has it, dimmed where little sky is seen (`blender/mirrors.py`), and takes the sun by the game's formula, under the level's cloud
shadows (`blender/sunlight.py`); a rock's grain and a block's baked occlusion shade it. The sun is then the file's only lamp, and the picture
round the scene lights nothing. Without them the sky's light comes from lamps fitted by eye, and towers in the shade are too light. A line's glow has the colour the game's
whole grade table gives it, which the view's three curves cannot (`gamesky.for_the_view`), and the haze is thicker toward the sun and away from
it. Blender shows a floor's grooves from low down only with its anisotropic filter at 16x (Preferences, Viewport). A file has one
exposure: the game's camera brightens a dark view and dims a bright one.

**The queue.** When the slot frees it takes, of what is waiting: an animation file first (seconds, and a viewer waits
for it); then a Spartan render a person asked for (`"priority": "asked"` in the body of `POST /spartans` or
`POST /spartan-sets`); then a court; then every other Spartan render (`"priority": "background"` or none: a re-render
nobody is waiting for). Within a class, the one that came first; nothing that runs is interrupted. The priority is no
part of a render's id: the same loadout asked for both ways is one render and one file, and a render waiting in the
background that is then asked for with `"priority": "asked"` moves up to the asked ones. Any other value is a 400. The id is a hash of the map's bytes, its light probes' when it is posted with them, the radius (or that there is none), `draco`, the court scripts (`blender/court.py`,
`blender/forge.py`, `blender/rig.py`, `blender/optimize/court.mjs` and its lockfile), the Ekur commit and the game data, so the same map again is answered from the cache, and a changed
script or data folder exports it again. An export takes minutes (see below).

Without a `radius` every object of the map is exported: `{ "map": "<base64>" }`. The file is then kilometres wide
(a map's backdrop is part of it), with the court at the origin: a viewer frames the court, not the file's bounds,
and needs a far plane to match. One request is kept within what a whole map takes. A radius is
exported in whole units (30 and 30.2 are the same court, with the same id) and is at most `CourtMaxRadius`.

**A radius that leaves none of the map out is the whole map**: one court, one export and one file. The export says
when it left no object out and how far the map reaches; the file is then kept as the whole map's court, and the id
the radius was first answered with names it: `GET /courts/{id}` answers `done` with the whole map's `id`, and both
ids serve the one file. From then on the same map with that radius, with any radius that reaches as far as the map
does, or with none is answered with that court at once. So `"radius": 1000` and no radius end up as the same court,
whichever was asked first.

A court beyond one of the other limits fails with the reason in `error`, and so does any court the map can never
give (it could not be read, nothing is within the radius, or nothing there has anything to show). Such a failure is
the map's own and is remembered until the job is forgotten (a day) or the service restarts: the same request
again is answered `failed` at once, in the answer to the `POST`, without another export. A failure that is not the
map's (the data folder lacks its models, the map's read hung, the export ran out of time, Blender died) is never
remembered: it counts as a failed job, `error` says what is known of it, and the same request again is exported
again. The limits are settings like the others (see Settings), with these defaults:

| Option | Default | What it bounds |
|--------|---------|----------------|
| `CourtMaxRadius` | 1000 | the largest `radius` given as a number |
| `CourtMaxObjects` | 10000 | the map's objects to place (all of them, or those within the radius); those placed within the radius are counted before any model is read, those that reach in from beyond it as they are added, and the export stops at the first one too many |
| `CourtMaxPictures` | 1000 | the pictures to bake (one for each mesh in each set of materials, a second for one that glows); refused before the bake |
| `CourtMaxMegapixels` | 512 | those pictures' pixels together; refused before the bake |
| `CourtTimeoutSeconds` | 1800 | one export; then it is stopped and fails as too long (a failure, tried again when asked again) |
| `CourtMaxQueued` | 2 | courts waiting for the slot (the one being exported is not counted); one more gets 503 with `Retry-After` |
| `CourtMaxUploads` | 2 | maps being read from their requests at once (each is in memory until it is written to the work folder); one more gets 503 with `Retry-After` |

A whole league map has about 2,000 to 2,200 objects, bakes 170 to 180 pictures of 7 megapixels together and takes
five to seven minutes; its court at radius 30 to 40 has 250 to 360 objects, 35 pictures of 16 megapixels and takes one
and a half to three minutes. The defaults leave room several times over and still refuse what no map needs. The map file is
read by Ekur's reader, which may take a minute over it and no longer. The maps of waiting courts are in the work
folder (`<work>/courts/`) until their run ends; what a stopped service left there is deleted at the next start. The
courts' cache folder has a generation marker of its own: a changed court script, Ekur or data folder drops every
court at the next start (and what the script keeps there between exports), and a changed Spartan script none. A
court asked for again counts as new for the sweep, and so does one whose file is fetched (marked at most once a day).

`POST /courts` answers 503 without taking the map in when it cannot take one (no Forge data, too many maps being
sent): what the caller is still sending is read and thrown away first, so the 503 reaches it (answered with the
map unread, a caller sending a full-size map got a broken connection instead). A request longer than any map is
not read at all: its 413 may reach a caller that is still sending as a closed connection.

`blender/court.py` reads the map with Ekur, and for every object within `radius` of the map's origin (measured on the
ground) picks the model Ekur's own Forge map import picks, imports each model once and places the objects as nodes
that share its mesh. An object is within the radius when the point the map places it by is, or when the box around what
it shows (turned and scaled as the object is) reaches within the radius on the ground, however far out that point is:
a wall or a floor at the edge, a hill or a cliff that ends in the court, a backdrop that hangs over the whole map. So
a court's file can reach far beyond the radius (a viewer should frame the court, not the file's bounds). To know
which objects reach, every model of the map is measured; the measures are kept in the courts' cache folder
(`measures.json`, which goes with the courts when a court script, Ekur or the data changes), so only the first
export after such a change reads models it does not place.
An object whose position, scale or rotation is not a usable number (a NaN, an infinity) is left out. One choice is not Ekur's: an object with several models (a rock's Small, Medium and Large, a block's
or a floor's sizes) whose variant names none of them but names runtime geometry shows the model that is as big as that
geometry, measured (the box around all of a model's meshes, each where it is in the model); Ekur takes the second
model, which made small rocks medium ones and a court's floor a patch in its
middle. Another is where a scaled primitive stands: a block, a post or a wedge that the map stores as a telescoping
asset (its variant selector's type 3) is not a mesh the game scales about its pivot but corner, edge and face pieces
it places between where the object's telescoping tag has them at the smallest and at the largest scale, per axis. The
box that makes is as large as the model's scaled, but grows about a point of the object's own (a block 0.8 high on its
pivot grows 0.362 down and 0.438 up for each unit of scale), so the court moves the scaled model to where that box is
(`forge.telescoped`, from `blender/telescoping.json`: the low side of each such object's box by its scale, for the axes
whose tag has a flat face to read it from; other axes and objects stay about the pivot). Where the tag's faces also
give the band between the corner pieces, the object gets a mesh of its own, built as the game builds it
(`forge.pieces`, `blender/telescope.py`): along each axis, what lies below the band moves with the low corners and
what lies above it with the high ones, both at the model's size, and only the band stretches, so a trim along an edge
keeps its width. A coated one is cut where the pieces meet, and its swatches and grime are read on each piece by
that piece's own scale (`telescope.coated`), with the rounding of the game's stored tangents copied on purpose: on the
edge pieces of the blocks under a court's walls it repeats the panels about twice as densely upward as they were made
to, the fine grain one sees there in the game. An object shows its model in the version its variant names, region by
region, as the game's model tags have it (`blender/versions.json`, `forge.parts`): a model holds all of them (a rock's every
biome, a truck whole and wrecked, a lamp in three dresses), one inside another. Blockers (invisible walls: the meshes whose materials are all Ekur's blocker materials, and every object of
Forge's Blockers category) are left out; a mesh with a blocker material beside others is placed with that part
unseen, like a decal. Once `done`, the counts say what became of the map's
`objects` within the radius: `placed` are in the GLB, `skipped` are not because the data folder lacks their model
file, and the rest have nothing to show (Forge's own markers, such as spawn points); `models` is how many different
models were read for them. A court with some models missing is still made and cached, so look at `skipped`; a court
with nothing in it is not: the job fails, and `error` says why when the map or the data can never give one (the map
could not be read, nothing within the radius or nothing there to show, none of its models in the data folder, more
than a court may have, too long an export). The export's log says how many objects were taken from beyond the
radius, how many were never drawn (blockers) and how many had unusable numbers. Without `forge_objects.json`
in the data folder `POST /courts` answers 503.

**The GLB's space** is the replay viewer's: meters, y up, the map's origin at the origin (a court sits at its map's
origin on the ground, at whatever height the map was built), with x the film's x and z the film's y negated. A film
position is in feet, and an engine unit is 10 ft: film x = −10 · engine y, film y = 10 · engine x, film z = 10 · engine z.
So an engine point (x, y, z) is at (−3.048 y, 3.048 z, −3.048 x) in the file. In Blender that is one root object,
`court`, a quarter turn about z and a scale of 3.048 (`forge.ROOT`), above the glTF exporter's own z-up to y-up turn;
every placed object is a child of it, with the map's own position, rotation and scale.

**The GLB is light enough for a phone.** Pictures and geometry are made small for what a viewer at the court sees of them,
and nothing is left out: every object of the map is in the file.

- *Picture sizes by distance.* A picture has at most 512 px a side within 30 m of the court's centre (the court's own floor,
  walls, goals and lines; the ball's middle, else the spawn points', else the origin; distance is on the ground, to the
  nearest corner of the nearest object that shows the picture), 512 px to 60 m, 256 px to 150 m and 128 px beyond (64 px
  for a surface under 25 m2). A picture several objects share has the budget of the nearest of them; tiled pictures (a
  repeated material) too. Exception: a huge surface far off, a mountain kilometres across, fills a view however far it
  is, so beyond 30 m it has the texels that takes to fill a view (1024 across at its distance, rounded down to a power
  of two) up to 512 px, where the distance alone would give 128. No picture is above 512 px. A picture is baked at up to
  four times its final side and scaled down, so a small one has no unpainted texels.
- *Instances.* Objects that stand only beyond 150 m from the court's centre (to their nearest corner) and share a mesh
  become one node with `EXT_mesh_gpu_instancing` (`TRANSLATION`, `ROTATION`, `SCALE`), at the top of the scene with
  world transforms and the first object's name. Nearer objects stay separate named nodes, so a viewer can hide single
  walls and pieces between the camera and a player. A mirrored object (negative scale) is never instanced.
- *Compressed meshes.* Positions are 16-bit quantized, the rest as meshopt's high level does, and the meshes are
  compressed (`EXT_meshopt_compression`, only its standard filters). The node transforms carry the quantization's offset and scale.
- *Packed.* The finished file and its phone copy go through `blender/optimize/pack.mjs`, which changes nothing a viewer
  can show: vertices that are the same in every attribute are one; the copies of a block that differ only in texture
  coordinates (how often its swatches and its grime repeat) share the rest, and the coordinates they have alike; float texture coordinates are
  rounded to 1/65536 (half a step off at most, 1/256 of a texel of a 512 px picture; a set that reaches past 128 repeats
  keeps its floats); and PNG pictures are lossless WebP, in the environment too. Positions are copied as
  they are stored, and triangles stay in the order they are drawn in (it decides which of two surfaces in one plane a
  pixel shows).
  A file it cannot pack is served as it was (`ISR_COURT_PACK_FAILED <reason>` in the log; `ISR_COURT_PACKED` says what
  it did otherwise). `node blender/optimize/pack.mjs in.glb out.glb` packs a court made earlier.
- *What a viewer must do.* The file lists `EXT_meshopt_compression`, `KHR_mesh_quantization`,
  `EXT_mesh_gpu_instancing` and `EXT_texture_webp` as used and required: all four are built into three.js's
  `GLTFLoader`, but the viewer must call `setMeshoptDecoder(MeshoptDecoder)` on it. The environment's pictures are
  `data:` addresses of either kind of picture (`image/png`, `image/webp`). `scene.extras.environment` is kept.

This is `blender/optimize/court.mjs` (over `optimize.mjs`), run by `court.py` with Node in the same image after the export (Node and
`@gltf-transform` are pinned in `blender/optimize/package-lock.json` and installed at image build: nothing is fetched at
runtime; the script and the lockfile are part of the court id). It takes a second or two. If it fails or times out (180 s),
the plain GLB stays and the log says `ISR_COURT_OPTIMIZE_FAILED <reason>`; a Draco court is not optimized. The log also
says `ISR_COURT_PICTURES` (pictures by side, with their decoded size) and `ISR_COURT_OPTIMIZED` (nodes and draw calls before and after).
Two things are not without loss: the coatings' pictures are JPEGs of quality 92 with all of their color where that is
smaller (`ISR_COURT_JPEGS`; Sigma Stadium's file is 12 MB smaller for it and its floor changes by 0.9 of 255 from 2 m),
and the phone copy's shapes that stand only far from the court have fewer triangles, none of their surface moved more
than 0.1 m (`far_triangles` in `ISR_COURT_PHONE`: half of what a phone draws there).

**The GLB's materials** are the game's own look wherever the data folder describes it, and a plain grey where it does
not; nothing is given a made-up colour. Ekur builds a shader graph for a layered material (most Forge objects: up to
seven swatch layers spread by mask pictures), a layered level material and one of a single colour picture.
`court.py` has Ekur build that graph in the style the object names, repainted by the map's own material for the object
(its swatches, each layer's colours, roughness, metal, grime and scratches, below), and bakes its colours into a picture
(Cycles, one sample, no light): one for each mesh in each set of materials objects show it in, shared by all of
them. A picture is a JPEG of 64 to 512 px a side (32 texels a meter of the largest object that shows it, at most the budget of its distance, see below), read
through `TEXCOORD_0`, a fresh unwrap of the mesh (the game's own coordinates tile and overlap); a mesh with no baked
material has no texture coordinates. A material that gives off light also has its emission baked
(`emissiveTexture`). The game's emissive amounts go far above 1 (12 and 50 for Forge's emissive swatches), which a
picture could only show as white, so the picture holds each layer's colour times its amount over the material's
largest amount, and the material multiplies that back: its `KHR_materials_emissive_strength` is the largest amount
(none for a material whose glow stays within its colours). A coating's zones carry the game's own amounts
(`emissive`). Roughness and metal are one factor each for a material, those of the layer that shows on
most of it, but where some of what shows is metal and some is not (`forge.uneven_metal`: its layers, or the grime and the
scratches over them): those surfaces also have their roughness and metal baked, with the wear picture's occlusion, in one
picture of the same side (`metallicRoughnessTexture`, `occlusionTexture`), and their colours are then not darkened by the
occlusion. A map's beacons are such: metal beams under 0.5 to 0.7 of an ice grime, which takes the light where the metal
only mirrors, and which lies thickest where the occlusion leaves least of the sky's. A baked material has no normal picture, and there are no vertex colours. A
self-illuminated material is a
flat colour that glows with it.

**A surface too large for a picture repeats its material instead.** A mesh whose baked picture would have fewer than
half a texel along a meter at 1024 px (a surface of more than 2 km a side: a backdrop ring kilometres across came to a
texel every 80 m, which smeared into streaks) is not baked. A mountain a kilometre or two across still is: a texel
every meter or two with all its layers shows more of it than one layer repeated. It shows the swatch of the layer that shows on most of it,
as the game repeats it: the swatch's gradient picture run through the layer's bottom, middle and top colours
(`baseColorTexture`), its roughness channel (`metallicRoughnessTexture`) and, when it repeats as often as the
gradient does, its normal picture (`normalTexture`), each at most 512 px and read through the mesh's own texture
coordinates times the material's texel density and the swatch's transform. The material's other layers (what its
mask pictures spread over it: trims, light bands, grime) are not shown on such a surface, and the map's own material
still picks the swatch and its colours. The export's log names each mesh shown this way. Decals are left out (one that shares a mesh with other materials is a material of
alpha 0 and `alphaMode: MASK`, which draws nothing). Materials are named `court-<base colour>-r<roughness>-m<metallic>`,
then `-e<emissive>`, `-a<alpha>` and, for a baked one, `-t<number of its picture set>`. Metals need something to
reflect, so a viewer should set an environment map as well as lights.

**Water, rocks, terrain, icicles, snow, ice, foliage, glass and hard light** have shaders Ekur's dump does not describe (`shader_type` Unknown, no textures
listed). Their look is read from the dumper's research mode instead, when the data folder has its output
(`<data>/probe`, see below): for every material of a shader it writes the constant buffer the pixel shader reads and
its textures by the byte offset of their index in that buffer, and `forge.py` knows, for ten shaders, at which
offsets the fields it needs are (the fields of the shader's own `$Globals` buffer, named in its bytecode). Nothing of
these looks is a number of ours; where the game's shader does more than a glTF material can, the list says what is
left out:

- **Forge water** (the Water Plane objects): the base colour is the light deep water scatters, as the shader's own
  code makes it of its fields (exact, read from its pixel shader): `0.5 x fog_color_btm x fog_cloudiness x
  (1 - surface_energy_loss)` times the sun's and the sky's light on it, 0.15 of `fog_color_btm` for the Water Plane
  (the shader mixes "lit fog colour" against "what lies under the water" by `fog_cloudiness`, where the water is deep
  enough for its fog to be opaque, and takes `surface_energy_loss` off the result). Also exact: `water_roughness`, and
  the first of its two wave normal pictures (`waterLayer1_normal_texture`) at `water_normalIntensity`, repeated over
  the plane. Left out of the material, so the plane is opaque in a viewer that draws the material alone: what lies under
  the water (the other `1 - fog_cloudiness` of the mix, darkened by `surface_porosity` and the fog colour), shallow
  water's lighter fog (`fog_color_top`), caustics, the second wave layer and the waves' motion. The environment's
  `water` carries all of them for a viewer that draws the water per pixel (see "Water").
  The shader reads the picture at the world position times its transform (0.15), so it repeats every 20 m.
- **Rocks**: baked whole, as the rock shader's pixel shader works a rock out (read from its bytecode; `forge.rock_surface`
  writes the sums once, Blender makes a shader node of each and the tests work them out on numbers). A rock has three
  layers, each a control picture (roughness, occlusion, height, and where along the layer's bottom, middle and top
  colours the colour is) and a normal picture, repeated over the mesh's first or second texture coordinates
  `uv_scale` times; a mask picture, read through the second coordinates, whose red says where the second layer lies
  over the first and whose green where the third lies over both (each against the height under it:
  `previous_height_influence`, `heightBlendRange`, `height_offset`, `opacity`); and the rock's own normal picture
  (`macro_normal_map`: the model's sculpted cracks and ledges, in the model's axes, through the second coordinates),
  which stands for the surface's normal. The second layer's colour, roughness, occlusion, height and normal are mixed
  with the first's; the third's colour is laid over theirs as a hard light (under a half it multiplies, over it
  screens: not a mix), its normal turns theirs onto itself, and the whole is turned from the mesh's normal onto the
  rock's own. A rock material carries that two ways:
  - *Baked, for any viewer*: through the second coordinates (where the rock's own pictures have one place for each
    place on the rock), `baseColorTexture` (the layers' colours laid as above) and one picture for `occlusionTexture`
    (red) and `metallicRoughnessTexture` (roughness in green, no metal); and `normalTexture`, the rock's own normal
    picture in the tangent frame of those coordinates, without the layers' normals. They are 1024 px a side for a rock
    within 60 m of the court, and what fills a view at its distance further out, never under 512; a rock's sizes (Small,
    Medium, Large) share them, as they share the game's pictures, baked on the one that shows the largest surface. The
    layers repeat finer than such a picture holds (it has a texel every meter or two of a cliff), so the bake reads
    them scaled down to its own texel size and is itself made at twice the side and scaled down.
  - *`PLAYGRIFBALL_rock`, for a viewer that lays the layers itself, per pixel*: `textures.weights` (baked like the
    rest: red is how much of the second layer shows over the first, green how much of the third over both, the mask and
    the height blend worked out), and for each of the three `layers` its pictures `textures.control0..2` (JPEG:
    roughness in red, occlusion in green, the place along its colours in blue) and `textures.bumps0..2` (the game's
    normal picture's two channels as stored: y runs down the picture), at 2048 px at most (the game's are 2048 and 4096;
    at 1024 the far cliffs lost their finest grain, and a viewer that has less room can draw them smaller), each once in the
    file however many rocks repeat it; `scale` and `offset` (`bumpsScale`, `bumpsOffset` for the normal picture): how often they
    repeat over the texture coordinates and from where; `second`: over `ownTexCoord` (the baked pictures' set) rather
    than `texCoord` (the mesh's first); `colors` (bottom, middle, top, linear), `rough` (the roughness its black
    and white stand for: red times white plus black) and `strength` (of its normals, and of its occlusion up to 1).
    `textures.own` is that normal picture as the game stores it, at 1024 px, read through `ownTexCoord`: normals in the
    model's own axes (the game's, z up: x, z and -y of the file's), stored as 0 to 1. The game turns them, as it does every
    normal of a placed object, by the object's matrix, scale and all, then makes them one long (exact: its vertex shaders
    put positions, normals and tangents through the same three rows): a rock drawn out along one axis is lit otherwise
    than its surface stands. A viewer that takes the scale out of its normals, as they mostly do, lights it differently.
    `strength` beside them is the rock's own normal picture's. A viewer mixes the first two layers by the weights' red,
    lays the third over them by their green as above, and turns the result from the mesh's normal onto the
    `normalTexture`'s. The phone copy leaves the extension out with its pictures.

  Left out: the blend with the terrain a rock stands in (`terrain_inheritance_*`, which reads the level's terrain: a
  court carries none). A rock whose mesh lacks either set of coordinates, or whose material lacks a picture, repeats
  its third layer alone (colours, roughness, bumps), as before.
- **Terrain** (a Forge terrain piece): its shader has the same three layers; the third lies over the others at
  full opacity and is made the same way as a rock's. The blend with what it stands on is left out.
- **A ball's stand and a flag's plate**: their shader lays four layers by a mask picture, which on their parts is one
  colour all over: each part is the one layer it shows (`forge.ONE_LAYER`, read from their tags). The stand's lamps glow by
  the object's state, and are out in every in-game picture (`forge.UNLIT`).
- **Icicles** (a glacier's hanging rocks): a rock's shader with a fourth layer. Its mask picture shows the third all
  over (its green and blue are 1 everywhere), which is made the same way as a rock's; the fourth (snow, only on faces
  that look up) and the icicle's own large normal picture are left out.
- **Snow and ice** (snow clumps, ice sheets): the first of their shader's layers, the one under the others, made
  the same way as a rock's; the layers over it (much the same colours), the snow the shader lays on faces that look
  up, and the tint of the object's own colour picture are left out.
- **Foliage** (a bush's boughs: leaves on cards): the gradient channel (red) of the leaves' picture run through the
  shader's `bottom_color`, `mid_color` and `top_color`, each times its `surface_color_tint` (`baseColorTexture`, a PNG
  whose alpha is the picture's transparency channel, blue, with `alphaMode: MASK` and the shader's `ac_threshold` as
  `alphaCutoff`); roughness (blue) between `roughness_remap_black` and `_white` and the normal from the shader's
  second picture. Read through the mesh's own texture coordinates. The shader's translucency (light through the
  leaves), its `metallic` and its time-of-day fade are left out.
- **Glass**: one colour (its control picture's mean along the layer's gradient), roughness and metal, as solid as
  its alpha picture says, shown from its near side only. The nine Glass Transparent objects (10% to 90%) each use a
  material of their own whose alpha picture is one nearly flat grey, stored as 0.13 for 10%, 0.24, 0.33, 0.41, 0.51,
  0.61, 0.74, 0.83 for 80% and 0.95 for 90%. The pictures' curve is sRGB (their bitmap tags'), so the shader samples
  their linear values: 0.66 for 80%. Its lit pass reads only the pane's own normal, control and alpha pictures and a
  reflection cube map (nothing of the scene behind it: no refraction pass), its colour is not multiplied by the alpha
  (not premultiplied), and the alpha picture's red goes to the alpha of both of its targets unchanged. The material says
  `AlphaBlend` and the pane's model says the same of it in its pipeline state (alpha_blend, no depth written, fogged
  like anything else): an ordinary blend, so the number is opacity. An 80% pane is 66% solid and nearly black, and a
  court's walls are dark glass. A viewer has to draw a light bridge's panel before the pane inside it, as the game does
  (the panel's material has a `sort offset` of 15 units, the pane's 0): the pane then lets 34% of the panel's light
  through, which the game's own pictures of a court show (the panel's pale frame, the display transform undone: (0.105,
  0.201, 0.241), where a viewer drawing it so has (0.107, 0.203, 0.230)). The pane drawn first fits those pictures best
  at 0.83, which is why this export held the stored number once. A pane is a thin closed box: its material is one-sided
  (`doubleSided` false), so a viewer draws the side toward the camera alone, one layer of that opacity, not two.
  Near by a pane is mottled: the picture's red has five bits and is mostly two values (0.67 and 0.62 for 80%), in the
  blocks it is compressed in, a texel of 2048 stretched over a wall 23 or 30 units long. So a pane's material carries the
  picture too, in an extension of its own, `PLAYGRIFBALL_glass` (`blender/hardlight.py`): `textures.opacity`, the red as
  grey, 1024 texels wide, in the sRGB curve, read through `texCoord`. It takes the place of the one opacity, which stays
  for a viewer that does not know it and for a phone's copy, whose 256 texels show no blocks. A pane in one mesh with
  materials that have pictures carries it with no coordinates of its own.
- **Light bridges**: the game adds a bridge's light to what is behind it and hides nothing (its shaders write no
  alpha), which glTF cannot do, so both of its meshes are a see-through glow. The panel is its `Color_Emissive`, as
  its colour and its glow, as solid as the least density its shader gives the light (`Density_Add`); the patterns
  that move over it are left out. The beam inside it is its tint, as solid as its soft-edged alpha picture times its mask
  make it on the whole.

These repeated pictures are small (512 px a side, made once for a material and shared by every object that shows it),
read through `TEXCOORD_0`: the mesh's own coordinates scaled as the shader scales them, or for a flat water plane its
own x and y, so such a plane has a mesh of its own. A material that repeats pictures is named `…-p<number>`. A mesh
has one set of texture coordinates in the file, so a tiled material beside a baked one on the same mesh is its flat
look.

**The firs** wear a layered shader of their own (shdv 911556380, `forge.CUT_SHADER`), read from its bytecode: the default
Forge one, but that a pixel is not drawn where what the layers cover comes to less than its `ac_threshold` (0.3 for the
needles). The base layer covers its pattern's green times the ASG picture's alpha. There is no light through the leaves,
and a face's back does not turn its normal round. Its pictures all lie on one sheet of boughs, which the cards are cut
from, so they are laid over each other once for all the trees (`forge.sheet_texels`): a cut-out colour picture
(`alphaMode` MASK), the bumps, and occlusion, roughness and metal in one. The game's own smaller copies of the sheet are
plain averages, with no correction of the alpha (measured: 0.349 of the 512 px copy lies over 0.3, 0.348 of an average).
Each card is in the mesh twice, back to back, so the material is one-sided.

**The curves of the pictures.** Nearly all the pictures of a layered material are numbers, but a few are stored
sRGB-encoded, which the game's sampler makes linear: the wear of the light bridges' emitters is one, and read as it is
stored its faint grime and scratches show several times too strong. `blender/bitmap_curves.json` holds the curve of each,
read from its own tag; `blender/bitmap_curves.py` makes the list and says what it takes. Blender reads such a picture as
sRGB, and a coating carries it made linear: a viewer reads every picture of the extension as it is. A picture the list
lacks is read as it is stored, and the log says so (`ISR_COURT_CURVE_UNKNOWN`). The models of the armour do not use the
list yet.

A rock's model carries the game's stand-in for a missing material (`shaders\missingruntime`) and a water plane's
geometry no material at all: the game takes their material from the palette the object's variant names, which the
dump does not carry. `forge.OWN` lists those materials for the two water planes and every rock in its default
variant, read from the game's tags.

The map's ball (Forge's Generic Ball) is left out: a viewer draws the ball where the film has it (the ball's own model is `GET /objects/ball`).

What is **not** the game's look is a neutral grey (`court-808080-r80-m00`), see-through (`-a25`, `alphaMode: BLEND`)
when the data says the material blends, and the export's log lists every material of the court with the surface it
covers: `ISR_COURT_MATERIAL real|fallback <m2> <material> <why>`, largest first, then
`ISR_COURT_SURFACE real <m2> fallback <m2>`. The fallbacks are:

- materials whose shader neither Ekur's dump nor `forge.py` describes: banners, some light casings and foliage,
  and every one of the above when the data folder has no `probe` folder;
- a rock in another variant than the default, and any other model whose material is the game's stand-in;
- meshes without a material;
- a material whose file, style or colour picture the data folder lacks.

A map's own material changes its layers as the game fills its shader with them (`forge.forge_layer`):

- the colour is the one the map's file stores (red, green and blue in the material's `#3`..`#6` layers' `#2`), never the
  palette's. A layer with index 254 (`#10`), or one that names no palette (`#9`) and stores no colour, is not painted;
- the swatch's middle gradient colour goes to that colour, its top one to the same turned in hue by the layer's colour
  spread (`#8`, degrees) and its bottom one to it turned back, in proportion to the layer's colour intensity (`#3`);
- a swatch's roughness is kept to 0.05 to 1, then scaled by the layer's (`#4`);
- `#5` says that the swatch's metal is overridden and `#6` whether it is metal then: `#6` alone changes nothing;
- an emissive swatch glows by its palette entry's emissive intensity (12, 15, 50); Ekur's dump adds its emissive amount to it.

A whole map of 2,010 placed objects is 42 MB with 177 baked pictures and takes 380 s to export; another of 1,854
objects 35 MB with 169 and 340 s: 110 s reading the models, 205 s baking. A picture has its full 32 texels a meter within 150 m of the
court and as much less as the nearest object that shows it is further out (half at 300 m). The court is where the
map's ball lies (the middle of them, with several), else the middle of its spawn points, else the map's origin: a
court built away from its map's origin is as sharp as one built at it. So the court is as
sharp as before and the scenery costs a third less to bake; a surface more than 2 km a side (a backdrop) is not
baked at all and repeats its material (above). A court of 255 placed objects (radius 40, 86 of them reaching in from
beyond it) is 20.2 MB with 35 pictures and takes 100 s; at radius 30 (143 objects) 16.2 MB and 78 s, and the first
such export of a data folder measures every model of the map and takes about 90 s longer. With `"draco": true` the meshes are
Draco-compressed (`KHR_draco_mesh_compression`), several times smaller; a three.js `GLTFLoader` reads such a file only
after `setDRACOLoader(new DRACOLoader())` with the decoder's path set, so it is off unless asked for.

The data folder needs, for courts: `forge_objects.json` (which model each Forge object shows) and, in `models/` and
`runtime_geo/`, the `.ekur` model files of the objects of the maps to export. A folder trimmed to the Spartans has
none of these. For the materials it also needs `forge_materials.json` (Forge's swatches and palette), `globals.json`,
and those objects' files in `materials/`, `stylelists/`, `styles/` and `bitmaps/`; and for water, rocks, glass and
light bridges the output of the dumper's research mode in `probe/` (`materials/` and `bitmaps/`), which a run of the
dumper with `--probe-shader` for each of -1926097993, -1266602220, 2066876511, 2123813020, 1266253794, 1814234000,
1924643363, -584670765 (foliage), -1575736814 (terrain) and -1837796922 (icicles), `--probe-depth 0` and the data folder as its `--save-path` writes.
What is missing of these makes a material neutral grey, not the export fail. And `shadows/` (see "Shadow meshes"), which
`python shadowmeshes.py <probe tags folder> <data folder> <model_ids.txt>` writes from a run of the dumper with `--probe-shader` for each
model the maps show and `--probe-depth 0`; without it a court's file has no shadow meshes.

CI has no Forge data, so there the script runs in real Blender only as far as Ekur's map reader (a data folder without
Forge data and a file that is no map are both refused); `forge.py`, which holds every decision that needs no Blender,
is unit-tested. A whole export is an integration test that runs where the data folder has Forge data and
`ISR_COURT_MAP` names a map file.

## Sky, fog and sun

A court's GLB carries what could be read of its level's environment in `scene.extras.environment` (glTF `scenes[0].extras`;
three.js's `GLTFLoader` gives it as `gltf.scene.userData.environment`). A viewer that ignores it loads the file as before.
Colours are linear 0 to 1 (a value may be above 1 for light), directions are unit vectors in the file's own space (y up,
metres, see "The GLB's space"), and what is not known is left out:

```
{
  "sky":     { "zenith": [r, g, b], "horizon": [r, g, b],
               "equirect": { "uri": "data:image/png;base64,...", "scale": 4, "width": 1024, "height": 512 } },  // equirect only when the data folder has the picture (not by default)
  "sun":     { "direction": [x, y, z], "color": [r, g, b], "intensity": n },
  "ambient": [r, g, b],
  "automaticLightProbesSpacing": 13.5,
  "source": "level-template-probe"
}
```

`direction` points from the scene towards the sun (a light placed at `direction * distance`). `equirect` is the sky as an
equirectangular sRGB PNG in three.js's convention (`THREE.EquirectangularReflectionMapping`; top row up); its linear
value is the pixel's linear value times `scale` (set `scene.backgroundIntensity = scale`), so what is brighter than
`scale` clips: the sun's own brightness is `sun.intensity`. There is no `fog` and no `exposure`: see the table.

**Where it comes from.** The map file names its level (`#1/#0/#0` of the Bond file, a `levl` tag, `fo11_blank` for the
Forge canvas). That tag lists two lighting settings (`LigS`, one for the map and one for its vista) whose dependencies are a
camera-effects tag (`cfxs`), a fog tag (`fogg`) and one HDR light-probe cube map (`bitm`, 512 pixels a face, BC6H, the six
faces' mips after them in the tag). The cube is read by `blender/bc6h.py` and turned into the values above by
`blender/hdrsky.py`; the service has no game files, so `blender/environment_dump.py` does it once, from the bytes the
dumper's research mode writes (`--probe-shader <level tag id> --probe-depth 3`: the `bitm_<id>.bin` that the `LigS_*.json`
lists as its bitmap), into the data folder: `environment/<level tag id>.json` and `.png`. `court.py` puts them in the GLB
after the export (`environment.py`); a level without them in the data folder has no `environment`.

| Field | Source | Status |
|-------|--------|--------|
| level tag id | map file `#1/#0/#0` | confirmed (its string is `levels\multi\fo11_blank\fo11_blank`) |
| cube faces: +x -x +y -y +z -z of the engine's axes (x forward, y left, z up), Direct3D face orientation, mip-major | `bitm` | confirmed for up, down and the sky's look (face 4 is the zenith, 5 the ground); the seams between side faces do not meet exactly (see below) |
| `sky.zenith`, `sky.horizon`, `ambient` | means of the picture at 75 to 90 degrees, 2 to 12 degrees, above 5 degrees | measured, but of the baked dusk probe |
| `sun.direction`, `.color`, `.intensity` | brightest place above the ground (colour weighted within 3 degrees; intensity is the probe's luminance there) | measured on the probe; the sun there is low and orange |
| `automaticLightProbesSpacing` | map file `#1/#46`, 13.5 in both maps read | confirmed: the game's map settings name field 46 `m_automaticLightProbesSpacing` (a distance; field 47 beside it is `m_bakedContentStatus`). Files made before this named it `timeOfDay`, a guess: a map has no time of day setting, and the sun's time of day stays the level's (`dws.sun.timeOfDayAngle`) |
| weather (`#1/#34`, string id of `Snow Heavy`), lighting name (`#1/#28`, `Default`), ambience (`#1/#41`) | map file | the ids are confirmed to be those strings; the file does not carry them yet |
| `fogg` (656 bytes): floats at 256 to 272 (30, then 1.109, 1.297, 1.222, 1), 304 to 320 (40, 0.1, 100), 320 to 332 (0.601, 0.903, 1.508, 1), 608 to 620 (0.1176, 0.1406, 0.15, 1) | raw | guess: they look like distances and colours, no field is named and none was exported |
| `LigS` (3624 bytes) | raw | no values of use: floats of 1, 4 and 0 and padding, both settings of the canvas equal but for their id |
| `dwsg` (the dynamic sky's time-of-day graph, 7428 bytes) | raw | not decoded: it holds the runtime sky (sun colour 1, 0.947, 0.807 at 880 is a guess) |

**The game's sky.** The sky Halo Infinite draws is its Dynamic World State's: the sky shader
(`sky_atmospheric_scattering_rendering`, a Bruneton & Neyret atmosphere over lookup tables the game builds at load) fed by
the level's `dwsg` and what the map sets. The environment carries both, for a viewer to draw that sky:

- `dws` (with `environment_dump.py --dwsg`, `blender/dws.py`): the level's dynamic sun (`color`, `intensity`,
  `timeOfDayAngle`, `latitudeModifier`, `azimuth`, `seasonModifier`, `size`...), dynamic sky (tints, axis colours,
  `intensity`) and atmosphere (`sunDiskSize`, `atmosphereDensity`, `aerosolDensity`, `ozoneContribution`,
  `rayleighScale`, `mieScale`, the Rayleigh and Mie tints and strengths, `autoExposureScalar`, the falloffs). Exact:
  read at TheHaloArchive/TagStructs' offsets, the tag's struct table checked.
- `mapLighting` (`environment.map_lighting`): the map's Light & Atmosphere settings (`#1/#39`). The map file numbers its
  fields. The sky's and the fogs' are named by what the game's own code does with each (exact: the field's place in the
  settings object, the flag that says the map overrides it, and the level setting its value is copied into, unscaled);
  the others after the game's Forge menu (the Lua tag `forge_menu_mapproperties_dws`), by order, type and range, so
  those matches are not all equally sure. The game applies a setting only where the map's flag for it is set: the
  flags are the sets `#11` and `#12`, and every field is also kept as the file has it under `fields`:

| Name | Field | Test map | Evidence |
|------|-------|----------|----------|
| `sunIntensity` | #0 | 5 | the menu's first entry; equals the dwsg's sun intensity |
| `sunColorIndex` | #1 | 103 | an index into a Forge colour palette, like the menu's colour entries; the palette is `sunColorPalette` |
| `sunDirection.yaw`, `.pitch` | #2 | 210, 35 | the menu's third entry, a pair; azimuth yaw + 180 matches the sun in the game's own picture of the map, which is not confirmed |
| `lightBounceIntensity`, `skyLightIntensity` | #3, #5 | 0.5, 100 | menu order |
| `windDirection`, `windSpeed` | #9, #10 | pitch 90, 1 | equal the dwsg's wind |
| `sunColorPalette` | #18 | 1 | which Forge palette `sunColorIndex` reads (1 the basic colours, 2 the lighting ones): the game's code |
| `skyRendering` (`rayleighScale`, `mieScale`, `rayleighTintStrength`, `mieTintStrength`) | #23, #24, #27, #30 | 100, 15, 4, 0.06 | the game's code: the level's Sky Rendering Rayleigh Scale, Mie Scale, Rayleigh and Mie Multiplied Tint Strength (flag bits 25, 26, 28, 30 of #11) |
| `volumetricFog` (`density`, `nearRange`, `farRange`) | #14, #16, #17 | 0.1, 25, 100 | the game's code: the level's VolFog Density, Near Range, Far Range (bits 21, 23, 24 of #11). Earlier files name #16 and #17 `skyRendering.rayleighIntensity` and `mieIntensity`, which they are not |
| `atmosphericFog` (`offset`, `nearFalloff`, `intensity`, `depthScale`, `falloffUp`, `falloffDown`, `skyFogIntensity`, `inscattering`) | #31..#38 | 5, 300, 1, 1500, 5, 5, 120, 0.5 | the game's code: Fog Extinction Offset, Fog Extinction Fade Distance, Bruneton Fog Intensity, Fog Depth Scale, Bruneton Fog Falloff End Up and Down, Rayleigh Strength, Inscattering Strength (bit 31 of #11, bits 0..6 of #12) |

Not named yet: #13 (the volumetric fog's flags), the tints' colour indices (#25 / #26, #28 / #29, #39 / #40, #15 / #22), and `#1/#28`, `#29`, `#46`. How the game turns these into its
shader's constants (the sun's colour and direction, the exposure, the lookup tables' parameters) is native code, being
traced.

**Display transform.** The game turns its HDR picture into the SDR one with a 32^3 table (PQ in, PQ out) that a compute
shader (`cs` 1302639880, entry 0 of `exsh` 19) bakes from two 33^3 lookup bitmaps, the "Reference Rendering Transform"
(`bitm` -83272743) and the "HDR Output LUT" (`bitm` -1386738012), through a grading (exposure, saturation, contrast,
lift, gamma, gain), a luminance bend `(0.43 Y) ** (1 / 1.3)` in xyY and a soft shoulder above 0.65 of sRGB.
`blender/display.py` ports that shader's DXIL and `environment_dump.py --display <rrt tag> <output lut tag>` writes the
table as `display` in the environment: `size` 32, `encoding` `uint16-le-rgb` (`lut` is base64 of `round(o * 65535)` as
little-endian uint16 RGB, R fastest, then G, then B), `paperWhite` 200, `shoulder` and `source`. A viewer samples it
trilinearly at texel coordinate `pq * 31` (each texel is the input id / 31, so this is by construction; clamped), with the input the PQ code value of the scene's
linear colour (1 = paper white = 200 nits): `pq = PQ(linear * 200 / 10000)`; the result is PQ, back to linear with
`PQinv(o) * 10000 / 200`. The bitmaps are plain tags whose last 33 * 33 * 33 * 4 bytes are R10G10B10A2 texels. Exact: the
arithmetic and sampling. Inferred (the host's constant buffers are not in the listing): that the runtime grading is the
Forge level's defaults (weight 1, exposure 0, saturation 1, contrast 1, lift 0, gamma 1, gain 1), paper white 200, the
sampling scales 32 / 33, and that the shader's last colour matrix and brightness exponent are the identity. The
shader's debug switch (HDR debug output) is not ported.

**Tower beams.** The towers a map builds from Forge pieces carry a "Forerunner Beacon Flare Large" (Forge object
`-374294945`) on top. Its bloc (`1063257294`) attaches effect `-465505411` at its flare model's marker (0.2 units up,
its x straight up). `beams.py` gives the court's extras `environment.beacons` (each beacon's marker and up axis, in the
file's meters) and, with `environment_dump.py --beam <probe tags folder>`, the level's environment `beam`: the effect
as the game plays it, read from its tags, its particle shaders' DXIL and the executable:

| Key | What |
|---|---|
| `loop` | event "main" 4 s, then "delay" 4 s, looping |
| `rise` | the emitters ride the marker's up axis 0 to 80 units over "main": system age is the event's age over its duration (exe `0x1405824ac`) |
| `colors` | override 1 and 2: the Forge object's default lightblue and azul (forg 81) |
| `systems` | the column (PS7), sparks (PS6), base flash (PS5), ball (PS2, PS3) and haze (PS4): emission, motion, sprite or sphere, each property as the game's function (cubic segments and a range, of particle age, system age or a random number), and each pixel shader's texture use |
| `pictures` | their bitmaps as PNG: the streak `-62213848`, the distortion map `1743576194` (BC5 signed, 128 + 127·value), the spark `-217593546`, the ball's `182339382`, `1114614664`, `-72222524` and the haze's `10098` |
| `curves` | how each picture is sampled, from its bitmap's curve byte: `srgb` (the game's sampler turns it to linear light: every one but the distortion map) or `linear` |
| `fades` (a system) | its camera fade, in units: alpha × saturate((depth − `nearCutoff`) / `nearRange`) × saturate((`farCutoff` − depth) / `farRange`), depth along the camera's view (the particle vertex shader); the flash is gone from 100 units, the ball, haze and glows from 160, the column and sparks never |
| `fog` (a system) | whether the game's atmospheric fog dims it (the particle vertex shader multiplies the tint by the fog's transmittance at the particle): true for the column, the sparks, the flash and the bright glow (their particle tags lack the render flag "no atmosphere fog"), false for the ball, the haze and the other glows |
| `count`, `rate`, `perUnit` (an emitter) | what it sends while "main" plays (the executable's emitter update): `count` particles at once at the start, `rate` a second, `perUnit` a unit the emitter moves; the column's emitters have a count of 1 and a rate |
| `lodDrop` | the camera distance, in units, from which the effect's last level of detail draws nothing: 160 |

Not described: the tracer `-1175966207` (its spawn, size scale and start velocity are set by CPU code not found) and the
small glows. A phone copy's environment has only what a phone reads (`PHONE_KEEPS` in `blender/optimize/court.mjs`): `sky`, `source`, `sun`, `ambient`, `scoreboard`, `dws`, `mapLighting`, `display`, `teamBanner`, `teamBanners`
and `reflectionVolumes`: enough to light the court as the game does. Of the materials' extensions it keeps the hard lights alone.
`bitmap.py` reads a bitmap tag's largest mip, from the tag or its resource chunks: BC1, BC3, BC5 signed, BC7 (`bc7.py`,
checked against an independent decoder on every mode) and r16 grey.

**Stars.** The level names one sky object ("default_sky": scenery `1498766675`, forge_wetlands_skydome), whose render
model `2111888500` has three materials: a star sphere (`-1094149138`, island_stardome), a nebula (`-321442371`) and
shooting stars (`-732691263`). With `environment_dump.py --stars <probe tags folder>`, `stars.py` gives the level's
environment `stars`: the star sphere as its material and shader (shdv `1148988738`) draw it, additively over the sky
pass, which is why the stars show by day:

| Key | What |
|---|---|
| `tint`, `colorIntensity`, `tiling` | base = 5 x the star picture x tint, the picture tiled 8 x 8 over the dome's UVs |
| `emissiveColor`, `emissiveIntensity`, `emissiveTiling` | the emissive map (a mask of the brighter stars), 0.86275, tiled 8 x 8 |
| `skyColorPosZ`, `skyIntensity`, `primarySunColor`, `staticTint`, `staticTintIntensity` | the light the base is multiplied by: (sky colour + the view's sky tint) x sky intensity + sun colour x the view's sun intensity + static tint |
| `blend` | additive: rgb = light x base + (emissive + base) x emissive intensity, times the view's exposure |
| `dome` | the mesh's UVs, measured on it (fit rms 0.00005): two stereographic discs split at z = 0.0512 of the unit direction; above, q = (x, y) / (1 + z), below q = (x, y) / (1 - z), uv = center + matrix q (v down the picture) |
| `curves`, `pictures` | the star picture `1258696670` (sRGB) and the emissive mask `-1491683396` (linear), 1024 x 1024 PNG, not made smaller (a star is a texel or two) |

The material's UV offset map is one texel of zero, so the stars neither drift nor twinkle. The view's sky tint, sun
intensity and exposure are set by the game's native code, so the viewer gives the light: the sky tint is the level's
(`dws.sky.skyTint`) times the sky light intensity (the map's `mapLighting.skyLightIntensity` when it sets one), the sun
intensity the sun's. Measured against in-game pictures of the test map, that exact light (about 90) draws the stars too
many and too bright; about an eighth of it matches their count, which is what the level's fog lets through from far
away (that the fog covers the sky is inferred from this, not traced).
Inferred: the sky object stands unturned at the level's origin. Not described: the shooting stars (six thin streaks, 0.11
steradians in all). A phone copy leaves `stars` out.

**Nebula.** The dome's second material (`-321442371`, shdv `-184509665`) is one band of the Milky Way's kind, added to
the sky pass as the stars are. When the `--stars` folder also holds its bitmap (`-286329574`, nebula_1: 4096 x 1024 BC7,
sRGB), the environment has `nebula`:

| Key | What |
|---|---|
| `tint`, `colorIntensity`, `emissiveColor`, `emissiveIntensity` | base = picture x tint (untiled); rgb = light x base + (emissive x emissive colour + base) x emissive intensity x `nebulaIntensity`; the emissive colour is 0 |
| `skyColorPosZ`, `skyIntensity`, `primarySunColor`, `staticTint`, `staticTintIntensity` | the same light as the stars' |
| `nebulaIntensity` | the level's (`dws.vista.nebulaIntensity`, 1 on the Forge canvas): it scales the emissive share and the alpha |
| `blend` | destination + rgb x alpha, alpha = nebula intensity x vertex alpha x the picture's alpha (1 everywhere) |
| `band` | where the band is, measured on the mesh (13 rings of 80 segments, a surface of revolution): its `center` (off the level's origin), `axis` (tilted 20 degrees from the zenith), the directions `zero` and `side` the angle u is measured between (u = `uOffset` + atan2(e . side, e . zero) / 2 pi, e the direction from the centre), and `rings`: each ring's latitude about the axis (degrees) and radius, from v = 1 to v = 0, evenly; lengths in units of the mean radius, the game's axes. `stars.nebula_uv` is the mapping for a ray from the level's origin (against the mesh: u within 0.0003, v within 0.001) |
| `curve`, `picture` | sRGB; the bitmap's second mip, 2048 x 512 PNG |

Inferred: the vertex alpha is 1 (the dump tool does not read it; the picture goes to black toward the band's edges), and
the band is fogged as the stars are (the same shader branch). Seen from the court the band is low in the sky on one side
(5 to 25 degrees up toward the game's -y) and 30 to 50 degrees up on the other.

**Cloud shadows.** Exact, from the game's code and its fullscreen pixel shader: after the sun's shadows are resolved into
one screen mask, a pass multiplies the mask by a cloud picture laid over the world (the level's dwsg "Panning Cloud
Settings" and "Cloud Shadows"), so the sun's direct light is dimmed by it and the sky's light and the reflections are not.
With `--dwsg`, when the probe folder holds a cascade's bitmap (the level's own dependencies), `clouds.py` gives the
environment `cloudShadows`:

| Key | What |
|---|---|
| `cascades` | those that cover something, nearest first: `rangeStart`, `rangeEnd` (the horizontal distance from the camera a cascade is used between, in units; two that overlap are blended across the overlap), `scale` (units a tile), `offsetX`, `offsetY` (tiles), `windInfluence`, `picture` (a key of `pictures`) |
| `pictures`, `curve` | each cascade picture once, a grey PNG, sRGB (read linear) |
| `minimumStrength`, `gradient`, `maximumStrength`, `contrastFactor`, `contrastThreshold`, `opacity`, `scalar` | the remap of the picture's value c: under the minimum, c / gradient + (1 - 1 / gradient) x minimum (0 with no gradient), else min(c, maximum); then saturate((c - threshold) x factor + threshold); the sun is multiplied by saturate((1 + scalar x (c - 1)) x opacity). On the Forge canvas that is c itself |
| `tilt`, `wind` | the picture lies at right angles to the way to the sun s, leaned to the zenith by the tilt: uv = (p . right, p . up) / scale + offset + time x wind, right = normalize(s x (0, 1, 0)), up = right x s (`clouds.basis`, `clouds.uv`; p in the engine's axes and units). The canvas's wind is (0, 0, 0): its clouds stand still |

On the Forge canvas the picture (bitm `-1543280230`, 512 x 512, linear mean 0.55) has its corner on the level's origin, a
tile 1200 units wide near the camera: under the test map's sun its court's floor takes 0.75 to 0.93 of the sun (mean 0.86),
the land within 150 units 0.60 on average. Inferred: the order the cascades are tried in (by range start; the game sorts
them, its comparison was not read).

**Reflections.** Exact, from the game's deferred reflection pass (compute shaders with `cbCubemapConstants`) and the
code that fills its constants: a surface mirrors the reflection cubemaps placed in the level where one reaches it, and
elsewhere one global cubemap, the level's dwsg "Global Cubemap Texture":

    reflection = cube(reflect(view, normal), 10 x roughness) x tint x (sky visibility^2 x factor) x Fresnel x exposure

`tint` is the dwsg's Cubemap Tint x Cubemap Tint Intensity (1 on the Forge canvas), the sky visibility the light
probes' at the pixel, the factor a render setting (RenderCubemapSkyvisFactor, default 1). The reflected ray is sampled
unturned, in the level's axes. With `--dwsg`, when the probe folder beside the dwsg holds the bitmap it names (it is one
of the level's dependencies), `cubemap.py` gives the environment `globalCubemap`:

| Key | What |
|---|---|
| `size`, `levels`, `faces`, `axes` | 128 pixels a face, 8 levels in the tag (128 to 1), the faces +x -x +y -y +z -z of the engine's axes (x forward, y left, z up), Direct3D's face orientation |
| `picture`, `encoding` | the largest level as an RGB PNG (no alpha): the six faces side by side in its top half, each pixel scaled by a power of two, and that power as a grey in its bottom half: colour = top / 255 x 2^(bottom - 128), linear |
| `tint`, `skyVisibilityFactor` | what the game multiplies the cube by (the tint times its intensity), and the factor on the squared sky visibility |
| `mean`, `peak` | the faces' mean colour and brightest pixel, for a reader's check |

The Forge canvas's (bitm `874868237`) is an authored dusk landscape, not the sky the game draws: a low orange sun (18
degrees up, peak 80.6, 29.6, 2.7), mountains, ground and stars, its sky 0.03 to 0.11. The tag's smaller levels are each
blurred further (level 1 keeps a fifth of level 0's contrast): the game reads a rougher surface from a smaller level.
They are not in the file; a viewer blurs the largest its own way. The level's light probe (the cube under "Where it comes
from") is read the same way now: it was read 160 bytes late (the tag's last 1 x 1 level was not counted), every face 40
pixels out of place, which is part of why its side faces did not join.

**Map lights.** The lights a map places (Forge "Light", object `-722308271`, and "Forerunner Light C w/Light",
`-2901354`) are in the court's extras as `environment.lights` (`lights.py`): each light's marker (`0x46e4ed91` on its
model) and the way it shines (the marker's x), in the file's axes and meters, its colour (linear, from the Forge palettes
in `palettes.py`: forg 81 "forge colors" and "Forge Colors Lighting") and its settings, which Ekur's reader leaves out,
read from the map file's own Bond (the object's `#8/#18/#0`). The fields are the game's `m_lightProperties` as its Bond
reader reads them (exe `0x14330d058`, with its reflection names and defaults); every field is also kept as the file has
it under `fields`:

| Name | Field | Default | Test map (Light, Forerunner Light C) |
|------|-------|---------|----------|
| `type` | #0 | 1 | 0 (point), - (spot); 0 point, 1 spot (inferred: the light tag's enum) |
| `colorIndex`, `palette` | #1, #28 | -, 0 | 61 of palette 1, 74 of palette 2; the game's resolver (exe `0x142a6f27c`): 1 the Basic colours, 2 the Lighting colours, else white |
| `brightness` | #2 | | 25, 3.5 |
| `innerCone`, `outerCone` | #17, #18 | 0, 60 | -, 110 / -, 170 (degrees) |
| `nearAttenuation`, `range` | #19, #20 | 0.1, 10 | 20 / 100, 0.2 / 4.8 (units) |
| `staticShadows`, `dynamicShadows` | #21, #22 | true, false | false / -, - / true |
| `fogIntensity`, `minimumRoughness` | #41, #38 | 1, - | |

The game's lighting shader (`pbr_lighting_deferred`) shades a light by a distance window over the distance clamped to
near..range, a cubed near fade and, for a spot, a cone linear in the cosine; how Brightness becomes its energy (the CPU
code that fills the light's row) is not read yet.

**The hammer's blast.** `effects.models.hammerBlast` is what a Gravity Hammer sends out as its swing lands (weap 32486's hit effect -1465803216),
for a viewer to draw at each hit; the map places none. It has the wave's sheet (`mesh`: plain `positions` in units, `normals` and `uvs`, three corners a
triangle; its z bulges forward), how it grows and fades (functions of its age), and the `streaks`, the `ripple` (a ring whose normal map bends the
picture) and the `light` that go with it; its seven pictures are in `modelPictures` by the ids in `pictures`. Read from the tags, but when the second and third
`waves` leave (inferred). A data folder probed without the blast gives the numbers alone.

**A goal's explosion.** `effects.models.goalExplosion` (`blender/goal_explosion.json`) is what the Grifball mode sets off on the plate that is
scored on (effe `1192997229`): layers of fire and smoke (`systems`), the flash's dome, the light on the court, the sparks and embers,
the wave that bends the picture, the lens flare, and what a camera near it feels (`shake`, `screen`: the blur and the color over the whole
picture). `versions` says from how far off (units) each of its versions is played, and from the last on none; each layer has the first and last it is in. The flash
and the wave are in the first two, the rest in the first alone. Every curve is of the particle's age unless it says otherwise; `by` is which of a particle's eight random numbers it goes by. Its 18
pictures are in `effects.modelPictures` when the `--effects` folder holds every one of them: the flipbooks, and the maps of how each frame moves
into the next (BC5 signed: 128 + 127 x the shift), in a grid of `sheet`'s columns.

**Team banners.** The Forge object "Team Banner" (`368654796`) is a frame and a black see-through film; its team's
colour and emblem are an effect the game plays over it (effe `1079702081` at the model's marker, 0.504485 units up):
two flat, still, added sprites. The panel (prt3 `-1529191262`) has the team's colour, the emblem (prt3 `1196230522`)
one of nine pictures of an array (bitm `313587452`), chosen by the object's script by its team. `banners.py` gives the
court's extras `environment.teamBanners` (each banner's place, team, marker and axes; the team is the object's own property,
`#8/#0` field 8) and, with `environment_dump.py --banner <probe tags folder>`, the level environment's `teamBanner`: the
sprites' sizes, light and pixel shaders' numbers, and their pictures. The module says what of it is read and what is inferred.

**Birds.** The Forge object "Birds Distant" (`-1542820153`) plays one particle system (effe `-1324560775`, prt3
`1325925273`): flocks of white doves that rise from it, a few to a dozen at a time every quarter of a minute or so, each
flying for 10 to 20 seconds through a flipbook of 16 frames (bitm `941494087`). `effects.py` gives it beside the waterfall's
(`placedEffects`, and `effects.systems.birds` with `bursts`, when the `--effects` folder holds the flipbook's tag). Their push
(`acceleration`) is in the game's axes and follows the game's wander function, read from the particle update shader: with
`p = frac(phase + age)`, `1 + 0.5 (sin(pi p) cos(2 pi p) + 0.5 (cos(2 pi p / 7) cos(8 pi p) + sin(pi p / 2) cos(14 pi p)))`.
A bird's sprite lies along its velocity, the picture's left ahead (the particle vertex shader's billboard 2, and the
material's texture transform of -1, -1), and takes 0.3 of the camera's exposure (`exposureAmount`). Left out: the
optical-flow map its frames blend by (`-1278115711`).

**Soft edges.** These particles fade out where something solid stands close behind them: alpha x saturate((the depth behind -
their own) / (`depthFade` x the FX scale)), the material's `DepthFadeRange` in game units (the streaks' is `depthFadeRange`
among their material's constants).

**Waterfall.** A map's waterfall is Forge effect objects: "Steam Falling Large Unlit" (`1694480405`, effect
`-590121296`, prt3 `208083685`) stacked down a cliff, and "Water Tubulent Splashes 4x16" (`-106979345`, effect
`807061757`, prt3 `-1301286196`) at its foot. `effects.py` gives the court's extras `environment.placedEffects`: each
object's marker (0.2 units up its up, as the beacon's), axes, FX scale (property block `#8/#25` key 7) and primary and
secondary colours (keys 4 and 6, forge colours; inferred from the beacon, where they match its effect's colours); and,
with `environment_dump.py --effects <probe tags folder>`, the level environment's `effects`: each particle system read
from its tags (emitters, rate, lifespan, speed, gravity and drag, size and alpha over life, intensity, tint, the camera
fades and the distance it is dropped at) and its flipbook as one picture (a 2D array bitmap: steam `631483598`, 15 frames
of 512 pixels; splash `414382808`, 2 of 1024; laid out in a grid of 256-pixel cells). An array's pixels are the tag's
last bytes mip by mip, each mip every layer in turn (`bitmap.decode_layers`).

The FX scale scales a particle's size, where it starts and how far it moves (each step adds the scale x its velocity), not its lifetime.
The gravity the multiplier scales is the game's own, 4.1712594 units/s² (`effects.gravity`). Not drawn yet: the optical-flow maps the
flipbook's frames blend by.

The long streaks of such a waterfall are neither of those: they are a third object, "Forerunner Energy Stream Long 02"
(`-735518571`, bloc `-788514390`, effect `-1153166606`), recoloured. Its two particle systems each hold one particle that
never dies, and the particle is a model (pmdf `279794466`, 7.5 units long, 3 wide) drawn through shdv `106108867`: six
pictures sliding along it, added to the scene, shown to 200 units (the steam is dropped at 20, the splashes at 57, in
the game's units whatever the FX scale). `placedEffects` gives it as `energyStream`, and `effects.models` its numbers
(`effects.MODELS`: bounds, layers, offsets, light and alpha by camera distance, slide rates). When the `--effects`
folder holds the model and the layers' prt3s, the entry carries what a viewer needs to draw it: `mesh` (the pmdf's
compressed, unindexed vertices joined and indexed: positions, texcoords and indices as base64 uint16 with the bounds
they span; a funnel, 3 units wide at its y -0.58 end and 1.5 at its y 6.93 end), each layer's `material` (shdv
`106108867`'s `$Globals` as the prt3 holds it: the five sampled pictures' transforms and every switch and strength of
the pixel shader's mix, shbc `1529962723`) and, in `effects.modelPictures` by bitmap id, the pictures the shader samples
(512 pixels at most; the two the beam already carries are named in `beamPictures` instead), with each one's curve in
`pictureCurves` (its bitmap's curve byte: all sRGB but the linear distortion map; the mix is of linear light, so a
viewer must sample the sRGB ones as such: read raw, the fall is a solid white sheet instead of faint streaks). The constants are the
prt3's resource block: a tag's section-2 blocks start after all of its tag data (header size + data size), which
`dws.TagFile.block` now does. The first layer's mix, from those constants: distortion `((d.r x 2 - 1) x 0.025, d.g x
0.08)` from the distortion map at 4 x 2; colour `saturate(0.4 x Tex_01 ^ 0.15 + Texture_02)` with both layers read at
uv + 0.1 x distortion (Tex_01 at 1 x 1 offset u 0.5, Texture_02 at 2 x 1.5); alpha that sum's red x `Tex_Alpha` x
`Tex_Alpha_02` (at 1 x -0.7), neither distorted. Measured against the game's pictures, not read: the model's length
stands up the world from the object at 7.5 units x the FX scale, its width along the object's up. Not read: its
generator system (efge `1363059485`).
Forge colour 10 (the map's secondary colour for it) is black: the table's entry has a name the strings lack and colour
bytes all zero, so its second layer, tinted by it, adds nothing there.

**Reflection volumes.** A map's Forge Reflection Volumes (object `43333489`) are in the court's extras as
`environment.reflectionVolumes` (`reflections.py`): for each, `position` (where the game makes the volume's cubemap:
the object's place) and `min`, `max` (the box round its boundary), in the file's axes and meters. The boundary is the
shape every Forge zone has, at `#8/#0/#0/#0/#0` of the map file's object: `#0` the shape (3 a box), `#5`..`#8` the
box's width, length, top and bottom from the object's place, each a struct of one 16.16 fixed-point integer in game
units. Read: the numbers (Sigma Stadium's: 125, 125, 1, 1: a slab over the whole court whose top is 1.75 units over
the floor). Inferred: which is which (their order, and Forge's names for a zone's box), and that the width lies
across the object's forward. Measured in the game's pictures: the floor in that slab mirrors the sky as one soft
patch where a mirror would show the middle of the slab's top, which is what a cubemap fitted to this box does.

**Shadow meshes.** The game does not cast an object's shadow with the mesh one sees: nearly every model carries a second,
much simpler one for each of its permutations that is never drawn (its tag's "mesh is custom shadow caster"), 840
triangles for a cliff rock of 8,412. A viewer that casts with the seen meshes has them lie in the shadow of their own
detail. `blender/shadowmeshes.py` reads them from the model tags a data build probes into the data folder's
`shadows/<model>.json`, and a court whose folder has them carries `environment.shadowMeshes`: a list of
`{positions, indices, min, max, at}`, all but the box base64 of little-endian numbers: 16-bit positions (0 to 65535 runs
from `min` to `max`), three 16-bit indices a triangle, and for every place the mesh stands at twelve floats, a 3 x 4
matrix row by row from the mesh's own coordinates to the file's. A telescoping object's is built to size as the object
is. The seen meshes they stand for have `shadowMesh: true` in their glTF `extras` (three.js: `mesh.userData`), and are the
ones that should then cast nothing. For a court of 1,800 such objects they are 3.7 million triangles in place of 10.8,
and 0.8 MB of the file. The phone copy leaves them out, the marks stay; a data folder without `shadows/` gives neither.

**Light probes.** A Forge map's author bakes its light: `lightprobes.blob`, which the game's UGC storage serves beside
`map.mvar` (a map never baked has none). Posted as `lightProbes`, it is carried as `environment.lightProbes` for a viewer
that lights a court as the game does (`blender/lightprobes.py`); the phone copy leaves it out, and a file that cannot be
read leaves the court without it.

- **The file**: three big-endian numbers (2, the length, 0x1fffff), a Bond value, and in it a zlib stream. Unpacked: the
  region's box (floats at 8 and 24), its count of probes along x, y and z (40), how far its light fades either side of the
  box's faces, along the ground and up (52), and from byte 72 the probes, 1,344 bytes each, x fastest, then y, then z. A
  probe is the bounced light (8 x 8 R11F_G11F_B10F), the distance to what it sees and its square (16 x 16 of two half
  floats), and the square root of the sky's visibility (8 x 8 bytes): octahedral pictures of the engine's axes, x across
  and **y down the rows**, z over 0 in the middle, with a one-texel border that repeats the texels across it. Probe i
  stands at min + (i + 0.5) x (max - min) / count.
- **What the court carries**: `min`, `max`, `count`, `fade`, `farthest`, `widest` and `data`, a deflated text in base64: plane
  by plane, every probe's texels inside the borders, rows first: the light's four bytes (lowest first), the sky's byte,
  the distances' mean and their spread, a byte each (x `farthest` / 255 and x `widest` / 255). A probe that no surface
  of the exported court can read, nor anything moving one cell over a surface, is zeros. Sigma Stadium's 11,774 come to
  4.2 MB with every probe kept.
- **How the game reads it** (its probe pass, compute shader -712368761, and the constants 0x140afe45c fills): the light is
  the eight probes round a place, each weighed by its trilinear share (an axis at least 0.001) x (((the way to it) . n / 2 +
  1/2)^2 + 0.2) x Chebyshev's bound of the distance from the probe to the place, moved by min(1, spacing / 10) x (4 x the way
  to the camera + n). The bounced light is then times the level's static tint, the sky's visibility (the byte squared) times the
  level's sky light.

**What this does not give.** The names of the tags show that what the Forge canvas ships is a template: the cube is `cubemap_default_bsp01_marker`, the fog tag is `lighting\fog\faber_arena_level_template` and the camera effects `lighting\camera\faber_arena_level_template`. The values above (a dusk, a low orange sun) are therefore a placeholder, not the sky the game shows; `environment.source` says `level-template-probe`, and a viewer should not treat them as the game's look. The game's sky is computed at run time from `dwsg` and a generated time-of-day graph (`fo11_blank_mp_basic_dws_...{tg}`) that is not a tag of its own in the game files, so it is not decoded: the `dwsg` holds parameter tables (no table of times from 0 to 24 and values), not keyframes. The cube's four side faces do not join at their edges (the ground reaches different heights in each; orientation, face order and field-of-view searches found no arrangement that meets), so `environment_dump.py` writes the picture only with `--picture` and the default environment is the `zenith`/`horizon` gradient and the sun. Both maps read use the same level, so they get the same environment. Fog is not exported: the `fogg` floats listed above are the template's and could not be checked against a render of the game.

## Matches

`POST /matches` takes a whole match and makes a Blender file of it (`.blend`, most of a GB): the map as `POST /blends` makes it, every
player's Spartan on a control rig, moving as the match's replay has them, their first-person arms, the ball, the effects, the sounds
and the light. The body is a tar (`Content-Type: application/x-tar`), of at most `MatchMaxBytes`, with these files at its top:

| File | What |
| --- | --- |
| `replay.json` | the match's replay, as Grif serves it (`GET /matches/{id}/replay` there) |
| `map.mvar`, `lightprobes.blob` | the map's own files, as `POST /courts` takes them; the light probes too, as the Spartans and all else that is no part of the map are lit by them alone |
| `court.glb` | the map's court, as `POST /courts` made it |
| `full-<id>.glb`, `lite-<id>.glb`, `fp-<id>.glb` | each player's model, light model and first-person arms, `<id>` being the player's in the replay |
| `clips-hammer.glb`, `clips-sword.glb`, `clips-ball.glb`, `clips-shared.glb` (if there is one) | `/spartan-animations/{weaponClass}` |
| `fpclips-hammer.glb`, `fpclips-sword.glb`, `fpclips-ball.glb` | `/first-person-animations/{weaponClass}` |
| `ball.glb`, `thruster.glb`, `sounds.glb` and `medals.glb` (if there are any) | `/objects/...` |
| `goals.json` (if there is one) | the map's goal plates, `[{ "team", "x", "y", "z" }]` in the film's feet: where the explosion of a goal stands (without it, where who scored stood) |

The answer, and `GET /matches/{id}`, are `{ id, state, error }`; `GET /matches/{id}/file` is the finished file, and takes a `Range`. The
same match made by the same scripts has the same id. It is a job like a render, after every court that waits, and takes some ten
minutes: at most `MatchMaxQueued` wait and one is taken in at a time (503 with `Retry-After`). A finished file is kept for
`MatchDays`, and only the newest `MatchMaxKept`.

It is made in three steps (`blender/theater/`):

1. `record/` runs Grif's own replay scene in Node with nothing drawn, and writes down where every bone is in every frame, and what
   else the site works out: the blasts, the sounds, the score, which first-person clips play. `build.mjs` makes one file of it and
   of Grif's code at the commit the Dockerfile pins (`GRIF_COMMIT`), so that a match in Blender plays as it does on the site.
2. `pack.py` turns the movement to the control rig's own bones and packs it small.
3. `match.py` builds it all into the map's file, a module a step. The `match_*.py` scripts are not run here alone: they go into the file, and play
   the match in it (Blender asks whoever opens it whether they may).

The control rig is Purplmunkii's, from [Ekur](https://github.com/TheHaloArchive/ekur) (GPL-3.0): the finished file has the credit and the
license's name in its text "Credits and license".

## Settings (`Render:` section / `Render__X` environment)

`BlenderPath`, `ScriptPath`, `AnimationsScriptPath` (`/app/blender/playerclips.py`), `CourtScriptPath` (`/app/blender/court.py`), `CacheDirectory` (`/cache`), `WorkDirectory` (`/tmp/render`), `Device` (`auto`; see below), `MaxConcurrentJobs` (1; a
render needs several GB of RAM), `MaxQueued` (20; more gets 503), `SubmitsPerMinute` (60 per address; more gets 429),
`CacheDays` (30; older results are deleted), `TimeoutSeconds` (1800), `WarmImports` (true), `Cores`, `WeaponsPath`, `PosesPath`,
`BodiesPath` (`/app/blender/bodies.json`), and the courts' limits `CourtMaxRadius` (1000), `CourtMaxObjects` (10000),
`CourtMaxPictures` (1000), `CourtMaxMegapixels` (512), `CourtTimeoutSeconds` (1800), `CourtMaxQueued` (2) and
`CourtMaxUploads` (2): see Courts; and the matches' `MatchScripts` (`/app/blender/theater`), `NodePath` (`node`), `MatchMaxBytes`
(1 GB), `MatchMaxQueued` (2), `MatchTimeoutSeconds` (1800, each step), `MatchDays` (7) and `MatchMaxKept` (8): see Matches.

**`Device`: a graphics card or the CPU.** `cpu` has Cycles bake every texture and draw the still pictures, as ever. `gpu` has Eevee
do it with the ordinary graphics driver (`/dev/dri`; no ROCm or CUDA): a bake is then a picture of the mesh laid out by its
unwrap (`blender/gpubake.py`). `auto` takes the card when the container has one it may open, and makes a run that died on
it once more on the CPU; `gpu` fails without one. Baked by the CPU whatever the setting: the surface directions (normal
maps), and a material that reads more than its texture coordinates or lets something show through. The still pictures
look a little different from the two. A container gets the card from a device plugin (`/dev/dri/renderD128`) and needs the
device's group (`supplementalGroups`).

Jobs are held in memory: after a restart an unfinished job answers 404 and the client posts the loadout again (finished
results are still in the cache). A render that cannot load all its materials fails rather than being cached degraded.

## Not done yet

- GLB output is untested against real data: Blender's glTF exporter only reads Principled shaders, and Ekur's layered
  materials may need baking first.
- No listing of the pieces and coatings a core has, and no gamertag input.
- Only the default pose and camera.
- Courts: a material of a shader that is not read here is neutral grey; no decals, and a baked material has no normal
  map. A surface too large to bake shows one layer of its material. Sky and sun are the level probe's only (see Sky, fog and sun); no fog.

Licensed MIT; Ekur is GPL-3.0 and is fetched at image build time.

## Operations

- **Swagger**: `/swagger` (OpenAPI 3.2 at `/swagger/v1/swagger.json`).
- **Health**: `/health/live` runs no checks; `/health/ready` checks that Blender, the mounted data (`Render:DataDirectory`) and a writable cache are there.
- **Telemetry**: metrics and traces go out over OTLP only, configured by the standard `OTEL_*` variables and on when `OTEL_EXPORTER_OTLP_ENDPOINT` is set. Metrics: `spartan_render.jobs` (by `outcome`: done, failed, cancelled, cached, rejected, joined, and for a court refused: its map or the data cannot give one; a court's samples also carry `kind` = `court`, an animation export's `kind` = `animations`, a match's `kind` = `match`), `spartan_render.duration` (seconds), `spartan_render.queue_depth`, `spartan_render.phase_duration` (seconds, by `phase`: import, materials, pose, mesh, bake, export, lite, scene, render, and a court's map, import, unwrap, bake, materials, scene and export, and `output`: png, glb or court; a bake is one sample per mesh and texture, so sum it), `spartan_render.phase_memory` (bytes, Blender's highest memory within a stage), `spartan_render.phase_pictures` (bytes, what of it is pictures) and `spartan_render.phase_card_memory` (bytes, the graphics card's memory in use), each by `phase` and `output`, `spartan_render.bake_duration` (seconds a texture, by `device`: gpu or cpu, `pass`, `side` and `output`) and `spartan_render.bake_part_duration` (what a bake on the card went into, by `part`: mesh, draw, read, margin, store); the same stages, with their memory, are events on the `render` span, which carries the run's highest memory and its stage (`render.memory.peak`, `render.memory.peak_phase`); each Blender run ends in one log line with all of it; each render is one `render` span, each court export one `court` span, each match one `match` span.
- **Client address**: behind a proxy, set `ForwardedHeaders:KnownIPNetworks` (or `KnownProxies`, `ForwardedForHeaderName`) so the submit rate limit counts real clients.
- **Helm chart**: `charts/infinite-spartan-render` (one replica, Recreate, read-only root, the game data PVC mounted read-only at `/data`, a cache PVC, NetworkPolicy, Traefik IngressRoute, PrometheusRule). CI lints, unit-tests and schema-checks it.
- **Integration tests** (`TestCategory=Integration`: real Blender and Ekur renders against the game data) run in CI only when asked, because their runner is heavy and competes with the running service for memory: add the `integration` label to a pull request (it then runs on each push while the label is on), or start the `CI` workflow by hand (Actions > CI > Run workflow, with an optional ref). They do not run on a plain push to a pull request or on a push to main; the unit tests, the image build and the analysis run on every push as before.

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
