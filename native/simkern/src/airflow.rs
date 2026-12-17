//! simulation_airflow.navier_stokes.flow_terms per element, in one pass: velocity and its
//! gradient at the quadrature points, the streamline-upwind factor, the stabilised diffusion
//! and convection blocks, the inertia load and the Newton tangent blocks (the einsums there,
//! same formulas, sums in another order).

use crate::Strided;

pub struct Inputs<'a> {
    pub g: Strided<'a>, // (ne, nq, na, 3)
    pub phi: &'a [f64], // (ne, nq, na)
    pub dx: &'a [f64],  // (ne, nq)
    pub lap: &'a [f64], // (ne, na, na)
    pub h: &'a [f64],   // (ne,)
    pub ue: &'a [f64],  // (ne, na, 3) element velocities
    pub nq: usize,
    pub na: usize,
    pub rho: f64,
    pub nu: f64,
}

/// For element e: stab (na, na), fe (na, 3) and the full tangent block jb (na, 3, na, 3) =
/// Ke + identity (x) (stab + conv).
pub fn element(inp: &Inputs, e: usize, stab: &mut [f64], fe: &mut [f64], jb: &mut [f64]) {
    let (nq, na, rho, nu) = (inp.nq, inp.na, inp.rho, inp.nu);
    let n = 3 * na;
    let ue = &inp.ue[e * na * 3..][..na * 3];
    let mut conv = vec![0.0f64; na * na];
    for (s, &l) in stab.iter_mut().zip(&inp.lap[e * na * na..][..na * na]) {
        *s = nu * l;
    }
    fe.fill(0.0);
    jb.fill(0.0);
    let mut adv = vec![0.0f64; na];
    let mut g = vec![0.0f64; na * 3];
    for q in 0..nq {
        for a in 0..na {
            for l in 0..3 {
                g[a * 3 + l] = inp.g.at(e, q, a, l);
            }
        }
        let phi = &inp.phi[(e * nq + q) * na..][..na];
        let dx = inp.dx[e * nq + q];
        // W_i = sum_a ue[a, i] phi_a;  H[i][l] = sum_a ue[a, i] g[a, l]
        let mut w = [0.0f64; 3];
        let mut hm = [[0.0f64; 3]; 3];
        for a in 0..na {
            for i in 0..3 {
                w[i] += ue[a * 3 + i] * phi[a];
                for l in 0..3 {
                    hm[i][l] += ue[a * 3 + i] * g[a * 3 + l];
                }
            }
        }
        let mag = (w[0] * w[0] + w[1] * w[1] + w[2] * w[2]).sqrt() + 1e-30;
        let he = inp.h[e];
        let pe = mag * he * rho / (2.0 * nu);
        let tau = if pe > 1e-6 {
            let xi = 1.0 / pe.min(50.0).tanh() - 1.0 / pe.max(1e-9);
            he / (2.0 * mag) * xi
        } else {
            0.0
        };
        for a in 0..na {
            adv[a] = g[a * 3] * w[0] + g[a * 3 + 1] * w[1] + g[a * 3 + 2] * w[2];
        }
        let td = tau * dx;
        let rd = rho * dx;
        let wt = rho * tau * dx;
        // conv_u_i = sum_l W_l H[i][l];  inertia f_i = rho sum_l H[i][l] W_l
        let mut cu = [0.0f64; 3];
        for i in 0..3 {
            cu[i] = w[0] * hm[i][0] + w[1] * hm[i][1] + w[2] * hm[i][2];
        }
        for a in 0..na {
            for i in 0..3 {
                fe[a * 3 + i] += phi[a] * (rho * cu[i]) * dx;
            }
            for b in 0..na {
                stab[a * na + b] += rho * (adv[a] * adv[b] * td);
                conv[a * na + b] += adv[b] * phi[a] * dx;
            }
        }
        for a in 0..na {
            for i in 0..3 {
                let row = &mut jb[(a * 3 + i) * n..][..n];
                for b in 0..na {
                    let pb = phi[b];
                    for j in 0..3 {
                        row[b * 3 + j] += phi[a] * hm[i][j] * pb * rd + g[a * 3 + j] * pb * cu[i] * wt + adv[a] * pb * hm[i][j] * wt;
                    }
                }
            }
        }
    }
    for a in 0..na {
        for b in 0..na {
            let v = stab[a * na + b] + rho * conv[a * na + b];
            for i in 0..3 {
                jb[(a * 3 + i) * n + b * 3 + i] += v;
            }
        }
    }
}
