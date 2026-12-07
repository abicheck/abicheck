---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# L4 SYCL device replay covers DPC++ SPIR64

Index: [Known gaps](../known-gaps.md)

**Status (2026-12-07): PARTIAL.** The checker captures both source contexts
when a real DPC++ compile command uses the default SPIR64 target or an
explicit single SPIR64 target. It replays the selected translation units
with `-fsycl-device-only` and stores the result alongside the host facts.
Host replay uses the driver job plan when DPC++ schedules a device pass
to generate the integration headers. ABI Forge checks host and device
inline-body and macro findings after saving and loading the snapshots.

L4 device coverage remains open for AOT targets and builds that name
multiple device targets. The checker records those configurations as
unavailable. The comparison also reports incomplete evidence when a
device translation unit fails or only one snapshot provides the
projection. Explicitly pinned compile commands keep their original
single-pass replay behavior.
[Source replay design](../adr/030-source-abi-replay-and-linked-source-surface.md)
