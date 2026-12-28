"""Writes a level's environment (what court.py puts in the GLB's scene extras) into the data folder, from the raw bytes
the dumper's research mode writes for the level's light-probe cube map (see the README, "Sky, fog and sun"):

    python environment_dump.py <cube bitmap tag .bin> <level tag id> <data folder> [--picture] [--dwsg <dwsg tag .bin>]
        [--display <rrt bitmap tag .bin> <output lut bitmap tag .bin>] [--beam <probe tags folder>] [--effects <probe tags folder>]
        [--stars <probe tags folder>] [--banner <probe tags folder>]

writes <data folder>/environment/<level id>.json, and <level id>.png with --picture (the cube's sides do not join: see the README).
With --dwsg, the level's Dynamic World State globals (dws.py: its sun, dynamic sky and atmosphere) are in it too, as "dws":
what the game's sky shader draws with. With --display, the game's SDR display grade (display.py: the table its compute
shader bakes from the two lookup bitmaps) is in it too, as "display". With --beam, the Forge beacons' effect (beams.py: its
loop, systems and pictures, read from bitm_<id>.bin and bitm_<id>_resource_<n>.bin in the folder) is in it too, as "beam". With --effects, the Forge waterfall's
effects (effects.py: their systems and flipbooks, from bitm_<id>.bin in the folder; and, when the folder has them, the
energy stream's model pmdf_<id>.bin, its layers' prt3_<id>.bin and its bitmaps) are in it too, as "effects". With --stars, the sky dome's
stars (stars.py: the star sphere's material, its UVs and its two pictures, read like the beam's) are in it too, as
"stars". With --banner, how a Forge team banner is drawn (banners.py: its panel, its emblems and their pictures, read like the
beam's) is in it too, as "teamBanner", when the folder holds every picture of it. Needs numpy only."""
import json
import sys
from pathlib import Path

import numpy

import banners
import beams
import bitmap
import clouds
import cubemap
import effects
import display
import dws
import hdrsky
import stars

def read_cube(raw):
    """The six faces (6, size, size, 3) of a cube bitmap tag, its largest level (cubemap.read_faces: the levels are the
    tag's last bytes, one more of them than its mipmap count)."""
    width, _, _, mipmaps = bitmap.describe(raw)
    return cubemap.read_faces(raw, width, mipmaps)


def global_cubemap(folder, settings):
    """The environment's "globalCubemap" (cubemap.describe) when the level's dwsg names a global cubemap and the probe
    folder holds that bitmap (it is one of the level's own dependencies); None otherwise."""
    texture = settings.get("texture")
    if texture is None:
        return None
    path = folder / f"bitm_{texture}.bin"
    if not path.is_file():  # NOSONAR: the probe's own output folder, given by the build
        return None
    return cubemap.describe(path.read_bytes(), settings)  # NOSONAR


def cloud_shadows(folder, settings):
    """The environment's "cloudShadows" (clouds.describe) from the dwsg's settings and those of its cascades' bitmaps the
    probe folder holds (they are the level's own dependencies); None without settings or a cascade that covers something."""
    if not settings:
        return None
    ids = {c["texture"] for c in settings.get("cascades", []) if c.get("texture") is not None}
    held = [i for i in ids if (folder / f"bitm_{i}.bin").is_file()]  # NOSONAR: the probe's own output folder
    return clouds.describe(settings, bitmap_tags(folder, held))


def nebula(folder, intensity):
    """The environment's "nebula" (stars.describe_nebula) when the probe folder holds the nebula's bitmap; None otherwise
    (a data build from before it was probed)."""
    if not (folder / f"bitm_{stars.NEBULA_BITMAP}.bin").is_file():  # NOSONAR: the probe's own output folder
        return None
    tag, chunks = bitmap_tags(folder, [stars.NEBULA_BITMAP])[stars.NEBULA_BITMAP]
    return stars.describe_nebula(tag, chunks, intensity)


def team_banner(folder):
    """The environment's "teamBanner" (banners.describe) when the probe folder holds every picture of it; None otherwise
    (a data build from before they were probed)."""
    if not all((folder / f"bitm_{i}.bin").is_file() for i in banners.bitmaps()):  # NOSONAR: the probe's own output folder
        return None
    return banners.describe(bitmap_tags(folder, banners.bitmaps()), 3.048)


def summary(environment):
    """One short line for the log: each key of the environment and its size as JSON. Never the environment itself: with
    the display table and the beam's pictures it is megabytes, and a log line over Loki's entry limit (256 KiB) made
    Alloy drop the whole batch it was in (2026-12-22)."""
    sizes = ", ".join(f"{key} {len(json.dumps(value))} B" for key, value in environment.items())
    return f"environment written: {sizes}"


def bitmap_tags(folder, ids):
    """Bitmaps from the dump tool's probe folder: {id: (tag bytes, [resource chunk bytes])}."""
    tags = {}
    for tag_id in ids:
        tag = (folder / f"bitm_{tag_id}.bin").read_bytes()  # NOSONAR
        chunks = [p.read_bytes() for p in sorted(folder.glob(f"bitm_{tag_id}_resource_*.bin"))]  # NOSONAR
        tags[tag_id] = (tag, chunks)
    return tags


def beam_tags(folder):
    """The beam's bitmaps from the dump tool's probe folder."""
    return bitmap_tags(folder, beams.BITMAPS.values())


def stream_tags(folder):
    """The energy stream's tags from the probe folder (effects.describe_stream's `stream`): its model, its layers' prt3s
    and the bitmaps its shader samples. None when the folder has no model (a data build from before the stream was
    probed): the effects are then described without it."""
    stream = effects.MODELS["energyStream"]
    model = folder / f"pmdf_{stream['model']}.bin"
    if not model.is_file():  # NOSONAR: the probe's own output folder, given by the build
        return None
    return {"model": model.read_bytes(),  # NOSONAR
            "layers": {layer["prt3"]: (folder / f"prt3_{layer['prt3']}.bin").read_bytes() for layer in stream["layers"]},  # NOSONAR
            "bitmaps": bitmap_tags(folder, [i for i in effects.stream_bitmaps() if i not in beams.BITMAPS.values()])}


def blast_tags(folder):
    """The hammer's blast's tags from the probe folder (effects.describe_blast's `blast`): its model and its bitmaps. None when
    the folder has no model (a data build from before the blast was probed)."""
    blast = effects.MODELS["hammerBlast"]
    model = folder / f"pmdf_{blast['model']}.bin"
    if not model.is_file():  # NOSONAR: the probe's own output folder, given by the build
        return None
    return {"model": model.read_bytes(), "bitmaps": bitmap_tags(folder, blast["pictures"].values())}  # NOSONAR


def goal_tags(folder):
    """The goal explosion's bitmaps from the probe folder (effects.describe_goal's `tags`). None when the folder has not every one
    (a data build from before they were probed)."""
    ids = effects.goal_bitmaps()
    if not all((folder / f"bitm_{tag_id}.bin").is_file() for tag_id in ids):  # NOSONAR: the probe's own output folder, given by the build
        return None
    return bitmap_tags(folder, ids)


def flipbook_tags(folder):
    """The effects' flipbooks' tags from the probe's own output folder. The birds' came later than the others: a folder
    without it gives the effects without the birds."""
    files = {tag_id: folder / f"bitm_{tag_id}.bin" for tag_id, _, _ in effects.BITMAPS.values()}
    later = effects.BITMAPS["birds"][0]
    return {tag_id: path.read_bytes() for tag_id, path in files.items() if tag_id != later or path.is_file()}  # NOSONAR


def main(argv):
    raw = Path(argv[1]).read_bytes()  # NOSONAR
    level = argv[2]
    out = Path(argv[3], "environment")
    out.mkdir(parents=True, exist_ok=True)  # NOSONAR
    png, environment = hdrsky.describe(numpy.nan_to_num(read_cube(raw), nan=0.0, posinf=1e4), picture="--picture" in argv)
    if "--dwsg" in argv:
        # The build's own probe file (an operator tool run on paths it is given)
        environment["dws"] = dws.read_dwsg(Path(argv[argv.index("--dwsg") + 1]).read_bytes())  # NOSONAR
        mirrored = global_cubemap(Path(argv[argv.index("--dwsg") + 1]).parent, environment["dws"].get("cubemap", {}))
        if mirrored:
            environment["globalCubemap"] = mirrored
        shadows = cloud_shadows(Path(argv[argv.index("--dwsg") + 1]).parent, environment["dws"].get("cloudShadows"))
        if shadows:
            environment["cloudShadows"] = shadows
    if "--display" in argv:
        at = argv.index("--display")
        # The build's own probe files, like --dwsg
        environment["display"] = display.describe(Path(argv[at + 1]).read_bytes(), Path(argv[at + 2]).read_bytes())  # NOSONAR
    if "--beam" in argv:
        at = argv.index("--beam")
        # The build's own probe files, like --dwsg
        environment["beam"] = beams.describe(beam_tags(Path(argv[at + 1])), 3.048)
    if "--effects" in argv:
        folder = Path(argv[argv.index("--effects") + 1])
        environment["effects"] = effects.describe(flipbook_tags(folder), 3.048, stream_tags(folder), blast_tags(folder), goal_tags(folder))
    if "--stars" in argv:
        # The build's own probe files, like --dwsg
        environment["stars"] = stars.describe(bitmap_tags(Path(argv[argv.index("--stars") + 1]), stars.BITMAPS.values()))
        band = nebula(Path(argv[argv.index("--stars") + 1]), environment.get("dws", {}).get("vista", {}).get("nebulaIntensity", 1.0))
        if band:
            environment["nebula"] = band
    if "--banner" in argv:
        banner = team_banner(Path(argv[argv.index("--banner") + 1]))
        if banner:
            environment["teamBanner"] = banner
    if png:
        (out / f"{level}.png").write_bytes(png)  # NOSONAR
    (out / f"{level}.json").write_text(json.dumps(environment, indent=1))  # NOSONAR
    print(summary(environment))


if __name__ == "__main__":
    main(sys.argv)
