"""Baking and picturing on a graphics card, or on the CPU: the one switch for both (`ISR_DEVICE`: auto, gpu or cpu).

Cycles bakes on the CPU: Blender's own GPU support for it asks for a compute driver that a machine's graphics device alone
does not give. Eevee draws with the ordinary graphics driver, so on a GPU a bake is a picture: the mesh laid out flat by
the unwrap it is baked into, seen from straight above by an orthographic camera, with nothing in the scene to light it. What
is seen is then what its materials give off, texel for pixel.

A material whose value depends on more than its texture coordinates (the surface's direction, its place, what is seen
through it) would come out different laid out flat: such a pass is baked by Cycles, whatever the switch (`flat`). So is a
normal pass, which is the surface's direction.
"""
import glob
import os
import tempfile
from pathlib import Path

import numpy

import rig
import telemetry

AUTO, GPU, CPU = "auto", "gpu", "cpu"
# Drawn by the processor all the same: no faster than Cycles
SOFTWARE = ("llvmpipe", "softpipe", "swrast", "software")
# What a node reads besides texture coordinates and pictures
SHAPED = {"NEW_GEOMETRY", "TANGENT", "OBJECT_INFO", "FRESNEL", "LAYER_WEIGHT", "VECT_TRANSFORM", "AMBIENT_OCCLUSION", "BEVEL", "NORMAL_MAP", "BUMP",
          "CAMERA", "LIGHT_PATH", "HAIR_INFO", "PARTICLE_INFO", "WIREFRAME", "ATTRIBUTE", "VERTEX_COLOR", "DISPLACEMENT", "VECTOR_DISPLACEMENT"}
# A material is drawn by what its Principled BSDFs are given: one that has a shader of another kind is not
SHADERS = {"EMISSION", "SUBSURFACE_SCATTERING", "HOLDOUT", "EEVEE_SPECULAR", "ADD_SHADER", "MIX_SHADER", "BACKGROUND", "PRINCIPLED_VOLUME"}
# A Principled BSDF's layers over its emission: they dim it by the angle it is seen at
OVER = ("Coat Weight", "Sheen Weight")
EMISSION, STRENGTH = "Emission Color", "Emission Strength"


class Unsupported(Exception):
    """This pass cannot be drawn on the GPU as Cycles bakes it."""


def wanted(value):
    """The switch's value: auto when it is empty, an error when it is no such thing."""
    value = (value or AUTO).strip().lower()
    if value not in (AUTO, GPU, CPU):
        raise ValueError(f"ISR_DEVICE is {value!r}: auto, gpu or cpu")
    return value


def is_software(renderer):
    return not renderer or any(name in renderer.lower() for name in SOFTWARE)


def choose(value, nodes, renderer):
    """The device to use, gpu or cpu. `nodes` are the machine's graphics devices this process may open; `renderer` gives
    the driver's name, asked only when there is a device. The switch at `gpu` is an error without one."""
    value = wanted(value)
    if value == CPU:
        return CPU
    name = renderer() if nodes else ""
    if not is_software(name):
        return GPU
    if value == GPU:
        raise RuntimeError(f"ISR_DEVICE is gpu, but there is no graphics card to draw with ({name or 'no device'})")
    return CPU


def _renderer():
    """The driver's name. In the background Blender starts it with the first picture it draws: a small empty one."""
    import bpy
    import gpu
    bpy.ops.render.render(scene=_stage(bpy, 8).name)
    return gpu.platform.renderer_get()


_chosen = None


def device():
    """The device of this run (choose), looked up once and told in the log."""
    global _chosen
    if _chosen is None:
        nodes = [path for path in glob.glob("/dev/dri/renderD*") if os.access(path, os.R_OK | os.W_OK)]
        if nodes and wanted(os.environ.get("ISR_DEVICE")) != CPU:
            # Said before the driver starts: should it take Blender down, the service makes this run again on the CPU
            print("ISR_GPU starting", flush=True)
        try:
            _chosen = choose(os.environ.get("ISR_DEVICE"), nodes, _renderer)
        except Exception as e:  # noqa: BLE001 - a driver that will not start is no reason to make nothing
            if wanted(os.environ.get("ISR_DEVICE")) == GPU:
                raise
            print("ISR_GPU_UNAVAILABLE", e, flush=True)
            _chosen = CPU
        print("ISR_DEVICE", _chosen, flush=True)
    return _chosen


def _links_into(tree, node, sockets=None):
    """The nodes that feed `node` (through the inputs named, or all of them)."""
    return [link.from_node for link in tree.links if link.to_node == node and (sockets is None or link.to_socket.name in sockets)]


def _trees(tree, found=None):
    """A tree and the groups in it, each once, with the places each group is used at: [(tree, [(outer tree, node)])]."""
    found = {} if found is None else found
    if id(tree) not in found:
        found[id(tree)] = (tree, [])
        for node in tree.nodes:
            if node.type == "GROUP" and getattr(node, "node_tree", None) is not None:
                _trees(node.node_tree, found)
                found[id(node.node_tree)][1].append((tree, node))
    return found


def flat(tree, sockets):
    """Whether what these inputs of a tree's Principled BSDFs are given depends on texture coordinates and pictures alone,
    and no other shader has a part in it. A group is taken as a whole: whatever feeds it, or any of its outputs, counts."""
    trees = _trees(tree)
    nodes = [(inner, node) for inner, _ in trees.values() for node in inner.nodes]
    if any(_another_shader(node) or _dimmed(inner, node) for inner, node in nodes):
        return False
    left = [(inner, fed) for inner, node in nodes if node.type == "BSDF_PRINCIPLED" for fed in _links_into(inner, node, sockets)]
    seen = set()
    while left:
        inner, node = left.pop()
        if (id(inner), node.name) in seen:
            continue
        seen.add((id(inner), node.name))
        if _reads_shape(inner, node):
            return False
        left += _feeding(trees, inner, node)
    return True


def _another_shader(node):
    return node.type in SHADERS or (node.type.startswith("BSDF_") and node.type != "BSDF_PRINCIPLED")


def _dimmed(tree, node):
    """Whether a node is a Principled BSDF with a layer over its emission (OVER)."""
    if node.type != "BSDF_PRINCIPLED":
        return False
    return any(link.to_node == node and link.to_socket.name in OVER for link in tree.links) or any(node.inputs[name].default_value for name in OVER if name in node.inputs)


def _reads_shape(tree, node):
    if node.type == "TEX_COORD":
        return any(link.from_node == node and link.from_socket.name != "UV" for link in tree.links)
    return node.type in SHAPED


def _feeding(trees, tree, node):
    """What a node's value comes from: what is linked into it, for a group what its own output is given, and for a
    group's input what the group is given wherever it is used."""
    into = [(tree, fed) for fed in _links_into(tree, node)]
    if node.type == "GROUP" and getattr(node, "node_tree", None) is not None:
        into += [(node.node_tree, end) for end in node.node_tree.nodes if end.type == "GROUP_OUTPUT"]
    if node.type == "GROUP_INPUT":
        into += [(outer, fed) for outer, use in trees[id(tree)][1] for fed in _links_into(outer, use)]
    return into


# What Cycles' margin ("extend") weighs a texel's neighbours by: those beside it twice those at its corners
BESIDE = ((-1, 0), (1, 0), (0, -1), (0, 1))
CORNERS = ((-1, -1), (-1, 1), (1, -1), (1, 1))


def _neighbours(at, rows, columns, step):
    """The texels one step from those at `at` (their places in the picture, row by row), and which lie inside it."""
    y, x = numpy.divmod(at, columns)
    y, x = y + step[0], x + step[1]
    inside = (y >= 0) & (y < rows) & (x >= 0) & (x < columns)
    return numpy.where(inside, y * columns + x, 0), inside


def _rim(covered):
    """The covered texels with an uncovered one beside them."""
    inner = numpy.zeros_like(covered)
    inner[1:-1, 1:-1] = covered[1:-1, 1:-1] & covered[:-2, 1:-1] & covered[2:, 1:-1] & covered[1:-1, :-2] & covered[1:-1, 2:]
    return numpy.flatnonzero(covered & ~inner)


def _margin(covered, margin):
    """How the islands of a picture grow by `margin` texels: for each round, the texels filled and, for each neighbour they
    have, (which of them have it, its place, how much it weighs); and what each one's weights come to."""
    rows, columns = covered.shape
    has = covered.ravel().copy()
    rounds = []
    # Only what lies beside an island is looked at: the rims, not the whole picture
    edge = _rim(covered)
    for _ in range(margin):
        found = []
        for step in BESIDE:
            at, inside = _neighbours(edge, rows, columns, step)
            found.append(at[inside & ~has[at]])
        fresh = numpy.unique(numpy.concatenate(found))
        if not fresh.size:
            break
        weight, given = numpy.zeros(fresh.size, dtype=numpy.float32), []
        for steps, share in ((BESIDE, 2.0), (CORNERS, 1.0)):
            for step in steps:
                at, inside = _neighbours(fresh, rows, columns, step)
                use = numpy.flatnonzero(inside & has[at])
                given.append((use, at[use], share))
                weight[use] += share
        rounds.append((fresh, given, weight[:, None]))
        has[fresh] = True
        edge = fresh
    return rounds


_last_margin = None


def _margin_of(covered, margin):
    """_margin, kept from the bake before: a piece's passes all cover the same texels."""
    global _last_margin
    if _last_margin is None or _last_margin[1] != margin or not numpy.array_equal(_last_margin[0], covered):
        _last_margin = (covered.copy(), margin, _margin(covered, margin))
    return _last_margin[2]


def grown(pixels, covered, margin):
    """The islands of a baked picture grown by `margin` texels into what no island covers, as Cycles' own margin: in each
    round, every empty texel beside a filled one gets its neighbours' mean. `pixels` (rows, columns, channels) is changed."""
    texels = pixels.reshape(covered.size, -1)
    for fresh, given, weight in _margin_of(covered, margin):
        total = numpy.zeros((fresh.size, texels.shape[1]), dtype=numpy.float32)
        for use, at, share in given:
            total[use] += share * texels[at]
        texels[fresh] = total / weight
    return pixels


def is_broken(pixels, covered):
    """Whether a share of what was drawn is the magenta Eevee paints a material it could not make (too many pictures for the
    driver)."""
    wrong = covered & (pixels[..., 0] > 0.999) & (pixels[..., 1] < 0.001) & (pixels[..., 2] > 0.999)
    return numpy.count_nonzero(wrong) > 0.001 * numpy.count_nonzero(covered)


def flat_mesh(bpy, data, layer):
    """A mesh of `data`'s triangles laid out by its UV layer `layer`, with all its UV layers and its faces' materials."""
    data.calc_loop_triangles()
    count = len(data.loop_triangles)
    if not count:
        raise Unsupported("a mesh without faces")
    loops, faces = numpy.empty(count * 3, dtype=numpy.int32), numpy.empty(count, dtype=numpy.int32)
    data.loop_triangles.foreach_get("loops", loops)
    data.loop_triangles.foreach_get("polygon_index", faces)
    worn = numpy.empty(len(data.polygons), dtype=numpy.int32)
    data.polygons.foreach_get("material_index", worn)
    made = bpy.data.meshes.new("gpu-bake")
    made.vertices.add(count * 3)
    made.loops.add(count * 3)
    made.polygons.add(count)
    made.loops.foreach_set("vertex_index", numpy.arange(count * 3, dtype=numpy.int32))
    made.polygons.foreach_set("loop_start", numpy.arange(0, count * 3, 3, dtype=numpy.int32))
    made.polygons.foreach_set("material_index", worn[faces])
    render = next((x.name for x in data.uv_layers if x.active_render), None)
    for name in [x.name for x in data.uv_layers if not x.name.startswith(".")]:
        uv = numpy.empty(len(data.loops) * 2, dtype=numpy.float32)
        data.uv_layers[name].data.foreach_get("uv", uv)
        uv = uv.reshape(-1, 2)[loops]
        made.uv_layers.new(name=name, do_init=False).data.foreach_set("uv", uv.ravel())
        if name == layer:
            made.vertices.foreach_set("co", numpy.column_stack([uv, numpy.zeros(len(uv), dtype=numpy.float32)]).astype(numpy.float32).ravel())
    if render in made.uv_layers:
        made.uv_layers[render].active_render = True
    made.update(calc_edges=True)
    return made


def _stage(bpy, side):
    """The empty scene a bake is drawn in: a camera over the unit square, no light and a black world."""
    scene = bpy.data.scenes.get("gpu-bake")
    if scene is None:
        scene = bpy.data.scenes.new("gpu-bake")
        camera = bpy.data.objects.new("gpu-bake", bpy.data.cameras.new("gpu-bake"))
        camera.data.type, camera.data.ortho_scale = "ORTHO", 1.0
        camera.location = (0.5, 0.5, 1.0)
        scene.collection.objects.link(camera)
        scene.camera = camera
        world = bpy.data.worlds.new("gpu-bake")
        world.use_nodes = True
        world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.0
        scene.world = world
        scene.render.engine = eevee(bpy)
        # One sample in the middle of each texel, as a bake reads it
        scene.eevee.taa_render_samples = 1
        scene.render.filter_size = 0.0
        scene.render.film_transparent = True
        scene.render.resolution_percentage = 100
        scene.render.use_file_extension = False
        # Bytes, as the picture baked into keeps them, uncompressed and without noise laid over them
        scene.render.image_settings.file_format, scene.render.image_settings.color_mode = "TARGA_RAW", "RGBA"
        scene.render.dither_intensity = 0.0
        scene.view_settings.look = "None"
    scene.render.resolution_x = scene.render.resolution_y = side
    return scene


def eevee(bpy):
    """Eevee's name in this Blender."""
    engines = [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
    return "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in engines else "BLENDER_EEVEE"


def bake_emission(bpy, obj, image, margin, timed):
    """What `obj`'s materials give off, drawn on the GPU into `image` through its active UV layer."""
    side = image.size[0]
    with timed.part("mesh"):
        scene = _stage(bpy, side)
        mesh = flat_mesh(bpy, obj.data, obj.data.uv_layers.active.name)
    stand = bpy.data.objects.new("gpu-bake", mesh)
    for slot in obj.material_slots:
        mesh.materials.append(slot.material)
    scene.collection.objects.link(stand)
    # Stored as the picture stores its colours, by the renderer rather than texel by texel here
    scene.view_settings.view_transform = "Standard" if image.colorspace_settings.name == "sRGB" else "Raw"
    handle, path = tempfile.mkstemp(suffix=".tga")
    os.close(handle)
    drawn = None
    try:
        scene.render.filepath = path
        # The driver makes the materials' shaders in this, the first time it draws them
        with timed.part("draw"):
            bpy.ops.render.render(write_still=True, scene=scene.name)
        with timed.part("read"):
            drawn = bpy.data.images.load(path, check_existing=False)
            pixels = numpy.empty(side * side * 4, dtype=numpy.float32)
            drawn.pixels.foreach_get(pixels)
        pixels = pixels.reshape(side, side, 4)
        covered = pixels[..., 3] > 0.5
        if is_broken(pixels, covered):
            raise Unsupported("the driver could not make a material")
        with timed.part("margin"):
            grown(pixels, covered, margin)
        with timed.part("store"):
            pixels[..., 3] = 1.0
            image.pixels.foreach_set(pixels.ravel())
            image.update()
    finally:
        bpy.data.objects.remove(stand)
        bpy.data.meshes.remove(mesh)
        if drawn is not None:
            bpy.data.images.remove(drawn)
        Path(path).unlink(missing_ok=True)


# What is baked of a material: Blender's own pass of it, what the CPU's bake needs done to its trees first, and the
# inputs of a Principled BSDF the GPU draws it from (none: Cycles alone does it, as the surface's direction)
PASSES = {
    # The colour pass of a metal is black: its base colour is baked with metal off
    "colour": ("DIFFUSE", rig.metal_off, ("Base Color", "Alpha", "Specular IOR Level")),
    "rough": ("ROUGHNESS", None, ("Roughness",)),
    "metal": ("EMIT", rig.metallic_as_emission, ("Metallic", "Alpha")),
    "surface": ("EMIT", rig.surface_as_emission, ("Roughness", "Metallic", "Alpha")),
    "glow": ("EMIT", None, (EMISSION, STRENGTH, "Alpha")),
    "normal": ("NORMAL", None, None),
}
# The largest side at which a decal (something that lets what is behind it show) is left to Cycles: drawn this small, the
# card smooths its edges into brighter ones
SMALL_DECAL = 128


class Bakes:
    """The bakes of one piece, `obj`, whose materials' trees are `trees`, for the passes `names` (PASSES): used as a context,
    which puts the materials back. Each pass is drawn on the GPU when there is one and it would come out the same, and baked
    by Cycles otherwise. `draw` stands in for the GPU's part in a test."""

    def __init__(self, bpy, obj, trees, names, draw=bake_emission):
        self.bpy, self.obj, self.trees, self.draw = bpy, obj, trees, draw
        self.shown, self.names, self.decal = None, [], False
        if device() != GPU:
            return
        if any(slot.material is None for slot in obj.material_slots) or any(modifier.type != "ARMATURE" for modifier in obj.modifiers):
            _tell("all", "a mesh that is changed, or has no material")
            return
        for name in names:
            if PASSES[name][2] and all(flat(tree, PASSES[name][2]) for tree in trees):
                self.names.append(name)
            elif PASSES[name][2]:
                _tell(name, "a material that reads more than its texture coordinates, or of another shader")
        self.decal = any(rig.see_through(tree) for tree in trees)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._back()

    def _back(self):
        if self.shown is not None:
            self.shown.back()
            self.shown = None

    def bake(self, name, image, margin):
        """One pass into `image`, which the materials' active nodes show. Gives the device that baked it."""
        timed = telemetry.Bake()
        kind, side = PASSES[name][0], image.size[0]
        if name in self.names and not (self.decal and side <= SMALL_DECAL):
            try:
                with timed.part("wire"):
                    self.shown = self.shown or rig.Shown(self.trees, self.names)
                    self.shown.show(name)
                self.draw(self.bpy, self.obj, image, margin, timed)
                timed.tell(GPU, kind, side)
                return GPU
            except Unsupported as e:
                _tell(name, e)
            except (RuntimeError, MemoryError) as e:
                print("ISR_GPU_BAKE_FAILED", self.obj.name, e, flush=True)
        if name != "normal":
            # (what a surface's direction is made of is not touched)
            self._back()
        change = PASSES[name][1]
        restore = change(self.trees) if change else None
        try:
            # No pass reads another object
            rig.bake_alone(self.bpy.data.objects, self.obj, lambda: self.bpy.ops.object.bake(
                type=kind, margin=margin, margin_type="EXTEND", **({"pass_filter": {"COLOR"}} if kind == "DIFFUSE" else {})))
        finally:
            if restore:
                restore()
        timed.tell(CPU, kind, side)
        return CPU


_told = set()


def _tell(name, why):
    """Says once a run why a pass went to Cycles."""
    if (name, str(why)) not in _told:
        _told.add((name, str(why)))
        print("ISR_BAKED_ON_CPU", name, why, flush=True)


def finish(bpy, materials):
    """Lets go of what the bakes held, once the last is done: the scene they were drawn in, what the card has of every
    picture (it may have no memory of its own, and then takes the machine's), and the `materials` that were baked, with
    their shaders. One still worn stays."""
    scene = bpy.data.scenes.get("gpu-bake")
    if scene is not None:
        bpy.data.scenes.remove(scene)
        for image in bpy.data.images:
            image.gl_free()
    for material in list(materials):
        if material.users == 0:
            bpy.data.materials.remove(material)


# How many samples of a picture Eevee takes: its edges and its soft shadows are smooth at this many
PICTURE_SAMPLES = {False: 64, True: 128}


def picture_engine(bpy, scene, full):
    """Has a scene's still pictures drawn on the device chosen: by Eevee, or by Cycles as ever. Eevee lights a Spartan a
    little differently from Cycles; the time it saves is worth it."""
    if device() == GPU:
        scene.render.engine = eevee(bpy)
        scene.eevee.taa_render_samples = PICTURE_SAMPLES[full]
        scene.eevee.use_raytracing = True
        scene.eevee.use_shadows = True
        return
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 128 if full else 48
    scene.cycles.use_denoising = True
