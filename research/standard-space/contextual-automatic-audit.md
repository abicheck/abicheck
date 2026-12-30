# Automatic verdict audit for Linux x86-64 SysV LP64

The original provider-only run used the 38 provider pairs in the
[contextual evidence inventory](two-build-evidence.json).
Each comparison received its paired DSOs and any recorded per-side compile
databases. The run supplied zero scenario facts, zero startup executables
and zero generated caller programs. The measured result refers to those
provider pairs and the artifact availability in this run.

| Finding evidence | Classes | Decided before | Decided after | Unknown after |
| --- | ---: | ---: | ---: | ---: |
| ELF (L0) | 18 | 0 | 0 | 18 |
| Source replay (L4) | 18 | 0 | 0 | 18 |
| Source replay and graph (L4+L5) | 2 | 0 | 0 | 2 |
| Total | 38 | 0 | 0 | 38 |

With source replay omitted, the same run observed 18 class findings, all
unknown. The other 20 appeared when source or source-graph evidence was
enabled, with their deployment conditions still open.

ELF supplied one partial fact in four classes. In those pairs the replacement
did not have `DF_1_NODELETE`. Provider retention can still result from the
deployment's loader references and flags. None of the pairs supplies a
startup executable or a protected factory called unconditionally by an
exported cross-cast wrapper.

Additional native builds exercise automatic decisions. A mandatory version
need can produce a breaking verdict for an executable startup closure or a
DSO load closure. Loading the supplied entry DSO confirmed the break through
an indirect dependency. The controls include an already failing baseline, a
replacement eligible for unversioned fallback, and an ambiguous provider.
A public cross-cast wrapper yields a breaking verdict for that entry point
using L4 and L5 when its factory cannot be interposed. The factory and the
wrapper may be compiled in separate translation units. Those historical results describe the provider-only input profile.

The current checker establishes a breaking route for all 38 registered
pairs. Four use paired artifacts and a static source proof. Three use an
L0 paired ELF closure, with both static and native admission results.
Thirty-one use paired public headers and a freshly generated caller,
along with the finding evidence shown below. The closed-scope static
route also needs the loader's runtime DSOs. In the unversioned fallback
row, the ELF closure must include a dependent that carries the actual
strong version need.

The Linux ABI map replays 77 native controls for the 38 classes after building
the guard, ELF and dispatch fixtures from source. The `linux-sysv-contextual-controls`
artifact contains the provider hashes, the actual traces, the facts exercised
by each control, and the checker diagnostics. Each class must produce both a
compatible and a breaking control while the paired providers stay fixed. The
probes are built in the same job from checked-in sources. The checker receives
the two provider builds and their compile databases where applicable.

Use the three fixture output directories from the Linux ABI map to repeat the
coverage audit locally.

```sh
python -m tests.sysv_contextual_replay \
  --root "$RUNNER_TEMP/cxx-guard-evidence" \
  --root "$RUNNER_TEMP/elf-evidence" \
  --root "$RUNNER_TEMP/vtt-dispatch" \
  --output "$RUNNER_TEMP/sysv-contextual-controls.json"
```

The Lean job generates obligations from the production rules and the native
control facts. It checks that the breaking and compatible clauses are disjoint
for every complete assignment, that an empty assignment stays unknown, and
that the rules agree with every control. A generic theorem proves that a verdict
survives adding facts when the complete rules agree. The two native controls
establish the limit of what an input restricted to the fixed provider pair can
decide about the actual deployment.

The inventory contains native observations under alternative external
contexts for these exact scenarios. The remaining facts in each row
describe what the provider comparison still needs to distinguish those
contexts. Where one class emits several findings, the row shows the union
of their missing facts.

| Class | Finding evidence | Deployment facts still needed | Checker route for the fixture |
| --- | --- | --- | --- |
| `cxx-local-nested-vtt-routes` | L0 | `observes_affected_dispatch_or_layout`, `route_uses_changed_vtt_entry` | Paired public headers and fresh native caller |
| `template-static-namespace-sharing` | L0 | `lookup_reaches_affected_copy`, `providers_share_namespace` | Paired public headers and fresh native caller |
| `hidden-static-guard-exception-retry` | L4 | `guard_retried`, `initializer_throws` | Static proof with paired public interface |
| `hidden-static-guard-concurrent-publication` | L4 | `caller_observes_early_result`, `guard_calls_overlap` | Paired public headers and fresh native caller |
| `hidden-static-guard-abort-with-waiter` | L4 | `initializer_throws`, `waiter_overlaps_failure` | Paired public headers and fresh native caller |
| `hidden-static-guard-repeated-abort-with-waiters` | L4 | `initializer_fails_repeatedly`, `multiple_waiters`, `retries_observed` | Paired public headers and fresh native caller |
| `hidden-static-guard-cross-slot-reentry` | L4 | `callback_reenters_other_slot`, `common_barrier_active` | Paired public headers and fresh native caller |
| `weak-static-guard-load-scope` | L0 | `guard_binding_selects_different_storage` | Paired public headers and fresh native caller |
| `mixed-static-guard-load-scope` | L0 | `guard_binding_selects_different_storage` | Paired public headers and fresh native caller |
| `static-guard-third-provider-preemption` | L0 | `third_provider_preempts_guard` | Paired public headers and fresh native caller |
| `static-guard-late-third-provider-preemption` | L0 | `third_provider_preempts_guard` | Paired public headers and fresh native caller |
| `static-guard-late-plt-initializer-preemption` | L0 | `competitor_wins_first_lazy_binding`, `initializer_uses_affected_reference` | Paired public headers and fresh native caller |
| `static-guard-versioned-late-plt-preemption` | L0 | `competitor_wins_first_lazy_binding`, `initializer_uses_affected_reference` | Paired public headers and fresh native caller |
| `static-guard-concurrent-versioned-plt-retry` | L0 | `competitor_wins_first_lazy_binding`, `retry_uses_affected_reference`, `waiter_overlaps_failure` | Paired public headers and fresh native caller |
| `static-guard-needed-version-symbol-resolution` | L0 | `affected_reference_resolved`, `eligible_rescue_at_resolution`, `observes_binding`, `rescue_changes_observed_contract` | Paired ELF closure and loader admission |
| `static-guard-unversioned-needed-fallback` | L0 | `loaded_dependent_requires_missing_version` | Paired ELF closure and loader admission |
| `static-guard-transitive-version-needs-only-provider` | L0 | `affected_reference_resolved`, `eligible_rescue_at_resolution`, `observes_binding`, `rescue_changes_observed_contract` | Paired ELF closure and loader admission |
| `static-guard-weak-import-with-version-need` | L0 | `affected_reference_resolved`, `eligible_rescue_at_resolution`, `observes_binding`, `rescue_changes_observed_contract` | Paired public headers and fresh native caller |
| `static-guard-namespace-sharing` | L0 | `lookup_reaches_affected_copy`, `providers_share_namespace` | Paired public headers and fresh native caller |
| `template-static-gnu-unique-lookup-retention` | L0 | `gnu_unique_resolved_before_last_close`, `provider_residency_observed`, `replacement_pinned` | Paired public headers and fresh native caller |
| `hidden-dynamic-cast` | L4 | `requires_cast_to_affected_target` | Static proof with paired public interface |
| `hidden-exception-selection` | L4 | `new_exception_accepted`, `old_exception_accepted` | Static proof with paired public interface |
| `hidden-unwind-cleanup` | L4 | `requires_callback_during_unwind` | Static proof with paired public interface |
| `hidden-exception-retention` | L4 | `observes_exception_destruction`, `uses_affected_selector` | Paired public headers and fresh native caller |
| `hidden-exception-destruction-thread` | L4 | `destruction_thread_changes`, `observes_destruction_thread` | Paired public headers and fresh native caller |
| `hidden-exception-provider-unload` | L4 | `host_pins_provider`, `last_close_during_exception_lifetime` | Paired public headers and fresh native caller |
| `hidden-placement-cleanup` | L4 | `destroys_placement_object`, `observes_cleanup_action` | Paired public headers and fresh native caller |
| `hidden-virtual-deallocation` | L4 | `observes_deallocation_timing`, `virtual_deletion_reaches_deallocator` | Paired public headers and fresh native caller |
| `hidden-tls-thread-exit-callback` | L4 | `nonnull_teardown_callback_registered`, `observes_teardown_callback` | Paired public headers and fresh native caller |
| `tls-initializer-weak-first-access` | L0 | `weak_read_precedes_provider_initialization` | Paired public headers and fresh native caller |
| `elf-tls-weak-version-need-lifecycle` | L4 | `alternate_initializer_already_registered_teardown`, `uses_affected_versioned_initializer` | Paired public headers and fresh native caller |
| `elf-tls-dlopen-scope-and-promotion` | L0 | `competing_tls_visible_at_relocation`, `observes_tls_identity_or_value` | Paired public headers and fresh native caller |
| `elf-tls-dlmopen-namespace-isolation` | L0 | `competing_tls_wins_in_one_build`, `observes_tls_identity_or_value`, `providers_share_namespace` | Paired public headers and fresh native caller |
| `hidden-tls-pending-dlclose` | L4 | `host_pins_provider`, `last_close_before_worker_exit`, `provider_residency_observed` | Paired public headers and fresh native caller |
| `hidden-tls-dlmopen-close-and-reload` | L4 | `host_pins_provider`, `last_close_before_worker_exit`, `provider_loaded_in_new_namespace` | Paired public headers and fresh native caller |
| `hidden-tls-two-worker-close-and-reload` | L4 | `first_worker_exits_first`, `host_pins_provider`, `last_close_before_worker_exit`, `observes_worker_callback`, `provider_residency_observed`, `second_callback_present` | Paired public headers and fresh native caller |
| `hidden-cross-dso-tls-destructor-membership` | L4+L5 | `local_teardown_callback_supplied`, `observes_teardown_callback` | Paired public headers and fresh native caller |
| `hidden-cross-dso-tls-destructor-order` | L4+L5 | `both_registrations_on_same_thread`, `observes_teardown_order`, `provider_tls_preinitialized` | Paired public headers and fresh native caller |
