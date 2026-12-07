---
doc_type: contributor
audience:
  - contributor
level: advanced
lifecycle: active
generated: false
---

# L4 SYCL device replay covers DPC++ SPIR64 targets

Index: [Known gaps](../known-gaps.md)

**Status (2026-12-07): PARTIAL.** The checker captures separate device
source evidence for `spir64`, `spir64_x86_64`, `spir64_gen`, and named
Intel GPU targets such as `intel_gpu_pvc` and `intel_gpu_bmg` in unpinned
DPC++ builds. The driver plans the full target list. Replay identifies
each frontend by its triple and, for named Intel GPUs, its generated
target predefine. Host replay runs the device jobs that generate its
integration headers before collecting the host AST or macro stream.
AbiForge verifies these contexts with compiled clients and saved snapshots.

Device-specific frontend options and accelerator targets outside this
set still need a way to identify and replay their exact jobs.
The comparison reports unavailable evidence for those targets and for a
device target whose replay is missing or incomplete on either side.
Explicitly pinned compile commands keep their original single-pass replay
behavior.
[Source replay design](../adr/030-source-abi-replay-and-linked-source-surface.md)
