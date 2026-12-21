# Pictures a model the way a person checks it (the integration test's renders): blender -b --factory-startup --python
# model_view.py -- <model.glb> <out-prefix> [weapon name | court]. With a weapon, its node (weapon:<name>, shown at full
# size) alone; with "court", the court seen from above one side (framed by what stands within COURT_METERS of its
# centre, the rest of the map still drawn behind); without, every mesh. Two pictures: <prefix>-shape.png, grey studio shading (the shape and its normals: a hard
# edge rounded shows here), and <prefix>-look.png, its materials under a sun and a sky.
import math
import sys

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1:]
model, prefix = args[0], args[1]
what = args[2] if len(args) > 2 else None
court = what == "court"
weapon = None if court else what
# A court: what stands this near its centre (the floor, walls, goals) is what the picture is framed by
COURT_METERS = 30.0

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()
bpy.ops.import_scene.gltf(filepath=model)

if weapon:
    node = next((o for o in bpy.data.objects if o.name.startswith(f"weapon:{weapon}")), None)
    if node is None:
        sys.exit(f"no weapon:{weapon} node in {model}")
    node.scale = (1, 1, 1)
    shown = {node, *node.children_recursive}
else:
    shown = set(bpy.data.objects)
for o in bpy.data.objects:
    o.hide_render = o.type == "MESH" and o not in shown
bpy.context.view_layer.update()

meshes = [o for o in shown if o.type == "MESH" and not o.hide_render]
depsgraph = bpy.context.evaluated_depsgraph_get()


def world_points(o):
    # Where its vertices are as posed: a skinned mesh's bound box is its rest pose's, which may be far from where it
    # stands, so the evaluated mesh is measured
    evaluated = o.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        return [evaluated.matrix_world @ v.co for v in mesh.vertices]
    finally:
        evaluated.to_mesh_clear()

if court:
    def middle(o):
        box = [o.matrix_world @ Vector(c) for c in o.bound_box]
        return sum(box, Vector()) / 8
    meshes = [o for o in meshes if Vector((middle(o).x, middle(o).y)).length <= COURT_METERS]
if not meshes:
    sys.exit(f"nothing to picture in {model}: {'no mesh within the court' if court else 'no mesh under the weapon' if weapon else 'no mesh'}")
corners = [p for o in meshes for p in world_points(o)]
low = Vector([min(c[i] for c in corners) for i in range(3)])
high = Vector([max(c[i] for c in corners) for i in range(3)])
center, size = (low + high) / 2, max((high - low).length, 0.01)
print("MODEL_VIEW", what or "model", "meshes", len(meshes), "triangles", sum(len(p.vertices) - 2 for o in meshes for p in o.data.polygons), flush=True)

scene = bpy.context.scene
camera = bpy.data.objects.new("view", bpy.data.cameras.new("view"))
scene.collection.objects.link(camera)
scene.camera = camera
camera.data.lens = 60
scene.render.resolution_x, scene.render.resolution_y = 1600, 1000
camera.data.sensor_fit = "VERTICAL"
# Far enough that a sphere around what is pictured fills the frame's height with a little room: the lens's vertical
# field of view sets it (a standing Spartan is taller than its frame at a fixed multiple of its size)
if court:
    # Over one side of the court, looking down across its middle: the floor, its lines, the walls and goals. The middle
    # is the court's own (what stands within COURT_METERS), not the terrain under it
    camera.data.lens = 28
    half_height = math.tan(camera.data.angle_y / 2)
    target = Vector((0.0, 0.0, center.z))
    camera.location = target + Vector((0.0, -1.0, 0.55)).normalized() * (COURT_METERS / half_height) * 0.9
else:
    half_height = math.tan(camera.data.angle_y / 2)
    target = center
    camera.location = target + Vector((0.9, -1.1, 0.5)).normalized() * (size / 2 / half_height) * 1.1
camera.rotation_euler = (target - camera.location).to_track_quat("-Z", "Y").to_euler()
scene.world = bpy.data.worlds.new("sky")

scene.render.engine = "BLENDER_WORKBENCH"
scene.display.shading.light = "STUDIO"
scene.display.shading.color_type = "SINGLE"
scene.display.shading.single_color = (0.6, 0.6, 0.6)
scene.render.filepath = f"{prefix}-shape.png"
bpy.ops.render.render(write_still=True)

engines = [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
scene.render.engine = "BLENDER_EEVEE_NEXT" if "BLENDER_EEVEE_NEXT" in engines else "BLENDER_EEVEE"
# A few samples: the runner has no GPU, and at the default 64 a whole map's picture took 27 minutes
scene.eevee.taa_render_samples = 4
scene.world.use_nodes = True
background = scene.world.node_tree.nodes["Background"]
background.inputs["Color"].default_value = (0.5, 0.55, 0.65, 1)
background.inputs["Strength"].default_value = 0.8
sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
sun.data.energy = 3
sun.rotation_euler = (0.8, 0.2, 0.6)
scene.collection.objects.link(sun)
scene.render.filepath = f"{prefix}-look.png"
bpy.ops.render.render(write_still=True)
