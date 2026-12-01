import math

import pytest

import vecmath as v


def close(a, b, tol=1e-9):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


def test_plain_vector_maths():
    assert v.add((1, 2, 3), (4, 5, 6)) == (5, 7, 9)
    assert v.sub((4, 5, 6), (1, 2, 3)) == (3, 3, 3)
    assert v.scale((1, 2, 3), 2) == (2, 4, 6)
    assert v.dot((1, 2, 3), (4, 5, 6)) == 32
    assert v.cross((1, 0, 0), (0, 1, 0)) == (0, 0, 1)
    assert v.length((3, 4, 0)) == 5
    assert close(v.unit((0, 0, 5)), (0, 0, 1))


def test_a_vector_of_no_length_has_no_direction_and_no_turn():
    assert v.unit((0, 0, 0)) == (0, 0, 0)
    assert v.q_between((0, 0, 0), (1, 0, 0)) == v.IDENTITY


def test_a_turn_about_z_takes_x_to_y():
    q = v.q_axis_angle((0, 0, 1), math.pi / 2)
    assert close(v.q_rotate(q, (1, 0, 0)), (0, 1, 0))
    assert close(v.q_rotate(v.q_conj(q), (0, 1, 0)), (1, 0, 0)), "the conjugate turns it back"


def test_turns_compose_in_order_and_identity_changes_nothing():
    a = v.q_axis_angle((0, 0, 1), math.pi / 2)
    b = v.q_axis_angle((1, 0, 0), math.pi / 2)
    assert close(v.q_rotate(v.q_mul(a, b), (0, 1, 0)), v.q_rotate(a, v.q_rotate(b, (0, 1, 0))))
    assert close(v.q_rotate(v.IDENTITY, (1, 2, 3)), (1, 2, 3))
    assert close(v.q_unit((2, 0, 0, 0)), (1, 0, 0, 0))


@pytest.mark.parametrize("a, b", [((1, 0, 0), (0, 1, 0)), ((0, 0, -1), (1, 1, -1)), ((0, 0, 1), (0, 0, 1)), ((1, 0, 0), (-1, 0, 0)), ((0, 1, 0), (0, -1, 0))])
def test_the_shortest_turn_takes_one_direction_to_another(a, b):
    assert close(v.q_rotate(v.q_between(a, b), v.unit(a)), v.unit(b), 1e-7)


def test_a_share_of_a_turn_is_that_share_of_its_angle():
    q = v.q_axis_angle((0, 0, 1), 1.2)
    assert v.q_angle(v.q_part(q, 0.5)) == pytest.approx(0.6)
    assert v.q_angle(v.q_part(q, 0)) == pytest.approx(0)
    assert v.q_part(v.IDENTITY, 0.5) == v.IDENTITY, "no turn has no share"
    # The other way round of the same turn (its negative) takes the same short way
    assert v.q_angle(v.q_part(tuple(-x for x in q), 0.5)) == pytest.approx(0.6)
    assert v.q_angle(q) == pytest.approx(1.2)
