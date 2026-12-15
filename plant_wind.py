"""Wind weight cases selected by mesh geometry."""
import numpy as np

from .mesh_inspector import BodyType, inspect_mesh

SOLID_NOTE = "Detected: solid 3D plant (no cards) — base locked, tip sway"
CARD_NOTE = "Detected: cards only — classic leaf-card wind"
MIXED_NOTE = "Detected: solid body with cards — body still, cards flutter"


def _smooth(t):
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def classify_wind(obj, plant_type, axis, invert, reference_nif):
    """Custom/specialized wind modes retain their existing authored behavior."""
    if (plant_type not in {'AUTO', None}
            or axis.upper() != 'Z' or invert or reference_nif
            or obj.get("fo4_underwater") or obj.vertex_groups.get("WindPin")
            or any(m.type == 'ARMATURE' and m.object and "Wind" not in m.object.data.bones
                   for m in obj.modifiers)):
        return None
    return inspect_mesh(obj, details=False, source="wind")


# Highest wind of a solid 3D plant (case SOLID_3D). Was 0.51 (vanilla plant
# median). Billy, 2026-12-15, in game on GSGlowPlant07 with the still-base ramp:
# when the wind picks up it moves too much and the inside pokes out through
# the outside for a moment; asked for about half (0.255). Second test the same
# day: still too much, halve again (0.1275). Third test: Billy compared 0.10
# and 0.08 copies in game and chose 0.08 (~20/255). Thick modelled parts have
# no give like a thin card. Cards and mixed plants keep their own values.
SOLID_3D_WIND_MAX = .08


def geometry_weights(result, coordinates, base_anchor):
    """Return new per-vertex weights, or None to use the classic rules."""
    vertices = np.asarray(coordinates)
    if not len(vertices):
        return None, ""
    low, high = result.bounds
    height = high[2] - low[2]
    if height <= 1e-8:
        return None, CARD_NOTE if result.body_type == BodyType.CARDS_ONLY else ""
    if result.body_type == BodyType.SOLID_3D:
        t = ((vertices[:, 2] - low[2]) / height - base_anchor) / (1 - base_anchor)
        weights = SOLID_3D_WIND_MAX * _smooth(t)
        # Small disconnected bulbs or studs move together at one height.
        for patch in result.patches:
            ix = list(patch.vertices)
            if (np.linalg.norm(np.ptp(vertices[ix], axis=0)) <= .06 * height
                    and np.all(t[ix] > 0)):
                weights[ix] = SOLID_3D_WIND_MAX * _smooth(t[ix].min())
        return weights, SOLID_NOTE
    if result.body_type == BodyType.SOLID_WITH_CARDS:
        from mathutils.kdtree import KDTree

        # A welded point shared by a card and the body must stay still, even
        # if the Blender/NIF topology represents it with separate vertices.
        exclusive = {i for patch in result.cards for i in patch.vertices}
        return _flutter(result, vertices, exclusive, height, KDTree), MIXED_NOTE
    return None, CARD_NOTE if result.body_type == BodyType.CARDS_ONLY else ""


def _flutter(result, vertices, card_vertices, height, tree_type):
    weights = np.zeros(len(vertices))
    # Vertices of the body are supplied separately by the geometry report.
    fixed = list(result.non_card_vertices)
    tree = tree_type(len(fixed)) if fixed else None
    if tree is not None:
        for i in fixed:
            tree.insert(vertices[i], i)
        tree.balance()
    for patch in result.cards:
        ix = list(patch.vertices)
        points = vertices[ix]
        if tree is not None:
            distance = np.array([tree.find(p)[2] for p in points])
            if distance.min() > .04 * height:
                distance = points[:, 2] - points[:, 2].min()
        else:
            distance = points[:, 2] - points[:, 2].min()
        distance -= distance.min()
        ramp = distance / max(float(distance.max()), 1e-12)
        weights[ix] = np.maximum(weights[ix], .80 * _smooth(ramp))
    if tree is not None:
        close = [i for i in card_vertices if tree.find(vertices[i])[2] < height * 2e-6]
        weights[close] = 0
    weights[fixed] = 0
    weights[list(result.root_vertices)] = 0
    return weights
