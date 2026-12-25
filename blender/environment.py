"""A court's environment (sky, sun) as the GLB carries it: scene.extras.environment. Pure; court.py reads the map and
the data folder and calls this.

The environment of a level is made once from the game's files (environment_dump.py) and kept in the data folder as
environment/<level tag id>.json and .png; here it is read, completed with what the map itself chooses and written into
the GLB's JSON chunk, so any glTF viewer still loads the file."""
import json
import math
import struct
from pathlib import Path

from hdrsky import data_uri

JSON_CHUNK = 0x4E4F534A
BINARY_CHUNK = 0x004E4942


def read_environment(data, level_id):
    """The environment kept for a level, with its picture as a data URI in sky.equirect.uri, or None when the data
    folder has none (or it cannot be read)."""
    folder = Path(data, "environment")
    try:
        environment = json.loads((folder / f"{level_id}.json").read_text())
        if not isinstance(environment, dict):
            return None
    except (OSError, ValueError):
        return None
    picture = folder / f"{level_id}.png"
    if picture.is_file() and isinstance(environment.get("sky"), dict) and isinstance(environment["sky"].get("equirect"), dict):
        environment["sky"]["equirect"]["uri"] = data_uri(picture.read_bytes())
    return environment


def plain(value):
    """A Bond value (Ekur's madeleine reader: .id, .type.name, .value) as plain data: a struct as {field id: value}, a list
    or set as a list, anything else as its value; None stays None."""
    if value is None:
        return None
    kind = getattr(getattr(value, "type", None), "name", "")
    if kind == "Struct":
        return {element.id: plain(element) for element in value.value}
    if kind in ("List", "Set"):
        return [plain(element) for element in value.value]
    return value.value


def _number(fields, key):
    v = fields.get(key)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


# The map's "Light & Atmosphere" settings (#1/#39 of a Forge map file). The file has field numbers, not names. The sky's
# and the fogs' are named by what the game's own code does with each (README, "Sky": the field's place in the settings
# object, its override flag, and the level setting its value is copied into); the others after the game's Forge menu
# (the Lua tag ui\olympus\hud\player_huds\forge\nodegraphs\forge_menu_mapproperties_dws), by order, type and range.
# The game applies a setting only where the map's flag for it is set (the sets #11 and #12, kept under "fields").
LIGHTING = {"sunIntensity": 0, "sunColorIndex": 1, "lightBounceIntensity": 3, "skyLightIntensity": 5, "windSpeed": 10,
            "sunColorPalette": 18}
# Sky Rendering: Rayleigh Scale, Mie Scale, Rayleigh / Mie Multiplied Tint Strength (flag bits 25, 26, 28, 30 of #11)
SKY_RENDERING = {"rayleighScale": 23, "mieScale": 24, "rayleighTintStrength": 27, "mieTintStrength": 30}
# Volumetric Fog: VolFog Density, Near Range, Far Range (flag bits 21, 23, 24 of #11)
VOLUMETRIC_FOG = {"density": 14, "nearRange": 16, "farRange": 17}
# Atmospheric Scattering Fog: Fog Extinction Offset, Fog Extinction Fade Distance, Bruneton Fog Intensity, Fog Depth
# Scale, Bruneton Fog Falloff End Up / Down, Rayleigh Strength, Inscattering Strength (bit 31 of #11, bits 0..6 of #12)
ATMOSPHERIC_FOG = {"offset": 31, "nearFalloff": 32, "intensity": 33, "depthScale": 34, "falloffUp": 35, "falloffDown": 36,
                   "skyFogIntensity": 37, "inscattering": 38}


def map_lighting(fields):
    """A map's Light & Atmosphere settings (plain #1/#39: {field id: value}) by name, with every field as the file has it
    under "fields" (those not named yet included); None for a map without them."""
    if not isinstance(fields, dict):
        return None
    named = {name: _number(fields, key) for name, key in LIGHTING.items()}
    direction = fields.get(2)
    if isinstance(direction, dict):
        named["sunDirection"] = {"yaw": _number(direction, 0), "pitch": _number(direction, 1)}
    wind = fields.get(9)
    if isinstance(wind, dict):
        named["windDirection"] = {"yaw": _number(wind, 0), "pitch": _number(wind, 1)}
    named["skyRendering"] = {name: _number(fields, key) for name, key in SKY_RENDERING.items()}
    named["volumetricFog"] = {name: _number(fields, key) for name, key in VOLUMETRIC_FOG.items()}
    named["atmosphericFog"] = {name: _number(fields, key) for name, key in ATMOSPHERIC_FOG.items()}
    named["fields"] = {str(key): value for key, value in sorted(fields.items())}
    return named


def with_map(environment, light_probe_spacing=None, lighting=None):
    """The environment with what the map itself sets: its automatic light probes' spacing (#1/#46, the game's
    m_automaticLightProbesSpacing: a distance, which an earlier guess took for a time of day; a map has no time of day
    setting) and its Light & Atmosphere settings (plain #1/#39, as "mapLighting": map_lighting)."""
    if environment is None:
        return None
    result = dict(environment)
    if (isinstance(light_probe_spacing, (int, float)) and not isinstance(light_probe_spacing, bool)
            and math.isfinite(light_probe_spacing) and light_probe_spacing > 0):
        result["automaticLightProbesSpacing"] = float(light_probe_spacing)
    named = map_lighting(lighting)
    if named is not None:
        result["mapLighting"] = named
    return result


def put_extras(document, extras):
    """The given dict merged into the extras of a glTF document's scene."""
    document["scenes"][document.get("scene", 0)].setdefault("extras", {}).update(extras)


def add_scene_extras(glb, extras):
    """The GLB (bytes) with the given dict merged into scenes[0].extras; the binary chunk is untouched."""
    magic, version, _ = struct.unpack_from("<4sII", glb, 0)
    if magic != b"glTF" or version != 2:
        raise ValueError("not a GLB 2")
    length, kind = struct.unpack_from("<II", glb, 12)
    if kind != JSON_CHUNK:
        raise ValueError("the first chunk is not JSON")
    document = json.loads(glb[20:20 + length])
    put_extras(document, extras)
    body = json.dumps(document, separators=(",", ":")).encode()
    body += b" " * (-len(body) % 4)
    rest = glb[20 + length:]
    total = 12 + 8 + len(body) + len(rest)
    return struct.pack("<4sII", b"glTF", 2, total) + struct.pack("<II", len(body), JSON_CHUNK) + body + rest
