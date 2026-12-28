"""effects.py: the map's own effects into the file (match_effects.py plays them), the ball's carriers from the recording, and the newest match_play.py."""

import json
import math

import bpy

from theater.job import JOB, MATCH, plays, told

s = bpy.context.scene
facts = told("fx/fx.json")
space = vars(plays("match_effects.py"))
facts["seed"] = int(space["hashed"](*facts["film"]) * 2**31)
home = bpy.data.collections.new("Effects")
s.collection.children.link(home)
home["facts"] = json.dumps({k: facts[k] for k in ("unit", "gravity", "systems", "placed", "pictures", "seed")} | {"first": MATCH["start"]})
haze = bpy.data.node_groups["distance haze"]


def look(system):
    m = bpy.data.materials.new(f"effect {system['picture']}")
    m.use_nodes = True
    t = m.node_tree
    t.nodes.clear()
    N, L = t.nodes.new, t.links.new
    image = bpy.data.images.load(f"{JOB}/fx/{facts['pictures'][system['picture']]['file']}", check_existing=True)
    image.alpha_mode = "CHANNEL_PACKED"
    image.pack()
    tex = []
    for layer in ("now", "next"):
        uv, i = N("ShaderNodeUVMap"), N("ShaderNodeTexImage")
        uv.uv_map, i.image, i.extension = layer, image, "EXTEND"
        L(uv.outputs[0], i.inputs["Vector"])
        tex.append(i)
    extra, part, tint = N("ShaderNodeAttribute"), N("ShaderNodeSeparateXYZ"), N("ShaderNodeAttribute")
    extra.attribute_name, tint.attribute_name = "extra", "tint"
    L(extra.outputs["Vector"], part.inputs[0])

    def vec(op, a, b):
        n = N("ShaderNodeVectorMath")
        n.operation = op
        for v, i in ((a, 0), (b, 1)):
            if hasattr(v, "links"):
                L(v, n.inputs[i])
            else:
                n.inputs[i].default_value = v
        return n.outputs[0]

    def num(op, a, b):
        n = N("ShaderNodeMath")
        n.operation = op
        for v, i in ((a, 0), (b, 1)):
            if hasattr(v, "links"):
                L(v, n.inputs[i])
            else:
                n.inputs[i].default_value = v
        return n.outputs[0]

    def mix(a, b, kind):
        n = N("ShaderNodeMix")
        n.data_type = kind
        on = [i for i in n.inputs if i.enabled]
        L(part.outputs[0], on[0])
        L(a, on[1])
        L(b, on[2])
        return next(o for o in n.outputs if o.enabled)

    rgb = vec("MULTIPLY", mix(tex[0].outputs["Color"], tex[1].outputs["Color"], "RGBA"), tint.outputs["Color"])
    alpha = num(
        "MULTIPLY", num("MINIMUM", num("DIVIDE", mix(tex[0].outputs["Alpha"], tex[1].outputs["Alpha"], "FLOAT"), part.outputs[1]), 1.0), tint.outputs["Alpha"]
    )
    alpha = num("MULTIPLY", alpha, num("MINIMUM", num("MAXIMUM", part.outputs[2], 0.0), 1.0))
    far = N("ShaderNodeGroup")
    far.node_tree = haze
    far.inputs["Color"].default_value = (0, 0, 0, 1)
    far.inputs["Strength"].default_value = 1.0
    L(rgb, far.inputs["Glow"])
    glow, clear, out = N("ShaderNodeEmission"), N("ShaderNodeBsdfTransparent"), N("ShaderNodeOutputMaterial")
    if system["blend"] == "additive":
        L(vec("MULTIPLY", far.outputs["Glow"], alpha), glow.inputs["Color"])
        add = N("ShaderNodeAddShader")
        L(clear.outputs[0], add.inputs[0])
        L(glow.outputs[0], add.inputs[1])
        L(add.outputs[0], out.inputs["Surface"])
    else:
        L(far.outputs["Glow"], glow.inputs["Color"])
        m2 = N("ShaderNodeMixShader")
        L(alpha, m2.inputs[0])
        L(clear.outputs[0], m2.inputs[1])
        L(glow.outputs[0], m2.inputs[2])
        L(m2.outputs[0], out.inputs["Surface"])
    m.surface_render_method, m.show_transparent_back, m.use_transparent_shadow = "BLENDED", True, True
    return m


looks = {}
for p, placed in enumerate(facts["placed"]):
    system = facts["systems"][placed["effect"]]
    longest = max(system["lifespan"]["min"], system["lifespan"]["max"])
    b = system.get("bursts")
    sent = (math.ceil(longest / max(b["wait"][0] + b["emit"][0], 0.1)) + 1) * b["emit"][1] if b else longest
    most = min(sum(math.ceil(e["rate"] * sent) + 2 for e in system["emitters"]), 4096)
    mesh = bpy.data.meshes.new(f"effect {placed['effect']}")
    C, E = space["CORNERS"], space["EACH"]
    mesh.from_pydata([(0, 0, 0)] * (most * E), [], [tuple(i * E + c for c in C[q : q + 4]) for i in range(most) for q in range(0, len(C), 4)])
    for layer in ("now", "next"):
        mesh.uv_layers.new(name=layer)
    mesh.attributes.new("tint", "FLOAT_COLOR", "POINT")
    mesh.attributes.new("extra", "FLOAT_VECTOR", "POINT")
    looks.setdefault(placed["effect"], None)
    looks[placed["effect"]] = looks[placed["effect"]] or look(system)
    mesh.materials.append(looks[placed["effect"]])
    o = bpy.data.objects.new(f"{placed['effect']} {p}", mesh)
    home.objects.link(o)
    o["effect"], o["most"], o["match"] = p, most, f"effect:{p}"
    o.visible_shadow = False
