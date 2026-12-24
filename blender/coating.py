"""Halo Infinite's layered armour coating, as Ekur builds it (its "Halo Infinite Shader" node group, HIMS), read for a
viewer to draw per pixel as the game does: the PLAYGRIFBALL_infinite_coating material extension.

A part's material is up to 7 zones and grime. Each zone is a swatch: a pattern picture (red: the place on the zone's
colour ramp, blue: its roughness's) and a detail normal map, tiled over the part's own UVs (UV0) by the part's texel
density. The part's masks (Mask 0, Mask 1: zones 2..7) and its ASG picture (ambient occlusion, scratches, grime) say
where each zone is. Baked into one picture per part instead, the tiled patterns blur: a 512 px bake of a chest plate
keeps a few pixels of a pattern the game draws sharp at any distance.

The renderer bakes as it did (the fallback for a viewer without the extension, and a phone's small copy); this adds,
per baked material, the extension with the part's pictures and its zones. Which coating a face wears is kept through
the bake and the light model's joins as a face attribute (ATTRIBUTE: an index into the table of coatings), and a model's
materials are split by it before export (split), each named after its coating (material_name)."""
import re

EXTENSION = "PLAYGRIFBALL_infinite_coating"
ATTRIBUTE = "isr_coating"
SHADER_PREFIX = "Halo Infinite Shader"
# Zones 1..7, then grime
ZONES = 8
# The layer the game's textures and the swatches read: exported beside the bake unwrap
UV = "UV0"
# A Forge object's own pictures (its masks, ASG and normal map) are read through its UV1, its swatches through UV0:
# Ekur's Forge import makes UV1 the layer a material reads (operators/forge_map_operator.py: active_render), and its
# swatches name UV0 (nodes/better_uv_scaling.py). UV1 unwraps the whole object once; UV0 repeats about once a meter.
FORGE_UV = "UV1"
# What a scaled Forge object's grime is read through (retile.grimed): its UV1, stretched as the object stretches each face
GRIME_UV = "UV1 grime"
_SUFFIX = "|coating:"
_REPEAT = 10497
# The largest side of the pictures a model carries, by model and kind: a part's masks and ASG are soft (the sharp
# detail is the swatches', tiled), its normal map holds the panel lines
SIZES = {
    "model": {"mask": 512, "normal": 1024, "swatch": 512, "swatchNormal": 512},
    # The light model is a desktop's (a phone takes its copy, which has no coating): the same pictures as the model
    "lite": {"mask": 512, "normal": 1024, "swatch": 512, "swatchNormal": 512},
    "arms": {"mask": 512, "normal": 1024, "swatch": 512, "swatchNormal": 512},
    # A court's: a Forge object's masks unwrap all of it (a floor 94 m long) into one picture, which holds its trims
    # "once": the grime's normal map of a surface that fills a view from far off (forge.fills_view), which is read once
    # over all of it: a tower's engraved panels, a texel of 512 for each 27 cm of it, came out faint
    "court": {"mask": 1024, "normal": 1024, "swatch": 512, "swatchNormal": 512, "once": 1024},
}
# Normal maps are kept as JPEG (as the bakes are): they bear its loss. A mask's and a pattern's channels are each their own
# data, which JPEG's colour subsampling would blur into one another: those stay PNG.
JPEG_KINDS = {"normal", "swatchNormal"}
# A court's swatch normal maps are data of that kind too, their two channels all there is of a panel's engraved lines and
# a floor's seams: as JPEG (Blender's is always 4:2:0) a third to two thirds of the red channel's signal was lost
COURT_JPEG_KINDS = {"normal"}

# Blender reads a colour plugged into a number as its luminance (scene linear, Rec. 709)
_LUMINANCE = (0.2126, 0.7152, 0.0722)


def material_name(base, index):
    """The name of `base`'s copy that wears coating `index`."""
    return f"{base}{_SUFFIX}{index}"


def coating_of(name):
    """The coating a material wears, by its name (material_name); None for one that wears none."""
    found = re.search(re.escape(_SUFFIX) + r"(\d+)$", name or "")
    return int(found.group(1)) if found else None


def shader_of(material):
    """The HIMS node of an Ekur material, or None (no nodes, another shader)."""
    tree = getattr(material, "node_tree", None)
    if tree is None:
        return None
    return next((n for n in tree.nodes if n.bl_idname == "ShaderNodeGroup" and n.node_tree is not None
                 and n.node_tree.name.startswith(SHADER_PREFIX)), None)


def _source(socket):
    """What feeds a linked input, reroutes followed: (node, output socket), or (None, None)."""
    link = socket.links[0]
    while link.from_node.bl_idname == "NodeReroute":
        if not link.from_node.inputs[0].links:
            return None, None
        link = link.from_node.inputs[0].links[0]
    return link.from_node, link.from_socket


def _image(socket):
    """The name of the picture a linked input reads (through an Invert, as Ekur plugs a transparent part's ASG), or None."""
    if socket is None or not socket.is_linked:
        return None
    node, _ = _source(socket)
    if node is not None and node.bl_idname == "ShaderNodeInvert":
        return _image(node.inputs[1])
    return node.image.name if node is not None and node.bl_idname == "ShaderNodeTexImage" and node.image else None


def _value(socket):
    v = socket.default_value
    try:
        return [float(x) for x in v][:3]
    except TypeError:
        return float(v)


def amount(socket):
    """A number input as Blender reads it: its own value, or what is plugged in: a number, or a colour's luminance."""
    if not socket.is_linked:
        return float(socket.default_value)
    node, out = _source(socket)
    if node is None or node.bl_idname != "ShaderNodeGroup":
        return 0.0
    # A swatch's colour and number outputs pass its input of the same name through (Ekur's Layer)
    value = node.inputs.get(out.name)
    if value is None:
        return 0.0
    v = _value(value)
    return sum(c * w for c, w in zip(v, _LUMINANCE)) if isinstance(v, list) else v


def _swatch(shader, prefix):
    """The swatch node a zone's pattern comes from, or None (a zone Ekur left empty)."""
    socket = shader.inputs.get(f"{prefix} Gradient Out")
    if socket is None or not socket.is_linked:
        return None
    node, _ = _source(socket)
    return node if node is not None and node.bl_idname == "ShaderNodeGroup" else None


def _pictures(swatch):
    found = {}
    for n in swatch.node_tree.nodes:
        if n.bl_idname == "ShaderNodeTexImage" and n.image:
            found[n.label or n.name] = n.image.name
    return found


def _zone(shader, k):
    prefix = f"Zone {k + 1}" if k < ZONES - 1 else "Grime"
    swatch = _swatch(shader, prefix)
    if swatch is None:
        return None
    s = {i.name: _value(i) for i in swatch.inputs if not i.is_linked}
    pictures = _pictures(swatch)
    # Zone 1's toggle is the panel's nameless first input; grime has none
    toggle = shader.inputs.get(f"{prefix} Toggle")
    on = True if k == 0 or k == ZONES - 1 or toggle is None else bool(toggle.default_value)
    emissive = shader.inputs.get(f"{prefix} Emissive Amount")
    return {
        "on": on,
        "gradient": pictures.get("Gradient Map"),
        "normal": pictures.get("Normal Map"),
        "gradientScale": [s["Gradient-Scale_X"], s["Gradient-Scale_Y"]],
        "normalScale": [s["Normal-Scale_X"], s["Normal-Scale_Y"]],
        "top": s["TopColor"], "mid": s["MidColor"], "bot": s["BotColor"],
        "roughness": s["Roughness"], "roughnessBlack": s["Roughness Black"], "roughnessWhite": s["Roughness White"],
        "metallic": s["Metallic"],
        "scratchColor": s["Scratch Color"], "scratchMetallic": s["Scratch Metallic"], "scratchRoughness": s["Scratch Roughness"],
        "emissive": amount(emissive) if emissive is not None else 0.0,
        # the part's texel density and the material's offset (the same on every zone of a part)
        "density": [s["Base-Scale_X"], s["Base-Scale_Y"]],
        "offset": [s["Material Transform X"], s["Material Transform Y"]],
    }


def read(material):
    """An Ekur material's coating: its pictures (by name: the part's ASG, masks and normal map, each zone's two), each
    zone's numbers and the part's; None for a material that is not Ekur's layered shader or has no zone 1."""
    shader = shader_of(material)
    if shader is None:
        return None
    zones = [_zone(shader, k) for k in range(ZONES)]
    if zones[0] is None:
        return None
    first = zones[0]
    inputs = shader.inputs
    return {
        "asg": _image(inputs.get("ASG Texture")),
        "mask0": _image(inputs.get("Mask 0")),
        "mask1": _image(inputs.get("Mask 1")),
        "normal": _image(inputs.get("Normal")),
        "density": first["density"],
        "offset": first["offset"],
        "grime": amount(inputs["Grime Amount"]),
        "scratch": amount(inputs["Zone 1 Scratch Amount"]),
        "ao": amount(inputs["AO Amount"]),
        "detailNormals": bool(inputs["Detail Normal Toggle"].default_value),
        "zones": [None if z is None else {key: value for key, value in z.items() if key not in ("density", "offset")} for z in zones],
    }


def brighter(coating, glow):
    """A coating whose zones glow `glow` times what was read: a court's graph holds their emissive amounts over its
    material's strength."""
    for zone in coating["zones"]:
        if zone is not None:
            zone["emissive"] *= glow
    return coating


class Table:
    """The coatings of a model, each once (by the Ekur material it was read from), indexed."""

    def __init__(self):
        self.coatings, self._index = [], {}
        self.once = set()

    def index(self, material, glow=1.0):
        """The index of `material`'s coating, read once; -1 for a material without one. `glow` is what its zones'
        emissive amounts are multiplied by: a court's graph holds them over its material's strength (forge's
        picture_glow), and the coating carries the game's own."""
        key = material.name
        if key not in self._index:
            try:
                coating = read(material)
            except (KeyError, AttributeError, TypeError, IndexError) as e:
                # A material Ekur built otherwise (a value plugged in, a socket missing): drawn baked, never a failed render
                print(f"ISR_COATING_UNREADABLE {key}: {type(e).__name__}: {e}", flush=True)
                coating = None
            if coating is None:
                self._index[key] = -1
            else:
                self._index[key] = len(self.coatings)
                self.coatings.append(brighter(coating, glow))
        return self._index[key]


def mark(mesh, slots, table):
    """Each face of `mesh` gets the index of the coating its material slot wears (ATTRIBUTE): kept through bakes and joins."""
    of_slot = [table.index(s.material) if s.material else -1 for s in slots]
    faces = [0] * len(mesh.polygons)
    mesh.polygons.foreach_get("material_index", faces)
    attribute = mesh.attributes.get(ATTRIBUTE) or mesh.attributes.new(ATTRIBUTE, "INT", "FACE")
    attribute.data.foreach_set("value", [of_slot[i] if 0 <= i < len(of_slot) else -1 for i in faces])


def split(bpy, mesh, material):
    """`mesh` wears `material` alone (a bake's or an atlas's): made one copy of it per coating its faces wear
    (material_name), each face on its own; faces without one keep `material`. Without the attribute, nothing changes."""
    attribute = mesh.attributes.get(ATTRIBUTE)
    if attribute is None:
        return
    values = [0] * len(mesh.polygons)
    attribute.data.foreach_get("value", values)
    coatings = sorted({v for v in values if v >= 0})
    if not coatings:
        return
    mesh.materials.clear()
    mesh.materials.append(material)
    slot = {-1: 0}
    for k in coatings:
        copy = bpy.data.materials.get(material_name(material.name, k)) or material.copy()
        copy.name = material_name(material.name, k)
        slot[k] = len(mesh.materials)
        mesh.materials.append(copy)
    mesh.polygons.foreach_set("material_index", [slot.get(v, 0) for v in values])


def pictures_of(coating):
    """The part's pictures and the zones', by kind: ({"asg"|"mask0"|"mask1"|"normal": name}, [zone pictures])."""
    part = {key: coating[key] for key in ("asg", "mask0", "mask1", "normal") if coating.get(key)}
    zones = [name for z in coating["zones"] if z for name in (z["gradient"], z["normal"]) if name]
    return part, zones


def texcoord(meshes):
    """The texture coordinate set UV is exported as. Blender's glTF exporter writes every UV layer of a mesh, layer i as
    TEXCOORD_i (io_scene_gltf2 blender/exp/primitive_extract.py: tex_coord_max = len(uv_layers)), so it is UV's place
    among the layers of the meshes that wear a coating (an energy sword's blade keeps all its game layers, and wears
    none). None when none has UV; ValueError when they have it in different places, which one index could not say."""
    return place([m for m in meshes if any(coating_of(getattr(x, "name", None)) is not None for x in m.materials)], UV)


def place(meshes, name):
    """The texture coordinate set the UV layer `name` of every one of `meshes` is exported as (texcoord): None when
    none has it; ValueError when they have it in different places."""
    places = {m.uv_layers.find(name) for m in meshes} - {-1}
    if len(places) > 1:
        raise ValueError(f"{name} is at different places among the meshes' UV layers: {sorted(places)}")
    return places.pop() if places else None


def _part_textures(embed, coating):
    """The part's pictures as the GLB's textures, by key; those that cannot be read left out."""
    found = {key: embed.texture((coating[key], "normal" if key == "normal" else "mask"), _REPEAT) for key in ("asg", "mask0", "mask1", "normal") if coating.get(key)}
    return {key: index for key, index in found.items() if index is not None}


def _zone_textures(embed, z, kind="swatchNormal"):
    """A zone with its swatch pictures as the GLB's textures (None for one that cannot be read); `kind`: its normal map's."""
    zone = {key: value for key, value in z.items() if key not in ("gradient", "normal")}
    zone["gradient"] = embed.texture((z["gradient"], "swatch"), _REPEAT) if z["gradient"] else None
    zone["normal"] = embed.texture((z["normal"], kind), _REPEAT) if z["normal"] else None
    return zone


def _extension(embed, coating, once, sets):
    """A coating as a material's EXTENSION: its numbers, its pictures as the GLB's textures (`once`: its grime's normal map
    is one of the kind "once") and the texture coordinate sets they are read through (`sets`; one that is None is not
    said)."""
    grime = ZONES - 1
    zones = [None if z is None else _zone_textures(embed, z, "once" if once and at == grime else "swatchNormal")
             for at, z in enumerate(coating["zones"])]
    return {
        **{name: place for name, place in sets.items() if place is not None},
        "textures": _part_textures(embed, coating),
        "density": coating["density"], "offset": coating["offset"],
        "grime": coating["grime"], "scratch": coating["scratch"], "ao": coating["ao"], "detailNormals": coating["detailNormals"],
        "zones": zones,
    }


def add_coatings(data, coatings, uv_set, image_bytes, embedder, glb_chunks, glb, swatch_set=None, grime_set=None, once=()):
    """The GLB `data` with each material named for a coating (material_name) carrying EXTENSION: the coating's numbers,
    its pictures as textures (image_bytes(name, kind) -> PNG or JPEG bytes or None; kind: "mask", "normal", "swatch" or
    "swatchNormal", or "once") and `uv_set`, the TEXCOORD set they are read through (texcoord); and `swatch_set`, the one its
    swatches are, where that is another (a Forge object's: FORGE_UV, UV), as swatchTexCoord; and `grime_set`, the one the
    grime of the scaled ones among them is (GRIME_UV), as grimeTexCoord, for a coating that shows grime. `once`: the
    coatings whose grime's normal map is a picture of the kind "once" (Table.once). Unchanged when no material wears
    one, or there is no such set."""
    if uv_set is None:
        return data
    doc, binary = glb_chunks(data)
    embed = embedder(doc, bytearray(binary), lambda key: image_bytes(*key))
    used = False
    for material in doc.get("materials", []):
        k = coating_of(material.get("name"))
        if k is None or k >= len(coatings):
            continue
        coating = coatings[k]
        material.setdefault("extensions", {})[EXTENSION] = _extension(embed, coating, k in once, {
            "texCoord": uv_set,
            "swatchTexCoord": swatch_set if swatch_set != uv_set else None,
            "grimeTexCoord": grime_set if coating["grime"] > 0 else None,
        })
        used = True
    if not used:
        return data
    out = embed.binary + b"\0" * (-len(embed.binary) % 4)
    doc["buffers"] = doc.get("buffers") or [{}]
    doc["buffers"][0]["byteLength"] = len(out)
    if EXTENSION not in doc.setdefault("extensionsUsed", []):
        doc["extensionsUsed"].append(EXTENSION)
    return glb(doc, bytes(out))

