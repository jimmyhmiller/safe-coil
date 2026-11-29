//! Words counted in a hash table: four million words drawn from fifty thousand
//! by a fixed generator, each made as a string and counted. Strings, hashing
//! (FNV-1a, as Coil's `Str` hashes) and a table that owns its keys.
#![forbid(unsafe_code)]

use std::collections::HashMap;
use std::hash::{BuildHasherDefault, Hasher};

#[derive(Default)]
struct Fnv(u64);

impl Hasher for Fnv {
    fn finish(&self) -> u64 { self.0 }
    fn write(&mut self, bytes: &[u8]) {
        let mut h = if self.0 == 0 { 0xcbf29ce484222325 } else { self.0 };
        for b in bytes { h = (h ^ *b as u64).wrapping_mul(1099511628211); }
        self.0 = h;
    }
}

fn main() {
    let mut seed: i64 = 42;
    let mut counts: HashMap<String, i64, BuildHasherDefault<Fnv>> = HashMap::default();
    for _ in 0..4000000 {
        seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407) & 9223372036854775807;
        let word = format!("w{}", (seed >> 17) % 50000);
        if counts.contains_key(&word) {
            *counts.get_mut(&word).unwrap() += 1;
        } else {
            counts.insert(word, 1);
        }
    }
    let mut squares = 0i64;
    for n in counts.values() { squares += n * n; }
    println!("{} distinct, sum of squared counts {}", counts.len(), squares);
}
