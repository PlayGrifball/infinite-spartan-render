# Run by Blender: blender -b --factory-startup --python-use-system-env --python clip_review.py -- model.glb [clip ...]
# (writes clip-review/ at the repository root)
# To check our own clips (floss.py, clips.py) by eye before they ship. Takes a GLB the service made (any Spartan), keys
# each clip onto its skeleton from the scripts beside this one, and writes one sheet a clip (clip-review/<clip>.png): a row for each
# view (front, back, the Spartan's left, its right, top) and a column for each of a few frames spread over the clip.
# Each arm and the shoulder armour are painted a flat colour (right arm red, left arm blue, armour green), so an arm
# passing through the body, or armour sitting off its shoulder, shows at a glance. Where a colour's edge looks jagged
# on a smooth surface, that is the paint following the mesh's triangles, not the mesh.
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "clip-review"
sys.path.insert(0, str(HERE))
import clips  # noqa: E402

FRAMES = 6
CELL = (400, 520)
# Where the camera is for each view, in metres (the Spartan stands at the origin, facing +X, its left +Y)
VIEWS = {"front": (6.2, 0.0, 1.2), "back": (-6.2, 0.0, 1.3), "left": (0.0, 6.2, 1.2), "right": (0.0, -6.2, 1.2), "top": (0.8, 0.0, 5.6)}
LOOK_AT = (0.0, 0.0, 1.05)
PAINT = {"r": (1.0, 0.05, 0.05), "l": (0.05, 0.25, 1.0), "armour": (0.1, 0.9, 0.2)}
ARM = ("upperarm", "shoulder_helper", "shoulder_fixup", "forearm", "hand", "elbow", "index", "middle", "ring", "pinky", "thumb")


def sample(last, count=FRAMES):
    """The frames to look at (from 1): count of them spread over a clip whose last frame repeats its first."""
    return sorted({1 + round(i * (last - 1) / count) for i in range(count)})


def part_of(bone):
    """What a bone's skin is painted as: an arm ("l" or "r", shoulder to fist), the shoulder "armour", or None."""
    name = bone.lower()
    if "upperarm_fixup" in name:
        return "armour"
    if not any(part in name for part in ARM):
        return None
    return "r" if "_r_" in name else "l" if "_l_" in name else None


def face_parts(vertex_parts, faces):
    """Each face's part: the one most of its corners have."""
    return [max(set(corners), key=corners.count) for corners in ([vertex_parts[v] for v in face] for face in faces)]


def paint(obj, materials):
    """Gives the faces of a mesh object that belong to an arm or the shoulder armour that part's material; how many."""
    names = [group.name for group in obj.vertex_groups]
    owners = []
    for vertex in obj.data.vertices:
        heaviest = max(vertex.groups, key=lambda g: g.weight, default=None)
        owners.append(part_of(names[heaviest.group]) if heaviest else None)
    slots, painted = {}, 0
    for face, part in zip(obj.data.polygons, face_parts(owners, [tuple(p.vertices) for p in obj.data.polygons])):
        if part is None:
            continue
        if part not in slots:
            obj.data.materials.append(materials[part])
            slots[part] = len(obj.data.materials) - 1
        face.material_index = slots[part]
        painted += 1
    return painted


def arguments(argv):
    """model.glb and the clips asked for (all of ours when none is named)."""
    rest = argv[argv.index("--") + 1:]
    if not rest:
        raise SystemExit("usage: blender -b --python clip_review.py -- model.glb [clip ...]")
    own = clips.own_clips()
    unknown = [name for name in rest[1:] if name not in own]
    if unknown:
        raise SystemExit(f"Not clips of ours: {unknown}; they are {sorted(own)}")
    return rest[0], rest[1:] or list(own)


def neutral_base(armature, show_first_frame):
    """The neutral stance's pose, {bone: matrix_basis}, which our clips start from; the model's own clips are then
    dropped. show_first_frame() puts the scene on frame 1 with only what is unmuted playing."""
    animation = armature.animation_data
    for track in animation.nla_tracks:
        track.mute = track.name != "neutral"
    animation.action = None
    show_first_frame()
    base = {bone.name: bone.matrix_basis.copy() for bone in armature.pose.bones}
    for track in list(animation.nla_tracks):
        animation.nla_tracks.remove(track)
    return base


def main():
    import bpy
    import mathutils
    import numpy

    import floss

    glb, names = arguments(sys.argv)
    out = OUT
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    bpy.ops.import_scene.gltf(filepath=glb)
    armature = next(o for o in scene.objects if o.type == "ARMATURE")
    for obj in [o for o in scene.objects if o.type == "MESH" and o.parent_type == "BONE"]:
        bpy.data.objects.remove(obj)  # held weapons: our clips hold none
    animation = armature.animation_data

    def show_first_frame():
        scene.frame_set(1)
        bpy.context.view_layer.update()

    base = neutral_base(armature, show_first_frame)

    materials = {}
    for part, colour in PAINT.items():
        material = materials[part] = bpy.data.materials.new(part)
        material.use_nodes = True
        shader = material.node_tree.nodes["Principled BSDF"]
        shader.inputs["Base Color"].default_value = shader.inputs["Emission Color"].default_value = (*colour, 1)
        shader.inputs["Emission Strength"].default_value = 0.6
    for obj in scene.objects:
        if obj.type == "MESH":
            paint(obj, materials)

    camera = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    camera.data.lens = 85
    scene.collection.objects.link(camera)
    scene.camera = camera
    for turn, energy in (((0.8, 0, 2.2), 4), ((1.0, 0, 0.6), 2), ((0.9, 0, -1.6), 2)):
        sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
        sun.data.energy, sun.rotation_euler = energy, turn
        scene.collection.objects.link(sun)
    scene.world = bpy.data.worlds.new("world")
    scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs[0].default_value = (0.3, 0.3, 0.32, 1)
    scene.render.engine, scene.cycles.device, scene.cycles.samples, scene.cycles.use_denoising = "CYCLES", "CPU", 8, True
    scene.render.use_persistent_data = True
    scene.render.resolution_x, scene.render.resolution_y = CELL
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = str(out / "cell.png")
    out.mkdir(parents=True, exist_ok=True)
    own = clips.own_clips()
    for name in names:
        action = floss.make(armature, base, name, own[name])
        animation.action = action
        rows = []
        for view, place in VIEWS.items():
            camera.location = place
            camera.rotation_euler = (mathutils.Vector(LOOK_AT) - mathutils.Vector(place)).to_track_quat("-Z", "Y").to_euler()
            cells = []
            for frame in sample(int(action.frame_range[1])):
                scene.frame_set(frame)
                bpy.ops.render.render(write_still=True)
                image = bpy.data.images.load(scene.render.filepath)
                pixels = numpy.empty(CELL[0] * CELL[1] * 4, numpy.float32)
                image.pixels.foreach_get(pixels)
                bpy.data.images.remove(image)
                cell = pixels.reshape(CELL[1], CELL[0], 4)
                cell[:3, :, :] = cell[:, :3, :] = 1  # the cells' borders
                cells.append(cell)
            rows.append(numpy.concatenate(cells, axis=1))
        sheet = numpy.concatenate(rows[::-1], axis=0)  # an image's rows run from the bottom
        image = bpy.data.images.new(name, sheet.shape[1], sheet.shape[0], alpha=True)
        image.pixels.foreach_set(sheet.ravel())
        image.filepath_raw, image.file_format = str(out / f"{name}.png"), "PNG"
        image.save()
        animation.action = None
        print("CLIP", name, "frames", sample(int(action.frame_range[1])), "views", list(VIEWS), flush=True)
    (out / "cell.png").unlink(missing_ok=True)


if __name__ == "__main__":
    main()
