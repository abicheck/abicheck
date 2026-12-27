# Remaining Clang 19 Linux driver candidates

On Debian Clang 19.1.7 the [paired switches](CLANG_ABI.md) and
[directed upgrades](CLANG_ROUTES.md) exercise 66 of 91 candidate entries
in the local driver inventory. This campaign exercises 19 more in linked
libraries. Five fail strict driver checks and one fails at link time. The
[Lean inventory](../formal/lean/AbiLean/ClangDriverInventory.lean) has one
record for each of the 91 spellings and proves that no spelling occurs
twice. The [export](../formal/fixtures/clang_driver_inventory.tsv) records
each disposition. The linked-evidence rate is 85/91 (93.4%). The rate for
linked evidence or a reproduced limitation is 91/91 (100%).
The denominator is the candidate filter applied to this compiler's help
output. A parameterized option counts once. A linked experiment can be a
control, a refusal or a miss. **85/91 measures options exercised**, and
says nothing about recall across arbitrary C or C++ programs.

## Reproduce

Use the [directed upgrade prerequisites](CLANG_ROUTES.md#reproduce) on
Linux x86-64 with GNU ld supporting i386. The 32-bit libraries link with
`-nostdlib` and never execute. No 32-bit system headers or loader are needed.
Keep the generated reports outside the checkout.

```sh
python -m abiforge.run.clang_abi /tmp/pairs.json --full
python -m abiforge.run.clang_routes /tmp/routes.json --full
python -m abiforge.run.clang_frontier /tmp/full.json --full
python -m abiforge.run.clang_frontier /tmp/short.json
python -m abiforge.run.clang_frontier_verify /tmp/short.json --reference /tmp/full.json --routes /tmp/routes.json --pairs /tmp/pairs.json --inventory-json /tmp/clang-inventory.json
cd formal/lean
lake build
lake env lean --run ClangI386Export.lean | diff -u ../fixtures/clang_i386.csv -
lake env lean --run ClangDriverInventoryExport.lean | diff -u ../fixtures/clang_driver_inventory.tsv -
```

The verifier checks all three full reports and the shared driver inventory
before computing the union. The independent short rebuild must reproduce
the same library digests, compiler observations and checker results.

## Linux i386 C calls

Start from a fixed caller using memory return, caller cleanup and default
alignment. Build 32 possible replacement libraries. Return mode
(`-fpcc-struct-return` or `-freg-struct-return`) and stack cleanup
(`-mno-rtd` or `-mrtd`) each have four histories, two single settings
and two opposite orders. The third switch is `-malign-double`.
Every replacement includes a private implementation change.

Check the ELF machine, class and absence of debug information, then inspect
LLVM definitions for the return of a one-int struct, stack cleanup and the
size of a char/double record. The scanner receives the stripped library
and public header. It lowers declarations separately. No mismatched call
is executed.

| Header context | Breaks found | Missed | Clean controls |
| --- | ---: | ---: | ---: |
| Actual build options | 28 | 0 | 4 |
| Target and common flags only | 0 | 28 | 4 |

The [Lean model](../formal/lean/AbiLean/ClangI386.lean) projects each
history onto its final settings. Eight representatives suffice if observations
agree within each key. At least eight are required if observations distinguish
the keys. The full replay checks both premises for this fixture, including
both scan contexts and exact findings. The count excludes the fixed old
library. The proof does not claim that arbitrary flags obey last-option-wins
or that a binary reveals its header flags.

## Other experiments

| Intervention | Independent observation and L2 result |
| --- | --- |
| Target OS macros | Public record grows from 4 to 8 bytes. Only matching flags reveal the change. |
| x86-64 to i386 | Both scans identify the machine and record size changes. Both retain the target. |
| C to C++ with `-x` | The C export becomes mangled. Matched profiles refuse comparison. Parsing both headers as C reports the lost public export. |
| Legacy global delete visibility | The export disappears and the checker reports allocator risk. Allow its deprecation for this build only. |
| DWARF to ignored exceptions or SEH | Personality or invoke changes in IR. The checker reports removed runtime imports as compatible. This gives no assurance that an exception can cross the boundary. |
| Explicit Itanium, Microsoft version aliases, LTO auto and jobserver | Stable export, equivalent driver version or full bitcode lowering. All three public controls stay clean. |
| Strict flexible arrays and destructor registration | Object-size reasoning or the registration routine changes while the tested public interface stays clean. |

On this x86-64 driver `-mcpu=x86-64` is unsupported. With warnings treated
as errors `-regcall4`, `-fasync-exceptions`, `-fno-rtti-data` and
`-fxl-pragma-pack` are unused. The SJLJ variant emits IR but lacks
`__gxx_personality_sj0` and the SJLJ registration functions at link time
with `-z defs`. None earns a detection. A different target or runtime
requires a fresh experiment.
