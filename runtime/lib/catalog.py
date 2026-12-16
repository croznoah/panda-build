"""On-demand hardware templates. python -m catalog [filter or full ID].

IDs are family.variant.size. All geometry and returned dimensions are mm.
"""

from fractions import Fraction
import math
import standards
from catalog_sizes import HEX_HEAD, THIN, LOCK, LARGE, PRESETS, INCH_HEAD

# Name, ordered size fields, example, mating profile. Examples for supplier
# items are illustrative dimensions. Only get() resolves actual design sizes.
FAMILIES = {
    "screw.socket_head": ("Socket head cap screw", "thread length", "M3x12", "clearance"),
    "screw.button_head": ("Button head screw", "thread length", "M4x16", "clearance"),
    "screw.pan_head": ("Pan head screw", "thread length", "M3x8", "clearance"),
    "screw.countersunk": ("Countersunk socket screw", "thread length", "M4x16", "countersink"),
    "screw.shoulder": ("Shoulder screw", "thread diameter length stud", "M4x5x12x6", "round"),
    "screw.set": ("Socket set screw", "thread length", "M4x6", "tap"),
    "bolt.hex": ("Hex head bolt", "thread length", "M6x30", "clearance"),
    "nut.hex": ("Hex nut", "thread", "M3", "hex"),
    "nut.nyloc": ("Nylon lock nut", "thread flats width", "M4x7x5", "hex"),
    "nut.wing": ("Wing nut", "thread span width", "M5x25x12", "clearance"),
    "nut.cap": ("Cap nut", "thread flats width", "M5x8x10", "hex"),
    "nut.flange": ("Flange nut", "thread flats width diameter", "M6x10x6x14", "clearance"),
    "nut.t_slot": ("T-slot nut", "thread length span width", "M5x10x6x4", "box"),
    "nut.square": ("Square nut", "thread flats width", "M4x7x3", "square"),
    "washer.flat": ("Flat washer", "thread", "M4", "round"),
    "washer.fender": ("Fender washer", "bore diameter width", "4.3x16x1", "round"),
    "washer.split": ("Split lock washer", "bore diameter width", "5.1x9x1.2", "round"),
    "insert.heat_set": ("Brass heat-set insert", "thread diameter length pilot", "M3x4.6x5.7x4", "pilot"),
    "insert.press_fit": ("Press-fit insert", "thread diameter length pilot", "M4x6x8x5.8", "pilot"),
    "insert.threaded": ("Threaded wood insert", "thread diameter length pilot", "M6x10x15x8", "pilot"),
    "insert.captive": ("Captive nut", "thread length span width", "M4x9x7x4", "box"),
    "bearing.radial": ("Ball bearing", "code", "608-2RS", "round"),
    "bearing.linear": ("Linear bearing", "code", "LM8UU", "round"),
    "bearing.thrust": ("Thrust bearing", "bore diameter width", "8x16x5", "round"),
    "bearing.flanged": ("Flanged bearing", "bore diameter width flange lip", "5x11x4x12.5x1", "flanged"),
    "magnet.disc": ("Disc magnet", "diameter width", "6x3", "round"),
    "magnet.block": ("Block magnet", "length span width", "10x5x2", "box"),
    "magnet.ring": ("Ring magnet", "bore diameter width", "3x10x3", "round"),
    "spring.compression": ("Compression spring", "diameter wire length turns", "8x1x20x8", "round"),
    "spring.extension": ("Extension spring", "diameter wire length turns", "8x1x30x16", "round"),
    "spring.torsion": ("Torsion spring", "diameter wire turns arm", "10x1x6x20", "round"),
    "pin.dowel": ("Dowel pin", "diameter length", "4x20", "round"),
    "pin.clevis": ("Clevis pin", "diameter length hole", "6x30x2", "round"),
    "pin.roll": ("Slotted spring pin", "diameter length", "3x16", "round"),
    "pin.cotter": ("Cotter pin", "diameter length", "2x25", "round"),
    "spacer.round": ("Round spacer", "bore diameter width", "3.2x6x10", "round"),
    "spacer.standoff": ("Female hex standoff", "thread flats width", "M3x5x12", "clearance"),
    "spacer.threaded": ("Threaded spacer", "thread diameter width", "M3x6x10", "clearance"),
    "spacer.bushing": ("Sleeve bushing", "bore diameter width", "8x12x15", "round"),
    "motion.shaft": ("Precision shaft", "diameter length", "8x100", "round"),
    "motion.linear_rod": ("Linear guide rod", "diameter length", "10x200", "round"),
    "motion.lead_screw": ("Lead screw", "diameter pitch lead length", "8x2x8x200", "round"),
    "motion.pulley": ("Timing pulley", "teeth pitch bore width", "20x2x5x6", "bore"),
    "motion.belt": ("Closed timing belt", "teeth pitch span width", "100x2x6x1.4", "slot"),
    "electric.motor": ("DC motor", "diameter length shaft stud", "25x30x3x12", "round"),
    "electric.servo": ("Servo", "length span width shaft", "23x12x24x5", "box"),
    "electric.fan": ("Square cooling fan", "span width spacing hole", "40x10x32x3.5", "mount"),
    "electric.switch": ("Panel switch", "length span width", "19x13x15", "box"),
    "frame.extrusion": ("T-slot extrusion", "span width length slot", "20x20x300x6", "section"),
    "frame.bracket": ("Corner bracket", "length span width hole", "20x20x3x5", "hole"),
    "frame.hinge": ("Butt hinge", "length span width hole", "40x30x2x4", "hole"),
    "seal.o_ring": ("O-ring", "bore wire", "12x2", "groove"),
    "foot.rubber": ("Rubber foot", "diameter width hole", "15x8x4", "hole"),
    "tie.cable": ("Cable tie", "length span width", "150x3.6x1.2", "slot"),
    "ring.retaining": ("External retaining ring", "shaft bore diameter width", "8x7.4x11x0.8", "groove"),
    "nut.thin": ("Thin hex nut", "thread", "M4", "hex"),
    "nut.coupling": ("Hex coupling nut", "thread flats width", "M6x10x18", "hex"),
    "washer.large": ("Large series washer", "thread", "M5", "round"),
    "washer.shoulder": ("Insulating shoulder washer", "bore diameter width flange lip", "3.2x4x5x8x1", "flanged"),
    "washer.sealing": ("Bonded sealing washer", "bore diameter width", "6.4x12x1.5", "round"),
    "spacer.flanged": ("Flanged bushing", "bore diameter width flange lip", "8x12x16x18x2", "flanged"),
    "spacer.male_female": ("Male–female hex standoff", "thread flats width stud", "M3x5x12x6", "clearance"),
    "screw.thumb": ("Knurled thumb screw", "thread length head height", "M4x12x12x6", "clearance"),
    "screw.low_head": ("Low socket head screw", "thread length head height key", "M4x12x7x2.8x2.5", "clearance"),
    "screw.flange": (
        "Flanged socket screw",
        "thread length head height flange lip key",
        "M5x16x8.5x5x12x1x4",
        "clearance",
    ),
    "rivet.blind": ("Blind rivet", "diameter length head height", "3.2x10x6.4x1.2", "round"),
    "rivet.tubular": ("Tubular rivet", "bore diameter length head height", "3x4x10x7x1", "round"),
    "motion.collar": ("Shaft collar", "bore diameter width", "8x16x8", "round"),
    "motion.coupling": ("Shaft coupler", "bore outlet diameter width", "5x8x19x25", "round"),
    "motion.idler": ("Smooth idler pulley", "bore diameter width flange lip", "5x16x10x18x1", "round"),
    "motion.rail": ("Linear guide rail", "length span width spacing hole count", "100x12x8x25x3.5x4", "line"),
    "electric.stepper": (
        "Stepper motor",
        "span length shaft stud boss lip spacing hole",
        "42.3x47x5x24x22x2x31x3.4",
        "motor",
    ),
    "electric.pushbutton": ("Panel push button", "diameter length head height", "12x18x15x3", "round"),
    "electric.led": ("Through-hole LED", "diameter length flange lip", "5x8.5x5.9x1", "flanged"),
    "electric.board": ("Circuit board", "length span width pitch spacing hole", "65x30x1.6x58x23x2.75", "pattern"),
    "frame.plate": ("Joining plate", "length span width pitch spacing hole", "60x30x3x48x18x5", "pattern"),
    "frame.tube": ("Round tube", "bore diameter length", "8x10x100", "round"),
    "frame.square_tube": ("Rectangular tube", "span width length wall", "20x15x120x1.5", "section"),
    "seal.grommet": ("Cable grommet", "bore diameter width flange lip", "6x10x6x14x2", "round"),
    "seal.gasket": ("Flat gasket", "bore diameter width", "14x20x2", "round"),
}

# Head diameter, height, key. https://www.fasteners.eu/standards/ISO/7380
_BUTTON = {
    3: (5.7, 1.65, 2),
    4: (7.6, 2.2, 2.5),
    5: (9.5, 2.75, 3),
    6: (10.5, 3.3, 4),
    8: (14, 4.4, 5),
    10: (17.5, 5.5, 6),
    12: (21, 6.6, 8),
    16: (28, 8.8, 10),
}
# Nominal k. https://www.fasteners.eu/standards/ISO/7045/
_PAN = {1.6: 1.3, 2: 1.6, 2.5: 2, 3: 2.4, 4: 3.1, 5: 3.8, 6: 4.6, 8: 6, 10: 7.5}


def _value(token, count=False):
    inch = token.endswith("in")
    try:
        value = float(Fraction(token[:-2] if inch else token))
    except (ZeroDivisionError, OverflowError, ValueError) as exc:
        raise ValueError(f"Invalid dimension: {token}") from exc
    if (
        not math.isfinite(value)
        or not 0.0001 <= value <= (3900 if inch else 100000)
        or (count and (inch or not value.is_integer()))
    ):
        raise ValueError(f"Invalid dimension or count: {token}")
    return round(value * 25.4, 6) if inch else value


def _thread_data(family, token, dims):
    metric = token.startswith("M")
    t = standards.metric(token) if metric else standards.unified(token)
    d = t.d
    dims.update(thread=d, pitch=t.pitch, clearance=t.clearance["normal"], tap=t.tap_drill)
    if not metric:
        if family == "screw.socket_head":
            dims["head"], dims["height"], dims["key"] = [round(x * 25.4, 5) for x in INCH_HEAD[t.name.split("-")[0]]]
        if family in ("nut.hex", "nut.thin", "washer.flat", "washer.large", "screw.countersunk", "nut.nyloc"):
            raise ValueError("Use measured imperial dimensions for this profile")
        return ""
    if family == "bolt.hex" and d in HEX_HEAD:
        height, flats = HEX_HEAD[d]
        dims.update(height=height, flats=flats, head=2 * flats / math.sqrt(3))
        return "ISO 4017"
    if family in ("nut.thin", "nut.nyloc"):
        table = THIN if family == "nut.thin" else LOCK
        if d not in table:
            raise ValueError(f"No standard dimensions for {family} {token}")
        dims["flats"], dims["width"] = table[d]
        return "ISO 4035" if family == "nut.thin" else "DIN 985"
    if family == "washer.large":
        if d not in LARGE:
            raise ValueError(f"No large washer for {token}")
        dims["bore"], dims["diameter"], dims["width"] = LARGE[d]
        return "ISO 7093"
    if family == "screw.socket_head" and t.head:
        dims.update(head=t.head["d"], height=t.head["height"], key=t.head["hex_key"])
        return "ISO 4762"
    if family == "screw.countersunk":
        if not t.countersink:
            raise ValueError("No ISO 10642 dimensions for this size")
        dims.update(head=round(t.countersink["d"] - 0.4, 3), recess=t.countersink["d"])
        return "ISO 10642"
    if family == "screw.button_head" and d in _BUTTON:
        dims["head"], dims["height"], dims["key"] = _BUTTON[d]
        return "ISO 7380-1"
    if family == "screw.pan_head" and d in _PAN:
        dims.update(head=2 * d, height=_PAN[d])
        return "ISO 7045"
    if family == "nut.hex":
        if not t.nut:
            raise ValueError("No hex nut dimensions for this size")
        dims.update(flats=t.nut["across_flats"], width=t.nut["height"])
        return "ISO 4032"
    if family == "washer.flat":
        if not t.washer:
            raise ValueError("No washer dimensions for this size")
        dims.update(bore=t.washer["inner"], diameter=t.washer["outer"], width=t.washer["thickness"])
        return "ISO 7089"
    return ""


def get(item):
    """Resolve a catalog ID without adding it to the hardware list."""
    if item in PRESETS:
        suffix, extra, source = PRESETS[item]
        family, code = item.rsplit(".", 1)
        row = get(f"{family}.{suffix}")
        row["dimensions"].update(extra)
        d = row["dimensions"]
        detail = row["spec"]
        if family == "frame.hinge":
            row["profile"] = "pattern"
            detail = f'{d["length"]:g} × {d["span"]:g} mm · Ø{d["hole"]:g} mm holes · {d["spacing"]:g} mm spacing'
        elif family == "electric.stepper":
            detail = f'{d["span"]:g} × {d["length"]:g} mm · Ø{d["shaft"]:g} mm shaft · M{d["mount_thread"]} on {d["spacing"]:g} mm square'
        elif family == "electric.servo":
            detail = f'{d["length"]:g} × {d["span"]:g} × {d["width"]:g} mm case · {d["spacing"]:g} mm spacing'
        elif family == "electric.fan":
            detail = f'{d["span"]:g} × {d["span"]:g} × {d["width"]:g} mm · {d["padded_depth"]} mm with pads · {d["spacing"]:g} mm spacing'
        row.update(catalog_id=item, source=source, spec=code + " · " + detail)
        return row
    group, variant, size = item.split(".", 2)
    family = group + "." + variant
    if family not in FAMILIES:
        raise ValueError(f"Unknown family {family}. Run python -m catalog {group}")
    name, fields, example, profile = FAMILIES[family]
    dims = {}
    size = size.replace("×", "x").replace(" ", "")
    if family == "nut.nyloc" and "x" not in size:
        fields = "thread"
    if fields == "code":
        b = standards.bearing(size)
        if (family == "bearing.linear") != b.name.startswith("LM"):
            raise ValueError("Bearing code and family disagree")
        dims.update(bore=b.bore, diameter=b.od, width=b.width)
        spec = size = b.name
    else:
        tokens = size.split("x")
        keys = fields.split()
        if len(tokens) != len(keys):
            raise ValueError(f"Expected {fields}, e.g. {family}.{example}")
        labels = []
        standard = ""
        canonical = []
        for key, token in zip(keys, tokens):
            if key == "thread":
                standard = _thread_data("nut.custom" if family == "nut.nyloc" and len(keys) > 1 else family, token, dims)
                if not dims["thread"] > 0:
                    raise ValueError("Expected a supported thread size")
                canonical.append(token)
                labels.append(token)
                continue
            count = key in ("teeth", "turns", "count")
            value = dims[key] = _value(token, count)
            token = token if token.endswith("in") else f"{value:.12g}"
            canonical.append(token)
            unit = "" if count else " mm"
            label = token if token.endswith("in") else f"{value:g}{unit}"
            if key == "length" and group in ("screw", "bolt"):
                labels[-1] += " × " + label
            elif key != "pilot":
                tag = {
                    "diameter": "OD",
                    "bore": "ID",
                    "span": "wide",
                    "width": "thick",
                    "length": "long",
                    "flats": "AF",
                }.get(key, key)
                labels.append(f"{label} {tag}")
        size = "x".join(canonical)
        spec = " · ".join(labels + ([standard] if standard else []))
    if family == "seal.o_ring":
        dims.update(diameter=dims["bore"] + 2 * dims["wire"], width=dims["wire"])
    if family == "electric.fan":
        dims.update(length=dims["span"])
    if group == "spring":
        dims.setdefault("length", dims["turns"] * dims["wire"])
        if dims["wire"] * 2 >= dims["diameter"] or dims["length"] < dims["wire"] * dims["turns"]:
            raise ValueError("Spring wire cannot fit this envelope")
    if dims.get("bore", 0) >= dims.get("diameter", math.inf):
        raise ValueError("Bore must be smaller than outside diameter")
    if "flats" in dims and dims["flats"] <= dims["thread"]:
        raise ValueError("Across flats must exceed thread diameter")
    if family == "frame.extrusion" and dims["slot"] >= min(dims["span"], dims["width"]):
        raise ValueError("Slot wider than extrusion")
    if family == "motion.pulley" and dims["teeth"] * dims["pitch"] / math.pi <= dims["bore"]:
        raise ValueError("Pulley bore exceeds pitch diameter")
    if profile == "pilot" and not dims["thread"] < dims["pilot"] < dims["diameter"]:
        raise ValueError("Check the supplier pilot diameter")
    if profile == "flanged" and (
        dims["flange"] <= dims["diameter"] or dims["lip"] >= dims.get("width", dims.get("length"))
    ):
        raise ValueError("Flange must project beyond the bearing and be thinner than its width")
    if profile == "pattern" and dims["pitch"] + dims["hole"] >= dims["length"]:
        raise ValueError("Horizontal mounting pattern exceeds length")
    if profile == "line" and (
        (dims["count"] - 1) * dims["spacing"] + dims["hole"] >= dims["length"]
        or dims["count"] > 256
        or dims["hole"] >= dims["span"]
    ):
        raise ValueError("Invalid rail pattern (max 256 holes)")
    if profile == "motor" and (
        dims["boss"] + dims["hole"] >= math.sqrt(2) * dims["spacing"]
        or dims["boss"] <= dims["shaft"]
        or dims["lip"] >= dims["stud"]
    ):
        raise ValueError("Motor pilot overlaps mounting holes or shaft")
    if family == "frame.square_tube" and dims["wall"] * 2 >= min(dims["span"], dims["width"]):
        raise ValueError("Tube wall leaves no opening")
    if family in ("seal.grommet", "motion.idler") and (
        dims["flange"] <= dims["diameter"] or 2 * dims["lip"] >= dims["width"]
    ):
        raise ValueError("Check flange and lip dimensions")
    if family == "motion.coupling" and dims["outlet"] >= dims["diameter"]:
        raise ValueError("Outlet exceeds outer diameter")
    if family == "screw.flange" and (dims["flange"] <= dims["head"] or dims["lip"] >= dims["height"]):
        raise ValueError("Invalid screw flange")
    if family == "screw.shoulder" and dims["diameter"] <= dims["thread"]:
        raise ValueError("Shoulder must be larger than thread")
    if family == "electric.led" and dims["diameter"] / 2 + dims["lip"] >= dims["length"]:
        raise ValueError("LED body too short for lens and flange")
    if family == "electric.motor" and dims["shaft"] >= dims["diameter"]:
        raise ValueError("Motor shaft must fit body")
    if family == "motion.lead_screw" and not math.isclose(
        dims["lead"] / dims["pitch"], round(dims["lead"] / dims["pitch"])
    ):
        raise ValueError("Lead must be a whole multiple of pitch")
    if "head" in dims and dims["head"] <= dims.get("thread", dims.get("diameter", 0)):
        raise ValueError("Head must exceed shaft diameter")
    if "key" in dims and dims["key"] * 2 / math.sqrt(3) >= dims["head"]:
        raise ValueError("Socket exceeds head diameter")
    if profile in ("mount", "motor", "pattern", "line") and dims["hole"] >= min(
        dims["spacing"], dims.get("pitch", dims["spacing"])
    ):
        raise ValueError("Mounting holes overlap")
    if profile in ("mount", "pattern", "motor") and dims["spacing"] + dims["hole"] >= dims["span"]:
        raise ValueError("Mounting pattern exceeds part size")
    return dict(catalog_id=f"{family}.{size}", family=family, name=name, spec=spec, dimensions=dims, profile=profile)


def mounting_points(item):
    """XY coordinates of the mounting holes relative to the component centre."""
    row = get(item)
    d = row["dimensions"]
    if row["profile"] == "line":
        n = int(d["count"])
        return [((i - (n - 1) / 2) * d["spacing"], 0) for i in range(n)]
    if row["profile"] in ("mount", "motor", "pattern"):
        dx, dy = d.get("pitch", d["spacing"]) / 2, d["spacing"] / 2
        return [(x, y) for x in (-dx, dx) for y in (-dy, dy)]
    if row["family"] == "electric.servo" and "spacing" in d:
        return [(-d["spacing"] / 2, 0), (d["spacing"] / 2, 0)]
    raise ValueError("No mounting pattern for " + item)


def cutter(item, depth=None, *, allowance=0, groove=None):
    """Subtract from a surface at Z=0 downwards. Allowance is total extra mm
    across a diameter/width. Consult the supplier for interference and grooves."""
    from build123d import Compound, Box, Cylinder, Cone, Pos, RegularPolygon, extrude

    row = get(item)
    d, profile = row["dimensions"], row["profile"]

    def positive(x):
        if x is None or not math.isfinite(x) or x <= 0:
            raise ValueError(f"{item} needs positive dimensions and cut depth")
        return x

    h = positive(depth if depth is not None else d.get("width", d.get("length")))

    def round_cut(dia, height=h):
        return Pos(0, 0, -height / 2) * Cylinder(positive(dia + allowance) / 2, height)

    if profile in ("clearance", "tap", "hole", "bore", "round", "pilot"):
        return round_cut(d["diameter" if profile == "round" else profile])
    if profile == "countersink":
        dia, recess = d["clearance"], d["recess"]
        z = (recess - dia) / 2
        if h < z:
            raise ValueError("Countersink exceeds cut depth")
        return round_cut(dia) + Pos(0, 0, -z / 2) * Cone((dia + allowance) / 2, (recess + allowance) / 2, z)
    if profile == "hex":
        return extrude(RegularPolygon(positive(d["flats"] + allowance) / math.sqrt(3), 6), amount=-h)
    if profile == "flanged":
        if h <= d["lip"]:
            raise ValueError("Cut depth must exceed flange lip")
        return round_cut(d["diameter"]) + round_cut(d["flange"], d["lip"])
    if profile in ("mount", "pattern", "line", "motor"):
        if d["hole"] + allowance >= min(d["spacing"], d.get("pitch", d["spacing"])):
            raise ValueError("Allowance merges mounting holes")
        if profile == "motor" and d["boss"] + d["hole"] + 2 * allowance >= math.sqrt(2) * d["spacing"]:
            raise ValueError("Allowance merges motor pilot with holes")
        cuts = [Pos(x, y) * round_cut(d["hole"]) for x, y in mounting_points(item)]
        if profile == "motor":
            cuts.append(round_cut(d["boss"]))
        return Compound(children=cuts)
    if profile == "groove":
        if not groove or depth is None:
            raise ValueError("Specify depth and groove=(inside diameter, outside diameter) from supplier")
        inner, outer = groove
        if not 0 < inner < outer:
            raise ValueError("Invalid groove diameters")
        return round_cut(outer) - round_cut(inner - 2 * allowance)
    if profile == "square":
        x = y = d["flats"]
    elif profile == "section":
        x, y = d["span"], d["width"]
    elif profile == "slot":
        x, y = d.get("span", d["width"]), d["width"]
    else:
        x, y = d["length"], d["span"]
    return Pos(0, 0, -h / 2) * Box(positive(x + allowance), positive(y + allowance), h)


def sizes(family):
    """Table-backed codes. For screws the code identifies the thread, length is explicit."""
    tables = {
        "nut.thin": THIN,
        "nut.nyloc": LOCK,
        "washer.large": LARGE,
        "bolt.hex": HEX_HEAD,
        "screw.button_head": _BUTTON,
        "screw.pan_head": _PAN,
        "screw.socket_head": standards._SHCS,
        "screw.countersunk": standards._CSK,
        "nut.hex": standards._NUT,
        "washer.flat": standards._WASHER,
    }
    if family in tables:
        threads = [f"M{d:g}" for d in tables[family]]
        return threads + (list(standards._UNIFIED) if family == "screw.socket_head" else [])
    if family == "bearing.radial":
        return list(standards._BEARINGS)
    if family == "bearing.linear":
        return list(standards._LINEAR)
    return [key[len(family) + 1 :] for key in PRESETS if key.startswith(family + ".")]


if __name__ == "__main__":
    import sys

    query = " ".join(sys.argv[1:])
    if query.count(".") >= 2:
        print(get(query))
    else:
        for family, (name, fields, example, profile) in FAMILIES.items():
            if query.lower() in (family + " " + name).lower():
                print(f"{family}.{example}  {name} ({fields}) -> {profile}")
                if query and sizes(family):
                    print("  Table:", ", ".join(sizes(family)))
