import math

import pytest

import floss


def test_the_arms_swing_from_side_to_side_and_the_loop_closes():
    starts = [floss.across_at(i * floss.SWING) for i in range(4)]

    assert starts == pytest.approx([1, -1, 1, -1]), "each swing ends where the next one starts"
    assert floss.across_at(floss.FRAMES) == pytest.approx(floss.across_at(0)), "the last frame is the first"
    assert floss.across_at(floss.SWING // 2) == pytest.approx(0, abs=1e-9), "through the middle at the centre"


def test_the_arms_snap_through_the_middle_and_stay_out_at_the_ends():
    # Against a plain cosine: further out two frames in, and across the middle (frames 4 to 6) in a bigger step
    assert floss.across_at(2) > math.cos(math.pi * 0.2)
    assert floss.across_at(4) - floss.across_at(6) > math.cos(math.pi * 0.4) - math.cos(math.pi * 0.6)


def test_each_arm_is_in_its_own_swings_plane_at_the_middle_of_it():
    for swing, planes in enumerate(floss.PLANES):
        assert floss.depths_at(swing * floss.SWING + floss.SWING / 2) == pytest.approx(planes)


def test_an_arm_only_changes_plane_on_its_own_side():
    # At the end between two swings the arms are to one side; only the arm on that side may be going from in front to behind
    for swing in range(4):
        end = (swing + 1) * floss.SWING
        side = floss.across_at(end - 1)  # +1 the Spartan's left, -1 its right
        own_arm = 1 if side > 0 else 0  # depths are (right, left)
        crossing_arm = 1 - own_arm
        now, then = floss.PLANES[swing], floss.PLANES[(swing + 1) % 4]
        assert now[crossing_arm] == then[crossing_arm], f"the arm across the body keeps its plane through swing {swing}'s end"


def test_the_switch_happens_only_close_to_the_end_of_a_swing():
    # With SWITCH at 0.5 the arm that changes sits in one plane until a quarter of a swing before the end, and in the
    # next from a quarter after it
    swing = 0  # the right arm changes at its end
    before = floss.depths_at(swing * floss.SWING + floss.SWING * 0.7)
    after = floss.depths_at((swing + 1) * floss.SWING + floss.SWING * 0.3)
    assert before[0] == pytest.approx(floss.PLANES[0][0])
    assert after[0] == pytest.approx(floss.PLANES[1][0])


def test_the_depths_loop_like_the_swings():
    assert floss.depths_at(floss.FRAMES) == pytest.approx(floss.depths_at(0))
