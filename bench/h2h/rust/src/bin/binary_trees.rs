//! binary-trees (the Computer Language Benchmarks Game): trees built, checked
//! and freed, as many as fit in each depth's turn. Allocation and drop.
#![forbid(unsafe_code)]

enum Tree {
    Leaf,
    Node(Box<Tree>, Box<Tree>),
}

fn make(d: i64) -> Tree {
    if d == 0 { Tree::Leaf } else { Tree::Node(Box::new(make(d - 1)), Box::new(make(d - 1))) }
}

fn check(t: &Tree) -> i64 {
    match t {
        Tree::Leaf => 1,
        Tree::Node(l, r) => 1 + (check(l) + check(r)),
    }
}

fn main() {
    let n = 18i64;
    let least = 4i64;
    let most = if least + 2 > n { least + 2 } else { n };
    let stretch = make(most + 1);
    println!("stretch tree of depth {} check: {}", most + 1, check(&stretch));
    drop(stretch);
    let long = make(most);
    let mut d = least;
    while d <= most {
        let iterations = 1i64 << (most - d + least);
        let mut sum = 0i64;
        for _ in 0..iterations {
            let t = make(d);
            sum += check(&t);
        }
        println!("{} trees of depth {} check: {}", iterations, d, sum);
        d += 2;
    }
    println!("long lived tree of depth {} check: {}", most, check(&long));
}
