# Unsigned bit-field allocation units

## Rule and observer

AMD64 psABI §3.1.2 supplies the low-to-high allocation order, the
containing type boundary and the zero-width barrier for this profile.
Use little-endian LP64, default alignment, unpacked records, 32-bit
unsigned int units, no packing pragmas or Microsoft layout. After
a prefix and an unnamed zero-width unsigned field, place a, b and c.
Both b and c have width 16. The same total size can hide a moved b.

| Edit to a or barrier | b start relative to the first unit, in bits | Old caller |
| --- | --- | --- |
| ordinary unsigned to width 8 | 32 → 8 | breaks |
| width 8 to ordinary unsigned | 8 → 32 | breaks |
| 8 to 12 | 8 → 12 | breaks |
| 16 to 17 | 16 → 32 | breaks |
| insert barrier before b after width 7 | 7 → 32 | breaks |
| remove barrier before c after 16 + 16 | 16 → 16 | keeps |

[BitUnits](../../formal/lean/AbiLean/ApiVariants/BitUnits.lean) computes
placements with Member.start. The shift lemma transports the relative
offsets over any aligned prefix. This establishes a field access property.
It leaves the register or stack transport of the enclosing object open.

## Diagnostic reduction

[SysvBitUnits](../../formal/lean/AbiLean/SysvBitUnits.lean) fixes a C17
DSO with no SONAME and one export `int receive(struct VRec)`. The prefix
is an unsigned char array of length 1 through 8. The barrier rounds to
bit 32 or 64. Absolute offsets appear in diagnostics, so the two phases
must stay distinct for changes. Theorems `preserves`, `covered` and
`minimum` reduce 6 × 8 cases to 11 distinct reports. The
[table](../../formal/fixtures/sysv_bit_units.tsv) has 12 lookup rows
including one duplicate control. The observation includes verdict,
ordered codes, symbol, description, old and new operands, field and
affected exports. Internal metadata and unrelated warnings are outside
the equality. Unbounded prefix lengths alone would allow arbitrarily
many different offset strings in an unbounded source model.

The `breaking_iff` witness uses a live bit of b that changes its
interpretation. The `evidence` theorem requires both declarations to
recover the report uniformly. The native erasure test hides either
declaration behind identical stripped bytes using constant bodies.
This lower bound concerns reporting a layout contract. It makes no
claim that a constant body reads the field.

## Measurements

Run from the repository root with the native toolchain installed.

```sh
(cd formal/lean && lake build && lake env lean --run SysvBitUnitsExport.lean) > /tmp/build-and-table.log
(cd formal/lean && lake env lean --run SysvBitUnitsExport.lean) | diff - formal/fixtures/sysv_bit_units.tsv
python -m pytest -q -s tests/test_sysv_bit_units.py tests/test_mixed_bit_fields.py
python -m abiforge.run.api_variants measure "$(mktemp -d)/cases.jsonl" --only struct/bitfield_ struct/field_to_bitfield --jobs 4
```

Linux x86-64, GCC 14.2, Clang 19.1.7, binutils 2.44, glibc 2.41.
Elapsed seconds include builds and checker runs under concurrent load.

| DWARF on both sides | Full 48 | Reduced 11 |
| --- | ---: | ---: |
| GCC | 59.16 | 15.93 |
| Clang | 98.55 | 31.54 |

Fresh probes read field masks from memory and exercise the old caller.
The checker gets only the two libraries. L1/L1 recovers the report.
With GCC and CastXML 0.8 the same field findings are also checked for
L2/L1 and L1/L2 using a header with a stripped DSO on the L2 side.
Removing the sole header for the 16 to 17 edit gives UNCONFIRMED in
both directions. A changed control can retain an unrelated missing
debug warning. The mixed detector requires an exported matching
direct by-value parameter and unambiguous named layout facts.
Pointers, conflicting definitions and missing widths need separate evidence.

The broader C and C++ API schedule uses different observers and L2/L2.
Across the six classes, 294 cases (276 newly generated) took 642.365 s
with four jobs. Each compiler produced 245 broken old callers and 49
preserving controls. Rebuilt callers accepted all cases. Both header
readers agreed. These receipts do not establish minima for all 294 cases.
