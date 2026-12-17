//! Simulation kernels for the Panda Build Python runtime (runtime/lib/native.py
//! loads this library with ctypes; without it the runtime uses numpy).
//!
//! - `closest_min`: distance from points to their nearest of k candidate
//!   triangles. The same arithmetic in the same order as printing._closest, so
//!   the result is bit for bit numpy's, without its (n * k, 3, 3) temporaries.
//! - `rays_first_hit`: first hit of each ray on a triangle soup through a
//!   bounding volume hierarchy; bit for bit printing._rays (see rays.rs).
//! - `printed_step`: one pass over the integration points of a printed part per
//!   drop-test step: displacement gradient, filament-frame stress, the
//!   interlayer-aware strength ratio and von Mises stress (printing.printed_model's
//!   display and ratio). Equal to numpy's up to rounding.
//!
//! Every entry point returns 0 on success and a negative code on bad input or a
//! panic, so a fault never takes Python down; the caller then uses numpy.

pub mod rays;

use std::panic::{catch_unwind, AssertUnwindSafe};
use std::thread;

const OK: i32 = 0;
const BAD_INPUT: i32 = -1;
const PANIC: i32 = -2;

fn guarded(f: impl FnOnce() -> i32) -> i32 {
    catch_unwind(AssertUnwindSafe(f)).unwrap_or(PANIC)
}

/// Threads for a job of `n` independent items.
fn threads_for(n: usize, max: usize) -> usize {
    let cpus = thread::available_parallelism().map_or(1, |c| c.get());
    let wanted = if max > 0 { max } else { cpus };
    wanted.min(cpus).min(n / 2048 + 1).max(1)
}

/// Runs `f(start, chunk)` over `out` split into contiguous chunks of `width`
/// values per item, in parallel.
fn par_chunks<T: Send>(out: &mut [T], width: usize, threads: usize, f: impl Fn(usize, &mut [T]) + Sync) {
    let items = out.len() / width;
    let per = items.div_ceil(threads.max(1)).max(1);
    thread::scope(|s| {
        for (i, chunk) in out.chunks_mut(per * width).enumerate() {
            let f = &f;
            s.spawn(move || f(i * per, chunk));
        }
    });
}

// ------------------------------------------------------------ numpy semantics

/// np.maximum: NaN if either is NaN.
#[inline]
fn np_max(a: f64, b: f64) -> f64 {
    if a.is_nan() || b.is_nan() {
        f64::NAN
    } else if a >= b {
        a
    } else {
        b
    }
}
/// np.minimum: NaN if either is NaN.
#[inline]
fn np_min(a: f64, b: f64) -> f64 {
    if a.is_nan() || b.is_nan() {
        f64::NAN
    } else if a <= b {
        a
    } else {
        b
    }
}
#[inline]
fn sub(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}
/// (a * b).sum(-1): numpy adds three elements left to right.
#[inline]
fn dot(a: [f64; 3], b: [f64; 3]) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}
#[inline]
fn norm(a: [f64; 3]) -> f64 {
    (a[0] * a[0] + a[1] * a[1] + a[2] * a[2]).sqrt()
}

// ------------------------------------------------------------ closest point

/// printing._closest for one point and one triangle.
#[inline]
pub fn closest_distance(p: [f64; 3], a: [f64; 3], b: [f64; 3], c: [f64; 3]) -> f64 {
    let ab = sub(b, a);
    let ac = sub(c, a);
    let ap = sub(p, a);
    let (d1, d2) = (dot(ab, ap), dot(ac, ap));
    let bp = sub(p, b);
    let (d3, d4) = (dot(ab, bp), dot(ac, bp));
    let cp = sub(p, c);
    let (d5, d6) = (dot(ab, cp), dot(ac, cp));
    let va = d3 * d6 - d5 * d4;
    let vb = d5 * d2 - d1 * d6;
    let vc = d1 * d4 - d3 * d2;
    let s = va + vb + vc;
    let denom = if s.abs() > 1e-30 { s } else { 1e-30 };
    let (v, w) = (vb / denom, vc / denom);
    let mut q = [a[0] + ab[0] * v + ac[0] * w, a[1] + ab[1] * v + ac[1] * w, a[2] + ab[2] * v + ac[2] * w];
    if va < 0.0 || vb < 0.0 || vc < 0.0 {
        let seg = |p0: [f64; 3], p1: [f64; 3]| {
            let d = sub(p1, p0);
            let t = np_min(np_max(dot(sub(p, p0), d) / np_max(dot(d, d), 1e-30), 0.0), 1.0);
            [p0[0] + d[0] * t, p0[1] + d[1] * t, p0[2] + d[2] * t]
        };
        let cands = [seg(a, b), seg(b, c), seg(c, a)];
        // argmin: the first smallest, or the first NaN.
        let mut best = 0;
        let mut bd = norm(sub(cands[0], p));
        if !bd.is_nan() {
            for (i, cand) in cands.iter().enumerate().skip(1) {
                let d = norm(sub(*cand, p));
                if d.is_nan() {
                    best = i;
                    break;
                }
                if d < bd {
                    bd = d;
                    best = i;
                }
            }
        }
        q = cands[best];
    }
    norm(sub(p, q))
}

/// out[i] = min over j < k of the distance from points[i] to tris[idx[i, j]].
///
/// # Safety
/// points: n * 3, tris: m * 9, idx: n * k, out: n, all valid and aligned.
#[no_mangle]
pub unsafe extern "C" fn closest_min(
    points: *const f64,
    n: usize,
    tris: *const f64,
    m: usize,
    idx: *const i64,
    k: usize,
    out: *mut f64,
    max_threads: usize,
) -> i32 {
    guarded(|| {
        if k == 0 {
            return BAD_INPUT;
        }
        let points = std::slice::from_raw_parts(points, n * 3);
        let tris = std::slice::from_raw_parts(tris, m * 9);
        let idx = std::slice::from_raw_parts(idx, n * k);
        if idx.iter().any(|&i| i < 0 || i as usize >= m) {
            return BAD_INPUT;
        }
        let out = std::slice::from_raw_parts_mut(out, n);
        let v = |t: usize, j: usize| [tris[t * 9 + j * 3], tris[t * 9 + j * 3 + 1], tris[t * 9 + j * 3 + 2]];
        par_chunks(out, 1, threads_for(n * k / 8, max_threads), |start, chunk| {
            for (o, slot) in chunk.iter_mut().enumerate() {
                let i = start + o;
                let p = [points[i * 3], points[i * 3 + 1], points[i * 3 + 2]];
                let mut best = f64::INFINITY;
                for j in 0..k {
                    let t = idx[i * k + j] as usize;
                    let d = closest_distance(p, v(t, 0), v(t, 1), v(t, 2));
                    // .min(axis=1) propagates NaN.
                    if d.is_nan() || best.is_nan() {
                        best = f64::NAN;
                    } else if d < best {
                        best = d;
                    }
                }
                *slot = best;
            }
        });
        OK
    })
}

// ------------------------------------------------------------ printed drop step

/// Per drop-test step for a printed part, at every integration point (e, q):
///   H = du/dx from u (dofs, shape gradients G), e = sym(H)
///   phase stress = R (C strain_local * phase_stiff) R^T   (printing display)
///   ratio, layered = interlayer-aware strength ratio       (printing ratio)
///   vm = von Mises of the phase stress
/// then ratio_min, layered_at = where(ratio < ratio_min, ...), vm_peak = max(vm_peak, vm).
///
/// u: 3 * nodes; dofs: nel * nloc3 (3 * scalar dof + component, as fastasm.Kernel);
/// g: nel * nq * (nloc3 / 3) * 3; r: 3 * 3; c: 6 * 6; scale, phase_stiff,
/// strong, ratio_min, vm_peak: nel * nq; layered_at: nel * nq bytes.
///
/// # Safety
/// Every pointer must be valid for the sizes above.
#[no_mangle]
pub unsafe extern "C" fn printed_step(
    u: *const f64,
    ndof: usize,
    dofs: *const i64,
    nel: usize,
    nloc3: usize,
    g: *const f64,
    nq: usize,
    r: *const f64,
    c: *const f64,
    scale: *const f64,
    phase_stiff: *const f64,
    strong: *const f64,
    x_strength: f64,
    z_strength: f64,
    ratio_min: *mut f64,
    layered_at: *mut u8,
    vm_peak: *mut f64,
    max_threads: usize,
) -> i32 {
    guarded(|| {
        if nloc3 % 3 != 0 {
            return BAD_INPUT;
        }
        let nloc = nloc3 / 3;
        let u = std::slice::from_raw_parts(u, ndof);
        let dofs = std::slice::from_raw_parts(dofs, nel * nloc3);
        if dofs.iter().any(|&d| d < 0 || d as usize >= ndof) {
            return BAD_INPUT;
        }
        let g = std::slice::from_raw_parts(g, nel * nq * nloc * 3);
        let r = std::slice::from_raw_parts(r, 9);
        let c = std::slice::from_raw_parts(c, 36);
        let pts = nel * nq;
        let scale = std::slice::from_raw_parts(scale, pts);
        let phase_stiff = std::slice::from_raw_parts(phase_stiff, pts);
        let strong = std::slice::from_raw_parts(strong, pts);
        let ratio_min = std::slice::from_raw_parts_mut(ratio_min, pts);
        let layered_at = std::slice::from_raw_parts_mut(layered_at, pts);
        let vm_peak = std::slice::from_raw_parts_mut(vm_peak, pts);
        let rr = |i: usize, j: usize| r[i * 3 + j];

        // One work item per element; outputs are split by element.
        struct Out<'a> {
            ratio: &'a mut [f64],
            layered: &'a mut [u8],
            vm: &'a mut [f64],
        }
        let threads = threads_for(pts, max_threads);
        let per = nel.div_ceil(threads).max(1);
        thread::scope(|s| {
            let mut ratio_rest = &mut ratio_min[..];
            let mut layered_rest = &mut layered_at[..];
            let mut vm_rest = &mut vm_peak[..];
            let mut e0 = 0;
            while e0 < nel {
                let e1 = (e0 + per).min(nel);
                let take = (e1 - e0) * nq;
                let (ra, rb) = ratio_rest.split_at_mut(take);
                let (la, lb) = layered_rest.split_at_mut(take);
                let (va, vb) = vm_rest.split_at_mut(take);
                ratio_rest = rb;
                layered_rest = lb;
                vm_rest = vb;
                let out = Out { ratio: ra, layered: la, vm: va };
                s.spawn(move || {
                    let mut ue = vec![0.0f64; nloc3];
                    for el in e0..e1 {
                        for (a, slot) in ue.iter_mut().enumerate() {
                            *slot = u[dofs[el * nloc3 + a] as usize];
                        }
                        for q in 0..nq {
                            let at = el * nq + q;
                            let o = at - e0 * nq;
                            // H[i][l] = sum_a ue[a, i] * G[e, q, a, l]
                            let mut h = [[0.0f64; 3]; 3];
                            let gb = (el * nq + q) * nloc * 3;
                            for a in 0..nloc {
                                let gl = [g[gb + a * 3], g[gb + a * 3 + 1], g[gb + a * 3 + 2]];
                                for (i, row) in h.iter_mut().enumerate() {
                                    let x = ue[a * 3 + i];
                                    row[0] += x * gl[0];
                                    row[1] += x * gl[1];
                                    row[2] += x * gl[2];
                                }
                            }
                            let mut eps = [[0.0f64; 3]; 3];
                            for i in 0..3 {
                                for l in 0..3 {
                                    eps[i][l] = (h[i][l] + h[l][i]) / 2.0;
                                }
                            }
                            // Filament frame: el = R^T e R.
                            let mut lo = [[0.0f64; 3]; 3];
                            for i in 0..3 {
                                for j in 0..3 {
                                    let mut sum = 0.0;
                                    for a in 0..3 {
                                        for b in 0..3 {
                                            sum += rr(a, i) * eps[a][b] * rr(b, j);
                                        }
                                    }
                                    lo[i][j] = sum;
                                }
                            }
                            let strain = [lo[0][0], lo[1][1], lo[2][2], 2.0 * lo[0][1], 2.0 * lo[1][2], 2.0 * lo[0][2]];
                            let mut sv = [0.0f64; 6];
                            for (i, sl) in sv.iter_mut().enumerate() {
                                let mut sum = 0.0;
                                for (j, st) in strain.iter().enumerate() {
                                    sum += c[i * 6 + j] * st;
                                }
                                // local(e) * scale, then display's / scale * phase_stiff.
                                *sl = sum * scale[at] / scale[at] * phase_stiff[at];
                            }
                            let [x, y, z, xy, yz, xz] = sv;
                            let loc = [[x, xy, xz], [xy, y, yz], [xz, yz, z]];
                            // Phase stress in global axes: R loc R^T.
                            let mut ph = [[0.0f64; 3]; 3];
                            for i in 0..3 {
                                for j in 0..3 {
                                    let mut sum = 0.0;
                                    for a in 0..3 {
                                        for b in 0..3 {
                                            sum += rr(i, a) * loc[a][b] * rr(j, b);
                                        }
                                    }
                                    ph[i][j] = sum;
                                }
                            }
                            // ratio(): back to the filament frame.
                            let mut sl = [[0.0f64; 3]; 3];
                            for i in 0..3 {
                                for j in 0..3 {
                                    let mut sum = 0.0;
                                    for a in 0..3 {
                                        for b in 0..3 {
                                            sum += rr(a, i) * ph[a][b] * rr(b, j);
                                        }
                                    }
                                    sl[i][j] = sum;
                                }
                            }
                            let (x, y, z) = (sl[0][0], sl[1][1], sl[2][2]);
                            let zc = np_min(z, 0.0);
                            let xs = x_strength * strong[at];
                            let zs = z_strength * strong[at];
                            let plane = (x * x + y * y + zc * zc - x * y - y * zc - x * zc + 3.0 * (sl[0][1] * sl[0][1])) / (xs * xs);
                            let zt = np_max(z, 0.0);
                            let across = (zt * zt + sl[1][2] * sl[1][2] + sl[0][2] * sl[0][2]) / (zs * zs);
                            let ratio = 1.0 / np_max(plane + across, 1e-300).sqrt();
                            if ratio < out.ratio[o] {
                                out.ratio[o] = ratio;
                                out.layered[o] = (across > plane) as u8;
                            }
                            let tr = (ph[0][0] + ph[1][1] + ph[2][2]) / 3.0;
                            let mut ss = 0.0;
                            for (i, row) in ph.iter().enumerate() {
                                for (j, &v) in row.iter().enumerate() {
                                    let d = if i == j { v - tr } else { v };
                                    ss += d * d;
                                }
                            }
                            out.vm[o] = np_max(out.vm[o], (1.5 * ss).sqrt());
                        }
                    }
                });
                e0 = e1;
            }
        });
        OK
    })
}

/// best[i], which[i]: printing._rays for origins/dirs (n * 3) and tris (m * 9).
///
/// # Safety
/// Every pointer must be valid for the sizes above.
#[no_mangle]
pub unsafe extern "C" fn rays_first_hit(
    origins: *const f64,
    dirs: *const f64,
    n: usize,
    tris: *const f64,
    m: usize,
    best: *mut f64,
    which: *mut i64,
    max_threads: usize,
) -> i32 {
    guarded(|| {
        let origins = std::slice::from_raw_parts(origins, n * 3);
        let dirs = std::slice::from_raw_parts(dirs, n * 3);
        let tris = std::slice::from_raw_parts(tris, m * 9);
        let best = std::slice::from_raw_parts_mut(best, n);
        let which = std::slice::from_raw_parts_mut(which, n);
        rays::first_hits(origins, dirs, tris, best, which, max_threads);
        OK
    })
}
