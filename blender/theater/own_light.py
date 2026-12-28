"""own_light.py: light that can be changed beside the game's own (match_play.py's "Light"): a switch in the groups every surface's light and haze come from, and in the sky."""

import bpy

SWITCH = "own light"
scene = bpy.context.scene


def switch(tree):
    made = tree.nodes.new("ShaderNodeValue")
    made.name = made.label = SWITCH
    made.outputs[0].default_value = 0.0
    return made.outputs[0]


def between(tree, factor, game, own, socket, colour):
    """Puts the game's `game` or, with the switch on, `own` into a socket."""
    mix = tree.nodes.new("ShaderNodeMix")
    mix.data_type, mix.clamp_factor = "RGBA" if colour else "FLOAT", True
    inputs = [i for i in mix.inputs if i.enabled]
    tree.links.new(factor, inputs[0])
    for value, into in ((game, inputs[1]), (own, inputs[2])):
        if hasattr(value, "links"):
            tree.links.new(value, into)
        else:
            into.default_value = value
    tree.links.new(next(o for o in mix.outputs if o.enabled), socket)


def ends(tree):
    return next(n for n in tree.nodes if n.type == "GROUP_INPUT"), next(n for n in tree.nodes if n.type == "GROUP_OUTPUT")


# Every surface's light comes from this one group: with the switch on it hands its colour and metal through, for Blender's own lamps to light
baked = bpy.data.node_groups["baked light"]
baked.interface.new_socket(name="Metal", in_out="OUTPUT", socket_type="NodeSocketFloat")
given, gives = ends(baked)
on = switch(baked)
for name, own, colour in (("Light", (0, 0, 0, 1), True), ("Base", given.outputs["Color"], True), ("IOR", 1.5, False), ("Tint", (1, 1, 1, 1), True)):
    between(baked, on, gives.inputs[name].links[0].from_socket, own, gives.inputs[name], colour)
between(baked, on, 0.0, given.outputs["Metallic"], gives.inputs["Metal"], False)
metals = 0
for material in bpy.data.materials:
    tree = material.node_tree
    for node in [n for n in tree.nodes if n.type == "GROUP" and n.node_tree is baked] if tree else ():
        for shader in {l.to_node for l in node.outputs["Base"].links if l.to_node.type == "BSDF_PRINCIPLED"}:
            tree.links.new(node.outputs["Metal"], shader.inputs["Metallic"])
            metals += 1
haze = bpy.data.node_groups["distance haze"]
(given, gives), on = ends(haze), switch(haze)
for name, own in (("Color", given.outputs["Color"]), ("Glow", haze.nodes["Vector Math.001"].outputs["Vector"])):
    between(haze, on, gives.inputs[name].links[0].from_socket, own, gives.inputs[name], True)
world = scene.world.node_tree
on, sky, strength = switch(world), world.nodes.new("ShaderNodeTexSky"), world.nodes.new("ShaderNodeVectorMath")
sky.name, sky.sun_disc, strength.name, strength.operation = "own sky", False, "own sky strength", "SCALE"
world.links.new(sky.outputs[0], strength.inputs[0])
back = next(n for n in world.nodes if n.type == "BACKGROUND")
between(world, on, back.inputs["Color"].links[0].from_socket, strength.outputs[0], back.inputs["Color"], True)
sun = bpy.data.objects["sun"]
sun.rotation_mode = "QUATERNION"
scene["game sun"] = [*sun.matrix_world.to_quaternion(), sun.data.energy, *sun.data.color, sun.data.specular_factor, sun.data.angle]
# What moves on the map goes at the film's speed
for tree in [m.node_tree for m in bpy.data.materials if m.node_tree] + list(bpy.data.node_groups):
    for d in tree.animation_data.drivers if tree.animation_data else ():
        if d.driver.expression == "frame / 24":
            d.driver.expression = "frame / 30"
for other in [each for each in bpy.data.scenes if each is not scene]:
    bpy.data.scenes.remove(other)
print("OWN LIGHT built", metals, "surfaces", flush=True)
