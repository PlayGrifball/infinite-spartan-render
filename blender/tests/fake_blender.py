"""As much of bpy as the files that draw a Blender file's own things need: node trees whose links know both ends, pictures, meshes and objects."""
from types import SimpleNamespace

import numpy

TYPES = {"ShaderNodeUVMap": "UVMAP", "ShaderNodeTexImage": "TEX_IMAGE"}
NUMBERS = ("Fac", "Strength", "Backfacing", "Alpha", "Value", "Roughness", "Metallic", "Emission Strength")


class Socket:
    def __init__(self, name, node, driver_add):
        self.name, self.node, self.driver_add = name, node, driver_add
        self.default_value = 0.0 if name in NUMBERS else (0.0,) * 4
        self.links = []


class Sockets(list):
    """A node's sockets, by name or number."""

    def __getitem__(self, key):
        return next(s for s in self if s.name == key) if isinstance(key, str) else list.__getitem__(self, key)


class Links(list):
    def new(self, start, end):
        self[:] = [link for link in self if link.to_socket is not end]
        self.append(SimpleNamespace(from_socket=start, to_socket=end, from_node=start.node, to_node=end.node))
        end.links = self[-1:]


class Tree:
    def __init__(self):
        self.links, self.drivers, self.made = Links(), [], []
        self.nodes = SimpleNamespace(new=self.node, clear=self.made.clear, get=lambda name: next((n for n in self.made if getattr(n, "name", None) == name), None))

    def node(self, kind):
        made = SimpleNamespace(kind=kind, type=TYPES.get(kind, kind), image=None)

        def driver_add(_):
            self.drivers.append(SimpleNamespace(expression=""))
            return SimpleNamespace(driver=self.drivers[-1])

        made.inputs = Sockets(Socket(name, made, driver_add) for name in ("Vector", "Color", "Strength", "Surface", "Base Color", "Roughness", "Metallic",
                                                                                     "Emission Color", "Emission Strength", "Normal", "Value"))
        made.outputs = Sockets(Socket(name, made, driver_add) for name in ("Color", "Backfacing", "Alpha"))
        self.made.append(made)
        return made

    def into(self, socket):
        return next((link.from_node for link in self.links if link.to_socket is socket), None)


class Image:
    def __init__(self, name, width, height):
        self.name, self.size, self.packed = name, (width, height), False
        self.colorspace_settings, self.values = SimpleNamespace(name=""), numpy.ones(width * height * 4, numpy.float32)
        self.pixels = SimpleNamespace(foreach_get=lambda into: into.__setitem__(slice(None), self.values),
                                      foreach_set=lambda values: setattr(self, "values", numpy.array(values)))

    def pack(self):
        self.packed = True

    def update(self):
        """Blender's own picture is told that its pixels changed; this one has no copy of them."""


class Mesh:
    def __init__(self, name):
        self.name, self.materials, self.uv = name, [], None
        self.uv_layers = SimpleNamespace(new=lambda name: SimpleNamespace(data=SimpleNamespace(foreach_set=lambda _, values: setattr(self, "uv", list(values)))))

    def from_pydata(self, points, _, faces):
        self.points, self.faces = points, faces


def blender(side=4):
    """(bpy, the collection's objects)"""
    images = SimpleNamespace(new=lambda name, width, height, **_: Image(name, width, height), load=lambda path: Image(path, side, side), remove=lambda image: None)
    data = SimpleNamespace(images=images, materials=SimpleNamespace(new=lambda name: SimpleNamespace(name=name, node_tree=Tree())), meshes=SimpleNamespace(new=Mesh),
                           objects=SimpleNamespace(new=lambda name, mesh: SimpleNamespace(name=name, data=mesh)))
    placed = []
    return SimpleNamespace(data=data), placed, SimpleNamespace(objects=SimpleNamespace(link=placed.append))
