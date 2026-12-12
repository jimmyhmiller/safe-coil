# Safe Coil measurements · December 12, 2026

**Safe Coil had a lower median in 63 of 67 comparisons with Blood.**
All 67 passed their output checks. These were four development runs on a
12-core Apple M2 Max with macOS 27.2.1. They used generated data. They
measure the builds identified in each file, before the last changes to
the compiler, search and JSON tools. The runs were not isolated from
other work on the Mac. There was no final speed run of the five tools
together.

## Blood

A ratio above 1 means a shorter median elapsed time for Coil. Each
command ran as a fresh process, with two warmup pairs and alternating
order. Search drained stdout through a pipe. The other programs wrote
to `/dev/null` after a separate output comparison. The geometric mean
weights each workload equally. “Above 1” counts rows where the full
paired 95% bootstrap interval is above 1. The intervals show sample
variation on this host, without correction for multiple comparisons.

| Coil | Reference | Matched | Faster | Above 1 | Geometric mean | Minimum |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [cgrep](grep.json) | bgrep 0.1.7 | 15/15 | 15/15 | 15/15 | 1.868× | 1.047× |
| [cfd](filesystem.json) | bfd 0.1.2 | 10/10 | 8/10 | 3/10 | 1.037× | 0.889× |
| [cdu](filesystem.json) | bdu 0.1.1 | 6/6 | 4/6 | 0/6 | 1.000× | 0.956× |
| [cjq](jq.json) | bjq 0.1.1 | 13/13 | 13/13 | 13/13 | 2.844× | 1.234× |
| [cawk](awk.json) | bawk 0.1.1 | 23/23 | 23/23 | 23/23 | 1.896× | 1.084× |
| All | Blood | 67/67 | 63/67 | 54/67 | 1.764× | 0.889× |

The four slower medians were the file finder's regular expression and
empty-file searches, plus the disk usage summaries in KiB and apparent
bytes. Small margins on filesystem workloads warrant caution.

The timed JSON filters for the first and last IDs read `.user.id`.
The published forms use `.id`. Both revised queries [matched](jq-aligned.json)
but have no new timings. The later [search and finder checks](prefilter.json)
matched on all 25 workloads. An [instrumented run](undefined-complete.json)
also matched on all 67 workloads under UBSan. The current reproduction
scripts record source and corpus hashes and additional checks that were
not yet part of the timed runs.

## Upstream output comparisons

**223 of 231 comparisons matched.** These are output checks only. No
upstream speed ranking was measured. The count is by tool and workload,
so an operation run against several tools contributes several comparisons.
Only the totals of unlike disk reports are comparable. See the notes on
[search](../upstream_search.md), [disk usage](../upstream_du.md),
[JSON](../upstream_jq.md) and [AWK](../upstream_awk.md) for the matching
rules and limitations.

| Safe Coil | Upstream command | Matched | Raw checks |
| --- | --- | ---: | --- |
| cgrep | rg | 15/15 | [JSON](upstream-primary-verify.json) |
| cgrep | ugrep | 15/15 | [JSON](upstream-primary-verify.json) |
| cgrep | git-grep | 1/1 | [JSON](upstream-grep-more.json) |
| cgrep | bsd-grep | 1/1 | [JSON](upstream-grep-more.json) |
| cgrep | fd-files | 1/1 | [JSON](upstream-grep-more.json) |
| cfd | fd | 10/10 | [JSON](upstream-primary-verify.json) |
| cdu | bsd-du | 5/5 | [JSON](upstream-du.json) |
| cdu | gnu-du | 5/6 | [JSON](upstream-du.json) |
| cdu | dust | 3/3 | [JSON](upstream-du.json) |
| cdu | diskus | 4/4 | [JSON](upstream-du.json) |
| cdu | dua | 3/3 | [JSON](upstream-du.json) |
| cdu | gdu-go | 3/3 | [JSON](upstream-du.json) |
| cjq | jq | 13/13 | [JSON](upstream-primary-verify.json) |
| cjq | jaq | 13/13 | [JSON](upstream-primary-verify.json) |
| cawk | awk | 23/23 | [JSON](upstream-awk-verify.json) |
| cawk | one-true-awk | 23/23 | [JSON](upstream-awk-verify.json) |
| cawk | mawk | 23/23 | [JSON](upstream-awk-verify.json) |
| cawk | gawk | 23/23 | [JSON](upstream-awk-verify.json) |
| cawk | goawk | 23/23 | [JSON](upstream-awk-verify.json) |
| cawk | frawk | 16/23 | [JSON](frawk-proof.json) |

For disk usage, the expanded 24-row run supersedes the 14 disk rows
in the primary file. GNU du rounded the human-readable total to 6.1G
where cdu printed 6.0G. The numeric sizes agreed. Five frawk rows
differed in numeric formatting, one in conversion of the header row,
and frawk failed to compile the Mandelbrot program.

## Timed pairs against Blood

Expand a group for its workload medians. The JSON links above include
the arguments, raw samples, output digests and executable hashes.
See the [reproduction instructions](../README.md#reproduce-the-comparison)
for a fresh comparison.

<details>
<summary>cgrep vs bgrep</summary>

| Workload | Operation | Coil ms | Reference ms | Ratio | Paired 95% interval | Faster pairs |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| grep.00 | literal | 33.852 | 39.993 | 1.181× | 1.115–1.275 | 20/20 |
| grep.01 | files with matches | 34.918 | 41.356 | 1.184× | 1.089–1.311 | 20/20 |
| grep.02 | count | 34.231 | 40.319 | 1.178× | 1.094–1.285 | 20/20 |
| grep.03 | 3-way alternation | 33.435 | 40.281 | 1.205× | 1.125–1.301 | 20/20 |
| grep.04 | files | 7.005 | 7.335 | 1.047× | 1.017–1.081 | 16/20 |
| grep.05 | regex | 33.573 | 40.254 | 1.199× | 1.109–1.268 | 20/20 |
| grep.06 | lookbehind | 33.932 | 39.349 | 1.160× | 1.095–1.237 | 20/20 |
| grep.07 | lookahead | 33.955 | 38.699 | 1.140× | 1.092–1.243 | 20/20 |
| grep.08 | backreference | 33.909 | 36.869 | 1.087× | 1.032–1.154 | 20/20 |
| grep.09 | zstd | 9.956 | 33.382 | 3.353× | 3.266–3.419 | 20/20 |
| grep.10 | lookahead 45.6 MB | 19.356 | 29.199 | 1.509× | 1.485–1.532 | 20/20 |
| grep.11 | backreference 45.6 MB | 19.250 | 61.756 | 3.208× | 3.169–3.273 | 20/20 |
| grep.12 | word repeat 45.6 MB | 29.040 | 79.696 | 2.744× | 2.721–2.761 | 20/20 |
| grep.13 | bounded repeat 45.6 MB | 35.218 | 124.653 | 3.539× | 3.524–3.548 | 20/20 |
| grep.14 | unanchored backref 45.6 MB | 39.493 | 821.545 | 20.802× | 20.667–20.903 | 20/20 |

</details>

<details>
<summary>cfd vs bfd</summary>

| Workload | Operation | Coil ms | Reference ms | Ratio | Paired 95% interval | Faster pairs |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| fd.00 | default | 252.966 | 279.482 | 1.105× | 1.040–1.182 | 9/10 |
| fd.01 | unrestricted | 322.669 | 369.725 | 1.146× | 1.085–1.192 | 10/10 |
| fd.02 | extension | 324.618 | 361.729 | 1.114× | 1.079–1.164 | 9/10 |
| fd.03 | symlinks | 355.756 | 368.087 | 1.035× | 0.966–1.126 | 5/10 |
| fd.04 | regex | 346.789 | 308.232 | 0.889× | 0.842–0.915 | 0/10 |
| fd.05 | empty files | 468.831 | 465.215 | 0.992× | 0.968–1.025 | 4/10 |
| fd.06 | default (serial) | 435.514 | 446.695 | 1.026× | 0.946–1.096 | 8/10 |
| fd.07 | unrestricted (serial) | 554.374 | 579.911 | 1.046× | 0.964–1.052 | 7/10 |
| fd.08 | extension (serial) | 754.579 | 778.867 | 1.032× | 0.873–1.297 | 6/10 |
| fd.09 | symlinks (serial) | 729.956 | 734.691 | 1.006× | 0.957–1.242 | 5/10 |

</details>

<details>
<summary>cdu vs bdu</summary>

| Workload | Operation | Coil ms | Reference ms | Ratio | Paired 95% interval | Faster pairs |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| du.00 | --no-tui | 311.836 | 315.981 | 1.013× | 0.997–1.037 | 7/10 |
| du.01 | --json | 318.205 | 320.239 | 1.006× | 0.999–1.016 | 7/10 |
| du.02 | -sk | 147.936 | 141.369 | 0.956× | 0.900–1.051 | 5/10 |
| du.03 | -s | 137.613 | 143.850 | 1.045× | 0.918–1.071 | 6/10 |
| du.04 | -sh | 140.290 | 143.394 | 1.022× | 0.942–1.064 | 5/10 |
| du.05 | -sb | 140.626 | 135.352 | 0.962× | 0.915–1.054 | 4/10 |

</details>

<details>
<summary>cjq vs bjq</summary>

| Workload | Operation | Coil ms | Reference ms | Ratio | Paired 95% interval | Faster pairs |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| jq.00 | project | 19.724 | 31.058 | 1.575× | 1.567–1.593 | 20/20 |
| jq.01 | sorted projection | 19.449 | 30.964 | 1.592× | 1.560–1.614 | 20/20 |
| jq.02 | select and project | 20.299 | 32.212 | 1.587× | 1.575–1.605 | 20/20 |
| jq.03 | reformat | 18.972 | 32.219 | 1.698× | 1.684–1.710 | 20/20 |
| jq.04 | from_entries | 3.766 | 4.646 | 1.234× | 1.178–1.298 | 20/20 |
| jq.05 | slurp length | 17.090 | 22.648 | 1.325× | 1.307–1.350 | 20/20 |
| jq.06 | filtered count | 18.935 | 28.394 | 1.500× | 1.485–1.512 | 20/20 |
| jq.07 | first ID | 17.143 | 22.646 | 1.321× | 1.304–1.335 | 20/20 |
| jq.08 | last ID | 17.244 | 420.818 | 24.403× | 24.143–24.676 | 20/20 |
| jq.09 | update | 34.220 | 164.778 | 4.815× | 4.788–4.861 | 20/20 |
| jq.10 | group counts | 53.303 | 520.812 | 9.771× | 9.666–9.908 | 20/20 |
| jq.11 | group_by | 66.146 | 285.010 | 4.309× | 4.288–4.361 | 20/20 |
| jq.12 | reverse | 21.707 | 159.408 | 7.344× | 7.297–7.480 | 20/20 |

</details>

<details>
<summary>cawk vs bawk</summary>

| Workload | Operation | Coil ms | Reference ms | Ratio | Paired 95% interval | Faster pairs |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| awk.00 | sum column | 36.691 | 73.635 | 2.007× | 1.995–2.020 | 20/20 |
| awk.01 | print $1 | 54.276 | 78.079 | 1.439× | 1.426–1.452 | 20/20 |
| awk.02 | count by key | 54.128 | 95.326 | 1.761× | 1.750–1.767 | 20/20 |
| awk.03 | regex filter | 170.294 | 710.279 | 4.171× | 4.155–4.182 | 20/20 |
| awk.04 | literal filter | 42.816 | 54.411 | 1.271× | 1.258–1.287 | 20/20 |
| awk.05 | field projection | 113.000 | 160.685 | 1.422× | 1.414–1.433 | 20/20 |
| awk.06 | formatted printf | 144.078 | 1167.810 | 8.105× | 8.083–8.145 | 20/20 |
| awk.07 | word frequency | 454.488 | 548.662 | 1.207× | 1.186–1.227 | 20/20 |
| awk.08 | global substitution | 53.322 | 134.573 | 2.524× | 2.508–2.543 | 20/20 |
| awk.09 | CSV sum and filter | 67.302 | 101.224 | 1.504× | 1.496–1.513 | 20/20 |
| awk.10 | sum2 | 32.593 | 54.591 | 1.675× | 1.657–1.687 | 20/20 |
| awk.11 | published filter | 52.355 | 89.279 | 1.705× | 1.701–1.715 | 20/20 |
| awk.12 | published select | 47.459 | 115.820 | 2.440× | 2.428–2.450 | 20/20 |
| awk.13 | groupby | 40.065 | 62.042 | 1.549× | 1.538–1.559 | 20/20 |
| awk.14 | complex_sum | 75.534 | 115.905 | 1.534× | 1.531–1.540 | 20/20 |
| awk.15 | stat_2 | 156.629 | 326.597 | 2.085× | 2.077–2.094 | 20/20 |
| awk.16 | sum_loop | 3.110 | 3.371 | 1.084× | 1.004–1.144 | 14/20 |
| awk.17 | mandelbrot | 74.888 | 114.088 | 1.523× | 1.518–1.531 | 20/20 |
| awk.18 | sum column (1.13 GB) | 183.706 | 386.127 | 2.102× | 2.085–2.112 | 20/20 |
| awk.19 | print $1 (1.13 GB) | 273.678 | 397.896 | 1.454× | 1.448–1.459 | 20/20 |
| awk.20 | count by key (1.13 GB) | 280.792 | 507.734 | 1.808× | 1.798–1.819 | 20/20 |
| awk.21 | regex filter (1.13 GB) | 918.292 | 3893.576 | 4.240× | 4.225–4.250 | 20/20 |
| awk.22 | literal filter (1.13 GB) | 215.898 | 278.767 | 1.291× | 1.286–1.297 | 20/20 |

</details>
