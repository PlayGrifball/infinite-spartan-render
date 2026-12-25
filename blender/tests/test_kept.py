import os

import kept


def test_what_is_made_of_a_file_is_made_once_and_again_for_another_way_or_another_file(tmp_path):
    picture, where, made = tmp_path / "1.png", tmp_path / "kept", []
    picture.write_bytes(b"game")

    def make(what):
        return lambda: made.append(what) or what

    assert kept.of(picture, ["scaled", 512], make(b"small"), where) == b"small"
    assert kept.of(picture, ["scaled", 512], make(b"again"), where) == b"small"
    assert kept.of(picture, ["scaled", 1024], make(b"large"), where) == b"large"
    picture.write_bytes(b"another")
    assert kept.of(picture, ["scaled", 512], make(b"other"), where) == b"other"
    assert made == [b"small", b"large", b"other"]
    assert not list(where.glob("*.part"))


def test_nothing_is_kept_without_a_folder_a_file_or_a_result(tmp_path, monkeypatch):
    monkeypatch.delenv("ISR_BAKE_CACHE", raising=False)
    picture = tmp_path / "1.png"
    picture.write_bytes(b"game")
    assert kept.folder() is None
    assert kept.of(picture, [], lambda: b"made") == b"made"
    assert kept.of(tmp_path / "none.png", [], lambda: b"made", tmp_path / "kept") == b"made"
    assert kept.of(picture, [], lambda: None, tmp_path / "kept") is None
    assert not (tmp_path / "kept").exists()


def test_a_folder_that_cannot_be_written_costs_only_the_keeping(tmp_path, monkeypatch):
    monkeypatch.setenv("ISR_BAKE_CACHE", str(tmp_path / "cache"))
    (tmp_path / "cache").write_text("a file where the folder would be")
    picture = tmp_path / "1.png"
    picture.write_bytes(b"game")
    assert kept.of(picture, [], lambda: b"made") == b"made"


def test_a_picture_used_again_is_not_swept_away(tmp_path):
    picture, where = tmp_path / "1.png", tmp_path / "kept"
    picture.write_bytes(b"game")
    kept.of(picture, [], lambda: b"made", where)
    file = next(where.iterdir())
    os.utime(file, (1, 1))
    kept.of(picture, [], lambda: b"again", where)
    assert file.stat().st_mtime > 1
