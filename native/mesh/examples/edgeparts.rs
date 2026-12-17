use std::time::Instant;
fn main() {
    let files: Vec<Vec<u8>> = std::env::args().skip(1).map(|f| std::fs::read(f).unwrap()).collect();
    let pos: Vec<Vec<f32>> = files.iter().map(|d| panda_mesh::parse_binary_stl(d).unwrap()).collect();
    for _ in 0..3 {
        let t = Instant::now();
        let mut acc = 0i64;
        for p in &pos { for &x in p.iter() { let v = x as f64 * 10000.0; let f = v.floor(); acc = acc.wrapping_add((if v - f >= 0.5 { f + 1.0 } else { f }) as i64); } }
        let tk = t.elapsed().as_secs_f64();
        let t = Instant::now();
        for p in &pos { std::hint::black_box(panda_mesh::outline_edges(p, 0.88)); }
        let te = t.elapsed().as_secs_f64();
        let t = Instant::now();
        let mut n = 0usize;
        for p in &pos { let mut m = std::collections::HashSet::new(); for c in p.chunks(3) { m.insert([c[0].to_bits(), c[1].to_bits(), c[2].to_bits()]); } n += m.len(); }
        let th = t.elapsed().as_secs_f64();
        println!("keys {:.1} ms, edges {:.1} ms, std-hashset weld {:.1} ms ({} verts) {}", tk*1e3, te*1e3, th*1e3, n, acc & 1);
    }
}
