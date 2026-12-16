"""Named dimensions in mm. Sources apply only to the fields listed here.
Where a mount requires a design choice the ID includes that dimension.
"""

# Nominal height and maximum wrench flats. https://www.fasteners.eu/standards/iso/4017/
HEX_HEAD = {
    1.6: (1.1, 3.2),
    2: (1.4, 4),
    2.5: (1.7, 5),
    3: (2, 5.5),
    4: (2.8, 7),
    5: (3.5, 8),
    6: (4, 10),
    8: (5.3, 13),
    10: (6.4, 16),
    12: (7.5, 18),
    16: (10, 24),
    20: (12.5, 30),
    24: (15, 36),
}
# Maximum flats, height. https://www.fasteners.eu/standards/iso/4035/
THIN = {1.6: (3.2, 1), 2: (4, 1.2), 2.5: (5, 1.6), 3: (5.5, 1.8), 4: (7, 2.2), 5: (8, 2.7), 6: (10, 3.2), 8: (13, 4)}
# Maximum flats, height. https://www.fasteners.eu/de/standards/din/985/
LOCK = {
    3: (5.5, 4),
    4: (7, 5),
    5: (8, 5),
    6: (10, 6),
    8: (13, 8),
    10: (17, 10),
    12: (19, 12),
    14: (22, 14),
    16: (24, 16),
    20: (30, 20),
    24: (36, 24),
}
# ID, OD, thickness. https://www.fasteners.eu/standards/iso/7093/
LARGE = {
    2.5: (2.7, 8, 0.8),
    3: (3.2, 9, 0.8),
    4: (4.3, 12, 1),
    5: (5.3, 15, 1.2),
    6: (6.4, 18, 1.6),
    8: (8.4, 24, 2),
    10: (10.5, 30, 2.5),
    12: (13, 37, 3),
    14: (15, 44, 3),
    16: (17, 50, 3),
    20: (22, 60, 4),
    24: (26, 72, 5),
}

# Named IDs use the same geometry and validation as explicit sizes.
# Values: dimensional ID suffix, additional measured fields, source drawing.
PRESETS = {
    # 3.4 mm is the mating plate's M3 normal clearance. The motor has tapped M3 holes.
    "electric.stepper.SY42STH47-1206A": (
        "42.3x47x5x24x22x2x31x3.4",
        dict(mount_thread=3, thread_depth_min=4.5),
        "https://www.pololu.com/file/0J685/SY42STH47-1206A.pdf",
    ),
    # Case and mounting ears. Shaft is the manufacturer's nominal spline OD.
    "electric.servo.HD-1900A": (
        "22.9x12x23.2x4.82",
        dict(spacing=28, ears=32.5, seat=16.3, overall=31.7),
        "https://www.pololu.com/file/0J321/HD-1900A.pdf",
    ),
    "bearing.thrust.51100": (
        "10x24x9",
        {},
        "https://www.skf.com/uk/products/rolling-bearings/ball-bearings/thrust-ball-bearings/productid-51100",
    ),
}

# Inch 1960 series socket heads: max diameter, max height, nominal key.
# Unbrako Engineering Guide p. 8 https://unbrako.com/images/downloads/engguide.pdf
INCH_HEAD = {
    "#2": (0.140, 0.086, 0.078),
    "#4": (0.183, 0.112, 0.094),
    "#6": (0.226, 0.138, 0.109),
    "#8": (0.270, 0.164, 0.141),
    "#10": (0.312, 0.190, 0.156),
    "1/4": (0.375, 0.250, 0.188),
    "5/16": (0.469, 0.312, 0.250),
    "3/8": (0.562, 0.375, 0.312),
    "7/16": (0.656, 0.437, 0.375),
    "1/2": (0.750, 0.500, 0.375),
}
PRESETS["electric.fan.NF-A4x10-FLX"] = (
    "40x10x32x4.3",
    dict(padded_depth=12, spacing_tolerance=0.3, hole_tolerance=0.1),
    "https://cdn.noctua.at/media/26bc7ca5/Noctua%20NF-A4x10%20FLX%20Specification.pdf",
)
# Equal leaves, type B, cylindrical-head screw holes.
for side, pin, hole, spacing, sheet in [
    (30, 3, 3.2, 18, 1.5),
    (40, 4, 4.2, 25, 2),
    (50, 6, 5.2, 30, 2),
    (60, 6, 5.2, 36, 2),
]:
    PRESETS[f"frame.hinge.GN136-ST-{side}-{side}-B"] = (
        f"{side}x{side}x{sheet}x{hole}",
        dict(pin=pin, pitch=spacing, spacing=spacing),
        "https://www.elesa.com/siteassets/PDF/PDF_EN/GN%20136.pdf",
    )
