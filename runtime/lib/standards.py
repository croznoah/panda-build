"""Standard parts and engineering data, so models use published sizes instead of guesses.

    from standards import metric, unified, bearing, fit, material, MATERIALS

    metric("M5")            # ISO 261 coarse thread + ISO 4762 / 4032 / 7089 / 273 sizes
    metric("M8x1")          # fine pitch
    unified("1/4-20")       # UNC/UNF with tap and clearance drills (mm and inch)
    bearing("608")          # deep-groove ball bearing bore / OD / width
    fit("H7/g6", 8)         # ISO 286 limits and clearance for a hole/shaft pair
    material("PETG")        # density, modulus, strength (typical values)

Every value is in mm (inch values are given too for unified threads). Sizes are
the published nominal or maximum values; FDM printing still needs the clearance
rules in the system prompt on top of them (holes print about 0.2 mm small).
Material values are typical for comparison and first-pass sizing; check the
supplier's datasheet for anything safety-relevant.
"""
import math
from dataclasses import dataclass, field

# ---------------------------------------------------------------------------
# Metric threads and fasteners
# ---------------------------------------------------------------------------

# d: coarse pitch (ISO 261/262)
_COARSE = {1.6: 0.35, 2: 0.4, 2.5: 0.45, 3: 0.5, 4: 0.7, 5: 0.8, 6: 1.0, 8: 1.25, 10: 1.5, 12: 1.75, 14: 2.0, 16: 2.0, 20: 2.5, 24: 3.0}
_FINE = {8: (1.0,), 10: (1.25, 1.0), 12: (1.5, 1.25), 14: (1.5,), 16: (1.5,), 20: (1.5,), 24: (2.0,)}
# ISO 273 clearance holes: fine, medium, coarse
_CLEAR = {1.6: (1.7, 1.8, 2.0), 2: (2.2, 2.4, 2.6), 2.5: (2.7, 2.9, 3.1), 3: (3.2, 3.4, 3.6), 4: (4.3, 4.5, 4.8), 5: (5.3, 5.5, 5.8),
          6: (6.4, 6.6, 7.0), 8: (8.4, 9.0, 10.0), 10: (10.5, 11.0, 12.0), 12: (13.0, 13.5, 14.5), 14: (15.0, 15.5, 16.5),
          16: (17.0, 17.5, 18.5), 20: (21.0, 22.0, 24.0), 24: (25.0, 26.0, 28.0)}
# ISO 4762 socket head cap screw: head diameter dk max, head height k max, hex key s
_SHCS = {1.6: (3.0, 1.6, 1.5), 2: (3.8, 2.0, 1.5), 2.5: (4.5, 2.5, 2.0), 3: (5.5, 3.0, 2.5), 4: (7.0, 4.0, 3.0), 5: (8.5, 5.0, 4.0),
         6: (10.0, 6.0, 5.0), 8: (13.0, 8.0, 6.0), 10: (16.0, 10.0, 8.0), 12: (18.0, 12.0, 10.0), 14: (21.0, 14.0, 12.0),
         16: (24.0, 16.0, 14.0), 20: (30.0, 20.0, 17.0), 24: (36.0, 24.0, 19.0)}
# Counterbore diameter for socket head cap screws (DIN 974-1, medium series)
_CBORE = {1.6: 3.5, 2: 4.3, 2.5: 5.0, 3: 6.5, 4: 8.0, 5: 10.0, 6: 11.0, 8: 15.0, 10: 18.0, 12: 20.0, 14: 24.0, 16: 26.0, 20: 33.0, 24: 40.0}
# ISO 4032 hex nut: width across flats s, height m max
_NUT = {1.6: (3.2, 1.3), 2: (4.0, 1.6), 2.5: (5.0, 2.0), 3: (5.5, 2.4), 4: (7.0, 3.2), 5: (8.0, 4.7), 6: (10.0, 5.2), 8: (13.0, 6.8),
        10: (16.0, 8.4), 12: (18.0, 10.8), 14: (21.0, 12.8), 16: (24.0, 14.8), 20: (30.0, 18.0), 24: (36.0, 21.5)}
# ISO 10642 countersunk socket screw: theoretical head diameter (90 degrees)
_CSK = {3: 6.72, 4: 8.96, 5: 11.2, 6: 13.44, 8: 17.92, 10: 22.4, 12: 26.88, 16: 33.6, 20: 40.32}
# ISO 7089 plain washer: inner, outer, thickness
_WASHER = {2: (2.2, 5.0, 0.3), 2.5: (2.7, 6.0, 0.5), 3: (3.2, 7.0, 0.5), 4: (4.3, 9.0, 0.8), 5: (5.3, 10.0, 1.0), 6: (6.4, 12.0, 1.6),
           8: (8.4, 16.0, 1.6), 10: (10.5, 20.0, 2.0), 12: (13.0, 24.0, 2.5), 16: (17.0, 30.0, 3.0), 20: (21.0, 37.0, 3.0), 24: (25.0, 44.0, 4.0)}
# ISO 898-1 proof and yield strength (MPa) by property class (d <= 16 mm for 8.8)
BOLT_GRADES = {"4.6": (225, 240), "8.8": (580, 640), "10.9": (830, 940), "12.9": (970, 1100), "A2-70": (450, 450)}


@dataclass
class Thread:
    name: str
    d: float                 # nominal (major) diameter, mm
    pitch: float             # mm
    tap_drill: float         # mm
    minor_d: float           # external thread minor diameter (approx. d - 1.2269 P), mm
    stress_area: float       # tensile stress area, mm2
    clearance: dict = field(default_factory=dict)   # {"close", "normal", "loose"} hole diameters
    head: dict = field(default_factory=dict)        # socket head cap screw
    counterbore: dict = field(default_factory=dict)
    countersink: dict = field(default_factory=dict)
    nut: dict = field(default_factory=dict)
    washer: dict = field(default_factory=dict)
    standard: str = ""

    def capacity(self, grade="8.8", sf=2.0):
        """Allowable tensile and single-shear load (N) at a safety factor.
        Shear uses 0.6 x proof stress on the stress area (threads in the shear plane)."""
        proof, _ = BOLT_GRADES[grade]
        return {"tension_N": round(proof * self.stress_area / sf), "shear_N": round(0.6 * proof * self.stress_area / sf), "grade": grade, "sf": sf}


def _stress_area(d, p):
    return math.pi / 4 * (d - 0.9382 * p) ** 2


def metric(spec):
    """metric("M5"), metric("M8x1"), metric(6). Returns a Thread with hole, head, nut and washer sizes."""
    s = str(spec).upper().replace(" ", "").lstrip("M")
    d_text, _, p_text = s.partition("X")
    d = float(d_text)
    d = int(d) if d.is_integer() else d
    if d not in _COARSE:
        raise ValueError(f"M{d} is not in the table. Sizes: " + ", ".join(f"M{k}" for k in _COARSE))
    p = float(p_text) if p_text else _COARSE[d]
    if p_text and p != _COARSE[d] and p not in _FINE.get(d, ()):
        raise ValueError(f"M{d}x{p} is not a standard pitch. Coarse {_COARSE[d]}, fine {_FINE.get(d, ())}")
    fine, normal, loose = _CLEAR[d]
    t = Thread(
        name=f"M{d}" + (f"x{p:g}" if p_text and p != _COARSE[d] else ""),
        d=float(d), pitch=p,
        tap_drill=round(d - p, 2),
        minor_d=round(d - 1.22687 * p, 3),
        stress_area=round(_stress_area(d, p), 2),
        clearance={"close": fine, "normal": normal, "loose": loose},
        standard="ISO 261 / ISO 273 / ISO 4762 / ISO 4032 / ISO 7089",
    )
    if d in _SHCS:
        dk, k, key = _SHCS[d]
        t.head = {"type": "socket head cap screw (ISO 4762)", "d": dk, "height": k, "hex_key": key}
    if d in _CBORE:
        t.counterbore = {"d": _CBORE[d], "depth": round(_SHCS[d][1] + 0.4, 1), "hole": normal}
    if d in _CSK:
        t.countersink = {"d": round(_CSK[d] + 0.4, 2), "angle": 90, "hole": normal, "screw": "ISO 10642"}
    if d in _NUT:
        s_af, m = _NUT[d]
        t.nut = {"across_flats": s_af, "across_corners": round(s_af / math.cos(math.pi / 6), 2), "height": m, "standard": "ISO 4032"}
    if d in _WASHER:
        i, o, h = _WASHER[d]
        t.washer = {"inner": i, "outer": o, "thickness": h, "standard": "ISO 7089"}
    return t


# ---------------------------------------------------------------------------
# Unified (inch) threads
# ---------------------------------------------------------------------------

IN = 25.4
# name: (major dia in, TPI, tap drill in, close clearance in, free clearance in)
_UNIFIED = {
    "#2-56": (0.086, 56, 0.0700, 0.0890, 0.1015),
    "#4-40": (0.112, 40, 0.0890, 0.1160, 0.1285),
    "#6-32": (0.138, 32, 0.1065, 0.1440, 0.1695),
    "#8-32": (0.164, 32, 0.1360, 0.1695, 0.1960),
    "#10-24": (0.190, 24, 0.1495, 0.1960, 0.2210),
    "#10-32": (0.190, 32, 0.1590, 0.1960, 0.2210),
    "1/4-20": (0.250, 20, 0.2010, 0.2570, 0.2660),
    "1/4-28": (0.250, 28, 0.2130, 0.2570, 0.2660),
    "5/16-18": (0.3125, 18, 0.2570, 0.3230, 0.3320),
    "5/16-24": (0.3125, 24, 0.2720, 0.3230, 0.3320),
    "3/8-16": (0.375, 16, 0.3125, 0.3860, 0.3970),
    "3/8-24": (0.375, 24, 0.3320, 0.3860, 0.3970),
    "7/16-14": (0.4375, 14, 0.3680, 0.4531, 0.4688),
    "1/2-13": (0.500, 13, 0.4219, 0.5156, 0.5312),
    "1/2-20": (0.500, 20, 0.4531, 0.5156, 0.5312),
}


def unified(spec):
    """unified("1/4-20"), unified("#10-32"). Dimensions in mm, with the inch values in .inch."""
    key = str(spec).replace(" ", "").replace("UNC", "").replace("UNF", "")
    if key not in _UNIFIED:
        raise ValueError(f"{spec} is not in the table. Sizes: " + ", ".join(_UNIFIED))
    d, tpi, tap, close, free = _UNIFIED[key]
    p = IN / tpi
    t = Thread(
        name=key,
        d=round(d * IN, 3), pitch=round(p, 4),
        tap_drill=round(tap * IN, 3),
        minor_d=round((d - 1.299038 / tpi) * IN, 3),
        stress_area=round(math.pi / 4 * (d - 0.9743 / tpi) ** 2 * IN * IN, 2),
        clearance={"close": round(close * IN, 3), "normal": round(free * IN, 3), "loose": round(free * IN + 0.4, 3)},
        standard="ASME B1.1",
    )
    t.inch = {"d": d, "tpi": tpi, "tap_drill": tap, "close": close, "free": free}
    return t


# ---------------------------------------------------------------------------
# Bearings
# ---------------------------------------------------------------------------

@dataclass
class Bearing:
    name: str
    bore: float
    od: float
    width: float
    kind: str = "deep-groove ball bearing"

    def housing(self, printed=True):
        """Pocket diameter for the outer ring. Printed: OD + 0.1 for a light press
        (holes print small). Machined: nominal OD, toleranced H7/K7 on the drawing."""
        return round(self.od + (0.1 if printed else 0.0), 2)


_BEARINGS = {
    "681": (1, 3, 1), "682": (2, 5, 1.5), "683": (3, 7, 2), "684": (4, 9, 2.5), "685": (5, 11, 3), "686": (6, 13, 3.5),
    "687": (7, 14, 3.5), "688": (8, 16, 4), "689": (9, 17, 4),
    "623": (3, 10, 4), "624": (4, 13, 5), "625": (5, 16, 5), "626": (6, 19, 6), "627": (7, 22, 7), "608": (8, 22, 7), "609": (9, 24, 7),
    "6000": (10, 26, 8), "6001": (12, 28, 8), "6002": (15, 32, 9), "6003": (17, 35, 10), "6004": (20, 42, 12), "6005": (25, 47, 12),
    "6200": (10, 30, 9), "6201": (12, 32, 10), "6202": (15, 35, 11), "6203": (17, 40, 12), "6204": (20, 47, 14), "6205": (25, 52, 15),
    "6800": (10, 19, 5), "6801": (12, 21, 5), "6802": (15, 24, 5), "6803": (17, 26, 5), "6804": (20, 32, 7), "6805": (25, 37, 7),
}
# Shielded 68x bearings (688ZZ etc.) are wider than the open ones above.
_BEARINGS_ZZ = {"681": 2, "682": 2.3, "683": 3, "684": 4, "685": 5, "686": 5, "687": 5, "688": 5, "689": 5}
_LINEAR = {"LM3UU": (3, 7, 10), "LM4UU": (4, 8, 12), "LM5UU": (5, 10, 15), "LM6UU": (6, 12, 19), "LM8UU": (8, 15, 24),
           "LM10UU": (10, 19, 29), "LM12UU": (12, 21, 30), "LM16UU": (16, 28, 37), "LM20UU": (20, 32, 42)}


def bearing(spec):
    """bearing("608"), bearing("608ZZ"), bearing("688ZZ"), bearing("LM8UU")."""
    s = str(spec).upper().replace(" ", "")
    if s in _LINEAR:
        return Bearing(s, *_LINEAR[s], kind="linear ball bushing")
    base = s.replace("-2RS", "").replace("2RS", "").replace("ZZ", "").replace("RS", "").replace("Z", "")
    if base not in _BEARINGS:
        raise ValueError(f"{spec} is not in the table. Sizes: " + ", ".join(list(_BEARINGS) + list(_LINEAR)))
    d, D, B = _BEARINGS[base]
    if base in _BEARINGS_ZZ and s != base:
        B = _BEARINGS_ZZ[base]
    return Bearing(s, float(d), float(D), float(B))


# ---------------------------------------------------------------------------
# ISO 286 limits and fits
# ---------------------------------------------------------------------------

_RANGES = [3, 6, 10, 18, 30, 50, 80, 120, 180]          # upper bound of each size range, mm
_IT = {  # standard tolerance, micrometres
    5: [4, 5, 6, 8, 9, 11, 13, 15, 18],
    6: [6, 8, 9, 11, 13, 16, 19, 22, 25],
    7: [10, 12, 15, 18, 21, 25, 30, 35, 40],
    8: [14, 18, 22, 27, 33, 39, 46, 54, 63],
    9: [25, 30, 36, 43, 52, 62, 74, 87, 100],
    10: [40, 48, 58, 70, 84, 100, 120, 140, 160],
    11: [60, 75, 90, 110, 130, 160, 190, 220, 250],
}
# Shaft fundamental deviations, micrometres: upper deviation es for a-h, lower ei for js-z.
_SHAFT_ES = {
    "d": [-20, -30, -40, -50, -65, -80, -100, -120, -145],
    "e": [-14, -20, -25, -32, -40, -50, -60, -72, -85],
    "f": [-6, -10, -13, -16, -20, -25, -30, -36, -43],
    "g": [-2, -4, -5, -6, -7, -9, -10, -12, -14],
    "h": [0, 0, 0, 0, 0, 0, 0, 0, 0],
}
_SHAFT_EI = {
    "k": [0, 1, 1, 1, 2, 2, 2, 3, 3],   # for IT4..IT7
    "m": [2, 4, 6, 7, 8, 9, 11, 13, 15],
    "n": [4, 8, 10, 12, 15, 17, 20, 23, 27],
    "p": [6, 12, 15, 18, 22, 26, 32, 37, 43],
}


def _range_index(size):
    for i, top in enumerate(_RANGES):
        if size <= top:
            return i
    raise ValueError("ISO 286 table here covers sizes up to 180 mm")


def _zone(code, size):
    letter, grade = code[0], int(code[1:])
    i = _range_index(size)
    it = _IT[grade][i]
    if letter.isupper():  # holes D to H mirror the shafts exactly: EI = -es
        low = letter.lower()
        if low in _SHAFT_ES:
            ei = -_SHAFT_ES[low][i]
            return ei, ei + it
        raise ValueError(f"hole zone {code} is not supported here (use a basic-hole fit such as H7/p6)")
    if letter in _SHAFT_ES:
        es = _SHAFT_ES[letter][i]
        return es - it, es
    if letter == "j":
        raise ValueError("use js for symmetric shafts")
    if letter in _SHAFT_EI:
        ei = _SHAFT_EI[letter][i] if not (letter == "k" and grade > 7) else 0
        return ei, ei + it
    raise ValueError(f"shaft zone {code} is not supported")


def fit(spec, size):
    """fit("H7/g6", 8) -> hole and shaft limits (mm) and the clearance range.

    Common choices: H7/h6 locating slide, H7/g6 sliding running fit, H8/f7 running fit,
    H7/k6 transition (located, removable), H7/n6 light press, H7/p6 press fit.
    Machined parts only: a 3D printer cannot hold these tolerances, so for printed
    parts use the printing clearances and ream or drill to size for real fits."""
    hole_code, shaft_code = spec.split("/")
    h_lo, h_hi = _zone(hole_code, size)
    s_lo, s_hi = _zone(shaft_code, size)
    um = 1000.0
    out = {
        "fit": spec,
        "size": size,
        "hole": (round(size + h_lo / um, 4), round(size + h_hi / um, 4)),
        "shaft": (round(size + s_lo / um, 4), round(size + s_hi / um, 4)),
        "max_clearance": round((h_hi - s_lo) / um, 4),
        "min_clearance": round((h_lo - s_hi) / um, 4),
    }
    out["kind"] = "clearance" if out["min_clearance"] >= 0 else "interference" if out["max_clearance"] <= 0 else "transition"
    return out


# ---------------------------------------------------------------------------
# Materials (typical values, for first-pass sizing)
# ---------------------------------------------------------------------------

@dataclass
class Material:
    name: str
    density: float      # g/cm3
    E: float            # Young's modulus, MPa
    strength: float     # yield (metals) or tensile strength (plastics), MPa
    process: str
    note: str = ""


MATERIALS = {
    "PLA": Material("PLA", 1.24, 3500, 50, "FDM", "Stiff, brittle, creeps and softens near 55 C."),
    "PETG": Material("PETG", 1.27, 2000, 45, "FDM", "Tougher than PLA, good layer bond, 75 C."),
    "ABS": Material("ABS", 1.04, 2100, 40, "FDM", "Heat resistant to about 95 C, warps without an enclosure."),
    "ASA": Material("ASA", 1.07, 2000, 42, "FDM", "Like ABS with UV resistance, outdoor parts."),
    "PA12": Material("PA12 (nylon)", 1.01, 1700, 45, "FDM/SLS", "Tough, low friction, absorbs moisture."),
    "PC": Material("PC", 1.20, 2300, 60, "FDM", "Strong and heat resistant, hard to print."),
    "TPU": Material("TPU 95A", 1.21, 26, 30, "FDM", "Flexible. Modulus is tiny: design for strain, not stress."),
    "TPU85": Material("TPU 85A", 1.18, 12, 25, "FDM", "Very soft. Print slowly, direct drive. Use Nonlinear studies."),
    "PLA_CF": Material("PLA-CF", 1.29, 4500, 45, "FDM", "Stiff, light, matte. Abrasive: hardened nozzle. Weak across layers."),
    "PETG_CF": Material("PETG-CF", 1.30, 3500, 48, "FDM", "Stiffer PETG with low warp. Hardened nozzle."),
    "PA_CF": Material("PA-CF (nylon carbon)", 1.15, 6000, 85, "FDM", "Strong and stiff when dry. Dry before printing, enclosure."),
    "RESIN": Material("Standard SLA resin", 1.15, 2200, 50, "SLA", "Brittle. Nearly isotropic. Post-cure changes properties."),
    "RESIN_TOUGH": Material("Tough SLA resin", 1.12, 1600, 45, "SLA", "ABS-like toughness. Nearly isotropic."),
    "PA12_SLS": Material("PA12 (SLS)", 1.01, 1700, 48, "SLS", "Powder-bed nylon. Close to isotropic, about 10% weaker in Z."),
    "PMMA": Material("Acrylic (PMMA)", 1.19, 3200, 70, "laser cut", "Brittle; avoid sharp inside corners."),
    "AL6061": Material("Aluminum 6061-T6", 2.70, 68900, 276, "CNC/sheet", ""),
    "AL7075": Material("Aluminum 7075-T6", 2.81, 71700, 503, "CNC", ""),
    "STEEL1018": Material("Steel 1018 cold drawn", 7.87, 205000, 370, "CNC/sheet", ""),
    "SS304": Material("Stainless 304 annealed", 8.00, 193000, 215, "CNC/sheet", ""),
    # Structural timber, along the grain. Strength is the characteristic (5th percentile) bending
    # strength of graded lumber with knots (EN 338 / NDS-like), not clear wood. Isotropic stand-in:
    # wood is 20-30x softer across the grain, so use orthotropic for cross-grain loading.
    "SOFTWOOD": Material("Softwood lumber C24 (SPF, pine, fir 2x4)", 0.42, 11000, 24, "lumber", "Graded construction lumber along the grain. Divide strength by about 2 to 2.5 for design (load duration, moisture). Creeps under long-term load: double long-term sag."),
    "HARDWOOD": Material("Hardwood D30 (oak, ash)", 0.64, 11000, 30, "lumber", "Along the grain. Divide strength by about 2 to 2.5 for design."),
    "PLYWOOD": Material("Structural plywood (softwood)", 0.50, 7000, 20, "sheet", "In the panel plane, averaged over plies. Divide strength by about 2 for design."),
}
# FDM parts are weaker between layers than along them.
FDM_Z_FACTOR = 0.5


def material(name):
    key = str(name).upper().replace(" ", "").replace("-", "").replace("ALUMINUM", "AL").replace("STAINLESS", "SS")
    for k, m in MATERIALS.items():
        if key == k or key == m.name.upper().replace(" ", ""):
            return m
    raise ValueError(f"Unknown material {name}. Known: " + ", ".join(MATERIALS))
