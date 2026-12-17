// Per-stage timing over STL files: cargo run --release --example stages -- files...
use std::time::Instant;
fn main() {
    let files: Vec<Vec<u8>> = std::env::args().skip(1).map(|f| std::fs::read(f).unwrap()).collect();
    for _ in 0..3 {
        let (mut tp, mut tn, mut te, mut tb) = (0.0, 0.0, 0.0, 0.0);
        for d in &files {
            let t = Instant::now(); let p = panda_mesh::parse_binary_stl(d).unwrap(); tp += t.elapsed().as_secs_f64();
            let t = Instant::now(); let n = panda_mesh::flat_normals(&p); tn += t.elapsed().as_secs_f64();
            let t = Instant::now(); let e = panda_mesh::outline_edges(&p, 0.8829475928589269); te += t.elapsed().as_secs_f64();
            let t = Instant::now(); let b = panda_mesh::build_bvh(&p); tb += t.elapsed().as_secs_f64();
            std::hint::black_box((n, e, b));
        }
        println!("parse {:.0} ms  normals {:.0} ms  edges {:.0} ms  bvh {:.0} ms", tp*1e3, tn*1e3, te*1e3, tb*1e3);
    }
}
