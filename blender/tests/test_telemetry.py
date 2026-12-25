import re
from types import SimpleNamespace

import telemetry


def ticking(*times):
    left = list(times)
    return lambda: left.pop(0)


def test_a_stage_is_told_with_its_time_and_its_memory(capsys):
    memory = ticking(100, 900, 300, 350)
    images = [SimpleNamespace(size=(4, 2), is_float=False, has_data=True), SimpleNamespace(size=(1, 1), is_float=True, has_data=True), SimpleNamespace(has_data=False)]
    phase = telemetry.Phases(lambda: images, memory=memory, card=lambda: 7, clock=ticking(10.0, 12.5, 13.0), watch=False)

    phase.look()
    phase.look()
    phase("bake")
    phase("export")

    assert capsys.readouterr().out.splitlines() == [
        "ISR_PHASE bake 2.50 memory=300 peak=900 pictures=48 card=7",
        "ISR_PHASE export 0.50 memory=350 peak=350 pictures=48 card=7"]


def test_a_bake_is_told_with_what_its_time_went_into(capsys):
    bake = telemetry.Bake(clock=ticking(0.0, 1.0, 1.25, 2.0, 2.5, 3.0))
    with bake.part("draw"):
        pass
    with bake.part("draw"):
        pass
    bake.tell("gpu", "DIFFUSE", 1024)
    assert capsys.readouterr().out == "ISR_BAKE gpu DIFFUSE 1024 3.000 draw=0.750\n"


def test_the_process_s_memory_is_what_is_its_own(tmp_path):
    statm = tmp_path / "statm"
    statm.write_text("900 50 20 1 0 30 0\n")
    assert telemetry.process_memory(statm, page=4096) == 30 * 4096
    assert telemetry.process_memory(tmp_path / "none") == 0


def test_the_card_s_memory_is_every_card_s_together_and_none_is_none(tmp_path):
    for n, used in enumerate(("5", "6", "unknown")):
        (tmp_path / f"card{n}").write_text(used)
    assert telemetry.card_memory(str(tmp_path / "card*")) == 11
    assert telemetry.card_memory(str(tmp_path / "other*")) == 0


def test_the_memory_is_watched_between_stages(capsys):
    phase = telemetry.Phases(card=lambda: 0)
    phase("map")
    assert re.fullmatch(r"ISR_PHASE map \d+\.\d\d memory=\d+ peak=\d+ pictures=0 card=0\n", capsys.readouterr().out)
