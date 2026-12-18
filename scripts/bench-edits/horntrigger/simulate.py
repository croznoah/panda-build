"""PLA 100% infill FEA verification for the single-screw 38 mm pinch-collar HornTrigger."""

import simulation as sim
from params import ARM_X_LEFT

PART = "horn_trigger"
info = sim.inspect_part(PART)
rev = info["revision"]

# Select the 38 mm inner handlebar bore face(s)
inner_bores = [
    f["id"]
    for f in info["faces"]
    if f["type"] == "Cylinder"
    and abs(f["center"][0]) < 2.0
    and f["area"] > 400
    and (f["center"][1] ** 2 + f["center"][2] ** 2) ** 0.5 < 20.5
]
thumb_rear = max(
    [
        f
        for f in info["faces"]
        if f["center"][2] < -40.0 and f["normal"][1] > 0.7
    ],
    key=lambda f: f["area"],
)["id"]
finger_front = max(
    [
        f
        for f in info["faces"]
        if f["center"][0] < ARM_X_LEFT
        and abs(f["center"][2]) < 10.0
        and f["normal"][1] < -0.7
    ],
    key=lambda f: f["area"],
)["id"]

print("Selected faces:", dict(inner_bores=inner_bores, thumb_rear=thumb_rear, finger_front=finger_front))

print_cfg = dict(
    build="auto",
    infill=100,
    pattern="rectilinear",
    walls=4,
    skins=5,
    layer=0.2,
    nozzle=0.4,
    source="user",
)

# Case 1: Heavy 30 N panic push (button stop @ 3.0 mm)
study_panic = dict(
    title="Single-Screw 38 mm PLA 100% — 30 N panic push (button stop @ 3 mm)",
    part=PART,
    revision=rev,
    type="Static",
    mesh="Balanced",
    order=2,
    material="PLA",
    print=print_cfg,
    conditions=[
        *[dict(kind="fixed", face=fid) for fid in inner_bores],
        dict(kind="stop", face=finger_front, axis="-Y", value=200.0, gap=3.0),
        dict(kind="force", face=thumb_rear, axis="-Y", value=30.0),
    ],
)
res_panic = sim.run(study_panic)
print("\n=== 30 N panic push ===")
print("Metrics:", res_panic["metrics"])
print("Peak at:", res_panic["checks"]["peakAt"])
print("Layer limited:", res_panic["checks"]["print"]["layerLimited"])

# Case 2: Working 15 N horn press (verified Coarse/Balanced/Fine) — published last!
study_work = dict(
    title="Single-Screw 38 mm PLA 100% — 15 N working horn press (button stop @ 3 mm)",
    part=PART,
    revision=rev,
    type="Static",
    mesh="Balanced",
    order=2,
    verify=True,
    material="PLA",
    print=print_cfg,
    conditions=[
        *[dict(kind="fixed", face=fid) for fid in inner_bores],
        dict(kind="stop", face=finger_front, axis="-Y", value=200.0, gap=3.0),
        dict(kind="force", face=thumb_rear, axis="-Y", value=15.0),
    ],
)
res_work = sim.run(study_work)
print("\n=== 15 N working press (VERIFIED) ===")
print("Metrics:", res_work["metrics"])
print("Checks:", {k: res_work["checks"].get(k) for k in ["displacementChange", "stressChange", "ratioAway", "peakAt", "minQuality", "poor"]})
print("Print checks:", res_work["checks"]["print"])
print("Extremes:", sim.extremes())
