"""floor.py: the court's floor mirrors who stands on it, near the camera and at a low angle, as the game's screen mirrors do (Grif's gameScreenMirrors.ts): the
light, looked for in the picture itself, takes the baked surroundings' place by the game's own confidence."""

import math

import bpy
from mathutils import Vector

from nodemath import THREE, Nodes, Wire
from theater.job import FLOOR, UNIT, plays, told

s = bpy.context.scene
e = s.eevee
s.frame_set(1)
g = bpy.context.evaluated_depsgraph_get()
floors, height = set(), []
for x in range(-36, 37, 6):
    for y in range(-14, 15, 4):
        hit, at, n, i, o, _ = s.ray_cast(g, Vector((x, y, FLOOR + 0.6)), Vector((0, 0, -1)))
        if hit and at.z > FLOOR - 0.2 and n.z > 0.99:
            floors.add((o.evaluated_get(g).material_slots[o.evaluated_get(g).data.polygons[i].material_index].material.name))
            height.append(round(at.z, 3))
print("FLOOR", floors, sorted(set(height)), "world", s.world and [(n.type, n.name) for n in s.world.node_tree.nodes], flush=True)
group = bpy.data.node_groups["baked light"]
inner = Nodes(group)
out = next(n for n in group.nodes if n.type == "GROUP_OUTPUT")
if "Mirrored" not in [i.name for i in group.interface.items_tree]:
    for name in ("Mirrored", "Fresnel"):
        group.interface.new_socket(name, in_out="OUTPUT", socket_type="NodeSocketVector")
    contact = next(l.from_node for l in out.inputs["Light"].links)  # Mix: own light
    scaled = next(i for i in contact.inputs if i.enabled and i.name == "A" and i.links).links[0].from_node
    total = next(i for i in scaled.inputs if i.links and i.type == "VECTOR").links[0].from_node if scaled.operation == "SCALE" else scaled
    both = total.inputs[1].links[0].from_node
    print(
        "FLOOR group",
        scaled.name,
        scaled.operation,
        total.name,
        total.operation,
        both.name,
        both.operation,
        [l.links[0].from_node.name for l in both.inputs if l.links],
        flush=True,
    )
    assert total.operation == "ADD" and both.operation == "MULTIPLY"
    group.links.new(both.inputs[0].links[0].from_socket, out.inputs["Mirrored"])
    group.links.new(both.inputs[1].links[0].from_socket, out.inputs["Fresnel"])


def explosion(m, share, inside, place, ray, both):
    """A goal's explosion in the mirror (Blender looks for solid things alone in the picture): a glow as large, as high and as bright as the fire is then, which match_goal.py
    tells, where the mirrored ray passes it. `share`: how much the floor mirrors, `inside`: whether a place is in the picture, as the mirror's own have to be."""
    x, y, z, radius, light = (Wire(m, m.node("ShaderNodeValue", name=f"explosion {k}", label=f"explosion {k}").outputs[0]) for k in ("x", "y", "z", "radius", "light"))
    radius.socket.default_value, light.socket.default_value = 1.0, 0.0
    to = m.join(x, y, z) + place * -1.0
    along = m.most(m.dot(to, ray), 0.0)
    beside = m.most(m.dot(to, to) - along * along, 0.0) / (radius * radius)
    colour = told("goal/goal.json")["colors"]["primary"]
    glow, added = m.node("ShaderNodeEmission", name="explosion"), m.node("ShaderNodeAddShader")
    m.put(share * inside(place + ray * along) * tuple(c / max(colour) for c in colour) * (light * m.math("POWER", math.e, beside * -1.0)), glow.inputs["Color"])
    m.tree.links.new(both, added.inputs[0])
    m.tree.links.new(glow.outputs[0], added.inputs[1])
    return added.outputs[0]


WALLS = (44.0, 25.0)
smooth = lambda m, a, b, v: (lambda t: t * t * (t * -2.0 + 3.0))(m.clamp((v - a) * (1 / (b - a))))
for name in floors:
    t = bpy.data.materials[name].node_tree
    m = Nodes(t)
    if t.nodes.get("floor mirror"):
        continue
    lit = next(n for n in t.nodes if n.type == "GROUP" and n.node_tree is group)
    shader = next(n for n in t.nodes if n.type == "BSDF_PRINCIPLED")
    end = next(n for n in t.nodes if n.type == "OUTPUT_MATERIAL")
    geo = m.node("ShaderNodeNewGeometry")
    far = Wire(m, m.node("ShaderNodeCameraData").outputs["View Distance"]) * (1 / UNIT)
    seen = m.clamp(m.dot(Wire(m, geo.outputs["Normal"], THREE), Wire(m, geo.outputs["Incoming"], THREE)))
    near = 1.0 - smooth(m, 5.0, 15.0, far)
    rough = Wire(m, lit.inputs["Roughness"].links[0].from_socket)
    own = near * near * 0.8 * m.clamp((1.0 - m.clamp(seen * seen * 2.8)) * 3.5) * (1.0 - smooth(m, 0.4, 0.5, rough - 0.05))
    # What the ray meets has to be in the picture: where it meets the court's walls, or goes on above them, looked up in it. The picture's shape is told by match_light.py
    P, N, I = Wire(m, geo.outputs["Position"], THREE), Wire(m, geo.outputs["Normal"], THREE), Wire(m, geo.outputs["Incoming"], THREE)
    R = N * (m.dot(N, I) * 2.0) + I * -1.0
    px, py, rx, ry = m.part(P, 0), m.part(P, 1), m.part(R, 0), m.part(R, 1)
    size = lambda v: m.most(v, v * -1.0)
    side = lambda v, w, half: (half - v * (m.over(w, 0.0) * 2.0 - 1.0)) / m.most(size(w), 0.001)
    way = m.most(m.least(side(px, rx, WALLS[0]), side(py, ry, WALLS[1])), 0.05)
    wide, tall = (m.node("ShaderNodeValue", name=f"picture {k}", label=f"picture {k}") for k in ("wide", "tall"))
    wide.outputs[0].default_value, tall.outputs[0].default_value = 0.8, 1.4

    def seen_at(place):
        t_ = m.node("ShaderNodeVectorTransform", vector_type="POINT", convert_from="WORLD", convert_to="CAMERA")
        m.put(place, t_.inputs[0])
        v = Wire(m, t_.outputs[0], THREE)
        return m.part(v, 0), m.part(v, 1), m.part(v, 2)

    ahead = m.over(seen_at(P)[2], 0.0) * 2.0 - 1.0

    def inside(place):
        x, y, z = seen_at(place)
        z = z * ahead
        front = m.over(z, 0.05)
        z = m.most(z, 0.05)
        edge = 0.5 - m.most(size(x / z * Wire(m, wide.outputs[0])), size(y / z * Wire(m, tall.outputs[0])))
        return smooth(m, 0.0, 0.1, edge) * front

    trust = m.least(own, m.least(inside(P + R * way), inside(P + R * (way * 6.0))))
    share = Wire(m, lit.outputs["Fresnel"], THREE) * trust
    # What the baked surroundings gave there is taken off, and the mirror's picture put in its place
    after = next(l.to_node for l in lit.outputs["Light"].links)
    slot = next(l.to_socket for l in lit.outputs["Light"].links)
    m.put(Wire(m, lit.outputs["Light"], THREE) + Wire(m, lit.outputs["Mirrored"], THREE) * share * -1.0, slot)
    shine = m.node("ShaderNodeBsdfAnisotropic" if hasattr(bpy.types, "ShaderNodeBsdfAnisotropic") else "ShaderNodeBsdfGlossy", name="floor mirror")
    m.put(share, shine.inputs["Color"])
    shine.inputs["Roughness"].default_value = 0.1
    t.links.new(lit.inputs["Normal"].links[0].from_socket, shine.inputs["Normal"])
    add = m.node("ShaderNodeAddShader")
    t.links.new(shader.outputs[0], add.inputs[0])
    t.links.new(shine.outputs[0], add.inputs[1])
    lights = add.outputs[0]
    t.links.new(explosion(m, Wire(m, lit.outputs["Fresnel"], THREE) * own, inside, P, R, lights) if bpy.data.collections.get("Goal explosions") else lights, end.inputs["Surface"])
old = bpy.data.objects.get("Floor mirror")
if old:
    bpy.data.objects.remove(old)
e.use_raytracing, e.ray_tracing_method = True, "SCREEN"
e.ray_tracing_options.trace_max_roughness = 0.15
e.ray_tracing_options.resolution_scale = "1"
e.use_fast_gi = False
plays("match_light.py")
print("FLOOR built", flush=True)
