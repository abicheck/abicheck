# Itanium construction and destruction

The [passages](sysv-itanium-clauses.csv) partition lines 1814–2186 inclusive of
[abi.html at 2837827](https://github.com/itanium-cxx-abi/cxx-abi/blob/2837827a025f43d1fcfc37ec053d1314cfd1bba3/abi.html#L1814-L2186).
The SHA-256 of the LF file is
`f342de5630d98f208f165cb3231554f4850d1b7af3397c219aa642a340b684bf`.
The scope is §2.6 only. Each digest includes the last newline of its span.

```sh
python -m abiforge.run.sysv_spec_audit --itanium --source /tmp/abi.html
python -m abiforge.run.sysv_boundary_audit --summary
python -m pytest -q tests/test_two_build_profiles.py tests/test_sysv_vtt_virtual_thunk.py
```

The audit rejects gaps and overlaps. All 373 lines including headings,
examples and markup are assigned once. This checks transcription boundaries.
A single sentence can impose multiple obligations. The 31 entries include
28 rules (13 mapped, 15 open), one caution and two examples (all open).
Nine lines match the modal marker scan. No exclusion is assumed. The
[ledger](sysv-obligations.csv) gains 17 directed combinations including
seven new unordered pairs. None has a complete proof.

## Interpreting a row

Follow the ordered rule IDs into the [crosswalk](sysv-boundary-rules.csv)
and ledger for the Lean slots, witnesses, profiles and proof status.
A mapping identifies the observation. It leaves producer refinement open.
For a complete D containing a base B, the relevant state includes the
occurrence of B, phase, last writer of each shared virtual pointer,
VTT slice and index, address point, active RTTI and the positions of
virtual bases in D. The slot reached through the selected address point
determines the thunk and the adjusted receiver.

* Read the exported VTT size and resolve ELF relocations to the table
  and byte addend. A different load address alone has no significance.
  Neither a missing private construction symbol nor a change in table
  reuse alone proves a different client observation (§2.6.2).
* Use compiler layout evidence and DWARF inheritance edges to identify
  occurrences. The standalone layout of B cannot replace the offset of
  its virtual base in D. Offset-to-top and RTTI still refer to B.
* A valid old base initializer may read slot i in the supplied slice.
  If the new provider sends that call to the wrong receiver, this is
  a breaking witness even if the final D tables agree. The bounded
  [native test](../../tests/test_sysv_vtt_virtual_thunk.py) exercises
  this route. Equivalent table choices need a preserving control.
* A local VTT change with uncertain use needs the binding of the old
  initializer to that provider and the actual construction or destruction
  phase. Report that condition if it cannot be established. Resolving a
  final D slot alone cannot establish it.

Outstanding work includes shared virtual primary bases, sparse tables,
recursive subarray lengths, legal queries during unwinding, and proving
that the checker's table identities distinguish exactly the observable
changes. The VTT order note about identical structure needs reconciliation
with omission of the virtual tail from nested slices.
