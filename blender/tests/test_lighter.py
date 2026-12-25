import json
from types import SimpleNamespace

import lighter


def job(tmp_path, **given):
    path = tmp_path / "court.glb"
    path.write_bytes(b"plain")
    return {"path": str(path), "target": str(path) + ".optimized", "phone": str(tmp_path / "court.phone.glb"), "command": ["node", "court.mjs"],
            "skip": None, "cpus": 2, "report": ["ISR_COURT_BAKED {}", "", None, "Materials: 3"], **given}


def test_it_takes_blenders_place_with_the_job_and_clears_its_folder(tmp_path):
    scratch, went = tmp_path / "blender_1", []
    scratch.mkdir()
    given = job(tmp_path)
    lighter.take_over(given, scratch, lambda *what: went.append(what), "/opt/python")
    (program, (name, script, file)), = went
    assert (program, name) == ("/opt/python", "/opt/python") and script.endswith("lighter.py")
    assert json.loads(open(file).read()) == given
    assert not scratch.exists()


def test_the_lighter_file_takes_the_plain_ones_place(tmp_path, capsys):
    given, stages = job(tmp_path), []

    def run(command, **options):
        assert command == ["node", "court.mjs"] and options["env"]["UV_THREADPOOL_SIZE"] == "2"
        (tmp_path / "court.glb.optimized").write_bytes(b"lighter")
        (tmp_path / "court.phone.glb").write_bytes(b"phone")
        return SimpleNamespace(returncode=0, stdout="ISR_COURT_OPTIMIZED nodes 2->1\n", stderr="")

    lighter.lighten(given, run, stages.append)
    assert (tmp_path / "court.glb").read_bytes() == b"lighter"
    assert stages == ["optimize"]
    said = capsys.readouterr().out.splitlines()
    assert said[-2:] == ["ISR_COURT_BAKED {}", "Materials: 3"]


def test_the_plain_file_stays_when_node_is_stopped(tmp_path, capsys):
    lighter.lighten(job(tmp_path), lambda command, **options: SimpleNamespace(returncode=-9, stdout="", stderr=""), lambda name: None)
    assert (tmp_path / "court.glb").read_bytes() == b"plain"
    assert "Materials: 3" in capsys.readouterr().out


def test_an_object_alone_has_nothing_to_make_lighter(tmp_path, capsys):
    lighter.lighten(job(tmp_path, command=None), None, lambda name: None)
    assert capsys.readouterr().out.splitlines() == ["ISR_COURT_BAKED {}", "Materials: 3"]
