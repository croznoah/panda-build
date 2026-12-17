//! First hits of rays on a triangle soup, as printing._rays computes them
//! (Moller-Trumbore with the same arithmetic in the same order), but only for
//! triangles whose boxes the ray crosses. Bit for bit numpy's distances and
//! triangle numbers (ties go to the lowest triangle number, like argmin).

use crate::{par_chunks, threads_for};

const LEAF_SIZE: usize = 8;

pub struct Bvh {
    lo: Vec<[f64; 3]>,
    hi: Vec<[f64; 3]>,
    /// Inner: right child index (left child follows the node); leaf: first entry in `order`.
    a: Vec<u32>,
    /// Leaf: triangle count; inner: 0.
    count: Vec<u32>,
    order: Vec<u32>,
}

fn spread(mut x: u32) -> u32 {
    x &= 0x3ff;
    x = (x | (x << 16)) & 0x0300_00ff;
    x = (x | (x << 8)) & 0x0300_f00f;
    x = (x | (x << 4)) & 0x030c_30c3;
    x = (x | (x << 2)) & 0x0924_9249;
    x
}

impl Bvh {
    pub fn build(tris: &[f64]) -> Bvh {
        let m = tris.len() / 9;
        let cen: Vec<[f64; 3]> = (0..m)
            .map(|t| {
                let s = &tris[t * 9..t * 9 + 9];
                [s[0] + s[3] + s[6], s[1] + s[4] + s[7], s[2] + s[5] + s[8]]
            })
            .collect();
        let mut lo = [f64::INFINITY; 3];
        let mut hi = [f64::NEG_INFINITY; 3];
        for c in &cen {
            for k in 0..3 {
                if c[k].is_finite() {
                    lo[k] = lo[k].min(c[k]);
                    hi[k] = hi[k].max(c[k]);
                }
            }
        }
        let code = |c: [f64; 3]| {
            let mut out = 0;
            for k in 0..3 {
                let v = if hi[k] > lo[k] { (c[k] - lo[k]) / (hi[k] - lo[k]) * 1023.0 } else { 0.0 };
                let v = if v.is_finite() { v.clamp(0.0, 1023.0) as u32 } else { 0 };
                out |= spread(v) << (2 - k);
            }
            out
        };
        let mut keyed: Vec<(u32, u32)> = cen.iter().enumerate().map(|(i, &c)| (code(c), i as u32)).collect();
        keyed.sort_unstable();
        let codes: Vec<u32> = keyed.iter().map(|k| k.0).collect();
        let order: Vec<u32> = keyed.iter().map(|k| k.1).collect();
        let mut b = Bvh { lo: Vec::new(), hi: Vec::new(), a: Vec::new(), count: Vec::new(), order };
        if m > 0 {
            b.node(tris, &codes, 0, m);
        }
        b
    }

    fn node(&mut self, tris: &[f64], codes: &[u32], lo: usize, hi: usize) -> ([f64; 3], [f64; 3]) {
        let at = self.lo.len();
        self.lo.push([0.0; 3]);
        self.hi.push([0.0; 3]);
        self.a.push(0);
        self.count.push(0);
        let (bmin, bmax) = if hi - lo <= LEAF_SIZE {
            let mut bmin = [f64::INFINITY; 3];
            let mut bmax = [f64::NEG_INFINITY; 3];
            for &t in &self.order[lo..hi] {
                for v in 0..3 {
                    for k in 0..3 {
                        let x = tris[t as usize * 9 + v * 3 + k];
                        // NaN corners make the box cover everything: never skipped.
                        let (l, h) = if x.is_nan() { (f64::NEG_INFINITY, f64::INFINITY) } else { (x, x) };
                        bmin[k] = bmin[k].min(l);
                        bmax[k] = bmax[k].max(h);
                    }
                }
            }
            self.a[at] = lo as u32;
            self.count[at] = (hi - lo) as u32;
            (bmin, bmax)
        } else {
            let (ca, cb) = (codes[lo], codes[hi - 1]);
            let mid = if ca == cb {
                (lo + hi) / 2
            } else {
                let bit = 31 - (ca ^ cb).leading_zeros();
                let mask = !0u32 << bit;
                let target = (ca & mask) | (1 << bit);
                lo + codes[lo..hi].partition_point(|&c| (c & mask) < target)
            }
            .clamp(lo + 1, hi - 1);
            let (l0, l1) = self.node(tris, codes, lo, mid);
            self.a[at] = self.lo.len() as u32;
            let (r0, r1) = self.node(tris, codes, mid, hi);
            ([l0[0].min(r0[0]), l0[1].min(r0[1]), l0[2].min(r0[2])], [l1[0].max(r1[0]), l1[1].max(r1[1]), l1[2].max(r1[2])])
        };
        // Pad so rounding in the triangle test can never land outside the box.
        for k in 0..3 {
            let pad = 1e-9 * (1.0 + bmin[k].abs().max(bmax[k].abs())) + 1e-12;
            self.lo[at][k] = bmin[k] - pad;
            self.hi[at][k] = bmax[k] + pad;
        }
        (bmin, bmax)
    }
}

#[inline]
fn cross(a: [f64; 3], b: [f64; 3]) -> [f64; 3] {
    [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
}
#[inline]
fn dot(a: [f64; 3], b: [f64; 3]) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

/// The t printing._rays computes for one ray and triangle, or infinity.
#[inline]
pub fn ray_triangle(o: [f64; 3], d: [f64; 3], tri: &[f64]) -> f64 {
    let v0 = [tri[0], tri[1], tri[2]];
    let e1 = [tri[3] - tri[0], tri[4] - tri[1], tri[5] - tri[2]];
    let e2 = [tri[6] - tri[0], tri[7] - tri[1], tri[8] - tri[2]];
    let p = cross(d, e2);
    let det = dot(e1, p);
    if !(det.abs() > 1e-12) {
        return f64::INFINITY;
    }
    let inv = 1.0 / det;
    let tv = [o[0] - v0[0], o[1] - v0[1], o[2] - v0[2]];
    let u = dot(tv, p) * inv;
    let q = cross(tv, e1);
    let v = dot(d, q) * inv;
    let t = dot(e2, q) * inv;
    if u >= 0.0 && v >= 0.0 && u + v <= 1.0 && t > 1e-6 {
        t
    } else {
        f64::INFINITY
    }
}

/// Entry distance of the ray into a node's box, or None when it misses.
#[inline]
fn enter(b: &Bvh, n: usize, o: [f64; 3], inv: [f64; 3], d: [f64; 3]) -> Option<f64> {
    let mut tmin = f64::NEG_INFINITY;
    let mut tmax = f64::INFINITY;
    for k in 0..3 {
        if d[k] == 0.0 {
            if o[k] < b.lo[n][k] || o[k] > b.hi[n][k] {
                return None;
            }
            continue;
        }
        let t0 = (b.lo[n][k] - o[k]) * inv[k];
        let t1 = (b.hi[n][k] - o[k]) * inv[k];
        let (a, c) = if t0 <= t1 { (t0, t1) } else { (t1, t0) };
        if !(a.is_nan() || c.is_nan()) {
            tmin = tmin.max(a);
            tmax = tmax.min(c);
        }
    }
    if tmax < tmin || tmax < 0.0 {
        None
    } else {
        Some(tmin)
    }
}

pub fn first_hits(origins: &[f64], dirs: &[f64], tris: &[f64], best: &mut [f64], which: &mut [i64], max_threads: usize) {
    let n = best.len();
    let bvh = Bvh::build(tris);
    if bvh.lo.is_empty() {
        best.fill(f64::INFINITY);
        which.fill(-1);
        return;
    }
    let mut pairs: Vec<(f64, i64)> = vec![(f64::INFINITY, -1); n];
    par_chunks(&mut pairs, 1, threads_for(n * 64, max_threads), |start, chunk| {
        let mut stack: Vec<usize> = Vec::with_capacity(64);
        for (o_i, slot) in chunk.iter_mut().enumerate() {
            let i = start + o_i;
            let o = [origins[i * 3], origins[i * 3 + 1], origins[i * 3 + 2]];
            let d = [dirs[i * 3], dirs[i * 3 + 1], dirs[i * 3 + 2]];
            if o.iter().chain(d.iter()).any(|x| !x.is_finite()) {
                // Unusual input: test every triangle, as numpy does.
                for t in 0..tris.len() / 9 {
                    let h = ray_triangle(o, d, &tris[t * 9..t * 9 + 9]);
                    if h < slot.0 {
                        *slot = (h, t as i64);
                    }
                }
                continue;
            }
            let inv = [1.0 / d[0], 1.0 / d[1], 1.0 / d[2]];
            let (mut bt, mut bi) = (f64::INFINITY, i64::MAX);
            stack.clear();
            stack.push(0);
            while let Some(nd) = stack.pop() {
                let Some(entry) = enter(&bvh, nd, o, inv, d) else { continue };
                // A box entered past the best hit (with room for rounding) holds nothing better.
                if entry > bt + 1e-9 * (1.0 + bt.abs()) {
                    continue;
                }
                let c = bvh.count[nd] as usize;
                if c > 0 {
                    let first = bvh.a[nd] as usize;
                    for &t in &bvh.order[first..first + c] {
                        let h = ray_triangle(o, d, &tris[t as usize * 9..t as usize * 9 + 9]);
                        if h < bt || (h == bt && h.is_finite() && (t as i64) < bi) {
                            bt = h;
                            bi = t as i64;
                        }
                    }
                } else {
                    stack.push(bvh.a[nd] as usize);
                    stack.push(nd + 1);
                }
            }
            *slot = if bt.is_finite() { (bt, bi) } else { (f64::INFINITY, -1) };
        }
    });
    for (i, (t, w)) in pairs.into_iter().enumerate() {
        best[i] = t;
        which[i] = w;
    }
}
