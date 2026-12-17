//! A bounding volume hierarchy over a triangle soup, for raycasting.
//!
//! The viewer raycasts on every hover frame (measure, drag, pick). three.js tests
//! every triangle of every mesh; with this tree it tests only the triangles whose
//! boxes the ray passes through. The tree only culls: the viewer still runs
//! three.js's own triangle test on what is left, so hits are unchanged.
//!
//! Layout, 8 words per node, depth first (a node's left child follows it):
//!   f32 min x, y, z, max x, y, z
//!   u32 a, b: inner node: a = right child index, b = split axis
//!             leaf:       a = first entry in `order`, b = count | LEAF
//! `order` lists triangle numbers so each leaf's triangles are contiguous.

pub const LEAF: u32 = 0x8000_0000;
const MAX_LEAF: usize = 8;

pub struct Bvh {
    pub nodes: Vec<u32>,
    pub order: Vec<u32>,
}

/// Interleaves the low 10 bits of x with two zero bits between each.
#[inline]
fn spread(mut x: u32) -> u32 {
    x &= 0x3ff;
    x = (x | (x << 16)) & 0x0300_00ff;
    x = (x | (x << 8)) & 0x0300_f00f;
    x = (x | (x << 4)) & 0x030c_30c3;
    x = (x | (x << 2)) & 0x0924_9249;
    x
}

struct Build<'a> {
    pos: &'a [f32],
    codes: Vec<u32>,
    order: Vec<u32>,
    nodes: Vec<u32>,
}

impl Build<'_> {
    /// Writes the subtree over order[lo..hi] and returns its bounds.
    fn node(&mut self, lo: usize, hi: usize) -> ([f32; 3], [f32; 3]) {
        let at = self.nodes.len();
        self.nodes.extend_from_slice(&[0; 8]);
        let (min, max) = if hi - lo <= MAX_LEAF {
            let mut min = [f32::INFINITY; 3];
            let mut max = [f32::NEG_INFINITY; 3];
            for &t in &self.order[lo..hi] {
                let i = t as usize * 9;
                for v in 0..3 {
                    for k in 0..3 {
                        let x = self.pos[i + v * 3 + k];
                        min[k] = min[k].min(x);
                        max[k] = max[k].max(x);
                    }
                }
            }
            self.nodes[at + 6] = lo as u32;
            self.nodes[at + 7] = (hi - lo) as u32 | LEAF;
            (min, max)
        } else {
            // Split where the highest differing Morton bit flips, so each child
            // is one half of a cell of the grid; in the middle when all equal.
            let (a, b) = (self.codes[lo], self.codes[hi - 1]);
            let mid = if a == b {
                (lo + hi) / 2
            } else {
                let bit = 31 - (a ^ b).leading_zeros();
                let mask = !0u32 << bit;
                let target = (a & mask) | (1 << bit);
                lo + self.codes[lo..hi].partition_point(|&c| (c & mask) < target)
            };
            let mid = mid.clamp(lo + 1, hi - 1);
            let (lmin, lmax) = self.node(lo, mid);
            self.nodes[at + 6] = (self.nodes.len() / 8) as u32;
            let (rmin, rmax) = self.node(mid, hi);
            self.nodes[at + 7] = 0;
            (
                [lmin[0].min(rmin[0]), lmin[1].min(rmin[1]), lmin[2].min(rmin[2])],
                [lmax[0].max(rmax[0]), lmax[1].max(rmax[1]), lmax[2].max(rmax[2])],
            )
        };
        for k in 0..3 {
            self.nodes[at + k] = min[k].to_bits();
            self.nodes[at + 3 + k] = max[k].to_bits();
        }
        (min, max)
    }
}

/// Sorts (code, value) pairs by code, 11 bits per pass.
fn radix_sort(codes: &mut Vec<u32>, values: &mut Vec<u32>) {
    let n = codes.len();
    let mut c2 = vec![0u32; n];
    let mut v2 = vec![0u32; n];
    for shift in [0, 11, 22] {
        let mut count = [0usize; 2048];
        for &c in codes.iter() {
            count[(c >> shift) as usize & 2047] += 1;
        }
        let mut sum = 0;
        for x in count.iter_mut() {
            let c = *x;
            *x = sum;
            sum += c;
        }
        for i in 0..n {
            let d = (codes[i] >> shift) as usize & 2047;
            c2[count[d]] = codes[i];
            v2[count[d]] = values[i];
            count[d] += 1;
        }
        std::mem::swap(codes, &mut c2);
        std::mem::swap(values, &mut v2);
    }
}

pub fn build_bvh(pos: &[f32]) -> Bvh {
    let tris = pos.len() / 9;
    if tris == 0 {
        return Bvh { nodes: Vec::new(), order: Vec::new() };
    }
    // Centroids (times 3) and their bounds.
    let mut lo = [f32::INFINITY; 3];
    let mut hi = [f32::NEG_INFINITY; 3];
    let mut cen = Vec::with_capacity(tris);
    for t in 0..tris {
        let i = t * 9;
        let c = [pos[i] + pos[i + 3] + pos[i + 6], pos[i + 1] + pos[i + 4] + pos[i + 7], pos[i + 2] + pos[i + 5] + pos[i + 8]];
        for k in 0..3 {
            lo[k] = lo[k].min(c[k]);
            hi[k] = hi[k].max(c[k]);
        }
        cen.push(c);
    }
    let scale: Vec<f32> = (0..3).map(|k| if hi[k] > lo[k] { 1023.0 / (hi[k] - lo[k]) } else { 0.0 }).collect();
    let q = |c: [f32; 3], k: usize| {
        let v = (c[k] - lo[k]) * scale[k];
        if v.is_finite() { v.clamp(0.0, 1023.0) as u32 } else { 0 }
    };
    let mut codes: Vec<u32> = cen.iter().map(|&c| spread(q(c, 0)) << 2 | spread(q(c, 1)) << 1 | spread(q(c, 2))).collect();
    drop(cen);
    let mut order: Vec<u32> = (0..tris as u32).collect();
    radix_sort(&mut codes, &mut order);
    let mut b = Build { pos, codes, order, nodes: Vec::with_capacity(tris / 2 * 8 + 8) };
    b.node(0, tris);
    Bvh { nodes: b.nodes, order: b.order }
}

/// Triangle numbers whose leaf boxes the ray crosses (unsorted, may include misses).
pub fn ray_candidates(bvh: &Bvh, origin: [f64; 3], dir: [f64; 3], out: &mut Vec<u32>) {
    if bvh.nodes.is_empty() {
        return;
    }
    let inv = [1.0 / dir[0], 1.0 / dir[1], 1.0 / dir[2]];
    let mut stack = vec![0usize];
    while let Some(n) = stack.pop() {
        let w = &bvh.nodes[n * 8..n * 8 + 8];
        let mut tmin = f64::NEG_INFINITY;
        let mut tmax = f64::INFINITY;
        for k in 0..3 {
            let lo = f32::from_bits(w[k]) as f64;
            let hi = f32::from_bits(w[k + 3]) as f64;
            let pad = 1e-6 * (1.0 + lo.abs().max(hi.abs()));
            let (lo, hi) = (lo - pad, hi + pad);
            if dir[k] == 0.0 {
                if origin[k] < lo || origin[k] > hi {
                    tmax = f64::NEG_INFINITY;
                }
                continue;
            }
            let a = (lo - origin[k]) * inv[k];
            let b = (hi - origin[k]) * inv[k];
            tmin = tmin.max(a.min(b));
            tmax = tmax.min(a.max(b));
        }
        if tmax < tmin.max(0.0) {
            continue;
        }
        if w[7] & LEAF != 0 {
            let first = w[6] as usize;
            out.extend_from_slice(&bvh.order[first..first + (w[7] & !LEAF) as usize]);
        } else {
            stack.push(w[6] as usize);
            stack.push(n + 1);
        }
    }
}
