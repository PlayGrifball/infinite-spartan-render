"""Vectors (x, y, z) and quaternions (w, x, y, z) as plain tuples: the little 3D maths a pose needs, without Blender."""
import math

IDENTITY = (1.0, 0.0, 0.0, 0.0)


def add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def scale(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def length(a):
    return math.sqrt(dot(a, a))


def unit(a):
    n = length(a)
    return scale(a, 1.0 / n) if n > 0 else (0.0, 0.0, 0.0)


def q_mul(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (aw * bw - ax * bx - ay * by - az * bz, aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx, aw * bz + ax * by - ay * bx + az * bw)


def q_conj(q):
    return (q[0], -q[1], -q[2], -q[3])


def q_unit(q):
    n = math.sqrt(sum(x * x for x in q))
    return tuple(x / n for x in q)


def q_rotate(q, v):
    """The vector v turned by q."""
    w, x, y, z = q_mul(q_mul(q, (0.0, *v)), q_conj(q))
    return (x, y, z)


def q_axis_angle(axis, angle):
    s = math.sin(angle / 2)
    x, y, z = unit(axis)
    return (math.cos(angle / 2), x * s, y * s, z * s)


def q_between(a, b):
    """The shortest turn taking the direction of a to the direction of b."""
    a, b = unit(a), unit(b)
    w = 1.0 + dot(a, b)
    if w < 1e-9:
        # Opposite: half a turn about anything at right angles
        other = (0.0, 1.0, 0.0) if abs(a[0]) > 0.9 else (1.0, 0.0, 0.0)
        return (0.0, *unit(cross(a, other)))
    return q_unit((w, *cross(a, b)))


def q_part(q, t):
    """The share t (0 to 1) of a turn q, along its shortest way from no turn."""
    if q[0] < 0:
        q = tuple(-x for x in q)
    angle = 2 * math.acos(min(1.0, q[0]))
    if angle < 1e-9:
        return IDENTITY
    return q_axis_angle(q[1:], angle * t)


def q_angle(q):
    """The size of a turn in radians, 0 to pi."""
    return 2 * math.acos(min(1.0, abs(q[0])))
