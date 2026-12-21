# A minimum schedule for nested C and C++ upgrades

This experiment targets Linux x86-64 LP64. A client built against **any**
old configuration can encounter any different new configuration.
ABIForge chooses the smaller schedule before compilation. A separate full
replay checks whether that choice preserves observations for the installed
checker and toolchain.

## Scope and minimum

A public `Batch` object has a leading byte, two `Leaf` elements and a final
marker byte. Each leaf holds a byte, an enum with values 0 and 42, then a
byte. Per compiler and language, cross `-O2` and `-O0`, natural packing
and `-fpack-struct=1,2,4` (one cap per build), and default enum width
versus `-fshort-enums`. All 16 profiles use the same header.

| Enum | Packing | Leaf stride | Second mode offset | Marker offset | Batch size |
|---|---|---:|---:|---:|---:|
| default | natural or 4 | 12 | 20 | 28 | 32 |
| default | 1 | 6 | 8 | 13 | 14 |
| default | 2 | 8 | 12 | 18 | 20 |
| short | any | 3 | 5 | 7 | 8 |

All measurements are in bytes. For this family the ELF object size uniquely
identifies the layout. Preserve every **ordered** size pair. Each same-size
control must involve two different build profiles. Identical ELF bytes
are allowed, since distinct command lines can have the same effect.

[The Lean model](lean/AbiLean/NestedUpgrades.lean) proves that the full
domain contains 240 ordered replacements. The minimum is **eight provider
profiles and sixteen comparisons**. Four sizes give sixteen ordered keys,
and the four diagonal controls force two builds per size. The schedule
attains both bounds by selecting one optimized old and one unoptimized
new build per size. Its sixteen comparisons include twelve breaks and
four controls. The full matrix has 168 breaks and 72 controls.

The theorem about retaining a checker fault requires both the original
observation and the faulty one to be stable under the projection. Every
fault confined to one ordered size pair is stable and needs a witness.
A fault specific to unoptimized **old** builds escapes the reduced schedule.
The proof covers the model and its fixed family. The correspondence to
real compilers, the checker and any particular mutation requires replay.

## Evidence and acceptance

The runner builds stripped `-g0` providers, checks ELF sections and export
sizes, and compares an independent compiler layout probe with the Lean
table. The checker gets the binary and public header only. It never gets
the variable optimization, packing or enum flags. Run both CastXML and
Clang. Keep GCC C17, G++ C++17, Clang C17 and Clang++ C++17 separate.

Each old executable calls a scalar byte accessor with its compiled marker
offset, once against its matching library and then against replacements.
The provider writes only 119 at the marker after zeroing the bytes. It
returns 255 beyond the end of the object. Thus a moved marker gives 0 or
255 without an out-of-bounds read or incompatible aggregate call.
Volatile stores isolate this test from incidental libc imports. In a
preliminary Clang build, using `__builtin_memset` instead introduced
a `memset` import at `-O0` alone. That changes a checker observation even
at identical layout.

A broken replacement requires `BREAKING` and `SYMBOL_SIZE_CHANGED` on
`batch` with the actual sizes in order. A control requires `NO_CHANGE`
and no findings. The standalone verifier independently reconstructs the
matrix and checks every old-client sample and full typed judgement against
the representative, including attribution, duplicate findings and
severity. A reduced-only run cannot validate this premise. This measures
observations, with no claim of branch coverage or transfer to a private
object, equal-size displaced fields in another family, or L3.

## Reproduce from the repository root

Use Lean 4.15.0, GCC, Clang, binutils and both header frontends.

```bash
set -euo pipefail
out=$(mktemp -d)
(cd formal/lean && lake build AbiLean.NestedUpgrades &&
  lake env lean --run NestedUpgradesExport.lean > "$out/table.csv")
diff -u formal/fixtures/nested_upgrades.csv "$out/table.csv"
export PYTHONHASHSEED=0
for backend in castxml clang; do
  python -m abiforge.run.nested_upgrades "$out/$backend-reduced.json" --mode reduced --backend "$backend"
  python -m abiforge.run.nested_upgrades "$out/$backend-full.json" --mode full --backend "$backend"
  python -I -S research/standard-space/compatibility-basis/verify_nested.py \
    --backend "$backend" "$out/$backend-full.json" "$out/$backend-reduced.json"
done
```

The formal workflow checks the table export and publishes both JSON reports
in each `linux-l2-families-*` artifact.
