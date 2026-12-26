"""A map as a Blender file (.blend), for people who make things of their own with it (POST /blends): the scene court.py built, with
the materials Ekur makes of the game's own in place of the pictures the GLB has of them, the see-through walls as the game draws
them (walls.py), and the game's sky, sun and colours (gamesky.py). Every picture is packed in the file.

Not in it: a waterfall's steam and splashes, birds and dust."""
import math
from pathlib import Path

import numpy

import gamesky
import sunlight
from nodemath import THREE, Nodes, Wire

SUN, SKY = "sun", "sky"
# A Principled BSDF's inputs: its colour, its glow's, and how strong that is
COLOUR, GLOW, STRENGTH = "Base Color", "Emission Color", "Emission Strength"
# A sun lamp of a map whose own is not known, in watts a square metre, and the angle the real one fills, in radians
SUN_STRENGTH, SUN_ANGLE = 4.0, 0.00918
# What a view of the file draws, in meters: from here to there
NEAREST, FARTHEST = 0.5, 50000.0
# The largest side of a picture in the file
PICTURE_SIDE = 1024
# FITTED on the game's own pictures of a court, whose light probes the file has not: how much of the sky's light reaches a surface that
# faces up, how much less one that faces to a side, and how much of the sun's
SKY_REACH, SIDE_REACH, SUN_REACH = 0.12, 0.2, 0.6
# FITTED, in a file that has them (probelight.py): what the shade between things on the screen, which the game has and the file has not, takes
# on the whole
BAKED_SUN_REACH = 0.6
# ... and how much of the haze's light, which goes by the direction there (toward_the_sun)
BAKED_HAZE_REACH = 0.85
# The most light of the sun's a surface sends to the eye: over it the screen is white. A bright edge thinner than a pixel, like a floor's grooves in
# the sun, would light its neighbours too, and stand there as a broad white line where the game has a fine one
MOST_LIT = 6.0
# FITTED on the same pictures: how much of the haze's light there is, and how many times its deep colour a water gives off (the
# game's caustics and shallows are not in the file)
HAZE_REACH, WATER_REACH = 0.75, (1.7, 3.0, 3.9)
# ... how much of a water's light does not mind a shadow on it, and how bright a white surface lies in the sun
SCATTERED, SUNLIT = 0.5, 3.0
# ... and how much of the light leaves let through
THROUGH_LEAVES = 0.6
# ... and from where on, in meters, the haze grows no more: a map's snowy peaks show through it. But what stands kilometers beyond them (the
# ring in the sky) is all but the sky's own colour: this much is left of it, the last of HAZE_AT
HAZE_END, LEFT_OF_THE_FAR = 500.0, 0.06
# FITTED on the same pictures: the most of a colour a glowing line gives off. The view's curves take each colour by itself, which
# turns a bright cyan white where the game's grade keeps it cyan
MOST_GLOW = 4.6
# FITTED on the same pictures: how much of the mirrored sky's light there is, a colour
MIRROR_REACH = (1.3, 1.33, 1.65)
# What stands around a map is dark to what mirrors it, and the sky over it bright: the share of the mirrored sky at the height (the sine)
# its cliffs end below, and above it
CLIFFS, OPEN_SKY = (0.15, 0.3), (0.6, 2.6)
# The glare around the sun is no brighter in the picture than this: the lamp is the sun
BRIGHTEST = 60.0
# How wide the sky's light from above comes from, in radians
SKY_ANGLE = math.radians(150)
# Where the view's curves have their points: the scene's light
CURVE = (0.0, 0.004, 0.02, 0.06, 0.15, 0.3, 0.6, 1.0, 1.6, 2.4, 4.0, 6.0, 9.0, 16.0)

# The distances the haze is worked out for, in meters: the first is what is close, which the lamps' reach has in it already
HAZE_AT = (0.01, 15.0, 30.0, 60.0, 100.0, 150.0, 200.0, 300.0, 400.0, 600.0, 800.0, 1200.0, 3000.0, 20000.0)


def keep_only(data, collection):
    """Takes out of the file all that is not the map: Blender's own scene, and the model each object was copied from."""
    kept = {obj.name for obj in collection.all_objects}
    data.batch_remove([obj for obj in data.objects if obj.name not in kept])
    data.batch_remove([image for image in data.images if not image.users])


def pack(images, side=PICTURE_SIDE):
    """Every picture into the file, no larger than `side` but for those of light, whose texels are places (probelight.py): a path to the data
    folder is nothing to who opens it. How many could not be."""
    lost = 0
    for image in images:
        if image.packed_file or not image.users or image.source not in ("FILE", "GENERATED"):
            continue
        try:
            most = max(image.size)
            if most > side and not image.is_float:
                image.scale(*(max(1, round(n * side / most)) for n in image.size))
            image.pack()
            image.buffers_free()
        except RuntimeError as e:
            lost += 1
            print(f"ISR_BLEND_NOT_PACKED {image.name}: {e}", flush=True)
    return lost


def glow_in_full(tree, strength, made):
    """Gives a graph's glow back what the bake has it without (forge.Graph.strength): a picture holds no more than 1. What glows
    faintly does as in the game, and nothing more than MOST_GLOW, in its own hue. The materials share Ekur's
    group, so each strength gets a copy of it (`made`: those there are, by group and strength)."""
    for node in list(tree.nodes):
        if node.type == "GROUP" and node.node_tree and any(inner.type == "BSDF_PRINCIPLED" for inner in node.node_tree.nodes):
            key = node.node_tree.name, strength
            if key not in made:
                made[key] = node.node_tree.copy()
                glow_in_full(made[key], strength, made)
            node.node_tree = made[key]
        elif node.type == "BSDF_PRINCIPLED":
            held_glow(tree, node, strength)


def held_glow(tree, shader, strength):
    """Multiplies the strength of a shader's glow, up to where its strongest colour is MOST_GLOW."""
    def maths(operation, first, second):
        made = tree.nodes.new("ShaderNodeMath")
        made.operation = operation
        for value, socket in zip((first, second), made.inputs):
            if isinstance(value, (int, float)):
                socket.default_value = value
            else:
                tree.links.new(value, socket)
        return made.outputs[0]

    own, colour = shader.inputs[STRENGTH], shader.inputs[GLOW]
    whole = maths("MULTIPLY", own.links[0].from_socket if own.links else own.default_value, strength)
    if colour.links:
        parts = tree.nodes.new("ShaderNodeSeparateColor")
        tree.links.new(colour.links[0].from_socket, parts.inputs[0])
        brightest = maths("MAXIMUM", maths("MAXIMUM", parts.outputs[0], parts.outputs[1]), parts.outputs[2])
    else:
        brightest = max(colour.default_value[:3])
    # (what gives off nothing is divided by next to nothing, not by 0)
    whole = maths("MINIMUM", whole, maths("DIVIDE", MOST_GLOW, maths("MAXIMUM", brightest, 1e-4)))
    tree.links.new(whole, own)


def with_layer(meshes, layer, otherwise):
    """Gives every mesh without the UV layer `layer` one, as its layer `otherwise` is: an unscaled piece's grime is read through that."""
    for mesh in meshes:
        if layer in mesh.uv_layers or otherwise not in mesh.uv_layers:
            continue
        values = numpy.empty(len(mesh.loops) * 2, numpy.float32)
        mesh.uv_layers[otherwise].data.foreach_get("uv", values)
        added = mesh.uv_layers.new(name=layer, do_init=False)
        if added:
            added.data.foreach_set("uv", values)


def ramp(tree, at, colours):
    """A node that gives the colour of a distance: `colours` (none over 1) at `at` (0 to 1)."""
    made = tree.nodes.new("ShaderNodeValToRGB")
    elements = made.color_ramp.elements
    # (a ramp has two to begin with, at its ends)
    elements.remove(elements[1])
    for k, (where, colour) in enumerate(zip(at, colours)):
        point = elements[0] if k == 0 else elements.new(where)
        point.position, point.color = where, (*(float(c) for c in colour), 1.0)
    return made


def haze_group(bpy, light, left, ways=None):
    """The node group that puts a surface in the game's haze (gamesky.haze): its colour and its own light, dimmed with the distance
    from the camera, and the haze's light on top of them; `ways` (gamesky.haze_ways) has that light go by the view's direction."""
    tree = bpy.data.node_groups.new("distance haze", "ShaderNodeTree")
    for name, way, kind in (("Color", "INPUT", "Color"), ("Glow", "INPUT", "Color"), ("Strength", "INPUT", "Float"),
                            ("Color", "OUTPUT", "Color"), ("Glow", "OUTPUT", "Color")):
        tree.interface.new_socket(name=name, in_out=way, socket_type=f"NodeSocket{kind}")

    def maths(kind, operation, first, second, socket=1):
        node = tree.nodes.new(kind)
        node.operation = operation
        tree.links.new(first, node.inputs[0])
        if isinstance(second, float):
            node.inputs[socket].default_value = second
        else:
            tree.links.new(second, node.inputs[socket])
        return node.outputs[0]

    vectors = "ShaderNodeVectorMath"
    given, out = tree.nodes.new("NodeGroupInput"), tree.nodes.new("NodeGroupOutput")
    seen, ray = tree.nodes.new("ShaderNodeCameraData"), tree.nodes.new("ShaderNodeLightPath")
    # By the root of the distance: the points close by are close together
    along = maths("ShaderNodeMath", "POWER", maths("ShaderNodeMath", "DIVIDE", seen.outputs["View Distance"], HAZE_AT[-1]), 0.5)
    at, most = [math.sqrt(d / HAZE_AT[-1]) for d in HAZE_AT], float(light.max())
    lit, dimmed = ramp(tree, at, light / most), ramp(tree, at, numpy.minimum(left / left[0], 1.0))
    for node in (lit, dimmed):
        tree.links.new(along, node.inputs[0])
    left_of_it = dimmed.outputs[0]
    tree.links.new(maths(vectors, "MULTIPLY", given.outputs["Color"], left_of_it), out.inputs["Color"])
    own = maths(vectors, "MULTIPLY", maths(vectors, "SCALE", given.outputs["Glow"], given.outputs["Strength"], 3), left_of_it)
    # Only to the eye: the haze lights nothing
    between = maths(vectors, "SCALE", maths(vectors, "SCALE", lit.outputs[0], most, 3), ray.outputs["Is Camera Ray"], 3)
    if ways:
        m = Nodes(tree)
        between = m.math("MULTIPLY", Wire(m, between, THREE), toward_the_sun(m, *ways)).socket
    tree.links.new(maths(vectors, "ADD", own, between), out.inputs["Glow"])
    return tree


def toward_the_sun(m, sun, mean, ends):
    """How much of the haze's light there is in the direction of a view (gamesky.haze_ways): more toward the sun and away from it, less up and down."""
    x, y, z = sun
    incoming = Wire(m, m.node("ShaderNodeNewGeometry").outputs["Incoming"], THREE)
    cosine, rise = m.dot(incoming, (-y, x, z)), m.part(incoming, 2) * -1.0
    fall = m.most(rise / ends[0], rise / -ends[1])
    return (1.0 + cosine * cosine) * (1.0 / mean) * (1.0 - m.clamp(fall))


def haze_of(environment, reach=HAZE_REACH):
    """The haze at HAZE_AT (gamesky.haze), as the file has it, `reach` of its light; None for a map without."""
    haze = gamesky.haze(environment, [min(d, HAZE_END) for d in HAZE_AT])
    if haze is None:
        return None
    light, left = haze
    # (the group gives `reach` of the light, and measures what is left against what is close)
    light[-1], left[-1] = gamesky.low_sky(environment) / reach, LEFT_OF_THE_FAR * left[0]
    return light, left


def in_the_haze(bpy, shaders, haze, reach=HAZE_REACH, ways=None):
    """Puts every Principled BSDF of `shaders` ((tree, node) each) in the map's `haze` (gamesky.haze at HAZE_AT). How many."""
    if haze is None or not haze[0].max() > 0:
        return 0
    group = haze_group(bpy, haze[0] * reach, haze[1], ways)
    for tree, shader in shaders:
        node = tree.nodes.new("ShaderNodeGroup")
        node.node_tree = group
        for name, socket in (("Color", COLOUR), ("Glow", GLOW), ("Strength", STRENGTH)):
            own = shader.inputs[socket]
            node.inputs[name].default_value = own.default_value
            for link in list(own.links):
                tree.links.new(link.from_socket, node.inputs[name])
                tree.links.remove(link)
        tree.links.new(node.outputs["Color"], shader.inputs[COLOUR])
        tree.links.new(node.outputs["Glow"], shader.inputs[GLOW])
        shader.inputs[STRENGTH].default_value = 1.0
    return len(shaders)


def through_leaves(materials):
    """Has the sun shine through leaves and needles, as the game's foliage has it: what is cut out by a picture (its alpha is plugged in) gives
    off a part of its own colour. How many materials."""
    count = 0
    for material in materials:
        for node in material.node_tree.nodes:
            if node.type != "BSDF_PRINCIPLED" or not node.inputs["Alpha"].links:
                continue
            colour = node.inputs[COLOUR]
            if colour.links:
                material.node_tree.links.new(colour.links[0].from_socket, node.inputs[GLOW])
            else:
                node.inputs[GLOW].default_value = colour.default_value
            node.inputs[STRENGTH].default_value = THROUGH_LEAVES
            count += 1
    return count


def under_water(values):
    """How much of the light from under it comes through deep water, a colour (the shader's own sums: water.py)."""
    of = dict(values)
    one = lambda name: of[name][0]
    share = (1.0 - one("fog_cloudiness")) * (1.0 - one("surface_porosity")) * (1.0 - one("surface_energy_loss"))
    # The light its waves gather under it, on the whole (the caustics' picture is not in the file)
    gathered = [1.0 + c * one("caustics_opacity") for c in of["caustics_color"]]
    tint = min(1.0, one("fog_opacity") * min(1.0, one("fog_opacity_blend")))
    return tuple(min(1.0, max(0.0, share * more * (1.0 + (0.5 * deep - 1.0) * tint))) for deep, more in zip(of["fog_color_btm"], gathered))


def see_into(material, values):
    """Has a water's material show what is under it, on top of its own deep colour (forge.water_look), with its waves as strong as
    the game has them from afar (all of a map but the nearest 60 m)."""
    tree = material.node_tree
    out = next(node for node in tree.nodes if node.type == "OUTPUT_MATERIAL")
    surface = out.inputs["Surface"]
    own = surface.links[0].from_socket
    through, both = tree.nodes.new("ShaderNodeBsdfTransparent"), tree.nodes.new("ShaderNodeAddShader")
    through.inputs["Color"].default_value = (*under_water(values), 1.0)
    tree.links.new(own, both.inputs[0])
    tree.links.new(through.outputs[0], both.inputs[1])
    tree.links.new(both.outputs[0], surface)
    for node in tree.nodes:
        if node.type == "NORMAL_MAP":
            node.inputs["Strength"].default_value *= dict(values)["normalIntensityFar"][0]
        elif node.type == "BSDF_PRINCIPLED":
            colour = node.inputs[COLOUR]
            deep = [c * more for c, more in zip(colour.default_value, WATER_REACH)]
            colour.default_value = (*(min(1.0, c * (1.0 - SCATTERED)) for c in deep), 1.0)
            # Light that went in elsewhere comes out here: the water in a shadow is not dark
            node.inputs[GLOW].default_value, node.inputs[STRENGTH].default_value = (*deep, 1.0), SCATTERED * SUNLIT
    # Dithered: the walls are drawn over it (walls.py)
    material.surface_render_method = "DITHERED"


def shines(towards):
    """Which way the light of a sun goes, in Blender's axes (z up): `towards` points at it, in the GLB's (y up)."""
    x, y, z = towards
    return -x, z, -y


def light(bpy, scene, towards, vector, strength=None, reach=SUN_REACH, gleam=1.0):
    """A sun where the map's own stands (`towards` it, in the GLB's axes), of the light the game gives it. A map whose sun is not known
    gets one from above, so the file is not dark when it is opened."""
    lamp = bpy.data.lights.new(SUN, "SUN")
    lamp.energy, lamp.angle, lamp.specular_factor = SUN_STRENGTH, SUN_ANGLE, gleam
    if strength:
        # The game shades with no 1 / pi, and Blender with it
        most = max(strength)
        lamp.energy, lamp.color = most * math.pi * reach, [c / most for c in strength]
    sun = bpy.data.objects.new(SUN, lamp)
    if towards:
        sun.rotation_mode = "QUATERNION"
        sun.rotation_quaternion = vector(shines(towards)).to_track_quat("-Z", "Y")
    scene.collection.objects.link(sun)


def sky_lamps(bpy, scene, lights, vector):
    """The sky's light on the map as the game has it (gamesky.sky_light): a lamp for each way a surface can face, with no shadow and no
    gleam of its own."""
    for towards, strength in lights:
        most = max(strength)
        lamp = bpy.data.lights.new("sky light", "SUN")
        lamp.energy = most * math.pi * SKY_REACH * (1.0 if towards[1] else SIDE_REACH)
        lamp.color = [c / most for c in strength] if most else (1.0, 1.0, 1.0)
        # The light from above is soft and shadowed: what lies under or between rocks is dark
        lamp.use_shadow, lamp.specular_factor, lamp.angle = bool(towards[1]), 0.0, SKY_ANGLE if towards[1] else 0.0
        obj = bpy.data.objects.new("sky light", lamp)
        obj.rotation_mode = "QUATERNION"
        obj.rotation_quaternion = vector(shines(towards)).to_track_quat("-Z", "Y")
        # (Cycles goes by this, not by the lamp's own setting)
        obj.visible_glossy = False
        scene.collection.objects.link(obj)


def mirror_share(m, height, mirrored):
    """How much of the sky a surface mirrors in a direction of that `height` (its sine), a colour (m: nodemath.Nodes)."""
    up = m.clamp((height - CLIFFS[0]) / (CLIFFS[1] - CLIFFS[0]))
    return m.math("MULTIPLY", tuple(mirrored * reach for reach in MIRROR_REACH), m.mix(OPEN_SKY[0], OPEN_SKY[1], up))


def sky(bpy, scene, picture, mirrored):
    """The game's sky around the scene: as it is to the eye, and `mirrored` of it in what the map's surfaces reflect."""
    height, width = picture.shape[:2]
    image = bpy.data.images.new(SKY, width, height, alpha=False, float_buffer=True)
    image.colorspace_settings.name = "Linear Rec.709"
    image.pixels.foreach_set(numpy.dstack([numpy.minimum(picture, BRIGHTEST), numpy.ones((height, width, 1), numpy.float32)]).ravel())
    image.file_format = "OPEN_EXR"
    image.update()
    world = bpy.data.worlds.new(SKY)
    world.use_nodes = True
    tree = world.node_tree
    m = Nodes(tree)
    around, seen, way = m.node("ShaderNodeTexEnvironment", image=image), m.node("ShaderNodeLightPath"), m.node("ShaderNodeTexCoord")
    share = mirror_share(m, m.part(Wire(m, way.outputs["Generated"], THREE), 2), mirrored)
    # All of it to the eye, and that share of it to a surface
    whole = m.mix(share, (1.0, 1.0, 1.0), Wire(m, seen.outputs["Is Camera Ray"]))
    background = next(node for node in tree.nodes if node.type == "BACKGROUND")
    m.put(Wire(m, around.outputs["Color"], THREE) * whole, background.inputs["Color"])
    background.inputs["Strength"].default_value = 1.0
    scene.world = world


def view(scene, shown):
    """The file's view as the game's display shows a frame: `shown(light)` is what a grey of the scene's is on the screen, a column a
    colour (gamesky.shown), as the view's own curves."""
    settings = scene.view_settings
    scene.display_settings.display_device = "sRGB"
    settings.view_transform, settings.look, settings.exposure, settings.gamma = "Standard", "None", 0.0, 1.0
    settings.use_curve_mapping = True
    mapping = settings.curve_mapping
    mapping.use_clip = False
    values = shown(CURVE)
    for k in range(3):
        points = mapping.curves[k].points
        while len(points) < len(CURVE):
            points.new(0.0, 0.0)
        for point, at, value in zip(points, CURVE, values[:, k]):
            point.location, point.handle_type = (at, float(value)), "VECTOR"
    mapping.update()


def look_from_afar(screens):
    """Has the file's views draw as near and as far as a map goes: a court's lines lie a millimeter over its floor, which a view that
    draws from a centimeter off cannot tell apart, and its mountains stand beyond where a view of Blender's ends."""
    for screen in screens:
        for space in (space for area in screen.areas for space in area.spaces if space.type == "VIEW_3D"):
            space.clip_start, space.clip_end = NEAREST, FARTHEST


def save(bpy, scene, collection, path, environment, vector, baked=False):
    """The scene as the Blender file `path`: the map in its collection, the game's sky, sun and colours, and every picture. `baked`: its surfaces
    have the sky's light from the map's own light probes (probelight.py), and need no lamps for it."""
    keep_only(bpy.data, collection)
    told = gamesky.settings(environment)
    light(bpy, scene, gamesky.in_the_glb(told["sun"]) if told else None, vector, told and told["sunLight"], *((BAKED_SUN_REACH, sunlight.GLEAM) if baked else (SUN_REACH, 1.0)))
    if told:
        sky(bpy, scene, gamesky.picture(told), 0.0 if baked else gamesky.reflected(environment))
        if not baked:
            sky_lamps(bpy, scene, gamesky.sky_light(environment) or (), vector)
    if (environment or {}).get("display"):
        view(scene, lambda light: gamesky.shown(environment["display"], light))
    look_from_afar(bpy.data.screens)
    bpy.data.orphans_purge(do_recursive=True)
    lost = pack(bpy.data.images)
    scene.render.engine = "BLENDER_EEVEE"
    # A whole map's shadows from two suns do not fit in what Eevee keeps for them, seen from its floor
    scene.eevee.shadow_pool_size = "1024"
    if baked:
        scene.eevee.clamp_surface_direct = MOST_LIT
    bpy.ops.wm.save_as_mainfile(filepath=str(path), compress=True, check_existing=False)
    print(f"ISR_BLEND objects {len(collection.all_objects)} meshes {len(bpy.data.meshes)} pictures {len(bpy.data.images)} "
          f"not_packed {lost} bytes {Path(path).stat().st_size}", flush=True)
