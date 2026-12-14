"""Engineering drawings of the exported parts: python -m drawing [--title T] [--parts a,b] [--png]

For each printed part (references are skipped) it makes one A3 sheet in third-angle
projection: front, top and right views with hidden lines, an isometric view,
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
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
from build123d import GeomType, Vector, import_step  # noqa: E402

OUT = "out"
SHEET_W, SHEET_H = 420.0, 297.0          # A3 landscape, mm
MARGIN = 10.0
TITLE_W, TITLE_H = 180.0, 44.0
SCALES = [10, 5, 4, 2, 1, 1 / 2, 1 / 2.5, 1 / 4, 1 / 5, 1 / 10, 1 / 20, 1 / 50]
INK = "#111111"
THIN = 0.25
THICK = 0.5
FONT = 2.6 * 72 / 25.4                   # 2.6 mm text in points (fig is 1:1 mm)

# Views: direction from the part to the viewer, view "up", and how model axes map to (x, y).
VIEWS = {
    "front": ((0, -1, 0), (0, 0, 1), ("X", "Z")),
    "top": ((0, 0, 1), (0, 1, 0), ("X", "Y")),
    "right": ((1, 0, 0), (0, 0, 1), ("Y", "Z")),
    "iso": ((1, -1, 1), (0, 0, 1), None),
}


def scale_text(s):
    return f"{int(s)}:1" if s >= 1 else f"1:{(1 / s):g}"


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
    vis, hid = shape.drawing_view(c + Vector(*d) * 2000, up, c)
    return [polyline(e) for e in vis], [polyline(e) for e in hid]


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
        self.dxf = []  # (kind, data) in sheet mm, mirrored to model mm for the DXF later

    def line(self, pts, lw=THIN, ls="-", color=INK):
        xs, ys = zip(*pts)
        self.ax.plot(xs, ys, lw=lw, ls=ls, color=color, solid_capstyle="round", dash_capstyle="butt")

    def rect(self, x, y, w, h, lw=THIN):
        self.line([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)], lw=lw)

    def text(self, x, y, s, size=1.0, ha="left", va="baseline", rot=0, weight="normal", color=INK):
        self.ax.text(x, y, s, fontsize=FONT * size, ha=ha, va=va, rotation=rot, color=color, fontweight=weight, family="DejaVu Sans")

    def arrow(self, tip, tail):
        dx, dy = tail[0] - tip[0], tail[1] - tip[1]
        L = math.hypot(dx, dy) or 1
        ux, uy = dx / L, dy / L
        a, w = 2.6, 0.8
        pts = [tip, (tip[0] + ux * a - uy * w, tip[1] + uy * a + ux * w), (tip[0] + ux * a + uy * w, tip[1] + uy * a - ux * w)]
        self.ax.fill(*zip(*pts), color=INK, lw=0)

    def dim(self, p1, p2, offset, value, horizontal):
        """Linear dimension between sheet points p1, p2; offset is the signed distance of the dimension line."""
        if horizontal:
            y = (p1[1] if offset > 0 else p1[1]) + offset
            base1, base2 = (p1[0], y), (p2[0], y)
            self.line([(p1[0], p1[1] + math.copysign(1.5, offset)), (p1[0], y + math.copysign(1.5, offset))])
            self.line([(p2[0], p2[1] + math.copysign(1.5, offset)), (p2[0], y + math.copysign(1.5, offset))])
            self.line([base1, base2])
            self.arrow(base1, base2)
            self.arrow(base2, base1)
            self.text((p1[0] + p2[0]) / 2, y + 1.0, fmt(value), ha="center", va="bottom")
        else:
            x = p1[0] + offset
            base1, base2 = (x, p1[1]), (x, p2[1])
            self.line([(p1[0] + math.copysign(1.5, offset), p1[1]), (x + math.copysign(1.5, offset), p1[1])])
            self.line([(p2[0] + math.copysign(1.5, offset), p2[1]), (x + math.copysign(1.5, offset), p2[1])])
            self.line([base1, base2])
            self.arrow(base1, base2)
            self.arrow(base2, base1)
            self.text(x - 1.0, (p1[1] + p2[1]) / 2, fmt(value), ha="right" if offset < 0 else "left", va="center", rot=90)


def fmt(v):
    return f"{v:.2f}".rstrip("0").rstrip(".")


def draw_part(part, shape, title, reqs, page, pages):
    bb = shape.bounding_box()
    W, D, H = bb.size.X, bb.size.Y, bb.size.Z
    views = {name: project(shape, name) for name in VIEWS}
    iso_ext = extent(views["iso"][0])
    iso_w, iso_h = iso_ext[2] - iso_ext[0], iso_ext[3] - iso_ext[1]

    # Usable area above the title block.
    area_x0, area_y0 = MARGIN + 18, MARGIN + TITLE_H + 14
    area_w, area_h = SHEET_W - 2 * MARGIN - 36, SHEET_H - area_y0 - MARGIN - 14
    gap = 26
    scale = next((s for s in SCALES if (W + D) * s + gap <= area_w * 0.72 and (H + D) * s + gap <= area_h), SCALES[-1])
    sw, sd, sh = W * scale, D * scale, H * scale

    # Third-angle layout: top above front, right to the right of front.
    left_w = area_w * 0.72
    fx0 = area_x0 + max(8, (left_w - (sw + gap + sd)) / 2)
    fy0 = area_y0 + max(8, (area_h - (sh + gap + sd)) / 2)
    origins = {
        "front": (fx0 + sw / 2, fy0 + sh / 2),
        "top": (fx0 + sw / 2, fy0 + sh + gap + sd / 2),
        "right": (fx0 + sw + gap + sd / 2, fy0 + sh / 2),
    }
    s = Sheet()
    s.rect(MARGIN, MARGIN, SHEET_W - 2 * MARGIN, SHEET_H - 2 * MARGIN, lw=THICK)

    for name, (ox, oy) in origins.items():
        vis, hid = views[name]
        for ln in hid:
            s.line([(ox + x * scale, oy + y * scale) for x, y in ln], lw=THIN, ls=(0, (3, 1.5)), color="#555555")
        for ln in vis:
            s.line([(ox + x * scale, oy + y * scale) for x, y in ln], lw=THICK)
        label_y = oy - {"front": sh, "top": sd, "right": sh}[name] / 2 - (20 if name in ("front", "right") else 9)
        s.text(ox, label_y, name.upper(), size=0.85, ha="center", color="#555555")

    # Isometric view in the upper right, scaled to fit its box.
    iso_box_w = SHEET_W - MARGIN - 8 - (origins["right"][0] + sd / 2 + gap)
    iso_box_h = SHEET_H - MARGIN - 8 - (MARGIN + TITLE_H + 82)
    iso_box_w = max(iso_box_w, 80)
    iso_s = min(scale, 0.9 * iso_box_w / max(iso_w, 1e-6), 0.9 * iso_box_h / max(iso_h, 1e-6))
    ix = SHEET_W - MARGIN - 8 - iso_box_w / 2
    iy = SHEET_H - MARGIN - 8 - iso_box_h / 2
    icx, icy = (iso_ext[0] + iso_ext[2]) / 2, (iso_ext[1] + iso_ext[3]) / 2
    for ln in views["iso"][0]:
        s.line([(ix + (x - icx) * iso_s, iy + (y - icy) * iso_s) for x, y in ln], lw=THIN * 1.4)
    s.text(ix, iy - iso_h * iso_s / 2 - 7, "ISOMETRIC (NOT TO SCALE)" if abs(iso_s - scale) > 1e-6 else "ISOMETRIC", size=0.85, ha="center", color="#555555")

    # Overall dimensions.
    fx, fy = origins["front"]
    s.dim((fx - sw / 2, fy - sh / 2), (fx + sw / 2, fy - sh / 2), -9, W, True)
    s.dim((fx - sw / 2, fy - sh / 2), (fx - sw / 2, fy + sh / 2), -9, H, False)
    rx, ry = origins["right"]
    s.dim((rx - sd / 2, ry - sh / 2), (rx + sd / 2, ry - sh / 2), -9, D, True)

    # Holes: centre marks, callouts and a table, datum = bounding-box minimum corner.
    holes = round_features(shape)
    table = []
    letters = {"Z": "top", "Y": "front", "X": "right"}
    groups = {}
    for h in holes:
        groups.setdefault((h["axis"], h["d"]), []).append(h)
    tag = 0
    for (axis, d), hs in sorted(groups.items(), key=lambda kv: (-kv[0][1], kv[0][0])):
        view = letters[axis]
        ox, oy = origins[view]
        mx, my = VIEWS[view][2]
        c = bb.center()
        letter = chr(ord("A") + tag) if tag < 26 else f"H{tag}"
        tag += 1
        for k, h in enumerate(hs):
            at = dict(zip("XYZ", h["at"]))
            px = ox + (at[mx] - getattr(c, mx)) * scale
            py = oy + (at[my] - getattr(c, my)) * scale
            r = d / 2 * scale
            m = r + 1.5
            s.line([(px - m, py), (px + m, py)], lw=0.18, ls=(0, (6, 1.5, 1, 1.5)), color="#444444")
            s.line([(px, py - m), (px, py + m)], lw=0.18, ls=(0, (6, 1.5, 1, 1.5)), color="#444444")
            name = f"{letter}{k + 1}"
            s.text(px + r * 0.75 + 0.8, py + r * 0.75 + 0.6, name, size=0.75)
            table.append((name, d, view, at[mx] - getattr(bb.min, mx), at[my] - getattr(bb.min, my), mx, my))
        # Callout on the first hole of the group.
        h0 = hs[0]
        at = dict(zip("XYZ", h0["at"]))
        px = ox + (at[mx] - getattr(c, mx)) * scale
        py = oy + (at[my] - getattr(c, my)) * scale
        r = d / 2 * scale
        # Leader points away from the view centre so it leaves the part.
        sx = 1 if px >= ox else -1
        sy = 1 if py >= oy else -1
        tip = (px + sx * r * 0.707, py + sy * r * 0.707)
        knee = (tip[0] + sx * 9, tip[1] + sy * 9)
        s.line([tip, knee, (knee[0] + sx * 3, knee[1])])
        s.arrow(tip, knee)
        s.text(knee[0] + sx * 4, knee[1], f"{len(hs)}× Ø{fmt(d)}" if len(hs) > 1 else f"Ø{fmt(d)}", size=0.9, va="center", ha="left" if sx > 0 else "right")

    # Notes and hole table, left of the title block.
    nx, ny = MARGIN + 4, MARGIN + TITLE_H - 4
    notes = [
        "NOTES",
        "1. Dimensions in mm. Third-angle projection.",
        "2. General tolerances ISO 2768-m unless noted.",
        "3. Hole positions from datum: part lower-left corner (min X, Y, Z).",
    ]
    if part.get("process") and "FDM" in str(part.get("process")).upper():
        notes.append("4. FDM: holes print ~0.2 mm small; drill or ream fits.")
    for i, n in enumerate(notes):
        s.text(nx, ny - i * 4.4, n, size=0.85 if i else 0.95, weight="bold" if i == 0 else "normal")

    if table:
        tx = SHEET_W - MARGIN - TITLE_W
        ty = MARGIN + TITLE_H + 10 + (min(len(table), 14) + 1) * 4.2
        cols = [0, 16, 34, 56, 90]
        head = ["HOLE", "Ø", "VIEW", "", "", ""]
        s.text(tx + cols[0], ty + 1, "HOLE TABLE", size=0.85, weight="bold")
        y = ty - 4.2
        for i, h in enumerate(head[:3]):
            s.text(tx + cols[i], y, h, size=0.75, color="#555555")
        s.text(tx + cols[3], y, "FROM DATUM", size=0.75, color="#555555")
        for row in table[:14]:
            y -= 4.2
            name, d, view, a, b, ma, mb = row
            s.text(tx + cols[0], y, name, size=0.75)
            s.text(tx + cols[1], y, fmt(d), size=0.75)
            s.text(tx + cols[2], y, view, size=0.75)
            s.text(tx + cols[3], y, f"{ma} {fmt(a)}", size=0.75)
            s.text(tx + cols[4], y, f"{mb} {fmt(b)}", size=0.75)
        if len(table) > 14:
            s.text(tx, y - 4.2, f"+{len(table) - 14} more in model.py", size=0.75, color="#555555")

    if reqs:
        rx0 = MARGIN + 4
        ry0 = MARGIN + TITLE_H + 6 + min(len(reqs), 8) * 4.2
        s.text(rx0, ry0 + 1, "REQUIREMENTS", size=0.85, weight="bold")
        y = ry0
        for r in reqs[:8]:
            y -= 4.2
            tgt = f"{r['target'][0]}–{r['target'][1]}" if r["op"] == "between" else r["target"]
            rule = "" if r["op"] == "is" else f" {r['op']} {tgt} {r.get('unit', '')}"
            s.text(rx0, y, f"{'PASS' if r['passed'] else 'FAIL'}  {r['name']}: {r['value']}{rule}"[:70], size=0.75, color="#1a7f37" if r["passed"] else "#c62828")

    # Title block.
    x0, y0 = SHEET_W - MARGIN - TITLE_W, MARGIN
    s.rect(x0, y0, TITLE_W, TITLE_H, lw=THICK)
    rows = [y0 + TITLE_H - 14, y0 + TITLE_H - 24, y0 + TITLE_H - 34]
    for y in rows:
        s.line([(x0, y), (x0 + TITLE_W, y)])
    s.line([(x0 + 90, y0), (x0 + 90, rows[0])])
    s.line([(x0 + 135, y0), (x0 + 135, rows[0])])
    s.text(x0 + 3, y0 + TITLE_H - 6.5, title[:48], size=1.35, weight="bold", va="center")
    s.text(x0 + 3, y0 + TITLE_H - 11.5, (part.get("label") or part["name"])[:60], size=0.95, va="center")

    def cell(x, y, label, value):
        s.text(x + 2, y + 6.6, label, size=0.62, color="#666666")
        s.text(x + 2, y + 2.2, value, size=0.9)

    cell(x0, rows[1], "MATERIAL", str(part.get("material") or "—")[:30])
    cell(x0 + 90, rows[1], "PROCESS", str(part.get("process") or "—")[:16])
    cell(x0 + 135, rows[1], "MASS", f"{part['mass_g']} g" if part.get("mass_g") else "—")
    cell(x0, rows[2], "SIZE (W × D × H)", f"{fmt(W)} × {fmt(D)} × {fmt(H)} mm")
    cell(x0 + 90, rows[2], "SCALE", scale_text(scale))
    cell(x0 + 135, rows[2], "SHEET", f"{page} / {pages}")
    cell(x0, y0, "DRAWN", f"Panda Build  {datetime.date.today().isoformat()}")
    cell(x0 + 90, y0, "UNITS / TOL.", "mm / ISO 2768-m")
    cell(x0 + 135, y0, "PROJECTION", "3rd angle")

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


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", default="")
    ap.add_argument("--parts", default="")
    ap.add_argument("--png", action="store_true")
    args = ap.parse_args(argv)
    try:
        manifest = json.load(open(os.path.join(OUT, "manifest.json")))
    except FileNotFoundError:
        sys.exit("No exports yet: run model.py first.")
    try:
        reqs = json.load(open(os.path.join(OUT, "requirements.json")))
    except Exception:
        reqs = []
    wanted = [p for p in args.parts.split(",") if p]
    parts = [p for p in manifest if not p.get("reference") and (not wanted or p["name"] in wanted)]
    if not parts:
        sys.exit("No printed parts to draw.")
    title = args.title or os.path.basename(os.getcwd())
    folder = os.path.join(OUT, "drawings")
    os.makedirs(folder, exist_ok=True)
    with PdfPages(os.path.join(folder, "drawings.pdf")) as book:
        for i, part in enumerate(parts, 1):
            shape = import_step(os.path.join(OUT, "step", f"{part['name']}.step"))
            sheet, views, scale = draw_part(part, shape, title, reqs, i, len(parts))
            sheet.fig.savefig(os.path.join(folder, f"{part['name']}.pdf"))
            book.savefig(sheet.fig)
            if args.png:
                sheet.fig.savefig(os.path.join(folder, f"{part['name']}.png"), dpi=110)
            plt.close(sheet.fig)
            try:
                write_dxf(os.path.join(folder, f"{part['name']}.dxf"), views, shape, title, part)
            except Exception as error:
                print(f"[drawing] {part['name']}: DXF skipped ({error})")
            print(f"[drawing] {part['name']}: A3 sheet {i}/{len(parts)} at {scale_text(scale)}" + (" + PNG" if args.png else ""))


if __name__ == "__main__":
    main()
