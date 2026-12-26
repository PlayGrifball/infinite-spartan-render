"""The see-through walls of a court in a Blender file, drawn as the game draws them: the light bridge's hard light, the beam
over it and the pane of glass inside it, as nodes of Blender's own (nodemath.py).

EXACT: the forward passes of the game's shaders 1814234000 (hard light) and 1924643363 (light beam), read from their
bytecode, with each material's own fields and pictures (hardlight.py; Grif's hardLight.ts is the same port for a browser); the
pane's opacity picture (1266253794). The game's time is the file's: its patterns move as the file is played.
Its colours are before the camera's exposure, as the rest of the scene's are: the file's view has it (gamesky.shown). It is in the
beam's opacity too: EXPOSURE.
Not in it: the beam's fade near solid things, and that a pane mirrors nothing (Blender lights all alike)."""
import math

import hardlight
from nodemath import THREE, Nodes, Pair, Wire

EXPOSURE = 0.5
# The pictures the game reads through the sRGB curve; the others hold numbers
SRGB = frozenset(("pattern", "circuits", "energy", "edgeNoise", "border", "diffuse1", "mask", "alpha", "opacity"))
# The game's stand-in for a picture a material has none of: one grey, but for its last texel (hardLight.ts STAND_IN_SIDE)
STAND_IN_SIDE = 16
PULSE_POWER = 5.0
# How far outside the hard light's faces a wall's other layers have theirs, in meters
BEAM_OUT, PANE_OUT = 0.01, 0.02
# FITTED: the light a pane of glass has of its own, as strong all over it: with it and the 34% it lets through, what is seen through one is what the
# game shows (the website's panes, each layer drawn alone, against the same place without it)
VEIL = (0.0224, 0.049, 0.09)
# FITTED, on the same: how much of the hard light's own light there is
HARD_LIGHT = 0.58
# How Eevee draws a see-through material: DITHERED ones first, with their depth, then the BLENDED ones over them
DITHERED, BLENDED = "DITHERED", "BLENDED"


def placed(uv, transform):
    return uv * transform[:2] + transform[2:]


def hard_light(m, f, sample, uv0, uv1, sc, par, t):
    """The hard light shader: its colour and its opacity. `f` are its fields, `sample(slot, uv)` reads a picture, `sc` the two
    of the object's scales the face spans, `par` (V.T / V.N, V.B / V.N) and `t` the time in seconds."""
    one = lambda name: f[name][0]
    pattern = sample("pattern", placed(sc * (uv0 * f["Pattern_Tile"] - 0.5) + 0.5, f["Pattern_transform"]))
    warp = sample("uvd", placed(uv0 * f["UVD_Tile"] + scrolled(f["UVD_Scroll"], t), f["UVD_transform"]))
    uvd = Pair(m.part(warp, 0) * 2.0 - 1.0, m.part(warp, 1) * 2.0 - 1.0)
    reveal = min(max(one("Reveal_TValue"), 0.0), 1.0)
    pulse_t, pulse_tile = t * one("Pulse_Time_Mult"), one("Pulse_Tile_Mult") * math.pi
    # The long edges' offset, moved by the edge noise
    noise = m.part(sample("edgeNoise", placed(uv1 * f["EdgeNoise_Tile"] + scrolled(f["EdgeNoise_Scroll"], t), f["EdgeNoise_transform"])), 0)
    noise = m.clamp(m.power(noise, one("EdgeNoise_Pow")) * one("EdgeNoise_Mult"))
    long_offset = m.mix(one("LongEdge_Offset"), one("LongEdge_Offset_02"), noise)
    border = m.clamp(m.power(m.part(sample("border", placed(uv1, f["Border_transform"])), 0), one("Border_Tex_Pow")) * one("Border_Tex_Mult"))
    u1, v1 = 1.0 - uv1.x, 1.0 - uv1.y
    centred = sc * (uv0 - 0.5)
    energy_uv = uvd * one("Energy_UVD_Mult") + 0.5 + centred - par * one("Energy_Parallax")
    pulse_uvd = uvd.x * one("Pulse_UVD_Mult")
    # The pill-shaped frame: each pair of edges a falloff, squared
    le, se = u1 * one("LongEdge_Steepness"), v1 * one("ShortEdge_Steepness")
    long_fall = 1.0 - m.clamp((1.0 - le + long_offset) * (le + (1.0 - one("LongEdge_Steepness")) + long_offset))
    short_fall = 1.0 - m.clamp(((one("ShortEdge_Offset") + 1.0) - se) * (se + (1.0 - one("ShortEdge_Steepness") + one("ShortEdge_Offset"))))
    reveal_edge = min(max(20.0 - reveal * 20.0, 0.0), 1.0)
    frame = m.clamp(long_fall * long_fall + short_fall * short_fall)
    # The circuits, behind the surface
    circuits_uv = centred + 0.5 - par * one("Circuit_Parallax")
    transform = f["Circuits_transform"]
    circuits = sample("circuits", circuits_uv * [a * b for a, b in zip(f["Circuits_Tile"], transform)] + transform[2:]) * one("Circuits_Tex_Mult")
    # The pattern at its multiplier, brought up to all of it where the border picture is
    dim = pattern * one("Pattern_Tex_Mult")
    shapes = m.most((pattern - dim) * m.clamp(border * one("Edge_Lerp_Mult")) + dim, circuits)
    energy = (sample("energy", placed(energy_uv * f["Energy_1_Tile"] + scrolled(f["Energy_1_Scroll"], t), f["Energy_transform"]))
              + sample("energy", placed(energy_uv * f["Energy_2_Tile"] + scrolled(f["Energy_2_Scroll"], t), f["Energy_transform"]))) * one("Energy_Mult")
    lit = energy + shapes
    # The reveal: a wipe along the panel; a bridge that is on shows all of it
    soft = min(max(reveal * 20.0, 0.0), 1.0) * reveal_edge * one("Reveal_Softness")
    lead = (1.0 - m.clamp(m.part(shapes, 0))) * (reveal_edge * one("Reveal_Pattern_Lead"))
    along = (uvd.x * one("Reveal_UVD_Mult") + uv1.y) * 2.0 - 1.0
    wipe = m.clamp(1.0 - m.clamp(m.most(along, along * -1.0)) + lead) - reveal
    shown = 1.0 - (m.clamp(wipe / soft) if soft > 0 else m.over(wipe, 0.0))
    reveal_glow = m.clamp(m.power(1.0 - shown, one("Reveal_Edge_Pow")) * one("Reveal_Edge_Mult"))
    # The pulse: two waves along the panel
    waves = [m.power(m.clamp(m.sine((v + pulse_t + pulse_uvd) * pulse_tile)), one("Pulse_Pow")) for v in (v1, uv1.y)]
    pulse = (lit * (waves[0] + waves[1]) + reveal_glow) * one("Pulse_Mult")
    # The colour: the emissive one, toward the pulse's where the pulse and the frame are
    colour = m.mix(tuple(f["Color_Emissive"]), tuple(f["Color_Pulse"]), m.power(m.clamp(pulse + frame), PULSE_POWER))
    density = (reveal_glow + m.part(lit, 0) + m.part(pulse, 0) + one("Density_Add") + frame * one("Density_Mult")) * shown
    return colour * (density * one("Emissive_Mult") + 1.0), m.clamp(density) * one("Global_Opacity")


def light_beam(m, f, sample, uv, facing, t):
    """The light beam shader: its colour, and how much of it is added to what is behind it. `facing` is saturate(V.N)."""
    one = lambda name: f[name][0]
    t = t * one("time_multiplier")
    base = uv * (1.0 / one("map_scale_u"), 1.0 / one("map_scale_v")) + (one("map_random_seed") if one("map_random_offset") else 0.0) \
        - scrolled((one("map_slide_u"), one("map_slide_v")), t)
    warp = sample("uvd", placed(uv - scrolled((one("uv_distortion_map_slide_u"), one("uv_distortion_map_slide_v")), t), f["uv_distortion_map_transform"]))
    warp = Pair(m.part(warp, 0) * 2.0 - 1.5, m.part(warp, 1) * 2.0 - 1.5)
    read = lambda slot, at, transform, strength: sample(slot, placed(at, f[transform]) + warp * one(strength))
    first = read("diffuse1", base, "diffuse_texture1_transform", "basemap_uv_distortion_strength")
    second = read("diffuse2", base, "diffuse_texture2_transform", "basemap_uv_distortion_strength")
    share = m.clamp(m.part(read("mask", uv, "mask_texture_transform", "mask_texture_uv_distortion_strength"), 0) + one("mask_texture_bias"))
    tint = lambda k: tuple(c * one(f"diffuse_texture{k}_intensity") for c in f[f"diffuse_texture{k}_tint"])
    colour = m.mix(first * tint(1), second * tint(2), share)
    alpha = read("alpha", uv, "alpha_map_transform", "alpha_map_uv_distortion_strength")
    shown = m.part(alpha, 0) if one("use_alpha_map_red") else sample.alpha("alpha")
    if one("keep_diffuse_textures_alphas"):
        shown = shown * m.mix(sample.alpha("diffuse1") * one("diffuse_texture1_intensity"), sample.alpha("diffuse2") * one("diffuse_texture2_intensity"), share)
    inverse = one("fresnel_inv")
    fresnel = m.least(m.power(m.most(facing * (1.0 - 2.0 * inverse) + inverse, 0.0), one("fresnel_power")), 1.0)
    return colour, m.clamp(shown * fresnel * (one("fresnel_intensity") * one("alpha_multiplier")))


def scrolled(speed, t):
    return Pair(t * speed[0], t * speed[1])


class Pictures:
    """Reads a material's pictures at coordinates of the game's, whose v runs down a picture where Blender's runs up it."""

    def __init__(self, m, images):
        self.m, self.images, self.last = m, images, {}

    def __call__(self, slot, uv):
        image = self.images[slot]
        if tuple(image.size) == (STAND_IN_SIDE, STAND_IN_SIDE):
            uv = Pair(0.25, 0.25)
        made = self.m.node("ShaderNodeTexImage", image=image)
        self.m.put(self.m.join(uv.x, 1.0 - uv.y, 0.0), made.inputs["Vector"])
        self.last[slot] = made
        return Wire(self.m, made.outputs["Color"], THREE)

    def alpha(self, slot):
        """The fourth channel of a picture where it was last read."""
        return Wire(self.m, self.last[slot].outputs["Alpha"])


def coordinates(m, name):
    """A UV layer as the game has it: its v runs down."""
    made = m.node("ShaderNodeUVMap", uv_map=name)
    wire = Wire(m, made.outputs[0], THREE)
    return Pair(m.part(wire, 0), 1.0 - m.part(wire, 1))


def parallax(m, layer, geometry):
    """(V.T / V.N, V.B / V.N): the way to the viewer against the surface's own frame along a UV layer. A normal map's node
    gives the frame's axes: the picture (1, 0.5, 0.5) is the tangent, (0.5, 0, 0.5) the way the game's v runs."""
    def axis(colour):
        made = m.node("ShaderNodeNormalMap", uv_map=layer)
        m.put((*colour, 1.0), made.inputs["Color"])
        return Wire(m, made.outputs[0], THREE)
    view, normal = Wire(m, geometry.outputs["Incoming"], THREE), Wire(m, geometry.outputs["Normal"], THREE)
    straight = m.most(m.dot(view, normal), 1e-3)
    return Pair(m.dot(view, axis((1.0, 0.5, 0.5))) / straight, m.dot(view, axis((0.5, 0.0, 0.5))) / straight)


def seconds(m, name="time"):
    """The file's own time: its frame over its frames a second (a plain expression, which Blender runs in any file)."""
    made = m.node("ShaderNodeValue", name=name, label="seconds")
    made.outputs[0].driver_add("default_value").driver.expression = "frame / 24"
    return Wire(m, made.outputs[0])


def load(images, light):
    """A layer's pictures, no larger than a court's file has them. {slot: image}"""
    made = {}
    for slot, path in light.textures:
        image = images.load(path)
        image.colorspace_settings.name = "sRGB" if slot in SRGB else "Non-Color"
        side = max(image.size)
        if side > hardlight.SIZES[slot]:
            image.scale(*(max(1, round(n * hardlight.SIZES[slot] / side)) for n in image.size))
        made[slot] = image
    return made


def draw(material, light, images, glass):
    """The nodes of a wall's layer (a forge.HardLight) in place of a material's own. `glass` is the shader name of a pane, which
    keeps its colour and takes its opacity from its picture."""
    tree = material.node_tree
    m = Nodes(tree)
    # The hard light is behind the pane from wherever a wall is seen (in_order)
    material.surface_render_method = DITHERED if light.shader == "hardLight" else BLENDED
    material.use_backface_culling = True
    geometry = m.node("ShaderNodeNewGeometry")
    front = 1.0 - Wire(m, geometry.outputs["Backfacing"])
    pictures = Pictures(m, images)
    if light.shader == glass:
        shader = next(node for node in tree.nodes if node.type == "BSDF_PRINCIPLED")
        m.put(m.part(pictures("opacity", coordinates(m, hardlight.UVS[0])), 0) * front, shader.inputs["Alpha"])
        shader.inputs["Specular IOR Level"].default_value = 0.0
        shader.inputs["Emission Color"].default_value, shader.inputs["Emission Strength"].default_value = (*VEIL, 1.0), 1.0
        return
    fields = {name: list(values) for name, values in light.values}
    for node in [node for node in tree.nodes if node.type in ("BSDF_PRINCIPLED",)]:
        tree.nodes.remove(node)
    output = next(node for node in tree.nodes if node.type == "OUTPUT_MATERIAL")
    glow, behind = m.node("ShaderNodeEmission"), m.node("ShaderNodeBsdfTransparent")
    uv0 = coordinates(m, hardlight.UVS[0])
    if light.shader == "lightBeam":
        view, normal = Wire(m, geometry.outputs["Incoming"], THREE), Wire(m, geometry.outputs["Normal"], THREE)
        colour, share = light_beam(m, fields, pictures, uv0, m.clamp(m.dot(view, normal)), seconds(m))
        # Added to what is behind it. The camera's exposure is in its opacity as well as in its colour, which the view gives it
        m.put(colour * (share * front * EXPOSURE), glow.inputs["Color"])
        joined = m.node("ShaderNodeAddShader")
        tree.links.new(behind.outputs[0], joined.inputs[0])
        tree.links.new(glow.outputs[0], joined.inputs[1])
    else:
        colour, opacity = hard_light(m, fields, pictures, uv0, coordinates(m, hardlight.UVS[1]), coordinates(m, hardlight.SCALE_UV),
                                     parallax(m, hardlight.UVS[0], geometry), seconds(m))
        m.put(colour * HARD_LIGHT, glow.inputs["Color"])
        joined = m.node("ShaderNodeMixShader")
        m.put(opacity * front, joined.inputs[0])
        tree.links.new(behind.outputs[0], joined.inputs[1])
        tree.links.new(glow.outputs[0], joined.inputs[2])
    tree.links.new(joined.outputs[0], output.inputs["Surface"])


def draw_all(bpy, lights, number_of, glass):
    """Every wall's layer among the file's materials (`number_of` a material's name: which of `lights` it is, or None). One whose
    pictures cannot be read keeps its flat colour. How many were drawn."""
    drawn = 0
    for material in bpy.data.materials:
        k = number_of(material.name)
        if k is None or k >= len(lights) or not material.users:
            continue
        try:
            images = load(bpy.data.images, lights[k])
        except RuntimeError as e:
            print(f"ISR_WALL_FLAT {material.name}: {e}", flush=True)
            continue
        draw(material, lights[k], images, glass)
        drawn += 1
    return drawn


def layers(lights, number_of):
    """What names the wall's layer a material draws (forge.HardLight.shader), or None: a function of the material."""
    def layer(material):
        k = number_of(material.name)
        return lights[k].shader if k is not None and k < len(lights) else None
    return layer


def thin_axis(corners):
    """The axis a wall is thinnest along (0 to 2), of its corners as (x, y, z)."""
    return min(range(3), key=lambda i: max(c[i] for c in corners) - min(c[i] for c in corners))


def enclosing(values, least, most, by):
    """The places of a thin box's corners across it, its two faces `by` outside of `least` and `most`."""
    middle = (min(values) + max(values)) / 2
    return [most + by if value > middle else least - by for value in values]


def in_order(objects, shader_of, glass):
    """Has the hard light behind the beam and the pane from wherever a wall is seen, as the game draws it whichever is nearer
    (its material's sort offset: hardLight.ts HARD_LIGHT_SORT_OFFSET). In the map the pane stands inside the panel, a little
    to one side: here the faces of a wall's other layers are put just outside those of its own panel, the nearest, for Cycles,
    and for Eevee, which draws the hard light first. `shader_of(material)` names a wall's layer."""
    out, walls = {glass: PANE_OUT, "lightBeam": BEAM_OUT}, []
    for obj in objects:
        shaders = {shader_of(slot.material) for slot in obj.material_slots if slot.material}
        if shaders & {*out, "hardLight"}:
            corners = [obj.matrix_world @ vertex.co for vertex in obj.data.vertices]
            middle = [sum(corner[i] for corner in corners) / len(corners) for i in range(3)]
            walls.append((obj, shaders, corners, middle))
    panels = [(corners, middle) for _, shaders, corners, middle in walls if "hardLight" in shaders]
    for obj, shaders, corners, middle in walls:
        if "hardLight" in shaders or not panels:
            continue
        panel, _ = min(panels, key=lambda other: math.dist(other[1], middle))
        axis = thin_axis([vertex.co for vertex in obj.data.vertices])
        # The way across the wall, and how much of the world one step of the mesh's own along it is
        across = [obj.matrix_world.to_3x3()[i][axis] for i in range(3)]
        length = math.hypot(*across)
        place = lambda corner: sum(a * c for a, c in zip(across, corner)) / length
        faces = [place(corner) for corner in panel]
        here = [place(corner) for corner in corners]
        obj.data = obj.data.copy()
        by = max(out[shader] for shader in shaders if shader in out)
        for vertex, was, now in zip(obj.data.vertices, here, enclosing(here, min(faces), max(faces), by)):
            vertex.co[axis] += (now - was) / length
