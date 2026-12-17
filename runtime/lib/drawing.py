"""Engineering drawings of the exported parts: python -m drawing [--title T] [--parts a,b] [--png]

Multi-part exports start with exploded assembly sheets and a bill of materials.
For each printed part (references are skipped) it makes one A3 sheet in third-angle
projection with extra feature sheets as needed. Includes shaded isometrics,
hatched sections, front, top and right views with hidden lines,
overall dimensions, hole callouts and a hole table measured from the part's
lower-left corner (datum), a notes box with the requirement checks, and a title
block (title, part, material, process, mass, scale, units, general tolerance).

Writes out/drawings/<part>.pdf, <part>.dxf (views at 1:1 in mm, for laser cutters
and CAD) and, with --png, <part>.png previews. All sheets also go to
out/drawings/drawings.pdf. Reads out/manifest.json, out/step/*.step and
out/requirements.json, so run model.py first.
"""
import argparse
import datetime
import json
import math
import os
import sys
import warnings

warnings.filterwarnings("ignore")

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import numpy as np
from drawing_views import cut_profile, hatch, mesh, place_image, render_mesh
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.font_manager import FontProperties, fontManager
from matplotlib.textpath import TextToPath
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
from build123d import Edge, GeomType, Vector, import_step  # noqa: E402

import exact_box  # noqa: E402,F401  makes Shape.bounding_box quick on round and spline faces

OUT = "out"
SHEET_W, SHEET_H = 420.0, 297.0          # A3 landscape, mm
MARGIN = 10.0
TITLE_W, TITLE_H = 180.0, 44.0
SCALES = [10, 5, 4, 2, 1.5, 1.25, 1, 1 / 1.25, 1 / 1.5, 1 / 2, 1 / 2.5, 1 / 4, 1 / 5, 1 / 10, 1 / 20, 1 / 50]
INK, SECONDARY = "#14191e", "#455059"
THIN, THICK = 0.52, 1.12  # points
FONT = 3.2 * 72 / 25.4
# Static instances of the UI's Figtree Latin variable font, available inside the sandbox.
FONTS = {w: os.path.join(os.path.dirname(__file__), "fonts", f"Figtree-{style}.ttf")
         for w, style in (("normal", "Regular"), ("bold", "Bold"))}
for font in FONTS.values():
    fontManager.addfont(font)
matplotlib.rcParams.update({"pdf.fonttype": 42, "text.parse_math": False, "lines.scale_dashes": False})

# Views: direction from the part to the viewer, view "up", and how model axes map to (x, y).
VIEWS = {
    "front": ((0, -1, 0), (0, 0, 1), ("X", "Z")),
    "top": ((0, 0, 1), (0, 1, 0), ("X", "Y")),
    "right": ((1, 0, 0), (0, 0, 1), ("Y", "Z")),
    "iso": ((1, -1, 1), (0, 0, 1), None),
}


def scale_text(s):
    return f"{s:g}:1" if s >= 1 else f"1:{(1 / s):g}"


def polyline(edge, tol=0.15):
    """Points along an edge in the view's 2D coordinates."""
    if edge.geom_type == GeomType.LINE:
        pts = [edge.start_point(), edge.end_point()]
    else:
        n = max(8, min(160, int(edge.length / tol ** 0.5 / 2) + 8))
        pts = [edge.position_at(i / n) for i in range(n + 1)]
    return [(p.X, p.Y) for p in pts]


def project(shape, view):
    d, up, _ = VIEWS[view]
    c = shape.bounding_box().center()
    eye = c + Vector(*d) * 2000
    inside = view_box(shape, eye, up, c)
    try:
        vis, hid = shape.drawing_view(eye, up, c)
        vis, hid = [polyline(e) for e in vis], [polyline(e) for e in hid]
    except Exception:
        # build123d tidies the projected edges (splines back to arcs, duplicates dropped), and on
        # some swept and morphed surfaces that tidy-up raises on a degenerate edge. Draw the view
        # from the raw projection instead of losing the whole sheet.
        vis, hid = hidden_lines(shape, eye, up, c)
    # On the same surfaces an edge can come back with a wild curve: an arc turned into the
    # wrong, nearly full circle, or a line running off the sheet. Every real edge lies inside
    # the part's projected bounding box.
    return [ln for ln in vis if inside(ln)], [ln for ln in hid if inside(ln)]


def view_axes(eye, up, look_at):
    from OCP.gp import gp_Ax1, gp_Ax2

    axes = gp_Ax2()
    axes.SetAxis(gp_Ax1(eye.to_pnt(), (eye - look_at).normalized().to_dir()))
    axes.SetYDirection(Vector(up).normalized().to_dir())
    return axes


def view_box(shape, eye, up, look_at, slack=0.5):
    """A test for whether a projected polyline stays inside the part's outline box in this view."""
    from OCP.HLRAlgo import HLRAlgo_Projector

    projector = HLRAlgo_Projector(view_axes(eye, up, look_at))
    # Projected edges are centred on the look-at point; Project gives positions offset from it.
    ox, oy = projector.Project(look_at.to_pnt())[:2]
    box = shape.bounding_box()
    corners = [projector.Project(Vector(x, y, z).to_pnt())[:2]
               for x in (box.min.X, box.max.X) for y in (box.min.Y, box.max.Y) for z in (box.min.Z, box.max.Z)]
    xs, ys = [x - ox for x, _ in corners], [y - oy for _, y in corners]
    x0, x1, y0, y1 = min(xs) - slack, max(xs) + slack, min(ys) - slack, max(ys) + slack
    return lambda line: all(x0 <= x <= x1 and y0 <= y <= y1 for x, y in line)


def hidden_lines(shape, eye, up, look_at):
    """Visible and hidden polylines of a view, straight from OpenCascade's hidden-line removal."""
    from OCP.BRepLib import BRepLib
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from build123d.topology.shape_core import downcast

    algo = HLRBRep_Algo()
    algo.Add(shape.wrapped)
    algo.Projector(HLRAlgo_Projector(view_axes(eye, up, look_at)))
    algo.Update()
    algo.Hide()
    out = HLRBRep_HLRToShape(algo)

    def lines(*compounds):
        found = []
        for compound in compounds:
            if compound.IsNull():
                continue
            explorer = TopExp_Explorer(compound, TopAbs_EDGE)
            while explorer.More():
                edge = downcast(explorer.Current())
                explorer.Next()
                try:
                    BRepLib.BuildCurves3d_s(edge, 1e-6)
                    edge = Edge(edge)
                    if edge.length > 1e-6:
                        found.append(polyline(edge))
                except Exception:
                    continue  # a degenerate sliver of the projection; nothing to draw
        return found

    return (lines(out.VCompound(), out.Rg1LineVCompound(), out.OutLineVCompound()),
            lines(out.HCompound(), out.OutLineHCompound(), out.Rg1LineHCompound()))


def extent(lines):
    xs = [x for ln in lines for x, _ in ln] or [0]
    ys = [y for ln in lines for _, y in ln] or [0]
    return min(xs), min(ys), max(xs), max(ys)


def round_features(shape):
    """Axis-aligned round holes: [{d, axis, at(x,y,z)}]. Concave fillets are also
    cylinders whose normals face their axis, so a feature counts as a hole only when
    its faces cover (nearly) the full circle around that axis."""
    acc = {}
    for face in shape.faces().filter_by(GeomType.CYLINDER):
        try:
            r = face.radius
            ax = face.axis_of_rotation
        except Exception:
            continue
        c = face.center()
        n = face.normal_at(c)
        rel = ax.position - c
        radial = rel - ax.direction * rel.dot(ax.direction)
        if n.dot(radial) <= 0:
            continue  # boss / outside round, not a hole
        dirn = ax.direction
        axis = max(("X", "Y", "Z"), key=lambda k: abs(getattr(dirn, k)))
        if abs(getattr(dirn, axis)) < 0.999:
            continue  # inclined hole: left to the model views
        length = getattr(face.bounding_box().size, axis)
        if length <= 1e-6 or r <= 1e-6:
            continue
        coverage = face.area / (2 * math.pi * r * length)
        p = ax.position
        key = (axis, round(2 * r, 2)) + tuple(round(getattr(p, k), 2) for k in "XYZ" if k != axis)
        hit = acc.setdefault(key, {"axis": axis, "d": round(2 * r, 2), "at": (p.X, p.Y, p.Z), "coverage": 0.0})
        hit["length"] = max(hit.get("length", 0), length)
        hit["coverage"] = max(hit["coverage"], 0) + coverage
    return [h for h in acc.values() if h["coverage"] >= 0.95]


class Sheet:
    """One A3 page drawn in millimetres."""

    def __init__(self):
        self.fig = plt.figure(figsize=(SHEET_W / 25.4, SHEET_H / 25.4))
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        self.ax.set_xlim(0, SHEET_W)
        self.ax.set_ylim(0, SHEET_H)
        self.ax.set_aspect("equal")
        self.ax.axis("off")
        self.overflow = []

    def line(self, pts, lw=THIN, ls="-", color=INK):
        xs, ys = zip(*pts)
        self.ax.plot(xs, ys, lw=lw, ls=ls, color=color, solid_capstyle="round", dash_capstyle="butt")

    def rect(self, x, y, w, h, lw=THIN):
        self.line([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)], lw=lw)

    def text(self, x, y, s, size=1.0, ha="left", va="baseline", rot=0, weight="normal", color=INK, width=None):
        prop = FontProperties(family=["Figtree", "DejaVu Sans"], weight=weight, size=FONT * size)
        s = " ".join(str(s).split())
        if width:
            measure = TextToPath().get_text_width_height_descent
            limit = width * 72 / 25.4
            if measure(s, prop, False)[0] > limit:
                while s and measure(s + "…", prop, False)[0] > limit:
                    s = s[:-1]
                s += "…"
        self.ax.text(x, y, s, fontproperties=prop, ha=ha, va=va, rotation=rot, color=color)

    def frame(self):
        self.rect(MARGIN, MARGIN, 400, 277, lw=THICK)
        self.rect(4, 4, 412, 289)
        for i in range(8):
            for y in (4, 287):
                x = 10 + i * 50
                if i:
                    self.line([(x, y), (x, y + 6)])
                self.text(x + 25, y + 3, 8 - i, 0.85, ha="center", va="center", weight="bold")
        for i in range(6):
            for x in (4, 410):
                y = 10 + i * 277 / 6
                if i:
                    self.line([(x, y), (x + 6, y)])
                self.text(x + 3, y + 277 / 12, "ABCDEF"[i], 0.85, ha="center", va="center", weight="bold")

    def arrow(self, tip, tail):
        dx, dy = tail[0] - tip[0], tail[1] - tip[1]
        L = math.hypot(dx, dy) or 1
        ux, uy = dx / L, dy / L
        a, w = 2.6, 0.8
        pts = [tip, (tip[0] + ux * a - uy * w, tip[1] + uy * a + ux * w), (tip[0] + ux * a + uy * w, tip[1] + uy * a - ux * w)]
        self.ax.fill(*zip(*pts), color=INK, lw=0)

    def dim(self, p1, p2, offset, value, horizontal):
        # Flip coordinates for vertical dimensions. Use outside arrows on short spans.
        def point(u, v):
            return (u, v) if horizontal else (v, u)
        a, b = (p1[0], p2[0]) if horizontal else (p1[1], p2[1])
        base = p1[1] if horizontal else p1[0]
        v = base + offset
        sign = math.copysign(1, offset)
        for u in (a, b):
            self.line([point(u, base + sign * 1.2), point(u, v + sign * 1.8)])
        extra = 5 if b - a < 5 else 0
        self.line([point(a - extra, v), point(b + extra, v)])
        self.arrow(point(a, v), point(a - extra if extra else b, v))
        self.arrow(point(b, v), point(b + extra if extra else a, v))
        self.text(*point((a + b) / 2, v + (1 if horizontal else -1)), fmt(value),
                  size=1.18, ha="center" if horizontal else "right", va="bottom" if horizontal else "center",
                  rot=0 if horizontal else 90)


def fmt(v):
    return f"{v:.2f}".rstrip("0").rstrip(".")


def surface_details(shape):
    """Round, tapered and bevel surfaces. Avoid assuming a cone is a screw seat."""
    groups = {}

    def add(size, axis, length):
        key = (size, axis, fmt(length))
        groups[key] = groups.get(key, 0) + 1

    for face in shape.faces():
        if face.geom_type == GeomType.PLANE:
            n = face.normal_at()
            axes = [k for k in "XYZ" if abs(getattr(n, k)) > 1e-5]
            if len(axes) == 2:
                a, b = axes
                box = face.bounding_box().size
                angle = math.degrees(math.atan2(abs(getattr(n, a)), abs(getattr(n, b))))
                add(f"{fmt(getattr(box, a))} × {fmt(angle)}°", a + b, getattr(box, b))
            continue
        if face.geom_type not in (GeomType.CYLINDER, GeomType.CONE):
            continue
        axis = face.axis_of_rotation
        if axis is None:
            continue
        direction = max("XYZ", key=lambda k: abs(getattr(axis.direction, k)))
        if abs(getattr(axis.direction, direction)) < 0.99999:
            continue
        box = face.bounding_box().size
        length = getattr(box, direction)
        if face.geom_type == GeomType.CONE:
            angle = 2 * abs(math.degrees(face.geom_adaptor().Cone().SemiAngle()))
            diameters = [2 * e.radius for e in face.edges() if e.geom_type == GeomType.CIRCLE]
            if diameters:
                add(f"Ø{fmt(max(diameters))} × {fmt(angle)}°", direction, length)
            continue
        full = face.area >= 0.999 * 2 * math.pi * face.radius * length
        if full and face.normal_at(face.center()).dot(axis.position - face.center()) < 0:
            add(f"Ø{fmt(2 * face.radius)}", direction, length)
        elif not full:
            add(f"R{fmt(face.radius)}", direction, length)
    return [(*key, count) for key, count in groups.items()]


HOLE_COLS = [("ID", 14), ("Ø", 15), ("VIEW", 18), ("HORIZ.", 24), ("VERT.", 24), ("LENGTH", 19)]
FACE_COLS = [("SIZE", 40), ("AXIS", 22), ("LENGTH", 28), ("QTY", 24)]
TOL_COLS = [("FEATURE", 40), ("SPECIFICATION", 42), ("LIMITS", 32)]
TOL_ROWS = 8  # the most tolerance rows a main sheet gives room to


def _dev(v, upper=True):
    return ("+0" if upper else "−0") if abs(v) < 5e-7 else f"{'+' if v > 0 else '−'}{fmt(abs(v))}"


def tolerance_rows(entries):
    """Rows for a part's TOLERANCES table from out/tolerances.json features."""
    rows = []
    order = {"datum": 0, "size": 1, "fit": 2}
    for e in sorted(entries, key=lambda e: order.get(e["kind"], 3)):
        kind = e["kind"]
        if kind == "datum":
            rows.append((e["feature"], f"DATUM {e['letter']}", ""))
        elif kind == "size":
            up, lo = e["upper"], e["lower"]
            spec = f"{fmt(e['nominal'])} ±{fmt(up)}" if abs(up + lo) < 1e-9 else f"{fmt(e['nominal'])} {_dev(up)}/{_dev(lo, False)}"
            rows.append((e["feature"], spec, f"{e['limits'][0]:.3f} – {e['limits'][1]:.3f}"))
        elif kind == "fit":
            rows.append((e["feature"], f"Ø{fmt(e['nominal'])} {e['code']}  ({e['fit']})", f"{e['limits'][0]:.3f} – {e['limits'][1]:.3f}"))
        elif kind.startswith("gdt:"):
            frame = f"{e['symbol']}  {'Ø' if e.get('diameter') else ''}{fmt(e['value'])}" + (f"  |  {e['datums'].replace(' ', ' | ')}" if e.get("datums") else "")
            rows.append((e["feature"], frame, e["characteristic"].upper()))
    return rows
ROWS_PER_COLUMN = 30


def feature_data(shape, reserve=0):
    """reserve: table rows the main sheet keeps for other tables (tolerances)."""
    budget = max(6, 16 - reserve)
    holes, surfaces = round_features(shape), surface_details(shape)
    # Coaxial steps share a centre mark and ID. Keep each diameter and length.
    centers = {}
    for h in holes:
        key = (h["axis"], *(round(v, 4) for v, k in zip(h["at"], "XYZ") if k != h["axis"]))
        centers.setdefault(key, []).append(h)
    groups = {}
    for steps in centers.values():
        steps.sort(key=lambda h: -h["d"])
        first = steps[0]
        first["steps"] = [(h["d"], h["length"]) for h in steps]
        groups.setdefault((first["axis"], first["d"]), []).append(first)
    face_count = min(len(surfaces), max(min(6, budget), budget - len(holes)))
    hole_count = min(len(holes), budget - face_count)
    # Keep stepped bores together across the main sheet boundary.
    if hole_count < len(holes):
        used = 0
        for key in sorted(groups, key=lambda k: (-k[1], k[0])):
            for h in groups[key]:
                used += len(h["steps"])
                if used > hole_count:
                    hole_count = max(1, used - len(h["steps"]))
                    break
            if used > hole_count:
                break
    extra = max(0, len(holes) - hole_count) + max(0, len(surfaces) - face_count)
    return holes, groups, surfaces, hole_count, face_count, math.ceil(extra / (3 * ROWS_PER_COLUMN))


def continuation(part, title, page, pages, rows):
    s = Sheet()
    s.frame()
    s.text(20, 269, part.get("label") or part["name"], 2, weight="bold", width=245)
    s.text(400, 269, "FEATURE TABLES   /   CONTINUED", 1.2, ha="right", weight="bold")
    s.text(20, 259, "Dimensions in mm. Hole positions from the lower left of each view. Repeated IDs identify coaxial steps.")
    for col in range(3):
        chunk = rows[col * ROWS_PER_COLUMN:(col + 1) * ROWS_PER_COLUMN]
        y = 248
        for name, columns in [("HOLE TABLE", HOLE_COLS), ("SURFACE DETAILS", FACE_COLS)]:
            items = [row for label, row in chunk if label == name]
            if items:
                y = schedule(s, y, name, columns, items, len(items), 20 + 132 * col)
    s.line([(10, 28), (410, 28)], THICK)
    s.text(20, 17, title, 1.3, weight="bold", width=260)
    s.text(400, 17, f"Panda Build     /     A3     /     SHEET   {page} of {pages}", 1.1, ha="right")
    return s


def draw_cut(sheet, shape, holes, origins, scale, area):
    profiles, source, pos = cut_profile(shape, holes)
    if not profiles:
        return
    pts = np.vstack([ring for loops in profiles for ring in loops])
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    w, h = hi - lo
    if min(w, h) < 1e-5:
        return
    x, y, width, height = area
    ratio = choose_scale(min(width / w, height / h))
    start = np.array([x, y]) - (lo + hi) * ratio / 2
    hatch(sheet, profiles, start, ratio)
    left, bottom = lo * ratio + start
    _, top = hi * ratio + start
    sheet.text(x, bottom - 9, f"SECTION A–A    {scale_text(ratio)}", 0.98,
               weight="bold", ha="center", color=SECONDARY)

    # Mark the cut on its parent view, with arrows pointing in the viewing direction.
    bb = shape.bounding_box()
    ox, oy = origins[source]
    axis = "Y" if source == "top" else "Z"
    cy = oy + (pos - getattr(bb.center(), axis)) * scale
    half = bb.size.X * scale / 2 + 6
    sign = 1 if source == "top" else -1
    sheet.line([(ox - half, cy), (ox + half, cy)], lw=0.75, ls=(0, (12, 3, 2, 3)))
    for end in (ox - half, ox + half):
        tail = (end, cy - sign * 7)
        sheet.line([tail, (end, cy)])
        sheet.arrow((end, cy), tail)
        sheet.text(end, cy - sign * 10, "A", ha="center", va="center", weight="bold")

    # Dimension the straight lands and thickness changes of the actual cut.
    levels = set()
    spans = set()
    for loops in profiles:
        for ring in loops:
            for a, b in zip(ring, np.roll(ring, -1, axis=0)):
                if abs(a[1] - b[1]) < 1e-5 and abs(a[0] - b[0]) * ratio > 1:
                    levels.add(round(a[1], 5))
                if abs(a[0] - b[0]) < 1e-5 and abs(a[1] - b[1]) * ratio > 1:
                    spans.add(round(a[0], 5))

    def chain(coords, horizontal):
        coords = sorted(coords)
        if len(coords) < 2 or len(coords) > 9:
            return
        # Skip dimension strings too short for the measured text and arrowheads.
        for a, b in zip(coords, coords[1:]):
            if (b - a) * ratio < max(5, len(fmt(b - a)) * 2.3):
                continue
            if horizontal:
                p, q = (start[0] + a * ratio, top), (start[0] + b * ratio, top)
            else:
                p, q = (left, start[1] + a * ratio), (left, start[1] + b * ratio)
            sheet.dim(p, q, 7 if horizontal else -7, b - a, horizontal)
    chain(levels, False)
    chain(spans, True)


def pattern_dimensions(sheet, groups, origins, bb, scale, plan):
    # Draw the main rectangular hole pattern outside the plan view.
    candidates = [hs for (axis, _), hs in groups.items() if axis == "Z" and len(hs) > 1]
    holes = max(candidates, key=len, default=[])
    ox, oy = origins["top"]
    for i, horizontal in enumerate([True, False]):
        values = sorted({round(h["at"][i], 4) for h in holes})
        middle = tuple(bb.center())[i]
        if len(values) >= 2:
            # Overall pitch between the extreme hole centres.
            spans = [(values[0] - middle, values[-1] - middle)]
        else:
            # When free, use the lane for wall offsets and widths of bosses/pockets.
            half = tuple(bb.size)[i] / 2
            positions = {-round(half, 5), round(half, 5)}
            for line in plan:
                if len(line) != 2:
                    continue
                a, b = line
                if abs(a[i] - b[i]) < 1e-5 and abs(a[1-i] - b[1-i]) * scale > 3:
                    positions.add(round(a[i], 5))
            if not 2 < len(positions) <= 8:
                continue
            values = sorted(positions)
            spans = zip(values, values[1:])
        for low, high in spans:
            if (high - low) * scale < max(6, len(fmt(high - low)) * 2.6):
                continue
            if horizontal:
                y = oy + bb.size.Y * scale / 2
                sheet.dim((ox + low * scale, y), (ox + high * scale, y), 10, high - low, True)
            else:
                x = ox - bb.size.X * scale / 2
                sheet.dim((x, oy + low * scale), (x, oy + high * scale), -15, high - low, False)


def choose_scale(fit):
    return next((s for s in SCALES if s <= fit), 1 / math.ceil(1 / fit))


def schedule(sheet, y, title, columns, rows, total, x=285):
    origin = x
    height = (len(rows) + 2) * 6
    sheet.rect(x, y - height, 114, height, THICK)
    sheet.text(x + 3, y - 3, title, 0.94, va="center", weight="bold")
    count = f"{len(rows)} OF {total}" if len(rows) < total else "mm"
    sheet.text(x + 111, y - 3, count, 0.85, ha="right", va="center")
    for i in range(1, len(rows) + 2):
        sheet.line([(x, y - i * 6), (x + 114, y - i * 6)])
    for head, width in columns:
        if x > origin:
            sheet.line([(x, y - 6), (x, y - height)])
        sheet.text(x + width / 2, y - 9, head, 0.74, ha="center", va="center", weight="bold")
        x += width
    for i, row in enumerate(rows):
        x = origin
        for (_, width), value in zip(columns, row):
            sheet.text(x + width / 2, y - 15 - i * 6, value, 0.85, ha="center", va="center", width=width - 1)
            x += width
    return y - height - 4


class LabelSpace:
    """Score candidate labels against the sheet's rendered lines, dimensions and other labels."""

    def __init__(self, sheet):
        sheet.fig.canvas.draw()
        pixels = np.asarray(sheet.fig.canvas.buffer_rgba())
        self.ink = (pixels[::-1, :, 0] < 235).astype(np.int32)
        self.ppm = pixels.shape[1] / SHEET_W

    def region(self, x, y, width):
        # Allow a little white space around each string.
        x0, x1 = round((x - width / 2 - 0.6) * self.ppm), round((x + width / 2 + 0.6) * self.ppm)
        y0, y1 = round((y - 2) * self.ppm), round((y + 2) * self.ppm)
        return self.ink[y0:y1, x0:x1]

    def choose(self, width, candidates):
        def score(candidate):
            x, y = candidate[:2]
            if not (13 + width / 2 < x < 281 - width / 2 and 59 < y < 283):
                return math.inf
            penalty = self.region(x, y, width).sum()
            if len(candidate) > 2:
                tip, knee, sx = candidate[2:]
                # Sample the entire leader, including the horizontal landing. Existing
                # text boxes carry a much higher penalty than contour crossings.
                path = np.vstack([np.linspace(tip, knee, 60), np.linspace(knee, (knee[0] + sx * 3, y), 12)])
                ix, iy = np.rint(path * self.ppm).astype(int).T
                penalty += self.ink[iy, ix].sum()
            return penalty

        cost, best = min(((score(c), c) for c in candidates), key=lambda pair: pair[0])
        if cost != math.inf:
            self.region(*best[:2], width)[:] = 10
            return best

    def tag(self, sheet, px, py, r, name):
        width = len(name) * 1.9
        dx = r * 0.75 + 1 + width / 2
        dy = r * 0.75 + 2
        pos = self.choose(width, [(px + sx * dx, py + sy * dy) for sy in (1, -1) for sx in (1, -1)]
                          + [(px, py + sign * (r + 3.5)) for sign in (1, -1)])
        if pos:
            sheet.text(*pos, name, size=0.86, ha="center", va="center", weight="bold")

    def leader(self, sheet, px, py, r, ox, oy, label):
        width = len(label) * 1.85
        candidates = []
        for length in (9, 13, 17):
            for sx in ([1, -1] if px >= ox else [-1, 1]):
                for sy in ([1, -1] if py >= oy else [-1, 1]):
                    tip = (px + sx * r * 0.707, py + sy * r * 0.707)
                    knee = (tip[0] + sx * length, tip[1] + sy * length)
                    x = knee[0] + sx * (4 + width / 2)
                    candidates.append((x, knee[1], tip, knee, sx))
        pos = self.choose(width, candidates)
        if pos:
            x, y, tip, knee, sx = pos
            ix, iy = np.rint(np.linspace(tip, knee, 120) * self.ppm).astype(int).T
            self.ink[iy, ix] = 10
            sheet.line([tip, knee, (knee[0] + sx * 3, y)])
            sheet.arrow(tip, knee)
            sheet.text(x, y, label, size=0.9, va="center", ha="center")


def draw_part(part, shape, title, reqs, page, pages, color="#4f7fe0", features=None, tols=(), general="ISO 2768-m", ident=None):
    bb = shape.bounding_box()
    W, D, H = bb.size.X, bb.size.Y, bb.size.Z
    views = {name: project(shape, name) for name in VIEWS}
    iso_ext = extent(views["iso"][0])
    iso_w, iso_h = iso_ext[2] - iso_ext[0], iso_ext[3] - iso_ext[1]

    # Reserve separate regions for aligned views, isometric, schedule and footer.
    gap = 32
    scale = choose_scale(min(200 / (W + D), 141 / (H + D), 138 / W))
    sw, sd, sh = W * scale, D * scale, H * scale
    fx0 = 40 + (200 - sw - sd) * 0.22
    fy0 = 173 - (sh + gap + sd) / 2
    origins = {
        "front": (fx0 + sw / 2, fy0 + sh / 2),
        "top": (fx0 + sw / 2, fy0 + sh + gap + sd / 2),
        "right": (fx0 + sw + gap + sd / 2, fy0 + sh / 2),
    }
    s = Sheet()
    s.frame()

    for name, (ox, oy) in origins.items():
        vis, hid = views[name]
        for ln in hid:
            s.line([(ox + x * scale, oy + y * scale) for x, y in ln], lw=THIN, ls=(0, (3, 1.5)), color=SECONDARY)
        for ln in vis:
            s.line([(ox + x * scale, oy + y * scale) for x, y in ln], lw=THICK)
        label_y = oy - {"front": sh, "top": sd, "right": sh}[name] / 2 - (20 if name in ("front", "right") else 9)
        s.text(ox, label_y, name.upper(), size=0.96, weight="bold", ha="center", color=SECONDARY)

    # Isometric view in the upper right, scaled to fit its box.
    holes, groups, surfaces, hole_count, round_count, _ = features or feature_data(shape)
    tol_rows = tolerance_rows(tols)
    tol_count = min(len(tol_rows), TOL_ROWS)
    table_top = 64 + sum(6 * (count + 2) + 4 for count in (hole_count, round_count, tol_count) if count)
    iso_s = min(117 / max(iso_w, 1e-6), min(140, 260 - table_top) / max(iso_h, 1e-6))
    ix, iy = 342, (table_top + 294) / 2
    icx, icy = (iso_ext[0] + iso_ext[2]) / 2, (iso_ext[1] + iso_ext[3]) / 2
    try:
        image, _, _ = render_mesh([mesh(shape, color)])
        place_image(s, image, ix, iy, iso_w * iso_s, iso_h * iso_s)
    except Exception as error:
        print(f"[drawing] Using outline view for {part['name']}: {error}")
    for ln in views["iso"][0]:
        s.line([(ix + (x - icx) * iso_s, iy + (y - icy) * iso_s) for x, y in ln], lw=THICK * 0.85)
    s.text(ix, iy - iso_h * iso_s / 2 - 7, "ISOMETRIC (NOT TO SCALE)" if abs(iso_s - scale) > 1e-6 else "ISOMETRIC", size=0.96, weight="bold", ha="center", color=SECONDARY)

    # Overall dimensions.
    fx, fy = origins["front"]
    s.dim((fx - sw / 2, fy - sh / 2), (fx + sw / 2, fy - sh / 2), -9, W, True)
    s.dim((fx - sw / 2, fy - sh / 2), (fx - sw / 2, fy + sh / 2), -9, H, False)
    rx, ry = origins["right"]
    s.dim((rx - sd / 2, ry - sh / 2), (rx + sd / 2, ry - sh / 2), -9, D, True)

    # Use the free quadrant above the end view, with its own scale for the cut.
    x0 = fx0 + sw + 23
    y0 = fy0 + sh + 20
    if holes or surfaces or len(shape.faces()) > 6:
        try:
            draw_cut(s, shape, holes, origins, scale,
                     ((x0 + 270) / 2, (y0 + 263) / 2, 270 - x0, 263 - y0))
        except Exception as error:
            print(f"[drawing] Section unavailable for {part['name']}: {error}")

    # Holes: centre marks, callouts and a table, datum = bounding-box minimum corner.
    table = []
    letters = {"Z": "top", "Y": "front", "X": "right"}
    pattern_dimensions(s, groups, origins, bb, scale, views["top"][0])
    labels = LabelSpace(s) if holes else None
    leaders = []
    tag = 0
    for (axis, d), hs in sorted(groups.items(), key=lambda kv: (-kv[0][1], kv[0][0])):
        view = letters[axis]
        ox, oy = origins[view]
        mx, my = VIEWS[view][2]
        c = bb.center()
        letter = chr(ord("A") + tag) if tag < 26 else f"H{tag}"
        tag += 1
        hs.sort(key=lambda h: (h["at"]["XYZ".index(my)], h["at"]["XYZ".index(mx)]))
        for k, h in enumerate(hs):
            at = dict(zip("XYZ", h["at"]))
            px = ox + (at[mx] - getattr(c, mx)) * scale
            py = oy + (at[my] - getattr(c, my)) * scale
            r = d / 2 * scale
            m = r + 1.5
            s.line([(px - m, py), (px + m, py)], lw=0.42, ls=(0, (6, 1.5, 1, 1.5)), color="#444444")
            s.line([(px, py - m), (px, py + m)], lw=0.42, ls=(0, (6, 1.5, 1, 1.5)), color="#444444")
            name = f"{letter}{k + 1}"
            labels.tag(s, px, py, r, name)
            if k == 0:
                label = f"{len(hs)}× Ø{fmt(d)}" if len(hs) > 1 else f"Ø{fmt(d)}"
                leaders.append((px, py, r, ox, oy, label))
            for diameter, length in h["steps"]:
                table.append((name, fmt(diameter), view.upper(), f"{mx} {fmt(at[mx] - getattr(bb.min, mx))}",
                              f"{my} {fmt(at[my] - getattr(bb.min, my))}", fmt(length)))
    for leader in leaders:
        labels.leader(s, *leader)

    y = table_top
    if tol_rows:
        y = schedule(s, y, "TOLERANCES", TOL_COLS, tol_rows[:tol_count], len(tol_rows))
    if table:
        y = schedule(s, y, "HOLE TABLE", HOLE_COLS, table[:hole_count], len(table))
    if surfaces:
        schedule(s, y, "SURFACE DETAILS", FACE_COLS, surfaces[:round_count], len(surfaces))
    s.overflow = [("HOLE TABLE", row) for row in table[hole_count:]]
    s.overflow.extend(("SURFACE DETAILS", row) for row in surfaces[round_count:])

    x0, y0 = SHEET_W - MARGIN - TITLE_W, MARGIN
    s.line([(MARGIN, y0 + TITLE_H), (410, y0 + TITLE_H)], THICK)
    s.text(14, 48, "GENERAL NOTES", weight="bold")
    notes = ["Dimensions in millimetres. Do not scale drawing.",
             f"General tolerances per {general} unless specified.",
             "Views use third-angle projection."]
    if holes:
        notes.append("Hole coordinates originate at each view’s lower left.")
    if any(len(row[1]) == 2 for row in surfaces):
        notes.append("Bevels list run and angle, then rise on the second axis.")
    if len(holes) > sum(map(len, groups.values())):
        notes.append("Repeated hole IDs denote coaxial steps.")
    if s.overflow:
        notes.append("Additional features on the following sheet.")
    if len(tol_rows) > tol_count:
        notes.append(f"{len(tol_rows) - tol_count} more tolerances in tolerances.json.")
    if any(e["kind"] == "fit" for e in tols):
        notes.append("Fits per ISO 286; limits in the tolerance table.")
    if "FDM" in str(part.get("process")).upper():
        notes.append("Verify printed hole sizes before fitting.")
    for i, note in enumerate(notes, 1):
        s.text(14, 48 - i * min(6, 34 / len(notes)), i, 0.9, weight="bold")
        s.text(20, 48 - i * min(6, 34 / len(notes)), note, 0.95)

    if reqs:
        s.line([(112, 10), (112, 54)])
        s.text(116, 48, "REQUIREMENTS", weight="bold")
        s.text(226, 48, f"{sum(r['passed'] for r in reqs)} / {len(reqs)} PASSED", 0.85, ha="right")
        for i, r in enumerate(reqs[:8], 1):
            y = 47 - 4.2 * i
            tgt = "–".join(map(str, r["target"])) if r["op"] == "between" else r["target"]
            op = r["op"]
            rule = "" if op == "is" else f"  ({tgt})" if op == "between" else f"  ({op} {tgt})"
            s.text(116, y, "PASS" if r["passed"] else "FAIL", 0.85, weight="bold")
            s.text(129, y, r["name"], 0.9, width=53)
            s.text(226, y, f"{r['value']}{rule} {r.get('unit', '')}", 0.9, ha="right", width=42)

    # Title block, with a dedicated identity strip above two rows of fields.
    s.rect(x0, y0, TITLE_W, TITLE_H, THICK)
    s.text(234, 48.5, title, 1.0, color=SECONDARY, width=126)
    s.text(234, 41, part.get("label") or part["name"], 1.85, weight="bold", width=126)
    if ident:
        s.text(362, 48.5, f"{ident.get('number', '')}   REV {ident.get('rev', '—')}", 0.95, ha="right", weight="bold")
    s.line([(365, 38), (365, 54)])
    s.text(387.5, 46, "Panda Build", 1.55, weight="bold", ha="center", va="center")

    def fields(y, cells):
        x = x0
        s.line([(x, y + 14), (410, y + 14)])
        for w, label, value in cells:
            if x > x0:
                s.line([(x, y), (x, y + 14)])
            s.text(x + 2.5, y + 9.6, label, 0.75, color=SECONDARY, weight="bold")
            s.text(x + 2.5, y + 3.2, value, 1.12, width=w - 5)
            x += w

    fields(24, [(56, "MATERIAL", part.get("material") or "—"),
                (39, "PROCESS", part.get("process") or "—"),
                (30, "MASS", f"{part['mass_g']} g" if part.get("mass_g") else "—"),
                (55, "SIZE (W × D × H)", f"{fmt(W)} × {fmt(D)} × {fmt(H)} mm")])
    fields(10, [(35, "DATE", datetime.date.today().isoformat()), (35, "TOLERANCE", general),
                (33, "PROJECTION", "Third angle"), (29, "SCALE", scale_text(scale)),
                (20, "SIZE", "A3"), (28, "SHEET", f"{page} / {pages}")])

    return s, views, scale


def write_dxf(path, views, shape, title, part):
    import ezdxf

    doc = ezdxf.new("R2010", setup=True)
    doc.units = ezdxf.units.MM
    doc.layers.add("VISIBLE", color=7)
    doc.layers.add("HIDDEN", color=8, linetype="DASHED")
    doc.layers.add("DIMENSIONS", color=3)
    msp = doc.modelspace()
    bb = shape.bounding_box()
    W, D, H = bb.size.X, bb.size.Y, bb.size.Z
    gap = max(20.0, 0.15 * max(W, D, H))
    offsets = {"front": (W / 2, H / 2), "top": (W / 2, H + gap + D / 2), "right": (W + gap + D / 2, H / 2)}
    for name, (ox, oy) in offsets.items():
        vis, hid = views[name]
        for ln in vis:
            msp.add_lwpolyline([(ox + x, oy + y) for x, y in ln], dxfattribs={"layer": "VISIBLE"})
        for ln in hid:
            msp.add_lwpolyline([(ox + x, oy + y) for x, y in ln], dxfattribs={"layer": "HIDDEN"})
    dim = msp.add_linear_dim(base=(0, -gap / 2), p1=(0, 0), p2=(W, 0), dimstyle="EZDXF", dxfattribs={"layer": "DIMENSIONS"})
    dim.render()
    dim = msp.add_linear_dim(base=(-gap / 2, 0), p1=(0, 0), p2=(0, H), angle=90, dimstyle="EZDXF", dxfattribs={"layer": "DIMENSIONS"})
    dim.render()
    msp.add_text(f"{title} - {part.get('label') or part['name']} (1:1, mm)", height=3.5, dxfattribs={"layer": "DIMENSIONS"}).set_placement((0, -gap))
    doc.saveas(path)


ASSEMBLY_LIMIT = 8


def assembly_sheet(parts, shapes, colors, title, page, pages):
    """Explode along Z in assembled height order. Keep each part's XY placement."""
    s = Sheet()
    s.frame()
    start = (page - 1) * ASSEMBLY_LIMIT
    indices = range(start, min(start + ASSEMBLY_LIMIT, len(parts)))
    components = []
    combined = []
    for i in indices:
        shape = shapes[i]
        center = shape.bounding_box().center()
        item = mesh(shape, colors[i])
        combined.append(item)
        image, w, h = render_mesh([item])
        projected = item[0].reshape(-1, 3)
        midpoint = (projected.min(axis=0) + projected.max(axis=0)) / 2
        components.append((center.Z, i, image, w, h, midpoint[0], midpoint[1]))
    components.sort(key=lambda c: (c[0], c[6]))
    left = min(x - w / 2 for _, _, _, w, _, x, _ in components)
    right = max(x + w / 2 for _, _, _, w, _, x, _ in components)
    gap = min(22, 76 / len(components))
    ratio = min(184 / (right - left), (206 - gap * (len(components) - 1)) / sum(c[4] for c in components))
    # Preserve any larger gaps already present in the projected assembly.
    bottoms = []
    for j, (_, _, _, w, h, x, y) in enumerate(components):
        base = (y - h / 2) * ratio
        if j:
            base = max(base, bottoms[-1] + components[j-1][4] * ratio + gap)
        bottoms.append(base)
    extent_h = bottoms[-1] + components[-1][4] * ratio - bottoms[0]
    shrink = min(1, 206 / extent_h)
    mid = bottoms[0] + extent_h / 2
    last = None
    for bottom, (_, i, image, w, h, x, _) in zip(bottoms, components):
        cx = 139 + (x - (left + right) / 2) * ratio * shrink
        cy = 165 + (bottom + h * ratio / 2 - mid) * shrink
        w, h = w * ratio * shrink, h * ratio * shrink
        if last:
            s.line([last, (cx, cy - h / 2)], ls=(0, (6, 3)), color=SECONDARY)
        last = (cx, cy + h / 2)
        place_image(s, image, cx, cy, w, h)
        # Attach the balloon to a real, opaque silhouette pixel.
        row = image.shape[0] // 2
        if not image[row, :, 3].any():
            rows = np.flatnonzero(image[:, :, 3].any(axis=1))
            row = min(rows, key=lambda r: abs(row - r))
        col = np.flatnonzero(image[row, :, 3])[-1]
        tip = (cx + (col / image.shape[1] - 0.5) * w, cy + (row / image.shape[0] - 0.5) * h)
        s.line([tip, (246, cy)])
        s.arrow(tip, (246, cy))
        s.ax.add_patch(plt.Circle((251, cy), 5, fill=False, lw=THICK, edgecolor=INK))
        s.text(251, cy, i + 1, 1.25, weight="bold", ha="center", va="center")

    s.text(139, 275, "EXPLODED VIEW", 1.15, weight="bold", ha="center")
    image, w, h = render_mesh(combined)
    top = 64 + (len(components) + 2) * 9
    factor = min(111 / w, (255 - top) / h)
    place_image(s, image, 337, (top + 282) / 2, w * factor, h * factor)
    caption = "ASSEMBLED VIEW" if len(parts) <= ASSEMBLY_LIMIT else "ASSEMBLED VIEW OF LISTED ITEMS"
    s.text(337, (top + 282 - h * factor) / 2 - 7, caption, 1, weight="bold", ha="center")
    s.rect(274, 64, 126, top - 64, THICK)
    s.text(278, top - 6, "BILL OF MATERIALS", 1.1, weight="bold")
    for j in range(1, len(components) + 2):
        s.line([(274, top - 9 * j), (400, top - 9 * j)])
    for x in (288, 341, 385):
        s.line([(x, 64), (x, top - 9)])
    rows = [("ITEM", "PART", "MATERIAL", "QTY")]
    for i in indices:
        part = parts[i]
        rows.append((i + 1, part.get("label") or part["name"], part.get("material") or "—", 1))
    for j, row in enumerate(rows):
        for x, width, value in zip((274, 288, 341, 385), (14, 53, 44, 15), row):
            s.text(x + 2, top - 13.5 - j * 9, value, 0.95 if j else 0.8,
                   weight="normal" if j else "bold", va="center", width=width - 4)
    s.line([(10, 44), (410, 44)], THICK)
    s.text(16, 32, "ASSEMBLY   /   NOT TO SCALE", 1, weight="bold", color=SECONDARY)
    s.text(16, 18, title, 2.2, weight="bold", width=233)
    for x, label, value in [(256, "ITEMS", f"{start+1}–{indices.stop} of {len(parts)}"),
                            (299, "SHEET", f"{page} / {pages}"), (339, "A3", "Panda Build")]:
        s.line([(x, 10), (x, 44)])
        s.text(x + 5, 32, label, 0.95, color=SECONDARY)
        s.text(x + 5, 18, value, 1.55, weight="bold")
    return s


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", default="")
    ap.add_argument("--parts", default="")
    ap.add_argument("--colors", default="#4f7fe0", help="Comma-separated project shades in manifest order")
    ap.add_argument("--png", action="store_true")
    ap.add_argument("--revisions", default="{}", help="JSON: part name -> {number, rev}")
    args = ap.parse_args(argv)
    try:
        with open(os.path.join(OUT, "manifest.json"), encoding="utf-8") as f:
            manifest = json.load(f)
    except FileNotFoundError:
        sys.exit("No exports yet: run model.py first.")
    try:
        with open(os.path.join(OUT, "requirements.json"), encoding="utf-8") as f:
            reqs = json.load(f)
    except Exception:
        reqs = []
    try:
        with open(os.path.join(OUT, "tolerances.json"), encoding="utf-8") as f:
            tolerances = json.load(f)
    except Exception:
        tolerances = {}
    general = tolerances.get("general") or "ISO 2768-m"
    try:
        idents = json.loads(args.revisions)
    except ValueError:
        idents = {}
    tols_of = lambda name: [e for e in tolerances.get("features", []) if e.get("part") == name]
    wanted = [p for p in args.parts.split(",") if p]
    parts = [p for p in manifest if not p.get("reference") and (not wanted or p["name"] in wanted)]
    if not parts:
        sys.exit("No printed parts to draw.")
    title = args.title or os.path.basename(os.getcwd())
    folder = os.path.join(OUT, "drawings")
    os.makedirs(folder, exist_ok=True)
    colors = args.colors.split(",")
    palette = {p["name"]: colors[i % len(colors)] for i, p in enumerate(p for p in manifest if not p.get("reference"))}
    colors = [palette[p["name"]] for p in parts]
    shapes = [import_step(os.path.join(OUT, "step", f"{part['name']}.step")) for part in parts]
    covers = math.ceil(len(parts) / ASSEMBLY_LIMIT) if len(parts) > 1 else 0
    features = [feature_data(shape, min(len(tols_of(p["name"])), TOL_ROWS)) for p, shape in zip(parts, shapes)]
    pages = len(parts) + covers + sum(data[-1] for data in features)
    with PdfPages(os.path.join(folder, "drawings.pdf")) as book:
        for page in range(1, covers + 1):
            sheet = assembly_sheet(parts, shapes, colors, title, page, pages)
            book.savefig(sheet.fig, dpi=240)
            if args.png:
                sheet.fig.savefig(os.path.join(folder, f"assembly-{page}.png"), dpi=110)
            plt.close(sheet.fig)
        page = covers
        for part, shape, color, data in zip(parts, shapes, colors, features):
            page += 1
            sheet, views, scale = draw_part(part, shape, title, reqs, page, pages, color, data, tols_of(part["name"]), general, idents.get(part["name"]))
            overflow = sheet.overflow
            with PdfPages(os.path.join(folder, f"{part['name']}.pdf")) as single:
                for index in range(data[-1] + 1):
                    if index:
                        page += 1
                        sheet = continuation(part, title, page, pages, overflow)
                        overflow = overflow[3 * ROWS_PER_COLUMN:]
                    single.savefig(sheet.fig, dpi=240)
                    book.savefig(sheet.fig, dpi=240)
                    if args.png:
                        suffix = f"-details-{index}" if index else ""
                        sheet.fig.savefig(os.path.join(folder, f"{part['name']}{suffix}.png"), dpi=110)
                    plt.close(sheet.fig)
            try:
                write_dxf(os.path.join(folder, f"{part['name']}.dxf"), views, shape, title, part)
            except Exception as error:
                print(f"[drawing] {part['name']}: DXF skipped ({error})")
            print(f"[drawing] {part['name']}: A3 sheet {page - data[-1]}/{pages} at {scale_text(scale)}" + (" + PNG" if args.png else ""))


if __name__ == "__main__":
    main()
