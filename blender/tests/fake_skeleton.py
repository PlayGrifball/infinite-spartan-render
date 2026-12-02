"""A stand-in skeleton for the floss's tests: a Spartan-shaped set of bones in the world (metres, facing +X, its left
+Y) that can be turned and shifted with everything that hangs on them, and records each keyed frame."""
from vecmath import IDENTITY, add, q_mul, q_rotate, sub

LEG = {"thigh": 0.5, "calf": 0.5}


def build():
    bones = {}  # name: (parent, position)

    def add_bone(name, parent, position):
        bones[name] = (parent, position)

    add_bone("b_pelvis", None, (0.0, 0.0, 1.2))
    add_bone("b_spine1", "b_pelvis", (0.0, 0.0, 1.3))
    add_bone("b_head", "b_spine1", (0.0, 0.0, 1.75))
    for s, side in (("l", 1), ("r", -1)):
        add_bone(f"b_{s}_thigh", "b_pelvis", (0.0, side * 0.1, 1.15))
        add_bone(f"b_{s}_calf", f"b_{s}_thigh", (0.0, side * 0.1, 0.65))
        add_bone(f"b_{s}_foot", f"b_{s}_calf", (0.0, side * 0.1, 0.15))
        add_bone(f"b_{s}_clav", "b_spine1", (0.0, side * 0.1, 1.55))
        add_bone(f"b_{s}_upperarm", f"b_{s}_clav", (0.0, side * 0.22, 1.5))
        add_bone(f"b_{s}_upperarm_fixup", f"b_{s}_upperarm", (0.0, side * 0.22, 1.5))
        add_bone(f"b_{s}_shoulder_helper1", f"b_{s}_upperarm", (0.0, side * 0.22, 1.5))
        add_bone(f"b_{s}_shoulder_helper4", f"b_{s}_upperarm", (0.0, side * 0.22, 1.3))
        add_bone(f"b_{s}_forearm", f"b_{s}_upperarm", (0.0, side * 0.22, 1.2))
        add_bone(f"b_{s}_hand", f"b_{s}_forearm", (0.0, side * 0.22, 0.95))
        for k, finger in enumerate(("index", "middle", "ring", "pinky", "thumb")):
            parent = f"b_{s}_hand"
            for joint in (1, 2, 3):
                name = f"b_{s}_{finger}{joint}"
                add_bone(name, parent, (0.02 * (k - 2), side * (0.22 + 0.01 * k), 0.93 - 0.03 * joint))
                parent = name
    return bones


class FakeSkeleton:
    def __init__(self):
        self.rest = build()
        self.parent = {name: parent for name, (parent, _) in self.rest.items()}
        self.pose = {name: (IDENTITY, position) for name, (_, position) in self.rest.items()}
        self.resets = []
        self.keys = []

    def below(self, name):
        found = [name]
        for child, parent in self.parent.items():
            if parent == name:
                found += self.below(child)
        return found

    def has(self, name):
        return name in self.pose

    def world(self, name):
        return self.pose[name]

    def rest_rotation(self, name):
        return IDENTITY

    def turn(self, name, rotation):
        pivot = self.pose[name][1]
        for bone in self.below(name):
            q, p = self.pose[bone]
            self.pose[bone] = (q_mul(rotation, q), add(pivot, q_rotate(rotation, sub(p, pivot))))

    def shift(self, name, offset):
        for bone in self.below(name):
            q, p = self.pose[bone]
            self.pose[bone] = (q, add(p, offset))

    def reset(self, keep):
        self.resets.append(sorted(name for name in self.pose if keep(name)))
        self.pose = {name: (IDENTITY, position) for name, (_, position) in self.rest.items()}

    def key(self, frame):
        self.keys.append((frame, dict(self.pose)))
