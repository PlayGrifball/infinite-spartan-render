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

AUTO, GPU, CPU = "auto", "gpu", "cpu"
# Drawn by the processor all the same: no faster than Cycles
SOFTWARE = ("llvmpipe", "softpipe", "swrast", "software")
# What a node reads besides texture coordinates and pictures
SHAPED = {"NEW_GEOMETRY", "TANGENT", "OBJECT_INFO", "FRESNEL", "LAYER_WEIGHT", "VECT_TRANSFORM", "AMBIENT_OCCLUSION", "BEVEL", "NORMAL_MAP", "BUMP",
          "CAMERA", "LIGHT_PATH", "HAIR_INFO", "PARTICLE_INFO", "WIREFRAME", "ATTRIBUTE", "VERTEX_COLOR", "DISPLACEMENT", "VECTOR_DISPLACEMENT"}
# Shaders that show what is behind them, which a single sample draws as noise
SEE_THROUGH = {"BSDF_TRANSPARENT", "BSDF_GLASS", "BSDF_REFRACTION", "HOLDOUT", "EEVEE_SPECULAR"}
# A Principled BSDF's layers over its emission: they dim it by the angle it is seen at
OVER = ("Coat Weight", "Sheen Weight")
# The colour Eevee paints a material it could not make
BROKEN = (1.0, 0.0, 1.0)
EMISSION, STRENGTH, ALPHA = "Emission Color", "Emission Strength", "Alpha"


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
    import gpu
    if hasattr(gpu, "init"):
        gpu.init()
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
    and nothing shows through. A group is taken as a whole: whatever feeds it, or any of its outputs, counts."""
    trees = _trees(tree)
    left, seen = [], set()
    for inner, _ in trees.values():
        for node in inner.nodes:
            if node.type in SEE_THROUGH:
                return False
            if node.type == "BSDF_PRINCIPLED":
                if any(link.to_node == node and link.to_socket.name in (ALPHA, *OVER) for link in inner.links):
                    return False
                if node.inputs[ALPHA].default_value < 1 or any(node.inputs[name].default_value for name in OVER if name in node.inputs):
                    return False
                left += [(inner, fed) for fed in _links_into(inner, node, sockets)]
    while left:
        inner, node = left.pop()
        if (id(inner), node.name) in seen:
            continue
        seen.add((id(inner), node.name))
        if node.type in SHAPED:
            return False
        if node.type == "TEX_COORD" and any(link.from_node == node and link.from_socket.name != "UV" for link in inner.links):
            return False
        if node.type == "GROUP" and getattr(node, "node_tree", None) is not None:
            left += [(node.node_tree, end) for end in node.node_tree.nodes if end.type == "GROUP_OUTPUT"]
        if node.type == "GROUP_INPUT":
            left += [(outer, fed) for outer, use in trees[id(inner)][1] for fed in _links_into(outer, use)]
        left += [(inner, fed) for fed in _links_into(inner, node)]
    return True


def grown(pixels, covered, margin):
    """The islands of a baked picture grown by `margin` texels into what no island covers, as Cycles' own margin
    ("extend"): each new texel the mean of its neighbours that have a colour. `pixels` (rows, columns, channels) is changed."""
    rows, columns = covered.shape
    has = covered.copy()
    around = ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1))
    flat_pixels = pixels.reshape(rows * columns, -1)
    # Only what lies beside an island is looked at in each round: the picture's edge texels, not all of it
    edge = numpy.flatnonzero(has)
    for _ in range(margin):
        y, x = numpy.divmod(edge, columns)
        near = []
        for dy, dx in around:
            ny, nx = y + dy, x + dx
            inside = (ny >= 0) & (ny < rows) & (nx >= 0) & (nx < columns)
            near.append((ny * columns + nx)[inside])
        near = numpy.unique(numpy.concatenate(near)) if near else edge
        near = near[~has.ravel()[near]]
        if not near.size:
            break
        y, x = numpy.divmod(near, columns)
        total, count = numpy.zeros((near.size, flat_pixels.shape[1]), dtype=numpy.float32), numpy.zeros(near.size, dtype=numpy.float32)
        for dy, dx in around:
            ny, nx = y + dy, x + dx
            inside = (ny >= 0) & (ny < rows) & (nx >= 0) & (nx < columns)
            at = numpy.where(inside, ny * columns + nx, 0)
            use = inside & has.ravel()[at]
            total[use] += flat_pixels[at[use]]
            count[use] += 1
        flat_pixels[near] = total / count[:, None]
        has.ravel()[near] = True
        edge = near
    return pixels


def encoded(linear):
    """Linear colours as sRGB stores them."""
    linear = numpy.clip(linear, 0, 1)
    return numpy.where(linear <= 0.0031308, linear * 12.92, 1.055 * numpy.power(linear, 1 / 2.4, where=linear > 0, out=numpy.zeros_like(linear)) - 0.055)


def is_broken(pixels, covered):
    """Whether a share of what was drawn is the colour of a material that could not be made (too many pictures for the driver)."""
    drawn = pixels[covered][:, :3]
    return bool(len(drawn)) and float(numpy.mean(numpy.all(numpy.abs(drawn - numpy.asarray(BROKEN)) < 1e-3, axis=1))) > 0.001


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
        world.color = (0.0, 0.0, 0.0)
        scene.world = world
        scene.render.engine = eevee(bpy)
        # One sample in the middle of each texel, as a bake reads it
        scene.eevee.taa_render_samples = 1
        scene.render.filter_size = 0.0
        scene.render.film_transparent = True
        scene.render.resolution_percentage = 100
        scene.render.use_file_extension = False
        settings = scene.render.image_settings
        settings.file_format, settings.color_mode, settings.color_depth, settings.exr_codec = "OPEN_EXR", "RGBA", "32", "NONE"
    scene.render.resolution_x = scene.render.resolution_y = side
    return scene


def eevee(bpy):
    """Eevee's name in this Blender."""
    engines = [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
    return "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in engines else "BLENDER_EEVEE"


def bake_emission(bpy, obj, image, margin):
    """What `obj`'s materials give off, drawn on the GPU into `image` through its active UV layer. Raises Unsupported when
    it would not be what Cycles bakes."""
    materials = [slot.material for slot in obj.material_slots]
    if any(modifier.type != "ARMATURE" for modifier in obj.modifiers):
        raise Unsupported("a modifier that changes the mesh")
    if any(m is None or not m.node_tree or not flat(m.node_tree, (EMISSION, STRENGTH)) for m in materials):
        raise Unsupported("a material that depends on more than its texture coordinates")
    side = image.size[0]
    scene = _stage(bpy, side)
    mesh = flat_mesh(bpy, obj.data, obj.data.uv_layers.active.name)
    stand = bpy.data.objects.new("gpu-bake", mesh)
    for material in materials:
        mesh.materials.append(material)
    scene.collection.objects.link(stand)
    handle, path = tempfile.mkstemp(suffix=".exr")
    os.close(handle)
    drawn = None
    try:
        scene.render.filepath = path
        bpy.ops.render.render(write_still=True, scene=scene.name)
        drawn = bpy.data.images.load(path, check_existing=False)
        pixels = numpy.empty(side * side * 4, dtype=numpy.float32)
        drawn.pixels.foreach_get(pixels)
        pixels = pixels.reshape(side, side, 4)
        covered = pixels[..., 3] > 0.5
        if is_broken(pixels, covered):
            raise Unsupported("the driver could not make a material")
        pixels[~covered] = 0.0
        grown(pixels, covered, margin)
        if image.colorspace_settings.name == "sRGB":
            pixels[..., :3] = encoded(pixels[..., :3])
        pixels[..., 3] = 1.0
        image.pixels.foreach_set(numpy.clip(pixels, 0, 1).ravel())
        image.update()
    finally:
        bpy.data.objects.remove(stand)
        bpy.data.meshes.remove(mesh)
        if drawn is not None:
            bpy.data.images.remove(drawn)
        Path(path).unlink(missing_ok=True)


# What each of Cycles' passes reads of a Principled BSDF: shown as its emission, the GPU draws it. EMIT is emission already
READ_BY = {"DIFFUSE": "Base Color", "ROUGHNESS": "Roughness", "EMIT": None}


def _nothing():
    """Puts back a tree that was not changed."""


def bake(bpy, obj, image, kind, margin, trees, draw=bake_emission):
    """One pass (`kind`, as Blender names it) of `obj`'s materials (`trees`) into `image`, which their active nodes show:
    on the GPU when there is one and the pass would come out the same, by Cycles otherwise. Gives the device that baked it."""
    if kind in READ_BY and device() == GPU:
        restore = rig.input_as_emission(trees, READ_BY[kind]) if READ_BY[kind] else _nothing
        try:
            draw(bpy, obj, image, margin)
            return GPU
        except Unsupported:
            pass
        except (RuntimeError, MemoryError) as e:
            print("ISR_GPU_BAKE_FAILED", obj.name, e, flush=True)
        finally:
            restore()
    # The colour pass of a metal is black: its base colour is baked with metal off
    restore = rig.metal_off(trees) if kind == "DIFFUSE" else _nothing
    try:
        bpy.ops.object.bake(type=kind, margin=margin, margin_type="EXTEND", **({"pass_filter": {"COLOR"}} if kind == "DIFFUSE" else {}))
    finally:
        restore()
    return CPU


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
