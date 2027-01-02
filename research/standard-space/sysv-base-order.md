# Direct base order at a shared C++ object

Linux x86-64 SysV LP64, ELF, C++17, Itanium C++ ABI §2.4 II and III,
C++ [class.access.base]. The exported `extern "C" Pair* item()` returns a
pointer to one static object. `Pair` is a struct with two distinct direct
nonvirtual bases and no other components. `Left` contains one int and
`Right` contains two ints. Neither has tail padding, an empty subobject
or a virtual table. Alignment is four bytes. With no primary base or
address conflict, allocate in declaration order at the aligned end.

| Order | Left offset in bytes | Right offset in bytes | Size in bytes |
| --- | ---: | ---: | ---: |
| Left, Right | 0 | 4 | 12 |
| Right, Left | 8 | 0 | 12 |

## Checked model

[SysvBaseOrder](../../formal/lean/AbiLean/SysvBaseOrder.lean) uses bit
zero for the reverse order. Bits one and two request explicit public
inheritance of Left and Right respectively. Omitted access in a struct
also means public. `covers` reaches every declaration in this grammar.
`same_size` computes the common size. `witness` characterizes a changed
base adjustment, and `reader` proves that this change is exactly when
the three distinct stored words fail to round trip.

Of the 8 × 8 ordered pairs, 32 preserve both addresses. Sixteen move
Left to bit 64 and Right to bit zero. Sixteen do the reverse. For the
fixed record name, SONAME and complete DWARF on both sides, `preserves`
retains the witness bit, verdict, exit code and every ordered finding
including symbol, description and operands. The offsets in the two
`base_class_offset_changed` messages are in bits. The order operands of
`base_class_position_changed` and the `soname_bump_recommended` text
also participate. `minimum` proves a lower bound of three representatives
for this output. Unchanged orders share one report. Their absolute
offsets still appear separately in the [table](../../formal/fixtures/sysv_base_order.csv).
The projection excludes paths, provenance, timings and other report metadata.

The CSV starts with old and new masks, representative masks, old Left
and Right byte offsets, new Left and Right byte offsets, the failure
bit, verdict and exit code. Each remaining group of five fields contains
a kind, symbol, description, old operand and new operand.

## Native evidence

[The test](../../tests/test_sysv_base_order.py) builds real providers,
an old writer executable and a reader DSO. Only providers and, in the
header experiment, installed headers go to the checker. The two fresh
peers share the object via `item()`. The writer stores 11, 22 and 33 in
the three named fields. The matching reader must succeed first. Replacing
the provider and rebuilding the reader against its header while retaining
the old writer demonstrates one permitted deployment. Both peers measure
the addresses from compiled derived-to-base conversions. The provider
itself performs no field accesses. A deployment without any peer using
the new layout need not fail.

A private revision word changes even the stripped bytes between releases.
At a fixed revision, reversing the order with the GNU build ID disabled
produces **byte-identical stripped providers**. Holding either opposite
input fixed gives the same available L0 bytes for a preserving and a
breaking comparison. Together with `need_both`, this establishes a
worst-case minimum of L1 / L1 on the complete-DWARF ladder. The native
check exercises L0 / L0, L0 / L1 and L1 / L0 on all three representatives.
These weaker pairs remain UNCONFIRMED. Header substitution uses stripped
providers plus CastXML declarations on either side or both. It compares
the same change records and accounts separately for the missing-new-DWARF
warning. Compiler, loader and extractor correspondence is measured.
This result excludes virtual inheritance, packing, empty bases, incomplete
debug types and arbitrary class hierarchies.

## Reproduction

```sh
(cd formal/lean && lake build AbiLean.SysvBaseOrder &&
 lake env lean --run SysvBaseOrderExport.lean | diff -u ../fixtures/sysv_base_order.csv -)
python -m pytest -q -s -m integration tests/test_sysv_base_order.py
```

### Measured run

Local wall seconds under concurrent workspace load, including builds, L1
comparisons and native probes. The separate weaker-input and header
experiments are outside these timers.

| Producer | Full 64 | Basis 3 |
| --- | ---: | ---: |
| GCC 14.2.0 | 87.650 | 14.422 |
| Clang 19.1.7 | 91.496 | 20.589 |

All 128 full and six repeated basis comparisons passed. The 18
weaker-input comparisons and 18 header comparisons (CastXML 0.8.0)
also passed. These timings describe this run only.
