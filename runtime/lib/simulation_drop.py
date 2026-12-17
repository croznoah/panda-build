"""Drop test: a free part falls onto a rigid floor and bounces off.

Implicit Newmark with Coulomb-friction penalty contact (stick and slip) on every surface node, and
optional J2 yielding of the part (yieldMPa, hardening), so flat, edge and corner drops all work from the drop direction
alone. The floor sits at the lowest point of the part along the drop direction; the part arrives
there with the free-fall speed. The time step resolves the stress wave in the elements, and the run
stops once the part has left the floor. Reports the peak von Mises stress over the whole impact,
the impact force history, contact time, peak deceleration and the rebound (restitution).
"""

import numpy as np
from scipy import sparse

from linsolve import splu
import sim_progress

G = 9806.65  # mm/s²


def drop_test(m, study, basis, K, M, mat, kernel, lam, mu, printed=None):
    from simulation import direction, number, scalar_field

    axis = direction(study.get("axis", "-Z"))  # direction of travel
    normal = direction(study.get("floor", axis))  # into the floor
    approach = float(axis @ normal)
    if approach < 0.1:
        raise ValueError("The part must move toward the floor: the drop direction and the floor direction differ by under 84°.")
    height = number(study["height"], "drop height mm", 1e-3, 1e5)
    speed = np.sqrt(2 * G * height)
    friction = number(study.get("friction", 0.3), "floor friction", 0, 2)
    rho, E = mat["density"] * 1e-9, mat["E"]
    if np.ndim(rho):
        raise ValueError("Drop tests need one material.")
    wave = np.sqrt(E / rho)  # bar wave speed, mm/s
    xyz = basis.doflocs[:, ::3].T
    n = len(xyz)
    body = None
    if study.get("yieldMPa") is not None:
        from simulation_physics import J2Body

        body = J2Body(basis, lam, mu, number(study["yieldMPa"], "initial yield stress MPa", 1e-8),
                      number(study.get("hardening", 0), "hardening modulus MPa", 0))

    # Surface nodes (corner and midside) with lumped surface areas.
    corners = m.p[m.surface]
    area = np.linalg.norm(np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), axis=1) / 2
    edge_node = {tuple(sorted(e)): len(m.p) + i for i, e in enumerate(basis.mesh.edges.T)}
    six = np.column_stack([m.surface] + [np.array([edge_node[tuple(sorted((a, b)))] for a, b in zip(m.surface[:, i], m.surface[:, (i + 1) % 3])])
                                     for i in range(3)])
    weight = np.bincount(six.ravel(), np.repeat(area / 6, 6), minlength=n)
    surface = np.flatnonzero(weight > 0)
    depth = xyz[surface] @ normal
    floor = depth.max()
    # Only nodes that can reach the floor during the impact are contact candidates.
    span = np.ptp(xyz @ normal)
    h = float(np.cbrt(np.mean(np.abs(basis.dx.sum(axis=1)))) * 1.5)
    reach = depth > floor - max(0.25 * span, 4 * h)
    cand, w = surface[reach], weight[surface[reach]]
    nc = len(cand)
    penalty = number(study.get("penalty", 20), "contact penalty", 0.1, 1e4) * E / h  # N/mm per mm² of surface
    kc = penalty * w
    # Rows per candidate: floor normal, then two tangents (friction).
    t1 = np.cross(normal, [1.0, 0, 0] if abs(normal[0]) < 0.9 else [0, 1.0, 0])
    t1 /= np.linalg.norm(t1)
    t2 = np.cross(normal, t1)
    frame = np.stack([normal, t1, t2])  # (3 rows, xyz)
    D3 = sparse.csr_matrix((np.tile(frame.ravel(), nc), (np.repeat(np.arange(3 * nc), 3),
                            np.tile(np.repeat(np.arange(3)[None], 3, axis=0).ravel(), nc) + np.repeat(3 * cand, 9))), shape=(3 * nc, 3 * n))
    Dn, Dt = D3[0::3], sparse.vstack([D3[1::3], D3[2::3]]).tocsr()  # Dt: all t1 rows then all t2 rows
    gap = floor - xyz[cand] @ normal  # >= 0, distance to the floor

    # Time step: about one element transit of the stress wave (implicit, so stable at any step).
    dt = number(study.get("dt", h / wave), "time step s", 1e-10, 0.1)
    limit = int(number(study.get("steps", 1500), "step limit", 20, 20000))
    ones = np.tile(axis, n)
    unit_n = np.tile(normal, n)
    total_mass = float(ones @ (M @ ones))  # translational mass, tonne

    # Newmark with mild high-frequency dissipation (gamma > 1/2) to damp the ringing of the
    # discrete impact front; low modes and momentum are kept.
    gamma = number(study.get("newmarkGamma", 0.6), "Newmark gamma", 0.5, 1.0)
    beta = (gamma + 0.5) ** 2 / 4
    c0 = 1 / (beta * dt**2)
    A0 = (K + c0 * M).tocsc()
    # Factor once. Floor contact on k rows is a rank-k update: A0^-1 d_r is solved once per row
    # that ever engages and reused (Woodbury), so contact changes cost no refactorization.
    lu0 = splu(A0)
    budget = int(1.5e9 / (8 * 3 * n))  # cached columns within about 1.5 GB
    D3r = D3.tocsr()
    # Cached columns A0^-1 d_r live in one block (bank) with their contact-row products DW = D bank,
    # so a change of active set only slices a small k x k block: no n x k copies per iteration.
    slot = {}
    order = []
    bank = np.empty((3 * n, 0), order="F")
    DW = np.zeros((0, 0))

    def columns_for(rows):
        nonlocal bank, DW
        missing = list(dict.fromkeys(int(r) for r in rows if int(r) not in slot))
        if missing:
            m, q = len(order), len(missing)
            if m + q > budget:
                raise ValueError("Too many surface nodes touch the floor for this mesh. Use a coarser mesh.")
            Wn = lu0.solve(D3r[missing].T.toarray())
            if m + q > bank.shape[1]:
                grown = np.empty((3 * n, min(budget, max(2 * bank.shape[1], m + q, 64))), order="F")
                grown[:, :m] = bank[:, :m]
                bank = grown
            bank[:, m:m + q] = Wn
            order.extend(missing)
            slot.update({r: m + i for i, r in enumerate(missing)})
            grown = np.zeros((m + q, m + q))
            grown[:m, :m] = DW
            grown[:, m:] = D3r[order] @ Wn
            grown[m:, :m] = D3r[missing] @ bank[:, :m]
            DW = grown
        return np.array([slot[int(r)] for r in rows], dtype=int)

    def apply_columns(slots, x):
        """W @ x for the columns in slots, without gathering them."""
        if not len(slots):
            return 0.0
        if len(slots) * 4 < len(order):  # few active columns: gathering them is cheaper
            return bank[:, slots] @ x
        full = np.zeros(len(order))
        np.add.at(full, slots, x)
        return bank[:, :len(order)] @ full

    u = np.zeros(3 * n)
    v = ones * speed
    a = np.zeros(3 * n)
    vm_peak = np.zeros(basis.dx.shape)
    # Printed parts: worst interlayer-aware strength ratio over the impact, per integration point.
    ratio_min = np.full(basis.dx.shape, np.inf) if printed else None
    layered_at = np.zeros(basis.dx.shape, bool) if printed else None
    history, touched, left, peak_force, peak_step, first_touch = [], False, 0, 0.0, 0, None
    settle = study.get("steps") is None  # an explicit step limit always runs in full
    best_u = u
    p_last = np.zeros(nc)
    slid = np.zeros(nc)
    relief = np.zeros(3 * n)
    tangential_impulse = np.zeros(2)
    # Moving average over 4 steps (about 4 element transits of the stress wave): removes the
    # step-to-step ringing of the discrete contact front, like a crash-test channel filter.
    window = int(number(study.get("filterSteps", 4), "filter steps", 1, 50))
    recent_u, recent_f, recent_vm, raw_peak = [u] * window, [0.0] * window, [np.zeros(basis.dx.shape)] * window, 0.0
    for step in range(1, limit + 1):
        if step % 10 == 1:
            sim_progress.step(None, f"Step {step}, " + ("rebounding" if left else "impact" if touched else "falling"))
        pred = u + dt * v + dt**2 * (0.5 - beta) * a
        base = c0 * (M @ pred)
        tprev = (Dt @ u).reshape(2, nc).T
        active = (Dn @ pred - gap) > 0
        # Coulomb friction as an implicit tangential damper: force mu p (last step) against the
        # new tangential velocity, scaled by its last magnitude (regularized near sticking).
        # In displacement form it is a spring of stiffness k_eta toward g_t, so it joins the
        # contact rows of the Woodbury solve and stays stable at any friction level.
        vt = (Dt @ v).reshape(2, nc).T
        speed_t = np.linalg.norm(vt, axis=1)
        k_eta = np.minimum(friction * p_last / np.maximum(speed_t, 1e-3 * speed) * dt * gamma * c0, kc)
        g_t = (Dt @ pred).reshape(2, nc).T - (Dt @ (v + dt * (1 - gamma) * a)).reshape(2, nc).T / (dt * gamma * c0)
        cache_key, new = None, pred
        xs, fs = [], []
        solved_for = None
        for outer in range(40):
            # The friction corrector changes only contact terms: the free solve is reused unless the
            # plastic relief moved.
            if solved_for is None or solved_for is not relief:
                y0 = lu0.solve(base + relief)
                solved_for = relief
            for it in range(60):
                idx = np.flatnonzero(active)
                key = idx.tobytes()
                if key != cache_key:
                    grip = idx[k_eta[idx] > 0] if friction else idx[:0]
                    rows = np.concatenate([3 * idx, 3 * grip + 1, 3 * grip + 2])
                    slots = columns_for(rows)
                    Da = D3r[rows]
                    S = DW[np.ix_(slots, slots)]
                    k = np.concatenate([kc[idx], k_eta[grip], k_eta[grip]])
                    g = np.concatenate([gap[idx], g_t[grip, 0], g_t[grip, 1]])
                    zy = Da @ y0
                    cache_key = key
                if len(rows):
                    z = np.linalg.solve(np.eye(len(rows)) + S * k[None, :], zy + S @ (k * g))
                    new = y0 - apply_columns(slots, k * (z - g))
                else:
                    new = y0
                pen = Dn @ new - gap
                now = pen > 0
                if it > 8:
                    now |= active  # a grazing node that keeps flipping stays engaged (tiny tension at most)
                if np.array_equal(now, active):
                    break
                active = now
            else:
                raise ValueError("Floor contact did not settle. Use a smaller time step.")
            p_n = kc * np.maximum(pen, 0)
            if friction and outer == 0:
                # Corrector: friction from the mean normal force over the step, one more solve.
                k_eta = np.minimum(friction * 0.5 * (p_last + p_n) / np.maximum(speed_t, 1e-3 * speed) * dt * gamma * c0, kc)
                cache_key = None
                continue
            if body is None:
                break
            out = K @ new - body.evaluate(new)
            change = np.linalg.norm(out - relief) / max(np.linalg.norm(c0 * (M @ (new - u))), 1e-30)
            # Anderson acceleration of the plastic-force fixed point (elastic-predictor iterations
            # alone contract slowly where the material flows).
            xs.append(relief), fs.append(out - relief)
            xs, fs = xs[-6:], fs[-6:]
            if len(fs) > 1:
                dF = np.column_stack([fs[i + 1] - fs[i] for i in range(len(fs) - 1)])
                dX = np.column_stack([xs[i + 1] - xs[i] for i in range(len(xs) - 1)])
                coef = np.linalg.lstsq(dF, fs[-1], rcond=None)[0]
                relief = relief + fs[-1] - (dX + dF) @ coef
            else:
                relief = out
            cache_key = None
            if change < 1e-6:
                break
        else:
            raise ValueError("Yielding during the impact did not converge. Use a smaller time step.")
        tpos = (Dt @ new).reshape(2, nc).T
        slip_force = -k_eta[:, None] * (tpos - g_t) * (active & (k_eta > 0))[:, None] if friction else np.zeros((nc, 2))
        if body is not None:
            body.evaluate(new)
            body.commit()
        slid += np.where(active, np.linalg.norm(tpos - tprev, axis=1), 0.0)
        p_last = p_n
        force_nodes = p_n
        tangential_impulse += slip_force.sum(axis=0) * dt * bool(friction)
        acc = c0 * (new - pred)
        v = v + dt * ((1 - gamma) * a + gamma * acc)
        u, a = new, acc
        raw = float(force_nodes.sum())
        raw_peak = max(raw_peak, raw)
        recent_u, recent_f = (recent_u + [u])[-window:], (recent_f + [raw])[-window:]
        force = float(np.mean(recent_f)) if raw > 0 or any(recent_f) else 0.0
        smooth = sum(recent_u) / len(recent_u)
        # Rigid-body velocity along the floor normal (momentum / mass).
        vel = float(unit_n @ (M @ v)) / total_mass
        if printed is not None and printed.get("step") and printed["step"](kernel, smooth, ratio_min, layered_at, vm_peak):
            vm = None  # ratio_min, layered_at and vm_peak updated in one pass (native.printed_step)
        elif printed is not None:
            H = kernel.grad(smooth)
            e = np.moveaxis((H + H.swapaxes(-1, -2)) / 2, (-2, -1), (0, 1))
            phase = printed["display"](e)  # filament stress in walls and skins, homogenized in the infill (as Static)
            ratio, layered = printed["ratio"](phase)
            worse = ratio < ratio_min
            ratio_min = np.where(worse, ratio, ratio_min)
            layered_at = np.where(worse, layered, layered_at)
            sdev = phase - np.eye(3)[:, :, None, None] * np.trace(phase) / 3
            vm = np.sqrt(1.5 * (sdev * sdev).sum(axis=(0, 1)))
        elif body is None:
            H = kernel.grad(smooth)
            e = (H + H.swapaxes(-1, -2)) / 2
            tr = np.trace(e, axis1=-2, axis2=-1)
            dev = 2 * mu * (e - tr[..., None, None] * np.eye(3) / 3)
            vm = np.sqrt(1.5 * (dev * dev).sum(axis=(-2, -1)))
        else:
            sdev = body.stress - np.eye(3)[:, :, None, None] * np.trace(body.stress) / 3
            recent_vm = (recent_vm + [np.sqrt(1.5 * (sdev * sdev).sum(axis=(0, 1)))])[-window:]
            vm = sum(recent_vm) / len(recent_vm)
        if vm is not None:
            vm_peak = np.maximum(vm_peak, vm)
        history.append(dict(t=step * dt * 1000, force=force, raw=raw, velocity=vel / 1000, penetration=float(max(pen.max(), 0))))
        if force > peak_force:
            peak_force, peak_step, best_u = force, step, smooth.copy()
        touched |= raw > 0
        if touched and first_touch is None:
            first_touch = step
        # A part that lands and keeps rocking never leaves the floor: stop once the first impact is
        # well past (4x its rise time, at least 150 steps) and the contact force has died down.
        if settle and touched and step - peak_step > max(150, 4 * (peak_step - first_touch)) and force < 0.25 * peak_force:
            m.checks["dropStillTouching"] = True
            break
        if touched and raw == 0:
            left += 1
            # Done once no surface node would reach the floor within the next 100 steps.
            closing = Dn @ v
            room = gap - Dn @ u
            if left >= 10 and vel < 0 and np.all((closing <= 0) | (room > 100 * dt * closing)):
                break
        elif touched:
            left = 0
    else:
        if not touched:
            raise ValueError("The part never reached the floor. Check the drop direction.")
        if history[-1]["raw"] > 0 or history[-1]["velocity"] > 0:
            m.checks["dropStillTouching"] = True  # rocking on the floor: peaks come from the first impacts

    forces = np.array([r["raw"] for r in history])
    in_contact = forces > 0
    contact_ms = float(in_contact.sum() * dt * 1000)
    rebound = max(-history[-1]["velocity"] * 1000, 0.0)
    impulse = float(forces.sum() * dt)
    arrival = speed * approach
    m.checks.update(dropHistory=history[: max(np.flatnonzero(in_contact).max() + 12, 1)],
                    drop=dict(dt=dt, steps=len(history), filterSteps=window, rawPeakForce=raw_peak, penaltyNPerMM3=penalty, floorAxis=normal.tolist(),
                              travelAxis=axis.tolist(), friction=friction, normalImpulse=impulse, tangentialImpulse=float(np.linalg.norm(tangential_impulse)),
                              momentumError=abs(impulse - total_mass * (arrival + rebound)) / (total_mass * arrival)))
    # Contact-zone peaks are local and mesh dependent: report the peak away from the floor too.
    points = np.asarray(basis.global_coordinates())
    depth_q = np.einsum("i...,i->...", points, normal)
    away = depth_q < floor - 2 * h
    stress = vm_peak
    element = vm_peak.max(axis=1)
    node = np.zeros(len(m.p))
    np.maximum.at(node, m.t.ravel(), np.repeat(element, 4))
    motion = best_u.reshape(-1, 3)[m.boundary]
    peak = float(stress.max())
    i, j = np.unravel_index(stress.argmax(), stress.shape)
    m.checks["peakAt"] = points[:, i, j].tolist()
    metrics = {
        "Peak stress MPa": peak,
        "Stress away from impact MPa": float(stress[away].max()) if away.any() else peak,
        "Min strength ratio": mat["strength"] / max(float(stress[away].max()) if away.any() else peak, 1e-12),
        "Impact speed m/s": speed / 1000,
        "Peak impact force N": peak_force,
        "Peak deceleration g": peak_force / total_mass / G,
        "Contact time ms": contact_ms,
        "Rebound m/s": rebound / 1000,
        "Restitution": rebound / arrival,
        "Mass g": total_mass * 1e6,
    }
    if friction and slid.max() > 0:
        metrics["Slide on floor mm"] = float(slid.max())
    fields_extra = []
    if body is not None:
        metrics["Permanent strain %"] = 100 * float(body.accumulated.max())
        acc_el = body.accumulated.max(axis=1)
        pnode = np.zeros(len(m.p))
        np.maximum.at(pnode, m.t.ravel(), np.repeat(acc_el, 4))
        fields_extra.append(scalar_field("Equivalent plastic strain", "%", 100 * pnode[m.boundary], best_u.reshape(-1, 3)[m.boundary]))
    fields = [
        scalar_field("Peak stress", "MPa", node[m.boundary], motion),
        scalar_field("Safety factor", "×", mat["strength"] / np.maximum(node[m.boundary], peak * 1e-10), motion, True),
    ] + fields_extra
    if printed is not None:
        # Interlayer-aware ratio replaces the isotropic one: layers often fail first in a drop.
        worst = ratio_min[away] if away.any() else ratio_min
        metrics["Min strength ratio"] = float(worst.min())
        flat = np.flatnonzero(away.ravel()) if away.any() else np.arange(ratio_min.size)
        m.checks["print"]["layerLimited"] = bool(layered_at.ravel()[flat[worst.argmin()]])
        rnode = np.full(len(m.p), np.inf)
        np.minimum.at(rnode, m.t.ravel(), np.repeat(ratio_min.min(axis=1), 4))
        fields[1] = scalar_field("Print strength ratio", "×", rnode[m.boundary], motion, True)
    return fields, metrics
