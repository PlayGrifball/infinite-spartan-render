# A model's step after the export, run by Node in the same image (optimize/): the court's optimize.mjs and the light
# Spartan's spartan.mjs, each making the exported GLB lighter and writing its phone copy beside it; and pictures.mjs over
# every Spartan model of a run. None ever fails the model it is given: whatever goes wrong, the plain GLB stays (and no
# phone copy).
from pathlib import Path
from types import SimpleNamespace

# What a step may take
SECONDS = 180


def phone_path(path):
    """Where a model's phone copy (its pictures made small) is kept: beside it, `x.glb` -> `x.phone.glb` (and a run's
    `x.partial.glb` -> `x.partial.phone.glb`). The service names it the same way (RenderService.PhonePath)."""
    return str(Path(path).with_suffix(".phone.glb"))


def failed(prefix, reason):
    """The line the export's log gets when the step failed and the plain GLB is kept: one line, whatever the reason's
    text."""
    return f"{prefix}_OPTIMIZE_FAILED " + " ".join(str(reason).split())[:300]


def run_step(run, command, target, files, prefix, skip=None, phone=None):
    """Runs the step (`run(command)` gives the finished process: returncode, stdout, stderr) and puts its output
    `target` in the plain GLB's place (`files`: exists, replace, remove). Whatever goes wrong (`skip`: a reason not to
    try at all; Node missing; a timeout; a file it could not read) the plain GLB stays, `phone` (the copy the step
    writes, if any) is removed, and the lines say <prefix>_OPTIMIZE_FAILED and why. Returns the step's own lines (those
    starting with `prefix`) for the export's log."""
    try:
        if skip:
            raise RuntimeError(skip)
        done = run(command)
        if done.returncode != 0 or not files.exists(target):
            raise RuntimeError(f"exit {done.returncode}: {(done.stderr or done.stdout or '').strip()[-300:]}")
        lines = [line for line in (done.stdout or "").splitlines() if line.startswith(prefix + "_")]
        files.replace(target)
        return lines
    except Exception as e:  # noqa: BLE001 a missing Node, a timeout, a file it could not read: the plain GLB is still the model
        for leftover in [target, phone] if phone else [target]:
            try:
                files.remove(leftover)
            except Exception:  # noqa: BLE001 nothing half-written to remove
                pass
        return [failed(prefix, f"{type(e).__name__}: {e}")]


def pack_pictures(run, command, paths, files):
    """The pictures step (optimize/pictures.mjs, `command`) over the models of one run that were written: together, as
    they mostly hold the same pictures. Each packed file takes its plain one's place (`files`: exists, replace(from, to),
    remove), all or none: whatever goes wrong, every plain GLB stays (run_step). Returns the lines for the export's log."""
    written = [path for path in paths if path and files.exists(path)]
    packed = {path: path + ".pictures" for path in written}

    def replace(_):
        for path, made in packed.items():
            files.replace(made, path)

    def remove(_):
        for made in packed.values():
            files.remove(made)

    each = SimpleNamespace(exists=lambda _: all(files.exists(made) for made in packed.values()), replace=replace, remove=remove)
    return run_step(run, [*command, *written], None, each, "ISR_PICTURES")
