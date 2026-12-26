# Run by Blender: blender -b --python court.py -- job.json output.glb
# Exports the part of a Forge map around its court (the map's origin) as a GLB in the viewer's space: see forge.ROOT.
# This is the part that needs Blender and Ekur; every decision is forge.py's.
import importlib
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import contextlib
import signal
import tempfile

import addon_utils
import bpy
import numpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(sys.argv[sys.argv.index("--python") + 1]).resolve().parent))
import coating as infinite_coating  # noqa: E402
import banners  # noqa: E402
import beams  # noqa: E402
import bitmap_curves  # noqa: E402
import blendfile  # noqa: E402
import blocks  # noqa: E402
import boards  # noqa: E402
import effects  # noqa: E402
import glbfile  # noqa: E402
import environment  # noqa: E402
import gamesky  # noqa: E402
import gpubake  # noqa: E402
import rocks  # noqa: E402
import hardlight  # noqa: E402
import lighter  # noqa: E402
import lightprobes  # noqa: E402
import probelight  # noqa: E402
import lights  # noqa: E402
import moving  # noqa: E402
import pieces  # noqa: E402
import fastmodel  # noqa: E402
import forge  # noqa: E402
import kept  # noqa: E402
import post  # noqa: E402
import reflections  # noqa: E402
import retile  # noqa: E402
import telescope  # noqa: E402
import walls  # noqa: E402
import water  # noqa: E402
import rig  # noqa: E402
import telemetry  # noqa: E402
import scoreboard  # noqa: E402
import sunlight  # noqa: E402
import shadowmeshes  # noqa: E402

DATA = os.environ.get("ISR_DATA", "/data")
MOD = "bl_ext.user_default.ekur"

phase = telemetry.Phases(lambda: bpy.data.images)


def refuse(reason, lasting=True):
    """Ends the run with a reason the service passes on to the caller. A lasting one is the map's own: asking again
    would not help, and the service remembers it. One that is not (the data folder's, a read that hung) is a failure
    that may be asked again."""
    problem = reason if isinstance(reason, forge.Problem) else forge.Problem(reason, lasting)
    print(problem.line(), flush=True)
    sys.exit(problem.reason)


@contextlib.contextmanager
def within(seconds):
    """Raises TimeoutError in its block once the block has run that long."""
    def late(*_):
        raise TimeoutError()

    before = signal.signal(signal.SIGALRM, late)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, before)


def size(mesh):
    return tuple(max(corner[i] for corner in mesh.bound_box) - min(corner[i] for corner in mesh.bound_box) for i in range(3))


# The models' measures are kept between exports in the courts' own cache folder (forge.measures_file).
MEASURES = forge.measures_file(os.environ.get("ISR_COURT_CACHE"))


def box(mesh):
    """A mesh's lowest and highest corner in its model, at the mesh's own offset."""
    return tuple(tuple(pick(corner[i] for corner in mesh.bound_box) + mesh.location[i] for i in range(3)) for pick in (min, max))


def moved(position, location, scale, quat, shift=(0.0, 0.0, 0.0)):
    """Where a mesh of a map object is: the object's position plus the mesh's own offset in the model, scaled as the
    object is, plus a shift along the object's axes (forge.telescoped), both turned as the object is."""
    offset = Vector((location[0] * scale[0] + shift[0], location[1] * scale[1] + shift[1], location[2] * scale[2] + shift[2]))
    offset.rotate(quat)
    return Vector(position) + offset


def areas(mesh, scale):
    """The surface (m2) of each material slot of a mesh at an object's scale."""
    data = mesh.data
    data.calc_loop_triangles()
    count = len(data.loop_triangles)
    co = numpy.empty(len(data.vertices) * 3, dtype=numpy.float32)
    data.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3) * numpy.array(scale, dtype=numpy.float32) * forge.ENGINE_UNIT_METERS
    corners = numpy.empty(count * 3, dtype=numpy.int32)
    data.loop_triangles.foreach_get("vertices", corners)
    corners = corners.reshape(-1, 3)
    slots = numpy.empty(count, dtype=numpy.int32)
    data.loop_triangles.foreach_get("material_index", slots)
    each = numpy.linalg.norm(numpy.cross(co[corners[:, 1]] - co[corners[:, 0]], co[corners[:, 2]] - co[corners[:, 0]]), axis=1) / 2
    return [float(each[slots == slot].sum()) for slot in range(max(len(mesh.material_slots), 1))]


MEAN_SIDE = 64


def image_mean(path):
    """read_mean, kept between exports."""
    made = kept.of(path, ["mean", MEAN_SIDE], lambda: json.dumps(read_mean(path)).encode())
    mean = json.loads(made)
    return mean and tuple(mean)


def read_mean(path):
    """The mean red, green, blue and alpha of a picture as stored (no colour management), or None when it cannot be
    read. Scaled down first: the mean stays, and only a small picture is read into Python."""
    try:
        image = bpy.data.images.load(path)
    except RuntimeError:
        return None
    try:
        image.colorspace_settings.name = "Non-Color"
        if not image.size[0] or not image.size[1]:
            return None
        image.scale(min(MEAN_SIDE, image.size[0]), min(MEAN_SIDE, image.size[1]))
        pixels = numpy.empty(image.size[0] * image.size[1] * 4, dtype=numpy.float32)
        image.pixels.foreach_get(pixels)
        return tuple(float(c) for c in pixels.reshape(-1, 4).mean(axis=0))
    finally:
        bpy.data.images.remove(image)


BAKE_UV = "bake"
# The Principled inputs a normal picture and an occlusion-roughness-metal picture feed
BUMPS, ROUGH = "Normal", "Roughness"
# The Principled inputs a bake's pictures feed.
COLOUR, EMISSION, PRINCIPLED = rocks.COLOUR, rocks.EMISSION, "Principled BSDF"


def occlusion(tree):
    """Where a material's occlusion goes: the input of the node group the glTF exporter reads it from."""
    group = bpy.data.node_groups.get("glTF Material Output")
    if group is None:
        group = bpy.data.node_groups.new("glTF Material Output", "ShaderNodeTree")
        group.interface.new_socket("Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
    node = tree.nodes.new("ShaderNodeGroup")
    node.node_tree = group
    return node.inputs["Occlusion"]


def new_material(name, look, pictures=None, glow=1.0):
    """A glTF-exportable material: a Principled BSDF with the look's factors and, for a baked one, its pictures read
    through the bake's texture coordinates. `glow` is how many times its emission picture it glows (forge's
    glow_strength: the file's KHR_materials_emissive_strength)."""
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    tree = material.node_tree
    shader = tree.nodes[PRINCIPLED]
    shader.inputs[COLOUR].default_value = (*look.color, 1.0)
    shader.inputs["Roughness"].default_value = look.roughness
    shader.inputs["Metallic"].default_value = look.metallic
    shader.inputs["Alpha"].default_value = look.alpha
    if any(look.emissive):
        shader.inputs[EMISSION].default_value = (*look.emissive, 1.0)
        shader.inputs[rocks.STRENGTH].default_value = 1.0
    if look.alpha < 1:
        material.surface_render_method = "BLENDED"
    # The file's doubleSided is the opposite of this: a one-sided look shows only its faces toward the viewer
    material.use_backface_culling = look.one_sided
    for key, image in (pictures or {}).items():
        picture = tree.nodes.new("ShaderNodeTexImage")
        picture.image = image
        coordinates = tree.nodes.new("ShaderNodeUVMap")
        coordinates.uv_map = BAKE_UV
        tree.links.new(coordinates.outputs["UV"], picture.inputs["Vector"])
        if key == BUMPS:
            bumps = tree.nodes.new("ShaderNodeNormalMap")
            bumps.uv_map = BAKE_UV
            tree.links.new(picture.outputs["Color"], bumps.inputs["Color"])
            tree.links.new(bumps.outputs["Normal"], shader.inputs[key])
            continue
        if key == ROUGH:
            # One picture, as glTF reads it: occlusion in red, roughness in green, metal in blue
            split = tree.nodes.new("ShaderNodeSeparateColor")
            tree.links.new(picture.outputs["Color"], split.inputs["Color"])
            tree.links.new(split.outputs["Green"], shader.inputs["Roughness"])
            tree.links.new(split.outputs["Blue"], shader.inputs["Metallic"])
            tree.links.new(split.outputs["Red"], occlusion(tree))
            continue
        tree.links.new(picture.outputs["Color"], shader.inputs[key])
        if key == EMISSION:
            shader.inputs[rocks.STRENGTH].default_value = forge.THRUSTER_GLOW if alone == forge.THRUSTER_NODE else glow
    return material


TILE_UV = "tile"
# A tiled picture's side: it repeats, so it stays small however large the surface is. A cut-out's colours are read
# once over its mesh, and its edges are what is seen of it: they get the side of the largest baked picture.
TILE_SIDE, CUT_SIDE = 1024, forge.LARGEST_PICTURE
tile_pictures = {}


def channels(path, side=TILE_SIDE):
    """A picture's red, green, blue and alpha as stored, as rows of texels, at a tile's size at most."""
    image = bpy.data.images.load(path)
    try:
        image.colorspace_settings.name = "Non-Color"
        image.scale(min(side, image.size[0]), min(side, image.size[1]))
        pixels = numpy.empty(image.size[0] * image.size[1] * 4, dtype=numpy.float32)
        image.pixels.foreach_get(pixels)
        return pixels.reshape(image.size[1], image.size[0], 4)
    finally:
        bpy.data.images.remove(image)


def tile_picture(kind, spec, distance=0.0):
    """One of a tiled material's pictures (forge.Tiles), made once from the game's own: its colours, its normals
    or its roughness and metal. Its side is the budget of the nearest object that repeats it (`distance`, the first
    to ask: forge.Materials asks the nearest first)."""
    if (kind, spec) not in tile_pictures:
        side = forge.tile_side(CUT_SIDE if forge.cut_out(kind, spec) else TILE_SIDE, distance)
        if isinstance(spec, forge.Sheet):
            made = forge.sheet_texels(spec, lambda path: channels(path, side), numpy)
        else:
            made = forge.tile_texels(kind, spec, channels(spec[0], side), numpy)
        cut = made.shape[2] == 4  # a cut-out says how solid each texel is: the file carries it as a PNG's alpha
        image = bpy.data.images.new(f"tile {kind} {len(tile_pictures)}", made.shape[1], made.shape[0], alpha=cut)
        image.colorspace_settings.name = "sRGB" if kind == forge.COLOUR_TILE else "Non-Color"
        if cut:
            image.alpha_mode = "CHANNEL_PACKED"
            image.file_format = "PNG"
        image.pixels.foreach_set((made if cut else numpy.concatenate([made, numpy.ones(made.shape[:2] + (1,), dtype=numpy.float32)], axis=2)).ravel())
        tile_pictures[(kind, spec)] = image
    return tile_pictures[(kind, spec)]


def new_tiled(name, look, tiles, distance=0.0):
    """A material that repeats pictures over its surface (forge.Tiles), read through the mesh's tile coordinates."""
    material = new_material(name, look)
    tree = material.node_tree
    shader = tree.nodes[PRINCIPLED]
    coordinates = tree.nodes.new("ShaderNodeUVMap")
    coordinates.uv_map = TILE_UV

    def read(kind, spec, output="Color"):
        picture = tree.nodes.new("ShaderNodeTexImage")
        picture.image = tile_picture(kind, spec, distance)
        tree.links.new(coordinates.outputs["UV"], picture.inputs["Vector"])
        return picture.outputs[output], picture

    if tiles.colour:
        colour, picture = read(forge.COLOUR_TILE, tiles.colour)
        tree.links.new(colour, shader.inputs[COLOUR])
        if tiles.cut is not None:
            # Alpha above a threshold: what the glTF exporter writes as alphaMode MASK with that alphaCutoff
            above = tree.nodes.new("ShaderNodeMath")
            above.operation = "GREATER_THAN"
            above.inputs[1].default_value = tiles.cut
            tree.links.new(picture.outputs["Alpha"], above.inputs[0])
            tree.links.new(above.outputs[0], shader.inputs["Alpha"])
            material.surface_render_method = "DITHERED"
    if tiles.normal:
        bumps = tree.nodes.new("ShaderNodeNormalMap")
        bumps.uv_map = TILE_UV
        tree.links.new(read(forge.NORMAL_TILE, tiles.normal)[0], bumps.inputs["Color"])
        tree.links.new(bumps.outputs["Normal"], shader.inputs["Normal"])
    if tiles.rough:
        split = tree.nodes.new("ShaderNodeSeparateColor")
        tree.links.new(read(forge.ROUGH_TILE, forge.rough_entry(tiles.rough, look.metallic))[0], split.inputs["Color"])
        tree.links.new(split.outputs["Green"], shader.inputs["Roughness"])
        tree.links.new(split.outputs["Blue"], shader.inputs["Metallic"])
        if isinstance(tiles.rough, forge.Sheet):
            tree.links.new(split.outputs["Red"], occlusion(tree))
    return material


def tile(instance, tiles, scale):
    """Gives an instance's mesh the coordinates its tiled pictures are read through. A mesh's own are scaled once for
    every object that shares it; a flat surface's come from its size, so such an object gets a mesh of its own."""
    flat = tiles.source == forge.FLAT
    if flat:
        instance.data = instance.data.copy()
    data = instance.data
    if TILE_UV in data.uv_layers:
        return
    co = numpy.empty(len(data.vertices) * 3, dtype=numpy.float32)
    data.vertices.foreach_get("co", co)
    corners = numpy.empty(len(data.loops), dtype=numpy.int32)
    data.loops.foreach_get("vertex_index", corners)
    own = numpy.zeros(len(data.loops) * 2, dtype=numpy.float32)
    if not flat:
        (data.uv_layers.get(tiles.source) or data.uv_layers[0]).data.foreach_get("uv", own)
    uv = forge.tile_coordinates(tiles, scale, own.reshape(-1, 2), co.reshape(-1, 3)[corners][:, :2])
    data.uv_layers.new(name=TILE_UV, do_init=False).data.foreach_set("uv", numpy.asarray(uv, dtype=numpy.float32).ravel())


def paint(instance, slot, material):
    while len(instance.material_slots) <= slot:  # a mesh without a material has no slot to paint
        instance.data.materials.append(None)
    instance.material_slots[slot].link = "OBJECT"
    instance.material_slots[slot].material = material


def select_only(target):
    for other in bpy.data.objects:
        other.select_set(False)
    target.select_set(True)
    bpy.context.view_layer.objects.active = target


class Repainted:
    """While it is open, Ekur's layered shader builds a material as a map's own material shows it: each layer the
    style gives goes through forge's repaint, and the style's grime and scratches through its restyle."""

    def __init__(self, custom, strength=None):
        self.custom = custom
        self.strength = strength
        self.depth = 0

    def __enter__(self):
        self.get_intention, self.create_style = LayeredShader.get_intention, LayeredShader.create_style
        repainted = self

        def get_intention(shader, intention, reg, common, entries, is_old_system=False, index=0):
            # Ekur follows a fallback by calling itself: only the layer it ends with is repainted
            repainted.depth += 1
            try:
                layer = repainted.get_intention(shader, intention, reg, common, entries, is_old_system, index)
            finally:
                repainted.depth -= 1
            return layer if repainted.depth else materials.repaint(repainted.custom, index, layer, repainted.strength)

        def create_style(shader, style, entries, is_old_system=False):
            return repainted.create_style(shader, materials.restyle(repainted.custom, style), entries, is_old_system)

        LayeredShader.get_intention, LayeredShader.create_style = get_intention, create_style
        return self

    def __exit__(self, *exc):
        LayeredShader.get_intention, LayeredShader.create_style = self.get_intention, self.create_style


# How the game reads each picture (bitmap_curves.py): Ekur reads them all as they are stored
picture_curves = bitmap_curves.Curves()
graphs = {}


def read_as_stored(tree):
    """Has every picture of a graph that the game's sampler turns linear (bitmap_curves.py) read so by Blender too:
    Ekur reads them all as they are stored."""
    for node in tree.nodes:
        if node.bl_idname == "ShaderNodeGroup" and node.node_tree is not None:
            read_as_stored(node.node_tree)
        elif node.bl_idname == "ShaderNodeTexImage" and node.image is not None and picture_curves.srgb(node.image.name):
            node.image.colorspace_settings.name = "sRGB"


def light_thruster(tree):
    """Has Ekur's graph of the Thruster's material glow where its lights are (forge.lit_edges), for the bake to find."""
    mask = bpy.data.images.load(str(forge.bitmap_file(DATA, forge.THRUSTER_MASK)))
    mask.colorspace_settings.name = "Non-Color"
    width, height = mask.size
    values = numpy.empty(width * height * 4, numpy.float32)
    mask.pixels.foreach_get(values)
    # Blender's rows run from the bottom
    lit = forge.lit_edges(values.reshape(height, width, 4)[::-1, :, :3].max(axis=2) > 0.5)
    light = numpy.zeros((height, width, 4), numpy.float32)
    light[..., 3] = 1.0
    light[lit, :3] = forge.THRUSTER_LIGHT
    image = bpy.data.images.new("thruster light", width, height, float_buffer=True)
    image.colorspace_settings.name = "Non-Color"
    image.pixels.foreach_set(light[::-1].ravel())
    for inner, shader in rig._principled([tree]):
        picture, coordinates = inner.nodes.new("ShaderNodeTexImage"), inner.nodes.new("ShaderNodeUVMap")
        picture.image, coordinates.uv_map = image, infinite_coating.UV
        inner.links.new(coordinates.outputs["UV"], picture.inputs["Vector"])
        inner.links.new(picture.outputs["Color"], shader.inputs[EMISSION])
        for link in list(shader.inputs[rocks.STRENGTH].links):
            inner.links.remove(link)
        shader.inputs[rocks.STRENGTH].default_value = 1.0


def graph_material(graph):
    """The material Ekur builds for a graph (once): its shader graph, which is what the bake reads."""
    if graph not in graphs:
        material = bpy.data.materials.new(f"graph {graph.name}")
        material.use_nodes = True
        material.node_tree.nodes.clear()
        options.use_default_coating = False
        options.coating_id = str(graph.style)
        with Repainted(graph.custom, graph.strength):
            definition = materials.definition(graph.name)
            run_material(definition, material.node_tree)
        if definition.get("shader_type") == "Layered":  # the list is of the layered materials' pictures
            read_as_stored(material.node_tree)
        if alone == forge.THRUSTER_NODE:
            light_thruster(material.node_tree)
        graphs[graph] = material
    return graphs[graph]


# What each unwrapped mesh's bakes depend on of it, by its name
unwrapped = {}
# The coatings the court's near baked surfaces wear (forge.coated), and the meshes that wear one: those keep the layers
# the coating is read through (the game's UV0 and UV1) beside the bake's
COATINGS = infinite_coating.Table()
coated_meshes = set()
COATING_UVS = (infinite_coating.UV, infinite_coating.FORGE_UV)


def coating(mesh, graph, far=False):
    """The index of the coating Ekur's graph for a baked slot of `mesh` reads as (coating.Table), -1 for none: a
    material that is not the layered shader, or a mesh without both layers its pictures are read through. One of a
    surface far off that fills a view (`far`) keeps its grime's normal map larger (coating.SIZES: "once")."""
    if any(name not in mesh.data.uv_layers for name in COATING_UVS):
        return -1
    index = COATINGS.index(graph_material(graph), graph.strength)
    if index >= 0:
        coated_meshes.add(mesh.data.name)
        if far:
            COATINGS.once.add(index)
    return index


def bake_pass(bakes, name, space, side, work, margin=16):
    """One bake (gpubake.PASSES) of a mesh's materials (`bakes`) into a new picture of `work` px a side, through its bake coordinates, scaled
    down to `side`: texels no island of a small picture covers are not left black. The `margin` is wide for the islands
    thinner than a texel, which cover none: at 4 a bevel beside a glowing plate read black, small triangles on a court's lines."""
    mesh = bakes.obj
    image = bpy.data.images.new(f"{mesh.name} {name}", work, work, alpha=False)
    image.colorspace_settings.name = space
    trees = [slot.material.node_tree for slot in mesh.material_slots]
    targets = []
    for tree in trees:
        node = tree.nodes.new("ShaderNodeTexImage")
        node.image = image
        tree.nodes.active = node
        targets.append((tree, node))
    try:
        bakes.bake(name, image, margin)
    finally:
        for tree, node in targets:
            tree.nodes.remove(node)
    if work != side:
        image.scale(side, side)
    phase("bake")
    return image


def lit(image):
    pixels = numpy.empty(image.size[0] * image.size[1] * 4, dtype=numpy.float32)
    image.pixels.foreach_get(pixels)
    return bool(pixels.reshape(-1, 4)[:, :3].any())


def bake(mesh, slots, side, glow, work=None):
    """The pictures of a mesh whose slots {slot: forge.Graph} show Ekur's graphs: its colours, when it gives off light its
    emission, and when it is metal in some places only its occlusion, roughness and metal, by the Principled input each
    feeds. The mesh gets its bake coordinates the first time. A piece baked so for an earlier map is not baked again."""
    data = mesh.data
    if mesh.name not in unwrapped:
        # What Ekur's Forge map import has the materials read; the Thruster is no Forge object: its own pictures lie on UV0
        if "UV1" in data.uv_layers and alone != forge.THRUSTER_NODE:
            data.uv_layers["UV1"].active_render = True
        unwrapped[mesh.name] = unwrap(mesh)
        phase("unwrap")
    rig.bake_layer(data.uv_layers, BAKE_UV)
    while len(mesh.material_slots) < 1:
        data.materials.append(None)
    # (a material the map paints itself is told by what it is, not by its number, which is the map's own)
    key = pieces.key_of(unwrapped[mesh.name], [(slot, tuple(graph._replace(custom=0)), painted(graph.custom)) for slot, graph in sorted(slots.items())], side, glow, work)
    if alone:
        key = None
    kept_pictures = PIECES.pictures(key)
    if kept_pictures is not None:
        phase("bake_reused")
        return {what: file_picture(path, space, f"{mesh.name} {what}") for what, (path, space) in kept_pictures.items()}
    return keep(key, bake_graphs(mesh, slots, side, glow, work or side))


def bake_graphs(mesh, slots, side, glow, work):
    """bake, by drawing them."""
    for index, slot in enumerate(mesh.material_slots):
        slot.material = graph_material(slots[index]) if index in slots else blank
    select_only(mesh)
    pictures = {}
    uneven = any(graph.uneven for graph in slots.values())
    glow = glow or alone == forge.THRUSTER_NODE
    with bakes_of(mesh, ["colour"] + ["glow"] * glow + ["surface"] * uneven) as bakes:
        pictures[COLOUR] = bake_colour(bakes, side, work, uneven)
        if glow:
            pictures.update(bake_emission(bakes, side, work))
        if uneven:
            # A mesh's occlusion (red), roughness (green) and metal (blue) in one picture, as glTF reads them: Blender bakes no metal
            pictures[ROUGH] = bake_pass(bakes, "surface", "Non-Color", side, work)
    rig.release_pictures(bpy.data.images)
    # The graphs are of no more use on the mesh: an object is painted on its own slots
    for slot in mesh.material_slots:
        slot.material = blank
    return pictures


def painted(custom):
    """What a map's own material is (its layers, grime and scratches), without the number it goes by; None for none."""
    material = materials.custom.get(custom)
    if material is None:
        return custom or None
    said = {name: value for name, value in vars(material).items() if name != "name"}
    return json.dumps(said, sort_keys=True, default=vars)


PIECES = pieces.Pieces(os.environ.get("ISR_COURT_CACHE"))


def unwrap(mesh):
    """Gives a mesh its bake coordinates, an earlier map's when it had the same mesh. Returns what its bakes depend on of it."""
    data = mesh.data
    key = pieces.mesh_key(numpy, data, [layer.name for layer in data.uv_layers])
    layer = rig.bake_layer(data.uv_layers, BAKE_UV)
    made = PIECES.coordinates(key)
    if made is None or not rig.load_uvs(layer.data, made):
        rig.unwrap_part(mesh, BAKE_UV, bpy.data, masters.objects.link, select_only, bpy.ops)
        # (looked up again: the trip through edit mode rebuilt the layers)
        PIECES.keep_coordinates(key, rig.uvs_bytes(data.uv_layers[BAKE_UV].data))
    return key


def file_picture(path, space, name):
    image = bpy.data.images.load(str(path), check_existing=False)
    image.name = name
    image.colorspace_settings.name = space
    return image


def keep(key, made):
    """Keeps a piece's pictures for the next map, and has this one read them from there: out of memory until the export."""
    def writer(image):
        def write(part):
            image.filepath_raw, image.file_format = str(part), "PNG"
            image.save()

        return write

    spaces = {what: image.colorspace_settings.name for what, image in made.items()}
    files = PIECES.keep_pictures(key, {what: (writer(image), spaces[what]) for what, image in made.items()})
    if files is None:
        return made
    read = {}
    for what, image in made.items():
        name = image.name
        bpy.data.images.remove(image)
        read[what] = file_picture(files[what], spaces[what], name)
    phase("bake_kept")
    return read


def bakes_of(mesh, names):
    return gpubake.Bakes(bpy, mesh, [slot.material.node_tree for slot in mesh.material_slots], names)


def bake_emission(bakes, side, work):
    """What a mesh gives off, by the input it feeds; nothing when that is black."""
    image = bake_pass(bakes, "glow", "sRGB", side, work)
    if lit(image):
        return {EMISSION: image}
    bpy.data.images.remove(image)
    return {}


def bake_colour(bakes, side, work, uneven):
    """A mesh's colours. Ekur darkens them by the wear picture's occlusion. Where that has a picture of its own (`uneven`:
    bake_surface), it is the lights' alone, as in the game: under the thickest grime it is none at all, and the grime's
    colour would be black."""
    restore = rig.occlusion_off(bakes.trees) if uneven else (lambda: None)
    try:
        return bake_pass(bakes, "colour", "sRGB", side, work)
    finally:
        restore()


# A rock baked whole (forge.Rock): the game's two sets of coordinates, which its pictures are read through; its
# pictures are baked through the second (its own normal picture's, one place for each place on the rock), at
# ROCK_WORK times the side they keep (a bake reads one texel a pixel: scaled down, the repeated layers are smooth).
ROCK_UVS = rocks.UVS
ROCK_WORK = 2
# A layer's pictures in the file, for a viewer that lays the layers itself: this side at most. The
# game's are 2048 and 4096. A layer repeats once in 20 m to 95 m of a cliff: at 1024 the cliffs showed a half to four fifths
# of the finest grain they have in the game, at 2048 three quarters to nine tenths
ROCK_LAYER = 2048
# The rock's own normals, one place for each place on it
ROCK_OWN = 1024
rock_pictures = {}
# The rocks baked, in the order they are (the number in their material's name): each rock and its weights picture
rocks_baked = []
rock_meshes = set()


def rock_ready(mesh):
    return all(name in mesh.data.uv_layers for name in ROCK_UVS)


def rock_coordinates(instance):
    """A rock's mesh gets the bake's coordinates: its second set's, once for all the objects that share it."""
    data = instance.data
    rock_meshes.add(data.name)
    if BAKE_UV in data.uv_layers:
        return
    uv = numpy.empty(len(data.loops) * 2, dtype=numpy.float32)
    data.uv_layers[ROCK_UVS[1]].data.foreach_get("uv", uv)
    data.uv_layers.new(name=BAKE_UV, do_init=False).data.foreach_set("uv", uv)


def rock_picture(path, side=None):
    """One of the game's pictures as a rock's shader reads it: its channels as stored (none weighed by its alpha),
    scaled down to `side` when it is larger."""
    if (path, side) not in rock_pictures:
        image = bpy.data.images.load(path)
        image.colorspace_settings.name = "Non-Color"
        image.alpha_mode = "CHANNEL_PACKED"
        if side and max(image.size) > side:
            image.scale(min(side, image.size[0]), min(side, image.size[1]))
        rock_pictures[(path, side)] = image
    return rock_pictures[(path, side)]


def rock_material(rock, work, layered=True):
    """The Blender material of a rock as its shader draws it, or of what lies under its layers (rocks.Graph)."""
    material = bpy.data.materials.new(f"rock {len(bpy.data.materials)}")
    material.use_nodes = True
    rocks.Graph(material.node_tree, rock, rock_picture, work).build(material.node_tree.nodes[PRINCIPLED], layered)
    return material


def pane_opacity(path, folder):
    """A pane of glass's opacity picture as PNG bytes: its red alone, as stored, which is all its shader reads of it."""
    red = channels(path, hardlight.SIZES[forge.GLASS_OPACITY])[..., :1]
    image = bpy.data.images.new("pane opacity", red.shape[1], red.shape[0], alpha=False)
    try:
        image.colorspace_settings.name = "Non-Color"
        image.pixels.foreach_set(numpy.concatenate([red, red, red, numpy.ones_like(red)], axis=2).ravel())
        saved = Path(folder) / f"pane-{len(list(Path(folder).iterdir()))}.png"
        image.filepath_raw, image.file_format = str(saved), "PNG"
        image.save()
        return saved.read_bytes()
    finally:
        bpy.data.images.remove(image)


def rock_bytes(what, kind, folder):
    """A rock's picture for its extension (rocks.add_rocks), as JPEG bytes: its baked weights, or one of the game's
    pictures at ROCK_LAYER at most: a control picture's roughness, occlusion and place along its colours (red, green,
    blue), or a normal picture's channels as they are (the rock's own, "own", at ROCK_OWN)."""
    if kind == "weights":
        image, made = what, False
    else:
        texels = channels(what, ROCK_OWN if kind == "own" else ROCK_LAYER)
        kept = texels[..., [forge.ROUGH_CHANNEL, forge.OCCLUSION_CHANNEL, forge.GRADIENT_CHANNEL]] if kind == "control" else texels[..., :3]
        image, made = bpy.data.images.new(f"rock {kind}", texels.shape[1], texels.shape[0], alpha=False), True
        image.colorspace_settings.name = "Non-Color"
        image.pixels.foreach_set(numpy.concatenate([kept, numpy.ones(kept.shape[:2] + (1,), dtype=numpy.float32)], axis=2).ravel())
    path = Path(folder) / f"rock-{len(list(Path(folder).iterdir()))}.jpg"
    image.filepath_raw, image.file_format = str(path), "JPEG"
    image.save(quality=forge.JPEG_QUALITY)
    if made:
        bpy.data.images.remove(image)
    return path.read_bytes()


def bake_rock(mesh, slot, rock, side):
    """A rock's pictures, baked on one of its meshes through its second coordinates: its colours, its own normals
    without its layers' (in the tangent frame of those coordinates) and, in one picture, its occlusion (red),
    roughness (green) and metal (blue, none), by the Principled input each feeds. How much of its second and third
    layer shows is baked too, and kept for the rock's extension (rocks_baked)."""
    rock_coordinates(mesh)
    rig.bake_layer(mesh.data.uv_layers, BAKE_UV)
    while len(mesh.material_slots) <= slot:
        mesh.data.materials.append(None)
    select_only(mesh)
    pictures = {}
    for layered, passes in ((True, ((COLOUR, "colour", "sRGB"), (ROUGH, "glow", "Non-Color"))), (False, ((BUMPS, "normal", "Non-Color"), (None, "glow", "Non-Color")))):
        material = rock_material(rock, side * ROCK_WORK, layered)
        for index, worn in enumerate(mesh.material_slots):
            worn.material = material if index == slot else blank
        with bakes_of(mesh, [name for _, name, _ in passes]) as bakes:
            for key, name, space in passes:
                pictures[key] = bake_pass(bakes, name, space, side, side * ROCK_WORK)
    rocks_baked.append((rock, pictures.pop(None)))
    rig.release_pictures(bpy.data.images)
    return pictures


job_path, out = sys.argv[sys.argv.index("--") + 1:][:2]
# NOSONAR below: the job file is the service's own, written for this run and given by its path
limits = forge.read_limits(Path(job_path).read_text())  # NOSONAR
# One object alone (GET /objects/...), its node's name: at the origin, no map, so no court around it
alone = forge.read_object(Path(job_path).read_text())  # NOSONAR
map_path, radius, draco = ("", float("inf"), False) if alone else forge.read_job(Path(job_path).read_text())  # NOSONAR
objects_path = Path(DATA, "forge_objects.json")
if not objects_path.is_file():
    refuse("The data folder has no forge_objects.json: it holds no Forge data.", lasting=False)

addon_utils.enable(MOD, default_set=True)
bpy.context.preferences.addons[MOD].preferences.data_folder = DATA
src = MOD + ".src"
reader = importlib.import_module(src + ".forge_level_reader")
ModelImporter = importlib.import_module(src + ".model.importer.model_importer").ModelImporter
fastmodel.install(ModelImporter, importlib.import_module(src + ".model.uv_buffer").UVBuffer, importlib.import_module(src + ".exceptions").IncorrectStrideValue)
constants = importlib.import_module(src + ".constants")
LayeredShader = importlib.import_module(src + ".material_types.layered_shader").LayeredShader
run_material = importlib.import_module(src + ".operators.material_operator").run_material
options = importlib.import_module(src + ".ui.material_options").get_material_options()

try:
    with within(forge.MAP_SECONDS):
        level = SimpleNamespace(objects=[], materials=[]) if alone else reader.get_forge_map("", "", map_path)
except TimeoutError:
    # Not the map's own for sure (a real one is read in about a second): a failure, which may be asked again
    refuse("The map file took too long to read as a Forge map.", lasting=False)
except Exception as e:  # Ekur's reader raises whatever the bytes made it trip on
    print(f"The map could not be read: {type(e).__name__}: {e}", flush=True)
    refuse("The map file could not be read as a Forge map.")
# The map's file as its own Bond, for what Ekur's reader leaves out: its materials' colours, its settings, its lights
map_base = None
# The objects a mode's own script owns (forge.mode_scripted): not placed
scripted = set()
if not alone:
    try:
        # NOSONAR below: the job's own map file, given by the service
        with open(map_path, "rb") as map_file:  # NOSONAR
            map_base = importlib.import_module(src + ".madeleine.madeleine").get_base_struct(map_file)
        # The colour each layer of the map's own materials stores (a custom colour is nowhere else): Ekur reads its index alone
        stored = map_base.get_by_id(8)
        forge.colour_layers(level.materials, forge.stored_colours(stored.get_elements() if stored else [], environment.plain))
    except Exception as e:  # the layers then keep the palette's colours, as Ekur reads them
        print(f"The map's own colours could not be read: {type(e).__name__}: {e}", flush=True)
    try:
        placed = map_base.get_by_id(3) if map_base else None
        scripted = forge.mode_scripted(placed.get_elements() if placed else [], environment.plain)
    except Exception as e:  # every object is then placed
        print(f"The map's labels could not be read: {type(e).__name__}: {e}", flush=True)
catalog = json.loads(objects_path.read_text())
definitions = forge.with_machines(catalog["objects"], forge.read_machines())
if alone:
    only = forge.alone(alone, catalog.get("root_categories"), definitions)
    if only is None:
        refuse(f"The data folder lists no {alone}.", lasting=False)
    level.objects = [only]
    forge.SMALLEST_PICTURE = forge.OBJECT_PICTURE
whole = radius == float("inf")
# Before any model is read: a map with more placed around its origin than a court may have is refused at once (the
# objects that reach in from beyond are counted as they are added, and stop the export the same way)
crowded = forge.over(limits, objects=sum(1 for item in level.objects if forge.usable(item) and forge.near(item.position, radius)), whole=whole)
if crowded:
    refuse(crowded)
for leftover in list(bpy.data.objects):
    bpy.data.objects.remove(leftover)
masters = bpy.data.collections.new("masters")
collection = bpy.data.collections.new("court")
bpy.context.scene.collection.children.link(collection)
bpy.context.scene.collection.children.link(masters)  # in the scene to be baked; only the court is selected for the export
blank = bpy.data.materials.new("blank")
blank.use_nodes = True
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 1
scene.cycles.use_denoising = False
CPUS = rig.read_cpu_limit("/sys/fs/cgroup/cpu.max")
rig.limit_threads(scene.render, CPUS)
phase("map")

materials = forge.Materials(DATA, catalog.get("root_categories"), level.materials, SimpleNamespace(
    image_mean=image_mean, new_material=new_material, new_tiled=new_tiled, tile=tile, paint=paint, areas=areas, bake=bake,
    any_region=constants.ANY_REGION, coating=None if alone else coating,  # small, so its baked picture is enough
    rock_ready=rock_ready, rock_coordinates=rock_coordinates, bake_rock=bake_rock))
court = forge.Court(DATA, definitions, SimpleNamespace(
    import_model=lambda path: ModelImporter().start_import(path, bones=False),
    new_object=bpy.data.objects.new, masters=masters, court=collection, box=box, measures=forge.load_measures(MEASURES),
    blockers=constants.BLOCKER_MATERIAL, incorrect=constants.INCORRECT_RTGOS,
    quaternion=lambda rows: Matrix(rows).to_quaternion(), moved=moved, size=size), materials,
    forge.category_models(catalog.get("root_categories"), forge.BLOCKER_CATEGORY) | (set() if alone else forge.named_models(catalog.get("root_categories"), forge.BALL)),
    marks=(forge.named_models(catalog.get("root_categories"), forge.BALL), forge.category_models(catalog.get("root_categories"), forge.SPAWN_CATEGORY)),
    scripted=scripted)
tally = court.add(level.objects, radius, limits.objects)
for placed in collection.objects if alone else ():
    placed.name = alone  # the one node a viewer looks for in the object's file
phase("import")

# Before any refusal: what was measured is kept whatever becomes of this export
unkept = forge.save_measures(MEASURES, court.measured, os.getpid())
if unkept:
    print(unkept, flush=True)
if tally.missing:
    print(f"Models missing from the data folder: {sorted(tally.missing)}", flush=True)
if tally.crowded:
    refuse(forge.over(limits, tally.objects, whole=whole, counted=False))
problem = tally.problem()
if problem:
    refuse(problem)
for line in tally.notes():
    print(line, flush=True)
# Before any picture is baked: the bake is what takes the time and the memory
pictures, pixels = (sum(counts) for counts in zip(forge.bake_plan(materials.skins.values()), forge.rock_plan(materials.stones.values())))
print(f"Pictures to bake: {pictures} pixels: {pixels}", flush=True)
for line in forge.coarsest(materials.skins.values()):
    print(line, flush=True)
problem = forge.over(limits, tally.objects, pictures, pixels, whole)
if problem:
    refuse(problem)
# The placed objects are out of the scene while the masters are baked: every bake reads the whole scene first, and a
# whole map's thousands of objects would be read again for each picture
scene.collection.children.unlink(collection)

def wear_the_rocks():
    """For a Blender file: every rock wears its layers (rocks.Graph) as they are."""
    worn = 0
    for stone in materials.stones.values():
        material = rock_material(stone.paint.rock, ROCK_LAYER)
        # What it gives off is its occlusion and roughness, for the bake to read: no light
        shader = material.node_tree.nodes[PRINCIPLED]
        for link in list(shader.inputs[EMISSION].links):
            material.node_tree.links.remove(link)
        shader.inputs[rocks.STRENGTH].default_value = 0.0
        for instance, slot in stone.instances():
            rock_coordinates(instance)
            paint(instance, slot, material)
            worn += 1
    return worn


def surroundings():
    """The environment of the level the map is made on, with the map's own settings (environment.py); None when the data
    folder has none."""
    try:
        set_by_the_map = map_base.get_by_id(1)
        return environment.with_map(environment.read_environment(DATA, set_by_the_map.get_by_id(0).get_by_id(0).value), None,
                                    environment.plain(set_by_the_map.get_by_id(39)))
    except Exception as e:  # noqa: BLE001 a file without the map's sky and sun is still the map
        print(f"No surroundings for the file: {type(e).__name__}: {e}", flush=True)
        return None


AROUND = surroundings() if forge.read_blend(Path(job_path).read_text()) else None  # NOSONAR


def glow_shown(colour):
    """A glow's colour as a Blender file has it (gamesky.for_the_view); without the level's grade no more than the file may show, in its hue."""
    if (AROUND or {}).get("display"):
        return gamesky.for_the_view(AROUND["display"], colour)
    most = max(*colour, blendfile.MOST_GLOW)
    return tuple(c * blendfile.MOST_GLOW / most for c in colour)


def the_games_own(graph, glowing, block):
    """The game's material for a graph: a Forge block's (`block`) as its own shader works it out (blocks.py), another as Ekur builds it, with
    its glow (`glowing`: blendfile.glow_in_full's groups)."""
    made_before = graph in graphs
    material = graph_material(graph)
    if made_before:
        return material
    # (one that gives off no light in the game may have a glow in its graph: forge.UNLIT)
    strength = graph.strength if graph.glow else 0.0
    coating = infinite_coating.read(material) if block else None
    if coating:
        blocks.draw(material, infinite_coating.brighter(coating, strength), bpy.data.images, infinite_coating.GRIME_UV, glow_shown)
    else:
        blendfile.glow_in_full(material.node_tree, strength, glowing)
    return material


def wear_the_games_own():
    """For a Blender file: every piece wears the material Ekur builds of the game's (graph_material) as it is.
    The GLB has pictures baked from those in their place, which lose what is fine in them."""
    worn, glowing = 0, {}
    for skin in materials.skins.values():
        for slot, painted_with in skin.paints.items():
            block = all(layer in skin.instances[0].data.uv_layers for layer in (blocks.OWN, blocks.TILES))
            material = the_games_own(painted_with.graph, glowing, block)
            for instance in skin.instances:
                # What Ekur's Forge map import has the materials read
                if "UV1" in instance.data.uv_layers:
                    instance.data.uv_layers["UV1"].active_render = True
                paint(instance, slot, material)
                worn += 1
    worn += wear_the_rocks()
    phase("materials_worn")
    return worn


BLEND = forge.read_blend(Path(job_path).read_text())  # NOSONAR
baked = wear_the_games_own() if BLEND else materials.bake()


def as_it_is(layers, shader):
    """Whether a mesh with these UV layers may keep its UV0 for a layer that reads it alone: not a pane of glass in a
    mesh whose other materials have pictures, which keeps their coordinates."""
    pictured = shader == forge.GLASS_LAYER and any(name in layers for name in (BAKE_UV, TILE_UV))
    return hardlight.UVS[0] in layers and not pictured


def hard_light_meshes(objects, lights):
    """The meshes of the placed objects that show a light bridge's layer (forge.hard_light_of), by its shader
    ({shader: names}): a light beam's and a pane of glass's mesh as it is (as_it_is); a hard light's object gets a
    mesh of its own, with the two of its scales each face spans (hardlight.face_scale) as a UV layer
    (hardlight.SCALE_UV)."""
    made = {}
    for obj in objects:
        found = [forge.hard_light_of(slot.material.name) for slot in obj.material_slots if slot.material] if obj.type == "MESH" else []
        shaders = {lights[k].shader for k in found if k is not None and k < len(lights)}
        if not shaders:
            continue
        shader = shaders.pop()
        if shader in ("lightBeam", forge.GLASS_LAYER):
            if as_it_is(obj.data.uv_layers, shader):
                made.setdefault(shader, set()).add(obj.data.name)
            continue
        if any(name not in obj.data.uv_layers for name in hardlight.UVS):
            print(f"ISR_HARD_LIGHT_NO_UV {obj.name}", flush=True)
            continue
        obj.data = obj.data.copy()
        # The scales as lengths, as the shader reads them from the object's matrix: a mirrored object's too
        mesh, scale = obj.data, tuple(abs(v) for v in obj.scale)
        per_loop = numpy.zeros((len(mesh.loops), 2), dtype=numpy.float32)
        for poly in mesh.polygons:
            per_loop[poly.loop_start:poly.loop_start + poly.loop_total] = hardlight.scale_uv(hardlight.face_scale(tuple(poly.normal), scale))
        mesh.uv_layers.new(name=hardlight.SCALE_UV, do_init=False).data.foreach_set("uv", per_loop.ravel())
        made.setdefault(shader, set()).add(mesh.name)
    return made


def coatings_worn(obj):
    """The coatings a mesh object's materials wear; none when it has no set their swatches repeat over."""
    if infinite_coating.UV not in obj.data.uv_layers:
        return []
    if BLEND:
        # The game's own material on it is read through the same two sets
        both = infinite_coating.FORGE_UV in obj.data.uv_layers
        return [slot.material for slot in obj.material_slots if both and slot.material in graphs.values()]
    worn = [infinite_coating.coating_of(slot.material.name) for slot in obj.material_slots if slot.material]
    return [COATINGS.coatings[k] for k in worn if k is not None]


def build_telescoping(objects):
    """The telescoping objects (forge.PIECES) get a mesh of their own, built as the game builds them: the corner
    pieces at the model's size, what lies between stretched (telescope.apply), and the object itself no longer
    scaled. One that wears a coating is cut where the pieces meet, its UV0 read as the game reads it on each, with
    its layer for the grime (telescope.coated; retile_scaled then leaves it alone: it has no scale). Objects of one mesh
    and one build share the new mesh. How many were built."""
    made = {}
    for obj in objects:
        axes = obj.get(forge.PIECES) if obj.type == "MESH" else None
        if axes is None:
            continue
        axes = tuple(float(value) for value in axes)
        worn = coatings_worn(obj)
        key = (obj.data.name, axes, bool(worn))
        if key not in made:
            shared = obj.data.name
            sizes = [axes[i:i + 4] for i in range(0, 12, 4)]
            if worn:
                mesh = telescope.coated(bpy, obj.data, sizes, infinite_coating.UV, infinite_coating.FORGE_UV, infinite_coating.GRIME_UV)
            else:
                mesh = obj.data.copy()
                telescope.apply(mesh, sizes)
            made[key] = mesh
            if shared in coated_meshes:
                coated_meshes.add(mesh.name)  # its layers are kept as the shared mesh's are
        obj.data = made[key]
        obj.scale = (1.0, 1.0, 1.0)
        del obj[forge.PIECES]
    return len(made)


def retile_scaled(objects):
    """The scaled objects that wear a coating get a mesh made for their size, its UV0 stretched as their scales stretch each
    face (retile.retiled), as the game's shader reads it: a scaled block's swatches repeat by the block's size (the court's
    floor: square panels an engine unit a side), where a mesh scaled as it is carries them along. Its other layers (UV1, the bake's)
    stay as they are: the pictures they read unwrap the object whatever its size. It gets a layer of UV1
    stretched so too (retile.grimed): the game reads a coating's grime through that, and the replay reads off it how much
    each face is stretched, which the game's frame for the swatches' normals takes no part of (exact: pixel shader
    1172209746 makes it from UV0 as the mesh has it). Objects of one mesh and one size share the new mesh: a map is
    built of the same few blocks, and one of 5,000 pieces has about 800 sizes of them. How many objects got one, and
    how many were made."""
    count, made = 0, {}
    for obj in objects:
        worn = coatings_worn(obj) if obj.type == "MESH" and retile.scaled(obj.scale) else []
        if not worn:
            continue
        shared = obj.data.name
        key = shared, retile.size_of(obj.scale)
        if key not in made:
            mesh = made[key] = obj.data.copy()
            retile.apply(mesh, infinite_coating.UV, tuple(obj.scale), infinite_coating.FORGE_UV, infinite_coating.GRIME_UV,
                         [retile.option(own.name if own else None) for own in mesh.materials])
            if shared in coated_meshes:
                coated_meshes.add(mesh.name)  # its layers are kept as the shared mesh's are
        obj.data = made[key]
        count += 1
    return count, len(made)


# Before the telescoping objects are built, which takes how from them: their shadow meshes are built the same way
built = {obj.name: [tuple(obj[forge.PIECES][i:i + 4]) for i in range(0, 12, 4)] for obj in collection.all_objects if forge.PIECES in obj}
print(f"ISR_COURT_TELESCOPING {build_telescoping(list(collection.all_objects))}", flush=True)
print("ISR_COURT_RETILED {} meshes {}".format(*retile_scaled(list(collection.all_objects))), flush=True)
lit_meshes = hard_light_meshes(list(collection.all_objects), list(materials.hard_lights))
hard_meshes = set().union(*lit_meshes.values()) if lit_meshes else set()
if BLEND:
    # A mesh built anew (build_telescoping) has its first set as the one that is read
    for obj in collection.all_objects:
        if obj.type == "MESH" and "UV1" in obj.data.uv_layers:
            obj.data.uv_layers["UV1"].active_render = True
for mesh in () if BLEND else bpy.data.meshes:  # (a Blender file's materials read the game's own sets)
    if mesh.name in lit_meshes.get("hardLight", ()):
        # A hard light's panel keeps its own two sets and the scales, which the extension is read through
        rig.keep_only_uv(mesh.uv_layers, hardlight.UVS[0], also=(hardlight.UVS[1], hardlight.SCALE_UV))
        continue
    if any(mesh.name in lit_meshes.get(shader, ()) for shader in ("lightBeam", forge.GLASS_LAYER)):
        rig.keep_only_uv(mesh.uv_layers, hardlight.UVS[0])
        continue
    # The file carries one set of texture coordinates: the bake's or the tiles', and none for a mesh of flat colours
    kept = next((name for name in (BAKE_UV, TILE_UV) if name in mesh.uv_layers), None)
    if kept:
        # A baked rock keeps the game's first set beside the bake's (its second): its layers repeat over either
        also = (*COATING_UVS, infinite_coating.GRIME_UV) if kept == BAKE_UV and mesh.name in coated_meshes else ROCK_UVS[0] if mesh.name in rock_meshes else None
        rig.keep_only_uv(mesh.uv_layers, kept, also=also)
    else:
        while mesh.uv_layers:
            mesh.uv_layers.remove(mesh.uv_layers[0])
phase("materials")

scene.collection.children.link(collection)
root = bpy.data.objects.new("court", None)
root.matrix_world = Matrix(forge.ROOT).to_4x4()
court.root_all(root)
bpy.context.view_layer.update()
casters, shaded = shadowmeshes.gather(((obj, built.get(obj.name)) for obj in collection.all_objects if obj.type == "MESH"),
                                      lambda model: shadowmeshes.load(DATA, model), (forge.SHADOW_MODEL, forge.SHADOW_PART, forge.CASTS))
print(f"ISR_COURT_SHADOW_MESHES {len(casters.meshes)} places {sum(map(len, casters.places))} triangles {casters.triangles()} seen meshes {len(shaded)}", flush=True)
for candidate in bpy.data.objects:
    candidate.select_set(candidate.name in collection.objects)
phase("scene")

# The export holds the whole map's meshes: neither the game's pictures nor what baked them is needed beside them
if not BLEND:
    rig.release_pictures(bpy.data.images, 0)
    gpubake.finish(bpy, graphs.values())
    graphs.clear()
# Told of the map while it is still in memory
report = ["ISR_COURT_BAKED " + json.dumps(forge.picture_counts(forge.picture_size(skin.area, forge.nearest(skin.instances)) for skin in forge.baked_skins(materials.skins.values()))),
          *materials.notes(), *materials.report(), f"Materials: {len(materials.made)} baked: {baked}",
          f"ISR_COURT_PIECES reused {PIECES.reused} made {PIECES.made}", tally.everything(), tally.summary()]


def cloud_picture(around):
    """The settings of the level's cloud shadows and their picture (sunlight.py); None for a level without."""
    clouds = around.get("cloudShadows")
    return (clouds, boards.picture(bpy, clouds["pictures"][clouds["cascades"][0]["picture"]])) if sunlight.readable(clouds) else None


def baked_light(shaders, around):
    """Gives a Blender file's surfaces the light of the map's own light probes (probelight.py), where the job has them. How many."""
    path = forge.read_light_probes(Path(job_path).read_text())  # NOSONAR
    if not path or not gamesky.sky_light(around):
        return 0
    try:
        placed = map_base.get_by_id(3)
        volumes = reflections.reflection_volumes(level.objects, reflections.boundaries(placed.get_elements() if placed else [], environment.plain),
                                                 forge.to_viewer, forge.usable)
        return probelight.light_up(bpy, shaders, probelight.region(Path(path)), around, volumes, blendfile.BAKED_HAZE_REACH, cloud_picture(around))  # NOSONAR
    except (OSError, ValueError) as e:
        print(f"No baked light in the file: {type(e).__name__}: {e}", flush=True)
        return 0


if BLEND:
    # The see-through walls as the game's shaders draw them (walls.py)
    lights_worn = list(materials.hard_lights)
    print(f"ISR_BLEND_WALLS {walls.draw_all(bpy, lights_worn, forge.hard_light_of, forge.GLASS_LAYER)}", flush=True)
    walls.in_order([obj for obj in collection.all_objects if obj.type == "MESH"], walls.layers(lights_worn, forge.hard_light_of), forge.GLASS_LAYER)
    for name in materials.waters:
        blendfile.see_into(bpy.data.materials[name], materials.waters[name].values)
        moving.waves(bpy.data.materials[name], materials.waters[name].values)
    for obj in list(collection.all_objects):
        # The light goes through the water and the see-through walls, as in the game
        if any(slot.material and (slot.material.name in materials.waters or forge.hard_light_of(slot.material.name) is not None) for slot in obj.material_slots):
            obj.visible_shadow = False
    around = AROUND
    try:
        listed = map_base.get_by_id(3)
        flags = banners.placed(level.objects, banners.teams_of(listed.get_elements() if listed else [], environment.plain), forge.to_viewer, forge.usable)
        dark = boards.hide(collection.all_objects, boards.unlit(scoreboard.read(scoreboard.graph_texts(environment.plain(map_base.get_by_id(7))))))
        print(f"ISR_BLEND_BOARDS banners {boards.add_banners(bpy, collection, (around or {}).get('teamBanner'), flags)} unlit {dark}", flush=True)
        played = effects.placed(level.objects, effects.settings_of(listed.get_elements() if listed else [], environment.plain), forge.to_viewer, forge.usable)
        faded = gamesky.haze(around, [moving.AWAY])
        streams = moving.add_streams(bpy, collection, around, played, lambda uri, plain: boards.picture(bpy, uri, plain), float(faded[1].mean()) if faded else 1.0)
        print(f"ISR_BLEND_STREAMS {streams}", flush=True)
    except Exception as e:  # noqa: BLE001 a file without its scoreboard's picture or its waterfall is still the map
        print(f"No scoreboard or waterfall for the file: {type(e).__name__}: {e}", flush=True)
    pieces = {slot.material.name: slot.material for obj in collection.all_objects for slot in obj.material_slots
              if slot.material and slot.material.node_tree and forge.hard_light_of(slot.material.name) is None}
    blendfile.with_layer({obj.data for obj in collection.all_objects if obj.type == "MESH"}, infinite_coating.GRIME_UV, infinite_coating.FORGE_UV)
    print(f"ISR_BLEND_LEAVES {blendfile.through_leaves(pieces.values())}", flush=True)
    lit = baked_light(rig._principled([m.node_tree for m in pieces.values()]), around)
    print(f"ISR_BLEND_BAKED_LIGHT {lit}", flush=True)
    reach = blendfile.BAKED_HAZE_REACH if lit else blendfile.HAZE_REACH
    hazy = blendfile.haze_of(around, reach), reach, gamesky.haze_ways(around) if lit else None
    print(f"ISR_BLEND_HAZE {blendfile.in_the_haze(bpy, rig._principled([m.node_tree for m in pieces.values()]), *hazy)}", flush=True)
    blendfile.save(bpy, scene, collection, out, around, Vector, baked=lit > 0)
    phase("export")
    for line in filter(None, report):
        print(line, flush=True)
    sys.exit(0)
bpy.ops.export_scene.gltf(**forge.export_options(out, draco))
if picture_curves.unknown:
    print(f"ISR_COURT_CURVE_UNKNOWN {len(picture_curves.unknown)}: {sorted(picture_curves.unknown)[:10]}", flush=True)
if COATINGS.coatings:
    # Every coated mesh keeps UV0, UV1 and the bake's layer, in that order: each is the same TEXCOORD set in all of them
    # (and a scaled one its grime's after them)
    coated = [mesh for mesh in bpy.data.meshes if mesh.name in coated_meshes]
    sizes = infinite_coating.SIZES["court"]
    # The pictures are scaled in a folder of their own, gone after: never beside the job's file, in the cache
    with tempfile.TemporaryDirectory(prefix="isr-coating-") as folder:
        # NOSONAR below: the export's own output path, given by the service, which the exporter just wrote
        glbfile.edit(out, lambda data, chunks, glb: infinite_coating.add_coatings(  # NOSONAR
            data, COATINGS.coatings, infinite_coating.place(coated, infinite_coating.FORGE_UV),  # NOSONAR
            lambda name, k: rig.coating_picture(bpy, name, sizes[k], folder, k in infinite_coating.COURT_JPEG_KINDS,
                                                picture_curves.srgb(name)),
            rig._Embedder, chunks, glb, swatch_set=infinite_coating.place(coated, infinite_coating.UV),
            grime_set=infinite_coating.place(coated, infinite_coating.GRIME_UV), once=COATINGS.once))
    print(f"ISR_COURT_COATINGS {len(COATINGS.coatings)} meshes {len(coated)}", flush=True)
if hard_meshes:
    of = lambda shader: [mesh for mesh in bpy.data.meshes if mesh.name in lit_meshes.get(shader, ())]
    try:
        # The sets each shader's material is read through: a beam has UV0 alone, which stands for all three
        sets = {"hardLight": [infinite_coating.place(of("hardLight"), name) for name in (*hardlight.UVS, hardlight.SCALE_UV)],
                **{shader: [infinite_coating.place(of(shader), hardlight.UVS[0])] * 3 for shader in ("lightBeam", forge.GLASS_LAYER)}}
    except ValueError as e:
        print(f"ISR_HARD_LIGHT_SETS {e}", flush=True)
        sets = None
    with tempfile.TemporaryDirectory(prefix="isr-hardlight-") as folder:
        # NOSONAR below: the export's own output path, given by the service, which the exporter just wrote
        glbfile.edit(out, lambda data, chunks, glb: hardlight.add_hard_lights(  # NOSONAR
            data, list(materials.hard_lights), sets,  # NOSONAR
            lambda path, slot: pane_opacity(path, folder) if slot == forge.GLASS_OPACITY else rig.scaled_picture(bpy, path, hardlight.SIZES[slot], folder),
            rig._Embedder, chunks, glb))
    print(f"ISR_COURT_HARD_LIGHTS {len(materials.hard_lights)} meshes {len(hard_meshes)} sets {sets}", flush=True)
if rocks_baked:
    stones = [mesh for mesh in bpy.data.meshes if mesh.name in rock_meshes]
    with tempfile.TemporaryDirectory(prefix="isr-rock-") as folder:
        # NOSONAR below: the export's own output path, given by the service, which the exporter just wrote
        glbfile.edit(out, lambda data, chunks, glb: rocks.add_rocks(  # NOSONAR
            data, rocks_baked, [infinite_coating.place(stones, name) for name in (ROCK_UVS[0], BAKE_UV)],  # NOSONAR
            lambda what, kind: rock_bytes(what, kind, folder), rig._Embedder, chunks, glb))
    print(f"ISR_COURT_ROCKS {len(rocks_baked)} meshes {len(stones)}", flush=True)


def add_light_probes(environment_of, document, binary):
    """The map's baked light probes (lightprobes.py), of those that a surface of the exported court can read, into its
    environment. Without them, or with a file that is not as it should be, the court has none."""
    path = forge.read_light_probes(Path(job_path).read_text())  # NOSONAR
    if not path:
        return
    try:
        box = lightprobes.region(lightprobes.unpack(Path(path).read_bytes()))  # NOSONAR
        # A compressed mesh cannot be read here: every probe stays
        read = None
        if not draco:
            with glbfile.mapped(binary) as data:
                read = lightprobes.reached(document, data, box, numpy.array(forge.from_viewer()))
        environment_of["lightProbes"] = lightprobes.packed(box, read)
        print(f"ISR_COURT_LIGHT_PROBES {len(box['sky'])} read {len(box['sky']) if read is None else int(read.sum())}", flush=True)
    except (OSError, ValueError) as e:
        print(f"No light probes in the file: {type(e).__name__}: {e}", flush=True)


sky = None
if not alone:
    try:
        # the level the map is made on and its light probes' spacing: a map without an environment in the data folder has none in its file
        base = map_base
        settings = base.get_by_id(1)
        kept = settings.get_by_id(0).get_by_id(0)
        spacing = settings.get_by_id(46)
        sky = environment.with_map(environment.read_environment(DATA, kept.value), spacing.value if spacing else None,
                                   environment.plain(settings.get_by_id(39)))
        if sky:
            # Where the map's Forge beacons shoot their beams from (the level's environment says how they look)
            sky["beacons"] = beams.beacons(level.objects, forge.to_viewer, forge.usable)
            # The lights the map places, with their settings as its file has them (Ekur reads no light settings)
            placed = base.get_by_id(3)
            sky["lights"] = lights.forge_lights(level.objects, lights.settings_of(placed.get_elements() if placed else [], environment.plain),
                                                forge.to_viewer, forge.usable)
            print(f"ISR_COURT_LIGHTS {len(sky['lights'])}", flush=True)
            # The map's effect objects (its waterfall): where each plays, its scale and colours
            sky["placedEffects"] = effects.placed(level.objects, effects.settings_of(placed.get_elements() if placed else [], environment.plain),
                                                  forge.to_viewer, forge.usable)
            print(f"ISR_COURT_EFFECTS {len(sky['placedEffects'])}", flush=True)
            # The map's team banners: where each one's effect stands (its colour and emblem, no part of its model) and its team
            sky["teamBanners"] = banners.placed(level.objects, banners.teams_of(placed.get_elements() if placed else [], environment.plain),
                                                forge.to_viewer, forge.usable)
            print(f"ISR_COURT_BANNERS {len(sky['teamBanners'])}", flush=True)
            # The map's Reflection Volumes: where each one's cubemap is made, and its box
            sky["reflectionVolumes"] = reflections.reflection_volumes(
                level.objects, reflections.boundaries(placed.get_elements() if placed else [], environment.plain), forge.to_viewer, forge.usable)
            print(f"ISR_COURT_REFLECTION_VOLUMES {len(sky['reflectionVolumes'])}", flush=True)
            # The map's scoreboard: which of its objects (the nodes named "... @<place in the map's list>") its own script
            # shows for each team's score; a map whose scripts show no score has none
            board = scoreboard.read(scoreboard.graph_texts(environment.plain(base.get_by_id(7))))
            if board:
                sky["scoreboard"] = board
            print(f"ISR_COURT_SCOREBOARD {len(board['teams']) if board else 0}", flush=True)
            # The map's water as its shader draws it (water.py), for a viewer that draws it per pixel
            water.add(sky, materials.waters, lambda path, size, folder: rig.scaled_picture(bpy, path, size, folder))
            # NOSONAR below: the export's own output path, given by the service
            document, binary = glbfile.chunks(out)  # NOSONAR
            add_light_probes(sky, document, binary)
            if casters.meshes:
                # What casts the court's shadows in the game (shadowmeshes.py), and which meshes a viewer then lets cast none
                sky["shadowMeshes"] = casters.entry()
                shadowmeshes.mark(document, shaded)
            environment.put_extras(document, {"environment": sky})
            glbfile.write(out, document, binary)  # NOSONAR
    except Exception as e:  # the environment is a nicety: a court without it is still a court
        print(f"No environment in the file: {type(e).__name__}: {e}", flush=True)
print("Environment: " + ("sun " + str(sky["sun"]["direction"]) if sky and "sun" in sky else "none"), flush=True)
phase("export")
OPTIMIZE = Path(__file__).resolve().parent / "optimize" / "court.mjs"
NODE = os.environ.get("ISR_NODE", "node")
target, phone = out + ".optimized", post.phone_path(out)
if not alone:
    print("ISR_COURT_CENTRE %.2f %.2f" % forge.ground_of(court.centre), flush=True)
# The file is whole, and Blender has no more to do: what makes it lighter takes its place, with the memory it had
lighter.take_over({
    "path": out, "target": target, "phone": phone, "cpus": CPUS, "report": report,
    "command": None if alone else [str(part) for part in forge.optimize_command(NODE, OPTIMIZE, out, target, forge.ground_of(court.centre), phone)],
    "skip": "the meshes are Draco-compressed already" if draco else None,
}, scratch=bpy.app.tempdir)
