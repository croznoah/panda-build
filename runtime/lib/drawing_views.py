"""Geometry for shaded isometrics and true planar cuts in the drawing exporter."""
import math

import numpy as np
from build123d import Plane, section
from matplotlib.colors import to_rgb
from matplotlib.patches import PathPatch
from matplotlib.path import Path

# Same orthographic basis as drawing_view((1,-1,1), up=Z).
ISO = np.array([[1, 1, 0], [-1, 1, 2], [1, -1, 1]], dtype=float)
ISO /= np.linalg.norm(ISO, axis=1)[:, None]


def mesh(shape, color):
    vertices, indices = shape.tessellate(0.02, 0.1)
    points = np.array([tuple(v) for v in vertices])
    triangles = points[np.asarray(indices)]
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    normals /= np.maximum(1e-15, np.linalg.norm(normals, axis=1)[:, None])
    light = np.clip(normals @ [-0.25, -0.48, 0.84], 0, 1)[:, None]
    rgb = np.array(to_rgb(color)) * (0.61 + 0.48 * light) + 0.12 * light
    return triangles @ ISO.T, np.clip(rgb * 255, 0, 255).astype(np.uint8)


def render_mesh(items, width=1200):
    """Orthographic depth buffer. Only the fills are raster, CAD edges stay vector."""
    triangles, colors = (np.concatenate(a) for a in zip(*items))
    low = triangles.min(axis=(0, 1))
    high = triangles.max(axis=(0, 1))
    w, h = (high - low)[:2]
    factor = width / max(w, h)
    nx, ny = max(1, round(w * factor)), max(1, round(h * factor))
    triangles -= low
    triangles *= [nx / w, ny / h, 1]
    depth = np.full((ny, nx), -np.inf)
    image = np.zeros((ny, nx, 4), dtype=np.uint8)
    for tri, color in zip(triangles, colors):
        a, b, c = tri
        dx, dy, dz = b - a
        ex, ey, ez = c - a
        det = dx * ey - dy * ex
        if det <= 1e-10:
            continue
        x0, y0 = np.floor(tri[:, :2].min(axis=0)).astype(int)
        x1, y1 = np.ceil(tri[:, :2].max(axis=0)).astype(int)
        region = np.s_[y0:min(y1, ny), x0:min(x1, nx)]
        z = depth[region]
        y, x = np.ogrid[:z.shape[0], :z.shape[1]]
        x, y = x + (x0 + 0.5 - a[0]), y + (y0 + 0.5 - a[1])
        u, v = (x * ey - y * ex) / det, (y * dx - x * dy) / det
        surface = a[2] + dz * u + ez * v
        hit = (u >= -1e-8) & (v >= -1e-8) & (u + v <= 1.00000001) & (surface > z)
        z[hit] = surface[hit]
        image[region][hit, :3] = color
        image[region][hit, 3] = 255
    return image, w, h


def place_image(sheet, image, x, y, w, h):
    sheet.ax.imshow(image, origin="lower", extent=(x-w/2, x+w/2, y-h/2, y+h/2),
                    interpolation="antialiased", zorder=0)


def cut_profile(shape, holes):
    """Choose a cut through the widest bore, or the centre of the bounding box."""
    bb = shape.bounding_box()
    def priority(h):
        axis = 2 if h["axis"] == "Y" else 1
        return h["d"], -abs(h["at"][axis] - tuple(bb.center())[axis])

    hole = max(holes, key=priority, default=None)
    # For a Y bore use a horizontal slice, seen from above. Otherwise look from front.
    horizontal = hole and hole["axis"] == "Y"
    axis = 2 if horizontal else 1
    plane = Plane.XY if horizontal else Plane.XZ
    pos = hole["at"][axis] if hole else tuple(bb.center())[axis]
    offset = [0, 0, 0]
    offset[axis] = pos
    cut = section(shape, section_by=Plane(origin=offset, x_dir=plane.x_dir, z_dir=plane.z_dir))
    profiles = []
    for face in cut.faces():
        loops = []
        for wire in [face.outer_wire(), *face.inner_wires()]:
            # Parameterise the complete wire in traversal order, preserving sharp corners.
            pts = []
            for edge in wire.order_edges():
                n = 1 if edge.geom_type.name == "LINE" else 64
                seq = [tuple(edge.position_at(i / n)) for i in range(n + 1)]
                if pts and math.dist(pts[-1], seq[-1]) < math.dist(pts[-1], seq[0]):
                    seq.reverse()
                pts.extend(seq)
            ring = np.array(pts)[:, [0, 3-axis]]
            x, y = ring.T
            area = x @ np.roll(y, -1) - y @ np.roll(x, -1)
            if (area < 0) != bool(loops):
                ring = ring[::-1]
            loops.append(ring)
        profiles.append(loops)
    return profiles, "front" if horizontal else "top", pos


def hatch(sheet, profiles, origin, scale):
    for loops in profiles:
        paths = [Path(np.vstack((ring, ring[0])) * scale + origin, closed=True) for ring in loops]
        patch = PathPatch(Path.make_compound_path(*paths), facecolor="white", edgecolor="#455059",
                          hatch="///", lw=0.4)
        sheet.ax.add_patch(patch)
        for path in paths:
            sheet.line(path.vertices, lw=1.05)
