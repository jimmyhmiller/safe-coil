//! spectral-norm (the Computer Language Benchmarks Game): the spectral norm of
//! an infinite matrix, by the power method. Float arrays in nested loops.
//! The norm prints as an integer, scaled by 10^9, to compare exactly.
#![forbid(unsafe_code)]

fn a(i: i64, j: i64) -> f64 {
    1.0 / (((i + j) * ((i + j) + 1) / 2 + (i + 1)) as f64)
}

fn times(out: &mut Vec<f64>, v: &Vec<f64>) {
    let n = v.len();
    for i in 0..n {
        let mut s = 0.0;
        for j in 0..n { s += a(i as i64, j as i64) * v[j]; }
        out[i] = s;
    }
}

fn times_transposed(out: &mut Vec<f64>, v: &Vec<f64>) {
    let n = v.len();
    for i in 0..n {
        let mut s = 0.0;
        for j in 0..n { s += a(j as i64, i as i64) * v[j]; }
        out[i] = s;
    }
}

fn at_times(out: &mut Vec<f64>, v: &Vec<f64>, tmp: &mut Vec<f64>) {
    times(tmp, v);
    times_transposed(out, tmp);
}

fn filled(n: usize, x: f64) -> Vec<f64> {
    let mut v = Vec::new();
    for _ in 0..n { v.push(x); }
    v
}

fn main() {
    let n = 2000;
    let mut u = filled(n, 1.0);
    let mut v = filled(n, 0.0);
    let mut tmp = filled(n, 0.0);
    for _ in 0..10 {
        at_times(&mut v, &u, &mut tmp);
        at_times(&mut u, &v, &mut tmp);
    }
    let (mut vbv, mut vv) = (0.0, 0.0);
    for i in 0..n {
        vbv += u[i] * v[i];
        vv += v[i] * v[i];
    }
    println!("{}", ((vbv / vv).sqrt() * 1000000000.0).round() as i64);
}
