//! Simulation kernels for the Panda Build Python runtime (runtime/lib/native.py
//! loads this library with ctypes; without it the runtime uses numpy).
//!
//! - `closest_min`: distance from points to their nearest of k candidate
//!   triangles. The same arithmetic in the same order as printing._closest, so
//!   the result is bit for bit numpy's, without its (n * k, 3, 3) temporaries.
//! - `rays_first_hit`: first hit of each ray on a triangle soup through a
//!   bounding volume hierarchy; bit for bit printing._rays (see rays.rs).
//! - `assemble_blocks`: element stiffness blocks (fastasm.Kernel.subset), optionally
//!   summed straight into CSR values (see assemble.rs).
//! - `airflow_terms`: the Navier-Stokes element terms of simulation_airflow (see airflow.rs).
//! - `printed_step`: one pass over the integration points of a printed part per
//!   drop-test step: displacement gradient, filament-frame stress, the
//!   interlayer-aware strength ratio and von Mises stress (printing.printed_model's
//!   display and ratio). Equal to numpy's up to rounding.
//!
//! Every entry point returns 0 on success and a negative code on bad input or a
//! panic, so a fault never takes Python down; the caller then uses numpy.

pub mod airflow;
pub mod assemble;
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

/// A read-only 4-axis f64 array with numpy strides (in elements, all >= 0).
#[derive(Clone, Copy)]
pub struct Strided<'a> {
    pub data: &'a [f64],
    pub s: [usize; 4],
}

impl Strided<'_> {
    #[inline(always)]
    pub fn at(&self, a: usize, b: usize, c: usize, d: usize) -> f64 {
        self.data[a * self.s[0] + b * self.s[1] + c * self.s[2] + d * self.s[3]]
    }
}

/// A Strided view of `ptr` for `shape`, or None when a stride is negative.
unsafe fn strided<'a>(ptr: *const f64, shape: [usize; 4], strides: *const i64) -> Option<Strided<'a>> {
    let st = std::slice::from_raw_parts(strides, 4);
    if st.iter().any(|&x| x < 0) || shape.iter().any(|&n| n == 0) {
        return None;
    }
    let s = [st[0] as usize, st[1] as usize, st[2] as usize, st[3] as usize];
    let len = (0..4).map(|k| (shape[k] - 1) * s[k]).sum::<usize>() + 1;
    Some(Strided { data: std::slice::from_raw_parts(ptr, len), s })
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

/// Elements per batch when summing into CSR values (ke then holds min(ne, BATCH) blocks).
pub const BATCH: usize = 2048;

/// Element blocks of fastasm.Kernel.subset. elems / weight may be null (all elements, no
/// weight). With slot non-null, every block entry is added into data[slot[entry]] (data has
/// ndata values, zeroed by the caller) instead of being written to ke.
///
/// # Safety
/// Every pointer must be valid for the sizes above.
#[no_mangle]
pub unsafe extern "C" fn assemble_blocks(
    gw: *const f64,
    gw_strides: *const i64,
    g: *const f64,
    g_strides: *const i64,
    ne_total: usize,
    nq: usize,
    na: usize,
    elems: *const i64,
    ne: usize,
    weight: *const f64,
    c: *const f64,
    ke: *mut f64,
    slot: *const i32,
    data: *mut f64,
    ndata: usize,
    max_threads: usize,
) -> i32 {
    guarded(|| {
        let shape = [ne_total, nq, na, 3];
        let (Some(gw), Some(g)) = (strided(gw, shape, gw_strides), strided(g, shape, g_strides)) else {
            return BAD_INPUT;
        };
        let elems = (!elems.is_null()).then(|| std::slice::from_raw_parts(elems, ne));
        if let Some(list) = elems {
            if list.iter().any(|&e| e < 0 || e as usize >= ne_total) {
                return BAD_INPUT;
            }
        } else if ne != ne_total {
            return BAD_INPUT;
        }
        let inputs = assemble::Inputs {
            gw,
            g,
            nq,
            na,
            elems,
            weight: (!weight.is_null()).then(|| std::slice::from_raw_parts(weight, ne)),
            c: std::slice::from_raw_parts(c, ne * nq * 81),
        };
        let block = 9 * na * na;
        if slot.is_null() {
            let ke = std::slice::from_raw_parts_mut(ke, ne * block);
            assemble::element_blocks(&inputs, 0, ke, max_threads);
        } else {
            // Summed into CSR values a batch of elements at a time: the blocks of the whole
            // mesh never exist at once. ke holds one batch.
            let slot = std::slice::from_raw_parts(slot, ne * block);
            let data = std::slice::from_raw_parts_mut(data, ndata);
            if slot.iter().any(|&s| s < 0 || s as usize >= ndata) {
                return BAD_INPUT;
            }
            let ke = std::slice::from_raw_parts_mut(ke, ne.min(BATCH) * block);
            let mut first = 0;
            while first < ne {
                let count = (ne - first).min(BATCH);
                let part = &mut ke[..count * block];
                assemble::element_blocks(&inputs, first, part, max_threads);
                for (&s, &v) in slot[first * block..(first + count) * block].iter().zip(part.iter()) {
                    data[s as usize] += v;
                }
                first += count;
            }
        }
        OK
    })
}

/// fastasm.Kernel._pattern: the CSR pattern of COO entries and each entry's position in it.
/// indices must hold m values; the unique count is written to nnz.
///
/// # Safety
/// Every pointer must be valid for the sizes above.
#[no_mangle]
pub unsafe extern "C" fn csr_pattern(
    rows: *const i64,
    cols: *const i64,
    m: usize,
    n: usize,
    indptr: *mut i64,
    indices: *mut i32,
    slot: *mut i32,
    nnz: *mut usize,
    max_threads: usize,
) -> i32 {
    guarded(|| {
        let rows = std::slice::from_raw_parts(rows, m);
        let cols = std::slice::from_raw_parts(cols, m);
        if m >= i32::MAX as usize || n >= i32::MAX as usize || rows.iter().chain(cols).any(|&v| v < 0 || v as usize >= n) {
            return BAD_INPUT;
        }
        *nnz = assemble::csr_pattern(
            rows,
            cols,
            n,
            std::slice::from_raw_parts_mut(indptr, n + 1),
            std::slice::from_raw_parts_mut(indices, m),
            std::slice::from_raw_parts_mut(slot, m),
            max_threads,
        );
        OK
    })
}

/// simulation_airflow flow_terms: stab (ne, na, na), fe (ne, na, 3), and the tangent blocks
/// summed into jdata (ndata, zeroed by the caller) through slot (ne * (3 na)^2).
///
/// # Safety
/// Every pointer must be valid for the sizes above.
#[no_mangle]
pub unsafe extern "C" fn airflow_terms(
    g: *const f64,
    g_strides: *const i64,
    phi: *const f64,
    dx: *const f64,
    lap: *const f64,
    h: *const f64,
    ue: *const f64,
    ne: usize,
    nq: usize,
    na: usize,
    rho: f64,
    nu: f64,
    slot: *const i32,
    jdata: *mut f64,
    ndata: usize,
    stab: *mut f64,
    fe: *mut f64,
    max_threads: usize,
) -> i32 {
    guarded(|| {
        let Some(g) = strided(g, [ne, nq, na, 3], g_strides) else {
            return BAD_INPUT;
        };
        let inp = airflow::Inputs {
            g,
            phi: std::slice::from_raw_parts(phi, ne * nq * na),
            dx: std::slice::from_raw_parts(dx, ne * nq),
            lap: std::slice::from_raw_parts(lap, ne * na * na),
            h: std::slice::from_raw_parts(h, ne),
            ue: std::slice::from_raw_parts(ue, ne * na * 3),
            nq,
            na,
            rho,
            nu,
        };
        let block = 9 * na * na;
        let slot = std::slice::from_raw_parts(slot, ne * block);
        let jdata = std::slice::from_raw_parts_mut(jdata, ndata);
        if slot.iter().any(|&s| s < 0 || s as usize >= ndata) {
            return BAD_INPUT;
        }
        let stab = std::slice::from_raw_parts_mut(stab, ne * na * na);
        let fe = std::slice::from_raw_parts_mut(fe, ne * na * 3);
        let mut jb = vec![0.0f64; ne.min(BATCH) * block];
        let threads = threads_for(ne * 16, max_threads);
        let mut first = 0;
        while first < ne {
            let count = (ne - first).min(BATCH);
            let per = count.div_ceil(threads).max(1);
            let jpart = &mut jb[..count * block];
            let spart = &mut stab[first * na * na..(first + count) * na * na];
            let fpart = &mut fe[first * na * 3..(first + count) * na * 3];
            std::thread::scope(|s| {
                for (t, ((jc, sc), fc)) in jpart.chunks_mut(per * block).zip(spart.chunks_mut(per * na * na)).zip(fpart.chunks_mut(per * na * 3)).enumerate() {
                    let inp = &inp;
                    s.spawn(move || {
                        for k in 0..jc.len() / block {
                            let e = first + t * per + k;
                            airflow::element(inp, e, &mut sc[k * na * na..][..na * na], &mut fc[k * na * 3..][..na * 3], &mut jc[k * block..][..block]);
                        }
                    });
                }
            });
            for (&s, &v) in slot[first * block..(first + count) * block].iter().zip(jpart.iter()) {
                jdata[s as usize] += v;
            }
            first += count;
        }
        OK
    })
}
