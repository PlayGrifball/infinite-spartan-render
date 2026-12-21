from types import SimpleNamespace

import forge
import post


class Files:
    def __init__(self, made=True):
        self.made, self.done = made, []

    def exists(self, path):
        return self.made

    def replace(self, path):
        self.done.append(("replace", path))

    def remove(self, path):
        self.done.append(("remove", path))


def process(code, out="", err=""):
    return SimpleNamespace(returncode=code, stdout=out, stderr=err)


def test_a_phone_copy_is_kept_beside_its_model_as_the_service_names_it():
    # RenderService.PhonePath: Path.ChangeExtension(path, ".phone.glb")
    assert post.phone_path("/cache/abc.glb") == "/cache/abc.phone.glb"
    assert post.phone_path("/cache/abc.partial.glb") == "/cache/abc.partial.phone.glb"


def test_a_step_that_worked_puts_its_file_in_place_and_logs_its_own_lines_only():
    files = Files()
    lines = post.run_step(lambda command: process(0, "noise\nISR_LITE_OPTIMIZED bytes 5 phone_bytes 2\nISR_COURT_OPTIMIZED x\n"), ["node"], "a.glb.optimized", files, "ISR_LITE", phone="a.phone.glb")

    assert lines == ["ISR_LITE_OPTIMIZED bytes 5 phone_bytes 2"]
    assert files.done == [("replace", "a.glb.optimized")], "the phone copy stays where the step wrote it"


def test_a_step_that_failed_leaves_the_plain_model_and_no_phone_copy():
    files = Files(made=False)
    lines = post.run_step(lambda command: process(1, "", "Error: bad glb\n  at x"), ["node"], "a.glb.optimized", files, "ISR_LITE", phone="a.phone.glb")

    assert lines == ["ISR_LITE_OPTIMIZE_FAILED RuntimeError: exit 1: Error: bad glb at x"]
    assert files.done == [("remove", "a.glb.optimized"), ("remove", "a.phone.glb")], "a phone is given the light model then, never a stale copy"


def test_a_step_whose_files_cannot_be_removed_still_never_fails_the_model():
    class Stuck(Files):
        def remove(self, path):
            raise PermissionError(path)

    assert post.run_step(lambda command: process(2), ["node"], "t", Stuck(False), "ISR_LITE", phone="p") == ["ISR_LITE_OPTIMIZE_FAILED RuntimeError: exit 2: "]


def test_the_court_asks_for_its_phone_copy_and_a_failed_court_step_removes_it():
    command = forge.optimize_command("node", "optimize.mjs", "a.glb", "b.glb", (0.0, 0.0), phone="a.phone.glb")
    assert command[-2:] == ["--phone", "a.phone.glb"]
    assert "--phone" not in forge.optimize_command("node", "optimize.mjs", "a.glb", "b.glb", (0.0, 0.0))

    files = Files()
    lines = forge.optimize_court(lambda command: process(0, "ISR_COURT_PHONE bytes 9 pictures_shrunk 2\nISR_COURT_OPTIMIZED nodes 5->4\n"), ["node"], "b.glb", files, phone="a.phone.glb")
    assert lines == ["ISR_COURT_PHONE bytes 9 pictures_shrunk 2", "ISR_COURT_OPTIMIZED nodes 5->4"]

    files = Files()
    forge.optimize_court(lambda command: process(0), ["node"], "b.glb", files, skip="the meshes are Draco-compressed already", phone="a.phone.glb")
    assert files.done == [("remove", "b.glb"), ("remove", "a.phone.glb")]
