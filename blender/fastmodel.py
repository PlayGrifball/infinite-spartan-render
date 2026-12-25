"""Ekur's importer sets a mesh's texture coordinates a corner at a time, through Blender's Python: half a map's import. The
same values, a layer at a time."""
import numpy

STRIDE = 4


class Coordinates:
    """A UV buffer's coordinates as the file has them: two numbers a vertex, 0 to 65535 for 0 to 1."""

    def __init__(self, stored):
        self.stored = stored

    def __len__(self):
        return len(self.stored)

    def laid_out(self, scale):
        """Each vertex's coordinates in the layer: scaled by the model's bounds (lowest, highest, extent, for each axis) and
        turned upside down, as Ekur lays them (in the precision its vectors have)."""
        uv = (self.stored / 65535.0).astype(numpy.float32).astype(numpy.float64)
        return numpy.column_stack([uv[:, 0] * scale[0][2] + scale[0][0], 1 - (uv[:, 1] * scale[1][2] + scale[1][0])]).astype(numpy.float32)


def read(buffer, reader, wrong_stride):
    """UVBuffer.read: the buffer's stride, count and coordinates."""
    buffer.stride = int.from_bytes(reader.read(1), "little", signed=True)
    if buffer.stride != STRIDE:
        raise wrong_stride("UV buffer stride was not 4!")
    buffer.count = int.from_bytes(reader.read(4), "little")
    buffer.uv = Coordinates(numpy.frombuffer(reader.read(buffer.count * STRIDE), dtype="<u2").reshape(-1, 2))


def lay_out(mesh, uv, scale, index):
    """ModelImporter._create_uv: the layer `UV<index>` of a mesh."""
    vertices = numpy.empty(len(mesh.loops), dtype=numpy.int32)
    mesh.loops.foreach_get("vertex_index", vertices)
    layer = mesh.uv_layers.new(name=f"UV{index}")
    layer.data.foreach_set("uv", uv.laid_out(scale)[vertices].ravel())


def install(importer, uv_buffer, wrong_stride):
    """Has Ekur's classes (ModelImporter, UVBuffer) use these."""
    importer._create_uv = lambda _, mesh, uv, scale, index: lay_out(mesh, uv, scale, index)
    uv_buffer.read = lambda buffer, reader: read(buffer, reader, wrong_stride)
