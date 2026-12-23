from types import SimpleNamespace

import reflections


def fixed(units):
    return {0: int(units * 65536)}


SLAB = {0: 3, 5: fixed(125), 6: fixed(125), 7: fixed(1), 8: fixed(1)}


def volume(index=7, position=(0.0, 0.0, 50.75), forward=(0.0, -1.0, 0.0), up=(0.0, 0.0, 1.0), global_id=reflections.REFLECTION_VOLUME):
    return SimpleNamespace(index=index, global_id=global_id, position=position, rotation_forward=forward, rotation_up=up)


def meters(engine):
    """The court file's axes: y up, a unit 3.048 m."""
    return (engine[1] * 3.048, engine[2] * 3.048, -engine[0] * 3.048)


def usable(_):
    return True


def test_a_boundary_is_read_from_the_objects_own_block():
    class Bond:
        def __init__(self, fields):
            self.fields = fields

        def get_by_id(self, key):
            return self.fields.get(key)

    shape = Bond({})
    with_one = Bond({8: Bond({0: Bond({0: Bond({0: Bond({0: shape})})})})})
    without = Bond({8: Bond({1: Bond({})})})
    found = reflections.boundaries([without, with_one, Bond({})], lambda block: "plain" if block is shape else None)
    assert found == {1: "plain"}


def test_a_box_is_its_fixed_point_numbers_in_game_units():
    assert reflections.box(SLAB) == (125.0, 125.0, 1.0, 1.0)
    assert reflections.box({0: 3, 5: fixed(23), 6: fixed(7.5), 7: fixed(15), 8: fixed(0.5)}) == (23.0, 7.5, 15.0, 0.5)


def test_a_boundary_that_is_no_box_or_lacks_a_side_has_none():
    assert reflections.box({**SLAB, 0: 2}) is None, "another shape"
    assert reflections.box({0: 3, 5: fixed(125), 6: fixed(125), 7: fixed(1)}) is None, "no bottom"
    assert reflections.box({**SLAB, 5: fixed(0)}) is None, "no width"
    assert reflections.box({**SLAB, 7: {0: True}}) is None
    assert reflections.box(None) is None


def test_a_volume_is_its_place_and_its_box_in_the_files_meters():
    found = reflections.reflection_volumes([volume()], {7: SLAB}, meters, usable)
    assert found == [{"position": [0.0, 154.686, 0.0], "min": [-190.5, 151.638, -190.5], "max": [190.5, 157.734, 190.5]}]


def test_a_box_lies_along_the_objects_own_axes():
    # 20 wide (across its forward), 10 long (along it), 3 up, 1 down; forward along the map's x
    shape = {0: 3, 5: fixed(20), 6: fixed(10), 7: fixed(3), 8: fixed(1)}
    found = reflections.reflection_volumes([volume(position=(100.0, 0.0, 0.0), forward=(1.0, 0.0, 0.0))], {7: shape}, lambda p: tuple(p), usable)
    assert found == [{"position": [100.0, 0.0, 0.0], "min": [95.0, -10.0, -1.0], "max": [105.0, 10.0, 3.0]}]
    turned = reflections.reflection_volumes([volume(position=(100.0, 0.0, 0.0), forward=(0.0, 1.0, 0.0))], {7: shape}, lambda p: tuple(p), usable)
    assert turned == [{"position": [100.0, 0.0, 0.0], "min": [90.0, -5.0, -1.0], "max": [110.0, 5.0, 3.0]}]


def test_an_object_without_usable_axes_stands_as_the_map_does():
    shape = {0: 3, 5: fixed(20), 6: fixed(10), 7: fixed(3), 8: fixed(1)}
    for forward, up in (((0.0, 0.0, 0.0), (0.0, 0.0, 1.0)), ((0.0, 0.0, 1.0), (0.0, 0.0, 1.0)), (None, None)):
        found = reflections.reflection_volumes([volume(position=(0.0, 0.0, 0.0), forward=forward, up=up)], {7: shape}, lambda p: tuple(p), usable)
        assert found == [{"position": [0.0, 0.0, 0.0], "min": [-5.0, -10.0, -1.0], "max": [5.0, 10.0, 3.0]}]


def test_only_usable_reflection_volumes_with_a_box_are_carried():
    objects = [volume(index=1, global_id=5), volume(index=2), volume(index=3), volume(index=4)]
    found = reflections.reflection_volumes(objects, {1: SLAB, 2: {0: 2}, 3: SLAB, 4: SLAB}, meters, lambda item: item.index != 4)
    assert len(found) == 1
