"""Rectify a photo into a true-scale, top-down image from a rectangle of known
size lying in it (a credit card, a sheet of paper, a ruler segment).

    python -m rectify --image refs/photo.jpg --corners 812,402 1630,455 1598,977 790,930 --size 85.6 53.98

Corners are image pixels: top-left, top-right, bottom-right, bottom-left.
Writes <image stem>-true.png next to the image and prints one JSON line:
{"ok": true, "out": "...", "px_per_mm": 10, "origin": "...", "origin_px": [u, v], "warnings": [...]}

In the output, pixel (u, v) is at ((u - origin_px[0]) / px_per_mm,
(v - origin_px[1]) / px_per_mm) mm from the rectangle's top-left corner, x to
the right and y down. Only things in the plane of the rectangle are at true
scale: a feature h mm above it looks larger by about D / (D - h), with D the
camera height.
"""
import argparse
import json
import os
import sys

import cv2
import numpy as np


def rectify(path, corners, size, ppm=10.0):
    img = cv2.imread(path)
    if img is None:
        raise ValueError(f"cannot read {path}")
    out = os.path.splitext(path)[0] + "-true.png"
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
    w, h = span * ppm
    warped = cv2.warpPerspective(img, T @ H_mm, (int(w), int(h)), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))
    cv2.imwrite(out, warped)
    return {
        "ok": True,
        "out": out,
        "px_per_mm": round(ppm, 4),
        "method": "rectangle",
        "origin": "the rectangle's top-left corner (its top edge runs along x)",
        "origin_px": (-lo * ppm).round(1).tolist(),
        "warnings": ["Only things in the plane of the rectangle are true scale."],
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--corners", nargs=4, required=True)
    ap.add_argument("--size", nargs=2, type=float, required=True)
    ap.add_argument("--ppm", type=float, default=10.0)
    a = ap.parse_args(argv)
    try:
        corners = [tuple(float(v) for v in c.split(",")) for c in a.corners]
        print(json.dumps(rectify(a.image, corners, a.size, a.ppm)))
    except Exception as error:
        print(json.dumps({"ok": False, "error": str(error)}))


if __name__ == "__main__":
    sys.exit(main())
