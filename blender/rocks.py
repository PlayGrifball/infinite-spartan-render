"""A rock's Blender material: a shader node for each step of forge.rock_surface, which works a rock's surface out as
the game's rock shader does. No bpy here: the node tree, the Principled BSDF and the pictures are court.py's."""
import forge

# The game's two sets of texture coordinates, by the names Ekur's model import gives them
UVS = ("UV0", "UV1")
COLOUR, EMISSION, STRENGTH = "Base Color", "Emission Color", "Emission Strength"
MATHS = {"add": "ADD", "sub": "SUBTRACT", "mul": "MULTIPLY", "div": "DIVIDE", "below": "LESS_THAN", "root": "SQRT"}
PLAIN = ((1.0, 1.0), (0.0, 0.0))


class Graph:
    """The nodes of one rock material. `picture(path, side)` gives a picture as the shader reads it, scaled down to
    `side` when given; `work` is the side the rock is baked at."""

    def __init__(self, tree, rock, picture, work):
        self.nodes, self.links = tree.nodes, tree.links
        self.rock, self.image, self.work = rock, picture, work
        self.made, self.read = [], {}
        self.leaves = {"value": self.value, "picture": self.channel, forge.SURFACE: self.surface, forge.MACRO: self.macro,
                       "frame": self.frame, "part": self.part, "sat": self.sat}

    def new(self, kind, operation=None):
        node = self.nodes.new(kind)
        if operation:
            node.operation = operation
        return node

    def coordinates(self, second, frame):
        """A set of the mesh's coordinates, repeated as the game repeats a picture over them."""
        source = self.new("ShaderNodeUVMap")
        source.uv_map = UVS[1 if second else 0]
        times, plus = forge.repeats(*frame)
        placed = self.new("ShaderNodeMapping")
        placed.inputs["Scale"].default_value = (*times, 1.0)
        placed.inputs["Location"].default_value = (*plus, 0.0)
        self.links.new(source.outputs["UV"], placed.inputs["Vector"])
        return placed.outputs["Vector"]

    def source(self, which):
        """A picture's image and the coordinates it is read through: the mask and the rock's own normals as they are,
        a layer's control or normal picture no finer than the bake has texels for one repeat."""
        if len(which) == 1:
            return self.image(self.rock.mask if which[0] == forge.MASK else self.rock.macro, None), self.coordinates(True, PLAIN)
        layer = self.rock.layers[which[1]]
        path, frame = (layer.control, layer.frame) if which[0] == forge.CONTROL else (layer.bumps, layer.bumps_frame)
        side = forge.rock_picture_side(self.work, max(self.image(path, None).size), max(frame[0]))
        return self.image(path, side), self.coordinates(layer.second, frame)

    def picture(self, which):
        """A picture's node and its channels apart, made once."""
        if which not in self.read:
            node = self.new("ShaderNodeTexImage")
            node.image, coordinates = self.source(which)
            self.links.new(coordinates, node.inputs["Vector"])
            split = self.new("ShaderNodeSeparateColor")
            self.links.new(node.outputs["Color"], split.inputs["Color"])
            self.read[which] = (node, split)
        return self.read[which]

    def vector(self, *parts):
        joined = self.new("ShaderNodeCombineXYZ")
        for socket, part in zip(joined.inputs, parts):
            self.links.new(part, socket)
        return joined.outputs["Vector"]

    def apart(self, source):
        split = self.new("ShaderNodeSeparateXYZ")
        self.links.new(source, split.inputs["Vector"])
        return split.outputs

    def scaled(self, source, times, plus):
        """A vector times a number plus a number, on each axis."""
        node = self.new("ShaderNodeVectorMath", "MULTIPLY_ADD")
        node.inputs[1].default_value, node.inputs[2].default_value = (times,) * 3, (plus,) * 3
        self.links.new(source, node.inputs[0])
        return node.outputs["Vector"]

    def unit(self, source):
        node = self.new("ShaderNodeVectorMath", "NORMALIZE")
        self.links.new(source, node.inputs[0])
        return node.outputs["Vector"]

    def value(self, number):
        node = self.new("ShaderNodeValue")
        node.outputs["Value"].default_value = number
        return node.outputs["Value"]

    def channel(self, which, channel):
        node, split = self.picture(which)
        return node.outputs["Alpha"] if channel == 3 else split.outputs[channel]

    def surface(self):
        return self.apart(self.new("ShaderNodeNewGeometry").outputs["Normal"])

    def macro(self):
        """The rock's own normal: the picture stores the model's x, y and z as 0..1, the object carries them into the world."""
        world = self.new("ShaderNodeVectorTransform")
        world.vector_type, world.convert_from, world.convert_to = "VECTOR", "OBJECT", "WORLD"
        self.links.new(self.scaled(self.picture((forge.MACRO,))[0].outputs["Color"], 2.0, -1.0), world.inputs["Vector"])
        return self.apart(self.unit(world.outputs["Vector"]))

    def frame(self, layer, *parts):
        """A tangent normal as a normal picture's colour, through the frame of the coordinates its layer is read through."""
        bumps = self.new("ShaderNodeNormalMap")
        bumps.uv_map = UVS[1 if self.rock.layers[layer].second else 0]
        self.links.new(self.scaled(self.vector(*(self.made[i] for i in parts)), 0.5, 0.5), bumps.inputs["Color"])
        return self.apart(bumps.outputs["Normal"])

    def part(self, vector, axis):
        return self.made[vector][axis]

    def sat(self, step):
        node = self.new("ShaderNodeClamp")
        self.links.new(self.made[step], node.inputs["Value"])
        return node.outputs["Result"]

    def math(self, operation, *steps):
        node = self.new("ShaderNodeMath", MATHS[operation])
        for socket, step in zip(node.inputs, steps):
            self.links.new(self.made[step], socket)
        return node.outputs["Value"]

    def build(self, shader):
        """Every step's node, and the surface into the Principled BSDF: its colour, its normal (a unit long) and its
        roughness; its occlusion, roughness and (no) metal are its emission, for the one pass that bakes the three."""
        sums, surface = forge.rock_surface(self.rock)
        for operation, *arguments in sums.steps:
            self.made.append(self.leaves[operation](*arguments) if operation in self.leaves else self.math(operation, *arguments))
        of = lambda steps: self.vector(*(self.made[i] for i in steps))
        self.links.new(of(surface.colour), shader.inputs[COLOUR])
        self.links.new(self.unit(of(surface.normal)), shader.inputs["Normal"])
        self.links.new(self.made[surface.rough], shader.inputs["Roughness"])
        self.links.new(self.vector(self.made[surface.shade], self.made[surface.rough], self.value(0.0)), shader.inputs[EMISSION])
        shader.inputs[STRENGTH].default_value = 1.0
