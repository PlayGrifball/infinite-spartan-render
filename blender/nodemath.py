"""Arithmetic as Blender's shader nodes: a formula written in Python with + - * / makes the nodes that compute it.

A shader of the game's is ported once (walls.py) and written as it reads in its bytecode, not as a drawing of nodes. A number
of it is a Wire: an output of a node, one number wide or three. Plain numbers are worked out here and make no node."""
import math

ONE, THREE = 1, 3
_OPERATIONS = {"ADD": lambda a, b: a + b, "SUBTRACT": lambda a, b: a - b, "MULTIPLY": lambda a, b: a * b,
               "DIVIDE": lambda a, b: a / b if b else 0.0, "MINIMUM": min, "MAXIMUM": max,
               "POWER": lambda a, b: a ** b if a > 0 or b == int(b) and a else float(b == 0), "GREATER_THAN": lambda a, b: float(a > b),
               "ARCTAN2": math.atan2}


class Wire:
    """An output of a node (`width` numbers), which arithmetic goes on from."""

    def __init__(self, nodes, socket, width=ONE):
        self.nodes, self.socket, self.width = nodes, socket, width

    def __add__(self, other):
        return self.nodes.math("ADD", self, other)

    def __radd__(self, other):
        return self.nodes.math("ADD", other, self)

    def __sub__(self, other):
        return self.nodes.math("SUBTRACT", self, other)

    def __rsub__(self, other):
        return self.nodes.math("SUBTRACT", other, self)

    def __mul__(self, other):
        return self.nodes.math("MULTIPLY", self, other)

    def __rtruediv__(self, other):
        return self.nodes.math("DIVIDE", other, self)

    def __rmul__(self, other):
        return self.nodes.math("MULTIPLY", other, self)

    def __truediv__(self, other):
        return self.nodes.math("DIVIDE", self, other)


class Pair:
    """Two numbers (texture coordinates), each a Wire or a plain one."""

    def __init__(self, x, y):
        self.x, self.y = x, y

    def _with(self, other, how):
        other = other if isinstance(other, Pair) else Pair(*other) if isinstance(other, (tuple, list)) else Pair(other, other)
        return Pair(how(self.x, other.x), how(self.y, other.y))

    def __add__(self, other):
        return self._with(other, lambda a, b: a + b)

    def __sub__(self, other):
        return self._with(other, lambda a, b: a - b)

    def __mul__(self, other):
        return self._with(other, lambda a, b: a * b)

    __radd__, __rmul__ = __add__, __mul__


class Nodes:
    """Makes the nodes of a material's tree (`tree`: a bpy ShaderNodeTree)."""

    def __init__(self, tree):
        self.tree, self._parts = tree, {}

    def node(self, kind, **settings):
        made = self.tree.nodes.new(kind)
        for name, value in settings.items():
            setattr(made, name, value)
        return made

    def put(self, value, socket):
        """A Wire, a number or three into an input."""
        if isinstance(value, Wire):
            self.tree.links.new(value.socket, socket)
        elif isinstance(value, (tuple, list)):
            socket.default_value = tuple(value) + (1.0,) * (len(socket.default_value) - len(value))
        elif hasattr(socket.default_value, "__len__"):
            socket.default_value = (value,) * len(socket.default_value)
        else:
            socket.default_value = value

    @staticmethod
    def width(value):
        return value.width if isinstance(value, Wire) else THREE if isinstance(value, (tuple, list)) else ONE

    def math(self, operation, a, b):
        if not isinstance(a, Wire) and not isinstance(b, Wire):
            if THREE not in (self.width(a), self.width(b)):
                return _OPERATIONS[operation](a, b)
            a, b = ((v,) * 3 if self.width(v) == ONE else v for v in (a, b))
            return tuple(_OPERATIONS[operation](x, y) for x, y in zip(a, b))
        wide = THREE in (self.width(a), self.width(b))
        made = self.node("ShaderNodeVectorMath" if wide else "ShaderNodeMath", operation=operation)
        self.put(a, made.inputs[0])
        self.put(b, made.inputs[1])
        return Wire(self, made.outputs[0], THREE if wide else ONE)

    def least(self, a, b):
        return self.math("MINIMUM", a, b)

    def most(self, a, b):
        return self.math("MAXIMUM", a, b)

    def clamp(self, value):
        return self.least(self.most(value, 0.0), 1.0)

    def over(self, a, b):
        """1 where a is more than b, else 0."""
        return self.math("GREATER_THAN", a, b)

    def angle(self, y, x):
        """The angle of (x, y) round the middle, from the way of x."""
        return self.math("ARCTAN2", y, x)

    def mix(self, a, b, share):
        return a + (b + a * -1.0) * share if isinstance(a, Wire) else self.math("ADD", a, self.math("MULTIPLY", self.math("SUBTRACT", b, a), share))

    def power(self, value, exponent):
        """`value` (0 or more) to a plain power, each of its numbers alone."""
        if self.width(value) == THREE:
            return self.join(*(self.power(self.part(value, i), exponent) for i in range(3)))
        return self.math("POWER", value, exponent)

    def _of_one(self, operation, plain, value):
        if not isinstance(value, Wire):
            return plain(value)
        made = self.node("ShaderNodeMath", operation=operation)
        self.put(value, made.inputs[0])
        return Wire(self, made.outputs[0])

    def sine(self, value):
        return self._of_one("SINE", math.sin, value)

    def floor(self, value):
        return self._of_one("FLOOR", math.floor, value)

    def dot(self, a, b):
        made = self.node("ShaderNodeVectorMath", operation="DOT_PRODUCT")
        self.put(a, made.inputs[0])
        self.put(b, made.inputs[1])
        return Wire(self, made.outputs["Value"])

    def half(self, a, b):
        """The way half between two."""
        made = self.node("ShaderNodeVectorMath", operation="NORMALIZE")
        self.put(a + b, made.inputs[0])
        return Wire(self, made.outputs[0], THREE)

    def join(self, x, y, z):
        made = self.node("ShaderNodeCombineXYZ")
        for value, socket in zip((x, y, z), made.inputs):
            self.put(value, socket)
        return Wire(self, made.outputs[0], THREE)

    def part(self, value, i):
        """One of three numbers."""
        if not isinstance(value, Wire):
            return value[i]
        if value.socket not in self._parts:
            made = self.node("ShaderNodeSeparateXYZ")
            self.put(value, made.inputs[0])
            self._parts[value.socket] = made
        return Wire(self, self._parts[value.socket].outputs[i])
