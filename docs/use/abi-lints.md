---
doc_type: reference
audience:
  - library-maintainer
  - ci-owner
level: intermediate
lifecycle: active
generated: false
depends_on:
  - abicheck/buildsource/cross_source_checks.py
  - abicheck/buildsource/cross_source_checks_coherence.py
  - abicheck/policy/knowledge_hazards.py
  - abicheck/model/knowledge/pack.json
---

# Single-build ABI lints

Run an audit to check the consistency of a library's exports, public
declarations, and build and source evidence within one build.

```bash
abicheck compare --no-baseline build/libfoo.so -H include/ -o json=audit.json
```

Supply the public headers and build options for the specific variant being
audited. Add matching [build and source evidence](evidence-depth.md) for
checks that need it. For GitHub Actions wiring, report fields, supported
archive inputs, and an example of gating on a missing export, see
[Single-Build Audit](../integration/scenarios/single-build-audit.md).

## Cross-source checks

| Finding | What it checks | Required evidence |
| --- | --- | --- |
| `unversioned_exported_symbol` | ELF exports without a version | ELF dynamic symbols and a real version definition. Unversioned ELF libraries and static archives are outside this check. |
| `exported_not_public`, `public_not_exported` | Exports missing a public declaration, and public declarations with an export obligation missing from the binary | Export table and declaration provenance. The checks use the selected public headers and the observed link names. |
| `private_header_leak` | Public declarations that expose private declarations or types | Header/declaration provenance that identifies the public and private origins. |
| `rtti_for_internal_type` | An exported RTTI symbol for an internal type | Export table and resolvable type provenance. |
| `header_build_context_mismatch` | ABI-relevant options disagree between the header parse and the recorded build | L2 header AST and L3 build evidence with comparable options. |
| `compile_context_conflict` | ABI-relevant compile contexts disagree within the build | L3 per-translation-unit build evidence. |
| `odr_type_variant`, `identity_collision_detected` | Conflicting definitions across translation units, or distinct declarations mapped to one source identity | L4 linked source surface with parsed facts. |
| `source_surface_dso_mismatch` | A linked source surface with reachable declarations maps to none of the binary's exports | L4 linked source surface and binary exports with sufficient reconciliation evidence. |
| `public_to_internal_dependency` | Public declarations reach internal declarations or types | L5 semantic graph with declaration or type dependency edges. A structural-only graph supplies insufficient evidence. |

## Build-option hazards

[ABIForge compiler experiments](https://github.com/abicheck/abicheck/tree/main/abiforge/receipts/knowledge)
supply rules for layouts that can depend on build options. The audit checks
direct by-value members of non-opaque records. When the public surface can be
resolved, it restricts the search to records reachable from that surface.

| Member | Option | Rule scope |
| --- | --- | --- |
| `wchar_t` | `-fshort-wchar` | GCC and Clang rule with no binary-format predicate. |
| `long double` | `-mlong-double-64` | GCC and Clang on x86-64, identified using ELF machine metadata. |
| Recognized libstdc++ containers such as `std::vector`, `std::map`, and `std::unordered_map` | `-D_GLIBCXX_DEBUG` | GCC and Clang rule for ELF. |

Each matching rule produces one `build_config_layout_hazard` per record.
The finding is advisory by default and includes the rule ID and any unknown
or extrapolated compiler scope. It identifies a potential layout risk. Padding can absorb a change,
so confirming a size or offset change requires comparing the actual builds.

The lint does not follow pointer or reference members, expand typedefs to
search for hazards, or recursively inspect nested members. The container
rule excludes `std::string` and `std::array`. The knowledge pack has no
single-build hazard rule for `-fshort-enums`.

## Interpret a clean run

Read the findings alongside the available evidence and coverage warnings.
Binary-only input cannot establish whether a declaration is missing from
a public header, and an empty source replay supplies no ODR coverage.
The audit report lacks a complete per-check status table, so an empty
`findings[]` cannot distinguish every skipped check from one that ran clean.
This mode reports candidate-side hygiene. To check what changed for existing
consumers, supply a baseline for a [two-sided comparison](cli-usage.md).
