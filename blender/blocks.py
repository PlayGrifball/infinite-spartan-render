"""A Forge block's material in a map's Blender file as the game's own shader works it out (shdv -611533125; its pixel shader shbc
1172209746 and the emissive template's, -610329488, read from their bytecode: Grif's infiniteCoating.ts `forge`), in place of
Ekur's graph, which mixes a block's layers as a Spartan's armour does: there a layer over a glowing one puts its glow out, where
the game adds the layers' glows up, and half of a court's lines were dark.

A block has four layers: the first is its base, and the others lie where its mask picture's red, green and blue are, each as solid as
the green of its pattern. Grime comes last, laid once over the whole block. The numbers and pictures are what coating.read
gives. NOT CARRIED: the slopes of the scratches and the grime, how a stretched block tilts its normals less."""
from nodemath import THREE, Nodes, Pair, Wire

SLOTS, GRIME = 4, 7
# The node that holds the block's own baked occlusion: probelight.py finds it by its name
SHADE = "shade"
# FITTED: what the day over a court makes of a glowing line's colour
IN_THE_DAY = (0.95, 1.02, 1.16)
# A block's own pictures are read through the one, and its swatches repeat over the other
OWN, TILES = "UV1", "UV0"


def ramp(m, place, top, middle, bottom):
    """A layer's colour at a place (0 to 1) along its three."""
    colour = m.mix(tuple(middle), tuple(top), m.clamp(place * 2.0 - 1.0))
    return m.mix(colour, tuple(bottom), m.clamp(1.0 - place * 2.0))


def laid(m, coating, asg, mask, pattern, tilt):
    """A block's layers one over another: its colour, roughness, metal and glow (its strength on that colour), and the tilt of its normal
    along u and v. `asg` and `mask` are its pictures' colours; pattern(k) and tilt(k) a layer's own, k its place in the coating."""
    zones = coating["zones"]
    scratches = m.clamp(m.part(asg, 1) - 1.0 + coating["scratch"])
    colour, rough, metal, glow, slope = (0.0, 0.0, 0.0), 0.0, 0.0, 0.0, Pair(0.0, 0.0)
    for k, zone in enumerate(zones[:SLOTS]):
        if zone is None or not (zone["on"] or k == 0):
            continue
        seen, bent = pattern(k), tilt(k)
        share = m.part(seen, 1) if k == 0 else m.part(seen, 1) * m.part(mask, k - 1)
        own = ramp(m, m.part(seen, 0), zone["top"], zone["mid"], zone["bot"])
        own_rough = m.mix(zone["roughnessBlack"], zone["roughnessWhite"], m.part(seen, 2)) * (zone["roughness"] / 4.0)
        colour = m.math("MULTIPLY", own, share) if k == 0 else m.mix(colour, own, share)
        rough, metal = m.mix(rough, own_rough, share), m.mix(metal, zone["metallic"], share)
        slope = slope + bent * share
        glow = glow + share * zone["emissive"]
        cut = m.clamp(share * scratches)
        colour = m.mix(colour, tuple(zone["scratchColor"][:3]), cut)
        rough, metal = m.mix(rough, zone["scratchRoughness"], cut), m.mix(metal, zone["scratchMetallic"], cut)
    glow = glow * (1.0 - scratches)
    lit = colour
    grime = zones[GRIME]
    if grime is not None and coating["grime"] > 0:
        seen = pattern(GRIME)
        share = m.part(seen, 1) * m.clamp(m.part(asg, 2) - 1.0 + coating["grime"])
        colour = m.mix(colour, ramp(m, m.part(seen, 0), grime["top"], grime["mid"], grime["bot"]), share)
        rough = m.mix(rough, m.mix(grime["roughnessBlack"], grime["roughnessWhite"], m.part(seen, 2)), share)
        metal, glow, slope = m.mix(metal, grime["metallic"], share), glow * (1.0 - share), slope + tilt(GRIME) * share
    return colour, m.clamp(rough), m.clamp(metal), lit, glow, slope


def placed(coating, scale, uv):
    """Where a swatch is read (Ekur's better_uv_scaling): the block's coordinates by its density and the swatch's own scale."""
    across, down = (d * s for d, s in zip(coating["density"], scale))
    left, top = coating["offset"]
    return uv * (across, down) + (left, (top if top in (0.5, 1.0) else 1.0 - top) + 1.0 - down % 1.0)


def _coordinates(m, layer):
    wire = Wire(m, m.node("ShaderNodeUVMap", uv_map=layer).outputs[0], THREE)
    return Pair(m.part(wire, 0), m.part(wire, 1))


def glow_factor(coating, as_shown):
    """What a block's glow is multiplied by, a colour, for a view that shows `as_shown(colour)` as the game shows the colour: that of the layer
    that glows the most."""
    glowing = [zone for zone in coating["zones"][:SLOTS] if zone and zone["emissive"] > 0]
    if not glowing:
        return 1.0, 1.0, 1.0
    zone = max(glowing, key=lambda z: z["emissive"])
    light = [c * zone["emissive"] for c in zone["mid"][:3]]
    return tuple(made / own * day if own > 0 else 1.0 for made, own, day in zip(as_shown(light), light, IN_THE_DAY))


def draw(material, coating, images, grime_layer, as_shown=tuple):
    """Gives a block's material the game's nodes in place of Ekur's: `images` are the file's pictures by name, `grime_layer` the UV layer
    its grime is read through, `as_shown` what glow_factor takes. Its Principled BSDF."""
    tree = material.node_tree
    tree.nodes.clear()
    m = Nodes(tree)
    own, tiles, whole = (_coordinates(m, layer) for layer in (OWN, TILES, grime_layer))

    def picture(name, at, otherwise):
        image = images.get(name) if name else None
        if image is None:
            return otherwise
        made = m.node("ShaderNodeTexImage", image=image)
        m.put(m.join(at.x, at.y, 0.0), made.inputs["Vector"])
        return Wire(m, made.outputs["Color"], THREE)

    def swatch(k, what, otherwise):
        zone = coating["zones"][k]
        return picture(zone[what], placed(coating, zone[f"{what}Scale"], whole if k == GRIME else tiles), otherwise)

    def tilt(k):
        bent = swatch(k, "normal", (0.5, 0.5, 1.0)) if coating["detailNormals"] else (0.5, 0.5, 1.0)
        return Pair(m.part(bent, 0) * 2.0 - 1.0, m.part(bent, 1) * 2.0 - 1.0)

    asg = picture(coating["asg"], own, (1.0, 0.0, 0.0))
    shade = m.node("ShaderNodeClamp")
    shade.name = SHADE
    m.put(m.part(asg, 0), shade.inputs["Value"])
    colour, rough, metal, lit, glow, slope = laid(
        m, coating, asg, picture(coating["mask0"], own, (0.0, 0.0, 0.0)),
        lambda k: swatch(k, "gradient", (0.5, 1.0, 0.5)), tilt)

    def turned(value, layer):
        made = m.node("ShaderNodeNormalMap", uv_map=layer)
        m.put((*value, 1.0) if isinstance(value, tuple) else value, made.inputs["Color"])
        return Wire(m, made.outputs[0], THREE)
    # FITTED: a glowing line shows its glow alone. In the game's pictures of a court it has that colour, in the sun as in the shade
    unlit = 1.0 - m.clamp(glow)
    # The block's own normal map in its own frame, and the swatches' tilts along the frame of the set they repeat over: u, and the
    # game's v, which runs down
    flat = picture(coating["normal"], own, (0.5, 0.5, 1.0))
    if isinstance(flat, Wire):
        x, y = m.part(flat, 0) * 2.0 - 1.0, 1.0 - m.part(flat, 1) * 2.0
        flat = m.join(x, y, m.power(m.clamp(1.0 - x * x - y * y), 0.5)) * 0.5 + 0.5
    base = turned(flat, OWN)
    upright = m.power(m.clamp(1.0 - slope.x * slope.x - slope.y * slope.y), 0.5)
    normal = turned((1.0, 0.5, 0.5), TILES) * slope.x + turned((0.5, 0.0, 0.5), TILES) * slope.y + base * upright
    straight = m.node("ShaderNodeVectorMath", operation="NORMALIZE")
    m.put(normal, straight.inputs[0])
    shader, out = m.node("ShaderNodeBsdfPrincipled"), m.node("ShaderNodeOutputMaterial")
    for value, name in ((colour * unlit, "Base Color"), (rough, "Roughness"), (metal, "Metallic"), (lit * glow_factor(coating, as_shown), "Emission Color"), (glow, "Emission Strength"),
                        (Wire(m, straight.outputs[0], THREE), "Normal")):
        m.put(value, shader.inputs[name])
    tree.links.new(shader.outputs[0], out.inputs["Surface"])
    return shader
