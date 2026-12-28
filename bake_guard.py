"""Memory check in front of every texture bake (2026-12-27).

Blender 5.3 closed itself three times (12-02, 12-23, 12-27) at the end of a big bake: Cycles loads the whole
result back into memory and dies without an error when Windows has none left. Measured in 5.3 on an empty scene:
4096 = 3.4 GB, 8192 = 13.2 GB, the same with Cycles' tiling on or off. So ask Windows first and stop with a message."""
import ctypes
import sys

import bpy

BYTES_PER_PIXEL = 215       # measured, 4096 and 8192, AO bake
SPARE = 1.5 * 2 ** 30       # left over for the scene, Windows and other programs


class BakeMemoryError(Exception):
    """Not enough free memory for this bake. Not a RuntimeError: a retry on the processor would need as much."""


def free_memory():
    """Bytes Windows can still hand out (memory + page file), or None when unknown."""
    if sys.platform != 'win32':
        return None

    class Status(ctypes.Structure):
        _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong)] + [
            (n, ctypes.c_ulonglong) for n in ('total', 'avail', 'total_page', 'avail_page', 'total_virtual',
                                              'avail_virtual', 'avail_extended')]
    s = Status()
    s.length = ctypes.sizeof(s)
    try:
        return s.avail_page if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)) else None
    except Exception:
        return None


def target_size(context=None):
    """(width, height) of the biggest image the next bake writes to."""
    context = context or bpy.context
    ob = getattr(context, "active_object", None) or context.view_layer.objects.active
    best = (0, 0)
    for slot in (ob.material_slots if ob is not None else ()):
        tree = slot.material.node_tree if slot.material else None
        node = tree.nodes.active if tree else None
        image = getattr(node, 'image', None)
        if image is not None and image.size[0] * image.size[1] > best[0] * best[1]:
            best = tuple(image.size)
    return best


def problem(size, free):
    """Plain message when a bake of *size* does not fit in *free* bytes, else None."""
    need = size[0] * size[1] * BYTES_PER_PIXEL
    if free is None or not need or free >= need + SPARE:
        return None
    return (f"Not enough free memory for a {size[0]} x {size[1]} bake: it needs about {(need + SPARE) / 2 ** 30:.0f} GB "
            f"and {free / 2 ** 30:.0f} GB is free. Close other programs or pick a smaller texture size, then try "
            f"again. (Stopped here because Blender would have crashed.)")


def bake(**settings):
    """bpy.ops.object.bake with the memory check in front."""
    text = problem(target_size(), free_memory())
    if text:
        print(f"[FO4 Bake] {text}", flush=True)
        raise BakeMemoryError(text)
    return bpy.ops.object.bake(**settings)
