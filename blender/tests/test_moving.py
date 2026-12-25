import base64
from types import SimpleNamespace

import numpy
import pytest

import moving
from fake_blender import Tree, blender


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


def test_the_waves_run_by_the_files_time():
    tree = Tree()
    read, picture = tree.node("ShaderNodeUVMap"), tree.node("ShaderNodeTexImage")
    tree.links.new(read.outputs[0], picture.inputs["Vector"])
    moving.waves(SimpleNamespace(node_tree=tree), (("water_normal_scrolling_speed", (1.0,)), ("waterLayer1_normal_texture_transform", (0.15, 0.15, 0, 0)),
                                                   ("waterLayer1_scrolling", (0.25, 0.0))))
    (into,) = (link for link in tree.links if link.to_socket is picture.inputs["Vector"])
    assert into.from_node is not read and tree.drivers[0].expression == "frame / 24"


def stream(**more):
    level = {"min": 1, "max": 2, "segments": [[1, 0, 0, 0, 1]]}
    constants = {f"{name}{what}": 1 for name in ("tex01", "tex02", "texAlpha", "texAlpha02") for what in ("Pow", "Mult")}
    layer = {"color": "primary", "offset": [0, 0, -7], "scaleX": 1, "scaleY": 1, "intensity": level, "alpha": 1, "alpha2": level, "pictures": [1, 2, 3, 4, 5, 6],
             "scroll": [{"picture": 0, "v": -1}], "material": {"transforms": [[1, 1, 0, 0]] * 5, "constants": {
                 **constants, "distortTex01": True, "distortTex02": False, "tex01DistMultiplier": 0.1, "distortionXStrength": 0.025, "yDistortionPower": 0.08}}, **more}
    mesh = {"positions": packed(*[0] * 9), "bounds": {"min": [0] * 3, "max": [1] * 3}, "uvs": packed(*[0] * 6), "uvBounds": {"min": [0] * 2, "max": [1] * 2}, "indices": packed(0, 1, 2)}
    return {"beam": {"pictures": {"distortion": "shared"}}, "effects": {"unitMeters": 3, "modelPictures": {str(k): f"own {k}" for k in (1, 2, 3, 5)}, "models": {
        "energyStream": {"mesh": mesh, "layers": [layer], "beamPictures": {"4": "distortion"}}}}}


FALL = {"effect": "energyStream", "position": (0, 0, 0), "up": (0, 1, 0), "fxScale": 1, "primary": (0.5, 0.25, 0.0), "secondary": (0, 0, 0)}


def test_a_waterfall_is_drawn_with_its_five_pictures_and_casts_no_shadow():
    bpy, placed, collection = blender()
    asked = []
    count = moving.add_streams(bpy, collection, stream(), [FALL, {"effect": "birds"}], lambda uri, plain: asked.append((uri, plain)) or uri, 0.5)
    assert count == 1 and asked == [("own 1", False), ("own 2", False), ("own 3", False), ("shared", True), ("own 5", False)]
    material = placed[0].data.materials[0]
    tree = material.node_tree
    assert {node.image for node in tree.made if node.type == "TEX_IMAGE"} == {uri for uri, _ in asked}
    out = next(node for node in tree.made if node.kind == "ShaderNodeOutputMaterial")
    assert tree.into(out.inputs["Surface"]).kind == "ShaderNodeAddShader" and material.surface_render_method == "BLENDED"
    assert placed[0].visible_shadow is False and placed[0].data.uv == pytest.approx([0, 1] * 3)


def test_a_layer_that_is_black_or_lacks_a_picture_is_not_drawn():
    bpy, placed, collection = blender()
    load = lambda uri, plain: uri
    assert moving.add_streams(bpy, collection, stream(color="secondary"), [FALL], load, 1.0) == 0
    assert moving.add_streams(bpy, collection, stream(pictures=[1, 2, 3, 4, 9]), [FALL], load, 1.0) == 0
    assert placed == []
