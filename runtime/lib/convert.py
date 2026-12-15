"""Neutral CAD format conversion: export the built parts and open other tools' files.

Export (from the STEP files the build writes to out/step):
  python -m convert export --fmt iges|brep|3mf|obj|ply|glb --parts a,b --colors #hex,#hex --out DIR --base NAME
Solids keep exact geometry (STEP, IGES, BREP). 3MF holds every part as its own object in one file
(slicers open it as a plate); glTF/GLB is one scene in metres (the glTF unit); OBJ and PLY are
meshes in millimetres, one file per part.

Import (an attached or opened file, into refs/):
  python -m convert import SRC
Solids (IGES, BREP, FreeCAD .FCStd) become STEP next to the original so load_step works on them;
meshes (3MF, OBJ, PLY, glTF/GLB, OFF) become STL. Prints one JSON line: kind (solid, mesh),
file (the converted path) and a short summary.

New design from files (the home page's Import):
  python -m convert design refs/a.step refs/b.stl
Loads each file as one or more parts, exports them like a model run and writes the
matching model.py. Prints one JSON line: ok, parts, skipped (file and reason).
"""

import argparse
import json
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

SOLID_IN = {".iges", ".igs", ".brep", ".brp", ".fcstd"}
MESH_IN = {".3mf", ".obj", ".ply", ".glb", ".gltf", ".off"}
EXPORTS = ("iges", "brep", "3mf", "obj", "ply", "glb")
TOLERANCE = 0.01  # mm chordal deviation for mesh exports
ANGULAR = 0.1  # rad


def _rgb(hex_color):
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _mesh(shape):
    """Triangles of a build123d shape (mm) as a trimesh."""
    import numpy as np
    import trimesh

    vertices, triangles = shape.tessellate(TOLERANCE, ANGULAR)
    v = np.array([(p.X, p.Y, p.Z) for p in vertices], float)
    return trimesh.Trimesh(v, np.array(triangles, int), process=True)


def export_parts(fmt, names, colors, out, base):
    from build123d import Color, Mesher, export_brep, import_step

    if fmt not in EXPORTS:
        raise ValueError(f"Unknown export format {fmt}. Use one of {', '.join(EXPORTS)}.")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    shapes = [import_step(f"out/step/{n}.step") for n in names]
    colors = (colors + ["#9aa4b1"] * len(names))[: len(names)]
    written = []
    if fmt == "iges":
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.IGESControl import IGESControl_Controller, IGESControl_Writer
        from OCP.Interface import Interface_Static

        IGESControl_Controller.Init_s()
        Interface_Static.SetCVal_s("write.iges.unit", "MM")
        for n, s in zip(names, shapes):
            writer = IGESControl_Writer("MM", 1)  # 1: faces as B-rep solids (type 186), not loose surfaces
            writer.AddShape(s.wrapped)
            writer.ComputeModel()
            path = out / f"{base}-{n}.igs"
            if not writer.Write(str(path)):
                raise ValueError(f"IGES export failed for {n}.")
            written.append(path)
    elif fmt == "brep":
        for n, s in zip(names, shapes):
            path = out / f"{base}-{n}.brep"
            export_brep(s, str(path))
            written.append(path)
    elif fmt == "3mf":
        path = out / f"{base}.3mf"
        mesher = Mesher()
        for n, s, c in zip(names, shapes, colors):
            r, g, b = _rgb(c)
            s.label, s.color = n, Color(r / 255, g / 255, b / 255)
            mesher.add_shape(s, linear_deflection=TOLERANCE, angular_deflection=ANGULAR, part_number=n)
        mesher.write(str(path))
        written.append(path)
    elif fmt in ("obj", "ply"):
        for n, s, c in zip(names, shapes, colors):
            m = _mesh(s)
            m.visual.face_colors = (*_rgb(c), 255)
            path = out / f"{base}-{n}.{fmt}"
            m.export(str(path))
            written.append(path)
    else:  # glb: one scene, metres
        import trimesh

        scene = trimesh.Scene()
        for n, s, c in zip(names, shapes, colors):
            m = _mesh(s)
            m.apply_scale(0.001)
            m.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
                baseColorFactor=[*_rgb(c), 255], metallicFactor=0.0, roughnessFactor=0.6))
            scene.add_geometry(m, node_name=n, geom_name=n)
        path = out / f"{base}.glb"
        scene.export(str(path))
        written.append(path)
    return [str(p) for p in written]


def _solid_from_iges(src):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.IGESControl import IGESControl_Reader

    reader = IGESControl_Reader()
    if reader.ReadFile(str(src)) != IFSelect_RetDone:
        raise ValueError("This IGES file could not be read.")
    reader.TransferRoots()
    shape = reader.OneShape()
    # IGES often carries loose trimmed surfaces: sew them so closed bodies become solids.
    sew = BRepBuilderAPI_Sewing(1e-3)
    sew.Add(shape)
    sew.Perform()
    return _solidify(sew.SewedShape())


def _solidify(shape):
    """Closed shells become solids; anything else stays as it is."""
    from build123d import Compound, Solid

    pieces = []
    found = False
    for shell in Compound(shape).shells():
        if shell.is_valid and shell.wrapped.Closed():
            solid = Solid(shell)
            if solid.is_valid and solid.volume < 0:
                solid = Solid(solid.wrapped.Reversed())
            if solid.is_valid:
                pieces.append(solid)
                found = True
                continue
        pieces.append(shell)
    return Compound(pieces).wrapped if found else shape


def _solid_from_fcstd(src):
    """FreeCAD documents are zip files with one BREP per object: keep the visible objects' shapes
    (in a PartDesign body the Body is visible and its features are hidden)."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepTools import BRepTools
    from OCP.TopoDS import TopoDS_Builder, TopoDS_Compound, TopoDS_Shape

    with zipfile.ZipFile(src) as z:
        doc = ET.fromstring(z.read("Document.xml"))
        visible = None
        if "GuiDocument.xml" in z.namelist():
            gui = ET.fromstring(z.read("GuiDocument.xml"))
            visible = set()
            for vp in gui.iter("ViewProvider"):
                for prop in vp.iter("Property"):
                    if prop.get("name") == "Visibility":
                        b = prop.find("Bool")
                        if b is not None and b.get("value") == "true":
                            visible.add(vp.get("name"))
        files = []
        for obj in doc.iter("Object"):
            name = obj.get("name")
            for prop in obj.iter("Property"):
                part = prop.find("Part")
                if prop.get("name") == "Shape" and part is not None and part.get("file"):
                    if visible is None or name in visible:
                        files.append(part.get("file"))
        if not files:
            raise ValueError("No visible solid shapes in this FreeCAD file. Show the body in FreeCAD, save, and try again, or export STEP from FreeCAD.")
        compound = TopoDS_Compound()
        builder = TopoDS_Builder()
        builder.MakeCompound(compound)
        tmp = Path(src).with_suffix(".extract")
        tmp.mkdir(exist_ok=True)
        try:
            for f in files:
                if f not in z.namelist():
                    continue
                path = tmp / Path(f).name
                path.write_bytes(z.read(f))
                shape = TopoDS_Shape()
                if BRepTools.Read_s(shape, str(path), BRep_Builder()) and not shape.IsNull():
                    builder.Add(compound, shape)
        finally:
            for p in tmp.glob("*"):
                p.unlink()
            tmp.rmdir()
    return compound


def _load_3mf(src):
    """3MF reader (zip of XML): meshes, components and build-item transforms, in the file's unit."""
    import numpy as np
    import trimesh

    scale = dict(micron=0.001, millimeter=1.0, centimeter=10.0, inch=25.4, foot=304.8, meter=1000.0)
    with zipfile.ZipFile(src) as z:
        name = next((n for n in z.namelist() if n.lower().endswith(".model") and "3d/" in n.lower()), None)
        if name is None:
            raise ValueError("This 3MF file has no 3D model inside.")
        root = ET.fromstring(z.read(name))
    ns = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""
    unit = scale.get(root.get("unit", "millimeter"), 1.0)

    def matrix(text):
        if not text:
            return np.eye(4)
        v = [float(x) for x in text.split()]
        m = np.eye(4)
        m[:3, :3] = np.array(v[:9]).reshape(3, 3).T
        m[:3, 3] = v[9:12]
        return m

    objects = {o.get("id"): o for o in root.iter(ns + "object")}

    def meshes(oid, transform, depth=0):
        o = objects.get(oid)
        if o is None or depth > 10:
            return []
        out = []
        mesh = o.find(ns + "mesh")
        if mesh is not None:
            v = np.array([[float(p.get(k)) for k in "xyz"] for p in mesh.iter(ns + "vertex")])
            f = np.array([[int(t.get(k)) for k in ("v1", "v2", "v3")] for t in mesh.iter(ns + "triangle")])
            if len(v) and len(f):
                m = trimesh.Trimesh(v, f, process=False)
                m.apply_transform(transform)
                out.append(m)
        for c in o.iter(ns + "component"):
            out += meshes(c.get("objectid"), transform @ matrix(c.get("transform")), depth + 1)
        return out

    parts = []
    build = root.find(ns + "build")
    items = list(build.iter(ns + "item")) if build is not None else [dict(objectid=k) for k in objects]
    for item in items:
        parts += meshes(item.get("objectid"), matrix(item.get("transform")))
    if not parts:
        raise ValueError("This 3MF file has no triangles.")
    mesh = trimesh.util.concatenate(parts)
    mesh.apply_scale(unit)
    return mesh


def read_mesh(src):
    """Any supported mesh file as one trimesh in millimetres."""
    import trimesh

    src = Path(src)
    ext = src.suffix.lower()
    mesh = _load_3mf(src) if ext == ".3mf" else trimesh.load(str(src), force="mesh")
    if ext in (".glb", ".gltf"):
        mesh.apply_scale(1000)  # glTF is in metres
    return mesh


def import_design(sources):
    """Build a design from other tools' files: every file becomes one or more parts,
    exported exactly as model.py (written alongside) would."""
    import panda

    blocks, parts, skipped, used, imported = [], [], [], set(), []
    for src in sources:
        path = Path(src)
        ext = path.suffix.lower()
        rel = path.as_posix()
        prefix = panda._part_name(path.stem)
        base, n = prefix, 2
        while prefix in used:
            prefix, n = f"{base}_{n}", n + 1
        label = path.stem.replace("_", " ").replace("-", " ").strip().capitalize()[:60] or prefix
        try:
            if ext in SOLID_IN:
                rel = Path(import_file(path)["file"]).as_posix()
                ext = ".step"
            if ext in (".step", ".stp"):
                found = panda.step_parts(rel, prefix=prefix)
                if not any(s.volume > 0 for _, _, s in found):
                    raise ValueError("no closed solid in it (surfaces only)")
                if len(found) == 1:
                    name, _, solid = found[0]
                    panda.export(solid, name, label=label)
                    blocks.append(f'{name} = load_step("{rel}")\nexport({name}, "{name}", label={json.dumps(label)})')
                else:
                    for name, part_label, solid in found:
                        panda.export(solid, name, label=part_label)
                    blocks.append(f'for name, label, solid in step_parts("{rel}", prefix="{prefix}"):\n    export(solid, name, label=label)')
                used.update(name for name, _, _ in found)
                parts += [name for name, _, _ in found]
            elif ext == ".stl" or ext in MESH_IN:
                shape = panda.load_mesh(rel)
                panda.export(shape, prefix, label=label)
                blocks.append(f'{prefix} = load_mesh("{rel}")\nexport({prefix}, "{prefix}", label={json.dumps(label)})')
                used.add(prefix)
                parts.append(prefix)
            else:
                raise ValueError(f"{ext} files are not 3D models")
            imported.append(path.name)
        except Exception as error:
            reason = str(error).removeprefix(f"{path.name}: ")
            skipped.append(dict(file=path.name, reason=reason[:200]))
    if blocks:
        names = ", ".join(imported)
        model = (
            f'"""Imported from {names}.\n\nEach file is loaded unchanged. Edit here or ask Panda to build on it."""\n'
            "from build123d import *\n"
            "from panda import export, load_mesh, load_step, step_parts\n\n"
            + "\n\n".join(blocks) + "\n"
        )
        Path("model.py").write_text(model)
    return dict(ok=bool(parts), parts=parts, files=imported, skipped=skipped)


def import_file(src):
    from build123d import Compound, Shape, export_step, import_brep

    src = Path(src)
    ext = src.suffix.lower()
    if ext in SOLID_IN:
        if ext in (".iges", ".igs"):
            shape = Compound(_solid_from_iges(src))
        elif ext in (".brep", ".brp"):
            shape = import_brep(str(src))
        else:
            shape = Compound(_solid_from_fcstd(src))
        target = src.with_suffix(".step")
        if target.exists():
            target = src.with_name(src.stem + "-converted.step")
        export_step(shape, str(target))
        solids = len(shape.solids())
        faces = len(shape.faces())
        bb = shape.bounding_box()
        summary = (f"{solids} solid{'s' if solids != 1 else ''}, {faces} faces, "
                   f"{bb.size.X:.1f} x {bb.size.Y:.1f} x {bb.size.Z:.1f} mm")
        if not solids:
            summary += " (surfaces only: no closed solid, so it can be measured but not combined or simulated)"
        return dict(kind="solid", file=str(target), summary=summary)
    if ext in MESH_IN:
        import trimesh

        mesh = read_mesh(src)
        target = src.with_suffix(".stl")
        if target.exists():
            target = src.with_name(src.stem + "-converted.stl")
        mesh.export(str(target))
        e = mesh.extents
        summary = f"mesh, {len(mesh.faces)} triangles, {e[0]:.1f} x {e[1]:.1f} x {e[2]:.1f} mm" + ("" if mesh.is_watertight else ", not watertight")
        return dict(kind="mesh", file=str(target), summary=summary)
    raise ValueError(f"{ext} files are not converted here.")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="convert")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ex = sub.add_parser("export")
    ex.add_argument("--fmt", required=True)
    ex.add_argument("--parts", required=True)
    ex.add_argument("--colors", default="")
    ex.add_argument("--out", required=True)
    ex.add_argument("--base", default="panda")
    im = sub.add_parser("import")
    im.add_argument("src")
    de = sub.add_parser("design")
    de.add_argument("src", nargs="+")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "export":
            files = export_parts(a.fmt, [p for p in a.parts.split(",") if p], [c for c in a.colors.split(",") if c], a.out, a.base)
            print(json.dumps(dict(ok=True, files=files)))
        elif a.cmd == "design":
            result = import_design(a.src)
            print(json.dumps(result))
            if not result["ok"]:
                sys.exit(1)
        else:
            print(json.dumps(dict(ok=True, **import_file(a.src))))
    except Exception as error:  # reported to the app as one line
        print(json.dumps(dict(ok=False, error=str(error))))
        sys.exit(1)


if __name__ == "__main__":
    main()
