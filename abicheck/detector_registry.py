# Copyright 2026 Nikolay Petrov
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Self-registering detector registry.

Detectors register themselves via the ``@registry.detector`` decorator,
eliminating the manual detector list in ``compare()``.

Architecture review: Problem B — decouples detector definition from orchestration.

Usage in detector modules::

    from .detector_registry import registry

    @registry.detector("functions")
    def _diff_functions(old, new):
        ...

    @registry.detector("pe", requires_support=lambda o, n: (
        o.pe is not None and n.pe is not None,
        "missing PE metadata",
    ))
    def _diff_pe(old, new):
        ...

Usage in checker::

    from .detector_registry import registry

    def compare(old, new, ...):
        changes, detector_results = registry.run_all(old, new)
        # ... post-processing
"""

from __future__ import annotations

import importlib
import pkgutil
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING

from .compare.abi_equivalent_retype import refine_abi_equivalent_retypes
from .compare.canonical_slot_types import drop_canonical_respellings
from .compare.conflicting_debug_records import (
    further_changes,
    merged_results,
    settle_conflicting_records,
)
from .compare.constant_forms import join_constant_forms
from .compare.covariant_return import (
    refine_covariant_returns,
    refine_same_address_returns,
)
from .compare.declined_comparisons import declined_scope
from .compare.detector_inputs import depth_gap_reason, unavailable_required_facts
from .compare.inaccessible_overload import grade_inaccessible_overloads
from .compare.preserved_signature import record_preserved_calls
from .compare.result_const import grade_result_const
from .compare.retained_names import refine_retained_names
from .compare.retained_versions import grade_retained_versions
from .compare.same_representation_retype import grade_same_representation_retypes
from .compare.same_type_slots import drop_same_type_respellings
from .compare.section_readers import not_comparable_reason, unreadable_sections_read
from .compare.source_only_retarget import grade_source_only_retargets
from .compare.template_pattern_rows import defer_to_pattern_rows
from .compare.variable_removed_export_kept import grade_variable_removed_export_kept
from .detectors import DetectorResult

if TYPE_CHECKING:
    from .model import AbiSnapshot
    from .model.change import Change

    DetectorFn = Callable[[AbiSnapshot, AbiSnapshot], list[Change]]
    SupportFn = Callable[[AbiSnapshot, AbiSnapshot], tuple[bool, str | None]]


#: Detector priority order, by owning module. Detectors run -- and are listed in
#: every report -- module by module in this order, and within a module in the
#: order they are declared. Cross-detector dedup keeps the first of two
#: equivalent findings, so this order is part of the result, not presentation.
#:
#: It used to be *implied* by which module a process imported first
#: (``checker.py``'s import block), so a process that imported, say,
#: ``diff_symbols`` before ``checker`` -- any test file, a script, a library
#: consumer -- ran the detectors in a different order and rendered different
#: reports (bug class ``imports.side_effect_import_reorders_registration``).
#: Stated here instead, it holds whatever the import order.
#: ``tests/test_detector_registration_order.py`` fails when a module hosting a
#: detector is missing from this tuple; a module absent from it would rank
#: after every listed one (by module name), which is never what a new
#: detector's author means.
DETECTOR_MODULE_ORDER: tuple[str, ...] = (
    "abicheck.diff_abi_tags",
    "abicheck.diff_atomic",
    "abicheck.diff_bit_int",
    "abicheck.diff_char8t",
    "abicheck.diff_integer_model",
    "abicheck.diff_elf_layout",
    "abicheck.diff_symbols_renames",
    "abicheck.diff_symbols",
    "abicheck.diff_kabi",
    "abicheck.diff_layout",
    "abicheck.diff_layout_coherence",
    "abicheck.diff_long_double",
    "abicheck.diff_platform_templates",
    "abicheck.diff_platform",
    "abicheck.diff_python",
    "abicheck.diff_python_api",
    "abicheck.diff_stdlib_impl",
    "abicheck.diff_sycl",
    "abicheck.diff_time64",
    "abicheck.diff_types_abicc_parity",
    "abicheck.diff_types_field_facts",
    "abicheck.diff_types",
    "abicheck.diff_unnamed_types",
    "abicheck.diff_vtable_layout",
    "abicheck.checker",
    "abicheck.compare.undeclared_exports",
    "abicheck.compare.overload_ambiguity",
    "abicheck.compare.target_isa",
    "abicheck.compare.glibcxx_dual_abi",
    "abicheck.compare.function_presence",
    "abicheck.compare.array_cookie",
    "abicheck.compare.castxml_source_contracts",
    "abicheck.compare.header_files",
    "abicheck.compare.public_macro_constants",
    "abicheck.compare.concept_constraints",
    "abicheck.compare.type_identity_changes",
    "abicheck.compare.result_const_changes",
    "abicheck.compare.value_passing",
    "abicheck.compare.deduction_guides",
    "abicheck.compare.linkage_names",
    "abicheck.compare.source_names",
    "abicheck.compare.source_scopes",
    "abicheck.compare.module_reexports",
    "abicheck.compare.virtual_slot_removal",
    "abicheck.compare.type_visibility",
    "abicheck.compare.runtime_requirements",
    "abicheck.compare.function_final",
    "abicheck.compare.replaced_declaration",
    "abicheck.compare.vtt_entries",
    "abicheck.compare.layout_build_config",
    "abicheck.compare.fortran_module",
    "abicheck.compare.llvm_bitcode",
    "abicheck.compare.debug_declarations",
)

_MODULE_RANK = {name: rank for rank, name in enumerate(DETECTOR_MODULE_ORDER)}


class _DetectorEntry:
    """Internal representation of a registered detector."""

    __slots__ = (
        "name",
        "fn",
        "support_fn",
        "support_is_trigger",
        "order",
        "one_sided",
        "priority",
    )

    def __init__(
        self,
        name: str,
        fn: DetectorFn,
        support_fn: SupportFn | None,
        order: int,
        support_is_trigger: bool = False,
        one_sided: bool = False,
    ) -> None:
        self.name = name
        self.fn = fn
        self.support_fn = support_fn
        #: ADR-067 D3: what a ``False`` from ``support_fn`` *means*.
        #:
        #: The default is an **evidence gate** -- "the input this detector
        #: needs is absent" (no PE metadata, no SYCL section, no DWARF on the
        #: old side), which is a genuine coverage limitation and is recorded
        #: ``not_evaluated``.
        #:
        #: A **trigger** predicate is the opposite: the evidence is present
        #: and conclusive, and it says there is nothing here to report. The
        #: layout-coherence detector's "neither snapshot records a
        #: DWARF-vs-header mismatch" is one -- both snapshots state their
        #: coherence, and *matched* is an answer, not a gap. Recording that as
        #: ``not_evaluated`` claims a coverage limitation for a detector that
        #: effectively ran and correctly found zero, which is exactly the
        #: distinction `not_evaluated` exists to make (Codex review).
        #:
        #: Declared at registration rather than inferred, because the boolean
        #: is identical either way -- only the predicate's *meaning* differs,
        #: and only its author knows it.
        self.support_is_trigger = support_is_trigger
        #: The detector audits a single snapshot -- the one passed as its
        #: first (``old``) argument -- and never reads its second (``new``).
        #: Such a check is candidate-side hygiene, not an OLD->NEW
        #: comparison, so :meth:`DetectorRegistry.run_one_sided` also runs it
        #: when there is no baseline (``compare --no-baseline``), against the
        #: candidate, marking every finding ``candidate_side_enrichment``.
        #: On an ordinary two-sided run nothing changes: the detector runs in
        #: :meth:`DetectorRegistry.run_all` exactly as before and its
        #: findings stay unmarked. ``tests/test_one_sided_detector_gate.py``
        #: fails when a detector that ignores ``new`` is not declared so.
        self.one_sided = one_sided
        self.order = order
        #: Sort key: the owning module's place in :data:`DETECTOR_MODULE_ORDER`
        #: (unlisted modules after every listed one, by name), then declaration
        #: order. Never the bare registration counter, which reflects import
        #: order across modules.
        module = getattr(fn, "__module__", "") or ""
        rank = _MODULE_RANK.get(module, len(DETECTOR_MODULE_ORDER))
        self.priority = (rank, "" if module in _MODULE_RANK else module, order)


class DetectorRegistry:
    """Registry for self-registering ABI change detectors.

    Detectors execute sequentially in :data:`DETECTOR_MODULE_ORDER` priority
    (see :attr:`_DetectorEntry.priority`), independent of import order.
    """

    def __init__(self) -> None:
        self._detectors: list[_DetectorEntry] = []
        self._names: set[str] = set()
        self._counter: int = 0
        self._discovered: bool = False
        self._discovery_lock = threading.Lock()

    # Modules that host detectors but are NOT named ``diff_*`` and so are not
    # found by prefix discovery. ``checker`` registers ``_diff_advanced_dwarf``
    # locally (kept there so tests can monkeypatch ``checker.diff_advanced_dwarf``)
    # — importing it standalone yields one fewer detector than a real
    # ``compare()`` run. Keep this list in sync with any such out-of-band
    # registration.
    _EXTRA_DETECTOR_MODULES = (
        "abicheck.checker",
        # Discovery globs `abicheck.diff_*` at the top level only, and ADR-061
        # freezes that root family -- so a detector whose owner is a
        # responsibility package names itself here instead. Omitting it does
        # not fail anything loudly: the module simply never imports, the
        # decorator never runs, and the detector silently stops producing
        # findings (`tests/test_undeclared_export_additions.py` asserts
        # registration through the real registry for exactly that reason).
        "abicheck.compare.undeclared_exports",
        "abicheck.compare.overload_ambiguity",
        "abicheck.compare.function_presence",
        "abicheck.compare.target_isa",
        "abicheck.compare.glibcxx_dual_abi",
        "abicheck.compare.array_cookie",
        "abicheck.compare.castxml_source_contracts",
        "abicheck.compare.header_files",
        "abicheck.compare.public_macro_constants",
        "abicheck.compare.type_identity_changes",
        "abicheck.compare.result_const_changes",
        "abicheck.compare.value_passing",
        "abicheck.compare.concept_constraints",
        "abicheck.compare.deduction_guides",
        "abicheck.compare.linkage_names",
        "abicheck.compare.source_names",
        "abicheck.compare.source_scopes",
        "abicheck.compare.debug_declarations",
        "abicheck.compare.module_reexports",
        "abicheck.compare.virtual_slot_removal",
        "abicheck.compare.type_visibility",
        "abicheck.compare.runtime_requirements",
        "abicheck.compare.function_final",
        "abicheck.compare.replaced_declaration",
        "abicheck.compare.vtt_entries",
        "abicheck.compare.layout_build_config",
    )

    def ensure_loaded(self) -> None:
        """Import every detector-hosting module so its detectors register.

        Safety net against the historical footgun where a new ``diff_*`` module
        had to be added by hand to ``checker``'s side-effect import block — a
        module that was forgotten contributed zero detectors with no error.

        Covers both the ``abicheck.diff_*`` modules (by prefix discovery) and the
        out-of-band detector hosts in :data:`_EXTRA_DETECTOR_MODULES` (currently
        ``checker``, which registers a monkeypatch-pinned detector locally). This
        guarantees ``registry.ensure_loaded(); registry.run_all(...)`` registers
        the *same* set as a real ``compare()`` run, even in a fresh process that
        never imported ``checker`` first.

        When called from inside ``compare()`` the modules are already in
        ``sys.modules``, so it is a no-op there; re-import does not
        re-register. Execution order never depends on import order (see
        :data:`DETECTOR_MODULE_ORDER`); a *new* ``diff_*`` module is discovered
        automatically and, until it is listed there, ranks after every listed
        module in deterministic (sorted-by-name) order. Idempotent and cheap after the
        first call.

        Thread-safe: concurrent callers (e.g. the MCP server handling parallel
        compare requests) take a lock so discovery runs exactly once. The fast
        path (already discovered) is lock-free.
        """
        if self._discovered:
            return
        with self._discovery_lock:
            # Re-check under the lock: another thread may have finished while we
            # were blocked.
            if self._discovered:
                return
            import abicheck

            module_names = sorted(
                f"abicheck.{info.name}"
                for info in pkgutil.iter_modules(abicheck.__path__)
                if info.name.startswith("diff_")
            )
            module_names.extend(self._EXTRA_DETECTOR_MODULES)
            for name in module_names:
                importlib.import_module(name)
            # Set only after a full successful pass, so a mid-loop import error
            # does not leave discovery permanently half-done on a retry.
            self._discovered = True

    def detector(
        self,
        name: str,
        *,
        requires_support: SupportFn | None = None,
        support_is_trigger: bool = False,
        one_sided: bool = False,
    ) -> Callable[[DetectorFn], DetectorFn]:
        """Decorator to register a detector function.

        Args:
            name: Unique detector name (used in DetectorResult and reporting).
            requires_support: Optional callable ``(old, new) -> (bool, reason)``
                that gates whether this detector runs.
            support_is_trigger: What a ``False`` from *requires_support*
                means. ``False`` (the default) -- the evidence this detector
                needs is absent, a real coverage gap, recorded
                ``not_evaluated``. ``True`` -- the evidence is present and
                conclusively says there is nothing to report, so the detector
                is recorded as an ordinary evaluated zero. See
                :attr:`_DetectorEntry.support_is_trigger`.
            one_sided: The detector inspects only its first snapshot argument
                and ignores the second -- candidate-side hygiene that a
                no-baseline audit must also run. See
                :attr:`_DetectorEntry.one_sided`.

        Returns:
            The original function, unmodified.
        """

        def decorator(fn: DetectorFn) -> DetectorFn:
            if name in self._names:
                raise ValueError(f"Duplicate detector name: {name!r}")
            self._names.add(name)
            entry = _DetectorEntry(
                name,
                fn,
                requires_support,
                self._counter,
                support_is_trigger=support_is_trigger,
                one_sided=one_sided,
            )
            self._counter += 1
            self._detectors.append(entry)
            return fn

        return decorator

    def run_all(
        self,
        old: AbiSnapshot,
        new: AbiSnapshot,
    ) -> tuple[list[Change], list[DetectorResult]]:
        """Execute all registered detectors in registration order.

        Returns:
            (changes, detector_results) — aggregated changes and per-detector metadata.
        """
        from .compare.demangle_warm import comparison_demangle_scope
        from .compare.detection_memo import detection_memo_scope

        (old, new), *further = settle_conflicting_records(old, new)
        with comparison_demangle_scope(old, new), detection_memo_scope():
            changes, results = self._run_all(old, new)
        raw = list(changes) if further else []
        changes = self._refined(changes, old, new)
        # Many detectors read a record, so a further round runs them all. Its
        # findings are refined against its own definitions, not the first ones.
        for sides in further:
            with comparison_demangle_scope(*sides), detection_memo_scope():
                found, answers = self._run_all(*sides)
            results = merged_results(results, answers, raw, found)
            raw += further_changes(raw, found)
            changes += further_changes(changes, self._refined(found, *sides))
        return changes, results

    @staticmethod
    def _refined(
        changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
    ) -> list[Change]:
        """*changes* restated from what both sides of their own round declare."""
        # Schema v69: a retype between ABI-identical fundamental types is re-kinded
        # from the slot facts both sides carry, once every detector has emitted
        # (compare/abi_equivalent_retype.py). It reads both declarations, so it
        # runs here, after the detectors, and never inside one.
        changes = drop_same_type_respellings(changes, old, new)
        # Template arguments, bases and constructor sets have canonical rows only.
        changes = drop_canonical_respellings(changes, old, new)
        changes = refine_abi_equivalent_retypes(changes, old, new)
        # What is left may still keep every bit of the value and the call.
        changes = grade_same_representation_retypes(changes, old, new)
        changes = grade_variable_removed_export_kept(changes, old, new)
        changes = defer_to_pattern_rows(changes, old, new)
        changes = join_constant_forms(changes, old, new)
        # An offset-0 covariant return narrowing keeps the returned address
        # (compare/covariant_return.py); it too reads both sides after detection.
        changes = refine_covariant_returns(changes, old, new)
        # A header-only removal whose old name still reaches the same entity.
        changes = refine_retained_names(changes, old, new)
        changes = grade_retained_versions(changes, old, new)
        # A retype no call and no stored value can notice is a source break
        # (compare/source_only_retarget.py).
        changes = grade_source_only_retargets(changes, old, new)
        changes = grade_result_const(changes, old, new)
        changes = grade_inaccessible_overloads(changes, old, new)
        refine_same_address_returns(changes, old, new)
        record_preserved_calls(changes, old, new)
        return changes

    def run_one_sided(
        self,
        subject: AbiSnapshot,
    ) -> tuple[list[Change], list[DetectorResult]]:
        """Run only the ``one_sided`` detectors, auditing *subject* alone.

        The no-baseline counterpart of :meth:`run_all`: with no baseline no
        OLD->NEW detector has anything to read, but a single-snapshot
        hygiene check does -- skipping it silently dropped its findings
        from ``compare --no-baseline`` (known-gaps: "``compare
        --no-baseline`` silently drops one-sided detectors' findings").
        *subject* is passed as both arguments (the detector reads only the
        first). Every finding is marked ``candidate_side_enrichment`` so
        ``policy.no_baseline_findings`` reports it as candidate-side
        evidence rather than an impossible comparison finding.
        """
        from .compare.demangle_warm import comparison_demangle_scope
        from .compare.detection_memo import detection_memo_scope

        with comparison_demangle_scope(subject), detection_memo_scope():
            changes, results = self._run_all(
                subject, subject, only=lambda e: e.one_sided
            )
        for change in changes:
            change.candidate_side_enrichment = True
        return changes, results

    def _run_all(
        self,
        old: AbiSnapshot,
        new: AbiSnapshot,
        *,
        only: Callable[[_DetectorEntry], bool] | None = None,
    ) -> tuple[list[Change], list[DetectorResult]]:
        changes: list[Change] = []
        detector_results: list[DetectorResult] = []

        for entry in sorted(self._detectors, key=lambda e: e.priority):
            if only is not None and not only(entry):
                continue
            # A depth projection emptied an input this detector requires
            # (`compare/detector_inputs.py`): not evaluated, never run on the
            # emptied input (bug class depth_projection_drops_lower_layer_
            # detector_input).
            # ADR-062 D14/D15: a stored section this detector reads could not
            # be used (unknown must-understand extension, newer section
            # version, failed extraction) -- not comparable, never run on the
            # defaults standing in for it.
            blocked = unreadable_sections_read(entry.name, old, new)
            if blocked:
                detector_results.append(
                    DetectorResult(
                        name=entry.name,
                        changes_count=0,
                        enabled=False,
                        coverage_gap=not_comparable_reason(blocked),
                        not_evaluated=True,
                    )
                )
                continue
            depth_gap = unavailable_required_facts(entry.name, old, new)
            if depth_gap is not None:
                detector_results.append(
                    DetectorResult(
                        name=entry.name,
                        changes_count=0,
                        enabled=False,
                        coverage_gap=depth_gap_reason(*depth_gap),
                        not_evaluated=True,
                        excluded_by_depth=depth_gap[0],
                    )
                )
                continue
            # Check support gate
            if entry.support_fn is not None:
                enabled, reason = entry.support_fn(old, new)
                if not enabled and entry.support_is_trigger:
                    # A conclusive trigger, not an evidence gate: the detector
                    # effectively ran and the answer is zero. Recorded as an
                    # ordinary evaluated zero, with no coverage gap -- and
                    # deliberately `enabled=True`, since `confidence.py` reads
                    # that flag and a "nothing to report" answer is not a
                    # reason to lower a run's analysis confidence.
                    detector_results.append(
                        DetectorResult(
                            name=entry.name,
                            changes_count=0,
                            enabled=True,
                        )
                    )
                    continue
                if not enabled:
                    detector_results.append(
                        DetectorResult(
                            name=entry.name,
                            changes_count=0,
                            enabled=False,
                            coverage_gap=reason,
                            # ADR-067 D3: the support gate refused this
                            # detector, so it produced no evidence at all --
                            # recorded as "not evaluated", never as a real
                            # zero. `reason` is *why*; this is the state.
                            not_evaluated=True,
                        )
                    )
                    continue

            # Run detector, collecting any per-entity declines it records
            # (ADR-063 T9) so "judged nothing here" is not lost in the list.
            with declined_scope() as declined:
                detected = entry.fn(old, new)
            changes.extend(detected)
            detector_results.append(
                DetectorResult(
                    name=entry.name,
                    changes_count=len(detected),
                    enabled=True,
                    declined=tuple((d.entity, d.reason) for d in declined),
                    declined_categories=frozenset(
                        d.category for d in declined if d.category is not None
                    ),
                )
            )

        return changes, detector_results

    @property
    def detector_names(self) -> list[str]:
        """Registered detector names in priority (execution) order."""
        return [e.name for e in sorted(self._detectors, key=lambda e: e.priority)]

    def __len__(self) -> int:
        return len(self._detectors)


# Module-level singleton — all detector modules import and register on this.
registry = DetectorRegistry()
