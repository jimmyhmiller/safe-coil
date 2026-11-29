//! fannkuch-redux (the Computer Language Benchmarks Game): every permutation
//! of N, flipped until its first element is 0. Indexed reads and writes.
#![forbid(unsafe_code)]

fn filled(n: i64) -> Vec<i64> {
    let mut v = Vec::new();
    for i in 0..n { v.push(i); }
    v
}

fn main() {
    let n = 10i64;
    let mut perm = filled(n);
    let mut perm1 = filled(n);
    let mut count = filled(n);
    let mut max_flips = 0i64;
    let mut checksum = 0i64;
    let mut perm_count = 0i64;
    let mut r = n;
    let mut done = false;
    while !done {
        while r != 1 {
            count[(r - 1) as usize] = r;
            r -= 1;
        }
        for i in 0..n as usize { perm[i] = perm1[i]; }
        let mut flips = 0i64;
        let mut k = perm[0];
        while k != 0 {
            let (mut lo, mut hi) = (0usize, k as usize);
            while lo < hi {
                perm.swap(lo, hi);
                lo += 1;
                hi -= 1;
            }
            flips += 1;
            k = perm[0];
        }
        if flips > max_flips { max_flips = flips; }
        checksum = if perm_count % 2 == 0 { checksum + flips } else { checksum - flips };
        let mut next = false;
        while !next && !done {
            if r == n {
                done = true;
            } else {
                let first = perm1[0];
                for i in 0..r as usize { perm1[i] = perm1[i + 1]; }
                perm1[r as usize] = first;
                count[r as usize] -= 1;
                if count[r as usize] > 0 { next = true; } else { r += 1; }
            }
        }
        perm_count += 1;
    }
    println!("{}", checksum);
    println!("Pfannkuchen({}) = {}", n, max_flips);
}
