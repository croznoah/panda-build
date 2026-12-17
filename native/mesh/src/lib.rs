//! Mesh kernels for the Panda Build viewer, compiled to WebAssembly.
//!
//! `stl_process` does what the viewer's mesh worker did with three.js: parse a
//! binary STL, compute flat vertex normals (`computeVertexNormals`) and the
//! outline edges (`EdgesGeometry(geometry, 28)`). The results match three.js bit
//! for bit: the same f64 arithmetic in the same order, the same rounding of
//! vertex keys and the same order of output edges. Only vertex keys are integers
//! instead of strings, which is where three.js spent 95% of its time.
//!
//! The ABI is plain C so the page needs no glue code: the caller allocates input
//! with `alloc`, calls `stl_process` (which also builds a raycast tree, see
//! bvh.rs), reads the outputs through the `out_*`
//! pointers and lengths, and calls `out_clear` (or the next `stl_process`).


mod bvh;
pub use bvh::*;


/// JavaScript's Math.round: the nearest integer, ties toward +infinity.
#[inline]
fn js_round(v: f64) -> i64 {
    if v.is_nan() {
        return i64::MIN;
    }
    let f = v.floor();
    let r = if v - f >= 0.5 { f + 1.0 } else { f };
    r as i64 // saturates for +/-inf, like distinct strings for practical inputs
}

#[inline]
fn key(p: [f32; 3]) -> [i64; 3] {
    const PRECISION: f64 = 10000.0;
    [js_round(p[0] as f64 * PRECISION), js_round(p[1] as f64 * PRECISION), js_round(p[2] as f64 * PRECISION)]
}

/// (c - b) x (a - b) in f64, as three.js computes face normals.
#[inline]
fn face_cross(a: [f32; 3], b: [f32; 3], c: [f32; 3]) -> [f64; 3] {
    let (ax, ay, az) = (a[0] as f64, a[1] as f64, a[2] as f64);
    let (bx, by, bz) = (b[0] as f64, b[1] as f64, b[2] as f64);
    let (cx, cy, cz) = (c[0] as f64, c[1] as f64, c[2] as f64);
    let (tx, ty, tz) = (cx - bx, cy - by, cz - bz);
    let (vx, vy, vz) = (ax - bx, ay - by, az - bz);
    [ty * vz - tz * vy, tz * vx - tx * vz, tx * vy - ty * vx]
}

pub fn is_binary_stl(data: &[u8]) -> bool {
    if data.len() < 84 {
        return false;
    }
    let faces = u32::from_le_bytes([data[80], data[81], data[82], data[83]]) as usize;
    if 84 + faces * 50 == data.len() {
        return true;
    }
    for off in 0..5 {
        if data.len() >= off + 5 && &data[off..off + 5] == b"solid" {
            return false;
        }
    }
    true
}

/// Positions of a binary STL as three.js's STLLoader reads them, or None when
/// the file is ASCII or truncated (the caller falls back to three.js).
pub fn parse_binary_stl(data: &[u8]) -> Option<Vec<f32>> {
    if !is_binary_stl(data) {
        return None;
    }
    let faces = u32::from_le_bytes([data[80], data[81], data[82], data[83]]) as usize;
    if data.len() < 84 + faces * 50 {
        return None;
    }
    let mut pos = Vec::with_capacity(faces * 9);
    for f in 0..faces {
        let s = 84 + f * 50 + 12;
        for k in 0..9 {
            let o = s + k * 4;
            pos.push(f32::from_le_bytes([data[o], data[o + 1], data[o + 2], data[o + 3]]));
        }
    }
    Some(pos)
}

/// computeVertexNormals on non-indexed triangles, then normalizeNormals.
pub fn flat_normals(pos: &[f32]) -> Vec<f32> {
    let mut out = vec![0f32; pos.len()];
    for t in 0..pos.len() / 9 {
        let i = t * 9;
        let a = [pos[i], pos[i + 1], pos[i + 2]];
        let b = [pos[i + 3], pos[i + 4], pos[i + 5]];
        let c = [pos[i + 6], pos[i + 7], pos[i + 8]];
        let n = face_cross(a, b, c);
        // Stored in a Float32Array, then read back and normalized.
        let (x, y, z) = (n[0] as f32 as f64, n[1] as f32 as f64, n[2] as f32 as f64);
        let len = (x * x + y * y + z * z).sqrt();
        let s = 1.0 / if len == 0.0 || len.is_nan() { 1.0 } else { len };
        let (x, y, z) = ((x * s) as f32, (y * s) as f32, (z * s) as f32);
        for v in 0..3 {
            out[i + v * 3] = x;
            out[i + v * 3 + 1] = y;
            out[i + v * 3 + 2] = z;
        }
    }
    out
}

#[inline]
fn mix3(k: [i64; 3]) -> u64 {
    let h = (k[0] as u64).wrapping_mul(0x9E37_79B9_7F4A_7C15)
        ^ (k[1] as u64).wrapping_mul(0xC2B2_AE3D_27D4_EB4F)
        ^ (k[2] as u64).wrapping_mul(0x1656_67B1_9E37_79F9);
    h ^ (h >> 29)
}

/// Open-addressing table from a vertex key to a dense id; key and id share a
/// cache line.
struct VertexIds {
    table: Vec<([i64; 3], u32)>,
    mask: usize,
    len: u32,
}
impl VertexIds {
    fn new(expected: usize) -> Self {
        let cap = (expected * 2).next_power_of_two().max(16);
        VertexIds { table: vec![([0; 3], u32::MAX); cap], mask: cap - 1, len: 0 }
    }
    #[inline]
    fn id(&mut self, k: [i64; 3]) -> u32 {
        let mut i = mix3(k) as usize & self.mask;
        loop {
            let (key, id) = self.table[i];
            if id == u32::MAX {
                self.table[i] = (k, self.len);
                self.len += 1;
                if self.len as usize * 2 >= self.mask {
                    self.grow();
                }
                return self.len - 1;
            }
            if key == k {
                return id;
            }
            i = (i + 1) & self.mask;
        }
    }
    fn grow(&mut self) {
        let old = std::mem::take(&mut self.table);
        self.mask = old.len() * 2 - 1;
        self.table = vec![([0; 3], u32::MAX); old.len() * 2];
        for (k, id) in old {
            if id != u32::MAX {
                let mut i = mix3(k) as usize & self.mask;
                while self.table[i].1 != u32::MAX {
                    i = (i + 1) & self.mask;
                }
                self.table[i] = (k, id);
            }
        }
    }
}

/// Open-addressing table from a directed edge (id0 << 32 | id1) to the number
/// of the edge in insertion order.
struct EdgeTable {
    table: Vec<(u64, u32)>,
    mask: usize,
}
const EMPTY: u64 = u64::MAX;
impl EdgeTable {
    fn new(expected: usize) -> Self {
        let cap = (expected * 2).next_power_of_two().max(16);
        EdgeTable { table: vec![(EMPTY, 0); cap], mask: cap - 1 }
    }
    #[inline]
    fn find(&self, key: u64) -> Result<u32, usize> {
        let h = key.wrapping_mul(0x9E37_79B9_7F4A_7C15);
        let mut i = (h ^ (h >> 31)) as usize & self.mask;
        loop {
            let (k, n) = self.table[i];
            if k == key {
                return Ok(n);
            }
            if k == EMPTY {
                return Err(i);
            }
            i = (i + 1) & self.mask;
        }
    }
    fn grow(&mut self) {
        let old = std::mem::take(&mut self.table);
        self.mask = old.len() * 2 - 1;
        self.table = vec![(EMPTY, 0); old.len() * 2];
        for (k, n) in old {
            if k != EMPTY {
                let Err(i) = self.find(k) else { unreachable!() };
                self.table[i] = (k, n);
            }
        }
    }
}

/// EdgesGeometry(geometry, threshold) for non-indexed triangles: pairs of points.
pub fn outline_edges(pos: &[f32], threshold_dot: f64) -> Vec<f32> {
    let tris = pos.len() / 9;
    let p = |i: usize| [pos[i * 3], pos[i * 3 + 1], pos[i * 3 + 2]];

    // Weld vertices by their rounded key, so edges are pairs of u32 ids.
    let mut ids = VertexIds::new(tris / 2 + 8);
    // Each directed edge seen first is numbered in insertion order, like the
    // Map in three.js. `first[n]` is its first vertex (tri * 3 + j); `live[n]`
    // stays set until a face with the reverse edge consumes it.
    let mut edges = EdgeTable::new(tris * 3 / 2 + 8);
    let mut first: Vec<u32> = Vec::with_capacity(tris * 3 / 2 + 16);
    let mut live: Vec<u64> = Vec::with_capacity(tris * 3 / 128 + 4);
    let mut normals: Vec<[f64; 3]> = Vec::with_capacity(tris);
    let mut out: Vec<f32> = Vec::new();

    for t in 0..tris {
        let v = [p(t * 3), p(t * 3 + 1), p(t * 3 + 2)];
        // Triangle.getNormal
        let c = face_cross(v[0], v[1], v[2]);
        let len_sq = c[0] * c[0] + c[1] * c[1] + c[2] * c[2];
        let n = if len_sq > 0.0 {
            let s = 1.0 / len_sq.sqrt();
            [c[0] * s, c[1] * s, c[2] * s]
        } else {
            [0.0, 0.0, 0.0]
        };
        normals.push(n);

        let h = [ids.id(key(v[0])), ids.id(key(v[1])), ids.id(key(v[2]))];
        if h[0] == h[1] || h[1] == h[2] || h[2] == h[0] {
            continue;
        }
        for j in 0..3 {
            let jn = (j + 1) % 3;
            let reverse = (h[jn] as u64) << 32 | h[j] as u64;
            if let Ok(e) = edges.find(reverse) {
                let (word, bit) = (e as usize / 64, 1u64 << (e % 64));
                if live[word] & bit != 0 {
                    let m = normals[first[e as usize] as usize / 3];
                    if n[0] * m[0] + n[1] * m[1] + n[2] * m[2] <= threshold_dot {
                        out.extend_from_slice(&v[j]);
                        out.extend_from_slice(&v[jn]);
                    }
                    live[word] &= !bit;
                    continue;
                }
            }
            let hash = (h[j] as u64) << 32 | h[jn] as u64;
            if let Err(at) = edges.find(hash) {
                let e = first.len();
                edges.table[at] = (hash, e as u32);
                first.push((t * 3 + j) as u32);
                if e % 64 == 0 {
                    live.push(0);
                }
                live[e / 64] |= 1 << (e % 64);
                if first.len() * 2 >= edges.mask {
                    edges.grow();
                }
            }
        }
    }
    for (e, &f) in first.iter().enumerate() {
        if live[e / 64] & (1 << (e % 64)) != 0 {
            let (t, j) = (f as usize / 3 * 3, f as usize % 3);
            out.extend_from_slice(&p(t + j));
            out.extend_from_slice(&p(t + (j + 1) % 3));
        }
    }
    out
}

// ---------------------------------------------------------------- C ABI

#[no_mangle]
pub extern "C" fn alloc(len: usize) -> *mut u8 {
    let mut v = Vec::<u8>::with_capacity(len.max(1));
    let ptr = v.as_mut_ptr();
    std::mem::forget(v);
    ptr
}

/// # Safety
/// `ptr` and `len` must come from `alloc`.
#[no_mangle]
pub unsafe extern "C" fn dealloc(ptr: *mut u8, len: usize) {
    drop(Vec::from_raw_parts(ptr, 0, len.max(1)));
}

struct Output {
    position: Vec<f32>,
    normal: Vec<f32>,
    edges: Vec<f32>,
    bvh: Bvh,
}
static mut OUT: Option<Output> = None;

#[allow(static_mut_refs)]
fn out() -> &'static Option<Output> {
    unsafe { &OUT }
}

/// Parses the binary STL at ptr..ptr+len and computes normals and outline
/// edges. Returns the triangle count, or -1 when the caller should fall back.
///
/// # Safety
/// `ptr..ptr+len` must be readable.
#[no_mangle]
pub unsafe extern "C" fn stl_process(ptr: *const u8, len: usize, threshold_dot: f64) -> i32 {
    out_clear();
    let data = std::slice::from_raw_parts(ptr, len);
    let Some(position) = parse_binary_stl(data) else { return -1 };
    let normal = flat_normals(&position);
    let edges = outline_edges(&position, threshold_dot);
    let bvh = build_bvh(&position);
    let tris = (position.len() / 9) as i32;
    OUT = Some(Output { position, normal, edges, bvh });
    tris
}

#[no_mangle]
pub extern "C" fn out_clear() {
    unsafe { OUT = None };
}
#[no_mangle]
pub extern "C" fn out_position() -> *const f32 {
    out().as_ref().map_or(std::ptr::null(), |o| o.position.as_ptr())
}
#[no_mangle]
pub extern "C" fn out_normal() -> *const f32 {
    out().as_ref().map_or(std::ptr::null(), |o| o.normal.as_ptr())
}
#[no_mangle]
pub extern "C" fn out_edges() -> *const f32 {
    out().as_ref().map_or(std::ptr::null(), |o| o.edges.as_ptr())
}
#[no_mangle]
pub extern "C" fn out_edges_len() -> usize {
    out().as_ref().map_or(0, |o| o.edges.len())
}
#[no_mangle]
pub extern "C" fn out_bvh_nodes() -> *const u32 {
    out().as_ref().map_or(std::ptr::null(), |o| o.bvh.nodes.as_ptr())
}
#[no_mangle]
pub extern "C" fn out_bvh_nodes_len() -> usize {
    out().as_ref().map_or(0, |o| o.bvh.nodes.len())
}
#[no_mangle]
pub extern "C" fn out_bvh_order() -> *const u32 {
    out().as_ref().map_or(std::ptr::null(), |o| o.bvh.order.as_ptr())
}
