# What the site writes over the picture, each with its own switch in the Match panel: the teams' outlines, the names and the rings on the floor, and the score, clock and
# kills as on a screen. Names and score lie on a pane just in front of the camera, so they are the same size from anywhere and over everything.
import json

import bpy
from bpy.app.handlers import persistent
from mathutils import Matrix, Vector

HOME = "Marks"
FEED_SECONDS, FEED_LINES = 8, 5
KEPT = {}


def home():
    return bpy.data.collections.get(HOME)


def begin():
    KEPT.clear()
    KEPT["facts"] = json.loads(home()["facts"])
    KEPT["parts"] = {o["mark"]: o for o in home().objects if "mark" in o}
    KEPT["rigs"] = {int(o["match"].split(":")[1]): o for o in bpy.data.objects if str(o.get("match", "")).startswith("rig:")}


def seen(o, on):
    if o.hide_render is on or o.hide_viewport is on:
        o.hide_render = o.hide_viewport = not on


def write(o, text, colours=None):
    """A text, and which of its materials each stretch of it has."""
    if o.data.body != text:
        o.data.body = text
        if colours:
            at = 0
            for length, slot in colours:
                for letter in o.data.body_format[at : at + length]:
                    letter.material_index = slot
                at += length


def outlines(scene, _=None):
    """The teams' outlines are shells round what the Spartans wear and hold."""
    for o in bpy.data.objects:
        shell = o.modifiers.get("Team outline") if o.type == "MESH" else None
        if shell and shell.show_render != scene.match_outlines:
            shell.show_render = shell.show_viewport = scene.match_outlines


def pick(self, context):
    outlines(context.scene)
    on_marks(context.scene, context.evaluated_depsgraph_get())


def clock(seconds):
    return f"{int(max(seconds, 0)) // 60}:{int(max(seconds, 0)) % 60:02d}"


@persistent
def on_marks(scene, depsgraph=None, *_):
    if not home() or depsgraph is None:
        return
    if not KEPT:
        begin()
    facts, parts, frame, camera = KEPT["facts"], KEPT["parts"], scene.frame_current, scene.camera
    if not camera or camera.type != "CAMERA":
        return
    corners = camera.data.view_frame(scene=scene)
    right, top, deep = (max(v[i] for v in corners) / -corners[0].z for i in (0, 1, 0))
    stand = camera.matrix_world.normalized()
    far = max(camera.data.clip_start * 1.5, 0.02)
    # A pixel of a picture 1080 high, on the pane
    pixel = top * far * 2 / 1080

    def put(o, x, y, size, nearer=0.0):
        """At so many pixels from the pane's middle, so many high."""
        near = pixel * (1 - nearer)
        o.matrix_world = stand @ Matrix.Translation((x * near, y * near, -far * (1 - nearer))) @ Matrix.Scale(size * near, 4)

    looked_through = int(camera.get("eyes of", -1))
    carrier = next((k for k, first, last in facts["carries"] if first <= frame <= last), None)
    alive = {p["id"]: any(first <= frame <= last for first, last in p["lives"]) for p in facts["players"]}
    for player in facts["players"]:
        k = player["id"]
        on = scene.match_names and alive[k] and k != looked_through
        name, back, ring, ball = parts[f"name {k}"], parts[f"name back {k}"], parts[f"ring {k}"], parts[f"ball ring {k}"]
        if on:
            rig = KEPT["rigs"][k].evaluated_get(depsgraph)
            bones = rig.pose.bones
            at = lambda bone: rig.matrix_world @ bones[bone].matrix.translation
            head, feet = at("b_head"), min((at("b_l_toe"), at("b_r_toe")), key=lambda v: v.z)
            middle = at("b_pelvis")
            ring.location = ball.location = (middle.x, middle.y, feet.z - 0.03)
            there = stand.inverted() @ (head + Vector((0, 0, 0.6)))
            seen(name, there.z < -0.5)
            seen(back, there.z < -0.5)
            if there.z < -0.5:
                put(name, there.x / -there.z * far / pixel, there.y / -there.z * far / pixel, 21)
                put(back, there.x / -there.z * far / pixel, there.y / -there.z * far / pixel, 21, -0.01)
        else:
            seen(name, False)
            seen(back, False)
        seen(ring, on)
        seen(ball, on and carrier == k)
    showing = scene.match_score
    for what, o in parts.items():
        if what.startswith("score"):
            seen(o, showing)
    if not showing:
        for i in range(FEED_LINES):
            seen(parts[f"feed {i}"], False)
            seen(parts[f"feed plate {i}"], False)
        return
    scores = [0, 0]
    for tick, team, score in facts["scores"]:
        if tick <= frame:
            scores[team] = score
    write(parts["score clock"], clock((frame - facts["start"]) / 30))
    put(parts["score clock"], 0, 540 - 58, 24, 0.02)
    put(parts["score plate"], 0, 540 - 48, 1)
    for team, side in ((0, -1), (1, 1)):
        write(parts[f"score points {team}"], str(scores[team]))
        put(parts[f"score points {team}"], side * 82, 540 - 62, 40, 0.02)
        put(parts[f"score name {team}"], side * 118, 540 - 55, 17, 0.02)
        mates = [p for p in facts["players"] if p["team"] == team]
        for i, player in enumerate(mates):
            pip = parts[f"score pip {player['id']}"]
            put(pip, side * (70 + i * 18), 540 - 81, 1, 0.02)
            pip.color = (1, 1, 1, 1) if alive[player["id"]] else (0.12, 0.12, 0.12, 1)
    names = {p["id"]: (p["name"], p["team"]) for p in facts["players"]}
    lately = [k for k in facts["kills"] if 0 <= frame - k[0] < FEED_SECONDS * 30][::-1][:FEED_LINES]
    for i in range(FEED_LINES):
        o = parts[f"feed {i}"]
        seen(o, i < len(lately))
        seen(parts[f"feed plate {i}"], i < len(lately))
        if i < len(lately):
            _, killer, victim, weapon = lately[i]
            pieces = [names[killer], (" killed ", 2), names[victim]] if killer in names else [names[victim], (" died", 2)]
            pieces += [(f"  · {weapon}", 2)] if weapon else []
            write(o, "".join(text for text, _ in pieces), [(len(text), slot) for text, slot in pieces])
            put(o, right / top * 540 - 28, 540 - 46 - i * 30, 17, 0.02)
            glass = parts[f"feed plate {i}"]
            put(glass, right / top * 540 - 18, 540 - 46 - i * 30, 1)
            # As wide as its words: about half as many letters' heights, told here because the text is measured only later
            glass.matrix_world = glass.matrix_world @ Matrix.Diagonal((0.5 * 17 * len(o.data.body) + 22, 1, 1, 1))


class MATCH_PT_marks(bpy.types.Panel):
    bl_idname, bl_label, bl_space_type, bl_region_type, bl_category = "MATCH_PT_marks", "Over the picture", "VIEW_3D", "UI", "Match"

    @classmethod
    def poll(cls, context):
        return home() is not None

    def draw(self, context):
        for which in ("match_outlines", "match_names", "match_score"):
            self.layout.prop(context.scene, which)


@persistent
def on_marks_load(*_):
    KEPT.clear()


def register():
    for handler, own in ((bpy.app.handlers.frame_change_post, on_marks), (bpy.app.handlers.load_post, on_marks_load)):
        for old in [h for h in handler if h.__name__ == own.__name__]:
            handler.remove(old)
        handler.append(own)
    if hasattr(bpy.types, "MATCH_PT_marks"):
        bpy.utils.unregister_class(bpy.types.MATCH_PT_marks)
    bpy.utils.register_class(MATCH_PT_marks)
    bpy.types.Scene.match_outlines = bpy.props.BoolProperty(name="Team outlines", default=False, update=pick)
    bpy.types.Scene.match_names = bpy.props.BoolProperty(name="Names and rings", default=False, update=pick)
    bpy.types.Scene.match_score = bpy.props.BoolProperty(name="Score, clock and kills", default=False, update=pick)


register()
