import base64
from types import SimpleNamespace

import numpy
import pytest

import moving


def test_a_strength_is_its_segments_value_between_its_least_and_most():
    strength = {"min": 1, "max": 250, "clamp": True, "segments": [[0.8, 0, 0, 0, 1], [1e30, 0, 0, -5, 5]]}
    assert moving.function_at(strength, 0.3) == pytest.approx(250)
    assert moving.function_at(strength, 0.9) == pytest.approx(1 + 249 * 0.5)
    assert moving.function_at(strength, 1.0) == pytest.approx(1)


def packed(*numbers):
    return base64.b64encode(numpy.array(numbers, "<u2").tobytes()).decode()


def test_the_model_is_read_within_its_bounds():
    points, uvs, triangles = moving.geometry({
        "positions": packed(0, 0, 0, 65535, 65535, 65535, 0, 65535, 0), "bounds": {"min": [-1, 0, 2], "max": [1, 7, 4]},
        "uvs": packed(0, 0, 65535, 65535, 0, 65535), "uvBounds": {"min": [0, 0], "max": [1, 1]}, "indices": packed(0, 1, 2)})
    assert points[0] == pytest.approx((-1, 0, 2)) and points[1] == pytest.approx((1, 7, 4))
    assert uvs[1] == pytest.approx((1, 1)) and triangles.tolist() == [[0, 1, 2]]


def test_a_fall_stands_up_the_world_with_its_far_end_at_its_place():
    layer = {"scaleX": 1, "scaleY": 1, "offset": [0, 0, -7]}
    placed = {"position": (10, 20, 30), "up": (1, 0, 0), "fxScale": 5}
    foot, top = moving.stands(numpy.array([(0.0, 7.0, 0.0), (0.0, 0.0, 1.0)]), layer, placed, 3)
    assert foot == pytest.approx((10, 20, 30))
    assert top == pytest.approx((10 - 15, 20 + 7 * 5 * 3, 30)), "its width lies along the object's up"


def test_a_map_without_the_model_has_no_streaks():
    assert moving.add_streams(None, None, None, [], None, 1.0) == 0
    assert moving.add_streams(None, None, {"effects": {"models": {}}}, [{"effect": "energyStream"}], None, 1.0) == 0


class Tree:
    """As much of a node tree as the arithmetic needs."""

    def __init__(self):
        self.links, self.drivers = [], []
        self.nodes = SimpleNamespace(new=self.node, clear=lambda: None)
        self.joined = self.links
        tree = self

        class Links(list):
            def new(self, start, end):
                self[:] = [link for link in self if link.to_socket is not end]
                self.append(SimpleNamespace(from_socket=start, to_socket=end, from_node=start.node, to_node=end.node))
        self.links = Links()
        self.tree = tree

    def node(self, kind):
        made = SimpleNamespace(kind=kind, type={"ShaderNodeUVMap": "UVMAP", "ShaderNodeTexImage": "TEX_IMAGE"}.get(kind, kind))

        class Sockets(list):
            def __getitem__(self, key):
                return next(s for s in self if s.name == key) if isinstance(key, str) else list.__getitem__(self, key)

        def driver_add(_):
            self.drivers.append(SimpleNamespace(expression=""))
            return SimpleNamespace(driver=self.drivers[-1])
        socket = lambda name, value: SimpleNamespace(name=name, node=made, default_value=value, driver_add=driver_add)
        made.inputs = Sockets([socket("Vector", 0.0), socket("Color", (0.0,) * 4), socket("Strength", 0.0), socket("Surface", 0.0)])
        made.outputs = Sockets([socket("Color", 0.0), socket("Backfacing", 0.0), socket("Alpha", 0.0)])
        return made


def test_the_waves_run_by_the_files_time():
    tree = Tree()
    read, picture = tree.node("ShaderNodeUVMap"), tree.node("ShaderNodeTexImage")
    tree.links.new(read.outputs[0], picture.inputs["Vector"])
    moving.waves(SimpleNamespace(node_tree=tree), (("water_normal_scrolling_speed", (1.0,)), ("waterLayer1_normal_texture_transform", (0.15, 0.15, 0, 0)),
                                                   ("waterLayer1_scrolling", (0.25, 0.0))))
    (into,) = (link for link in tree.links if link.to_socket is picture.inputs["Vector"])
    assert into.from_node is not read and tree.drivers[0].expression == "frame / 24"
