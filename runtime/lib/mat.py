"""Measuring mat: a printable sheet with ArUco markers at known positions, and
rectification of photos into true-scale, top-down images.

    python -m mat make --paper a4 --out mat.pdf
    python -m mat rectify --image refs/photo.jpg                 # find the mat
    python -m mat rectify --image refs/photo.jpg --corners 812,402 1630,455 1598,977 790,930 --size 85.6 53.98
    python -m mat detect --image refs/photo.jpg                  # just report

rectify writes <image stem>-true.png next to the image and prints one JSON line:
{"ok": true, "out": "...", "px_per_mm": 10, "origin": "...", "markers": 4, "warnings": [...]}

In the output, pixel (u, v) is at (u / px_per_mm, v / px_per_mm) mm from the
origin, x to the right and y down. Only things lying on the mat (or on the
rectangle given by --corners) are at true scale: a feature h mm above it looks
larger by about D / (D - h), with D the camera height.
"""
import argparse
import json
import os
import sys

import cv2
import numpy as np

DICT = cv2.aruco.DICT_4X4_50
MARKER = 24.0  # marker side, mm
MARGIN = 12.0  # paper edge to marker, mm
PAPERS = {
    # name: (width mm, height mm, first marker id). The ids tell the papers apart.
    "a4": (210.0, 297.0, 0),
    "letter": (215.9, 279.4, 4),
}


def layout(paper):
    """Marker id -> its 4 corners (TL, TR, BR, BL) in mm, in the frame whose
    origin is the inner corner of the top-left marker (x right, y down)."""
    w, h, first = PAPERS[paper]
    ox, oy = MARGIN + MARKER, MARGIN + MARKER  # frame origin on the sheet
    spots = [
        (MARGIN, MARGIN),  # top left
        (w - MARGIN - MARKER, MARGIN),  # top right
        (w - MARGIN - MARKER, h - MARGIN - MARKER),  # bottom right
        (MARGIN, h - MARGIN - MARKER),  # bottom left
    ]
    out = {}
    for i, (x, y) in enumerate(spots):
        x -= ox
        y -= oy
        out[first + i] = np.array([[x, y], [x + MARKER, y], [x + MARKER, y + MARKER], [x, y + MARKER]], dtype=np.float32)
    frame = (w - 2 * (MARGIN + MARKER), h - 2 * (MARGIN + MARKER))  # area between the markers
    return out, frame


def make(paper, out):
    import fitz

    w, h, first = PAPERS[paper]
    pt = 72 / 25.4
    doc = fitz.open()
    page = doc.new_page(width=w * pt, height=h * pt)
    marks, (fw, fh) = layout(paper)
    ox = oy = MARGIN + MARKER
    gray, light = (0.55, 0.55, 0.55), (0.86, 0.86, 0.86)
    # Light 10 mm grid inside the frame.
    for x in np.arange(0, fw + 0.01, 10):
        page.draw_line(((ox + x) * pt, oy * pt), ((ox + x) * pt, (oy + fh) * pt), color=light, width=0.4)
    for y in np.arange(0, fh + 0.01, 10):
        page.draw_line((ox * pt, (oy + y) * pt), ((ox + fw) * pt, (oy + y) * pt), color=light, width=0.4)
    page.draw_rect(fitz.Rect(ox * pt, oy * pt, (ox + fw) * pt, (oy + fh) * pt), color=gray, width=0.8)
    dictionary = cv2.aruco.getPredefinedDictionary(DICT)
    for mid, corners in marks.items():
        img = cv2.aruco.generateImageMarker(dictionary, mid, 600, borderBits=1)
        ok, png = cv2.imencode(".png", img)
        x, y = corners[0] + (ox, oy)
        page.insert_image(fitz.Rect(x * pt, y * pt, (x + MARKER) * pt, (y + MARKER) * pt), stream=png.tobytes())
    # Print-scale check: a 100 mm bar with end ticks, in the top margin.
    bx, by = ox + 20, MARGIN + 7
    page.draw_line((bx * pt, by * pt), ((bx + 100) * pt, by * pt), color=(0, 0, 0), width=1.2)
    for x in (bx, bx + 100):
        page.draw_line((x * pt, (by - 3) * pt), (x * pt, (by + 3) * pt), color=(0, 0, 0), width=1.2)
    page.insert_text(((bx + 104) * pt, (by + 1.2) * pt), "must measure 100 mm (print at 100% / actual size)", fontsize=7, color=(0, 0, 0))
    page.insert_text((ox * pt, (h - MARGIN - MARKER - 3 + MARKER + 6.5) * pt),
                     f"Panda measuring mat ({paper.upper()}). Place the part flat inside the frame and photograph it from straight above,",
                     fontsize=7.5, color=(0.2, 0.2, 0.2))
    page.insert_text((ox * pt, (h - MARGIN - MARKER - 3 + MARKER + 10.5) * pt),
                     "from 40 cm or more, with all four corner squares in view. Light from the side shows edges best.",
                     fontsize=7.5, color=(0.2, 0.2, 0.2))
    page.insert_text(((ox + 2) * pt, (oy + 4) * pt), "10 mm grid", fontsize=6, color=gray)
    doc.save(out)


def detect(img):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    params = cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    det = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(DICT), params)
    corners, ids, _ = det.detectMarkers(gray)
    if ids is None:
        return None, {}
    found = {int(i): c.reshape(4, 2) for i, c in zip(ids.flatten(), corners)}
    for paper, (_, _, first) in PAPERS.items():
        mine = {k: v for k, v in found.items() if first <= k < first + 4}
        if mine:
            return paper, mine
    return None, {}


def _warp(img, H, size_px, out_path):
    w, h = size_px
    warped = cv2.warpPerspective(img, H, (int(w), int(h)), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))
    cv2.imwrite(out_path, warped)


def rectify(path, ppm=10.0, corners=None, size=None, scale=1.0):
    img = cv2.imread(path)
    if img is None:
        raise ValueError(f"cannot read {path}")
    stem = os.path.splitext(path)[0]
    out = stem + "-true.png"
    warnings = []
    if corners:
        # A known rectangle (credit card, ruler, paper): TL, TR, BR, BL in image pixels.
        src = np.array(corners, dtype=np.float32).reshape(4, 2)
        rw, rh = size
        dst_mm = np.array([[0, 0], [rw, 0], [rw, rh], [0, rh]], dtype=np.float32)
        H_mm = cv2.getPerspectiveTransform(src, dst_mm)
        # Cover the whole photo, but keep the output a sensible size.
        h0, w0 = img.shape[:2]
        edge = cv2.perspectiveTransform(np.array([[[0, 0], [w0, 0], [w0, h0], [0, h0]]], dtype=np.float32), H_mm)[0]
        lo = np.maximum(edge.min(axis=0), [-3 * rw, -3 * rh])
        hi = np.minimum(edge.max(axis=0), [4 * rw, 4 * rh])
        span = hi - lo
        ppm = min(ppm, 4000 / max(span))
        T = np.array([[ppm, 0, -lo[0] * ppm], [0, ppm, -lo[1] * ppm], [0, 0, 1]])
        _warp(img, T @ H_mm, span * ppm, out)
        origin_px = (-lo * ppm).round(1).tolist()
        info = {
            "method": "rectangle",
            "origin": "the rectangle's top-left corner (its top edge runs along x)",
            "origin_px": origin_px,
        }
        warnings.append("Only things in the plane of the rectangle are true scale.")
    else:
        paper, found = detect(img)
        if not found:
            return {"ok": False, "error": "No measuring mat markers found. Use --corners and --size with a known rectangle instead."}
        marks, (fw, fh) = layout(paper)
        src = np.concatenate([found[k] for k in sorted(found)])
        dst = np.concatenate([marks[k] for k in sorted(found)]) * scale
        if len(found) == 4:
            # Marker centres: blur and exposure shift a marker's corners in or
            # out together, which leaves its centre in place.
            ks = sorted(found)
            H_mm = cv2.getPerspectiveTransform(
                np.array([found[k].mean(axis=0) for k in ks], dtype=np.float32),
                np.array([marks[k].mean(axis=0) * scale for k in ks], dtype=np.float32),
            )
        elif len(found) == 1:
            H_mm = cv2.getPerspectiveTransform(found[min(found)].astype(np.float32), marks[min(found)] * scale)
            warnings.append("Only one corner marker was visible: scale is approximate away from it. Retake with all four corners in view.")
        else:
            H_mm, _ = cv2.findHomography(src, dst, cv2.RANSAC, 0.6)
            warnings.append(f"{len(found)} of 4 corner markers visible; accuracy drops far from them. Retake with all four in view if you can.")
        # How well the marker corners fit a flat sheet (median, mm).
        proj = cv2.perspectiveTransform(src.reshape(-1, 1, 2), H_mm).reshape(-1, 2)
        err = float(np.median(np.sqrt(((proj - dst) ** 2).sum(axis=1))))
        if err > 0.6:
            warnings.append(f"Markers fit a flat sheet only to about {err:.1f} mm: the mat may be curled, or the photo blurred or distorted.")
        T = np.array([[ppm, 0, 0], [0, ppm, 0], [0, 0, 1]])
        _warp(img, T @ H_mm, (fw * scale * ppm, fh * scale * ppm), out)
        info = {
            "method": f"measuring mat ({paper})",
            "markers": len(found),
            "fit_error_mm": round(err, 3),
            "origin": "the top-left corner of the grid frame; the output covers the frame exactly",
            "origin_px": [0, 0],
            "frame_mm": [round(fw * scale, 2), round(fh * scale, 2)],
        }
        warnings.append("Only the outline touching the mat is true scale; raised features look larger. Measure heights from a side photo.")
    return {"ok": True, "out": out, "px_per_mm": round(ppm, 4), **info, "warnings": warnings}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["make", "rectify", "detect"])
    ap.add_argument("--paper", default="a4", choices=list(PAPERS))
    ap.add_argument("--out")
    ap.add_argument("--image")
    ap.add_argument("--ppm", type=float, default=10.0)
    ap.add_argument("--corners", nargs=4)
    ap.add_argument("--size", nargs=2, type=float)
    ap.add_argument("--scale", type=float, default=1.0, help="printed bar length / 100 if the mat printed at the wrong size")
    a = ap.parse_args(argv)
    if a.cmd == "make":
        make(a.paper, a.out or f"measuring-mat-{a.paper}.pdf")
        return
    if a.cmd == "detect":
        img = cv2.imread(a.image)
        paper, found = detect(img) if img is not None else (None, {})
        print(json.dumps({"paper": paper, "markers": len(found)}))
        return
    corners = [tuple(float(v) for v in c.split(",")) for c in a.corners] if a.corners else None
    if corners and not a.size:
        print(json.dumps({"ok": False, "error": "--corners needs --size W H in mm"}))
        return
    try:
        print(json.dumps(rectify(a.image, a.ppm, corners, a.size, a.scale)))
    except Exception as error:
        print(json.dumps({"ok": False, "error": str(error)}))


if __name__ == "__main__":
    sys.exit(main())
