"""Quick reference for sim.run studies and the fast setup check run before every solve.

sim.help() lists study types; sim.help("Drop") prints one type's inputs, conditions and outputs.
check(study) returns (errors, warnings) in well under a second, before any meshing.
"""

import difflib
import re
from pathlib import Path

COMMON = {
    "part": "STEP part name from out/manifest.json",
    "revision": "sim.fingerprint(part) or inspect_part(part)['revision']",
    "type": "study type (sim.help() lists them)",
    "title": "short case name shown in the run list (put the load in it)",
    "description": "optional longer note",
    "material": "sim.materials() key or dict(name, E, nu, density, strength)",
    "conditions": "list of supports and loads (dicts with kind=...)",
    "mesh": "Coarse | Balanced (default) | Fine",
    "order": "2 (default, quadratic) or 1",
    "refine": "[face ids] for a finer mesh near them",
    "print": "FDM settings dict(build, infill, pattern, walls, skins, layer, nozzle, source) or False for solid",
    "scale": "N solves a 1:N scale model at full size",
    "quality": "True adds a mesh quality field",
    "parts": "[part, other, ...] bonded assembly members (with bonded=True)",
    "bonded": "True when shared faces of an assembly are glued",
    "cache": "False forces a fresh solve instead of reusing an identical earlier one",
    "temperature": "service temperature °C (plastics soften)",
    "creep": "dict(hours=..., temperature=°C) for a sustained load",
    "across": "True halves FDM strength (load across layers, no print settings)",
}

TYPES = {
    "Static": dict(
        what="Linear stress and deflection under steady loads.",
        options=dict(verify="True compares Coarse/Balanced/Fine (3x the time: use on the final case)", tolerance="% change target for verify (5)",
                     adaptive="True with verify refines at the peak", contact="frictional contact dict(face, other, penalty, friction)",
                     contacts="list of contact dicts", orthotropic="dict(E=[..], G=[..], nu=[..])", bodyMaterials="{body id: material}",
                     snap="snap-fit dict(lead_angle, return_angle, friction, repeated)", iterative="True forces AMG-CG",
                     thermal="heat conditions for thermal strain", reference="stress-free °C", expansion="/K"),
        conditions="fixed, support(axes), pin(axis), force, pressure, torque, gravity, mass, displacement, spring, stop, connector",
        returns="Displacement mm, Peak stress MPa, Min strength ratio, Ratio away from supports, Mass g (+ Peak strain %, Snap strain ratio with displacement/snap)"),
    "Modal": dict(
        what="Natural frequencies and mode shapes.",
        options=dict(modes="number of modes (4, up to 32)", orthotropic="as Static", bodyMaterials="as Static"),
        conditions="fixed, support, pin, mass (no loads)",
        returns="Mode 1..n Hz"),
    "Drop": dict(
        what="Free fall onto a rigid floor (conditions=[]): impact force, stress and rebound.",
        needs=["height"],
        options=dict(height="drop height mm", axis="travel direction or vector, e.g. '-Z', [1,1,-1] for a corner", floor="floor normal for glancing hits",
                     friction="floor friction (0.3)", yieldMPa="lets the part yield (no print settings then)", hardening="MPa",
                     steps="step limit (1500)", dt="time step s (automatic)", filterSteps="smoothing window (4)"),
        conditions="none for a free drop",
        returns="Peak stress MPa, Stress away from impact MPa, Min strength ratio, Peak impact force N, Peak deceleration g, Contact time ms, Rebound m/s, Restitution, Mass g"),
    "Nonlinear": dict(
        what="Large deflection, finite strain (TPU straps, living hinges, soft parts).",
        options=dict(increments="load steps (8 is plenty: the solver adapts)", hyperelastic="dict(...) fitted model"),
        conditions="as Static; prefer displacement (enforced move) over force",
        returns="Displacement mm, Peak strain %, Strain ratio, Reaction force N, checks.loadCurve"),
    "Plastic": dict(
        what="Metal yielding under increasing load.",
        needs=["yieldMPa", "hardening"],
        options=dict(yieldMPa="initial yield MPa", hardening="linear hardening modulus MPa", increments="8 or more"),
        conditions="as Static",
        returns="Plastic strain %, Displacement mm, Peak stress MPa"),
    "Buckling": dict(
        what="Linear buckling multiplier of the Static load pattern.",
        conditions="as Static (needs compression)",
        returns="Buckling factor"),
    "Fatigue": dict(
        what="Stress-life damage from a user-supplied S-N segment.",
        needs=["stress1", "cycles1", "stress2", "cycles2"],
        options=dict(stress1="MPa at cycles1", cycles1="cycles", stress2="MPa at cycles2", cycles2="cycles", blocks="[dict(scale, cycles, mean)]",
                     historyMPa="signed stress history", ultimate="MPa for Goodman"),
        conditions="as Static",
        returns="Life cycles, Damage"),
    "Thermal": dict(
        what="Heat conduction with convection, radiation or still air.",
        options=dict(conductivity="W/(m K)", dt="s (transient)", steps="time steps (transient)", initial="°C", specificHeat="J/kg K", density="g/cm³"),
        conditions="temperature, heat, convection(value, ambient), radiation(value=emissivity, ambient), natural(ambient, gravity)",
        returns="Peak °C, Mean °C"),
    "Thermoelastic": dict(
        what="Thermal strain plus mechanical loads.",
        needs=["thermal", "reference"],
        options=dict(thermal="[heat conditions]", reference="stress-free °C", expansion="/K"),
        conditions="as Static plus thermal=[...]",
        returns="as Static"),
    "Harmonic": dict(
        what="Steady vibration response over a frequency sweep.",
        needs=["frequencies", "damping"],
        options=dict(frequencies="increasing Hz list", damping="fraction", modes="8 or more"),
        conditions="as Static (loads are amplitudes)",
        returns="Peak amplitude mm, checks.response"),
    "TimeHistory": dict(
        what="Modal transient under a load multiplier history.",
        needs=["loadHistory", "dt", "damping"],
        options=dict(loadHistory="multipliers per step", dt="s", damping="fraction", modes="up to 32"),
        conditions="as Static",
        returns="Displacement mm, Peak time s"),
    "RandomVibration": dict(
        what="RMS response to a load PSD.",
        needs=["spectrum", "damping"],
        options=dict(spectrum="[[Hz, PSD], ...]", damping="fraction", modes="up to 32"),
        conditions="as Static",
        returns="RMS displacement mm"),
    "Impact": dict(
        what="Elastic drop onto a compliant plane through one face.",
        needs=["height"],
        options=dict(height="mm", axis="toward target", stiffness="target N/mm"),
        conditions="impact(face)",
        returns="Peak stress MPa, Peak force N"),
    "PrintWarp": dict(
        what="Warping while printing, slab by slab.",
        options=dict(warp="dict(build='auto', chamber=°C, slabs=12)"),
        conditions="none",
        returns="Bottom warp mm, Peak distortion mm, Bed hold-down N"),
    "Insertion": dict(what="Press or snap insertion force (see the snap section).", conditions="as Static", returns="Peak insertion force N"),
    "Shell": dict(
        what="Thin walls as shells (supports on edges).",
        options=dict(thickness="mm or {face: mm}", layup="composite plies"),
        conditions="fixed/support on edge=..., force, pressure, gravity",
        returns="Displacement mm, Peak stress MPa, Min strength ratio"),
    "Airflow": dict(
        what="Forced-air cooling (conjugate heat transfer).",
        options=dict(tunnel="dict(axis, speed m/s)", bodyMaterials="{body: material}"),
        conditions="heat(body or face, value W), inlet, outlet, temperature",
        returns="Peak °C, Mean h W/m²K, Flow L/min, Pressure drop Pa"),
    "Flow": dict(
        what="Creeping (Stokes) flow in a fluid volume.",
        needs=["viscosity", "fluidDensity", "hydraulicDiameter"],
        options=dict(viscosity="Pa s", fluidDensity="kg/m³", hydraulicDiameter="mm"),
        conditions="port(face, value Pa)",
        returns="Flow mL/s, Peak speed"),
    "Motion": dict(
        what="One rigid part on a frictionless hinge.",
        needs=["pivot", "axis", "seconds"],
        options=dict(pivot="[x,y,z] mm", axis="hinge axis", seconds="duration", speed="initial rad/s", torque="N mm", gravity="axis",
                     torsion="spring N mm/rad", drag="N mm s/rad"),
        conditions="none",
        returns="Peak angle, Peak speed"),
    "Mechanism": dict(
        what="MuJoCo rigid-body mechanism from your MJCF.",
        needs=["mjcf", "seconds"],
        options=dict(mjcf="MJCF string", seconds="duration", bindings="{part: body}", controls="actuator rows"),
        conditions="none",
        returns="Peak travel, contacts, simulation/mechanism.json"),
    "Topology": dict(
        what="Material layout for stiffness (SIMP).",
        options=dict(fraction="retained volume fraction", iterations="count", filterRadius="mm", preserve="[face ids]"),
        conditions="as Static",
        returns="Material density field"),
}

# Condition kinds and what each needs (face for face loads; value for magnitudes).
KINDS = {
    "fixed": (), "support": ("axes",), "pin": (), "force": ("value", "axis"), "pressure": ("value",), "torque": ("value", "axis"),
    "gravity": ("axis",), "mass": ("value",), "displacement": ("value", "axis"), "spring": ("value", "axis"), "stop": ("value", "axis"),
    "connector": ("other", "value", "axis"), "temperature": ("value",), "heat": ("value",), "convection": ("value",), "radiation": ("value",),
    "natural": (), "vertical": (), "inlet": (), "outlet": (), "port": ("value",), "impact": (),
}
NO_FACE = {"gravity", "natural", "heat", "inlet"}  # may apply to the whole part, a body or need no face
CONDITION_KEYS = {"kind", "face", "faces", "edge", "body", "value", "axis", "axes", "other", "gap", "preload", "friction", "ambient", "center",
                  "inertia", "flow", "gravity", "label", "name", "note"}


def _scanned_keys():
    """Every key the library reads from a study (so valid but undocumented options never fail the check)."""
    keys = set()
    for path in Path(__file__).parent.glob("*.py"):
        if path.name.startswith(("simulation", "printing")):
            keys.update(re.findall(r'study(?:\.get\(|\[)"([A-Za-z_]+)"', path.read_text()))
    return keys


_KNOWN = None


def known_keys():
    global _KNOWN
    if _KNOWN is None:
        _KNOWN = set(COMMON) | _scanned_keys() | {k for t in TYPES.values() for k in t.get("options", {})} | {
            k for t in TYPES.values() for k in t.get("needs", [])} | {"designSearch", "setup", "historyMPa", "verify", "tolerance"}
    return _KNOWN


def _close(word, choices):
    match = difflib.get_close_matches(word, choices, n=1, cutoff=0.75)
    return match[0] if match else None


def check(study):
    """Fast setup check: (errors, warnings) without meshing or solving."""
    errors, warnings = [], []
    kind = study.get("type")
    if kind not in TYPES:
        guess = _close(str(kind), TYPES)
        errors.append(f"Unknown study type {kind!r}." + (f" Did you mean {guess!r}?" if guess else "") + " sim.help() lists the types.")
        return errors, warnings
    spec = TYPES[kind]
    missing = [k for k in spec.get("needs", []) if k not in study]
    if missing:
        errors.append(f"{kind} needs {', '.join(missing)}: " + "; ".join(f"{k} = {spec['options'].get(k, '')}" for k in missing))
    if kind == "Thermal" and ("dt" in study) != ("steps" in study):
        errors.append("Transient Thermal needs both dt (s) and steps.")
    known = known_keys()
    for key in study:
        if key not in known:
            guess = _close(key, known)
            if guess:
                errors.append(f"Unknown study key {key!r}. Did you mean {guess!r}?")
            else:
                warnings.append(f"Study key {key!r} is not used by sim.run and is ignored.")
    conditions = study.get("conditions")
    if not isinstance(conditions, list):
        errors.append("conditions must be a list (use [] for none).")
        conditions = []
    for i, c in enumerate(conditions):
        where = f"Condition {i + 1}"
        if not isinstance(c, dict):
            errors.append(f"{where} must be a dict with kind=...")
            continue
        k = c.get("kind")
        if k not in KINDS:
            guess = _close(str(k), KINDS)
            errors.append(f"{where}: unknown kind {k!r}." + (f" Did you mean {guess!r}?" if guess else f" Kinds for {kind}: {spec.get('conditions', '')}."))
            continue
        where = f"Condition {i + 1} ({k})"
        if k not in NO_FACE and not any(x in c for x in ("face", "faces", "edge", "body")) and kind not in ("Airflow",):
            errors.append(f"{where} needs face=<id> (from sim.inspect_part).")
        if k == "displacement" and "axis" in c and not (isinstance(c["axis"], str) and c["axis"].lstrip("+-").upper() in ("X", "Y", "Z")):
            errors.append(f"{where}: axis must be a signed global axis such as '-Z' (rotate the part or split the move into X, Y and Z conditions).")
        absent = [x for x in KINDS[k] if x not in c and not (x == "axis" and k == "gravity" and "axis" in c)]
        if absent:
            errors.append(f"{where} needs {', '.join(absent)}.")
        for key in c:
            if key not in CONDITION_KEYS:
                guess = _close(key, CONDITION_KEYS)
                if guess:
                    errors.append(f"{where}: unknown key {key!r}. Did you mean {guess!r}?")
    if kind == "Drop" and conditions:
        warnings.append("Drop with conditions runs the older held-part model; a free drop uses conditions=[].")
    return errors, warnings


def help(kind=None):
    """Text reference: all types, or one type's inputs, conditions and outputs."""
    if kind is None:
        lines = ["Study types (sim.help('<type>') for details):"]
        lines += [f"  {name:16s}{spec['what']}" for name, spec in TYPES.items()]
        lines.append("Every study: " + ", ".join(f"{k}" for k in COMMON))
        return "\n".join(lines)
    if kind not in TYPES:
        guess = _close(str(kind), TYPES)
        raise ValueError(f"Unknown study type {kind!r}." + (f" Did you mean {guess!r}?" if guess else ""))
    spec = TYPES[kind]
    lines = [f"{kind}: {spec['what']}"]
    if spec.get("needs"):
        lines.append("Needs: " + ", ".join(spec["needs"]))
    if spec.get("options"):
        lines.append("Options:")
        lines += [f"  {k} = {v}" for k, v in spec["options"].items()]
    lines.append("Conditions: " + spec.get("conditions", "as Static"))
    lines.append("Returns: " + spec.get("returns", ""))
    lines.append("Every study: " + "; ".join(f"{k}: {v}" for k, v in COMMON.items()))
    return "\n".join(lines)
