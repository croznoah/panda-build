"""Run with runtime/py/bin/python scripts/test_simulation.py after runtime setup."""

from contextlib import chdir
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import pymupdf
from build123d import Align, Box, Cylinder, export_step

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/lib"))
import simulation as sim
import sim_reference


class SimulationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = TemporaryDirectory()
        cls.addClassCleanup(cls.directory.cleanup)
        cls.enterClassContext(chdir(cls.directory.name))
        Path("out/step").mkdir(parents=True)
        export_step(Box(100, 12, 10), "out/step/beam.step")
        cls.m = sim.Mesh("beam")
        cls.root = min(cls.m.faces, key=lambda f: f["center"][0])["id"]
        cls.tip = max(cls.m.faces, key=lambda f: f["center"][0])["id"]
        cls.fixed = dict(kind="fixed", face=cls.root)
        cls.force = dict(kind="force", face=cls.tip, axis="-Z", value=100)

    def study(self, kind="Static", **kwargs):
        return dict(
            part="beam",
            revision=self.m.revision,
            material="AL6061",
            type=kind,
            conditions=[self.fixed, self.force],
        ) | kwargs

    def solve(self, study):
        return sim.mechanics(self.m, study, sim.material(study))

    def test_cantilever(self):
        fields, values = self.solve(self.study())
        I = 12 * 10**3 / 12
        expected = 100 * 100**3 / (3 * 68900 * I)
        self.assertAlmostEqual(values["Displacement mm"] / expected, 1, delta=0.04)
        self.assertAlmostEqual(values["Mass g"], 32.4, places=5)
        self.assertEqual(len(fields), 3)
        self.assertAlmostEqual(values["Peak stress MPa"] * values["Min strength ratio"], 276)

    def test_attached_mass(self):
        # 100 g on the tip face: beam theory with the 0.236 effective beam mass.
        tip_mass = dict(kind="mass", face=self.tip, value=100)
        _, modal = self.solve(self.study("Modal", conditions=[self.fixed, tip_mass], modes=2))
        k = 3 * 68900 * (12 * 10**3 / 12) / 100**3
        expected = np.sqrt(k / ((100 + 0.236 * 32.4) * 1e-6)) / (2 * np.pi)
        self.assertAlmostEqual(modal["Mode 1 Hz"] / expected, 1, delta=0.04)
        # 1 kg hanging 50 mm beyond the tip: its weight and moment reach the beam through the face.
        offset = dict(kind="mass", face=self.tip, value=1000, center=[100, 0, 0])
        _, static = self.solve(self.study(conditions=[self.fixed, offset, dict(kind="gravity", axis="-Z")]))
        P, EI = 9.80665, 68900 * 1000
        expected = P * 100**3 / (3 * EI) + P * 50 * 100**2 / (2 * EI) + 0.0324 * 9.80665 * 100**3 / (8 * EI)
        self.assertAlmostEqual(static["Displacement mm"] / expected, 1, delta=0.04)
        with self.assertRaisesRegex(ValueError, "gravity"):
            self.solve(self.study(conditions=[self.fixed, offset]))

    def test_scale_model(self):
        # A 1:10 model solved at scale=10 matches the full-size beam.
        export_step(Box(10, 1.2, 1), "out/step/small.step")
        m = sim.Mesh("small", scale=10)
        root = min(m.faces, key=lambda f: f["center"][0])["id"]
        tip = max(m.faces, key=lambda f: f["center"][0])["id"]
        study = self.study(part="small", conditions=[dict(kind="fixed", face=root), dict(kind="force", face=tip, axis="-Z", value=100)])
        _, small = sim.mechanics(m, study, sim.material(study))
        _, full = self.solve(self.study())
        self.assertAlmostEqual(small["Displacement mm"] / full["Displacement mm"], 1, delta=0.01)
        self.assertAlmostEqual(small["Mass g"], 32.4, places=3)
        self.assertEqual(m.checks["scale"], 10)

    def test_pressure_and_torque(self):
        pressure = dict(kind="pressure", face=self.tip, value=1)
        fields, _ = self.solve(self.study(conditions=[self.fixed, pressure]))
        x = np.array(fields[0]["vector"]).reshape(-1, 3)[:, 0]
        self.assertAlmostEqual(x.min() / (-100 / 68900), 1, delta=0.04)
        moment = dict(kind="torque", face=self.tip, axis="+X", value=120)
        _, result = self.solve(self.study(conditions=[self.fixed, moment]))
        self.assertGreater(result["Displacement mm"], 0)

    def test_gravity(self):
        _, metrics = self.solve(self.study(conditions=[self.fixed, dict(kind="gravity", axis="-Z")]))
        expected = 0.0324 * 9.80665 * 100**3 / (8 * 68900 * 1000)
        self.assertAlmostEqual(metrics["Displacement mm"] / expected, 1, delta=0.04)

    def test_unrestrained(self):
        for fixture in [[], [dict(kind="support", axes="XY", face=self.root)]]:
            with self.assertRaisesRegex(ValueError, "rigid motion"):
                self.solve(self.study(conditions=fixture + [self.force]))

    def test_modal_and_buckling(self):
        _, metrics = self.solve(self.study("Modal", conditions=[self.fixed]))
        expected = 1.8751**2 * np.sqrt(68900 * 1000 / (120 * 2.7e-9 * 100**4)) / (2 * np.pi)
        self.assertAlmostEqual(metrics["Mode 1 Hz"] / expected, 1, delta=0.04)
        _, metrics = self.solve(self.study("Buckling", conditions=[self.fixed, dict(self.force, axis="-X")]))
        euler = np.pi**2 * 68900 * 1000 / 200**2
        self.assertAlmostEqual(metrics["Buckling factor"] * 100 / euler, 1, delta=0.05)

    def test_thermal(self):
        study = self.study(
            "Thermal",
            conductivity=100,
            conditions=[
                dict(kind="temperature", face=self.root, value=20),
                dict(kind="heat", face=self.tip, value=10),
            ],
        )
        _, metrics = sim.thermal(self.m, study)
        self.assertAlmostEqual(metrics["Peak °C"], 20 + 10 * 0.1 / (100 * 120e-6))

    def test_fatigue_and_invalid_range(self):
        study = self.study("Fatigue", stress1=50, cycles1=1e3, stress2=10, cycles2=1e6)
        _, metrics = self.solve(study)
        self.assertTrue(1e3 <= metrics["Cycles at peak"] <= 1e6)
        with self.assertRaisesRegex(ValueError, "S–N"):
            self.solve(dict(study, stress1=20))

    def test_hinge_drop_and_topology(self):
        hinge = self.study("Motion", pivot=[0, 0, 0], axis="+Z", speed=2, seconds=0.5, conditions=[])
        self.assertAlmostEqual(sim.run(hinge)["metrics"]["Final angle °"], np.degrees(1.0))
        drop = self.study("Drop", height=10, axis="-X", dt=1e-6, steps=60, conditions=[self.fixed])
        self.assertAlmostEqual(sim.run(drop)["metrics"]["Impact speed m/s"], np.sqrt(2 * 9.80665 * 0.01))
        result = sim.run(self.study("Topology", order=1, fraction=0.6, iterations=5))["metrics"]
        self.assertAlmostEqual(result["Retained %"], 60, places=3)
        self.assertLess(result["Final N mm"], result["Start N mm"])

    def test_saved_study_history_and_pdf(self):
        sim.run(self.study())
        first = sim.read("summary.json")
        sim.run(self.study(conditions=[self.fixed, dict(self.force, value=50)]))
        latest = sim.handle({"action": "load"})
        self.assertEqual(latest["history"][1], first)
        self.assertAlmostEqual(
            first["metrics"]["Displacement mm"], 2 * latest["result"]["metrics"]["Displacement mm"]
        )
        with pymupdf.open(sim.report(first["id"])) as doc:
            self.assertEqual(len(doc), 4)
            self.assertIn("100 N", doc[-1].get_text())
            self.assertTrue(any("Figtree" in f[3] for f in doc[0].get_fonts()))
        with self.assertRaisesRegex(ValueError, "Geometry changed"):
            sim.run(dict(self.study(), revision="old"))

    def test_verification_and_balance(self):
        s = sim.run(self.study(verify=True, tolerance=1))
        c = s["checks"]
        self.assertEqual(len(c["history"]), 3)
        self.assertLess(c["displacementChange"], 1)
        self.assertGreater(c["stressChange"], 1)
        self.assertIn("Mesh-sensitive", c["warning"])
        np.testing.assert_allclose(c["reaction"], [0, 0, 100], atol=1e-6)
        np.testing.assert_allclose(c["moment"], [0, -5000, 0], atol=1e-5)
        self.assertLess(c["forceError"], 1e-6)
        self.assertGreater(c["minQuality"], 0)
        self.assertGreater(len(sim.Mesh("beam", refine=[self.root]).t), len(self.m.t))
        self.assertIn("First-order", sim.run(self.study(order=1))["checks"]["warning"])

    def test_transient_and_radiation(self):
        heat = dict(kind="heat", face=self.tip, value=10)
        s = self.study("Thermal", conditions=[heat], initial=20, dt=1, steps=5)
        fields, _ = sim.thermal(self.m, s)
        from simulation_physics import heat_solution

        temp, _ = heat_solution(self.m, s)
        p = self.m.p[self.m.t]
        volumes = abs(np.linalg.det(p[:, 1:] - p[:, :1])) / 6
        self.assertAlmostEqual(np.average(temp[self.m.t].mean(axis=1), weights=volumes), 20 + 50 / (0.0324 * 896))
        for kind in ("convection", "radiation"):
            bc = dict(kind=kind, face=self.tip, value=0.8 if kind == "radiation" else 100, ambient=20)
            watts = 120e-6 * (100 * 40 if kind == "convection" else 0.8 * 5.670374419e-8 * (333.15**4 - 293.15**4))
            _, metrics = sim.thermal(self.m, self.study("Thermal", conditions=[bc, dict(heat, value=watts)]))
            self.assertAlmostEqual(metrics["Peak °C"], 60, places=5)

    def test_thermal_stress(self):
        # Uniform heating between rigid ends. Allow lateral expansion on the end faces.
        faces = self.m.faces
        fixtures = [
            dict(kind="support", axes=axis, face=min(faces, key=lambda f: f["center"][i])["id"])
            for i, axis in enumerate("XYZ")
        ]
        fixtures.append(dict(kind="support", axes="X", face=self.tip))
        s = self.study(
            "Thermoelastic",
            conditions=fixtures,
            reference=20,
            thermal=[dict(kind="temperature", face=self.tip, value=50)],
        )
        _, metrics = self.solve(s)
        self.assertAlmostEqual(metrics["Peak stress MPa"], 68900 * 23.6e-6 * 30, places=5)

    def test_orthotropic(self):
        _, iso = self.solve(self.study())
        props = dict(E=[68900] * 3, nu=[0.33] * 3, G=[68900 / 2.66] * 3)
        _, anis = self.solve(self.study(orthotropic=props))
        self.assertAlmostEqual(iso["Displacement mm"], anis["Displacement mm"])
        self.assertNotIn("Min strength ratio", anis)

    def test_nonlinear(self):
        force = dict(self.force, axis="+X", value=10)
        linear = self.solve(self.study(conditions=[self.fixed, force]))[1]
        large = self.solve(self.study("Nonlinear", increments=1, conditions=[self.fixed, force]))[1]
        self.assertAlmostEqual(linear["Displacement mm"] / large["Displacement mm"], 1, places=4)

    def test_nonlinear_large_fold(self):
        # A thin TPU strap bent far past linear range by its tip: adaptive increments must get there.
        export_step(Box(40, 6, 1), "out/step/strap.step")
        m = sim.Mesh("strap", "Coarse")
        root = min(m.faces, key=lambda f: f["center"][0])["id"]
        tip = max(m.faces, key=lambda f: f["center"][0])["id"]
        study = dict(part="strap", revision=m.revision, material="TPU", type="Nonlinear", increments=2,
                     conditions=[dict(kind="fixed", face=root), dict(kind="displacement", face=tip, axis="-Z", value=25)])
        _, metrics = sim.mechanics(m, study, sim.material(study))
        # Linear tip-displacement estimate 3 t d / (2 L^2) = 2.3 % away from the clamp.
        self.assertTrue(1.5 < metrics["Peak strain %"] < 6, metrics)  # clamped root adds local strain
        self.assertGreater(metrics["Deflection force N"] if "Deflection force N" in metrics else 1, 0)

    def test_harmonic(self):
        _, modal = self.solve(self.study("Modal", conditions=[self.fixed]))
        hz = modal["Mode 1 Hz"]
        _, metrics = self.solve(self.study("Harmonic", frequencies=[hz * 0.5, hz, hz * 1.5], damping=0.02))
        self.assertEqual(metrics["At Hz"], hz)
        self.assertGreater(metrics["Amplitude mm"], 5)

    def test_stops(self):
        bc = dict(kind="stop", face=self.tip, value=1e4, axis="-Z", gap=0.1)
        baseline = self.solve(self.study())[1]["Displacement mm"]
        for c in [bc, dict(bc, axis="+Z"), dict(bc, kind="spring")]:
            _, metrics = self.solve(self.study(conditions=[self.fixed, self.force, c]))
            if c["axis"] == "+Z":
                self.assertAlmostEqual(metrics["Displacement mm"], baseline)
            else:
                self.assertLess(metrics["Displacement mm"], 0.15)

    def test_bond(self):
        from build123d import Compound, Pos

        export_step(Compound(children=[Pos(x, 0, 0) * Box(50, 12, 10) for x in (-25, 25)]), "out/step/pair.step")
        m = sim.Mesh("pair")
        root = min(m.faces, key=lambda f: f["center"][0])
        tip = max(m.faces, key=lambda f: f["center"][0])
        study = dict(
            self.study(),
            part="pair",
            revision=m.revision,
            conditions=[dict(self.fixed, face=root["id"]), dict(self.force, face=tip["id"], axis="+X")],
        )
        with self.assertRaisesRegex(ValueError, "bonded"):
            sim.run(study)
        cards = {str(b["id"]): "AL6061" if b["center"][0] < 0 else "SS304" for b in m.bodies}
        r = sim.run(dict(study, bonded=True, bodyMaterials=cards))
        self.assertAlmostEqual(r["metrics"]["Mass g"], 64.2)
        expected = 100 * 50 / 120 * (1 / 68900 + 1 / 193000)
        self.assertAlmostEqual(r["metrics"]["Displacement mm"] / expected, 1, delta=0.03)

    def test_members(self):
        from build123d import Pos

        parts = ["left", "right"]
        for x, part in zip([-25, 25], parts):
            export_step(Pos(x, 0, 0) * Box(50, 12, 10), f"out/step/{part}.step")
        info = sim.inspect_part(parts)
        self.assertEqual([b["part"] for b in info["bodies"]], parts)
        faces = sorted(info["faces"], key=lambda f: f["center"][0])
        s = dict(
            self.study(),
            part="left",
            parts=parts,
            revision=info["revision"],
            bonded=True,
            conditions=[dict(self.fixed, face=faces[0]["id"]), dict(self.force, face=faces[-1]["id"])],
        )
        result = sim.run(s)
        self.assertAlmostEqual(result["metrics"]["Displacement mm"], 0.484, delta=0.01)
        self.assertFalse(sim.handle(dict(action="load"))["stale"])
        export_step(Pos(30, 0, 0) * Box(50, 12, 10), "out/step/right.step")
        self.assertTrue(sim.handle(dict(action="load"))["stale"])
        with self.assertRaisesRegex(ValueError, "gaps"):
            sim.inspect_part(parts)

    def test_fatigue_blocks(self):
        s = self.study("Fatigue", stress1=100, cycles1=1000, stress2=10, cycles2=1e6)
        _, base = self.solve(s)
        _, mixed = self.solve(dict(s, blocks=[dict(scale=1, cycles=100), dict(scale=1, cycles=100, mean=31)]))
        self.assertAlmostEqual(mixed["Damage per block set"], (100 + 100 / 0.9**3) / base["Cycles at peak"])

    def test_impact_rebound(self):
        # Compliant target, stiff bar. Contact time approaches pi*sqrt(m/k).
        s = self.study(
            "Impact",
            mesh="Coarse",
            conditions=[dict(kind="impact", face=self.root)],
            axis="-X",
            height=10,
            stiffness=100,
            dt=2e-5,
            steps=120,
        )
        r = sim.run(s)["metrics"]
        momentum = 0.0324 * np.sqrt(2 * 9.80665 * 0.01)
        self.assertAlmostEqual(r["Impulse N s"] / (2 * momentum), 1, delta=0.02)
        self.assertEqual(r["Final force N"], 0)
        self.assertGreater(r["Peak contact N"], 0)

    def test_preserved_topology(self):
        s = self.study("Topology", order=1, mesh="Coarse", fraction=0.7, iterations=8, preserve=[self.root])
        metrics = sim.run(s)["metrics"]
        self.assertGreater(metrics["Preserved %"], 0)
        self.assertAlmostEqual(metrics["Retained %"], 70, places=2)

    def test_hinge_spring(self):
        inertia = 0.0324e-3 * (100**2 + 12**2) / 12
        s = self.study(
            "Motion", conditions=[], pivot=[0, 0, 0], axis="+Z", torsion=inertia * 4, seconds=np.pi / 4, speed=2
        )
        r = sim.run(s)["metrics"]
        self.assertAlmostEqual(r["Final angle °"], np.degrees(1.0), places=5)

    def test_adaptive(self):
        s = sim.run(self.study(verify=True, adaptive=True))
        self.assertEqual(len(s["checks"]["history"][-1]["refine"]), 1)
        with pymupdf.open(sim.report()) as doc:
            self.assertIn("Mesh sensitivity", doc[4].get_text())
            self.assertIn("Equilibrium", doc[4].get_text())

    def test_plastic_bar(self):
        # Symmetry on three planes gives a homogeneous uniaxial stress state.
        fixtures = [
            dict(kind="support", axes=axis, face=min(self.m.faces, key=lambda f: f["center"][i])["id"])
            for i, axis in enumerate("XYZ")
        ]
        load = dict(self.force, axis="+X", value=120 * 110)
        study = self.study("Plastic", conditions=fixtures + [load], yieldMPa=100, hardening=5000, increments=4)
        fields, metrics = self.solve(study)
        self.assertAlmostEqual(metrics["Plastic strain %"], 0.2, places=5)
        ux = np.asarray(fields[0]["vector"])[::3]
        self.assertAlmostEqual(ux.max(), 100 * (110 / 68900 + 0.002), places=6)

    def test_connector(self):
        connector = dict(kind="connector", face=self.root, other=self.tip, axis="+X", value=1000, preload=150)
        study = self.study(conditions=[self.fixed, connector])
        result = sim.run(study)
        self.assertAlmostEqual(
            result["checks"]["connectors"][0], 150 / (1 + 1000 * 100 / (120 * 68900)), delta=0.1
        )

    def test_finite_stretch(self):
        # For nu=0 the lateral stretches are 1, and P11=mu*(lambda-1/lambda).
        card = dict(name="Elastic", E=100, nu=0, density=1, strength=60)
        stretch = 1.25
        load = dict(self.force, axis="+X", value=120 * 50 * (stretch - 1 / stretch))
        s = self.study("Nonlinear", material=card, mesh="Coarse", conditions=[self.fixed, load])
        r = sim.run(s)
        self.assertAlmostEqual(r["metrics"]["Displacement mm"], 25, places=5)
        self.assertLess(r["checks"]["residual"], 1e-7)

    def test_design_comparison(self):
        cases = [self.study(title="Steel", material="SS304"), self.study(title="Aluminum")]
        result = sim.compare_designs(cases, minimum_ratio=2, maximum_mm=0.3, tolerance=10)
        self.assertEqual(result["selectedIndex"], 0)
        self.assertFalse(result["cases"][1]["eligible"])
        self.assertEqual(sim.read("study.json")["title"], "Steel")

    def test_pin(self):
        export_step(Box(32, 20, 6) - Cylinder(4, 12), "out/step/plate.step")
        m = sim.Mesh("plate", "Coarse")
        bore = next(f for f in m.faces if f["type"] == "Cylinder")
        tip = max(m.faces, key=lambda f: f["center"][0])
        root = min(m.faces, key=lambda f: f["center"][0])
        study = self.study(
            conditions=[
                dict(self.fixed, face=root["id"]),
                dict(kind="pin", axis="+Z", face=bore["id"]),
                dict(self.force, face=tip["id"]),
            ]
        )
        fields, _ = sim.mechanics(m, study, sim.material(study))
        nodes = np.isin(m.boundary, m.tri[bore["id"]])
        u = np.array(fields[0]["vector"]).reshape(-1, 3)[nodes]
        self.assertLess(abs((u[:, :2] * m.p[m.boundary[nodes], :2]).sum(axis=1)).max(), 1e-9)

    def test_iterative_matches_direct(self):
        _, direct = self.solve(self.study())
        _, amg = self.solve(self.study(iterative=True))
        self.assertAlmostEqual(amg["Displacement mm"] / direct["Displacement mm"], 1, delta=1e-6)
        self.assertGreater(self.m.checks["linearIterations"], 0)

    def test_step_load_amplification(self):
        # A suddenly applied load gives nearly twice the static deflection with light damping.
        _, static = self.solve(self.study())
        _, modal = self.solve(self.study("Modal", conditions=[self.fixed]))
        period = 1 / modal["Mode 1 Hz"]
        s = self.study("TimeHistory", damping=0.005, dt=period / 60, loadHistory=[1.0] * 300)
        _, dynamic = self.solve(s)
        self.assertAlmostEqual(dynamic["Displacement mm"] / static["Displacement mm"], 2, delta=0.08)
        self.assertLess(dynamic["Peak time s"], 1.2 * period)

    def test_random_vibration_single_mode(self):
        # White force PSD around mode 1: sigma = x_static * w^2 * sqrt(S / (8 zeta w^3)).
        _, modal = self.solve(self.study("Modal", conditions=[self.fixed]))
        f1, zeta, S = modal["Mode 1 Hz"], 0.02, 1e-4
        w = 2 * np.pi * f1
        _, static = self.solve(self.study())
        band = np.linspace(0.5 * f1, 1.5 * f1, 1500)
        _, r = self.solve(self.study("RandomVibration", damping=zeta, spectrum=[[f, S] for f in band]))
        expected = static["Displacement mm"] * w**2 * np.sqrt(S / (8 * zeta * w**3))
        self.assertAlmostEqual(r["Peak RMS mm"] / expected, 1, delta=0.06)

    def test_rainflow_history(self):
        # Two 0-60-0 cycles in hot-spot MPa equal two blocks of amplitude 30 and mean 30.
        base = self.study("Fatigue", stress1=100, cycles1=1000, stress2=10, cycles2=1e6)
        _, unit = self.solve(self.study())
        _, history = self.solve(dict(base, historyMPa=[0, 60, 0, 60, 0]))
        _, same = self.solve(dict(base, blocks=[dict(scale=30 / unit["Peak stress MPa"], cycles=2, mean=30)]))
        self.assertAlmostEqual(history["Damage per block set"] / same["Damage per block set"], 1, places=9)

    def stack(self):
        from build123d import Compound, Pos

        export_step(Compound(children=[Pos(0, 0, z) * Box(20, 20, 10) for z in (5, 15)]), "out/step/stack.step")
        m = sim.Mesh("stack", "Coarse", separate=True)
        bottom = min(m.faces, key=lambda f: f["center"][2])
        top = max(m.faces, key=lambda f: f["center"][2])
        a = next(f for f in m.faces if abs(f["center"][2] - 10) < 1e-6 and f["normal"][2] > 0.99)
        b = next(f for f in m.faces if abs(f["center"][2] - 10) < 1e-6 and f["normal"][2] < -0.99)
        side = max((f for f in m.faces if f["center"][2] > 10), key=lambda f: f["center"][0])
        return m, bottom, top, a, b, side

    def test_seated_friction_contact(self):
        m, bottom, top, a, b, side = self.stack()
        base = dict(
            part="stack", revision=m.revision, material="AL6061", type="Static", mesh="Coarse",
            contact=dict(face=a["id"], other=b["id"], penalty=1e5, friction=0.3),
        )
        press = dict(kind="force", face=top["id"], axis="-Z", value=1000)
        push = dict(kind="force", face=side["id"], axis="-X", value=150)
        r = sim.run(dict(base, conditions=[dict(kind="fixed", face=bottom["id"]), press, push]))
        self.assertAlmostEqual(r["checks"]["contactForce"], 1000, delta=1)
        self.assertAlmostEqual(r["checks"]["shearForce"], 150, delta=1)
        self.assertEqual(r["checks"]["stickFraction"], 1)
        with self.assertRaisesRegex(ValueError, "friction|slides"):
            sim.run(dict(base, conditions=[dict(kind="fixed", face=bottom["id"]), press, dict(push, value=400)]))
        with self.assertRaisesRegex(ValueError, "friction above zero"):
            sim.run(dict(base, contact=dict(base["contact"], friction=0), conditions=[dict(kind="fixed", face=bottom["id"]), press]))

    def test_poiseuille_flow(self):
        export_step(Cylinder(2, 20), "out/step/pipe.step")
        m = sim.Mesh("pipe")
        ends = [f for f in m.faces if f["type"] == "Plane"]
        r = sim.run(dict(
            part="pipe", revision=m.revision, type="Flow", mesh="Balanced", viscosity=1, fluidDensity=1000,
            hydraulicDiameter=4, conditions=[dict(kind="port", face=ends[0]["id"], value=100), dict(kind="port", face=ends[1]["id"], value=0)],
        ))
        expected = np.pi * 0.002**4 * 100 / (8 * 1 * 0.02) * 1e6
        self.assertAlmostEqual(r["metrics"]["Flow mL/s"] / expected, 1, delta=0.08)
        self.assertLess(r["metrics"]["Balance mL/s"], 1e-6 * expected)

    def test_mechanism_free_fall(self):
        xml = """<mujoco><option timestep="0.0005"/><worldbody><body name="bar">
            <joint type="slide" axis="0 0 1"/><geom type="box" size=".05 .006 .005" mass=".0324"/>
            </body></worldbody></mujoco>"""
        r = sim.run(dict(part="beam", revision=self.m.revision, type="Mechanism", conditions=[],
                         mjcf=xml, seconds=0.1, bindings={"beam": "bar"}))
        self.assertAlmostEqual(r["metrics"]["Peak travel mm"], 0.5 * 9810 * 0.1**2, delta=0.5)

    def test_design_search_loop(self):
        # Rebuild real model.py variants and keep the lightest beam meeting deflection <= 0.5 mm.
        import design_search

        Path("search").mkdir()
        with chdir("search"):
            Path("model.py").write_text(
                "from pathlib import Path\nfrom build123d import Box, export_step\nH = 14\n"
                "Path('out/step').mkdir(parents=True, exist_ok=True)\nexport_step(Box(100, 12, H), 'out/step/beam.step')\n"
            )
            import subprocess, sys as _sys
            subprocess.run([_sys.executable, "model.py"], check=True)
            before = Path("model.py").read_bytes()

            def setup(info, params):
                root = min(info["faces"], key=lambda f: f["center"][0])["id"]
                tip = max(info["faces"], key=lambda f: f["center"][0])["id"]
                return dict(material="AL6061", mesh="Coarse", conditions=[
                    dict(kind="fixed", face=root), dict(kind="force", face=tip, axis="-Z", value=100)])

            r = design_search.optimize("beam", {"H": [6, 8, 10, 12, 14]}, setup, minimum_ratio=2, maximum_mm=0.5, budget=5)
            chosen = r["cases"][r["selectedIndex"]]
            self.assertEqual(chosen["parameters"]["H"], 10)
            self.assertTrue(r["repeated"])
            self.assertFalse(r["applied"])
            self.assertEqual(Path("model.py").read_bytes(), before)
            rejected = [c for c in r["cases"] if c["parameters"]["H"] < 10]
            self.assertTrue(all("deflection" in c["rejected"] for c in rejected))
            self.assertTrue((Path(r["folder"]) / "report.pdf").exists())

            def printed(info, params):
                return dict(setup(info, params), material="PETG", print=dict(build="+Z"), conditions=[
                    setup(info, params)["conditions"][0], dict(setup(info, params)["conditions"][1], value=20)])

            r = design_search.optimize("beam", {"H": [10], "print.infill": dict(min=10, max=100, step=30)},
                                       printed, minimum_ratio=1, maximum_mm=4, budget=4)
            masses = sorted((c["parameters"]["print.infill"], c["mass"]) for c in r["cases"] if "mass" in c)
            self.assertEqual(len(masses), 4)
            self.assertEqual([m for _, m in masses], sorted(m for _, m in masses))
            eligible = [c for c in r["cases"] if c["eligible"]]
            self.assertTrue(eligible)
            self.assertEqual(r["cases"][r["selectedIndex"]]["mass"], min(c["mass"] for c in eligible))
            print("infill search", [(c["parameters"]["print.infill"], round(c["travel"], 2), c["rejected"]) for c in r["cases"]])

    def test_printed_layers_and_infill(self):
        import printing

        base = self.study(material="PETG", mesh="Coarse")
        _, iso = self.solve(base)
        _, along = self.solve(dict(base, print=dict(build="+Z", infill=100)))
        _, across = self.solve(dict(base, print=dict(build="+X", infill=100)))
        # Solid infill with layers along the bending stress behaves like the isotropic card.
        self.assertAlmostEqual(along["Mass g"], iso["Mass g"], places=6)
        self.assertAlmostEqual(along["Displacement mm"] / iso["Displacement mm"], 1, delta=0.03)
        # The clamp adds through-thickness stress that counts against weaker layers.
        self.assertGreater(along["Min strength ratio"], 0.65 * iso["Min strength ratio"])
        # Axial tension across layers is limited by interlayer strength (0.7 for PETG).
        pull = dict(base, conditions=[self.fixed, dict(self.force, axis="+X", value=1000)])
        _, a = self.solve(dict(pull, print=dict(build="+Z", infill=100)))
        _, c = self.solve(dict(pull, print=dict(build="+X", infill=100)))
        self.assertAlmostEqual(c["Min strength ratio"] / a["Min strength ratio"], 0.7, delta=0.06)
        self.assertTrue(self.m.checks["print"]["layerLimited"])
        self.assertGreater(across["Displacement mm"], along["Displacement mm"])
        _, sparse = self.solve(dict(base, print=dict(build="+Z", infill=20, walls=2, pattern="gyroid")))
        self.assertLess(sparse["Mass g"], 0.8 * iso["Mass g"])
        self.assertGreater(sparse["Mass g"], 0.2 * iso["Mass g"])
        self.assertGreater(sparse["Displacement mm"], along["Displacement mm"])
        ranked = printing.orient("beam", study=base)["ranked"]
        ratio = {r["name"]: r["strengthRatio"] for r in ranked}
        self.assertLess(ratio["+X"], 0.8 * ratio["+Z"])
        self.assertIn(ranked[0]["name"], ("+Z", "-Z", "+Y", "-Y"))

    def test_printability(self):
        import printing

        flat = printing.check("beam", "+Z")
        self.assertAlmostEqual(flat["bedContactMM2"], 1200, delta=1)
        self.assertAlmostEqual(flat["supportMM3"], 0, delta=1e-6)
        self.assertAlmostEqual(flat["heightMM"], 10, delta=1e-6)
        self.assertAlmostEqual(flat["minWallMM"], 10, delta=0.05)
        tilted = printing.check("beam", printing.POSES["YZ+45"][0])
        self.assertGreater(tilted["supportMM3"], 0)
        self.assertTrue(any("bed contact" in i for i in tilted["issues"]))
        export_step(Box(40, 40, 10) - Box(36, 36, 10), "out/step/thin.step")
        self.assertTrue(any("thinner" in i for i in printing.check("thin", "+Z", nozzle=1.0)["issues"]))

    def test_printed_sandwich_beam(self):
        # Walls (3 x 0.45 mm) and skins (4 x 0.2 mm) around 40% gyroid: sandwich beam theory.
        m = sim.Mesh("beam", "Fine")
        root = min(m.faces, key=lambda f: f["center"][0])["id"]
        tip = max(m.faces, key=lambda f: f["center"][0])["id"]
        s = dict(part="beam", revision=m.revision, material="PETG", type="Static", print=dict(build="+Z", infill=40),
                 conditions=[dict(kind="fixed", face=root), dict(kind="force", face=tip, axis="-Z", value=20)])
        _, r = sim.mechanics(m, s, sim.material(s))
        core = 9.3 * 8.4**3 / 12
        I = (1000 - core) + core * 0.4**1.5
        x = 100 / 23  # stress is judged this far from the support
        self.assertAlmostEqual(m.checks["peakAway"] / (20 * (100 - x) * 5 / I), 1, delta=0.04)
        self.assertAlmostEqual(r["Displacement mm"] / (20 * 100**3 / (3 * 2000 * I)), 1, delta=0.08)

    def test_enforced_snap_deflection(self):
        import printing

        _, force = self.solve(self.study())
        stiffness = 100 / force["Displacement mm"]
        push = dict(kind="displacement", face=self.tip, axis="-Z", value=1)
        s = self.study(conditions=[self.fixed, push], snap=dict(lead_angle=30, return_angle=45, friction=0.5, allowable=1))
        _, r = self.solve(s)
        self.assertAlmostEqual(r["Deflection force N"] / stiffness, 1, delta=0.01)  # held face is slightly stiffer
        hand = printing.snap_fit("AL6061", length=100, thickness=10, width=12, undercut=1, allowable=1,
                                 lead_angle=30, return_angle=45, friction=0.5)
        self.assertAlmostEqual(r["Deflection force N"] / hand["deflectionForceN"], 1, delta=0.03)
        t = np.tan(np.radians(30))
        self.assertAlmostEqual(r["Assembly force N"], r["Deflection force N"] * (0.5 + t) / (1 - 0.5 * t))
        self.assertAlmostEqual(hand["strainPct"], 0.15)
        self.assertGreater(r["Peak strain %"], 0.15)  # the clamp adds a local peak
        self.assertIsNone(printing.snap_fit("PETG", length=10, thickness=2, width=5, undercut=1, friction=1.2)["separationForceN"])
        self.assertLess(printing.snap_fit("PETG", length=10, thickness=2, width=5, undercut=1, layers="across")["allowablePct"], 3)

    def test_creep(self):
        base = self.study(material="PETG")
        _, short = self.solve(base)
        _, long = self.solve(dict(base, creep=dict(hours=1000)))
        self.assertAlmostEqual(long["Displacement mm"] / short["Displacement mm"], 1 / 0.55, delta=0.01)
        self.assertAlmostEqual(long["Initial displacement mm"], short["Displacement mm"], delta=1e-6)
        self.assertAlmostEqual(long["Min strength ratio"] / short["Min strength ratio"], 1 - 0.1 * np.log10(1001), places=6)
        _, warm = self.solve(dict(base, creep=dict(hours=1000, temperature=50)))
        self.assertGreater(warm["Displacement mm"], long["Displacement mm"])
        with self.assertRaisesRegex(ValueError, "service limit"):
            self.solve(dict(base, creep=dict(hours=1000, temperature=80)))
        # A held clip relaxes: holding force falls as the apparent modulus drops.
        held = self.study(material="PETG", creep=dict(hours=1000),
                          conditions=[self.fixed, dict(kind="displacement", face=self.tip, axis="-Z", value=1)])
        _, r = self.solve(held)
        self.assertAlmostEqual(r["Deflection force N"] / r["Initial holding force N"], 0.55, delta=0.01)
        curve = self.m.checks["creep"]["curve"]
        self.assertTrue(all(a[1] >= b[1] for a, b in zip(curve, curve[1:])))

    def test_press_fit_lame(self):
        # Shaft (r=5.025) in a hub bore (r=5, OD 40) with a fixed outer surface. nu=0 makes the
        # 3D answer the plane solution: delta = p a/E (1 + (b^2/a^2-1)/(1+b^2/a^2)) with a rigid outer wall.
        from build123d import Compound, Pos
        from simulation_contact import press_fit

        export_step(Compound(children=[Cylinder(20, 10) - Cylinder(5, 10), Cylinder(5.025, 10)]), "out/step/fit.step")
        m = sim.Mesh("fit", "Balanced", separate=True)
        cyl = [f for f in m.faces if f["type"] == "Cylinder"]
        outer = max(cyl, key=lambda f: f["area"])
        bore, shaft = sorted((f for f in cyl if f is not outer), key=lambda f: f["body"] == outer["body"], reverse=True)
        end = next(f for f in m.faces if f["type"] == "Plane" and f["body"] == shaft["body"] and f["normal"][2] < 0)
        card = dict(name="Test", E=1000, nu=0, density=1, strength=100)
        s = dict(part="fit", revision=m.revision, material=card, type="Static", steps=2,
                 contacts=[dict(face=shaft["id"], other=bore["id"], friction=0.2)],
                 conditions=[dict(kind="fixed", face=outer["id"]), dict(kind="support", face=end["id"], axes="Z")])
        _, r = sim.mechanics(m, s, sim.material(s))
        k = 16
        expected = 0.025 / (5 / 1000 * (1 + (k - 1) / (k + 1)))
        self.assertAlmostEqual(r["Contact force N"] / (2 * np.pi * 5 * 10) / expected, 1, delta=0.05)
        hand = press_fit("PETG", shaft_d=10, hub_od=40, interference=0.05, length=10)
        self.assertGreater(hand["pushForceN"], 0)

    def test_flat_interference(self):
        # Two 10 mm blocks overlapping by 0.02 mm, outer faces fixed, nu=0: p = E*delta/(h1+h2).
        from build123d import Compound, Pos

        export_step(Compound(children=[Pos(0, 0, 5) * Box(10, 10, 10), Pos(0, 0, 14.98) * Box(10, 10, 10)]), "out/step/blocks.step")
        m = sim.Mesh("blocks", "Coarse", separate=True)
        bottom = min(m.faces, key=lambda f: f["center"][2])
        top = max(m.faces, key=lambda f: f["center"][2])
        a = next(f for f in m.faces if abs(f["center"][2] - 10) < 1e-6)
        b = next(f for f in m.faces if abs(f["center"][2] - 9.98) < 1e-6)
        card = dict(name="Test", E=1000, nu=0, density=1, strength=100)
        s = dict(part="blocks", revision=m.revision, material=card, type="Static", steps=1,
                 contacts=[dict(face=b["id"], other=a["id"])],
                 conditions=[dict(kind="fixed", face=bottom["id"]), dict(kind="fixed", face=top["id"])])
        _, r = sim.mechanics(m, s, sim.material(s))
        self.assertAlmostEqual(r["Contact force N"] / (1000 * 0.02 / 20 * 100), 1, delta=0.03)

    def test_snap_insertion(self):
        # Cantilever arm (L~16 to the bump, h=2, b=5, PETG) pushed 8 mm under a fixed pin with a 0.5 mm undercut.
        from build123d import Align, Compound, Plane, Polygon, Pos, Rot, extrude

        arm = Box(20, 5, 2, align=(Align.MIN, Align.CENTER, Align.MIN))
        bump = extrude(Plane.XZ * Polygon((14, 2), (16, 3), (17, 3), (18, 2), align=None), amount=2.5, both=True)
        export_step(Compound(children=[arm + bump, Pos(12, 0, 4.5) * Rot(90, 0, 0) * Cylinder(2, 10)]), "out/step/snap.step")
        info = sim.inspect_part("snap", separate=True)
        faces = info["faces"]
        pin = next(f for f in faces if f["type"] == "Cylinder")
        ends = [f["id"] for f in faces if f["body"] == pin["body"] and f["type"] == "Plane"]
        root = min((f for f in faces if f["body"] != pin["body"]), key=lambda f: f["center"][0])
        targets = [f["id"] for f in faces if f["body"] != pin["body"] and f["center"][2] > 1.99 and f["normal"][2] > 0]
        s = dict(part="snap", revision=info["revision"], type="Insertion", material="PETG", mesh="Coarse", steps=24,
                 contacts=[dict(face=pin["id"], other=targets, friction=0.3)], snap=dict(),
                 conditions=[dict(kind="fixed", face=e) for e in ends] + [
                     dict(kind="displacement", face=root["id"], axis="-X", value=8), dict(kind="support", face=root["id"], axes="YZ")])
        r = sim.run(s)
        h = r["checks"]["contactHistory"]
        forces = [x["force"] for x in h]
        self.assertAlmostEqual(forces[-1], 0, delta=0.01)  # the bump has passed: arm free again
        self.assertGreater(max(forces), 10 * abs(forces[0]))
        hand_strain = 1.5 * 2 * 0.5 / 16**2 * 100
        self.assertAlmostEqual(r["metrics"]["Peak strain %"] / hand_strain, 1.1, delta=0.15)  # clamp adds ~8%
        P = 3 * 2000 * (5 * 8 / 12) * 0.5 / 16**3
        t = 0.5  # ramp tan
        self.assertAlmostEqual(r["metrics"]["Peak insertion force N"] / (P * (0.3 + t) / (1 - 0.3 * t)), 1, delta=0.15)
        self.assertNotIn("Min strength ratio", r["metrics"])

    def test_neo_hookean_stretch(self):
        # TPU bar stretched 50% on rollers: exact compressible neo-Hookean uniaxial force.
        from scipy.optimize import brentq

        m = self.m
        face = lambda axis, low: min(m.faces, key=lambda f: f["center"][axis] * (1 if low else -1))["id"]
        card = dict(name="TPU", E=26, nu=0.45, density=1.21, strength=30)
        s = self.study("Nonlinear", material=card, mesh="Coarse", increments=10, hyperelastic="neoHookean", conditions=[
            dict(kind="support", face=self.root, axes="X"), dict(kind="support", face=face(1, True), axes="Y"),
            dict(kind="support", face=face(2, True), axes="Z"), dict(kind="displacement", face=self.tip, axis="+X", value=50)])
        _, values = self.solve(s)
        curve = m.checks["loadCurve"]
        mu, lam = 26 / 2.9, 26 * 0.45 / (1.45 * 0.1)

        def force(a):
            b = brentq(lambda b: mu * b + (lam * np.log(a * b * b) - mu) / b, 0.3, 1.0)
            return (mu * a + (lam * np.log(a * b * b) - mu) / a) * 120

        for row in (curve[2], curve[-1]):
            self.assertAlmostEqual(row["force"] / force(1 + row["travel"] / 100), 1, delta=0.01)
        self.assertGreater(curve[-1]["force"] / curve[-1]["travel"], 0)
        # Stiffening/softening is visible: the secant differs from the linear E A / L.
        self.assertNotAlmostEqual(curve[-1]["force"] / (26 * 120 * 0.5), 1, delta=0.02)

    def test_print_warp(self):
        export_step(Box(80, 40, 5), "out/step/plate.step")
        info = sim.inspect_part("plate")

        def warp(material, **extra):
            r = sim.run(dict(part="plate", revision=info["revision"], type="PrintWarp", material=material, mesh="Balanced",
                             conditions=[], warp=dict(build="+Z", **extra)))
            return r["metrics"]["Bottom warp mm"]

        self.assertAlmostEqual(warp("ABS", slabs=1), 0, delta=1e-6)  # all at once: uniform shrink, no curl
        open_abs, enclosed, pla = warp("ABS"), warp("ABS", chamber=50), warp("PLA")
        self.assertGreater(open_abs, 0.05)
        self.assertLess(enclosed, 0.8 * open_abs)
        self.assertLess(pla, 0.5 * open_abs)

    def test_temperature_softening(self):
        base = self.solve(self.study(material="PETG"))[1]
        hot = self.solve(self.study(material="PETG", temperature=60))[1]
        self.assertGreater(hot["Displacement mm"], 1.2 * base["Displacement mm"])
        self.assertLess(hot["Min strength ratio"], 0.75 * base["Min strength ratio"])
        with self.assertRaises(ValueError):
            self.solve(self.study(material="PLA", temperature=70))

    def test_shell_plates(self):
        from build123d import Compound, Rectangle

        card = dict(name="T", E=1000, nu=0.3, density=1, strength=100)
        D = 1000 / (12 * 0.91)
        export_step(Rectangle(100, 100).face(), "out/step/sq.step")
        info = sim.inspect_shell("sq")
        edges = [e["id"] for e in info["edges"]]
        for kind, coef in (("support", 0.00406), ("fixed", 0.00126)):
            r = sim.run(dict(part="sq", revision=info["revision"], type="Shell", material=card, thickness=1, mesh="Balanced",
                             conditions=[dict(kind=kind, edge=e, axes="XYZ") for e in edges]
                             + [dict(kind="pressure", face=info["faces"][0]["id"], value=0.001)]))
            self.assertAlmostEqual(r["metrics"]["Displacement mm"] / (coef * 0.001 * 100**4 / D), 1, delta=0.02)
        # A 2 mm solid plate finds its own midsurface and thickness.
        export_step(Box(100, 100, 2), "out/step/slab.step")
        info = sim.inspect_shell("slab")
        self.assertAlmostEqual(info["midsurface"]["thickness"], 2)
        r = sim.run(dict(part="slab", revision=info["revision"], type="Shell", material=card, mesh="Balanced",
                         conditions=[dict(kind="support", edge=e["id"], axes="XYZ") for e in info["edges"]]
                         + [dict(kind="pressure", face=info["faces"][0]["id"], value=0.001)]))
        self.assertAlmostEqual(r["metrics"]["Displacement mm"] / (0.00406 * 0.001 * 100**4 / (8 * D)), 1, delta=0.02)

    def test_shell_tube(self):
        # Folded walls: thin square tube cantilever against beam theory (bending plus web shear).
        from build123d import Compound

        faces = [f for f in Box(200, 20, 20).faces() if abs(f.normal_at().X) < 0.5]
        export_step(Compound(children=faces), "out/step/tube.step")
        info = sim.inspect_shell("tube")
        root = [e["id"] for e in info["edges"] if abs(e["center"][0] + 100) < 1e-6 and e["length"] > 1]
        tip = [e["id"] for e in info["edges"] if abs(e["center"][0] - 100) < 1e-6 and e["length"] > 1]
        card = dict(name="T", E=1000, nu=0.3, density=1, strength=100)
        r = sim.run(dict(part="tube", revision=info["revision"], type="Shell", material=card, thickness=1, mesh="Balanced",
                         conditions=[dict(kind="fixed", edge=e) for e in root] + [dict(kind="force", edge=e, axis="-Z", value=0.25) for e in tip]))
        I = 2 * (20 / 12 + 20 * 100) + 2 * 20**3 / 12
        expected = 200**3 / (3 * 1000 * I) + 200 / (0.385 * 1000 * 40)
        self.assertAlmostEqual(r["metrics"]["Displacement mm"] / expected, 1, delta=0.04)

    def test_shell_bent_bracket(self):
        # Constant-thickness L bracket with a bend: automatic midsurface against a quadratic solid model.
        from build123d import Align, Pos, Rot

        t, r = 2.0, 3.0
        leg1 = Box(40, 20, t, align=(Align.MIN, Align.CENTER, Align.MIN))
        leg2 = Pos(-r - t, 0, r + t) * Box(t, 20, 30, align=(Align.MIN, Align.CENTER, Align.MIN))
        bend = Pos(0, 0, r + t) * Rot(90, 0, 0) * (Cylinder(r + t, 20) - Cylinder(r, 20))
        bend = bend & Pos(-r - t, 0, 0) * Box(r + t, 20, r + t, align=(Align.MIN, Align.CENTER, Align.MIN))
        export_step((leg1 + leg2 + bend).solid(), "out/step/bracket.step")
        card = dict(name="T", E=2000, nu=0.35, density=1.27, strength=45)
        info = sim.inspect_part("bracket")
        f = info["faces"]
        solid = sim.run(dict(part="bracket", revision=info["revision"], type="Static", material=card, mesh="Fine", conditions=[
            dict(kind="fixed", face=max(f, key=lambda x: x["center"][2])["id"]),
            dict(kind="force", face=max(f, key=lambda x: x["center"][0])["id"], axis="-Z", value=5)]))
        sh = sim.inspect_shell("bracket")
        self.assertAlmostEqual(sh["midsurface"]["thickness"], 2)
        self.assertAlmostEqual(sum(x["area"] for x in sh["faces"]), 40 * 20 + 30 * 20 + np.pi / 2 * 4 * 20, delta=0.5)
        e = sh["edges"]
        top = [x["id"] for x in e if abs(x["center"][2] - max(y["center"][2] for y in e)) < 1e-6]
        end = [x["id"] for x in e if abs(x["center"][0] - max(y["center"][0] for y in e)) < 1e-6]
        shell = sim.run(dict(part="bracket", revision=sh["revision"], type="Shell", material=card, mesh="Balanced",
                             conditions=[dict(kind="fixed", edge=i) for i in top] + [dict(kind="force", edge=i, axis="-Z", value=5 / len(end)) for i in end]))
        self.assertAlmostEqual(shell["metrics"]["Displacement mm"] / solid["metrics"]["Displacement mm"], 1, delta=0.03)

    def test_warp_calibration(self):
        export_step(Box(80, 40, 5), "out/step/strip.step")
        info = sim.inspect_part("strip")
        study = dict(part="strip", revision=info["revision"], type="PrintWarp", material="ABS", mesh="Coarse", conditions=[], warp=dict(build="+Z"))
        base = sim.run(study)["metrics"]
        self.assertGreater(base["Bed hold-down N"], 0)
        fit = sim.calibrate_warp(study, 2 * base["Bottom warp mm"])
        try:
            after = sim.run(study)
            self.assertAlmostEqual(after["metrics"]["Bottom warp mm"], 2 * base["Bottom warp mm"], delta=1e-3 * base["Bottom warp mm"])
            self.assertTrue(after["checks"]["warp"]["calibrated"])
            self.assertTrue(any("calibrated from a measured" in n for n in after["notes"]))
            self.assertAlmostEqual(fit["kappa"], 1.0, delta=0.01)  # default 0.5, doubled
        finally:
            Path("simulation/calibration.json").unlink()

    def test_yeoh_stiffening(self):
        # Bar stretched 150% with a Yeoh c3 term: exact compressible uniaxial force, stiffer than neo-Hookean.
        from scipy.optimize import brentq

        m = self.m
        face = lambda axis, low: min(m.faces, key=lambda f: f["center"][axis] * (1 if low else -1))["id"]
        card = dict(name="TPU", E=26, nu=0.45, density=1.21, strength=30)
        mu, lam, c3 = 26 / 2.9, 26 * 0.45 / (1.45 * 0.1), 0.2
        conditions = [dict(kind="support", face=self.root, axes="X"), dict(kind="support", face=face(1, True), axes="Y"),
                      dict(kind="support", face=face(2, True), axes="Z"), dict(kind="displacement", face=self.tip, axis="+X", value=150)]

        def force(a, c3):
            w1 = lambda b: mu + 6 * c3 * (a * a + 2 * b * b - 3) ** 2
            b = brentq(lambda b: w1(b) * b + (lam * np.log(a * b * b) - mu) / b, 0.2, 1.0)
            return (w1(b) * a + (lam * np.log(a * b * b) - mu) / a) * 120

        self.solve(self.study("Nonlinear", material=card, mesh="Coarse", increments=16, conditions=conditions, hyperelastic=dict(c3=c3)))
        curve = m.checks["loadCurve"]
        for row in (curve[4], curve[-1]):
            self.assertAlmostEqual(row["force"] / force(1 + row["travel"] / 100, c3), 1, delta=0.01)
        self.assertGreater(curve[-1]["force"], 1.3 * force(2.5, 0))

    def test_ring_snap_against_fe(self):
        # Radial stiffness from 3D quadratic FE of a d=20, t=1.5 tube with a 3 mm band (E=2000, nu=0.35):
        # 4994 N/mm lone ring, 8667 at the tube end, 12405 mid-tube.
        import simulation_contact as sc
        from unittest import mock

        card = dict(E=2000, nu=0.35, density=1.2, strength=40)
        with mock.patch("simulation.materials", return_value={"T": card}), mock.patch("printing.snap_allowable", return_value=4.0):
            for support, fe_value in (("free", 4994), ("end", 8667), ("middle", 12405)):
                r = sc.ring_snap("T", diameter=20, wall=1.5, undercut=0.4, length=3, support=support)
                self.assertAlmostEqual(r["radialForceN"] / (fe_value * 0.2), 1, delta=0.05)
            self.assertAlmostEqual(r["strainPct"], 2)

    def test_plastic_contact_blocks(self):
        # Two 10 mm blocks overlapping 0.4 mm, pressed between rollers with symmetry planes (uniaxial
        # stress, nu=0). Linear hardening: sigma = (Y + h eps) / (1 + h/E), eps_p = eps - sigma/E.
        from build123d import Compound, Pos

        export_step(Compound(children=[Pos(0, 0, 5) * Box(10, 10, 10), Pos(0, 0, 14.6) * Box(10, 10, 10)]), "out/step/crush.step")
        m = sim.Mesh("crush", "Coarse", separate=True)
        bottom = min(m.faces, key=lambda f: f["center"][2])
        top = max(m.faces, key=lambda f: f["center"][2])
        a = next(f for f in m.faces if abs(f["center"][2] - 10) < 1e-6)
        b = next(f for f in m.faces if abs(f["center"][2] - 9.6) < 1e-6)
        sym = [dict(kind="support", face=f["id"], axes="X" if f["normal"][0] < -0.9 else "Y")
               for f in m.faces if f["normal"][0] < -0.9 or f["normal"][1] < -0.9]
        card = dict(name="Test", E=1000, nu=0, density=1, strength=10)
        s = dict(part="crush", revision=m.revision, material=card, type="Static", steps=4, yieldMPa=10, hardening=100,
                 contacts=[dict(face=b["id"], other=a["id"])],
                 conditions=[dict(kind="support", face=bottom["id"], axes="Z"), dict(kind="support", face=top["id"], axes="Z")] + sym)
        fields, r = sim.mechanics(m, s, sim.material(s))
        eps = 0.4 / 20
        sigma = (10 + 100 * eps) / 1.1
        self.assertAlmostEqual(r["Contact force N"] / (sigma * 100), 1, delta=0.03)
        self.assertAlmostEqual(r["Permanent strain %"] / (100 * (eps - sigma / 1000)), 1, delta=0.05)
        self.assertAlmostEqual(r["Peak stress MPa"] / sigma, 1, delta=0.03)
        self.assertIn("Equivalent plastic strain", [f["name"] for f in fields])

    def test_drop_on_floor(self):
        # 40 mm bar falls 100 mm flat onto a rigid floor (nu=0): 1D wave theory gives contact force
        # rho c v A for 2L/c, a full rebound and momentum 2 m v.
        export_step(Box(10, 10, 40), "out/step/dropbar.step")
        info = sim.inspect_part("dropbar")
        card = dict(name="T", E=2000, nu=0.0, density=1.2, strength=40)
        r = sim.run(dict(part="dropbar", revision=info["revision"], type="Drop", material=card, mesh="Coarse", height=100, axis="-Z", conditions=[]))
        rho, v = 1.2e-9, np.sqrt(2 * 9806.65 * 100)
        c = np.sqrt(2000 / rho)
        x = r["metrics"]
        self.assertAlmostEqual(x["Peak impact force N"] / (rho * c * v * 100), 1, delta=0.08)
        self.assertAlmostEqual(x["Stress away from impact MPa"] / (rho * c * v), 1, delta=0.1)
        self.assertAlmostEqual(x["Contact time ms"] / (2 * 40 / c * 1000), 1, delta=0.05)
        self.assertGreater(x["Restitution"], 0.85)
        self.assertLess(r["checks"]["drop"]["momentumError"], 1e-6)
        # Corner drop runs from the direction alone.
        corner = sim.run(dict(part="dropbar", revision=info["revision"], type="Drop", material=card, mesh="Coarse", height=100, axis=[1, 1, -1], conditions=[]))
        self.assertLess(corner["metrics"]["Peak impact force N"], x["Peak impact force N"])

    def test_printed_drop_and_print_profile(self):
        # A printed bar drops onto its side: infill lowers the mass, the interlayer-aware ratio replaces
        # the isotropic one, and at 100% infill the result matches solid plastic closely.
        export_step(Box(10, 10, 40), "out/step/pdrop.step")
        info = sim.inspect_part("pdrop")
        base = dict(part="pdrop", revision=info["revision"], type="Drop", material="PETG", mesh="Coarse", height=300, axis="-X", conditions=[])
        solid = sim.run(dict(base, print=False))
        full = sim.run(dict(base, print=dict(build="+Z", infill=100, walls=2)))
        light = sim.run(dict(base, print=dict(build="+Z", infill=20, walls=2)))
        self.assertNotIn("print", solid["checks"])
        self.assertAlmostEqual(full["metrics"]["Mass g"] / solid["metrics"]["Mass g"], 1, delta=0.02)
        self.assertLess(light["metrics"]["Mass g"], 0.75 * solid["metrics"]["Mass g"])
        self.assertAlmostEqual(full["metrics"]["Min strength ratio"] / solid["metrics"]["Min strength ratio"], 1, delta=0.3)
        self.assertIsInstance(light["checks"]["print"]["layerLimited"], bool)
        self.assertIn("Print strength ratio", [f["name"] for f in sim.read("result.json")["fields"]])
        # Saved profile: completes explicit settings and applies itself when a print pose exists.
        try:
            sim.save_print_profile(infill=35, pattern="grid", walls=4, source="user")
            plain = sim.run(base)["checks"]["print"]  # no print pose exported: printed as modelled, flagged
            self.assertEqual((plain["build"], plain["buildAssumed"], plain["infill"]), ([0, 0, 1], True, 0.35))
            pose = np.eye(4).ravel().tolist()
            Path("out/manifest.json").write_text(json.dumps([dict(name="pdrop", print_matrix=pose)]))
            auto = sim.run(base)["checks"]["print"]
            self.assertEqual((auto["infill"], auto["pattern"], auto["walls"], auto["source"], auto["auto"]), (0.35, "grid", 4, "user", True))
            variant = sim.run(dict(base, print=dict(build="+Z", infill=60)))["checks"]["print"]
            self.assertEqual((variant["infill"], variant["walls"], variant["source"]), (0.6, 4, "variant"))
            self.assertNotIn("print", sim.run(dict(base, print=False))["checks"])
        finally:
            Path("simulation/print.json").unlink(missing_ok=True)
            Path("out/manifest.json").unlink(missing_ok=True)

    def test_setup_check(self):
        # Every setup problem is reported at once, before meshing, with a suggestion for typos.
        base = dict(part="nothing", revision="x", type="Static", material="PLA", conditions=[dict(kind="fixed", face=1)])
        self.assertEqual(sim.check(base), [])
        problems = sim.check(dict(base, type="Drop", verfy=True, conditions=[dict(kind="forse", face=2)]))
        self.assertTrue(any("height" in p for p in problems))
        self.assertTrue(any("'verify'" in p for p in problems))
        self.assertTrue(any("'force'" in p for p in problems))
        self.assertTrue(any("needs axis" in p for p in sim.check(dict(base, conditions=[dict(kind="force", face=2, value=5)]))))
        with self.assertRaisesRegex(ValueError, "nothing was solved"):
            sim.run(dict(base, type="Statc"))
        self.assertIn("Peak impact force N", sim_reference.help("Drop"))

    def test_solve_budget(self):
        # The app writes a per-message budget: solving spends it, reused results stay free, and an
        # exhausted budget refuses new solves until it is raised.
        export_step(Box(10, 10, 30), "out/step/budgetbar.step")
        info = sim.inspect_part("budgetbar")
        base = dict(part="budgetbar", revision=info["revision"], type="Drop", material=dict(name="T", E=2000, nu=0.3, density=1.2, strength=40),
                    mesh="Coarse", height=40, axis="-Z", conditions=[])
        Path(".panda").mkdir(exist_ok=True)
        try:
            Path(".panda/solve-budget.json").write_text(json.dumps(dict(turn="t", seconds=0, limit=0.01)))
            sim.run(base)
            self.assertGreater(json.loads(Path(".panda/solve-budget.json").read_text())["seconds"], 0)
            self.assertTrue(sim.run(dict(base, title="again"))["checks"]["cached"])
            with self.assertRaisesRegex(ValueError, "budget"):
                sim.run(dict(base, height=50))
            sim.allow_more_solving(5)
            self.assertFalse(sim.run(dict(base, height=50))["checks"].get("cached"))
        finally:
            Path(".panda/solve-budget.json").unlink(missing_ok=True)

    def test_result_cache(self):
        # An identical study republishes its stored result; any input change or cache=False solves again.
        export_step(Box(10, 10, 40), "out/step/cachebar.step")
        info = sim.inspect_part("cachebar")
        base = dict(part="cachebar", revision=info["revision"], type="Drop", material=dict(name="T", E=2000, nu=0.3, density=1.2, strength=40),
                    mesh="Coarse", height=50, axis="-Z", conditions=[], title="first")
        first = sim.run(base)
        again = sim.run(dict(base, title="again"))
        self.assertTrue(again["checks"].get("cached"))
        self.assertEqual(again["metrics"], first["metrics"])
        self.assertEqual(sim.read("summary.json")["study"]["title"], "again")
        peaks = sim.extremes()["Peak stress"]
        self.assertAlmostEqual(peaks["max"], max(sim.read("result.json")["fields"][0]["values"]))
        self.assertEqual(len(peaks["max_at"]), 3)
        self.assertIn("largest_motion", peaks)
        self.assertFalse(sim.run(dict(base, height=60))["checks"].get("cached"))
        self.assertFalse(sim.run(dict(base, cache=False))["checks"].get("cached"))

    def test_drop_friction_and_yield(self):
        export_step(Box(10, 10, 40), "out/step/dropbar2.step")
        info = sim.inspect_part("dropbar2")
        card = dict(name="T", E=2000, nu=0.0, density=1.2, strength=40)
        base = dict(part="dropbar2", revision=info["revision"], type="Drop", material=card, mesh="Coarse", height=100, conditions=[])
        # Glancing landing at 45°: the face slides the whole time, so the friction impulse is mu
        # times the normal impulse (Coulomb), and the normal rebound matches the frictionless one.
        slide = sim.run(dict(base, axis=[1, 0, -1], floor="-Z", friction=0.2))
        d = slide["checks"]["drop"]
        self.assertAlmostEqual(d["tangentialImpulse"] / d["normalImpulse"], 0.2, delta=0.02)
        self.assertLess(d["momentumError"], 1e-3)
        self.assertGreater(slide["metrics"]["Slide on floor mm"], 0)
        # Yield below the elastic impact stress rho c v (2.2 MPa): stress caps at yield, the bar
        # keeps a permanent set and barely bounces.
        soft = sim.run(dict(base, axis="-Z", friction=0, yieldMPa=1.2))
        x = soft["metrics"]
        self.assertAlmostEqual(x["Peak stress MPa"], 1.2, delta=0.02)
        self.assertGreater(x["Permanent strain %"], 0.2)
        self.assertLess(x["Restitution"], 0.4)
        self.assertLess(soft["checks"]["drop"]["momentumError"], 1e-6)

    def test_natural_convection(self):
        # Heated aluminium plate standing in still air: heat out equals heat in, vertical faces get
        # Churchill-Chu at the solved temperature, and the top (hot, facing up) beats the bottom.
        export_step(Box(30, 3, 30), "out/step/natplate.step")
        info = sim.inspect_part("natplate")
        front = min(info["faces"], key=lambda f: f["center"][1])["id"]
        r = sim.run(dict(part="natplate", revision=info["revision"], type="Thermal", material="AL7075", mesh="Coarse",
                         conditions=[dict(kind="heat", face=front, value=0.5), dict(kind="natural", ambient=25)]))
        c = r["checks"]
        self.assertAlmostEqual(c["naturalConvectionW"], 0.5, delta=1e-4)
        dT = r["metrics"]["Peak °C"] - 25
        tf = 25 + dT / 2
        k, nu = 0.0241 + 7.6e-5 * tf, 1.33e-5 + 9e-8 * tf
        ra = 9.80665 / (tf + 273.15) * dT * 0.03**3 / (nu * nu / 0.71)
        h = (0.825 + 0.387 * ra ** (1 / 6) / (1 + (0.492 / 0.71) ** (9 / 16)) ** (8 / 27)) ** 2 * k / 0.03
        faces = {f["kind"]: f for f in c["naturalConvection"]}
        vertical = [f["h"] for f in c["naturalConvection"] if f["kind"] == "vertical"]
        self.assertAlmostEqual(np.mean(vertical) / h, 1, delta=0.01)
        horiz = sorted(f["h"] for f in c["naturalConvection"] if f["kind"] == "horizontal")
        self.assertGreater(horiz[1], horiz[0])
        self.assertTrue(20 < dT < 40)  # about 7 W/m²K over 2000 mm²: a 0.5 W plate runs near 28 K warm

    def test_airflow_duct(self):
        # Air through a 6 mm pipe at Re about 20: fully developed Poiseuille (centre speed twice the
        # mean), Shah's entrance pressure drop, and heat carried out equal to the wall heating.
        export_step(Cylinder(3, 30, align=(Align.CENTER, Align.CENTER, Align.MIN)), "out/step/pipe.step")
        info = sim.inspect_part("pipe")
        f = info["faces"]
        inlet = min(f, key=lambda x: x["center"][2])["id"]
        outlet = max(f, key=lambda x: x["center"][2])["id"]
        wall = next(x["id"] for x in f if x["type"] == "Cylinder")
        r = sim.run(dict(part="pipe", revision=info["revision"], type="Airflow", mesh="Balanced", conditions=[
            dict(kind="inlet", face=inlet, value=0.05), dict(kind="outlet", face=outlet), dict(kind="heat", face=wall, value=0.01)]))
        x = r["metrics"]
        mean = x["Flow L/min"] / 60000 / (np.pi * 9e-6 * 0.975)  # faceted section
        self.assertAlmostEqual(x["Peak outlet speed m/s"] / (2 * mean), 1, delta=0.04)
        Re = 1.184 * mean * 0.006 / 1.85e-5
        xp = 30 / (6 * Re)
        shah = 13.74 * np.sqrt(xp) + (1.25 + 64 * xp - 13.74 * np.sqrt(xp)) / (1 + 0.00021 * xp**-2)
        self.assertAlmostEqual(x["Pressure drop Pa"] / (shah * 1.184 * mean**2 / 2), 1, delta=0.1)
        self.assertAlmostEqual(x["Energy balance %"], 100, delta=4)  # the rest conducts out of the inlet

    def test_airflow_tunnel(self):
        # Heated 30 x 30 x 3 mm aluminium plate in 0.1 m/s air: the heat leaves with the air, and the
        # mean heat transfer coefficient sits just above the laminar flat-plate value (blunt edges).
        export_step(Box(30, 30, 3), "out/step/hot.step")
        info = sim.inspect_part("hot")
        r = sim.run(dict(part="hot", revision=info["revision"], type="Airflow", material="AL6061", mesh="Coarse",
                         tunnel=dict(axis="+X", speed=0.1), conditions=[dict(kind="heat", body=0, value=2.0)]))
        x = r["metrics"]
        self.assertAlmostEqual(x["Energy balance %"], 100, delta=3)
        Re = 0.1 * 0.03 * 1.184 / 1.85e-5
        flat = 0.664 * Re**0.5 * 0.71 ** (1 / 3) * 0.026 / 0.03
        self.assertTrue(1.0 < x["Mean h W/m²K"] / flat < 1.45, x["Mean h W/m²K"] / flat)
        self.assertGreater(x["Peak °C"], 25)

    def test_sandwich_shell(self):
        # Foam-core sandwich cantilever (100 x 10 mm, 1 N tip load): core and interface shear from the
        # layered-beam formula tau = Q S / D, and the core-shear deflection the thin shell leaves out,
        # 3 D / (S L^2) with S = G d^2 / c. Low Poisson cards keep the strip free of plate twisting.
        from build123d import Face, Pos

        L, b = 100.0, 10.0
        export_step(Pos(L / 2, 0, 0) * Face.make_rect(L, b), "out/step/sandwich.step")
        sh = sim.inspect_shell("sandwich")
        root = [x["id"] for x in sh["edges"] if abs(x["center"][0]) < 1e-6]
        tip = [x["id"] for x in sh["edges"] if abs(x["center"][0] - L) < 1e-6]
        face = dict(E1=70000, E2=70000, G12=5000, nu12=0.001, Xt=600, Xc=570, Yt=600, Yc=570, S=90, ILSS=60)
        core = dict(E1=95, E2=95, G12=27, nu12=0.001, Xt=2.5, Xc=1.4, Yt=2.5, Yc=1.4, S=1.15, G13=27, G23=27, S13=1.15, S23=1.15,
                    core=True, density=0.08)
        r = sim.run(dict(part="sandwich", revision=sh["revision"], type="Shell", mesh="Balanced",
                         material=dict(name="T", E=2000, nu=0.001, density=1.2, strength=40),
                         layup=dict(plies=[dict(card=face, thickness=0.5), dict(card=core, thickness=10), dict(card=face, thickness=0.5)]),
                         conditions=[dict(kind="fixed", edge=i) for i in root] + [dict(kind="force", edge=i, axis="-Z", value=1 / len(tip)) for i in tip]))
        x, Q = r["metrics"], 1 / b
        Ef, Ec, tf, tc = 70000, 95, 0.5, 10.0
        D = Ef * 2 * ((tc / 2 + tf) ** 3 - (tc / 2) ** 3) / 3 + Ec * tc**3 / 12
        first = Ef * tf * (tc / 2 + tf / 2)
        self.assertAlmostEqual(x["Core shear ratio"] / (1.15 * D / (Q * (first + Ec * (tc / 2) ** 2 / 2))), 1, delta=0.02)
        self.assertAlmostEqual(x["Delamination ratio"] / (1.15 * D / (Q * first)), 1, delta=0.02)
        share = 3 * D / (27 * (tc + tf) ** 2 / tc * L**2)
        self.assertAlmostEqual(r["checks"]["layup"]["shearDeflection"]["ratio"] / share, 1, delta=0.02)
        self.assertEqual(r["checks"]["layup"]["governs"], "ply failure" if x["Min strength ratio"] < x["Core shear ratio"] else "core shear")

    def test_laminate_shell(self):
        # 100 x 10 mm cantilever strip, tip load: narrow-beam laminate theory w = P L^3 d11 / (3 b),
        # d the bending block of the inverted ABD matrix (includes the coupling of unsymmetric layups).
        from build123d import Face, Pos
        from simulation_shell import PLIES, _Q

        L, b = 100.0, 10.0
        export_step(Pos(L / 2, 0, 0) * Face.make_rect(L, b), "out/step/strip.step")
        sh = sim.inspect_shell("strip")
        e = sh["edges"]
        root = [x["id"] for x in e if abs(x["center"][0]) < 1e-6]
        tip = [x["id"] for x in e if abs(x["center"][0] - L) < 1e-6]
        card = dict(name="T", E=2000, nu=0.35, density=1.2, strength=40)

        def run(**extra):
            return sim.run(dict(part="strip", revision=sh["revision"], type="Shell", material=card, mesh="Balanced", conditions=[
                dict(kind="fixed", edge=i) for i in root] + [dict(kind="force", edge=i, axis="-Z", value=1 / len(tip)) for i in tip], **extra))

        def clt(plies):
            t = sum(p[2] for p in plies)
            z = np.cumsum([0] + [p[2] for p in plies]) - t / 2
            M = np.zeros((6, 6))
            for k, (name, ang, th) in enumerate(plies):
                c, s_ = np.cos(np.radians(ang)), np.sin(np.radians(ang))
                T = np.array([[c * c, s_ * s_, 2 * s_ * c], [s_ * s_, c * c, -2 * s_ * c], [-s_ * c, s_ * c, c * c - s_ * s_]])
                Rm = np.diag([1, 1, 2.0])
                Qb = np.linalg.inv(T) @ _Q(PLIES[name]) @ Rm @ T @ np.linalg.inv(Rm)
                for i, power in enumerate((1, 2, 3)):
                    block = Qb * (z[k + 1] ** power - z[k] ** power) / power
                    if i == 0:
                        M[:3, :3] += block
                    elif i == 1:
                        M[:3, 3:] += block
                        M[3:, :3] += block
                    else:
                        M[3:, 3:] += block
            return L**3 * np.linalg.inv(M)[3, 3] / (3 * b)

        plain = run(thickness=2.0)["metrics"]["Displacement mm"]
        single = run(layup=dict(plies=[dict(angle=0, thickness=2.0)]))["metrics"]["Displacement mm"]
        self.assertAlmostEqual(single / plain, 1, delta=1e-9)
        for plies in ([("CF_UD", 0, 0.25), ("CF_UD", 90, 0.25), ("CF_UD", 90, 0.25), ("CF_UD", 0, 0.25)],
                      [("CF_UD", 0, 0.5), ("CF_UD", 90, 0.5)]):
            r = run(layup=dict(plies=[dict(material=n, angle=a, thickness=t) for n, a, t in plies]))
            self.assertAlmostEqual(r["metrics"]["Displacement mm"] / clt(plies), 1, delta=0.01)
            self.assertIn("Critical ply", r["metrics"])
        # Symmetric shorthand and the Tsai-Wu check: a 45-degree ply is weaker in bending than 0.
        zero = run(layup=dict(plies=[dict(material="CF_UD", angle=0, thickness=0.5)], symmetric=True))["metrics"]["Min strength ratio"]
        skew = run(layup=dict(plies=[dict(material="CF_UD", angle=45, thickness=0.5)], symmetric=True))["metrics"]["Min strength ratio"]
        self.assertGreater(zero, 3 * skew)


if __name__ == "__main__":
    unittest.main()
