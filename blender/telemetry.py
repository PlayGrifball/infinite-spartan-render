"""What a Blender run says of itself, a line each, for the service's metrics, traces and log (PhaseTiming.cs, BakeTiming.cs):

ISR_PHASE <name> <seconds> memory=<bytes> peak=<bytes> pictures=<bytes> card=<bytes>
    a stage ended: this process's memory now and at its highest within the stage, what of it is pictures read or made,
    and the graphics card's memory in use (by every process on it)
ISR_BAKE <gpu|cpu> <pass> <side> <seconds> <part>=<seconds> ...
    one texture was baked, with what its time went into on the card
"""
import contextlib
import glob
import os
import threading
import time
from pathlib import Path

CARD_MEMORY = "/sys/class/drm/card*/device/mem_info_vram_used"
STATM = "/proc/self/statm"
# How often the memory is looked at for a stage's peak, in seconds
EVERY = 0.5


def process_memory(path=STATM, page=None):
    """This process's memory in bytes (resident, less what it shares with files); 0 where the system does not say."""
    try:
        resident, shared = (int(value) for value in Path(path).read_text().split()[1:3])
    except (OSError, ValueError):
        return 0
    return (resident - shared) * (page or os.sysconf("SC_PAGE_SIZE"))


def card_memory(pattern=CARD_MEMORY):
    """The graphics cards' memory in use, in bytes; 0 without one that says."""
    used = 0
    for path in glob.glob(pattern):
        with contextlib.suppress(OSError, ValueError):
            used += int(Path(path).read_text())
    return used


def picture_memory(images):
    """What the pictures in memory take, in bytes. (has_data first: asking an unread picture for its size reads it)"""
    return sum(x.size[0] * x.size[1] * (16 if x.is_float else 4) for x in images if x.has_data)


class Phases:
    """Tells each stage of a run as it ends. `images` gives Blender's pictures; `memory` and `card` read the memory."""

    def __init__(self, images=tuple, memory=process_memory, card=card_memory, clock=time.monotonic, watch=True):
        self.images, self.memory, self.card, self.clock = images, memory, card, clock
        self.last, self.peak = clock(), 0
        if watch:
            threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        while True:
            self.look()
            time.sleep(EVERY)

    def look(self):
        now = self.memory()
        self.peak = max(self.peak, now)
        return now

    def __call__(self, name):
        now, held = self.clock(), self.look()
        print(f"ISR_PHASE {name} {now - self.last:.2f} memory={held} peak={self.peak} pictures={picture_memory(self.images())} card={self.card()}", flush=True)
        self.last, self.peak = now, held


class Bake:
    """The time of one texture's bake, part by part: `with bake.part("draw"): ...`, then `tell`."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.began, self.parts = clock, clock(), {}

    @contextlib.contextmanager
    def part(self, name):
        began = self.clock()
        try:
            yield
        finally:
            self.parts[name] = self.parts.get(name, 0.0) + self.clock() - began

    def tell(self, device, kind, side):
        parts = "".join(f" {name}={seconds:.3f}" for name, seconds in self.parts.items())
        print(f"ISR_BAKE {device} {kind} {side} {self.clock() - self.began:.3f}{parts}", flush=True)
