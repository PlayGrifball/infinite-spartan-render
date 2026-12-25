"""A court's last step, in a process of its own that takes Blender's place (court.py): the exported GLB made lighter by Node
(optimize/court.mjs), which reads all of a file that is most of a gigabyte for a large map. Blender keeps some 2.4 GB of
memory for as long as it runs, whatever is taken out of it, and had no more to do.

    python lighter.py <a JSON file: {"path", "target", "command", "skip", "phone", "cpus", "report"}>

It is the same process to the service: it goes on with Blender's log, and its exit code is the run's."""
import json
import os
import resource
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import forge
import rig
import telemetry


def take_over(job, scratch=None, execute=os.execv, python=None):
    """Ends this process's program, and goes on as this one with the job (a dict). `scratch` is a folder Blender would have
    removed as it quit."""
    file = Path(f"{job['path']}.lighter.json")
    file.write_text(json.dumps(job))  # NOSONAR - beside the path the service gave this run
    if scratch:
        shutil.rmtree(scratch, ignore_errors=True)
    python = str(python or Path(sys.prefix) / "bin" / f"python{sys.version_info.major}.{sys.version_info.minor}")
    sys.stdout.flush()
    sys.stderr.flush()
    execute(python, [python, str(Path(__file__).resolve()), str(file)])


def lighten(job, run=subprocess.run, phase=None):
    """Makes the court lighter, and says what the run has left to say. Never fails the court (forge.optimize_court): the
    plain GLB stays when it does, with no phone copy."""
    phase = phase or telemetry.Phases()
    path, phone = job["path"], job["phone"]
    if job["command"]:
        files = SimpleNamespace(exists=lambda p: Path(p).is_file(), replace=lambda p: os.replace(p, path),
                                remove=lambda p: Path(p).unlink(missing_ok=True))
        node = lambda command: run(command, capture_output=True, text=True, timeout=forge.OPTIMIZE_SECONDS, check=False,  # NOSONAR: our own script, fixed arguments
                                   env=rig.with_threads(os.environ, job["cpus"]))
        for line in forge.optimize_court(node, job["command"], job["target"], files, skip=job["skip"], phone=phone):
            print(line, flush=True)
        print(f"ISR_COURT_OPTIMIZE_MEMORY {resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss * 1024}", flush=True)
    phase("optimize")
    for line in filter(None, job["report"]):
        print(line, flush=True)


if __name__ == "__main__":
    file = Path(sys.argv[1])  # NOSONAR - court.py wrote it, beside the path the service gave this run
    job = json.loads(file.read_text())  # NOSONAR - as above
    file.unlink()  # NOSONAR - as above
    lighten(job)
