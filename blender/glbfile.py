"""A GLB edited where it lies, on disk: the export of a large map is a file of a gigabyte, and a step that adds a few
pictures to it by reading it whole held it in memory six times over.

A GLB is a JSON chunk and a binary chunk. The steps that add to one (coating.add_coatings, hardlight.add_hard_lights,
rocks.add_rocks) take how to read and write it: rig's functions for one in memory, and `edit` for a file. They work on the
JSON, and put what they add after the end of the binary chunk (grown, finished), which is otherwise copied as it is."""
import contextlib
import json
import mmap
import os
import shutil
import struct
from pathlib import Path

JSON_CHUNK, BINARY_CHUNK = 0x4E4F534A, 0x004E4942
COPIED_AT_ONCE = 1 << 20


class OnDisk:
    """The binary chunk of a GLB file, which stays there: its length, and what was put after its end."""

    def __init__(self, path, at, length):
        self.path, self.at, self.length, self.added = Path(path), at, length, bytearray()

    def __len__(self):
        return self.length + len(self.added)

    def __iadd__(self, data):
        self.added += data
        return self

    def write_to(self, stream):
        with self.path.open("rb") as source:
            source.seek(self.at)
            left = self.length
            while left:
                part = source.read(min(left, COPIED_AT_ONCE))
                if not part:
                    raise ValueError("the GLB ends within its binary chunk")
                stream.write(part)
                left -= len(part)
        stream.write(self.added)


def chunks(path):
    """The JSON of a GLB file, and its binary chunk, still on disk."""
    size = os.path.getsize(path)
    with open(path, "rb") as stream:  # NOSONAR - the path the service gave this run
        magic, version, _, length, kind = struct.unpack("<4sIIII", stream.read(20))
        if magic != b"glTF" or version != 2 or kind != JSON_CHUNK:
            raise ValueError("not a GLB 2")
        document = json.loads(stream.read(length))
        at = 20 + length
        if at >= size:
            return document, OnDisk(path, at, 0)
        return document, OnDisk(path, at + 8, struct.unpack("<II", stream.read(8))[0])


def write(path, document, binary):
    """The GLB file `path` made anew of a JSON and a binary chunk of its own (chunks). The file is as it was until the
    new one is whole."""
    body = json.dumps(document, separators=(",", ":")).encode()
    body += b" " * (-len(body) % 4)
    binary += b"\0" * (-len(binary) % 4)
    part = Path(f"{path}.part")
    try:
        with part.open("wb") as stream:  # NOSONAR - the path the service gave this run
            total = 20 + len(body) + (8 + len(binary) if len(binary) else 0)
            stream.write(struct.pack("<4sIIII", b"glTF", 2, total, len(body), JSON_CHUNK) + body)
            if len(binary):
                stream.write(struct.pack("<II", len(binary), BINARY_CHUNK))
                binary.write_to(stream)
        shutil.copymode(path, part)
        os.replace(part, path)  # NOSONAR - the path the service gave this run
    finally:
        part.unlink(missing_ok=True)  # NOSONAR - the path the service gave this run
    return path


def edit(path, add):
    """`add` (add_coatings and its like) on the GLB file `path`: called with what stands for the GLB, and how to read and
    write it."""
    add(path, chunks, lambda document, binary: write(path, document, binary))


def grown(binary):
    """A binary chunk that can be added to: itself when it is on disk."""
    return binary if isinstance(binary, OnDisk) else bytearray(binary)


def finished(document, binary):
    """The binary chunk with all that was added to it, for the GLB's JSON to say how long it is."""
    binary += b"\0" * (-len(binary) % 4)
    document["buffers"] = document.get("buffers") or [{}]
    document["buffers"][0]["byteLength"] = len(binary)
    return binary if isinstance(binary, OnDisk) else bytes(binary)


@contextlib.contextmanager
def mapped(binary):
    """The bytes of a binary chunk on disk, read from the file as they are asked for."""
    if not binary.length:
        yield b""
        return
    with binary.path.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as whole:
        view = memoryview(whole)
        part = view[binary.at:binary.at + binary.length]
        try:
            yield part
        finally:
            part.release()
            view.release()
