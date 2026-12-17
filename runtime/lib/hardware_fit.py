"""Measured fit checks for declared catalog hardware, in assembly coordinates.

An inferred check only measures circular entrances. A supplied seating frame
and depth allow an actual solid intersection test over the entire cut.
"""

import math
import catalog
import shape_distance


def _entrances(shape, points, dimensions):
    """Measure circular edges at screw seats. Slots and offset seats need explicit checks."""
    from build123d import GeomType

    circles = []
    for edge in shape.edges().filter_by(GeomType.CIRCLE):
        if math.isclose(edge.length, math.tau * edge.radius, rel_tol=1e-5):
            circles.append((tuple(edge.arc_center), edge.radius * 2))
    minimum = dimensions["thread"]
    maximum = dimensions.get("flats", dimensions.get("head", math.inf))
    # A screw driven straight into a printed part sits in a pilot hole between
    # the tap drill and the thread. Only holes the screw cannot enter fail.
    pilot = dimensions.get("tap", minimum)
    for point in points:
        diameters = [dia for centre, dia in circles if math.dist(centre, point) < 0.01]
        if not diameters:
            return None
        # Where a counterbore meets its seat there can be two concentric edges.
        smallest = min(diameters)
        if not (minimum < smallest < maximum or pilot - 1e-6 <= smallest <= minimum):
            return False
    return True


def _positive(value, label, *, zero=False):
    if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0 or (not zero and value == 0):
        raise ValueError(f"Invalid hardware fit {label}: {value}")
    return value


def checks(
    entry,
    shape,
    overlap,
    *,
    depth=None,
    allowance=0,
    axis=(0, 0, 1),
    x_dir=None,
    max_gap=None,
    groove=None,
    grip=None,
    thread_depth=None,
    engagement=None,
    mate=None,
    head=False,
):
    """Return named, measured checks for panda.requirement. axis points OUT of the seat."""
    from build123d import Plane, Cylinder, Pos

    code, dims, family = entry["catalog_id"], entry["dimensions"], entry["family"]
    points = entry["points"]
    fastener = family.startswith(("screw.", "bolt.")) and entry["profile"] in ("clearance", "countersink")
    results = {}
    if mate:
        other = catalog.get(mate)
        md = other["dimensions"]
        if (
            "thread" in dims
            and "thread" in md
            and other["family"].startswith(("nut.", "insert.", "spacer."))
            and (fastener or family in ("screw.set", "screw.shoulder"))
        ):
            results["thread match"] = all(math.isclose(dims[key], md[key], abs_tol=1e-5) for key in ("thread", "pitch"))
        elif "bore" in md and (
            family in ("motion.shaft", "motion.linear_rod", "motion.lead_screw", "frame.tube")
            or family.startswith(("pin.", "screw.", "bolt."))
        ):
            shaft = dims.get("diameter", dims.get("thread"))
            results["bore clearance"] = md["bore"] >= shaft
        elif family in ("motion.belt", "motion.pulley") and {family, other["family"]} == {"motion.belt", "motion.pulley"}:
            belt, pulley = (dims, md) if family == "motion.belt" else (md, dims)
            results["belt pitch and width"] = belt["pitch"] == pulley["pitch"] and belt["span"] <= pulley["width"]
        else:
            raise ValueError(f"Unsupported hardware fit pair: {code}, {mate}")
    if grip is not None or engagement is not None or thread_depth is not None:
        if not fastener or grip is None:
            raise ValueError("Screw reach requires a headed fastener and grip in mm")
        reach = dims["length"] - _positive(grip, "grip", zero=True)
        results["thread reach"] = reach > 0 if engagement is None else reach >= _positive(engagement, "engagement")
        if thread_depth is not None:
            if engagement is not None and engagement >= thread_depth:
                results["thread reach"] = False
            results["bottoming margin"] = reach < _positive(thread_depth, "thread_depth")
    if depth is None:
        if head or max_gap is not None or groove is not None or allowance or x_dir is not None or axis != (0, 0, 1):
            raise ValueError("Set fit depth for a geometric seating check")
        if shape is not None and points and fastener and entry["profile"] == "clearance":
            measured = _entrances(shape, points, dims)
            if measured is not None:
                results["screw entrance"] = measured
            else:
                print(f"[warning] {code}: no circular edge at a seat. Supply fit depth and axis to check the cut.")
        return results
    if not points or shape is None:
        raise ValueError("A depth check needs points and the first mating part exported before panda.hardware")
    _positive(depth, "depth")
    if max_gap is not None:
        _positive(max_gap, "max_gap", zero=True)
    if fastener and allowance + dims["clearance"] <= dims["thread"]:
        raise ValueError("Clearance must exceed the screw diameter")
    tool = catalog.cutter(code, depth, allowance=allowance, groove=groove)
    # Probe the side walls separately from the floor. A deep oversized
    # pocket can have zero distance to the tool at its bottom.
    radial = {
        "round": "diameter",
        "pilot": "pilot",
        "clearance": "clearance",
        "bore": "bore",
        "tap": "tap",
        "hole": "hole",
    }.get(entry["profile"])
    if radial and max_gap is not None:
        results["radial gap"] = True
        probe_radius = (dims[radial] + allowance) / 2 + max_gap + 1e-5
    if head:
        if not fastener or "height" not in dims or "head" not in dims:
            raise ValueError("Head envelope needs a known non-countersunk screw head")
        cap = Pos(0, 0, dims["height"] / 2) * Cylinder(max(dims["head"], dims.get("flange", 0)) / 2, dims["height"])
    # Each individual opening needs nearby material. Otherwise a cutter
    # entirely outside the model would incorrectly pass a zero-volume check.
    results["cut clear"] = True
    results["seat proximity"] = True
    if head:
        results["head clear"] = True
    if (
        entry["profile"] in ("pilot", "flanged")
        or family.startswith(("bearing.", "magnet.", "nut."))
        and entry["profile"] in ("hex", "square", "round", "box")
    ):
        results["seat depth"] = depth >= dims.get("width", dims.get("length"))
    for index, point in enumerate(points, 1):
        frame = Plane(origin=point, z_dir=axis, x_dir=x_dir)
        seat = frame.location
        if radial and max_gap is not None:
            for i in range(8):
                angle = i * math.pi / 4
                probe = frame.from_local_coords(
                    (math.cos(angle) * probe_radius, math.sin(angle) * probe_radius, -depth / 2)
                )
                if not shape.is_inside(probe):
                    results["radial gap"] = False
                    print(f"[fit] {code} seat {index}: open wall or excess radial gap at {i*45} degrees")
                    break
        for solid in tool.solids():
            placed = seat * solid
            volume = overlap(shape, placed)
            if volume is None or volume > 1e-6:
                results["cut clear"] = False
                print(f"[fit] {code} seat {index}: overlap {volume} mm³")
            gap = shape_distance.distance(shape, placed)
            limit = max_gap if max_gap is not None else 0.5
            if not math.isfinite(gap) or gap > limit + 1e-6:
                results["seat proximity"] = False
                print(f"[fit] {code} seat {index}: nearest material {gap:.4g} mm, limit {limit:g}")
        if head:
            volume = overlap(shape, seat * cap)
            if volume is None or volume > 1e-6:
                results["head clear"] = False
    return results
