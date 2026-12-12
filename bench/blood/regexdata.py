#!/usr/bin/env python3
"""Regenerate the checked regex tables from the Unicode Character Database.

Run with --ucd PATH for cached text files or --download to fetch exactly the
pinned release. Ordinary builds only read src/regexdata.coil. The standard
library already supplies general categories, simple case-folding, Alphabetic,
Lowercase, Uppercase and White_Space. Only the additional properties live here.
"""

import argparse
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

VERSION = "17.0.0"
HASHES = {
    "auxiliary/GraphemeBreakProperty.txt": "d6b51d1d2ae5c33b451b7ed994b48f1f4dc62b2272a5831e7fd418514a6bae89",
    "Scripts.txt": "9f5e50d3abaee7d6ce09480f325c706f485ae3240912527e651954d2d6b035bf",
    "ScriptExtensions.txt": "ec2107e58825a1586acee8e0911ce18260394ac8b87e535ca325f1ccbeb06bc6",
    "PropList.txt": "130dcddcaadaf071008bdfce1e7743e04fdfbc910886f017d9f9ac931d8c64dd",
    "DerivedCoreProperties.txt": "24c7fed1195c482faaefd5c1e7eb821c5ee1fb6de07ecdbaa64b56a99da22c08",
    "emoji/emoji-data.txt": "2cb2bb9455cda83e8481541ecf5b6dfda66a3bb89efa3fa7c5297eccf607b72b",
    "PropertyAliases.txt": "4441f573caf952ffece1d7c892e7715bd7136dfc26f96eb6f268bf1e474715fb",
    "PropertyValueAliases.txt": "64e9a5f76f7a1e8b5a47d6a1f9a26522a251208f5276bdfa1559dac7cf2e827a",
}
ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
TARGET = Path(__file__).parent / "src" / "regexdata.coil"


def read(name, cache):
    if cache:
        data = (cache / name).read_bytes()
    else:
        url = f"https://www.unicode.org/Public/{VERSION}/ucd/{name}"
        with urlopen(url, timeout=60) as response:
            data = response.read()
    if sha256(data).hexdigest() != HASHES[name]:
        raise ValueError(f"{name} does not match the pinned Unicode release")
    for line in data.decode().splitlines():
        fields = line.partition("#")[0].strip()
        if fields:
            yield [field.strip() for field in fields.split(";")]


def interval(spec):
    parts = spec.split("..")
    return int(parts[0], 16), int(parts[-1], 16)


def merge(ranges):
    result = []
    for lo, hi in sorted(ranges):
        if result and result[-1][1] + 1 >= lo:
            result[-1] = result[-1][0], max(hi, result[-1][1])
        else:
            result.append((lo, hi))
    return result


def subtract(ranges, exclusions):
    """Remove ordered disjoint override intervals from a script's ranges."""
    cursor = 0
    for first, last in ranges:
        while cursor < len(exclusions) and exclusions[cursor][1] < first:
            cursor += 1
        while cursor < len(exclusions) and exclusions[cursor][0] <= last:
            lo, hi = exclusions[cursor]
            if first < lo:
                yield first, lo - 1
            first = max(first, hi + 1)
            if first > last:
                break
            cursor += 1
        if first <= last:
            yield first, last


def aliases(names):
    return sorted({name.replace("_", "").lower() for name in names})


def properties(cache):
    scripts = defaultdict(list)
    for spec, script in read("Scripts.txt", cache):
        scripts[script].append(interval(spec))
    assigned = merge(r for ranges in scripts.values() for r in ranges)
    scripts["Unknown"] = list(subtract([(0, 0x10FFFF)], assigned))
    overridden, overrides = [], defaultdict(list)
    for spec, script_list in read("ScriptExtensions.txt", cache):
        overridden.append(interval(spec))
        for code in script_list.split():
            overrides[code].append(interval(spec))
    overridden = merge(overridden)
    for kind, code, name, *other in read("PropertyValueAliases.txt", cache):
        if kind != "sc":
            continue
        names = aliases([code, name, *other])
        ranges = merge(scripts[name])
        extensions = merge([*subtract(ranges, overridden), *overrides[code]])
        yield names + ["sc=" + key for key in names], ranges
        yield ["scx=" + key for key in names], extensions

    binary = defaultdict(list)
    for source in ["PropList.txt", "DerivedCoreProperties.txt", "emoji/emoji-data.txt"]:
        for spec, name, *extra in read(source, cache):
            if not extra and name not in {"White_Space", "Alphabetic", "Uppercase", "Lowercase"}:
                binary[name].append(interval(spec))
    keys = {fields[1]: aliases(fields) for fields in read("PropertyAliases.txt", cache)}
    for name, ranges in sorted(binary.items()):
        yield keys[name], merge(ranges)


def number(n):
    """Five payload bits and one continuation bit, using printable bytes."""
    digits = []
    while n >= 32:
        digits.append(ALPHABET[32 + n % 32])
        n //= 32
    return "".join(digits) + ALPHABET[n]


def encode(ranges):
    fields = []
    at = 0
    for lo, hi in ranges:
        if lo < at or hi < lo or hi > 0x10FFFF:
            raise ValueError((at, lo, hi))
        fields.append(number(lo - at) + number(hi - lo))
        at = hi + 1
    return "".join(fields)


def graphemes(cache):
    """Combine the three inputs to UAX #29 into one sorted interval table."""
    tags = bytearray(0x110000)

    def assign(spec, tag, mask):
        lo, hi = interval(spec)
        for code in range(lo, hi + 1):
            if tags[code] & mask:
                raise ValueError(f"overlapping grapheme property for U+{code:04X}")
            tags[code] |= tag

    # Low nibble holds the break class, bit four marks extended pictographs,
    # and the next two bits hold the Indic conjunct break class.
    kinds = ["Other", "CR", "LF", "Control", "L", "V", "T", "LV", "LVT",
             "Extend", "ZWJ", "SpacingMark", "Prepend", "Regional_Indicator"]
    for spec, name in read("auxiliary/GraphemeBreakProperty.txt", cache):
        assign(spec, kinds.index(name), 15)
    for spec, name in read("emoji/emoji-data.txt", cache):
        if name == "Extended_Pictographic":
            assign(spec, 16, 16)
    for spec, name, *values in read("DerivedCoreProperties.txt", cache):
        if name == "InCB":
            assign(spec, {"Consonant": 32, "Extend": 64, "Linker": 96}[values[0]], 96)

    # Precomposed Hangul follows a regular cycle. Verify it before omitting
    # the 798 intervals computed arithmetically by race.regexgrapheme.
    for code in range(0xAC00, 0xD7A4):
        if tags[code] != kinds.index("LVT" if (code - 0xAC00) % 28 else "LV"):
            raise ValueError(f"unexpected Hangul tag at U+{code:04X}")
        tags[code] = 0

    # A terminating zero closes any final run at U+10FFFF.
    fields = []
    tags.append(0)
    start = cursor = 0
    for position, tag in enumerate(tags):
        if tag != tags[start]:
            if tags[start]:
                fields.append(number(start - cursor) + number(position - start - 1)
                              + number(tags[start]))
                cursor = position
            start = position
    return "".join(fields)


def generate(cache):
    # Several scripts have no extensions. Store equal sets only once.
    tables = defaultdict(list)
    aliases_seen = set()
    for names, ranges in properties(cache):
        if aliases_seen.intersection(names):
            raise ValueError(f"non-unique property names {names}")
        aliases_seen.update(names)
        tables[encode(ranges)].extend(names)
    rows = [" ".join(keys) + ":" + content for content, keys in tables.items()]
    header = f''';;; Generated by regexdata.py from the Unicode {VERSION} Character Database.
;;; See the Unicode licence in cgrep.md. Each row lists property aliases
;;; followed by pairs of unsigned delta and inclusive span length.
(module race.regexdata)

(export lookup! graphemes)

(import "safe.str" :use [Str])
(import "race.regexranges" :as ranges :use [Table])

(defn lookup! [(table (mut Table)) (name (ref Str))] (-> i64)
  (ranges/lookup! (mut table)
                  name
                  "'''
    payload = graphemes(cache)
    return (header + "\n".join(rows) + '\n"))\n\n'
            ';;; Grapheme delta, inclusive span and packed break properties.\n'
            '(defn graphemes [] (-> (slice u8))\n  "' + payload + '")\n')


def main():
    args = argparse.ArgumentParser(description=__doc__)
    source = args.add_mutually_exclusive_group(required=True)
    source.add_argument("--ucd", type=Path)
    source.add_argument("--download", action="store_true")
    args.add_argument("--check", action="store_true")
    options = args.parse_args()
    generated = generate(options.ucd)
    if options.check:
        if TARGET.read_text() != generated:
            raise SystemExit(f"{TARGET} is stale")
    else:
        TARGET.write_text(generated)


if __name__ == "__main__":
    main()
