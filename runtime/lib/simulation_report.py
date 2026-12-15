"""Portable Figtree report for the Simulation tab and Python skill."""

from io import BytesIO
from pathlib import Path
from textwrap import wrap

import matplotlib

matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.font_manager import FontProperties
from matplotlib.colors import Normalize, LinearSegmentedColormap
from matplotlib.cm import ScalarMappable
from mpl_toolkits.mplot3d.art3d import Poly3DCollection
import numpy as np


def render(result):
    from simulation import material

    matplotlib.rcParams.update({"pdf.fonttype": 42, "text.parse_math": False})
    study, geo = result["study"], result["geometry"]
    points = np.array(geo["points"]).reshape(-1, 3)
    tris = np.array(geo["triangles"]).reshape(-1, 3)
    colors = ["#2946bd", "#158dda", "#19bdad", "#e6ce42", "#f38234", "#cc3545"]
    stream = BytesIO()
    props = {}
    for style in ["Regular", "Bold"]:
        props[style] = FontProperties(fname=Path(__file__).parent / "fonts" / f"Figtree-{style}.ttf")
    with PdfPages(stream) as pdf:

        def page(title, subtitle):
            nonlocal fig
            fig = plt.figure(figsize=(8.27, 11.69))
            text(0.07, 0.94, "PANDA BUILD     /     SIMULATION", 10, True)
            text(0.93, 0.94, f"{pdf.get_pagecount() + 1:02}", 10, True, "right")
            text(0.07, 0.88, title[:48], 23, True)
            text(0.07, 0.847, subtitle[:95], 11)
            fig.add_artist(plt.Line2D([0.07, 0.93], [0.915, 0.915], color="#182233", lw=1))
            text(
                0.07, 0.04, "Engineering estimate   /   Verify assumptions, material data and mesh convergence.", 9
            )

        def text(x, y, label, size=10, bold=False, align="left"):
            fig.text(
                x,
                y,
                str(label),
                fontproperties=props["Bold" if bold else "Regular"],
                fontsize=size,
                ha=align,
                color="#182233",
            )

        def finish():
            pdf.savefig(fig, dpi=185)
            plt.close(fig)

        fig = None
        for field in result["fields"]:
            page(
                field["name"], f"{study['part']}    /    {study['type']}    /    {result['elements']:,} tetrahedra"
            )
            values = np.asarray(field["values"])
            cmap = LinearSegmentedColormap.from_list("panda", colors[::-1] if field.get("reverse") else colors)
            high = values.max()
            if field["name"] == "Safety factor":
                high = min(high, max(5, values.min() * 3))
            norm = Normalize(values.min(), max(high, values.min() + 1e-10))
            ax = fig.add_axes([0.04, 0.43, 0.92, 0.39], projection="3d")
            ax.set_proj_type("ortho")
            ax.set_axis_off()
            ax.set_box_aspect(np.ptp(points, axis=0), zoom=1.06)
            ax.auto_scale_xyz(*points.T)
            ax.view_init(25, -57)
            col = Poly3DCollection(
                points[tris],
                facecolors=cmap(norm(values[tris].mean(axis=1))),
                linewidth=0.12,
                edgecolors=cmap(norm(values[tris].mean(axis=1))),
                rasterized=True,
            )
            ax.add_collection3d(col)
            cb = fig.colorbar(
                ScalarMappable(norm=norm, cmap=cmap),
                cax=fig.add_axes([0.1, 0.425, 0.8, 0.015]),
                orientation="horizontal",
            )
            for tick in cb.ax.get_xticklabels():
                tick.set_fontproperties(props["Regular"])
            text(0.07, 0.37, f"Surface range   {values.min():.4g} – {values.max():.4g} {field['unit']}", 11, True)
            text(
                0.07,
                0.343,
                "Undeformed mesh   /   Color range capped" if high < values.max() else "Undeformed mesh",
            )
            for i, (name, value) in enumerate(list(result["metrics"].items())[:6]):
                x, y = 0.07 + (i % 2) * 0.45, 0.29 - 0.052 * (i // 2)
                text(x, y, name)
                text(x, y - 0.024, f"{value:.5g}", 14, True)
            for i, note in enumerate(result["notes"][:5]):
                text(0.07, 0.13 - 0.018 * i, note[:102], 9)
            finish()
        checks = result.get("checks", {})
        if checks.get("history"):
            page(
                "Mesh sensitivity",
                f"{study['part']}    /    Quadratic static    /    Target change up to {checks['tolerance']:g}%",
            )
            for n, label in enumerate(["Mesh", "Tetrahedra", "Travel (mm)", "Peak (MPa)"]):
                text(0.07 + n * 0.22, 0.77, label, 11, True)
            for i, row in enumerate(checks["history"]):
                for n, value in enumerate(
                    [row["mesh"], row["elements"], f"{row['displacement']:.6g}", f"{row['stress']:.6g}"]
                ):
                    text(0.07 + n * 0.22, 0.72 - 0.046 * i, value, 11)
            text(0.07, 0.52, "Maximum change between successive meshes", 12, True)
            for i, key in enumerate(["displacement", "stress"]):
                v = checks[key + "Change"]
                text(
                    0.07,
                    0.47 - i * 0.04,
                    f"{key.capitalize()}    {v:.3g}%    /    "
                    + ("Within target" if v <= checks["tolerance"] else "Review peak and refine"),
                    11,
                )
            for i, line in enumerate(
                wrap(checks.get("warning", "Mesh agreement alone cannot confirm the physical setup."), 78)
            ):
                text(0.07, 0.36 - 0.032 * i, line, 11)
            text(0.07, 0.23, "Equilibrium", 12, True)
            for i, (label, k) in enumerate(
                [("Reaction XYZ (N)", "reaction"), ("Moment about origin (N mm)", "moment")]
            ):
                text(0.07, 0.18 - 0.04 * i, label + "    /    " + "    ".join(f"{v:.5g}" for v in checks[k]), 11)
            finish()
        for key, title, xlabel in [
            ("response", "Amplitude (mm)", "Frequency (Hz)"),
            ("temperatures", "Peak temperature (°C)", "Time (s)"),
            ("impact", "Contact force (N)", "Time (s)"),
        ]:
            if checks.get(key):
                page(title, study["part"])
                series = np.asarray(checks[key])
                axis = fig.add_axes([0.16, 0.3, 0.74, 0.45])
                axis.plot(series[:, 0], series[:, -1], color=colors[0], marker="." if len(series) < 20 else None)
                axis.grid(alpha=0.2)
                axis.set_xlabel(xlabel, fontproperties=props["Regular"])
                for tick in axis.get_xticklabels() + axis.get_yticklabels():
                    tick.set_fontproperties(props["Regular"])
                finish()
        page("Study setup", f"{study['part']}    /    {study['type']}    /    STEP {study['revision'][:12]}")
        lines = [f"Resolution   {study.get('mesh', 'Balanced')}     •     {result['nodes']} corner nodes"]
        if "conductivity" in checks:
            lines.append(f"Conductivity   {checks['conductivity']} W/(m K)")
        if study.get("bodyMaterials"):
            for body, card in study["bodyMaterials"].items():
                m = material(dict(study, material=card))
                lines.append(
                    f"Body {body}   {m['name']}   E {m['E']:g} MPa   Poisson {m['nu']:g}   Strength {m['strength']:g} MPa"
                )
        elif study.get("material"):
            m = material(study)
            lines += [f"{m['name']}     •     Density {m['density']:g} g/cm³"]
            if not study.get("orthotropic"):
                lines += [
                    f"E {m['E']:g} MPa     •     Poisson ratio {m['nu']:g}     •     Strength {m['strength']:g} MPa"
                ]
            if "source" in m:
                lines.append(m["source"])
            for key in ("expansion", "specificHeat", "ultimate"):
                if key in m and key not in study and study["type"] in ("Thermoelastic", "Thermal", "Fatigue"):
                    lines.append(f"{key}    {m[key]}")
            if study.get("across"):
                lines.append("Across-layer strength reduction selected")
            if study["type"] == "Fatigue":
                lines.extend(f"{study['stress' + i]} MPa at {study['cycles' + i]} cycles" for i in "12")
        if study["type"] not in ("Motion", "Thermal"):
            lines.append("Quadratic elements" if study.get("order", 2) == 2 else "Linear elements")
        for key in (
            "parts",
            "refine",
            "filterRadius",
            "yieldMPa",
            "hardening",
            "orthotropic",
            "blocks",
            "ultimate",
            "reference",
            "specificHeat",
            "initial",
            "expansion",
            "increments",
            "frequencies",
            "damping",
            "modes",
            "torsion",
            "drag",
            "stiffness",
            "preserve",
        ):
            if key in study:
                lines.append(f"{key}   {study[key]}")
        if study.get("description"):
            lines.append(study["description"])
        for key, label in {
            "height": "Drop height (mm)",
            "dt": "Step (s)",
            "steps": "Steps",
            "pivot": "Pivot (mm)",
            "axis": "Axis",
            "gravity": "Gravity",
            "speed": "Initial rad/s",
            "seconds": "Duration (s)",
            "torque": "Torque (N mm)",
            "fraction": "Target volume fraction",
            "iterations": "Iterations",
        }.items():
            if key in study:
                lines.append(f"{label}   {study[key]}")
        if study.get("conditions"):
            lines.append("Boundary conditions")
        units = {
            "connector": "N/mm",
            "spring": "N/mm",
            "stop": "N/mm",
            "convection": "W/m²K",
            "force": "N",
            "pressure": "MPa",
            "torque": "N mm",
            "temperature": "°C",
            "heat": "W",
            "gravity": "9.80665 m/s²",
        }
        for bc in study.get("conditions", []) + study.get("thermal", []):
            face = next((f for f in geo["faces"] if f["id"] == bc.get("face")), None)
            detail = (
                f"Face {face['id']} at ({', '.join(f'{round(v, 5):g}' for v in face['center'])}) mm"
                if face
                else "Whole part"
            )
            lines.append(
                f"{detail}    /    {bc['kind']} {bc.get('axes', bc.get('axis', ''))} {bc.get('value', '')} {units.get(bc['kind'], '')}"
            )
            if bc["kind"] == "connector":
                lines.append(f"Paired with face {bc['other']}   /   Initial tension {bc.get('preload', 0)} N")
            if "ambient" in bc:
                lines.append(f"Ambient {bc['ambient']} °C")
            if "gap" in bc:
                lines.append(f"Gap {bc['gap']} mm")
        for i, force in enumerate(checks.get("connectors", [])):
            lines.append(f"Connector {i + 1}   {force:.5g} N")
        if "minQuality" in checks:
            lines.append(
                f"Minimum minSICN {checks['minQuality']:.4g}     •     {checks['poor']} elements below 0.1"
            )
        for key, title in [
            ("residual", "Relative residual"),
            ("forceError", "Force imbalance (N)"),
            ("contactForce", "Stop force (N)"),
            ("penetration", "Penetration (mm)"),
        ]:
            if key in checks:
                lines.append(f"{title}   {checks[key]:.4g}")
        for key, title in [
            ("peakAt", "Peak stress XYZ (mm)"),
            ("reaction", "Reaction (N)"),
            ("moment", "Moment about origin (N mm)"),
        ]:
            if key in checks:
                lines.append(title + "   " + " / ".join(f"{v:.5g}" for v in checks[key]))
        for name, value in list(result["metrics"].items())[6:]:
            lines.append(f"{name}   {value:.5g}")
        lines.append("Assumptions")
        lines.extend(result["notes"])
        y = 0.78
        for line in lines:
            for segment in wrap(line, 85):
                if y < 0.08:
                    finish()
                    page("Study setup", "Continued")
                    y = 0.78
                text(0.07, y, segment, 11, segment in ("Boundary conditions", "Assumptions"))
                y -= 0.031
        finish()
    return stream.getvalue()
