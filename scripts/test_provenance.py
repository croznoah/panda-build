"""Run with runtime/py/bin/python scripts/test_provenance.py.

Features inside a part: each step cached on its own, faces traced to the step that
made them, selectors by feature, the per-export feature map and the change report."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "runtime/lib"
sys.path.insert(0, str(LIB))


def run(cwd, source="model.py", env=None):
    env = {**os.environ, "PYTHONPATH": str(LIB), **(env or {})}
    r = subprocess.run([sys.executable, "-W", "ignore", source], cwd=cwd, env=env, capture_output=True, text=True, timeout=600)
    if r.returncode:
        raise AssertionError(f"{source} failed:\n{r.stdout}\n{r.stderr}")
    return r.stdout


def write(root, files):
    for name, text in files.items():
        path = Path(root, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip())


PROJECT = {
    "params.py": """
        # == Main ==
        PLATE_W = 60.0  # [mm] Plate width (40..120)
        PLATE_D = 40.0  # [mm] Plate depth (30..80)
        PLATE_T = 8.0  # [mm] Plate thickness (5..15)
        BOSS_D = 16.0  # [mm] Boss diameter (10..24)
        BOSS_H = 12.0  # [mm] Boss height (6..20)
        HOLE_D = 6.0  # [mm] Hole diameter (3..8)
        SEAM_R = 1.5  # [mm] Boss seam fillet (0.5..2.5)
        """,
    "parts/bracket.py": """
        from build123d import *
        from params import PLATE_W, PLATE_D, PLATE_T, BOSS_D, BOSS_H, HOLE_D, SEAM_R
        import panda


        def slot_cutter(length):
            return Box(length, 200, 4)


        @panda.feature
        def plate():
            \"\"\"Base plate.\"\"\"
            return Box(PLATE_W, PLATE_D, PLATE_T, align=(Align.CENTER, Align.CENTER, Align.MIN))


        @panda.feature
        def boss(shape):
            \"\"\"Round boss on top.\"\"\"
            return shape + Pos(0, 0, PLATE_T) * Cylinder(BOSS_D / 2, BOSS_H, align=(Align.CENTER, Align.CENTER, Align.MIN))


        @panda.feature
        def hole(shape):
            return shape - Cylinder(HOLE_D / 2, 200)


        @panda.feature
        def slot(shape):
            return shape - Pos(PLATE_W / 2 - 8, 0, PLATE_T / 2) * slot_cutter(6)


        @panda.feature
        def seam(shape):
            return panda.fillet(shape, panda.edges_between(shape, "boss", "plate"), SEAM_R)


        def build():
            return panda.chain(plate, boss, hole, slot, seam)
        """,
    "model.py": """
        import panda
        from build123d import Location

        shapes = panda.parts("bracket")
        panda.export(shapes["bracket"], "bracket", label="Bracket")
        panda.export(shapes["bracket"].moved(Location((100, 0, 0))), "bracket_2", label="Bracket")
        """,
}


class Features(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.dir = self.tmp.name
        write(self.dir, PROJECT)

    def tearDown(self):
        self.tmp.cleanup()

    def features(self, name="bracket"):
        with open(Path(self.dir, "out/features", f"{name}.json")) as f:
            return json.load(f)

    def edit(self, path, old, new):
        p = Path(self.dir, path)
        text = p.read_text()
        self.assertIn(old, text)
        p.write_text(text.replace(old, new))

    def test_trace_and_faces(self):
        run(self.dir)
        info = self.features()
        self.assertEqual([f["name"] for f in info["features"]], ["plate", "boss", "hole", "slot", "seam"])
        self.assertEqual(info["file"], "parts/bracket.py")
        by = {f["name"]: f for f in info["features"]}
        self.assertEqual(by["plate"]["doc"], "Base plate.")
        self.assertEqual(by["boss"]["params"], ["BOSS_D", "BOSS_H", "PLATE_T"])
        # slot() calls the slot_cutter helper; seam reads SEAM_R only.
        self.assertEqual(by["seam"]["params"], ["SEAM_R"])
        self.assertGreater(by["seam"]["lines"][0], by["slot"]["lines"][1])
        counts = {}
        for owner in info["faces"].values():
            counts[owner] = counts.get(owner, 0) + 1
        self.assertEqual(counts, {"plate": 6, "boss": 2, "hole": 1, "slot": 4, "seam": 1})
        # The moved copy maps its own (moved) faces to the same features.
        copy = self.features("bracket_2")
        self.assertEqual(sorted(copy["faces"].values()), sorted(info["faces"].values()))
        self.assertNotEqual(set(copy["faces"]), set(info["faces"]))

    def test_only_edited_feature_rebuilds(self):
        run(self.dir)
        self.edit("parts/bracket.py", "SEAM_R)\n", "SEAM_R * 0.5)\n")
        out = run(self.dir)
        self.assertIn("[features] bracket: plate, boss, hole, slot cached · seam rebuilt", out)
        steps = {f["name"]: f["cached"] for f in self.features()["features"]}
        self.assertEqual(steps, {"plate": True, "boss": True, "hole": True, "slot": True, "seam": False})

    def test_param_rebuilds_from_first_reader(self):
        run(self.dir)
        self.edit("params.py", "HOLE_D = 6.0", "HOLE_D = 5.0")
        out = run(self.dir)
        self.assertIn("plate, boss cached · hole, slot, seam rebuilt", out)

    def test_helper_change_rebuilds_its_user(self):
        run(self.dir)
        self.edit("parts/bracket.py", "Box(length, 200, 4)", "Box(length, 200, 5)")
        out = run(self.dir)
        self.assertIn("plate, boss, hole cached · slot, seam rebuilt", out)

    def test_adding_a_feature_keeps_the_rest(self):
        run(self.dir)
        self.edit("parts/bracket.py", "def build():", "@panda.feature\ndef chamfer_top(shape):\n    return shape\n\n\ndef build():")
        self.edit("parts/bracket.py", "slot, seam)", "slot, seam, chamfer_top)")
        out = run(self.dir)
        self.assertIn("plate, boss, hole, slot, seam cached · chamfer_top rebuilt", out)

    def test_cold_rebuild_matches(self):
        run(self.dir)
        first = self.features()["faces"]
        self.edit("parts/bracket.py", "SEAM_R)\n", "SEAM_R * 0.5)\n")
        run(self.dir)
        self.edit("parts/bracket.py", "SEAM_R * 0.5)\n", "SEAM_R)\n")
        run(self.dir)
        import shutil
        shutil.rmtree(Path(self.dir, ".cache"))
        run(self.dir)
        self.assertEqual(self.features()["faces"], first)

    def test_seam_follows_parameters(self):
        """edges_between finds the boss seam at both ends of the ranges."""
        for boss, plate in (("10.0", "5.0"), ("24.0", "15.0")):
            params = PROJECT["params.py"].replace("BOSS_D = 16.0", f"BOSS_D = {boss}").replace("PLATE_T = 8.0", f"PLATE_T = {plate}")
            write(self.dir, {"params.py": params})
            out = run(self.dir)
            self.assertNotIn("[warning]", out)
            self.assertIn("seam", self.features()["faces"].values())

    def test_selector_errors(self):
        self.edit("parts/bracket.py", '"boss", "plate"', '"bos", "plate"')
        with self.assertRaises(AssertionError) as ctx:
            run(self.dir)
        self.assertIn("no feature named 'bos'", str(ctx.exception))

    def test_flush_rib_seam_and_top_outline(self):
        """A rib flush with the plate top: kind="concave" keeps only the seam, and
        faces_of(..., facing=) picks the top outline."""
        write(self.dir, {"parts/bracket.py": """
            from build123d import *
            from params import PLATE_W, PLATE_D, PLATE_T
            import panda


            @panda.feature
            def plate():
                return Box(PLATE_W, PLATE_D, PLATE_T, align=(Align.CENTER, Align.CENTER, Align.MIN))


            @panda.feature
            def rib(shape):
                # Flush with the plate top, standing out from the -Y side.
                return shape + Pos(0, -PLATE_D / 2 - 5, 0) * Box(10, 10, PLATE_T, align=(Align.CENTER, Align.CENTER, Align.MIN))


            @panda.feature
            def seam(shape):
                every = panda.edges_between(shape, "rib", "plate")
                inside = panda.edges_between(shape, "rib", "plate", kind="concave")
                top = panda.faces_of(shape, "plate", facing=(0, 0, 1))
                print("[test]", len(every), len(inside), len(top), sorted(round(e.length, 1) for e in inside))
                return panda.fillet(shape, inside, 1)


            def build():
                return panda.chain(plate, rib, seam)
            """})
        out = run(self.dir)
        line = next(l for l in out.splitlines() if l.startswith("[test]"))
        every, inside, top, lengths = line.split(" ", 4)[1:]
        self.assertGreater(int(every), int(inside))
        self.assertEqual(int(inside), 2)  # the two vertical inside corners
        self.assertEqual(lengths, "[8.0, 8.0]")
        self.assertEqual(int(top), 1)  # the merged plate + rib top face
        self.assertNotIn("[warning]", out)

    def test_warnings_name_the_feature(self):
        self.edit("parts/bracket.py", "SEAM_R)\n", "40)\n")
        out = run(self.dir)
        self.assertRegex(out, r"\[warning\] bracket / seam: fillet")

    def test_plain_build_still_works(self):
        write(self.dir, {"parts/bracket.py": """
            from build123d import *
            from params import PLATE_W
            def build():
                return Box(PLATE_W, 10, 10)
            """})
        run(self.dir)
        self.assertFalse(Path(self.dir, "out/features/bracket.json").exists())


class Changes(unittest.TestCase):
    """The change report names what an edit changed, and nothing else."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.dir = self.tmp.name
        write(self.dir, PROJECT)
        self.first = run(self.dir)

    def tearDown(self):
        self.tmp.cleanup()

    def report(self):
        with open(Path(self.dir, "out/changes.json")) as f:
            return json.load(f)["since_last_run"]

    def test_first_run_has_no_report(self):
        self.assertNotIn("[changes]", self.first)

    def test_rerun_unchanged(self):
        out = run(self.dir)
        self.assertIn("[changes] bracket: unchanged", out)

    def test_edit_names_one_feature(self):
        p = Path(self.dir, "parts/bracket.py")
        p.write_text(p.read_text().replace("SEAM_R)\n", "SEAM_R * 0.5)\n"))
        out = run(self.dir)
        self.assertIn("[changes] bracket: seam: 1 face moved", out)
        r = self.report()["bracket"]
        self.assertEqual(list(r["features"]), ["seam"])

    def test_param_change(self):
        p = Path(self.dir, "params.py")
        p.write_text(p.read_text().replace("BOSS_H = 12.0", "BOSS_H = 14.0"))
        run(self.dir)
        r = self.report()["bracket"]
        self.assertEqual(r["status"], "changed")
        self.assertEqual(r["size_mm"], [0, 0, 2.0])
        self.assertEqual(set(r["features"]), {"boss"})

    def test_refactor_is_no_geometry_change(self):
        p = Path(self.dir, "parts/bracket.py")
        # Merge hole and slot into one feature: same solid, faces regrouped.
        text = p.read_text().replace("@panda.feature\ndef slot(shape):\n    return shape", "def slot(shape):\n    return shape")
        text = text.replace("return shape - Cylinder(HOLE_D / 2, 200)", "return slot(shape - Cylinder(HOLE_D / 2, 200))")
        text = text.replace("hole, slot, seam)", "hole, seam)")
        p.write_text(text)
        out = run(self.dir)
        self.assertIn("[changes] bracket: rebuilt, no geometry change (faces regrouped into features)", out)

    def test_failed_run_keeps_last_good(self):
        """A run that crashes after exporting changed parts is not what the next run compares with."""
        p, q = Path(self.dir, "model.py"), Path(self.dir, "params.py")
        good, params = p.read_text(), q.read_text()
        q.write_text(params.replace("BOSS_H = 12.0", "BOSS_H = 14.0"))
        p.write_text(good + "raise RuntimeError('boom')\n")
        with self.assertRaises(AssertionError):
            run(self.dir)
        p.write_text(good)
        q.write_text(params)
        self.assertIn("[changes] bracket: unchanged", run(self.dir))


class TurnAndChecks(unittest.TestCase):
    """Later runs in a turn also report the total change since the request, and
    every report includes the checks whose values moved."""

    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.dir = self.tmp.name
        write(self.dir, {**PROJECT, "model.py": textwrap.dedent(PROJECT["model.py"]) + textwrap.dedent("""
            from params import BOSS_H, PLATE_T
            panda.requirement("Boss top height", PLATE_T + BOSS_H, "<=", 21, "mm")
            """)})
        run(self.dir)

    def tearDown(self):
        self.tmp.cleanup()

    def start_turn(self):
        """What src/main/agent.js does when a turn starts."""
        import shutil
        Path(self.dir, ".panda").mkdir(exist_ok=True)
        shutil.copyfile(Path(self.dir, ".cache/last_run.json"), Path(self.dir, ".panda/turn_base.json"))

    def set_param(self, old, new):
        p = Path(self.dir, "params.py")
        p.write_text(p.read_text().replace(old, new))

    def test_since_request_and_checks(self):
        self.start_turn()
        self.set_param("BOSS_H = 12.0", "BOSS_H = 14.0")
        first = run(self.dir)
        self.assertIn("[changes] checks: Boss top height: 20.0 -> 22.0 mm (now FAIL)", first)
        self.assertNotIn("[since your request]", first)  # the first run of a turn is the same comparison
        self.set_param("HOLE_D = 6.0", "HOLE_D = 5.0")
        second = run(self.dir)
        self.assertIn("[changes] bracket: hole: 1 face moved", second)
        self.assertRegex(second, r"\[since your request\] bracket: (boss|hole)")
        self.assertIn("[since your request] checks: Boss top height: 20.0 -> 22.0 mm (now FAIL)", second)
        with open(Path(self.dir, "out/changes.json")) as f:
            report = json.load(f)
        self.assertEqual(set(report["since_request"]["bracket"]["features"]), {"boss", "hole"})

    def test_back_to_start_says_no_change(self):
        self.start_turn()
        self.set_param("BOSS_H = 12.0", "BOSS_H = 14.0")
        run(self.dir)
        self.set_param("BOSS_H = 14.0", "BOSS_H = 12.0")
        out = run(self.dir)
        self.assertIn("[since your request] no geometry change", out)


PATTERN = """
    from build123d import *
    from params import PLATE_W, PLATE_D, PLATE_T, BOSS_D, BOSS_H, HOLE_D
    import panda


    @panda.feature
    def plate():
        return Box(PLATE_W, PLATE_D, PLATE_T, align=(Align.CENTER, Align.CENTER, Align.MIN))


    @panda.feature
    def holes(shape):
        \"\"\"Four corner holes.\"\"\"
        for i, (x, y) in enumerate([(-20, -12), (20, -12), (-20, 12), (20, 12)]):
            shape -= panda.tag(Pos(x, y, 0) * Cylinder(HOLE_D / 2, 50), f"hole_{i + 1}")
        return shape


    @panda.feature
    def boss(shape):
        return shape + Pos(-10, 0, PLATE_T) * Box(BOSS_D / 2, BOSS_D / 2, BOSS_H, align=(Align.CENTER, Align.CENTER, Align.MIN))


    @panda.feature
    def mirror_boss(shape):
        return shape + mirror(shape, about=Plane.YZ)


    @panda.feature
    def tagged(shape):
        n = len(panda.faces_of(shape, "holes", tag="hole_3"))
        print("[test] hole_3 faces", n)
        return shape


    def build():
        return panda.chain(plate, holes, boss, mirror_boss, tagged)
    """


class TagsAndCopies(unittest.TestCase):
    def test_tags_copies_and_feature_highlight(self):
        from contextlib import chdir

        with TemporaryDirectory() as d:
            write(d, {**PROJECT, "parts/bracket.py": PATTERN})
            out = run(d)
            self.assertIn("[test] hole_3 faces 1", out)
            with chdir(d):
                import importlib
                import pick
                importlib.reload(pick)
                hole = pick.pick("bracket", [-20 + HOLE_R, 12, 4], 0.01)
                self.assertIn('made by feature "holes"', hole["description"])
                self.assertIn('the piece tagged "hole_3"', hole["description"])
                copy = pick.pick("bracket", [10 + 4, 0, 14], 0.01)
                self.assertEqual(copy["features"], ["mirror_boss"])
                self.assertIn('a copy of faces made by feature "boss"', copy["description"])
                original = pick.pick("bracket", [-10 - 4, 0, 14], 0.01)
                self.assertEqual(original["features"], ["boss"])
                whole = pick.feature_faces("bracket", "holes")
                self.assertEqual(whole["kind"], "feature")
                self.assertIn("4 faces", whole["description"])
                self.assertGreater(len(whole["highlight"]["triangles"]), 12)
            with open(Path(d, "out/design_map.md")) as f:
                m = f.read()
            self.assertIn("## Who uses each parameter", m)
            self.assertRegex(m, r"- PLATE_T: bracket/plate, bracket/boss")


HOLE_R = 3.0


class State(unittest.TestCase):
    def test_state_loads_a_feature_for_scripts(self):
        with TemporaryDirectory() as d:
            write(d, PROJECT)
            run(d)
            Path(d, "probe.py").write_text(textwrap.dedent("""
                import panda
                s = panda.state("bracket", upto="boss")
                print("[probe] seam edges", len(panda.edges_between(s, "boss", "plate", kind="concave")))
                try:
                    panda.faces_of(s, "hole")
                except ValueError as e:
                    print("[probe] later", e)
                try:
                    panda.state("bracket", upto="nope")
                except ValueError as e:
                    print("[probe] error", e)
                """))
            out = run(d, "probe.py")
            self.assertIn("[probe] seam edges 1", out)
            self.assertIn("Features so far: boss, plate", out)  # the hole comes after the boss
            self.assertIn("no feature 'nope'", out)

    def test_each_loaded_state_keeps_its_own_features(self):
        with TemporaryDirectory() as d:
            write(d, PROJECT)
            run(d)
            Path(d, "probe.py").write_text(textwrap.dedent("""
                import panda
                early = panda.state("bracket", upto="boss")
                full = panda.state("bracket")
                print("[probe] full hole faces", len(panda.faces_of(full, "hole")))
                print("[probe] early seam edges", len(panda.edges_between(early, "boss", "plate", kind="concave")))
                try:
                    panda.faces_of(early, "hole")
                except ValueError as e:
                    print("[probe] early", e)
                print("[probe] full hole faces again", len(panda.faces_of(full, "hole")))
                """))
            out = run(d, "probe.py")
            self.assertRegex(out, r"\[probe\] full hole faces [1-9]")
            self.assertIn("[probe] early seam edges 1", out)
            self.assertIn("Features so far: boss, plate", out)
            self.assertRegex(out, r"\[probe\] full hole faces again [1-9]")

    def test_sharp_edges(self):
        import io
        from contextlib import redirect_stdout

        import panda
        from build123d import Box, Cylinder

        with redirect_stdout(io.StringIO()):
            box = Box(20, 20, 10)
            self.assertEqual(len(panda.sharp_edges(box)), 12)
            self.assertEqual(len(panda.sharp_edges(box, kind="concave")), 0)
            rounded = panda.fillet(box, box.edges(), 2)
            self.assertEqual(len(panda.sharp_edges(rounded)), 0)
            self.assertEqual(len(panda.sharp_edges(Cylinder(5, 10))), 2)  # the seam is not a corner
        with TemporaryDirectory() as d:
            write(d, PROJECT)
            run(d)
            Path(d, "probe.py").write_text(textwrap.dedent("""
                import panda
                s = panda.state("bracket")
                every = panda.sharp_edges(s)
                kept = panda.sharp_edges(s, exclude="hole")
                hole = set(map(hash, panda.edges_of(s, "hole")))
                print("[probe] fewer", 0 < len(kept) < len(every))
                print("[probe] hole edges left", sum(hash(e) in hole for e in kept))
                """))
            out = run(d, "probe.py")
            self.assertIn("[probe] fewer True", out)
            self.assertIn("[probe] hole edges left 0", out)


class ChangesView(unittest.TestCase):
    """pick.changes(): what the model view's Changes tool shows."""

    def test_changes_reply(self):
        import shutil
        from contextlib import chdir

        with TemporaryDirectory() as d:
            write(d, PROJECT)
            run(d)
            Path(d, ".panda").mkdir()
            shutil.copyfile(Path(d, ".cache/last_run.json"), Path(d, ".panda/turn_base.json"))
            p = Path(d, "params.py")
            p.write_text(p.read_text().replace("SEAM_R = 1.5", "SEAM_R = 2.5"))
            run(d)
            with chdir(d):
                import importlib
                import pick
                importlib.reload(pick)
                reply = pick.changes()
            self.assertEqual(reply["label"], "since your request")
            by = {c["part"]: c for c in reply["parts"]}
            self.assertEqual(by["bracket"]["status"], "changed")
            self.assertIn("seam: 1 face moved", by["bracket"]["summary"])
            self.assertGreater(len(by["bracket"]["highlight"]["triangles"]), 6)
            # The panel's own rebuild drops the request baseline (src/main/main.js).
            Path(d, ".panda/turn_base.json").unlink()
            p.write_text(p.read_text().replace("SEAM_R = 2.5", "SEAM_R = 2.0"))
            run(d)
            with chdir(d):
                reply = pick.changes()
            self.assertEqual(reply["label"], "since the previous build")

    def test_shared_surface_gets_no_tag(self):
        import provenance
        from build123d import Align, Box, Pos

        provenance._owners, provenance._pending_tags = {}, {}
        try:
            # Two ribs whose side faces lie on the same planes, one rib alone.
            a = provenance.tag(Pos(-20, 0, 0) * Box(4, 4, 4), "left")
            provenance.tag(Pos(20, 0, 0) * Box(4, 4, 4), "right")
            provenance.tag(Pos(0, 30, 0) * Box(4, 4, 4, align=(Align.CENTER, Align.CENTER, Align.CENTER)), "alone")
            tags = provenance._pending_tags
            x_end = provenance.fingerprint(max(a.faces(), key=lambda f: f.center().X))
            y_side = provenance.fingerprint(max(a.faces(), key=lambda f: f.center().Y))
            self.assertEqual(tags[x_end], "left")  # its own plane
            self.assertIsNone(tags[y_side])  # shared with the right rib
            self.assertEqual(sum(v == "alone" for v in tags.values()), 4)  # its sides; its top and bottom share planes with the ribs
        finally:
            provenance._owners, provenance._pending_tags = None, {}


class Nearest(unittest.TestCase):
    def test_ambiguous_click_is_unnamed(self):
        import provenance as p
        keys = {"cyl|3.0|0.0|0.0|1.0|0.0|0.0|0.0": "a", "cyl|3.01|0.0|0.0|1.0|0.0|0.0|0.0": "b"}
        self.assertEqual(p.lookup("cyl|3.0|0.0|0.0|1.0|0.0|0.0|0.0", keys), "a")  # exact
        self.assertIsNone(p.lookup("cyl|3.005|0.0|0.0|1.0|0.0|0.0|0.0", keys))  # halfway: could be either
        self.assertEqual(p.lookup("cyl|3.001|0.0|0.0|1.0|0.0|0.0|0.0", keys), "a")  # clearly closest
        self.assertIsNone(p.lookup("cyl|3.5|0.0|0.0|1.0|0.0|0.0|0.0", keys))  # too far


class Picks(unittest.TestCase):
    """A click on the exported STEP names the feature and its lines."""

    def test_pick_names_feature(self):
        from contextlib import chdir

        with TemporaryDirectory() as d:
            write(d, PROJECT)
            run(d)
            with chdir(d):
                import pick

                top = pick.pick("bracket", [6, 0, 20], 0.05)
                self.assertEqual(top["features"], ["boss"])
                self.assertRegex(top["description"], r'made by feature "boss" \(parts/bracket.py:\d+-\d+\), driven by BOSS_D, BOSS_H, PLATE_T')
                rim = pick.pick("bracket", [9.5, 0, 8], 0.3)
                self.assertEqual(rim["kind"], "edge")
                self.assertEqual(sorted(rim["features"]), ["plate", "seam"])
                self.assertIn("meets feature", rim["description"])
                # The moved copy answers the same way.
                copy = pick.pick("bracket_2", [106, 0, 20], 0.05)
                self.assertEqual(copy["features"], ["boss"])


class Fingerprints(unittest.TestCase):
    def test_faces_traced_through_booleans_and_sweeps(self):
        from build123d import Align, Box, Circle, Cylinder, Plane, Pos, Spline, sweep
        import provenance as p

        owners = {}

        def step(name, shape):
            for f in shape.faces():
                owners.setdefault(p.fingerprint(f), name)
            return shape

        body = step("body", Box(60, 40, 10, align=(Align.CENTER, Align.CENTER, Align.MIN)))
        s = step("boss", body + Pos(0, 0, 10) * Cylinder(8, 12, align=(Align.CENTER, Align.CENTER, Align.MIN)))
        s = step("hole", s - Cylinder(4, 40))
        path = Spline((-25, 0, 10), (-20, 10, 14), (-15, 15, 10))
        s = step("rib", s + sweep(Plane(origin=path @ 0, z_dir=path % 0) * Circle(1.5), path=path))
        s = step("cut", s - Pos(-20, 10, 14) * Box(3, 3, 3))
        got = {owners.get(p.fingerprint(f), "?") for f in s.faces()}
        self.assertNotIn("?", got)
        self.assertTrue({"body", "boss", "hole", "rib", "cut"} <= got)


if __name__ == "__main__":
    unittest.main()
