"""Additional constitutive laws and study solvers. Mechanical units are mm, N, s."""

import numpy as np
from scipy import sparse
from linsolve import splu
import skfem as fe
from skfem.helpers import ddot, sym_grad
from skfem.models.poisson import laplace, mass
import sim_progress


def _natural_faces(m, bc):
    """Surfaces cooled by still air: one record per face with its orientation and size."""
    from simulation import direction, number

    tags = bc.get("faces") or ([bc["face"]] if "face" in bc else [f["id"] for f in m.faces])
    ambient = number(bc.get("ambient", 25), "ambient °C", -100, 300)
    down = direction(bc.get("gravity", "-Z"))
    out = []
    for tag in tags:
        tri, area = m.face(dict(face=tag))
        a = np.linalg.norm(area, axis=1)
        n = area / np.maximum(a, 1e-30)[:, None]
        up = -(n @ down)  # +1: facing up
        xyz = m.p[np.unique(tri)]
        A = a.sum()
        # Edges used once bound the face: perimeter for the horizontal length A / P.
        e = np.sort(np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]), axis=1)
        uniq, count = np.unique(e, axis=0, return_counts=True)
        rim = uniq[count == 1]
        P = np.linalg.norm(m.p[rim[:, 0]] - m.p[rim[:, 1]], axis=1).sum()
        mean_up = float((up * a).sum() / A)
        tilt = np.sqrt(max(1 - mean_up**2, 0))
        height = np.ptp(xyz @ down)
        if abs(mean_up) <= 0.5:
            kind, L = "vertical", height / max(tilt, 0.5)
        else:
            kind, L = "horizontal", A / max(P, 1e-9)
        out.append(dict(face=tag, tri=tri, w=np.repeat(a[:, None] / 3, 3, axis=1), up=mean_up, tilt=tilt, kind=kind,
                        L=max(L, 1e-3) / 1000, ambient=ambient))
    return out


def _natural_film(faces, u, size):
    """Film coefficients W/m²K from standard correlations at each face's mean temperature.

    Vertical and tilted up to 60° (g cos theta): Churchill-Chu, all Ra. Horizontal, hot facing up
    or cold facing down: Lloyd-Moran 0.54 Ra^1/4 (0.15 Ra^1/3 above 1e7), with Raithby-Hollands'
    low-Ra form below 1e4; the other side: 0.52 Ra^1/5. Air properties at the film temperature."""
    film, heat = np.zeros(size), np.zeros(size)
    hs = []
    for f in faces:
        ts = float((u[f["tri"]] * f["w"]).sum() / f["w"].sum())
        dT = ts - f["ambient"]
        tf = 0.5 * (ts + f["ambient"])
        k = 0.0241 + 7.6e-5 * tf
        nu = 1.33e-5 + 9.0e-8 * tf
        pr = 0.71
        L = f["L"]
        g = 9.80665 * max(f["tilt"], 0.5) if f["kind"] == "vertical" else 9.80665
        ra = max(g * abs(dT) / (tf + 273.15) * L**3 / (nu * nu / pr), 1e-6)
        if f["kind"] == "vertical":
            nu_l = (0.825 + 0.387 * ra ** (1 / 6) / (1 + (0.492 / pr) ** (9 / 16)) ** (8 / 27)) ** 2
        elif (f["up"] > 0) == (dT > 0):
            nu_l = 0.15 * ra ** (1 / 3) if ra > 1e7 else (0.54 * ra**0.25 if ra > 1e4 else max(0.54 * ra**0.25, 0.96 * ra ** (1 / 6)))
        else:
            nu_l = 0.52 * ra**0.2
        h = nu_l * k / L
        hs.append(h)
        wh = f["w"] * 1e-6 * h  # W/K per node share (areas in mm²)
        np.add.at(film, f["tri"], wh)
        np.add.at(heat, f["tri"], wh * f["ambient"])
    return film, heat, hs


def heat_solution(m, study):
    """P1 conduction with lumped boundary fluxes and optional backward Euler."""
    from simulation import number, material

    mat = material(study) if study.get("material") else {}
    k = number(study.get("conductivity", mat.get("conductivity", 0)), "conductivity (W/m K)", 1e-10)
    basis = fe.Basis(fe.MeshTet(m.p.T, m.t.T), fe.ElementTetP1())
    K = fe.asm(laplace, basis) * (k / 1000)
    heat, film, emission = np.zeros((3, len(m.p)))
    prescribed = np.full_like(heat, np.nan)
    source = 0.0
    natural = []
    for bc in study["conditions"]:
        kind = bc["kind"]
        if kind == "natural":
            natural += _natural_faces(m, bc)
            continue
        tri, area = m.face(bc)
        value = number(bc["value"], "thermal condition")
        weights = np.linalg.norm(area, axis=1)[:, None] / 3
        if kind == "temperature":
            nodes = np.unique(tri)
            if np.any(np.isfinite(prescribed[nodes]) & (prescribed[nodes] != value)):
                raise ValueError("Different temperatures share a node. Pick disjoint faces.")
            prescribed[nodes] = number(value, "temperature", -273.15)
        elif kind == "heat":
            source += value
            np.add.at(heat, tri, weights * value / (3 * weights.sum()))
        elif kind in ("convection", "radiation"):
            ambient = number(bc["ambient"], "ambient °C", -273.15)
            if kind == "convection":
                h = weights * 1e-6 * number(value, "film coefficient", 1e-12)
                np.add.at(film, tri, h)
                np.add.at(heat, tri, h * ambient)
            else:
                e = weights * 5.670374419e-14 * number(value, "emissivity", 1e-12, 1.0)
                np.add.at(emission, tri, e)
                np.add.at(heat, tri, e * (ambient + 273.15) ** 4)
        else:
            raise ValueError("Unknown heat condition.")
    fixed = np.isfinite(prescribed)
    free = ~fixed
    transient = "dt" in study
    if not (fixed.any() or film.any() or emission.any() or transient or natural):
        raise ValueError("Set a temperature or heat sink for steady conduction.")
    u = np.full_like(heat, number(study.get("initial", 20), "initial °C", -273.15))
    K += sparse.diags(film)
    steps = 1
    if transient:
        dt = number(study["dt"], "dt", 1e-12)
        steps = int(number(study["steps"], "steps", 1, 1000))
        cp = number(study.get("specificHeat", mat.get("specificHeat", 0)), "specific heat J/kg K", 1e-12)
        density = number(mat.get("density", study.get("density", 0)), "density g/cm³", 1e-12)
        capacity = fe.asm(mass, basis) * (cp * density * 1e-6 / dt)
        K += capacity
    solve = None
    history = []
    for step in range(steps):
        if transient:
            sim_progress.step(step / steps, f"Time step {step + 1} of {steps}")
        rhs = heat + capacity @ u if transient else heat
        u[fixed] = prescribed[fixed]
        if free.any():
            for _ in range(60):
                kelvin = u + 273.15
                if natural:
                    # Natural-convection coefficients follow the surface temperature: refresh them
                    # each iteration (weak dependence, about dT^0.25, so this settles quickly).
                    film_n, heat_n, hs = _natural_film(natural, u, len(u))
                    Kn, rhs_n = K + sparse.diags(film_n), rhs + heat_n
                    solve = None
                else:
                    Kn, rhs_n = K, rhs
                residual = (Kn @ u + emission * kelvin**4 - rhs_n)[free]
                if np.linalg.norm(residual) < 1e-10 * max(1.0, np.linalg.norm(rhs_n)):
                    break
                if solve is None or emission.any():
                    jac = Kn + sparse.diags(4 * emission * kelvin**3)
                    solve = None  # free the old factors before making new ones
                    solve = splu(jac[free][:, free])
                u[free] -= solve.solve(residual)
                if u.min() < -273.15 or not np.isfinite(u).all():
                    raise ValueError("Nonphysical temperature. Check heat loads and time step.")
            else:
                raise ValueError("Radiation balance did not converge.")
        if transient:
            history.append([dt * (step + 1), u.min(), u.max()])
    if transient:
        m.checks["temperatures"] = history
    if natural:
        m.checks["naturalConvection"] = [dict(face=f["face"], kind=f["kind"], lengthMM=f["L"] * 1000, h=float(hf)) for f, hf in zip(natural, hs)]
        m.checks["naturalConvectionW"] = float(sum(hf * 1e-6 * (f["w"] * (u[f["tri"]] - f["ambient"])).sum() for f, hf in zip(natural, hs)))
    m.interior={"Temperature":u}
    m.checks["conductivity"] = k
    return u, {"Peak °C": u.max(), "Minimum °C": u.min(), "Heat input W": source}


def nonlinear(basis, T, F, lam, mu, steps, lifted=None, enforced_faces=(), stiffening=(0.0, 0.0)):
    """Total Lagrangian compressible hyperelastic solid under reference loads and enforced displacements.

    W = mu/2 (I1-3) + c2 (I1-3)^2 + c3 (I1-3)^3 - mu lnJ + lam/2 lnJ^2: neo-Hookean plus Yeoh
    terms (stiffening = (c2, c3) in MPa) for elastomers like TPU that stiffen at large stretch.

    Returns u, Cauchy stress, iterations, residual and a load curve (one row per increment)."""
    from simulation import number

    steps = int(number(steps, "load increments", 1, 60))
    c2, c3 = (float(v) for v in stiffening)
    from fastasm import Kernel

    kernel = Kernel(basis)
    I3 = np.eye(3)
    lifted = np.zeros(T.shape[0]) if lifted is None else lifted
    q = np.zeros(T.shape[1])
    Ff = F.ravel()
    rhs = T.T @ Ff
    scale = max(np.linalg.norm(rhs), 1e-300)

    def state(x, ratio):
        H = I3 + kernel.grad(T @ x + ratio * lifted)  # (e, q, i, l)
        J = np.linalg.det(H)
        if np.any(J <= 0):
            return None
        B = np.linalg.inv(H).swapaxes(-1, -2)  # F^-T
        coeff = lam * np.log(J) - mu
        x1 = np.maximum(np.einsum("...il,...il->...", H, H) - 3, 0)
        w1 = mu + 4 * c2 * x1 + 6 * c3 * x1**2  # 2 dW/dI1
        P = w1[..., None, None] * H + coeff[..., None, None] * B
        full = kernel.vector(P)
        return H, J, B, coeff, P, T.T @ full, full, w1, 8 * c2 + 24 * c3 * x1

    iterations, curve, norm = 0, [], 0.0

    def increment(q0, guess, ratio):
        """Newton at one load level. Returns (q, state, norm, newton steps) or None if it fails."""
        nonlocal iterations
        for start in (guess, q0):
            current = state(start, ratio) if start is not None else None
            if current is not None:
                x = start.copy()
                break
        else:
            return None
        res = np.inf
        for it in range(25):
            H, J, B, coeff, P, internal, full, w1, w11 = current
            error = rhs * ratio - internal
            res = np.linalg.norm(error)
            tol = 1e-7 * (max(np.linalg.norm(rhs) * ratio, np.linalg.norm(full - Ff * ratio), 1e-300) if lifted.any() else scale * ratio)
            if res <= tol:
                return x, current, res, it
            # d P_il / d H_jk for compressible neo-Hookean plus Yeoh terms.
            C = (w1[..., None, None, None, None] * np.einsum("ij,lk->iljk", I3, I3)[None, None]
                 + w11[..., None, None, None, None] * np.einsum("...il,...jk->...iljk", H, H)
                 + lam * np.einsum("...il,...jk->...iljk", B, B)
                 - coeff[..., None, None, None, None] * np.einsum("...ik,...jl->...iljk", B, B))
            A = T.T @ kernel.matrix(C) @ T
            try:
                delta = splu(A.tocsc()).solve(error)
            except RuntimeError:
                return None
            iterations += 1
            for step in 0.5 ** np.arange(12):
                trial = state(x + step * delta, ratio)
                if trial and np.linalg.norm(rhs * ratio - trial[5]) < res:
                    x = x + step * delta
                    current = trial
                    break
            else:
                return None
        return None

    # Adaptive load stepping: halve the increment when one fails (inverted elements, a stalled
    # line search or no convergence), grow it again after easy increments. Large rotations of
    # thin flexible parts (straps, living hinges, tethers) need this.
    base = 1.0 / steps
    dr, done, prev_dr, cuts, k = base, 0.0, None, 0, 0
    q_last = None
    while done < 1 - 1e-12:
        dr = min(dr, 1 - done)
        ratio = done + dr
        guess = q + (q - q_last) * (dr / prev_dr) if q_last is not None else q
        out = increment(q, guess, ratio)
        if out is None:
            cuts += 1
            dr /= 2
            if dr < base / 256 or cuts > 40:
                if done >= 0.5:
                    break  # keep the last converged state: results at that fraction of the load are still useful
                hint = "Reduce the enforced displacement" if lifted.any() else "Reduce the load or enforce a displacement instead (force control cannot pass a snap-through or a buckle)"
                raise ValueError(f"Nonlinear solve stopped at {100 * done:.0f}% of the load. {hint}, or refine the thin region.")
            continue
        q_last, q, current, norm, newton = q, out[0], out[1], out[2], out[3]
        prev_dr, done, k = dr, ratio, k + 1
        if newton <= 5:
            dr = min(dr * 1.5, base)
        H, J, B, coeff, P, internal, full, w1, w11 = current
        u = (T @ q + ratio * lifted).reshape(-1, 3)
        reaction = (current[6] - Ff * ratio).reshape(-1, 3)
        row = dict(step=k, ratio=float(ratio), displacement=float(np.linalg.norm(u, axis=1).max()))
        if enforced_faces:
            nodes, i, axis = enforced_faces[0]
            sign = -1 if axis.startswith("-") else 1
            row["travel"] = float(abs(lifted.reshape(-1, 3)[nodes, i]).max() * ratio)
            row["force"] = float(reaction[nodes, i].sum() * sign)
        else:
            loaded = np.abs(F).sum(axis=1) > 0
            row["travel"] = float(np.linalg.norm(u[loaded], axis=1).mean()) if loaded.any() else row["displacement"]
            row["force"] = float(np.linalg.norm(F.sum(axis=0)) * ratio)
        curve.append(row)
        sim_progress.step(done, f"{cuts} smaller load step{'s' * (cuts > 1)} so far" if cuts else "Ramping up the load")
    if cuts:
        curve[-1]["cuts"] = cuts
    if done < 1 - 1e-12:
        curve[-1]["reached"] = float(done)
    stress = np.moveaxis(np.einsum("...ik,...jk->...ij", P, H) / J[..., None, None], (2, 3), (0, 1))
    return T @ q + done * lifted, stress, iterations, norm / scale, curve


def orthotropic(data):
    """Reciprocal engineering compliance in global XYZ. Shears ordered XY,YZ,XZ."""
    E, G, nu = [np.array(data[k], dtype=float) for k in ("E", "G", "nu")]
    if any(v.shape != (3,) or not np.isfinite(v).all() for v in (E, G, nu)) or min(*E, *G) <= 0:
        raise ValueError("Check orthotropic E, G and nu triples.")
    compliance = np.diag(1 / np.r_[E, G])
    for i, j, v in zip([0, 1, 0], [1, 2, 2], nu):
        compliance[i, j] = compliance[j, i] = -v / E[i]
    if np.linalg.eigvalsh(compliance).min() <= 0:
        raise ValueError("Orthotropic compliance must be positive definite.")
    C = np.linalg.inv(compliance)

    def stress(e):
        strain = np.array([e[0, 0], e[1, 1], e[2, 2], 2 * e[0, 1], 2 * e[1, 2], 2 * e[0, 2]])
        x, y, z, xy, yz, xz = np.einsum("ij,j...->i...", C, strain)
        return np.array([[x, xy, xz], [xy, y, yz], [xz, yz, z]])

    @fe.BilinearForm
    def form(u, v, w):
        return ddot(stress(sym_grad(u)), sym_grad(v))

    return form, stress


def fatigue(study, peak, surface, motion, mat):
    """Proportional cycles. Mean stress correction requires signed tensile mean input."""
    from simulation import number, scalar_field

    high, low = (number(study[k], k, 1e-10) for k in ("stress1", "stress2"))
    n1, n2 = (number(study[k], k, 1) for k in ("cycles1", "cycles2"))
    if high <= low or n1 >= n2:
        raise ValueError("Enter a decreasing S–N curve.")
    blocks = study.get("blocks", [dict(scale=1, cycles=1)])
    if "historyMPa" in study:
        import rainflow
        seq=np.asarray(study["historyMPa"],float)
        if seq.ndim!=1 or len(seq)<3 or not np.isfinite(seq).all():
            raise ValueError("Supply signed proportional hot-spot stresses in MPa.")
        blocks=[dict(scale=r/(2*peak),cycles=n,mean=max(0,mean)) for r,mean,n,_,_ in rainflow.extract_cycles(seq) if r>0]
    if not blocks:
        raise ValueError("Supply fatigue blocks.")
    exponent = np.log(n2 / n1) / np.log(low / high)
    damage = np.zeros(len(surface) + 1)
    cycles = 0
    for block in blocks:
        count = number(block["cycles"], "cycles", .5)
        mean = number(block.get("mean", 0), "uniform tensile mean MPa", 0)
        ultimate = number(study.get("ultimate", mat.get("ultimate", 0)), "ultimate MPa", 0)
        if mean and mean >= ultimate:
            raise ValueError("Goodman correction needs ultimate strength above tensile mean stress.")
        scale = number(block["scale"], "amplitude scale", 1e-12) / (1 - mean / ultimate if mean else 1)
        if not low <= scale * peak <= high:
            raise ValueError("Supply S–N data spanning all corrected peak amplitudes.")
        life = n1 * (np.clip(np.r_[surface, peak] * scale, low, high) / high) ** exponent
        damage += count / life
        cycles += count
    return scalar_field("Fatigue life", "cycles", cycles / damage[:-1], motion, True), {
        "Cycles at peak": cycles / damage[-1],
        "Damage per block set": damage[-1],
    }


def contact(m, stops, T, A, rhs, cache=None):
    """One-sided springs to ground. Update the engaged set until consistent."""
    D = sparse.vstack([s[0] for s in stops], format="csr")
    B = D @ T
    stiffness = np.concatenate([s[1] for s in stops])
    gaps = np.concatenate([np.full_like(k, g) for _, k, g in stops])
    active = np.zeros(len(gaps), bool)
    for _ in range(30):
        k = stiffness * active
        key = active.tobytes()
        factor = cache.get(key) if cache is not None else None
        if factor is None:
            factor = splu((A + B.T @ sparse.diags(k) @ B).tocsc())
            if cache is not None and len(cache) < 2:
                cache[key] = factor
        q = factor.solve(rhs + B.T @ (k * gaps))
        penetration = B @ q - gaps
        engaged = penetration > 0
        if np.array_equal(engaged, active):
            m.checks.update(contactForce=float(k @ penetration), penetration=max(0.0, penetration.max()))
            return q, D.T @ (k * penetration)
        active = engaged
    raise ValueError("Stop contact did not converge. Check stiffness, gap and axis.")


def sweep(m, study, T, F, eig, vec):
    """Modal superposition of in-phase sinusoidal force amplitudes."""
    from simulation import number, scalar_field

    damping = number(study["damping"], "modal damping", 1e-6, 1)
    frequencies = np.asarray(study["frequencies"], float)
    if (
        frequencies.ndim != 1
        or not 1 <= len(frequencies) <= 500
        or not np.isfinite(frequencies).all()
        or frequencies.min() <= 0
        or np.any(np.diff(frequencies) <= 0)
    ):
        raise ValueError("Choose 1–500 increasing frequencies in Hz.")
    projections = vec.T @ (T.T @ F.ravel())
    if not np.linalg.norm(projections):
        raise ValueError("No modes excited.")
    shapes = (T @ vec).reshape(-1, 3, len(eig))[m.boundary]
    history = []
    peak = 0
    for hz in frequencies:
        w = 2 * np.pi * hz
        q = projections / (eig - w * w + 2j * damping * w * np.sqrt(eig))
        u = shapes @ q
        # Largest trajectory radius from real and imaginary vectors at each point.
        a, b = u.real, u.imag
        x, y, z = np.sum(a * a, 1), np.sum(b * b, 1), np.sum(a * b, 1)
        amp = np.sqrt((x + y + np.hypot(x - y, 2 * z)) / 2)
        history.append([hz, amp.max()])
        if amp.max() > peak:
            peak, best, at = amp.max(), amp, hz
    if peak == 0:
        raise ValueError("No surface response.")
    m.checks["response"] = history
    return [scalar_field("Peak amplitude", "mm", best)], {
        "Amplitude mm": peak,
        "At Hz": at,
        "Mode 1 Hz": np.sqrt(eig[0]) / (2 * np.pi),
        "Last mode Hz": np.sqrt(eig[-1]) / (2 * np.pi),
    }


class J2Body:
    """Small-strain J2 plasticity with linear isotropic hardening, as a body law for other solvers
    (contact). evaluate(u) returns the internal force of the full displacement from the last
    committed state; matrix() is the consistent tangent there; commit() accepts the step."""

    def __init__(self, basis, lam, mu, initial, hardening, extra=None):
        from fastasm import Kernel

        self.kernel, self.lam, self.mu = Kernel(basis), lam, mu
        self.initial, self.hardening, self.extra = initial, hardening, extra
        shape = basis.dx.shape
        self.shape, self.unit = shape, np.eye(3)[:, :, None, None]
        self.plastic_strain = np.zeros((3, 3, *shape))
        self.accumulated = np.zeros(shape)

    def evaluate(self, u):
        lam, mu, unit, h = self.lam, self.mu, self.unit, self.hardening
        g = np.moveaxis(self.kernel.grad(u), (2, 3), (0, 1))
        elastic = (g + g.swapaxes(0, 1)) / 2 - self.plastic_strain
        trial = 2 * mu * (elastic - unit * np.trace(elastic) / 3)
        equivalent = np.sqrt(1.5 * ddot(trial, trial))
        safe = np.maximum(equivalent, 1e-14)
        normal = 1.5 * trial / safe
        gamma = np.maximum(equivalent - self.initial - h * self.accumulated, 0) / (3 * mu + h)
        self.stress = trial - 2 * mu * gamma * normal + (lam + 2 * mu / 3) * unit * np.trace(elastic)
        self.normal, self.gamma, self.ratio = normal, gamma, gamma / safe
        force = self.kernel.vector(np.moveaxis(self.stress, (0, 1), (2, 3)))
        return force if self.extra is None else force + self.extra @ u

    def matrix(self):
        from fastasm import tangent as probe

        lam, mu, unit, h = self.lam, self.mu, self.unit, self.hardening
        normal, gamma, ratio = self.normal, self.gamma, self.ratio

        if not hasattr(self, "elastic"):
            from fastasm import isotropic

            self.elastic = self.kernel.matrix(isotropic(lam, mu, self.shape))
            if self.extra is not None:
                self.elastic = self.elastic + self.extra
        # Only yielding elements differ from the elastic stiffness: assemble their correction alone.
        plastic = np.flatnonzero((gamma > 0).any(axis=1))
        if not len(plastic):
            return self.elastic
        normal, gamma, ratio = normal[:, :, plastic], gamma[plastic], ratio[plastic]
        shape = (len(plastic), self.shape[1])

        def correction_of(strain):
            dev = strain - np.trace(strain) * unit / 3
            correction = 4 * mu**2 * ((gamma > 0) / (3 * mu + h) - ratio)
            return -6 * mu**2 * ratio * dev - correction * normal * ddot(normal, strain)

        return self.elastic + self.kernel.subset(probe(correction_of, shape), plastic)

    def commit(self):
        self.accumulated = self.accumulated + self.gamma
        self.plastic_strain = self.plastic_strain + self.gamma * self.normal

    def snapshot(self):
        return dict(stress=self.stress.copy(), accumulated=self.accumulated.copy())


def plastic(basis, T, F, lam, mu, study):
    """Infinitesimal J2 flow with linear isotropic hardening, monotonic load control."""
    from simulation import number

    initial = number(study["yieldMPa"], "initial yield stress MPa", 1e-8)
    hardening = number(study["hardening"], "hardening modulus MPa", 0)
    steps = int(number(study.get("increments", 8), "load increments", 2, 60))
    unit = np.eye(3)[:, :, None, None]
    rhs = T.T @ F.ravel()
    q = np.zeros(T.shape[1])
    prior = np.zeros_like(basis.dx)
    plastic_strain = np.zeros((3, 3, *prior.shape))
    iterations = 0
    from fastasm import Kernel, tangent as probe

    kernel = Kernel(basis)

    def update(x):
        g = np.moveaxis(kernel.grad(T @ x), (2, 3), (0, 1))
        elastic = (g + g.swapaxes(0, 1)) / 2 - plastic_strain
        trial = 2 * mu * (elastic - unit * np.trace(elastic) / 3)
        equivalent = np.sqrt(1.5 * ddot(trial, trial))
        safe = np.maximum(equivalent, 1e-14)
        normal = 1.5 * trial / safe
        gamma = np.maximum(equivalent - initial - hardening * prior, 0) / (3 * mu + hardening)
        stress = trial - 2 * mu * gamma * normal + (lam + 2 * mu / 3) * unit * np.trace(elastic)

        return stress, normal, gamma, gamma / safe, T.T @ kernel.vector(np.moveaxis(stress, (0, 1), (2, 3)))

    for fraction in np.arange(1, steps + 1) / steps:
        state = update(q)
        for _ in range(30):
            stress, normal, gamma, ratio, force = state
            residual = fraction * rhs - force
            relative = np.linalg.norm(residual) / (fraction * np.linalg.norm(rhs))
            if relative < 1e-7:
                break

            def change_of(strain):
                volumetric = np.trace(strain) * unit
                dev = strain - volumetric / 3
                correction = 4 * mu**2 * ((gamma > 0) / (3 * mu + hardening) - ratio)
                change = (
                    (lam + 2 * mu / 3) * volumetric
                    + 2 * mu * (1 - 3 * mu * ratio) * dev
                    - correction * normal * ddot(normal, strain)
                )
                return change

            A = T.T @ kernel.matrix(probe(change_of, basis.dx.shape)) @ T
            delta = splu(A.tocsc()).solve(residual)
            iterations += 1
            for step in 0.5 ** np.arange(12):
                trial = update(q + step * delta)
                if np.linalg.norm(fraction * rhs - trial[-1]) < np.linalg.norm(residual):
                    state = trial
                    q += step * delta
                    break
            else:
                raise ValueError("Plastic equilibrium failed. Check for collapse and refine increments.")
        else:
            raise ValueError("Plastic equilibrium failed. Check loads and hardening.")
        prior += gamma
        plastic_strain += gamma * normal
    return T @ q, stress, iterations, relative, prior
