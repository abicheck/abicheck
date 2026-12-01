"""Exhaust a six-axis GCC grid and check every one-axis edge of each fixture."""

import argparse
import csv
import itertools
import subprocess
import tempfile
from pathlib import Path

AXES = (
    ("dialect", "-std=c++11", "-std=c++23"),
    ("opt", "-O0", "-O2"),
    ("enum", "-fno-short-enums", "-fshort-enums"),
    ("pack", "-fpack-struct=16", "-fpack-struct=1"),
    ("rtti", "-frtti", "-fno-rtti"),
    ("character", "-fsigned-char", "-funsigned-char"),
)
# Each result is an independently observed projection. The joint symbol deliberately
# requires two macro conditions, so testing isolated switches misses the change.
SOURCE = """
extern "C" int printf(const char*, ...);
enum E { zero }; struct Row { char c; E e; double d; };
#if defined(__OPTIMIZE__) && !defined(__GXX_RTTI)
void joint(long) {}
#else
void joint(int) {}
#endif
#if __cplusplus >= 202002L
void dialect(char32_t) {}
#else
void dialect(int) {}
#endif
int main(){ printf("%zu,%zu,%zu,%zu,%d",sizeof(Row),alignof(Row),
    __builtin_offsetof(Row,e),sizeof(E),char(-1)<0); }
"""


def project(rows):
    summary = []
    for column in ("layout", "joint_symbol", "dialect_symbol"):
        active = []
        for i, (name, _, _) in enumerate(AXES):
            if any(
                row[column] != rows[key[:i] + (1,) + key[i + 1 :]][column]
                for key, row in rows.items()
                if key[i] == 0
            ):
                active.append(name)
        summary.append((column, active, len({row[column] for row in rows.values()})))
    return summary


def representatives(rows):
    """Cover every combination of the active axes for each separate observation."""
    projections = [
        [i for i, axis in enumerate(AXES) if axis[0] in active]
        for _, active, _ in project(rows)
    ]
    cells = {
        key: {
            (column, tuple(key[i] for i in indices))
            for column, indices in enumerate(projections)
        }
        for key in rows
    }
    remaining = set.union(*cells.values())
    selected = []
    while remaining:
        best = max(sorted(rows), key=lambda key: len(cells[key] & remaining))
        selected.append(best)
        remaining -= cells[best]
    return selected


def load_baseline():
    with Path(__file__).with_name("configuration-grid.csv").open() as f:
        rows = {}
        for line in csv.DictReader(f):
            key = tuple(int(line.pop(name)) for name, _, _ in AXES)
            if key in rows:
                raise ValueError(f"duplicate grid row: {key}")
            rows[key] = line
    if set(rows) != set(itertools.product((0, 1), repeat=len(AXES))):
        raise ValueError("reference grid is incomplete")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--compact",
        action="store_true",
        help="check representatives against the committed GCC 14.2 x86-64 reference",
    )
    modes.add_argument(
        "--compact-joint",
        action="store_true",
        help="replay every distinct triple of layout and both function names",
    )
    args = parser.parse_args()
    compact = args.compact or args.compact_joint
    if compact:
        target = subprocess.check_output([args.cc, "-dumpmachine"], text=True).strip()
        version = subprocess.check_output(
            [args.cc, "-dumpfullversion"], text=True
        ).strip()
        if (target, version) != ("x86_64-linux-gnu", "14.2.0"):
            parser.error("use a full run for a different target or compiler version")
        if (
            args.output.resolve()
            == Path(__file__).with_name("configuration-grid.csv").resolve()
        ):
            parser.error("compact output would overwrite the full reference")
        baseline = load_baseline()
        if args.compact_joint:
            by_signature = {}
            for key, row in sorted(baseline.items()):
                signature = (row["layout"], row["joint_symbol"], row["dialect_symbol"])
                by_signature.setdefault(signature, key)
            keys = by_signature.values()
        else:
            keys = representatives(baseline)
    else:
        keys = itertools.product((0, 1), repeat=len(AXES))
    rows = {}
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "fixture"
        for key in keys:
            flags = [axis[bit + 1] for axis, bit in zip(AXES, key, strict=True)]
            subprocess.run(
                [args.cc, *flags, "-x", "c++", "-", "-o", exe],
                input=SOURCE,
                text=True,
                check=True,
            )
            symbols = subprocess.check_output(
                ["nm", "-C", "--defined-only", exe], text=True
            )
            names = {s.split(" T ", 1)[1] for s in symbols.splitlines() if " T " in s}
            (joint,) = [n for n in names if n.startswith("joint(")]
            (dialect,) = [n for n in names if n.startswith("dialect(")]
            rows[key] = dict(
                layout=subprocess.check_output([exe], text=True),
                joint_symbol=joint,
                dialect_symbol=dialect,
            )
            if compact and rows[key] != baseline[key]:
                raise ValueError(f"reference changed at {key}: {rows[key]}")
    with args.output.open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow([a[0] for a in AXES] + list(next(iter(rows.values()))))
        for key, row in rows.items():
            writer.writerow([*key, *row.values()])
    if compact:
        print(f"{len(rows)} representative builds")
        return
    for observation, axes, outcomes in project(rows):
        print(observation, ",".join(axes), 2 ** len(axes), outcomes)


if __name__ == "__main__":
    main()
