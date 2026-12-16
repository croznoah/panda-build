"""Hand calculations for first-pass sizing, with the assumptions printed.

    from calcs import rect, circle, tube, cantilever, simply_supported, mass_properties, safety_factor

    sec = rect(b=20, h=4)                                  # mm
    r = cantilever(F=50, L=60, section=sec, material="PETG")   # N, mm
    r["stress_MPa"], r["deflection_mm"], r["sf"]           # MPa, mm, safety factor
    # r["stress"] and r["deflection"] are the same values without the unit in the key.

Beam formulas are Euler-Bernoulli (slender, linear elastic, small deflection).
They miss stress concentrations at holes and sharp corners (often x2 to x3), and
printed parts are weaker across layers: pass layers="across" when the bending
stress pulls layers apart, which halves the allowable strength.
Use them to choose sizes and to explain a design, not to certify one.
"""
import math

from standards import FDM_Z_FACTOR, material as _material


def rect(b, h):
    """Solid rectangle: b wide, h tall (bending about the axis parallel to b)."""
    return {"shape": f"rect {b} x {h}", "A": b * h, "I": b * h**3 / 12, "c": h / 2}


def circle(d):
    return {"shape": f"round d{d}", "A": math.pi * d**2 / 4, "I": math.pi * d**4 / 64, "c": d / 2}


def tube(D, d):
    return {"shape": f"tube D{D}/d{d}", "A": math.pi * (D**2 - d**2) / 4, "I": math.pi * (D**4 - d**4) / 64, "c": D / 2}


def _mat(material):
    return material if hasattr(material, "E") else _material(material)


def safety_factor(stress, material, layers="along"):
    m = _mat(material)
    allow = m.strength * (FDM_Z_FACTOR if layers == "across" and "FDM" in m.process else 1.0)
    return round(allow / stress, 2) if stress > 0 else math.inf


def _report(kind, F, L, section, m, M, deflection, layers):
    stress = M * section["c"] / section["I"]
    out = {
        "case": kind,
        "load_N": F,
        "span_mm": L,
        "section": section["shape"],
        "material": m.name,
        "moment_Nmm": round(M, 1),
        "stress": round(stress, 2),
        "deflection": round(deflection, 3),
        "sf": safety_factor(stress, m, layers),
        "layers": layers,
    }
    # The other keys name their unit (load_N, span_mm), so these do too; the plain names stay for older scripts.
    out.update(stress_MPa=out["stress"], deflection_mm=out["deflection"], safety_factor=out["sf"])
    print(
        f"[calc] {kind}: {F} N over {L} mm, {section['shape']} {m.name}: "
        f"stress {out['stress']} MPa, deflection {out['deflection']} mm, safety factor {out['sf']}"
        + (" (layers across the load, strength halved)" if layers == "across" else "")
    )
    return out


def cantilever(F, L, section, material, layers="along"):
    """End load F (N) on a cantilever of length L (mm). Max stress at the root."""
    m = _mat(material)
    return _report("cantilever, end load", F, L, section, m, F * L, F * L**3 / (3 * m.E * section["I"]), layers)


def simply_supported(F, L, section, material, layers="along"):
    """Centre load F (N) on a beam of span L (mm) resting on two supports."""
    m = _mat(material)
    return _report("simply supported, centre load", F, L, section, m, F * L / 4, F * L**3 / (48 * m.E * section["I"]), layers)


def mass_properties(shape, material):
    """Mass (g), volume (cm3) and centre of mass (mm) of a build123d shape."""
    m = _mat(material)
    shape = getattr(shape, "part", shape)
    vol = shape.volume / 1000.0
    try:
        from build123d import Solid  # noqa: F401
        com = shape.center(center_of=__import__("build123d").CenterOf.MASS)
        com = [round(com.X, 2), round(com.Y, 2), round(com.Z, 2)]
    except Exception:
        com = None
    out = {"material": m.name, "volume_cm3": round(vol, 3), "mass_g": round(vol * m.density, 1), "center_of_mass": com}
    print(f"[mass] {out['mass_g']} g of {m.name} ({out['volume_cm3']} cm3 solid; printed infill weighs less), CoM {com}")
    return out
