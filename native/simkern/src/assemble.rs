//! Element stiffness assembly for fastasm.Kernel.subset / matrix:
//!   Ke[e, a, i, b, j] = sum_q sum_l sum_k Gw[e, q, a, l] C[e, q, i, l, j, k] G[e, q, b, k]
//! (the einsum "eqal,eqiljk,eqbk->eaibj"), optionally scattered straight into a CSR value
//! array through a precomputed slot per entry. Same numbers as numpy up to round-off (the
//! sums run in another order).

use crate::{par_chunks, threads_for, Strided};

pub struct Inputs<'a> {
    pub gw: Strided<'a>,    // (ne_total, nq, na, 3)
    pub g: Strided<'a>,     // (ne_total, nq, na, 3)
    pub nq: usize,
    pub na: usize,
    pub elems: Option<&'a [i64]>, // which elements (rows of gw, g); None: all, in order
    pub weight: Option<&'a [f64]>, // per listed element
    pub c: &'a [f64],       // (ne, nq, 3, 3, 3, 3), for the listed elements
}

/// Blocks of listed elements first.. into ke (count * (3 na)^2), in parallel.
pub fn element_blocks(inp: &Inputs, first: usize, ke: &mut [f64], max_threads: usize) {
    let (nq, na) = (inp.nq, inp.na);
    let n = 3 * na;
    let block = n * n;
    let ne = ke.len() / block;
    par_chunks(ke, block, threads_for(ne * 16, max_threads), |start, chunk| {
        let start = first + start;
        // t[a, i, j, k] = sum_l Gw[q, a, l] C[q, i, l, j, k] for one quadrature point.
        let mut t = vec![0.0f64; na * 27];
        let (mut gwq, mut gq) = (vec![0.0f64; na * 3], vec![0.0f64; na * 3]);
        for (o, out) in chunk.chunks_mut(block).enumerate() {
            let e = start + o;
            let src = inp.elems.map_or(e, |list| list[e] as usize);
            let w = inp.weight.map_or(1.0, |w| w[e]);
            out.fill(0.0);
            for q in 0..nq {
                for a in 0..na {
                    for l in 0..3 {
                        gwq[a * 3 + l] = inp.gw.at(src, q, a, l);
                        gq[a * 3 + l] = inp.g.at(src, q, a, l);
                    }
                }
                let cq = &inp.c[(e * nq + q) * 81..][..81];
                for a in 0..na {
                    let gl = [gwq[a * 3] * w, gwq[a * 3 + 1] * w, gwq[a * 3 + 2] * w];
                    for i in 0..3 {
                        for jk in 0..9 {
                            // C index: ((i * 3 + l) * 3 + j) * 3 + k = i * 27 + l * 9 + jk
                            t[(a * 3 + i) * 9 + jk] = gl[0] * cq[i * 27 + jk] + gl[1] * cq[i * 27 + 9 + jk] + gl[2] * cq[i * 27 + 18 + jk];
                        }
                    }
                }
                for ai in 0..n {
                    let row = &mut out[ai * n..][..n];
                    let ta = &t[ai * 9..][..9];
                    for b in 0..na {
                        let (g0, g1, g2) = (gq[b * 3], gq[b * 3 + 1], gq[b * 3 + 2]);
                        for j in 0..3 {
                            row[b * 3 + j] += ta[j * 3] * g0 + ta[j * 3 + 1] * g1 + ta[j * 3 + 2] * g2;
                        }
                    }
                }
            }
        }
    });
}

/// CSR pattern of COO entries (rows, cols) in an n x n matrix, as fastasm.Kernel._pattern:
/// indptr (n + 1), the sorted unique columns of each row, and each entry's position among
/// them. Returns the number of unique entries; indices must hold rows.len() values.
pub fn csr_pattern(rows: &[i64], cols: &[i64], n: usize, indptr: &mut [i64], indices: &mut [i32], slot: &mut [i32], max_threads: usize) -> usize {
    let m = rows.len();
    // Bucket the entries by row (counting sort, stable).
    let mut start = vec![0usize; n + 1];
    for &r in rows {
        start[r as usize + 1] += 1;
    }
    for i in 0..n {
        start[i + 1] += start[i];
    }
    let mut fill = start.clone();
    let mut bucket = vec![(0i64, 0u32); m]; // (col, entry)
    for (e, (&r, &c)) in rows.iter().zip(cols).enumerate() {
        let at = &mut fill[r as usize];
        bucket[*at] = (c, e as u32);
        *at += 1;
    }
    // Sort each row's columns, number the unique ones within the row.
    let mut local = vec![0u32; m]; // unique index within the row, per bucket position
    let mut unique = vec![0usize; n];
    let threads = threads_for(m, max_threads);
    let per = n.div_ceil(threads.max(1)).max(1);
    std::thread::scope(|s| {
        let mut bucket_rest: &mut [(i64, u32)] = &mut bucket;
        let mut local_rest: &mut [u32] = &mut local;
        let mut unique_rest: &mut [usize] = &mut unique;
        let mut row = 0;
        while row < n {
            let end = (row + per).min(n);
            let len = start[end] - start[row];
            let (b, br) = std::mem::take(&mut bucket_rest).split_at_mut(len);
            let (l, lr) = std::mem::take(&mut local_rest).split_at_mut(len);
            let (u, ur) = std::mem::take(&mut unique_rest).split_at_mut(end - row);
            bucket_rest = br;
            local_rest = lr;
            unique_rest = ur;
            let start = &start;
            let first = row;
            s.spawn(move || {
                for r in first..end {
                    let (a, z) = (start[r] - start[first], start[r + 1] - start[first]);
                    let seg = &mut b[a..z];
                    seg.sort_unstable();
                    let mut count = 0u32;
                    for k in 0..seg.len() {
                        if k > 0 && seg[k].0 != seg[k - 1].0 {
                            count += 1;
                        }
                        l[a + k] = count;
                    }
                    u[r - first] = if seg.is_empty() { 0 } else { count as usize + 1 };
                }
            });
            row = end;
        }
    });
    indptr[0] = 0;
    for r in 0..n {
        indptr[r + 1] = indptr[r] + unique[r] as i64;
    }
    for r in 0..n {
        for k in start[r]..start[r + 1] {
            let (c, e) = bucket[k];
            let at = indptr[r] as usize + local[k] as usize;
            indices[at] = c as i32;
            slot[e as usize] = at as i32;
        }
    }
    indptr[n] as usize
}
