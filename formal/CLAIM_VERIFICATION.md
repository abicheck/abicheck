# Checking reports against independent measurements

abicheck reports a finding. A separate, smaller checker then asks whether
binutils and the compiler measured the same change. The checker never calls
an abicheck detector, reads no snapshot and changes no verdict.

```sh
python -m abiforge.run.claim_campaign /tmp/claims            # every pair, installed compilers
python -m abiforge.run.claim_campaign /tmp/weak --lane binary --toolchain gcc
python -m abiforge.run.claim_campaign /tmp/mine \
    --check old/lib.so old/api.h new/lib.so new/api.h --lang c
python -m abiforge.run.phase_campaign /tmp/phases            # where a fact was lost
python -m abiforge.run.bounded_domains /tmp/bounded          # small domains in full
```

Use a new output directory each time. The commands need Linux, binutils,
CastXML and GCC or Clang. `bounded_domains` also needs x86-64. Exit 0 means
that measurements were made, refuted no finding and, with full evidence, showed
no change the report leaves out. It does not mean that every finding was
confirmed: `insufficient_evidence` and `unsupported` claims do not fail a run.
`claim_campaign` prints how many there were. A campaign writes
`receipt.json`, and `claim_campaign` also writes `claims.json` with every
answer. `--check` writes only `claims.json`.

## What a result says

`--check` writes one sidecar (`schema` 1). A campaign writes a list with pair,
toolchain, lane, verdict and that sidecar under `verification`.

`claim_campaign` answers each finding, using words that map onto the existing
[record assurance](ASSURANCE.md) terms.

| Outcome | Assurance term | Meaning |
|---|---|---|
| `independently_checked` | `verified` | Both sides were measured and the reported fact, values and decision follow. |
| `contradicted` | `conflict` | A measurement refutes the finding, or it repeats another one. |
| `conflicting_evidence` | `conflict` | Two sources disagree about one fact or about the target. |
| `insufficient_evidence` | `unknown` | A fact is missing, a name is ambiguous or an inventory is not complete. |
| `unsupported` | `unknown` | No independent rule covers this kind. |

The sidecar holds per claim the id, kind, entity,
reported and measured values, rule, sources, assumptions and what stays
unverified. Two more lists complete it:

- `omissions`: a measured change that no finding accounts for.
- `preserved`: properties measured equal on both sides. Nothing else is called
  preserved. Missing information never lands here.

A removal is confirmed only when the source lists the whole inventory of the
other side. A run that measured nothing does not agree.

### Evidence by origin

| Origin | Where it appears |
|---|---|
| Observed | `readelf` symbols, versions and DWARF text, sizes from a compiled probe, G++'s class dump |
| Extracted | What an abicheck snapshot states. Only the phase campaign reads it |
| Inferred | Anything a rule derives, such as a replaced overload matched by name |
| Independently confirmed | `independently_checked` claims and `preserved` facts |
| Formally established | Only the statements proved in `lean/`, about their stated models |
| External assumption | The `assumptions` list: headers match the binaries, names identify entities, one target ABI, the measuring tools are right. How a small record is returned follows the x86-64 rules in `abiforge/model/sysv_return.py`, unknown where they do not settle it |
| Unsupported, missing, conflicting | `unsupported`, `insufficient_evidence`, `conflicting_evidence` and `gaps` |

### When less is visible

`--lane` picks what abicheck may see. The default is `full`, and the scheduled
[workflow](../.github/workflows/compatibility-assurance.yml) runs all four: debug information and headers (`full`), debug
information only (`debug`), headers only (`headers`), and a stripped binary alone
(`binary`). The measurements
always use the full build. A lane fails when abicheck says `NO_CHANGE`,
`COMPATIBLE` or `COMPATIBLE_WITH_RISK` over a measured change that its report
leaves out. In the stripped lane every such change carries `UNCONFIRMED`.

## Where a fact was lost

`phase_campaign` follows one comparison through nine phases and names the
first that departs from the measurements: observation, extraction,
serialization, detection, policy, gate, JSON, SARIF and the command itself.
[PHASE_VALIDATION.md](PHASE_VALIDATION.md) checks two supplied fact kinds on
your own dumps. This campaign measures its facts and covers every rule above.
The command phase runs `abicheck compare` as a process for one pair per family
and one control. SARIF has no member or position field and is held to the rest. A compiler or
binutils measurement that is missing on either side fails the first phase, and
the verdict is checked apart from the exit code, since three verdicts exit 0.

## Small domains in full

`model/bounded_domains.py` enumerates each domain and pins its size. A domain
that shrinks fails the run.

| Domain | Cases | Held to |
|---|---:|---|
| Records of 1 to 3 scalars from `char`, `short`, `int`, `double`, natural and packed | 168 | GCC, Clang, the Lean export, array stride |
| Argument lists of up to 9 INTEGER and SSE values | 1,023 | A machine caller with a marker in every register and stack word, GCC, Clang, the Lean export |
| Ordered record pairs | 28,224 | The claim rules: 142,230 true claims accepted, the reversed ones refused |
| Ordered argument-list pairs | 1,046,529 | The rule that a shortened list keeps its remaining slots |
| Ordered pairs of records with up to 2 members, compiled into one library pair | 1,600 | abicheck's public route |

[BoundedDomains.lean](lean/AbiLean/BoundedDomains.lean) proves for argument
lists of any length that dropping trailing parameters moves no remaining one,
and that the enumeration is complete. The register order is a premise. The
compiled probes test it, they do not prove it.

## Ideas taken from Rattle

We read [Rattle](https://github.com/anthropics/rattle) and took principles.
No Rattle code, build or runtime is used.

| Principle and source | Problem here | Before | Now | Limit | How it is tested |
|---|---|---|---|---|---|
| A small checker rechecks a producer's claims and states what it trusts (`bootstrap/recheck`) | A detector and its test can share one mistake | Field offsets only | 54 finding kinds against measurements | Other kinds stay `unsupported` | One damaged claim per failure mode |
| A checker that did not finish has said nothing (`bootstrap/recheck`) | Missing data reads as clean | Record sidecar | Closed inventories, `agrees` needs evidence | Trusts binutils and the compiler | Dropping any evidence confirms nothing new |
| State what a claim leaves out (`docs/THREAT_MODEL.md`) | A finite test reads as a guarantee | Prose | `assumptions`, `unverified` and `gaps` per claim | The lists are written by hand | Sidecar test |
| Expected values never come from the tool under test (`tests/random`) | Regenerated expectations bless a defect | Rule in `abiforge/CLAUDE.md` | Facts from tools that share no code with abicheck | One compiler builds and measures | Two compilers, conflicts reported |

## Limits

- Linux ELF only. Other platforms, SYCL, build data and source evidence have no rule.
- [The coverage table](VERIFICATION_COVERAGE.md#declared-scope) tracks the current
  number of independent rules. Four of those rules have no compiled case yet.
  `struct_field_offset_changed`, `struct_field_type_changed`,
  `struct_size_changed` and `symbol_version_defined_removed`.
- A lost export of an inline member that every consumer defines for itself is
  listed as a gap, not demanded as a finding.
- Bit-field offsets rest on DWARF alone, because C has no `offsetof` for them.
- A passing campaign shows agreement on its pairs. It proves nothing about others.
