# `PlayGrifball.InfiniteSpartanRender.Client`

.NET client for the [Infinite Spartan Render](https://github.com/PlayGrifball/infinite-spartan-render) API, which renders a
Halo Infinite Spartan to a PNG or exports it as a GLB, and exports the court of a Forge map as a GLB.

## Install

```shell
dotnet add package PlayGrifball.InfiniteSpartanRender.Client
```

```csharp
using PlayGrifball.InfiniteSpartanRender.Client;

builder.Services.AddInfiniteSpartanRenderClient(o => o.BaseAddress = new Uri("http://infinite-spartan-render:8080/"));
// or from configuration: builder.Services.AddInfiniteSpartanRenderClient(builder.Configuration.GetSection("SpartanRender"));
```

## Use

A render takes minutes, so asking returns a job. An identical earlier request is answered at once from the API's cache.

```csharp
// One file
var png = await client.RenderAsync(new SpartanLoadout { Core = "Mark VII", Armor = { ["helmet"] = "Mk 7" } });
// A piece with no name (some kits) by region id and permutation id: Parts = { new SpartanPart(-592012529, 1704860283) }

// The pieces of the flow
var job = await client.SubmitAsync(new SpartanLoadout { Core = "Yoroi", Output = "glb" });
job = await client.WaitAsync(job);
var glb = await client.GetFileAsync(job.Id);

// A whole Spartan in a stance and in the neutral one: eight files (body and head in each pose, one rigged GLB, its
// light model, glb-lite, and that model's phone copy, glb-phone, and the first-person arms holding the hammer and the
// sword, fp-arms)
var set = await client.SubmitSetAsync(new SpartanSetRequest { Core = "Mark VII", Stance = 39388885 });
set = await client.WaitAsync(set);
foreach (var item in set.Items) File.WriteAllBytes($"{item.Name}.{item.Output}", await client.GetFileAsync(item));

// The game's own clips for a weapon class ("hammer", "sword", "ball"): one animation-only GLB for every Spartan model.
// The API makes it once; the call waits while it does (five minutes at most unless told otherwise).
var clips = await client.GetSpartanAnimationsAsync("hammer");

// The game's first-person clips for a weapon class, to play on a set's fp-arms model (the first-person view of a replay)
var firstPerson = await client.GetFirstPersonAnimationsAsync("hammer");

// The light model alone, for a viewer that shows several Spartans at once: a few MB, the stance clip only, and its weapons (the stance's and
// those of ExtraPoses, hidden: each a node whose extras say which weapon it is)
var lite = await client.RenderAsync(new SpartanLoadout { Core = "Mark VII", Output = "glb", Size = SpartanLoadout.Lite, Stance = 39388885 });

// The ball of a ball game as a small textured GLB (one node named "ball"); the API makes it once
var ball = await client.GetBallAsync();

// A Forge map as a GLB (meters, y up, the court at the origin), from the map file's bytes; Radius = 30 for only that far around the court
var court = await client.WaitAsync(await client.SubmitCourtAsync(new ForgeCourtRequest { Map = mapBytes }));
if (court.IsDone) File.WriteAllBytes("court.glb", await client.GetCourtFileAsync(court.Id));   // court.Skipped: objects whose model the API's data lacks

// A whole match as a Blender file (most of a GB, some ten minutes): a tar of its replay, its map and its players' models, whose names the API's README has
var match = await client.SubmitMatchAsync(tar);   // then GetMatchAsync(match.Id) until it is done
using var file = await client.OpenMatchFileAsync(match.Id);
```

`SpartanRenderException` carries the status code: 400 (invalid loadout or court request, with the API's message), 404 (no such weapon class), 413 (a map
over 32 MB), 429 (rate limit) or 503 (queue full, too many courts waiting or maps being sent, no Forge data for a court, or no animations in the
game data), with `RetryAfter` when the API gave one. Jobs,
sets and courts are held in the API's memory, so after an API restart `GetJobAsync`, `GetSetAsync` and `GetCourtAsync` return null
and `WaitAsync` throws: submit again. A failed court's `Error` says why when the map or the radius can never give one (the map
cannot be read, nothing within the radius, more objects or pictures than a court may have, or too long an export): the API
remembers that, and the same request again comes back failed at once. Without a radius the whole map is exported, which
takes several minutes and is kilometres wide (the court is at the origin); a radius is 1 to 1000, in whole units.
