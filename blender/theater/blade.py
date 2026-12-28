"""blade.py: the energy sword's blade as the game's own shader has it (Grif's energySword.ts), as Blender's nodes: two layers of energy that flow, and the blade's
edges, looked up in its palette. `light_the_blades()` gives it to every Spartan's sword."""

import bpy

from nodemath import THREE, Nodes, Pair, Wire
from theater.job import JOB, told

FOLDER = f"{JOB}/blade"
# How bright and how solid the blade is: chosen beside the site's own replay, which has the game's exposure
EXPOSURE, DAY_NIGHT = 0.7, 0.9


def picture(name, colour):
    made = bpy.data.images.load(f"{FOLDER}/{name}", check_existing=True)
    made.colorspace_settings.name = "sRGB" if colour else "Non-Color"
    made.alpha_mode = "CHANNEL_PACKED"
    if not made.packed_file:
        made.pack()
    return made


def blade(name, values, pictures):
    material = bpy.data.materials.new(f"energy sword {name}")
    material.use_nodes = True
    tree = material.node_tree
    tree.nodes.clear()
    m = Nodes(tree)
    v = values
    # Seconds, on their own as the film goes
    clock = m.node("ShaderNodeValue", name="time", label="seconds")
    follow = clock.outputs[0].driver_add("default_value").driver
    follow.expression = "frame / 30"
    time = Wire(m, clock.outputs[0])
    place = m.node("ShaderNodeUVMap")
    # A picture's rows run down in the game, up in Blender
    x, y = m.part(Wire(m, place.outputs[0], THREE), 0), m.part(Wire(m, place.outputs[0], THREE), 1)
    uv = Pair(x, 1.0 - y)

    def tex(slot, at, transform):
        sx, sy, ox, oy = v[transform]
        # These two end at their edges, the others go on
        made = m.node(
            "ShaderNodeTexImage", image=picture(pictures[slot], slot == "Palette"), extension="EXTEND" if slot in ("Palette", "RevealGradient") else "REPEAT"
        )
        m.put(m.join(at.x * sx + ox, 1.0 - (at.y * sy + oy), 0.0), made.inputs["Vector"])
        return Wire(m, made.outputs["Color"], THREE), Wire(m, made.outputs["Alpha"])

    def first(slot, at, transform):
        return m.part(tex(slot, at, transform)[0], 0)

    fraction = lambda n: n - m.floor(n)
    d = tex("UvDistort", uv + time * v["uv_distort_speed"], "uv_distort_transform")[0]
    away = Pair(uv.x - 1.0 + m.part(d, 0) * 2.0, uv.y - 1.0 + m.part(d, 1) * 2.0)
    cycle = time * v["flowmap_speed"]
    p0, p1 = fraction(cycle), fraction(cycle + 0.5)
    blend = m.most(p0 * 2.0 - 1.0, 1.0 - p0 * 2.0)
    f = tex("Flowmap", Pair(uv.x, 1.0 - uv.y if v["flip_flow_v"] else uv.y), "flowmap_transform")[0]
    o = first("FlowmapOffset", uv, "flowmap_offset_transform") * v["offsetmap_strength"]
    flow = Pair((1.0 - m.part(f, 0) + o) * v["flowmap_strength"], (m.part(f, 1) + o) * v["flowmap_strength"])
    alpha_at = Pair(uv.x, 1.0 - uv.y if v["flip_alpha_v"] else uv.y)
    a, a_w = tex("AlphaMap", alpha_at + away * v["alpha_dist_strength"], "tex_alpha_transform")
    rim = first("AlphaMap", alpha_at, "tex_alpha_transform")
    # Sword_Fade_Control: 0 for a lit sword
    fade = float(v["sword_idle_override"])
    revealed = m.clamp(a_w - fade)
    along = uv.x + 0.5 + revealed - min(max((fade + 1.0) * 0.5, 0.0), 1.0)
    g = tex("RevealGradient", Pair(along, along), "reveal_edge_gradient_transform")[0]

    def energy(slot, dist, speed, transform, power):
        at = uv + away * v[dist] + time * v[speed]
        one, two = first(slot, at + flow * p0, transform), first(slot, at + flow * p1, transform)
        return m.power(m.most(one + (two - one) * blend, 0.0), v[power])

    e1 = energy("EnergyLayer1", "tex_01_uv_dist", "tex_01_uv_speed", "tex_01_transform", "tex_01_power")
    e2 = energy("EnergyLayer2", "tex_02_uv_dist", "tex_02_uv_speed", "tex_02_transform", "tex_02_power")
    edge, body = m.part(a, 0) * v["edge_intensity"], m.part(a, 2) * v["base_intensity"]
    level = rim * v["master_edges_intensity"] + edge * e1 + body * e2
    r4 = m.power(m.part(g, 0) + m.part(g, 2), 4.0) * m.part(a, 1)
    reveal = r4 * revealed * v["reveal_edge_intensity"]
    colour = tex("Palette", Pair(m.clamp(level * 0.5), v["palette_v_coord"]), "palette_transform")[0] * tuple(v["palette_hue"])
    colour = colour + m.math("MULTIPLY", tuple(v["reveal_edge_grad_color"]), reveal)
    alpha = m.clamp(m.clamp((r4 + revealed) * m.part(g, 1) * (body + edge + reveal)) * 1.0)
    solid = m.node("ShaderNodeValue", name="solid", label="how solid")
    solid.outputs[0].default_value = v["alpha_multiplier"] * DAY_NIGHT
    alpha = m.clamp(alpha * Wire(m, solid.outputs[0]))
    strong = m.node("ShaderNodeValue", name="strength", label="how bright")
    strong.outputs[0].default_value = v["emissive_strength"] * EXPOSURE
    lit = colour * Wire(m, strong.outputs[0])
    # As bright as it is: the file's own view of the scene takes very bright light as the game's does
    shown = lit
    glow, clear, mix, out = (m.node(kind) for kind in ("ShaderNodeEmission", "ShaderNodeBsdfTransparent", "ShaderNodeMixShader", "ShaderNodeOutputMaterial"))
    m.put(shown, glow.inputs["Color"])
    m.put(alpha, mix.inputs[0])
    tree.links.new(clear.outputs[0], mix.inputs[1])
    tree.links.new(glow.outputs[0], mix.inputs[2])
    tree.links.new(mix.outputs[0], out.inputs["Surface"])
    material.surface_render_method = "BLENDED"
    material.use_backface_culling = False
    material.show_transparent_back = True
    material.use_transparent_shadow = True
    return material


def light_the_blades():
    changed = 0
    for name, kind in told("blade/blade.json").items():
        olds = [m for m in bpy.data.materials if m.name.split(".")[0] in (name, f"energy sword {name}")]
        if not olds:
            continue
        made = blade(name, kind["values"], kind["pictures"])
        for old in olds:
            changed += old.users
            old.user_remap(made)
            bpy.data.materials.remove(old)
    return changed


print("BLADES", light_the_blades(), flush=True)
