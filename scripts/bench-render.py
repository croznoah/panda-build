"""A plain renderer for headless agent runs (scripts/bench-edits.mjs).

    python scripts/bench-render.py <project dir> <out.jpg> '<options json>'

Draws the exported STLs (assembled) in up to four views with matplotlib, close
enough for the agent to check shape and proportion. The app draws with three.js;
this stands in for it when there is no window. Prints a JSON summary."""
import json
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import trimesh  # noqa: E402
from mpl_toolkits.mplot3d.art3d import Poly3DCollection  # noqa: E402

VIEWS = {"iso": (28, -55), "iso_back": (28, 125), "front": (0, -90), "back": (0, 90), "right": (0, 0), "left": (0, 180), "top": (90, -90), "bottom": (-90, -90)}
COLORS = ["#7aa2d6", "#e0a458", "#8cc084", "#d68a9a", "#b39ddb", "#80cbc4"]


def main(project, out, options):
    with open(os.path.join(project, "out", "manifest.json")) as f:
        manifest = json.load(f)
    wanted = set(options.get("parts") or [])
    meshes = []
    for i, info in enumerate(manifest):
        if wanted and info["name"] not in wanted:
            continue
        path = os.path.join(project, "out", f"{info['name']}.stl")
        if os.path.exists(path):
            meshes.append((info, trimesh.load(path, force="mesh"), COLORS[i % len(COLORS)]))
    if not meshes:
        print(json.dumps({"error": "no exported parts to draw"}))
        return
    pts = np.vstack([m.vertices for _, m, _ in meshes])
    lo, hi = pts.min(0), pts.max(0)
    focus = options.get("focus")
    if focus:
        c, half = np.array(focus["at"], float), float(focus.get("size", 20)) / 2
        lo, hi = c - half, c + half
    centre, span = (lo + hi) / 2, max(hi - lo) / 2 or 1
    views = [v for v in options.get("views") or ["iso", "front", "right", "top"] if v in VIEWS][:4] or ["iso"]
    cols = 2 if len(views) > 1 else 1
    rows = (len(views) + 1) // 2 if len(views) > 1 else 1
    fig = plt.figure(figsize=(6 * cols, 5 * rows), dpi=110)
    light = np.array([0.4, -0.5, 0.75])
    light /= np.linalg.norm(light)
    for k, view in enumerate(views):
        ax = fig.add_subplot(rows, cols, k + 1, projection="3d")
        for info, mesh, color in meshes:
            tris = mesh.vertices[mesh.faces]
            shade = 0.45 + 0.55 * np.clip(mesh.face_normals @ light, 0, 1)
            rgb = np.array(matplotlib.colors.to_rgb(color))
            alpha = 0.25 if info.get("reference") else 1.0
            poly = Poly3DCollection(tris, facecolors=np.c_[np.outer(shade, rgb), np.full(len(tris), alpha)], edgecolor="none")
            ax.add_collection3d(poly)
        ax.set_xlim(centre[0] - span, centre[0] + span)
        ax.set_ylim(centre[1] - span, centre[1] + span)
        ax.set_zlim(centre[2] - span, centre[2] + span)
        ax.set_box_aspect((1, 1, 1))
        ax.view_init(*VIEWS[view])
        ax.set_title(view, fontsize=10)
        ax.set_xlabel("X")
        ax.set_ylabel("Y")
        ax.set_zlabel("Z")
    fig.tight_layout()
    fig.savefig(out, format="jpg")
    names = ", ".join(info["name"] for info, _, _ in meshes)
    print(json.dumps({"text": f"Rendered {', '.join(views)} of {names}" + (f", zoomed on {focus['at']}" if focus else ""), "caption": ", ".join(views)}))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], json.loads(sys.argv[3] if len(sys.argv) > 3 else "{}"))
