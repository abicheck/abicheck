# C bit-field representation under a fixed transport

For the [bit-plain clause](sysv-amd64-clauses.md), the effective signedness
is an input to the model. Both measured C17 compilers interpret a plain
`int` field as signed by default. GCC also accepts `-funsigned-bitfields`.
The AMD64 text states an unsigned range. This discrepancy stays open.
The added checks refine the existing `sysv-named-bit-field-signedness`
witness. Counting each flag, width or control as a new class would count
the same obligation repeatedly.

## Proven projection

[SysvBitSign](../../formal/lean/AbiLean/SysvBitSign.lean) models a named C
int bit-field of fixed width 1 through 31. An input fits the released
field. The high bit determines whether its decoded integer changes under
the other signedness. In particular a negative signed value can be sent
without an out-of-range assignment. The window lemma permits surrounding
bits. The transport theorem concerns a single field at offset zero and
proves equal argument allocation even with a prefix and suffix. It makes
no assertion about the layout of arbitrary containers. Width 32 needs
separate promotion reasoning.

For a fixed Datum.value read by receive, 31 widths times four ordered
sign pairs give 124 edits. Three representatives suffice and are necessary
for the [report](../../formal/fixtures/sysv_bit_sign.tsv). The two equal
pairs give NO_CHANGE. The two unequal pairs give BREAKING with opposite
type operands. The projection includes verdict, code, symbol, description,
old and new type, member and affected symbol. Report metadata such as
paths, provenance and finding IDs is outside this projection. Lean proves
that removing either sign loses even the Boolean decision. This proof
assumes the two effective signs, not a verified compiler or DWARF reader.

## Measured evidence

* GCC 14.2 and Clang 19.1.7 each exercise two positions at every width,
  with plain, explicitly signed and explicitly unsigned declarations.
  A fourth GCC build applies the flag to plain declarations. The matrix
  checks 434 field encodings and 3416 DSO calls. The signed and unsigned
  variants disagree on 244 calls and agree on 244 per compiler. The
  transport and positions agree. Native runs took 1.99 s and 0.89 s.
* The GCC CLI test uses width five. The released caller passes −1 or 31.
  Replacing the DSO reverses the interpretation. Separately compiled
  volatile controls change machine code and keep the result. An explicit
  signed declaration remains signed under the flag. Explicit unsigned and
  plain with the flag agree, including the resolved type slot.
* Paired DWARF (L1/L1) supplies all four reports. In a second construction
  both implementations mask the value with 31. Stripping those DSOs yields
  identical files and their headers are identical. Keeping either side
  fixed, the two possible opposite sides therefore collapse at L0 even
  with the plain header added. The stripped comparisons returned NO_CHANGE.
  This proves a data requirement for the **declaration diagnostic**.
  The masked functions behave alike, so this example supplies no evidence
  of a behavioral difference. The unmasked probes above establish the
  concrete failing calls.
* A stripped old DSO with its plain header and a new DSO with DWARF and
  header also detected the change under the measured default. That route
  presumes the old default and cannot recover arbitrary old flags. The
  complete CLI test took 16.33 s locally. Timings include compilation and
  controls. They do not estimate the cost of enumerating arbitrary clients.

The matrix replay builds both signs of both versions with DWARF, calls
the public dump and compare APIs and verifies every report against the
Lean export. Every equal-sign control has changed stripped bytes.
The timings are elapsed seconds under concurrent local test load, including
compilation, stripping and extraction. They are separate from the CLI and
native call measurements above.

| Compiler | Full (124 comparisons, 124 builds) | Basis (3 comparisons, 4 builds) |
| --- | ---: | ---: |
| GCC 14.2.0 | 19.38 | 2.97 |
| GCC 13.3.0 | 30.20 | 0.78 |

GCC 13.3.0 writes `__unknown__` as the base name in the flag variant.
The extractor recovers the effective unsigned int carrier only for an
AMD64 64-bit object with a direct four-byte DW_ATE_unsigned base DIE,
a 1–32 bit field and a GCC C unit recording the unsigned default
(`-funsigned-bitfields` or `-fno-signed-bitfields`). The 32-bit case is
outside the proof of integer promotion. Typedefs retain their names.

The build join requires a GCC C producer recording the option, matching
record size and all named members, equal positions and widths, and an
unsigned 4-byte integer encoding for each corrected field. Ambiguity or
conflicting definitions prevent the update. Missing producer strings,
mixed translation units and other integer base types remain open.

## Replay

```sh
(cd formal/lean && lake build AbiLean.SysvBitSign &&
 lake env lean --run SysvBitSignExport.lean > /tmp/sysv_bit_sign.tsv)
diff -u formal/fixtures/sysv_bit_sign.tsv /tmp/sysv_bit_sign.tsv
python -m pytest -q --durations=4 tests/test_sysv_bit_sign*.py tests/test_compiled_c_bitfield_sign.py
```
