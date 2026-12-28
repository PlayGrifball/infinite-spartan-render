"""What every step of a match's file works from (theater/job.py), without Blender."""
import importlib
import json
import sys
import types

import pytest


@pytest.fixture
def job(monkeypatch, tmp_path):
    """The module as a run of match.py has it: a map whose file has a "Rick" in it, and a job of three players."""
    players = [{"k": 0, "id": 4, "name": "Rick", "team": 0}, {"k": 1, "id": 5, "name": "Ball", "team": 1}, {"k": 2, "id": 7, "name": "Ann", "team": 1}]
    (tmp_path / "match.json").write_text(json.dumps({"floor": 152.4, "players": players}))
    named = types.SimpleNamespace(name="Rick")
    monkeypatch.setitem(sys.modules, "bpy", types.SimpleNamespace(data=types.SimpleNamespace(objects=[named], collections=[], texts=Texts())))
    monkeypatch.setattr(sys, "argv", ["blender", "-b", "map.blend", "--python", "match.py", "--", "purp.blend", "out.blend"])
    monkeypatch.chdir(tmp_path)
    monkeypatch.delitem(sys.modules, "theater.job", raising=False)
    yield importlib.import_module("theater.job")
    sys.modules.pop("theater.job", None)


class Text:
    def __init__(self):
        self.words, self.use_module = "old words", False

    def clear(self):
        self.words = ""

    def write(self, words):
        self.words += words

    def as_module(self):
        return self


class Texts(dict):
    def new(self, name):
        self[name] = Text()
        return self[name]


def test_the_job_is_read_from_its_folder(job, tmp_path):
    assert (job.JOB, job.RIG, job.OUT, job.FLOOR) == (str(tmp_path), "purp.blend", "out.blend", pytest.approx(152.4))
    assert job.has("match.json") and not job.has("water/water.json")
    assert [p["id"] for p in job.told("match.json")["players"]] == [4, 5, 7]


def test_a_player_named_as_something_in_the_file_gets_another_name(job):
    assert [p["name"] for p in job.MATCH["players"]] == ["Rick (2)", "Ball (2)", "Ann"]


def test_names_are_apart_short_enough_for_blender_and_never_empty(job):
    players = [{"k": k, "name": name} for k, name in enumerate(["Ann", "Ann", "Ann (2)", "é" * 50, ""])]
    names = [p["name"] for p in job.named_apart(players, {"Ann (3)"})]
    assert names[:3] == ["Ann", "Ann (2)", "Ann (2) (2)"]
    assert len(names[3].encode()) <= 40 and names[4] == "Player 5"
    assert len(set(names)) == 5


def test_a_playing_script_takes_an_older_ones_place(job):
    first, again = job.plays("match_blast.py"), job.plays("match_blast.py")
    assert first is again and again.use_module
    assert again.words.startswith("# The hammers' blasts") and "old words" not in again.words
