# What the site writes over the picture, each with its own switch in the Match panel: the teams' outlines, the names and the rings on the floor, and the score, clock and
# kills as on a screen; and the medals of whom the camera is with. Names and score lie on a pane just in front of the camera, so they are the same size from anywhere and over everything.
import json

import bpy
from bpy.app.handlers import persistent
from mathutils import Matrix, Vector

HOME = "Marks"
FEED_SECONDS, FEED_LINES = 8, 5
MEDALS = 5
KEPT = {}


def home():
    return bpy.data.collections.get(HOME)


def begin():
    KEPT.clear()
    KEPT["facts"] = json.loads(home()["facts"])
    KEPT["medals"] = json.loads(home()["medals"]) if "medals" in home() else None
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


class Pane:
    """The pane right before the camera that the marks are on, in pixels of a picture 1080 high, from its middle."""

    def __init__(self, scene):
        camera, corners = scene.camera, scene.camera.data.view_frame(scene=scene)
        self.right, self.top = (max(v[i] for v in corners) / -corners[0].z for i in (0, 1))
        self.stand, self.far = camera.matrix_world.normalized(), max(camera.data.clip_start * 1.5, 0.02)
        self.pixel, self.edge = self.top * self.far * 2 / 1080, self.right / self.top * 540

    def put(self, o, x, y, size, nearer=0.0):
        """At so many pixels from the pane's middle, so many high."""
        near = self.pixel * (1 - nearer)
        o.matrix_world = self.stand @ Matrix.Translation((x * near, y * near, -self.far * (1 - nearer))) @ Matrix.Scale(size * near, 4)

    def place(self, at):
        """Where a place in the world is on the pane; None behind the camera."""
        there = self.stand.inverted() @ at
        return (there.x / -there.z * self.far / self.pixel, there.y / -there.z * self.far / self.pixel) if there.z < -0.5 else None


def name_of(k, pane, depsgraph, on, has_ball):
    """A player's name over the head and the ring on the floor under them."""
    parts = KEPT["parts"]
    name, back, ring, ball = parts[f"name {k}"], parts[f"name back {k}"], parts[f"ring {k}"], parts[f"ball ring {k}"]
    where = None
    if on:
        rig = KEPT["rigs"][k].evaluated_get(depsgraph)
        head, middle, left, right = (rig.matrix_world @ rig.pose.bones[bone].matrix.translation for bone in ("b_head", "b_pelvis", "b_l_toe", "b_r_toe"))
        ring.location = ball.location = (middle.x, middle.y, min(left.z, right.z) - 0.03)
        where = pane.place(head + Vector((0, 0, 0.6)))
    if where:
        pane.put(name, *where, 21)
        pane.put(back, *where, 21, -0.01)
    for o, shown in ((name, where), (back, where), (ring, on), (ball, on and has_ball)):
        seen(o, bool(shown))


def score_line(pane, frame, alive):
    """The score, the clock and who is alive, over the picture's middle."""
    facts, parts, scores = KEPT["facts"], KEPT["parts"], [0, 0]
    for tick, team, score in facts["scores"]:
        if tick <= frame:
            scores[team] = score
    write(parts["score clock"], clock((frame - facts["start"]) / 30))
    pane.put(parts["score clock"], 0, 540 - 58, 24, 0.02)
    pane.put(parts["score plate"], 0, 540 - 48, 1)
    for team, side in ((0, -1), (1, 1)):
        write(parts[f"score points {team}"], str(scores[team]))
        pane.put(parts[f"score points {team}"], side * 82, 540 - 62, 40, 0.02)
        pane.put(parts[f"score name {team}"], side * 118, 540 - 55, 17, 0.02)
        for i, player in enumerate(p for p in facts["players"] if p["team"] == team):
            pip = parts[f"score pip {player['id']}"]
            pane.put(pip, side * (70 + i * 18), 540 - 81, 1, 0.02)
            pip.color = (1, 1, 1, 1) if alive[player["id"]] else (0.12, 0.12, 0.12, 1)


def kill_line(pane, i, kill):
    """A line of the kills, in the picture's corner."""
    facts, o, glass = KEPT["facts"], KEPT["parts"][f"feed {i}"], KEPT["parts"][f"feed plate {i}"]
    names = {p["id"]: (p["name"], p["team"]) for p in facts["players"]}
    _, killer, victim, weapon = kill
    pieces = [names[killer], (" killed ", 2), names[victim]] if killer in names else [names[victim], (" died", 2)]
    pieces += [(f"  · {weapon}", 2)] if weapon else []
    write(o, "".join(text for text, _ in pieces), [(len(text), slot) for text, slot in pieces])
    pane.put(o, pane.edge - 28, 540 - 46 - i * 30, 17, 0.02)
    pane.put(glass, pane.edge - 18, 540 - 46 - i * 30, 1)
    # As wide as its words: about half as many letters' heights, told here because the text is measured only later
    glass.matrix_world = glass.matrix_world @ Matrix.Diagonal((0.5 * 17 * len(o.data.body) + 22, 1, 1, 1))


def medal_line(pane, i, medal, name, place, pose, down):
    """A medal of the feed: its picture, its name to the left of it, and the light that runs along that as it comes. The game's own places, on a screen 2160 high."""
    parts = [KEPT["parts"][f"medal {what} {i}"] for what in ("picture", "name", "shadow", "light")]
    picture, words, shadow, light = parts
    _, drop, there, big, told, wide, side, width, glow = pose
    y, own = 21 - down / 2, KEPT["medals"]
    # So much of its brightness, as the camera will bring all of the picture up
    look = bpy.context.scene.compositing_node_group
    much = 0.5 ** look.nodes["brightness"].inputs["Exposure"].default_value if look and "brightness" in look.nodes else 1
    column, row = place % own["columns"], place // own["columns"]
    picture.color = (column / own["columns"], 1 - (row + 1) / own["rows"], much, there)
    pane.put(picture, -286.25, y - drop / 2, 52.5 * big, 0.03)
    # (Blender's own letters are smaller than the site's of the same size)
    size, long = 21.6 * wide, 0.6 * 21.6 * len(name)
    for o, off, nearer in ((words, 0, 0.02), (shadow, 1.5, 0.01)):
        write(o, name.upper())
        o.color = (1, 1, much, told)
        pane.put(o, -327.5 + off + long * (wide - 1) / 2, y - off, size, nearer)
    light.color = (1, 1, much, glow * told)
    pane.put(light, -327.5 - long + (long * (1 - width) if side else 0), y, 1, 0.025)
    light.matrix_world = light.matrix_world @ Matrix.Diagonal((max(long * width, 0.001), 25, 1, 1))
    for o in parts:
        seen(o, True)


def medals(pane, frame, player, on):
    """The medals of the player the camera is with, the newest first, as long as each stays."""
    own, shown = KEPT["medals"], []
    if on and player is not None:
        for first, whose, medal in own["earned"]:
            at = int((frame - first) / 30 * own["persecond"])
            if whose == player and frame >= first and at < len(own["poses"]):
                shown.append((medal, own["poses"][at]))
    shown = shown[::-1][:MEDALS]
    # A newer one moves those under it down a line, as it comes to its own place
    line, above, newer = 89, 80, 0
    for i in range(MEDALS):
        if i < len(shown):
            medal, pose = shown[i]
            medal_line(pane, i, medal, *own["list"][medal], pose, pose[0] + newer * line)
            newer += 1 + pose[0] / above
        else:
            for what in ("picture", "name", "shadow", "light"):
                seen(KEPT["parts"][f"medal {what} {i}"], False)


@persistent
def on_marks(scene, depsgraph=None, *_):
    if not home() or depsgraph is None:
        return
    if not KEPT:
        begin()
    facts, parts, frame, camera = KEPT["facts"], KEPT["parts"], scene.frame_current, scene.camera
    if not camera or camera.type != "CAMERA":
        return
    pane, looked_through = Pane(scene), int(camera.get("eyes of", -1))
    carrier = next((k for k, first, last in facts["carries"] if first <= frame <= last), None)
    alive = {p["id"]: any(first <= frame <= last for first, last in p["lives"]) for p in facts["players"]}
    for k in alive:
        name_of(k, pane, depsgraph, scene.match_names and alive[k] and k != looked_through, carrier == k)
    showing = scene.match_score
    for o in (o for what, o in parts.items() if what.startswith("score")):
        seen(o, showing)
    if showing:
        score_line(pane, frame, alive)
    lately = [k for k in facts["kills"] if 0 <= frame - k[0] < FEED_SECONDS * 30][::-1][:FEED_LINES] if showing else []
    for i in range(FEED_LINES):
        seen(parts[f"feed {i}"], i < len(lately))
        seen(parts[f"feed plate {i}"], i < len(lately))
        if i < len(lately):
            kill_line(pane, i, lately[i])
    if KEPT["medals"]:
        medals(pane, frame, camera.get("with"), scene.match_medals)


class MATCH_PT_marks(bpy.types.Panel):
    bl_idname, bl_label, bl_space_type, bl_region_type, bl_category = "MATCH_PT_marks", "Over the picture", "VIEW_3D", "UI", "Match"

    @classmethod
    def poll(cls, context):
        return home() is not None

    def draw(self, context):
        for which in ("match_outlines", "match_names", "match_score", "match_medals"):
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
    bpy.types.Scene.match_medals = bpy.props.BoolProperty(name="Medals", default=True, update=pick)
    bpy.types.Scene.match_score = bpy.props.BoolProperty(name="Score, clock and kills", default=False, update=pick)


register()
