# Replaying quiet Linux L2 clients

Run this from the repository root with GCC, GNU binutils and both header
frontends on Linux x86-64. The C and C++ libraries are stripped. Only the ELF
and public headers reach the checker. The compiler diagnostics, executables,
runtime outputs and ELF import checks form a separate oracle.

```bash
for backend in castxml clang; do
  python -m abiforge.run.l2_checklist "/tmp/clients-$backend.json" \
    --backend "$backend" --clients-only --strict-clients
done
```

The full [diagnostic checklist](../docs/contribute/plans/abiforge-compatibility-basis.md#auditing-the-linux-l2-diagnostic-list)
includes the same probes. The focused run covers five pairs and cannot
stand in for that full run. Inspect `focused_clients` for counts and
`experiments[case].evidence.focused` for individual replays. The command
writes the receipt before returning failure in strict mode. A failed build,
wrong result, lost required finding or missing evidence fails either mode.
Without strict mode the command measures false positives for comparison
across checker versions.

## What to expect

Each row starts with a change for which the generic client kept working.
A second use tests a more specific contract.

| Change | Independent observation | Compatible variation |
|---|---|---|
| C field becomes atomic | An address can no longer be returned as `int *` under the compiler's incompatible-pointer diagnostic. The old binary checks binding only, avoiding a call with a mismatched record. | Spell the field `signed int`. |
| C object loses const | An old `extern const` redeclaration conflicts with the new header. A direct read still gives 3. | Reorder and spell out the unchanged qualifiers and signedness. |
| C++ opaque type becomes complete | A size-constrained overload becomes viable on recompilation. The frozen client still chooses the fallback. | Grow the private object and keep it opaque. |
| C++ implementation member renamed | Only the tested direct use of the detail name fails to compile. The public inline getter still returns 3. | Rename the holder's private pointer and update the getter. |
| Empty version node disappears | The client imports `api_v1_open@LIBEDIT_1.0`. No exported symbol was assigned to the removed node. | Add another unused version node. |

Only the two C cases contribute additional public source breaks to
`client_coverage.combined`. The other three observations stay distinct in
`focused_clients.effects`. None demonstrates that an old binary fails.

## Two independent false positive checks

For each variation, build against both releases and run each executable
with each provider. Check the dynamic imports and the replaceable dependency
name before execution. Compare the libraries in both directions. These
ten directed comparisons count each `BREAKING` or `API_BREAK` verdict once
in `false_blocks`. Warnings remain visible in `control_verdicts`.

A separate C++ library shares an implementation type between A, with an
inline getter, and B, with an out-of-line getter. C has an inline getter
on a different type with a similar name. Require the renamed inline member
finding on A exactly once. List any extra holders in
`unrelated_inline_subjects`. This checks attribution even when the overall
verdict is correct. Both false positive checks gate `--strict-clients`.
