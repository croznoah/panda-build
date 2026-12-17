"""Regenerate the tour's offline example with runtime/py/bin/python scripts/tutorial-model.py."""
from contextlib import chdir
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from build123d import Box, Cylinder, Pos, Axis, fillet, export_step

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "runtime/lib"))
import simulation as sim


def arm(thickness):
    plate = Box(114, 36, thickness)
    plate = fillet(plate.edges().filter_by(Axis.Z), 6)
    for x, radius in [(-21, 7), (-2, 7), (17, 7), (39, 11)]:
        plate -= Pos(x, 0, 0) * Cylinder(radius, 16)
    for x in (-49, -36):
        for y in (-10, 10):
            plate -= Pos(x, y, 0) * Cylinder(2.25, 16)
    return plate


def solve(thickness):
    Path("out/step").mkdir(parents=True, exist_ok=True)
    export_step(arm(thickness), "out/step/arm.step")
    info = sim.inspect_part("arm")
    ends = sorted(info["faces"], key=lambda f: f["center"][0])
    study = dict(part="arm", revision=info["revision"], type="Static", material="AL6061",
                 mesh="Balanced", order=2, conditions=[
                     dict(kind="fixed", face=ends[0]["id"]),
                     dict(kind="force", face=ends[-1]["id"], axis="-Z", value=100)])
    sim.run(study)
    result = sim.read("result.json")
    print(result["metrics"], result["geometry"].keys())
    geometry = result["geometry"]
    sample = dict(points=[round(x, 4) for x in geometry["points"]], triangles=geometry["triangles"])
    for field in result["fields"]:
        if field["name"] in ("Stress", "Displacement"):
            sample[field["name"]] = [float(f"{x:.5g}") for x in field["values"]]
    sample["mass"] = round(result["metrics"]["Mass g"], 1)
    return sample


with TemporaryDirectory() as work, chdir(work):
    samples = {t: solve(t) for t in (8, 12)}
    (root / "src/renderer/assets/roller-arm.json").write_text(json.dumps(samples, separators=(",", ":")) + "\n")
