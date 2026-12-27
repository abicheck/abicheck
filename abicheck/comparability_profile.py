# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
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

"""``check_contracts_comparable``'s profile-fingerprint axis -- split out of
``comparability.py`` (over the file-size soft limit) as its own module.

Checks whether a genuine platform/toolchain-identity difference (word size,
endianness, target triple, ...) corroborates a ``profile_fingerprint``
mismatch between two snapshots, mirroring the same file's
dependency-scope and scope-fingerprint checks for the third of
``check_contracts_comparable``'s three comparability axes. Not a documented
public Python API path, so ``comparability.py`` reaches
:func:`_check_profile_fingerprint_comparable` via a dynamic
``importlib.import_module`` call rather than a static import: this module
needs :class:`~abicheck.comparability.ComparabilityMismatch` and several
private fingerprint-diagnostic helpers back from ``comparability.py``, and a
static two-way import would be the exact
``comparability <-> comparability_profile`` cycle
``scripts/check_ai_readiness.py``'s ``import-cycle-growth`` check rejects --
the same shape ``type_reachability.py``'s own
``type_reachability_stdlib_spellings.py`` split resolved identically.
"""

from __future__ import annotations

import json
from collections.abc import Mapping

from .comparability import (
    _ALL_PROFILE_DIMENSIONS,
    _BUILD_CONTEXT_FIELDS,
    _FRONTEND_CONTEXT_PROFILE_FIELD_KEYS,
    _PLATFORM_IDENTITY_FIELDS,
    _PROFILE_FIELD_DIMENSIONS,
    _PROFILE_FINGERPRINT_KEY_SETS,
    ComparabilityMismatch,
    _binary_platform_components,
    _build_context_corroborated,
    _contract_scope_headers,
    _differing_keys,
    _dimensions_for_fields,
    _fingerprint_is_authentic,
    _scope_evolution_delta,
    _unknown_differing_keys,
)
from .comparability_language_mode import (
    language_standard_content_divergence_corroborated,
    language_standard_probe_upgrade_corroborated,
)
from .comparability_sequences import (
    _HEADER_SEQUENCE_FIELDS,
    _INCLUDE_SEQUENCE_FIELDS,
    HeaderSetDelta,
    header_sequence_is_scope_confirmed_evolution,
    include_sequence_is_scope_confirmed_evolution,
)
from .compare.auto_derived_standard import auto_derived_standard_reason
from .model import AbiSnapshot, ExtractionContract, FactStatus
from .model.glibcxx_dual_abi import (
    RUNTIME_ABI_MACROS,
    macro_ops_differ_only_in_runtime_abi,
    parse_macro_ops,
)

_CONTEXT_KIND = "frontend_context_kind"
_HOST_KINDS = frozenset({None, "", "host"})


def _toolchain_identity_status(
    contract: ExtractionContract | None,
) -> FactStatus | None:
    """The typed :class:`FactStatus` behind *contract*'s own
    ``compiler_identity_status`` string (E-S1), or ``None`` when there is no
    contract, no recorded status, or an unrecognized/corrupt value -- the
    same fail-safe-to-"no assertion" degradation
    :func:`extraction_contract_from_dict` already applies on load.
    """
    if contract is None or contract.compiler_identity_status is None:
        return None
    try:
        return FactStatus(contract.compiler_identity_status)
    except ValueError:
        return None


def _platform_identity_confirmed(
    old: AbiSnapshot, new: AbiSnapshot, platform_candidate: set[str]
) -> bool:
    """Whether the binaries themselves confirm every candidate platform-identity
    field as a genuine cross-architecture difference.

    Every candidate field must itself map to a binary-derived component present
    on BOTH sides AND genuinely differing on that same field (Codex review, PR
    #624) -- not just "some" component of the platform identity differs
    somewhere. A field with no corresponding binary component on one side (e.g.
    pointer_width/endianness for a PE/Mach-O snapshot, which has no distinct
    word-size/endianness field) can never be confirmed this way, so the
    carve-out correctly declines to waive it.

    ``target_triple`` is the one exception, verified against the FULL axis
    rather than its own single "machine" component (Codex review, PR #624):
    some ELF families share ``e_machine`` across word sizes (e.g. EM_RISCV for
    both RV32 and RV64), so a target_triple change that's really just an
    expression of a genuine word-size change (riscv32-... vs. riscv64-...)
    would otherwise fail verification on its own narrow "machine" component
    even though ``elf_class`` already confirms the architecture genuinely
    differs. target_triple is a coarse, composite descriptor -- unlike
    pointer_width/endianness, which map to one specific, independently-
    meaningful field, it can be corroborated by any genuine difference on this
    axis.
    """
    old_components = _binary_platform_components(old)
    new_components = _binary_platform_components(new)
    if old_components is None or new_components is None:
        return False

    common_keys = old_components.keys() & new_components.keys()
    any_component_differs = any(
        old_components[k] != new_components[k] for k in common_keys
    )

    def _field_verified(field: str) -> bool:
        if field not in old_components or field not in new_components:
            return False
        if field == "target_triple":
            return any_component_differs
        return old_components[field] != new_components[field]

    return all(_field_verified(field) for field in platform_candidate)


def _canonical_orders_proven_equal(
    old_contract: ExtractionContract, new_contract: ExtractionContract
) -> bool:
    """Whether both sides carry a dump-time proof of the same canonical order.

    ``header_canonical`` is None unless the dump's witness proved it (ADR-082),
    so an unproven side -- including every pre-v59 snapshot -- never matches.
    """
    old_canonical = old_contract.header_canonical
    new_canonical = new_contract.header_canonical
    return (
        old_canonical is not None
        and new_canonical is not None
        and old_canonical == new_canonical
    )


def _same_sycl_device_platform_after_probe_upgrade(
    old: AbiSnapshot, new: AbiSnapshot
) -> bool:
    """Recognize a legacy host-platform record on a matched device replay."""
    if old.frontend_context_kind != "device" or new.frontend_context_kind != "device":
        return False
    if not old.ast_compile_args or old.ast_compile_args != new.ast_compile_args:
        return False
    first, second = (old.ast_toolchain or {}), (new.ast_toolchain or {})
    compiler = first.get("compiler_sha256")
    return (
        bool(compiler)
        and compiler == second.get("compiler_sha256")
        and (first.get("target_frontend_context") == "device")
        != (second.get("target_frontend_context") == "device")
    )


def _clang_version_without_install_dir(value: object) -> tuple[str, str] | None:
    """Read the two version banners from a recorded clang compiler identity."""
    if not isinstance(value, str):
        return None
    try:
        parts = json.loads(value)
    except ValueError:
        return None
    if not isinstance(parts, list) or len(parts) != 3 or parts[0] != "clang":
        return None
    banners = []
    for banner in parts[1:]:
        if not isinstance(banner, str):
            return None
        normalized = _banner_without_install_dir(banner)
        if normalized is None:
            return None
        banners.append(normalized)
    return banners[0], banners[1]


_CONFIG_FILE_PREFIX = "Configuration file: "


def _banner_without_install_dir(banner: str) -> str | None:
    """Drop the install-location lines from one ``--version`` banner.

    ``InstalledDir: <abs>`` must be present once. Lines after it may only
    be ``Configuration file: <InstalledDir>/<rel>`` (icpx prints
    ``.../bin/compiler/../icpx.cfg``); those keep their install-relative
    tail, so a config file outside the moved tree still differs.
    """
    version, sep, rest = banner.partition("\nInstalledDir: ")
    if not sep or not version or "\nInstalledDir: " in rest:
        return None
    path, *trailing = rest.split("\n")
    if not path.startswith("/"):
        return None
    root = path.rstrip("/")
    kept = [version]
    for line in trailing:
        config = line.removeprefix(_CONFIG_FILE_PREFIX)
        if config == line or not config.startswith(root + "/"):
            return None
        tail = config[len(root) :]
        if not _within_install_tree(tail):
            return None
        kept.append(_CONFIG_FILE_PREFIX + "<InstalledDir>" + tail)
    return "\n".join(kept)


def _within_install_tree(tail: str) -> bool:
    """Whether ``<InstalledDir><tail>`` stays inside the install tree, taken
    as ``InstalledDir``'s parent (icpx's ``bin/compiler/../icpx.cfg`` is in
    ``bin``). A path that climbs further resolves outside both moved trees,
    so the same spelling on both sides names unrelated files."""
    import posixpath

    # Relative to InstalledDir, normpath moves every ".." to the front, so
    # the path stays inside InstalledDir's parent iff it climbs at most once.
    parts = posixpath.normpath(tail.lstrip("/")).split("/")
    return parts[:2] != ["..", ".."] and parts != [".."]


def _unexplained_profile_fields(
    old: AbiSnapshot,
    new: AbiSnapshot,
    old_contract: ExtractionContract,
    new_contract: ExtractionContract,
    differing: set[str],
) -> set[str]:
    """Narrow ``differing`` down to the fields no carve-out can account for.

    Each carve-out claims and verifies only the subset of ``differing`` it
    actually understands, removing exactly those fields -- carve-outs COMPOSE
    (Codex review, PR #641 follow-up, fourth round): a release combining two
    independently-sanctioned deltas (e.g. a header addition AND a corroborated
    C++-standard raise) must not raise just because neither carve-out's static
    field-set covers ``differing`` in full on its own. Four of the six
    carve-outs' field-sets (:data:`_PLATFORM_IDENTITY_FIELDS`/
    :data:`_BUILD_CONTEXT_FIELDS`/:data:`_HEADER_SEQUENCE_FIELDS`/
    :data:`_INCLUDE_SEQUENCE_FIELDS`) are mutually disjoint, so their relative
    order never matters -- each only ever narrows the working set, never
    re-adds to it. The remaining two,
    :func:`language_standard_probe_upgrade_corroborated` and
    :func:`language_standard_content_divergence_corroborated`, are narrower,
    single-field carve-outs over ``language_standard`` -- a field the
    build-context carve-out's own set already covers -- so both are checked
    *after* the build-context one specifically (its broader waiver, when it
    applies, already subsumes either; when it doesn't, each still gets its
    own independent chance, checked in that order since the upgrade carve-out
    is the more specific of the two).
    """
    old_fields = old_contract.profile_fields
    new_fields = new_contract.profile_fields
    unexplained = set(differing)

    # Clang prints its installation directory in --version. Moving the same
    # executable preserves its identity. Keep every other profile dimension.
    if "compiler_version" in unexplained:
        digest = (old.ast_toolchain or {}).get("compiler_sha256")
        if digest and digest == (new.ast_toolchain or {}).get("compiler_sha256"):
            banner = _clang_version_without_install_dir(
                old_fields.get("compiler_version")
            )
            if banner and banner == _clang_version_without_install_dir(
                new_fields.get("compiler_version")
            ):
                unexplained.discard("compiler_version")
                new_fields = {
                    **new_fields,
                    "compiler_version": old_fields["compiler_version"],
                }

    # Legacy-unrecorded carve-out: a platform field one side never recorded
    # (every pre-recording baseline stores "") is unknown, never a mismatch
    # -- the language_standard treatment. Only two recorded values can
    # disagree; that case still needs the binary-confirmed carve-out below.
    unexplained -= {
        f
        for f in unexplained & _PLATFORM_IDENTITY_FIELDS
        if not old_fields.get(f) or not new_fields.get(f)
    }
    platform_candidate = unexplained & _PLATFORM_IDENTITY_FIELDS
    if platform_candidate and (
        _platform_identity_confirmed(old, new, platform_candidate)
        or _same_sycl_device_platform_after_probe_upgrade(old, new)
    ):
        unexplained -= platform_candidate

    build_candidate = unexplained & _BUILD_CONTEXT_FIELDS
    if build_candidate and _build_context_corroborated(old, new):
        # Build-context carve-out (Codex review, PR #624 follow-up --
        # examples/case98_cxx_standard_floor_raised's real CI failure):
        # a raised C++-standard floor or a build-derived macro delta
        # between two snapshots BOTH actually reconciled against real
        # build-system evidence is exactly the fact
        # CXX_STANDARD_FLOOR_RAISED/ABI_RELEVANT_BUILD_FLAG_CHANGED
        # (diff_build_config.py) exist to surface as a RISK finding --
        # gating it into a generic not_comparable first would only
        # discard that finding instead of letting the more specific
        # detector classify it correctly.
        unexplained -= build_candidate

    # ADR-050 amendment (2026-11-09): a header parse that differs only in a
    # runtime-ABI selector (`-D_GLIBCXX_USE_CXX11_ABI=0` on one side) parsed
    # the same declarations under the other libstdc++ ABI. That is the
    # library's own ABI change, reported as `glibcxx_dual_abi_changed`
    # (compare/glibcxx_dual_abi.py), not an incomparable profile. The same
    # holds for glibc's selectors (`-D_TIME_BITS=64 -D_FILE_OFFSET_BITS=64`),
    # reported as `time64_abi_changed` (2026-11-14).
    if "macro_ops" in unexplained and macro_ops_differ_only_in_runtime_abi(
        old_fields.get("macro_ops"), new_fields.get("macro_ops")
    ):
        unexplained.discard("macro_ops")

    # abicheck-internal-bugs finding 2 follow-up (Codex review): waive a
    # language_standard-only mismatch that is fully explained by this PR's
    # own probe having been added by an upgrade -- see
    # language_standard_probe_upgrade_corroborated's own docstring. Checked
    # after the build-context carve-out (whose broader waiver already
    # subsumes this one when both sides carry real build evidence) and
    # narrowly scoped to this single field so it can never mask a genuine
    # compiler_family/compiler_version difference riding alongside it.
    if (
        "language_standard" in unexplained
        and language_standard_probe_upgrade_corroborated(
            old, new, old_fields, new_fields
        )
    ):
        unexplained.discard("language_standard")

    # Real CI failure (Codex review, fresh evidence:
    # examples/case66_language_linkage_changed,
    # examples/case69_trivial_to_nontrivial): a purely content-driven
    # language_standard divergence under an identical, corroborated
    # toolchain -- see language_standard_content_divergence_corroborated's
    # own docstring for why this must never be treated as a blocking
    # extraction-environment mismatch, unlike the narrower upgrade-only
    # carve-out just above. Also discards "compiler_version" when present
    # (real CI failure, second round): under castxml specifically, the
    # mode switch this carve-out corroborates changes which host-compiler
    # binary gets resolved ("gcc" vs "g++"), which by itself makes the
    # *raw* compiler_version profile field differ even though
    # language_standard_content_divergence_corroborated's own,
    # driver-name-normalized comparison already confirmed it's the
    # identical toolchain -- so once that corroboration succeeds,
    # compiler_version's raw-field divergence is explained by the exact
    # same fact language_standard's was, not a second, independent one.
    if (
        "language_standard" in unexplained
        and language_standard_content_divergence_corroborated(
            old, new, old_fields, new_fields
        )
    ):
        unexplained.discard("language_standard")
        unexplained.discard("compiler_version")

    # Both sequence carve-outs below require the declared scope to corroborate
    # the specific headers whose parsing/ownership changed (Codex review, PR
    # #641 follow-up, P1/eighth/ninth P1): a header declared identically on
    # both sides but fed to the L2 frontend on only one changes the sequence
    # without changing the scope, and the side that never parsed it would hide
    # a removal inside it. _scope_evolution_delta returns the scope-confirmed
    # added AND removed identities (a release may delete public headers --
    # oneDAL 2026.0 removed 122 -- which is API evolution, not drift).
    delta = _scope_evolution_delta(old_contract, new_contract)

    header_seq_candidate = unexplained & _HEADER_SEQUENCE_FIELDS
    if header_seq_candidate and header_sequence_change_is_scope_confirmed(
        old_contract, new_contract, delta
    ):
        # Header-sequence-evolution carve-out -- see check_contracts_comparable's
        # own docstring: waived wherever an added header sorts and whichever
        # declared headers were removed, never for a reordered survivor.
        unexplained -= header_seq_candidate

    # ADR-082 reorder carve-out: a header set declared in a different order is
    # comparable when both dumps proved their declarations equal the canonical
    # (sorted) order's. Equal proven canonical sequences mean both sides are the
    # canonical extraction of the same header set, so the only difference is the
    # order the user declared. Unproven on either side keeps the refusal.
    if unexplained & _HEADER_SEQUENCE_FIELDS and _canonical_orders_proven_equal(
        old_contract, new_contract
    ):
        unexplained -= _HEADER_SEQUENCE_FIELDS

    include_seq_candidate = unexplained & _INCLUDE_SEQUENCE_FIELDS
    if include_seq_candidate and include_sequence_is_scope_confirmed_evolution(
        old_fields.get("include_sequence"),
        new_fields.get("include_sequence"),
        delta,
    ):
        # Include-sequence-owned-evolution carve-out -- see
        # check_contracts_comparable's own docstring.
        unexplained -= include_seq_candidate

    return unexplained


def header_sequence_change_is_scope_confirmed(
    old_contract: ExtractionContract,
    new_contract: ExtractionContract,
    delta: HeaderSetDelta | None = None,
) -> bool:
    """Whether the header-sequence-evolution carve-out waives the two
    contracts' ``header_sequence`` difference (added/removed headers the scope
    confirms, survivors in order).

    The comparability gate and the live compare's order-witness retry
    (``workflows.compare.order_proof``) both ask this one question, so a waived
    difference never costs a witnessed re-resolution the gate would not read.
    """
    if delta is None:
        delta = _scope_evolution_delta(old_contract, new_contract)
    return header_sequence_is_scope_confirmed_evolution(
        old_contract.profile_fields.get("header_sequence"),
        new_contract.profile_fields.get("header_sequence"),
        delta,
        old_scope=_contract_scope_headers(old_contract),
        new_scope=_contract_scope_headers(new_contract),
    )


def _macro_ops(fields: Mapping[str, object]) -> list[str]:
    """``profile_fields["macro_ops"]`` as ``-DNAME=VALUE``/``-UNAME`` spellings."""
    return [f"-{op}{arg}" for op, arg in parse_macro_ops(fields.get("macro_ops"))]


def macro_ops_detail(
    old_fields: Mapping[str, object], new_fields: Mapping[str, object]
) -> str:
    """The macro operations only one side's header parse ran, for a
    ``macro_ops`` mismatch reason (``""`` when neither side's are readable).

    When a runtime-ABI selector (:data:`RUNTIME_ABI_MACROS`) is among them,
    says that it alone would not refuse: the other operations are what keep
    the refusal, and without them the flip is reported as a finding."""
    old_ops, new_ops = _macro_ops(old_fields), _macro_ops(new_fields)
    only_old = [o for o in old_ops if o not in new_ops]
    only_new = [o for o in new_ops if o not in old_ops]
    if not (only_old or only_new):
        return ""
    detail = (
        f" Macro operations only in old: {', '.join(only_old) or '(none)'}; "
        f"only in new: {', '.join(only_new) or '(none)'}."
    )
    abi = sorted(
        m for m in RUNTIME_ABI_MACROS if any(m in op for op in only_old + only_new)
    )
    if abi:
        detail += (
            f" {', '.join(abi)} selects the C++ runtime's ABI; a difference in "
            "it alone is compared and reported as glibcxx_dual_abi_changed. "
            "The other macro operations are what make the header parses "
            "incomparable: run both dumps with the same ones."
        )
    return detail


def _profile_mismatch_reason(
    unknown_differing: set[str], differing: set[str], unexplained: set[str]
) -> str | None:
    """Why an authenticated ``profile_fingerprint`` mismatch is not comparable,
    or ``None`` when every differing field was explained by a carve-out."""
    if unknown_differing:
        return (
            "old and new snapshots were extracted under different "
            "compile contexts (profile_fingerprint mismatch), and "
            f"differ on field(s) this version does not recognize: "
            f"{', '.join(sorted(unknown_differing))} — the comparison "
            "cannot be verified safe."
        )
    if not differing:
        # Codex review, PR #641 follow-up (P1): profile_fingerprint
        # differs but NONE of the known PROFILE_FIELD_KEYS explain it --
        # profile_fields was entirely absent/malformed on
        # deserialization (_extraction_contract_from_dict substitutes
        # {}, so every old_fields.get(k, "")/new_fields.get(k, "")
        # compares "" == "" for every k). An empty `differing` must NOT
        # be treated as "nothing to explain, therefore comparable" --
        # that would silently bypass this fail-closed gate exactly when
        # the granular field data needed to verify safety is missing or
        # incomplete, which is the opposite of the gate's purpose.
        return (
            "old and new snapshots were extracted under different "
            "compile contexts (profile_fingerprint mismatch), but no "
            "recognized profile field explains the difference — "
            "profile_fields may be absent/incomplete — so the "
            "comparison cannot be verified safe."
        )
    if unexplained:
        return (
            "old and new snapshots were extracted under different compile "
            f"contexts (profile_fingerprint mismatch; differing fields: "
            f"{', '.join(sorted(unexplained))}) — the comparison "
            "is not comparable."
        )
    return None


def _check_profile_fingerprint_comparable(
    old: AbiSnapshot, new: AbiSnapshot
) -> ComparabilityMismatch | None:
    """The ``profile_fingerprint`` half of :func:`check_contracts_comparable`.

    Gated independently of the scope half — a side that never ran an L2
    frontend carries no ``profile_fingerprint`` and is not hard-failed on this
    axis for that ordinary depth difference alone. Returns the mismatch that
    would raise :class:`ProfileMismatchError`, or ``None`` when this axis is
    comparable.

    **Toolchain-identity FAILED check (E-S1), run before anything else in
    this function, unconditionally:** a compiler-probe failure on either
    side (``ExtractionContract.compiler_identity_status ==
    FactStatus.FAILED.value``) always refuses the comparison, regardless of
    whether ``profile_fingerprint``/``profile_fields["compiler_family"]``
    happen to still agree. A failed probe collapses
    ``profile_fields["compiler_family"]`` to the same empty string a probe
    that was simply never attempted produces (see
    ``dumper_toolchain._compiler_family_from_toolchain``) — so two
    independent failed probes on a genuinely mismatched GCC/Clang pair
    would otherwise fingerprint identically and fall straight through the
    ``profile_fingerprint == ...`` shortcut below as "comparable", exactly
    the silent-compare bug this check exists to close. This is checked
    ahead of, and independent of, the early-return shortcut immediately
    below (which would otherwise treat a matching/absent
    ``profile_fingerprint`` as nothing further to check).
    """
    old_contract = old.contract
    new_contract = new.contract
    old_toolchain_status = _toolchain_identity_status(old_contract)
    new_toolchain_status = _toolchain_identity_status(new_contract)
    if FactStatus.FAILED in (old_toolchain_status, new_toolchain_status):
        return ComparabilityMismatch(
            kind="profile",
            reason=(
                "the resolved host-compiler identity behind at least one "
                "side's header-AST parse could not be determined (a "
                "compiler-identity probe failed) — the extraction "
                "context cannot be verified comparable, since the "
                "compiler that actually produced this snapshot's layout "
                "and calling-convention facts is unknown."
            ),
            dimensions=_PROFILE_FIELD_DIMENSIONS["compiler_family"],
        )
    if (
        old_contract is None
        or new_contract is None
        or old_contract.profile_fingerprint is None
        or new_contract.profile_fingerprint is None
        or old_contract.profile_fingerprint == new_contract.profile_fingerprint
    ):
        return None

    old_fields = old_contract.profile_fields
    new_fields = new_contract.profile_fields
    if not (
        _fingerprint_is_authentic(
            old_contract.profile_fingerprint, old_fields, _PROFILE_FINGERPRINT_KEY_SETS
        )
        and _fingerprint_is_authentic(
            new_contract.profile_fingerprint, new_fields, _PROFILE_FINGERPRINT_KEY_SETS
        )
    ):
        # No carve-out below may be trusted: at least one side's
        # profile_fields don't actually produce that side's own
        # profile_fingerprint (Codex review, PR #641 follow-up, sixth
        # P1) -- see _fingerprint_matches_fields's own docstring, and
        # the scope-side equivalent check above.
        # Opaque/unauthenticated fingerprint: same fail-closed "affects
        # every dimension this axis can ever affect" default as
        # comparability.py's scope-side equivalent branch.
        return ComparabilityMismatch(
            kind="profile",
            reason=(
                "old and new snapshots were extracted under different "
                "compile contexts (profile_fingerprint mismatch), and at "
                "least one side's profile_fields do not reproduce its own "
                "profile_fingerprint — the comparison cannot be verified "
                "safe."
            ),
            dimensions=_ALL_PROFILE_DIMENSIONS
            | header_ast_producer_dimensions(old, new),
        )

    differing = _differing_keys(
        old_fields, new_fields, _FRONTEND_CONTEXT_PROFILE_FIELD_KEYS
    )
    # A SYCL compiler records "host" when it reads the headers with SYCL on, and
    # nothing when the build turns SYCL off or its standard rules SYCL out. Both
    # describe the host side.
    if {old_fields.get(_CONTEXT_KIND), new_fields.get(_CONTEXT_KIND)} <= _HOST_KINDS:
        differing.discard(_CONTEXT_KIND)
    # `_FRONTEND_CONTEXT_PROFILE_FIELD_KEYS`, not `PROFILE_FIELD_KEYS`
    # (CodeRabbit review): `frontend_context_kind` is a field this build knows
    # about -- `differing` directly above iterates it -- so reporting it as one
    # "this version does not recognize" was simply wrong. The outcome for a
    # differing `frontend_context_kind` is unchanged, only its reason: no
    # carve-out's field-set contains it, so it stays in `unexplained` and the
    # pair is still not comparable.
    unknown_differing = _unknown_differing_keys(
        old_fields, new_fields, _FRONTEND_CONTEXT_PROFILE_FIELD_KEYS
    )
    unexplained = _unexplained_profile_fields(
        old, new, old_contract, new_contract, differing
    )
    reason = _profile_mismatch_reason(unknown_differing, differing, unexplained)
    if reason is None:
        return None
    if "macro_ops" in unexplained:
        reason += macro_ops_detail(old_fields, new_fields)
    if bounded := auto_derived_standard_reason(
        old, new, unknown_differing, unexplained
    ):
        return ComparabilityMismatch(
            "profile",
            bounded,
            _PROFILE_FIELD_DIMENSIONS["language_standard"],
            fatal=False,
        )
    # Mirrors _profile_mismatch_reason's own three cases (Codex-review-style
    # fail-closed default first): an unrecognized differing field, or an
    # entirely empty `differing` (profile_fields absent/malformed), can never
    # be attributed to a specific dimension, so both fall back to "every
    # dimension this axis can affect". Only the genuinely-narrowed
    # `unexplained` case gets a per-field dimension set.
    dimensions = (
        _ALL_PROFILE_DIMENSIONS
        if (unknown_differing or not differing)
        else _dimensions_for_fields(unexplained, _PROFILE_FIELD_DIMENSIONS)
    )
    dimensions |= header_ast_producer_dimensions(old, new)
    return ComparabilityMismatch(kind="profile", reason=reason, dimensions=dimensions)


#: What a *header-AST producer* difference (castxml vs. clang) leaves
#: unverified, on top of whatever the differing profile fields name. The
#: producer is not a ``profile_fields`` key -- it surfaces there only
#: indirectly, as ``compiler_family``/``compiler_version``, which map to
#: layout/runtime alone because a GCC-to-GCC bump really is only that. But
#: two producers build the declaration surface itself differently
#: (visibility, ``entity_id`` scope, template patterns, inline
#: materialization), and every L4/L5 ``source_decl`` node is seeded from it,
#: so a waived cross-producer pair must not report either axis as trusted.
_HEADER_AST_PRODUCER_DIMENSIONS: frozenset[str] = frozenset({"declaration", "source"})


def header_ast_producer_dimensions(
    old: AbiSnapshot, new: AbiSnapshot
) -> frozenset[str]:
    """:data:`_HEADER_AST_PRODUCER_DIMENSIONS` when both sides recorded a
    header-AST producer and the two differ, else the empty set.

    An unrecorded producer on either side adds nothing here: that case has
    no producer evidence to disagree with, and the profile-field dimensions
    computed alongside already carry whatever the fingerprint mismatch
    itself established.
    """
    old_producer = (getattr(old, "ast_toolchain", None) or {}).get("producer") or ""
    new_producer = (getattr(new, "ast_toolchain", None) or {}).get("producer") or ""
    if old_producer and new_producer and old_producer != new_producer:
        return _HEADER_AST_PRODUCER_DIMENSIONS
    return frozenset()


def check_build_identity_comparable(
    old: AbiSnapshot, new: AbiSnapshot
) -> ComparabilityMismatch | None:
    """``check_contracts_comparable``'s build-identity axis (WS-A, ADR-050
    amendment): build system/generator and requested root targets, read off
    each side's persisted L3 build evidence by
    :func:`model.extraction_contract.build_identity_divergence`. Kind
    ``"profile"``: a different build is a different extraction profile.
    """
    from .model.extraction_contract import (
        BUILD_IDENTITY_DIMENSIONS,
        build_identity_divergence,
    )

    divergence = build_identity_divergence(old, new)
    if divergence is None:
        return None
    reason, fatal = divergence
    return ComparabilityMismatch(
        "profile", reason, dimensions=BUILD_IDENTITY_DIMENSIONS, fatal=fatal
    )


#: Which comparability dimensions a compiler-family switch leaves unverified:
#: the pair ``_PROFILE_FIELD_DIMENSIONS["compiler_family"]`` names for the
#: header-parse profile -- struct layout and calling-convention/runtime
#: behavior are what a different compiler can change without touching a
#: single exported name.
BUILD_MODE_DIMENSIONS = _PROFILE_FIELD_DIMENSIONS["compiler_family"]


def check_build_mode_comparable(
    old: AbiSnapshot, new: AbiSnapshot
) -> ComparabilityMismatch | None:
    """``check_contracts_comparable``'s build-mode axis: the compiler family
    each side's own binary records (``AbiSnapshot.build_mode``, captured at
    dump time from ``DW_AT_producer``/``.comment``).

    Both sides record a known family and they differ: a **non-fatal**
    mismatch bounding ``layout``/``runtime``, the same treatment an untagged
    ``dependency_scope`` gets. It does not refuse: checking a toolchain
    switch is legitimate, and the stdlib/dual-ABI dimensions it can move are
    already compared as findings (``diff_stdlib_impl``,
    ``diff_platform._diff_glibcxx_dual_abi``). What it must not do is read
    as a clean, like-for-like comparison. A family unrecorded or
    ``unknown`` on either side is unknown, never a mismatch. A header parse
    under a different compiler is refused earlier, by the profile
    fingerprint's own ``compiler_family`` field, which wins over this.
    """
    from .model.build_mode_facts import CompilerFamily

    old_bm, new_bm = old.build_mode, new.build_mode
    if old_bm is None or new_bm is None:
        return None
    old_family, new_family = old_bm.compiler_family, new_bm.compiler_family
    if CompilerFamily.UNKNOWN in (old_family, new_family) or old_family == new_family:
        return None
    return ComparabilityMismatch(
        "profile",
        "build mode: compiler family differs (old: "
        f"{old_family.value}; new: {new_family.value}) -- the two binaries "
        "were built by different toolchains, so layout and runtime "
        "conventions are not verified like-for-like; rebuild the baseline "
        "with the same compiler to verify them",
        dimensions=BUILD_MODE_DIMENSIONS,
        fatal=False,
    )
