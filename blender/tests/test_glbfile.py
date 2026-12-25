import json

import pytest

import glbfile
import rig


def saved(tmp_path, binary=b"\1\2\3\4" * 5, **doc):
    file = tmp_path / "court.glb"
    document = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": len(binary)}], **doc}
    file.write_bytes(rig._glb(document, binary))
    return file


def test_a_file_is_read_as_one_in_memory_is(tmp_path):
    file = saved(tmp_path)
    document, binary = glbfile.chunks(file)
    known, whole = rig._glb_chunks(file.read_bytes())
    assert document == known and len(binary) == len(whole)
    with glbfile.mapped(binary) as data:
        assert bytes(data) == whole


def test_what_is_added_comes_after_what_the_file_had(tmp_path):
    file = saved(tmp_path)

    def add(data, chunks, glb):
        document, binary = chunks(data)
        embed = rig._Embedder(document, glbfile.grown(binary), lambda name: b"\x89PNG" + name.encode())
        assert embed.texture("one", 10497) == 0 and embed.texture("three", 10497) == 1
        document["asset"]["generator"] = "a longer JSON than the file had"
        return glb(document, glbfile.finished(document, embed.binary))

    glbfile.edit(file, add)
    document, binary = rig._glb_chunks(file.read_bytes())
    assert binary[:20] == b"\1\2\3\4" * 5
    assert document["buffers"][0]["byteLength"] == len(binary) and len(binary) % 4 == 0
    pictures = [binary[view["byteOffset"]:view["byteOffset"] + view["byteLength"]] for view in document["bufferViews"]]
    assert pictures == [b"\x89PNGone", b"\x89PNGthree"]
    assert list(tmp_path.iterdir()) == [file], "nothing is left beside it"


def test_it_is_the_file_the_steps_in_memory_make(tmp_path):
    file = saved(tmp_path)
    before = file.read_bytes()
    glbfile.edit(file, lambda data, chunks, glb: glb(*chunks(data)))
    assert file.read_bytes() == before


def test_a_step_with_nothing_to_add_leaves_the_file(tmp_path):
    file = saved(tmp_path)
    before = file.stat().st_ino
    glbfile.edit(file, lambda data, chunks, glb: data)
    assert file.stat().st_ino == before


def test_a_file_without_a_binary_chunk(tmp_path):
    file = saved(tmp_path, b"")
    document, binary = glbfile.chunks(file)
    with glbfile.mapped(binary) as data:
        assert data == b""
    glbfile.write(file, document, binary)
    assert rig._glb_chunks(file.read_bytes())[1] == b""


def test_a_file_that_is_no_glb_or_ends_early_is_refused_and_kept(tmp_path):
    file = saved(tmp_path)
    document, binary = glbfile.chunks(file)
    binary.length += 40
    before = file.read_bytes()
    with pytest.raises(ValueError):
        glbfile.write(file, document, binary)
    assert file.read_bytes() == before and list(tmp_path.iterdir()) == [file]
    file.write_bytes(b"RIFF" + json.dumps({}).encode() + bytes(30))
    with pytest.raises(ValueError):
        glbfile.chunks(file)
