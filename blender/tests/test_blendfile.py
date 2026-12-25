from types import SimpleNamespace

import blendfile



def picture(name="p", users=1, packed=None, source="FILE", data=True, fails=False):
    made = SimpleNamespace(name=name, users=users, packed_file=packed, source=source, has_data=data)

    def pack():
        if fails:
            raise RuntimeError("no such file")
        made.packed_file = b"png"
    made.pack = pack
    return made


def test_only_the_map_stays_in_the_file():
    cube, wall, master = (SimpleNamespace(name=name) for name in ("Cube", "wall", "master"))
    used, unused = picture("used"), picture("unused", users=0)
    gone = []
    data = SimpleNamespace(objects=[cube, wall, master], images=[used, unused], batch_remove=gone.extend)
    blendfile.keep_only(data, SimpleNamespace(all_objects=[wall]))
    assert gone == [cube, master, unused]


def test_every_picture_goes_into_the_file(capsys):
    baked, there, empty, missing = picture("baked", source="GENERATED"), picture(packed=b"x"), picture(source="GENERATED", data=False), picture("missing", fails=True)
    assert blendfile.pack([baked, there, empty, missing]) == 1
    assert baked.packed_file == b"png" and there.packed_file == b"x" and empty.packed_file is None
    assert "ISR_BLEND_NOT_PACKED missing" in capsys.readouterr().out


def test_a_suns_light_goes_away_from_it_in_blenders_axes():
    assert blendfile.shines((0, 1, 0)) == (0, 0, -1), "a sun overhead shines down"
    assert blendfile.shines((1, 0, 0)) == (-1, 0, 0)
    assert blendfile.shines((0, 0, 1)) == (0, 1, 0), "the GLB's z is Blender's -y"
