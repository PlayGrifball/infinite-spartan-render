# The camera's brightness as the game and the site have it: darker views are brought up, by how much of what is seen lies in the sun, in the shade or is sky.
# Looked for with a ray for each of the game's 11 by 7 parts of the picture; the numbers are fitted to what the site picks at 60 places.
import math

import bpy
from bpy.app.handlers import persistent
from mathutils import Vector

ACROSS, DOWN = 11, 7
WEIGHTS = {"corner": 30, "row": 123, "column": 59, "inside": 255}
SUN, SHADE, COVERED, SKY, PANE = 4.336, 3.093, 0.432, 4.023, 0.521
LEAST, MOST = -1.0, 0.8
SEEN, EACH_FRAME = {}, 1
RAYS = 0.07


def through(scene, depsgraph, at, way, far=20000.0):
    """The first solid thing a ray meets, past glass, light and water: (place, normal) or None."""
    panes = 0
    for _ in range(8):
        hit, place, normal, _, o, _ = scene.ray_cast(depsgraph, at, way, distance=far)
        if not hit:
            return None, panes
        kind = o.get("match", "") if o else ""
        slots = o.material_slots if o else ()
        if kind.startswith(("effect", "beam", "ballr")) or any(
            s.material and (s.material.surface_render_method == "BLENDED" or "hardlight" in s.material.name or "own share" in s.material.node_tree.nodes)
            for s in slots
        ):
            at, panes = place + way * 0.02, panes + (0 if kind or any(s.material and "own share" in s.material.node_tree.nodes for s in slots) else 1)
            continue
        return (place, normal if normal.dot(way) < 0 else -normal), panes
    return None, panes


def part(scene, camera, i, j, depsgraph=None):
    """What a part of the picture shows: (its weight, whether it is sky, how straight the sun falls on it, how far up it faces, whether it lies under
    something, through how many panes it is seen)."""
    depsgraph = depsgraph or bpy.context.evaluated_depsgraph_get()
    turn, eye = camera.matrix_world.to_quaternion(), camera.matrix_world.translation
    frame = camera.data.view_frame(scene=scene)
    right, top, deep = max(v.x for v in frame), max(v.y for v in frame), -frame[0].z
    edge_x, edge_y = i in (0, ACROSS - 1), j in (0, DOWN - 1)
    weight = WEIGHTS["corner" if edge_x and edge_y else "row" if edge_y else "column" if edge_x else "inside"]
    way = (turn @ Vector((((i + 0.5) / ACROSS * 2 - 1) * right / deep, ((j + 0.5) / DOWN * 2 - 1) * top / deep, -1))).normalized()
    hit, panes = through(scene, depsgraph, eye, way)
    if hit is None:
        return weight, 1, 0.0, 0.0, 0, panes
    place, normal = hit
    off, sun = place + normal * 0.03, bpy.data.objects["sun"].matrix_world.to_quaternion() @ Vector((0, 0, 1))
    straight = max(0.0, normal.dot(sun))
    if straight and through(scene, depsgraph, off, sun, 2000.0)[0]:
        straight = 0.0
    return weight, 0, straight, normal.z, 1 if through(scene, depsgraph, off, Vector((0, 0, 1)), 300.0)[0] else 0, panes


def parts(scene, camera, depsgraph=None):
    depsgraph = depsgraph or bpy.context.evaluated_depsgraph_get()
    return [part(scene, camera, i, j, depsgraph) for j in range(DOWN) for i in range(ACROSS)]


def stops(seen, sun=None, shade=None, covered=None, sky=None):
    sun, shade, covered, sky = (own if v is None else v for v, own in ((sun, SUN), (shade, SHADE), (covered, COVERED), (sky, SKY)))
    total = mean = logs = 0.0
    for weight, is_sky, straight, up, under, panes in seen:
        light = sky if is_sky else sun * straight + shade * (0.6 + 0.4 * up) * (covered if under else 1.0)
        light = min(4.0, max(light * PANE ** min(panes, 3), 1 / 64))
        total, mean, logs = total + weight, mean + weight * light, logs + weight * math.log2(light)
    return max(LEAST, min(MOST, -0.5 - 0.5 * math.log2(mean / total) - 0.5 * logs / total))


def only_watched():
    """Whether the film is being played in Blender's window, not made into pictures: some of the work is then left out."""
    windows = bpy.context.window_manager.windows if bpy.context.window_manager else ()
    return any(w.screen.is_animation_playing for w in windows)


def tell_floor(scene):
    """How wide and tall the camera's picture is, for the floor's mirror: it shows only what is in the picture (floor_build.py)."""
    corners = scene.camera.data.view_frame(scene=scene)
    shape = {"picture wide": 0.5 * -corners[0].z / max(v.x for v in corners), "picture tall": 0.5 * -corners[0].z / max(v.y for v in corners)}
    for material in SEEN.setdefault("floors", [m for m in bpy.data.materials if m.node_tree and "picture wide" in m.node_tree.nodes]):
        for name, value in shape.items():
            out = material.node_tree.nodes[name].outputs[0]
            if abs(out.default_value - value) > 1e-4:
                out.default_value = value


def tell_rays(scene):
    """Where the sun stands on the picture and how straight it is looked at, for its rays (sky_build.py); none with it behind the camera."""
    look = bpy.data.node_groups.get("Look")
    beams = look and look.nodes.get("sun beams")
    if not beams:
        return
    corners = scene.camera.data.view_frame(scene=scene)
    way = scene.camera.matrix_world.to_quaternion().inverted() @ (bpy.data.objects["sun"].matrix_world.to_quaternion() @ Vector((0, 0, 1)))
    strength, place = 0.0, None
    if way.z < -1e-4:
        deep = -corners[0].z / -way.z
        place = (0.5 + way.x * deep / max(v.x for v in corners) / 2, 0.5 + way.y * deep / max(v.y for v in corners) / 2)
        strength = RAYS * -way.z
    strong = look.nodes["rays"].outputs[0]
    if abs(strong.default_value - strength) > 1e-4:
        strong.default_value = strength
    if place:
        at = beams.inputs["Sun Position"]
        if abs(at.default_value[0] - place[0]) + abs(at.default_value[1] - place[1]) > 1e-4:
            at.default_value[0], at.default_value[1] = place


@persistent
def on_light(scene, depsgraph=None, *_):
    # (the scene as it has just been worked out: to have it worked out again in here brings Blender down)
    if depsgraph is None:
        return
    if scene.camera and scene.camera.type == "CAMERA":
        tell_floor(scene)
        tell_rays(scene)
    if only_watched() and scene.frame_current % 2:
        return
    look = bpy.data.node_groups.get("Look")
    if not look or "brightness" not in look.nodes or not scene.camera:
        return
    own = getattr(scene, "match_light", "GAME") != "GAME" or not scene.get("auto brightness", True)
    # The game's eye takes a moment, but not after a cut or a jump in time
    # and a few parts are looked at anew each frame, in turn, while the film goes on
    before, last = scene.get("brightness", 0.0), scene.get("brightness frame", -10)
    going = 0 < scene.frame_current - last <= 2 and SEEN.get("camera") == scene.camera.name
    if not own:
        if not going:
            SEEN["parts"], SEEN["camera"], SEEN["next"] = parts(scene, scene.camera, depsgraph), scene.camera.name, 0
        else:
            for _ in range(EACH_FRAME):
                n = SEEN["next"] = (SEEN["next"] + 31) % (ACROSS * DOWN)
                SEEN["parts"][n] = part(scene, scene.camera, n % ACROSS, n // ACROSS, depsgraph)
    wanted = 0.0 if own else stops(SEEN["parts"]) - LEAST
    if going:
        wanted = before + max(-0.1, min(0.1, (wanted - before) * 1.5 * (scene.frame_current - last) / 30))
    scene["brightness"], scene["brightness frame"] = wanted, scene.frame_current
    # (each change has Blender make the picture's last steps anew: not for what no eye sees)
    if abs(look.nodes["brightness"].inputs["Exposure"].default_value - wanted) > 0.01:
        look.nodes["brightness"].inputs["Exposure"].default_value = wanted


for old in [h for h in bpy.app.handlers.frame_change_post if h.__name__ == "on_light"]:
    bpy.app.handlers.frame_change_post.remove(old)
bpy.app.handlers.frame_change_post.append(on_light)
