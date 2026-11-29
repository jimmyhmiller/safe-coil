//! n-body (the Computer Language Benchmarks Game): the Jovian planets moved by
//! their gravity. Floating point through a list of structs changed in place.
//! Energies print as integers, scaled by 10^9, to compare exactly.
#![forbid(unsafe_code)]

struct Body { x: f64, y: f64, z: f64, vx: f64, vy: f64, vz: f64, mass: f64 }

// 4 pi^2, and days in a year
const SOLAR_MASS: f64 = 39.47841760435743;
const DAYS: f64 = 365.24;

fn body(x: f64, y: f64, z: f64, vx: f64, vy: f64, vz: f64, m: f64) -> Body {
    Body { x, y, z, vx: vx * DAYS, vy: vy * DAYS, vz: vz * DAYS, mass: m * SOLAR_MASS }
}

fn system() -> Vec<Body> {
    let mut v = Vec::new();
    v.push(Body { x: 0.0, y: 0.0, z: 0.0, vx: 0.0, vy: 0.0, vz: 0.0, mass: SOLAR_MASS });
    v.push(body(4.84143144246472090e+00, -1.16032004402742839e+00, -1.03622044471123109e-01,
                1.66007664274403694e-03, 7.69901118419740425e-03, -6.90460016972063023e-05,
                9.54791938424326609e-04));
    v.push(body(8.34336671824457987e+00, 4.12479856412430479e+00, -4.03523417114321381e-01,
                -2.76742510726862411e-03, 4.99852801234917238e-03, 2.30417297573763929e-05,
                2.85885980666130812e-04));
    v.push(body(1.28943695621391310e+01, -1.51111514016986312e+01, -2.23307578892655734e-01,
                2.96460137564761618e-03, 2.37847173959480950e-03, -2.96589568540237556e-05,
                4.36624404335156298e-05));
    v.push(body(1.53796971148509165e+01, -2.59193146099879641e+01, 1.79258772950371181e-01,
                2.68067772490389322e-03, 1.62824170038242295e-03, -9.51592254519715870e-05,
                5.15138902046611451e-05));
    v
}

fn offset(v: &mut Vec<Body>) {
    let (mut px, mut py, mut pz) = (0.0, 0.0, 0.0);
    for b in v.iter() {
        px += b.vx * b.mass;
        py += b.vy * b.mass;
        pz += b.vz * b.mass;
    }
    let sun = &mut v[0];
    sun.vx = (0.0 - px) / SOLAR_MASS;
    sun.vy = (0.0 - py) / SOLAR_MASS;
    sun.vz = (0.0 - pz) / SOLAR_MASS;
}

fn energy(v: &Vec<Body>) -> f64 {
    let mut e = 0.0;
    let n = v.len();
    for i in 0..n {
        let b = &v[i];
        e += (0.5 * b.mass) * (b.vx * b.vx + (b.vy * b.vy + b.vz * b.vz));
        for j in i + 1..n {
            let c = &v[j];
            let (dx, dy, dz) = (b.x - c.x, b.y - c.y, b.z - c.z);
            e -= (b.mass * c.mass) / (dx * dx + (dy * dy + dz * dz)).sqrt();
        }
    }
    e
}

fn advance(v: &mut Vec<Body>, dt: f64) {
    let n = v.len();
    for i in 0..n {
        for j in i + 1..n {
            let (bi, bj) = (&v[i], &v[j]);
            let (dx, dy, dz) = (bi.x - bj.x, bi.y - bj.y, bi.z - bj.z);
            let d2 = dx * dx + (dy * dy + dz * dz);
            let mag = dt / (d2 * d2.sqrt());
            let (mi, mj) = (bi.mass, bj.mass);
            let a = &mut v[i];
            a.vx -= dx * (mj * mag);
            a.vy -= dy * (mj * mag);
            a.vz -= dz * (mj * mag);
            let b = &mut v[j];
            b.vx += dx * (mi * mag);
            b.vy += dy * (mi * mag);
            b.vz += dz * (mi * mag);
        }
    }
    for b in v.iter_mut() {
        b.x += dt * b.vx;
        b.y += dt * b.vy;
        b.z += dt * b.vz;
    }
}

fn scaled(e: f64) -> i64 { (e * 1000000000.0).round() as i64 }

fn main() {
    let mut v = system();
    offset(&mut v);
    println!("{}", scaled(energy(&v)));
    for _ in 0..5000000 { advance(&mut v, 0.01); }
    println!("{}", scaled(energy(&v)));
}
