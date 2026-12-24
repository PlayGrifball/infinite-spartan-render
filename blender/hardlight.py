"""A light bridge's hard light (the game's shader 1814234000) and the light beam the game adds over it (1924643363),
carried for a viewer to draw them per pixel as the game does: the PLAYGRIFBALL_hard_light material extension, whose
`shader` says which. Without it each is one flat colour (forge.bridge_look, forge.beam_look).

The shader's forward pass, read from its bytecode (see the README's "Hard light"): a pill-shaped frame from the panel's
second UV set (UV1), a glyph pattern and circuits tiled over its first (UV0), two scrolling energy layers warped by a
distortion picture, a pulse along the panel, and a reveal; the circuits and energy sit behind the surface by parallax.
Its pattern, circuits and energy are tiled as large as the object is scaled: the game scales UV0 about its middle by
two of the object's three scales, those the face spans (face_scale). That is per face and per placed object, so each
panel that carries it has its own mesh, with the two scales in a UV layer of their own (SCALE_UV).

forge.py decides which panels have one (forge.HardLight: the shader's fields and pictures); court.py makes their meshes
and writes the extension (add_hard_lights)."""
EXTENSION = "PLAYGRIFBALL_hard_light"
# A pane of glass's own: {"texCoord", "textures": {"opacity"}}, its opacity as grey in the sRGB curve. A name of its
# own, since a viewer that knows only the hard lights would take one with neither their fields nor pictures for broken
GLASS_EXTENSION = "PLAYGRIFBALL_glass"
# The layers a panel's mesh keeps, in this order: its own two and the scales
UVS = ("UV0", "UV1")
SCALE_UV = "hardlight_scale"
_REPEAT = 10497
# The largest side of each of its pictures in the file: the glyph pattern is 2048 x 1024 in the game
SIZES = {"pattern": 1024, "circuits": 512, "energy": 512, "uvd": 256, "edgeNoise": 512, "border": 512,
         # the light beam's
         "diffuse1": 512, "diffuse2": 512, "mask": 512, "alpha": 512,
         # a pane of glass's, 2048 in the game: its blocks are four texels there, two here
         "opacity": 1024}


def face_scale(normal, scale):
    """The two of an object's scales (x, y, z) a face with this normal (in the object's own space) spans, as the
    shader picks them: the face's normal divided by the scales, then the axes other than the one it points along most:
    (y, z) for x, (x, z) for y, (x, y) for z (a tie goes to the later axis, as the shader's strict comparisons do)."""
    a = [abs(n / s) if s else 0.0 for n, s in zip(normal, scale)]
    if a[0] > a[1] and a[0] > a[2]:
        return scale[1], scale[2]
    return scale[0], scale[2] if a[1] > a[0] and a[1] > a[2] else scale[1]


def scale_uv(scales):
    """The two scales as the UV layer holds them, so that the file has them as they are: Blender's glTF exporter writes
    a layer's v as 1 - v (io_scene_gltf2's uv conversion), so v is stored that way round."""
    return scales[0], 1.0 - scales[1]


def add_hard_lights(data, lights, uv_sets, image_bytes, embedder, glb_chunks, glb):
    """The GLB `data` with each material named for a hard light (forge.hard_light_of) carrying EXTENSION: the light's
    fields ({name: [floats]}), its pictures as textures (image_bytes(path, slot) -> PNG bytes or None) and the texture
    coordinate sets it is read through, by its shader (uv_sets: {shader: [UV0's, UV1's, the scales']}). Unchanged when
    no material draws one; a material whose sets are missing, or a picture cannot be read, is drawn flat."""
    import forge
    if not uv_sets:
        return data
    doc, binary = glb_chunks(data)
    embed = embedder(doc, bytearray(binary), lambda key: image_bytes(*key))
    used = set()
    for material in doc.get("materials", []):
        k = forge.hard_light_of(material.get("name"))
        if k is None or k >= len(lights):
            continue
        light = lights[k]
        sets = uv_sets.get(light.shader)
        if not sets or None in sets:
            continue
        textures = {slot: embed.texture((path, slot), _REPEAT) for slot, path in light.textures}
        if None in textures.values():
            print(f"ISR_HARD_LIGHT_PICTURE_MISSING {material.get('name')}", flush=True)
            continue
        if light.shader == forge.GLASS_LAYER:
            name, own = GLASS_EXTENSION, {"texCoord": sets[0], "textures": textures}
        else:
            name, own = EXTENSION, {
                "shader": light.shader, "texCoord": sets[0], "texCoord1": sets[1], "scaleTexCoord": sets[2],
                "values": {field: list(values) for field, values in light.values},
                "textures": textures,
            }
        material.setdefault("extensions", {})[name] = own
        used.add(name)
    if not used:
        return data
    out = embed.binary + b"\0" * (-len(embed.binary) % 4)
    doc["buffers"] = doc.get("buffers") or [{}]
    doc["buffers"][0]["byteLength"] = len(out)
    named = doc.setdefault("extensionsUsed", [])
    named.extend(sorted(used - set(named)))
    return glb(doc, bytes(out))
