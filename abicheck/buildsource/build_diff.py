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

"""Build-evidence diff and findings (ADR-029 D9).

Compares the ``BuildEvidence`` of two evidence packs and classifies build-flag,
toolchain, export-policy, and generated-file drift. Per ADR-028 D3 these
findings are never ``BREAKING`` on their own: a build change that actually
breaks the shipped ABI is caught separately by the artifact diff (L0/L1/L2);
these kinds explain and localize it.
"""

from __future__ import annotations

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from .abi_flags import (
    SYCL_ALLOW_UNNAMED_LAMBDA,
    SYCL_REQUIRE_NAMED_LAMBDA,
    explicit_sycl_kernel_naming,
)
from .build_evidence import BuildEvidence
from .codegen_options import codegen_build_options

#: Canonical option keys whose drift specifically indicates a toolchain change
#: (compiler/stdlib/sysroot), routed to TOOLCHAIN_VERSION_CHANGED rather than
#: the generic ABI-flag finding.
_TOOLCHAIN_OPTION_KEYS = frozenset({"target", "sysroot"})

#: Canonical runtime-model option *base* keys (set by ``derive_build_options``,
#: possibly suffixed ``:<lang>``) routed to a dedicated mode-flip finding. Each
#: maps to its ChangeKind plus a per-language default that an *absent* option
#: implies — so an explicit value equal to the default vs an omitted flag never
#: reads as a change. The default is looked up by the key's language suffix; a
#: missing language entry (``None``) means the default is unknown/context-
#: dependent (e.g. ``-ftls-model`` defaults to ``initial-exec`` without ``-fpic``
#: and ``global-dynamic`` with it, and RTTI/threadsafe-statics are C++-only), so
#: the option is only diffed when *both* sides are explicit. A bare (unqualified)
#: key has no language entry, so its default is unknown — this happens for
#: source-less ``.GCC.command.line`` records where the language can't be inferred,
#: and assuming C++ there would mis-handle C artifacts (C defaults exceptions off).
_MODE_OPTION_FINDINGS: dict[str, tuple[ChangeKind, dict[str, str]]] = {
    # exceptions: enabled by default for C++ (and the Objective-C++ superset),
    # disabled for C / Objective-C.
    "exceptions": (
        ChangeKind.EXCEPTIONS_MODE_CHANGED,
        {"CXX": "on", "OBJCXX": "on", "C": "off", "OBJC": "off"},
    ),
    # rtti / threadsafe-statics are C++ concepts (on by default there, including
    # the Objective-C++ superset); for C / Objective-C there is no portable
    # default, so require both sides explicit.
    "rtti": (ChangeKind.RTTI_MODE_CHANGED, {"CXX": "on", "OBJCXX": "on"}),
    "threadsafe_statics": (
        ChangeKind.THREADSAFE_STATICS_MODE_CHANGED,
        {"CXX": "on", "OBJCXX": "on"},
    ),
    # extern-tls-init: GCC's documented default is -fextern-tls-init (extern),
    # so an omitted->-fno-extern-tls-init flip is a real extern->local TLS-init
    # mode change. The key is language-agnostic (bare), so the default lives
    # under the empty language suffix.
    "tls_init": (ChangeKind.TLS_MODEL_CHANGED, {"": "extern"}),
    # TLS model default is -fpic-dependent — always require both sides explicit
    # (with the local-* exception handled below).
    "tls_model": (ChangeKind.TLS_MODEL_CHANGED, {}),
    # Language-agnostic layout/codegen flips (ADR-028 L3 follow-up). enum-size,
    # LTO and GNU struct packing have a known, target-independent compiler
    # default (int-sized enums / no LTO / natural packing), so an omitted→explicit
    # flip is a real change. MSVC struct packing (/Zp) and char signedness are
    # *target*-dependent (MSVC's default is /Zp8 or /Zp16; char signedness is
    # signed on x86 and unsigned on ARM), so their default is unknown and both
    # sides must be explicit before a flip is reported (the empty-dict →
    # default-None → both-explicit path). This keeps a real GNU no-flag →
    # -fpack-struct regression visible while avoiding a false flip when a Visual
    # Studio project merely records its platform-default /Zp value (Codex review).
    "enum_size": (ChangeKind.ENUM_SIZE_FLAG_CHANGED, {"": "int"}),
    "-fshort-wchar": (ChangeKind.WCHAR_MODEL_CHANGED, {"": "-fno-short-wchar"}),
    "struct_packing": (ChangeKind.STRUCT_PACKING_MODE_CHANGED, {"": "natural"}),
    "struct_packing_msvc": (ChangeKind.STRUCT_PACKING_MODE_CHANGED, {}),
    "lto": (ChangeKind.LTO_MODE_CHANGED, {"": "off"}),
    "char_signedness": (ChangeKind.CHAR_SIGNEDNESS_CHANGED, {}),
    # whole-program-vtables / sanitizers have a known default (off / none), so a
    # one-sided flip is a real change; float-abi is target-dependent and needs
    # both sides explicit.
    "whole_program_vtables": (
        ChangeKind.WHOLE_PROGRAM_VTABLES_MODE_CHANGED,
        {"": "off"},
    ),
    "sanitizer": (ChangeKind.SANITIZER_MODE_CHANGED, {"": "none"}),
    "float_abi": (ChangeKind.FLOAT_ABI_CHANGED, {}),
}

#: Macro-define option keys (``define:<NAME>``) whose drift is a standard-library
#: debug/hardening mode flip — routed to a dedicated finding rather than the
#: generic ABI-flag one, because it changes std:: container layout specifically.
_STDLIB_DEBUG_DEFINE_KEYS: frozenset[str] = frozenset(
    {
        "define:_GLIBCXX_DEBUG",
        "define:_GLIBCXX_ASSERTIONS",
        "define:_ITERATOR_DEBUG_LEVEL",
    }
)

#: For a target-dependent-default mode (``default is None``), the values its
#: explicit side may name that are *never* the platform default — so an
#: omitted↔explicit flip to one of them is still a deliberate, reportable change
#: (the rest stay suppressed one-sided to avoid a false positive). TLS: the
#: default is always global-dynamic (with -fpic) or initial-exec (without), so
#: local-* is never it. MSVC packing: /Zp8 and /Zp16 are the platform defaults,
#: so any *other* width (/Zp1, /Zp2, /Zp4) is never the default (Codex review).
_NEVER_DEFAULT_MODE_VALUES: dict[str, frozenset[str]] = {
    "tls_model": frozenset({"local-dynamic", "local-exec"}),
    "struct_packing_msvc": frozenset({"1", "2", "4"}),
}


def check_header_parse_drift(
    build_evidence: BuildEvidence,
    *,
    headers_parsed_with_context: bool,
) -> list[Change]:
    """Flag when the header AST was parsed without the real build context.

    This is the ADR-020a problem generalized (ADR-029 D9): when L3 build
    evidence shows ABI-relevant compile flags (``-std``, ABI macros, etc.) but
    the L2 public-header AST was parsed *without* those flags, header-derived
    API facts may be unreliable. Returns a single RISK finding in that case.

    ``headers_parsed_with_context`` is True when the dump consumed the build's
    ``compile_commands.json`` (ADR-020a ``-p``/``--compile-db``); when False and
    ABI-relevant flags exist, the parse context drifted.
    """
    if headers_parsed_with_context:
        return []
    abi_flags = sorted(
        {opt.key for opt in build_evidence.build_options if opt.abi_relevant}
    )
    if not abi_flags:
        return []
    return [
        Change(
            kind=ChangeKind.HEADER_PARSE_CONTEXT_DRIFT,
            symbol="header-parse:context",
            description=(
                "Public headers were parsed without the build's ABI-relevant "
                f"context ({', '.join(abi_flags)}); header-derived API facts may "
                "be unreliable. Re-run the dump with the build's "
                "compile_commands.json (--build-info) to restore confidence."
            ),
            new_value=", ".join(abi_flags),
        )
    ]


def diff_build_evidence(old: BuildEvidence, new: BuildEvidence) -> list[Change]:
    """Return build-context findings for the old→new build-evidence transition.

    The result is an ordinary list of :class:`Change` objects ready to fold
    into a ``DiffResult`` and run through the existing verdict/policy pipeline.
    """
    changes: list[Change] = []
    changes.extend(_diff_options(old, new))
    changes.extend(_diff_codegen_options(old, new))
    changes.extend(_diff_toolchains(old, new))
    changes.extend(_diff_generators(old, new))
    changes.extend(_diff_export_policy(old, new))
    changes.extend(_diff_generated_files(old, new))
    return changes


# -- build options -----------------------------------------------------------


def _option_index(ev: BuildEvidence) -> tuple[dict[str, set[str]], set[str]]:
    """Index build options as key -> {values} plus the set of ABI-relevant keys.

    A multi-config compile DB legitimately carries several values for one key
    (e.g. ``std:CXX`` = c++17 and c++20). Indexing by a *set of values* keeps
    every variant so the diff is order-independent and never drops an added or
    removed variant (whereas a key -> single-option map collapsed them).
    """
    values: dict[str, set[str]] = {}
    abi_keys: set[str] = set()
    for opt in ev.build_options:
        values.setdefault(opt.key, set()).add(opt.value)
        if opt.abi_relevant:
            abi_keys.add(opt.key)
    if SYCL_REQUIRE_NAMED_LAMBDA in values:
        # Earlier packs stored the two spellings as separate options but kept
        # their order in each compile unit.
        legacy = values.pop(SYCL_REQUIRE_NAMED_LAMBDA)
        effective = {
            flag
            for unit in ev.compile_units
            if (flag := explicit_sycl_kernel_naming(unit.abi_relevant_flags))
            is not None
        }
        values[SYCL_ALLOW_UNNAMED_LAMBDA] = effective or (
            values.get(SYCL_ALLOW_UNNAMED_LAMBDA, set()) | legacy
        )
        if SYCL_REQUIRE_NAMED_LAMBDA in abi_keys:
            abi_keys.remove(SYCL_REQUIRE_NAMED_LAMBDA)
            abi_keys.add(SYCL_ALLOW_UNNAMED_LAMBDA)
    return values, abi_keys


def _fmt_values(values: set[str]) -> str | None:
    """Render a value set for a finding's old/new fields (None when empty)."""
    if not values:
        return None
    return ", ".join(sorted(values))


def _diff_options(old: BuildEvidence, new: BuildEvidence) -> list[Change]:
    old_vals, old_abi = _option_index(old)
    new_vals, new_abi = _option_index(new)
    changes: list[Change] = []

    for key in sorted(set(old_vals) | set(new_vals)):
        ov = old_vals.get(key, set())
        nv = new_vals.get(key, set())
        if ov == nv:
            continue

        old_disp = _fmt_values(ov)
        new_disp = _fmt_values(nv)
        abi_relevant = key in old_abi or key in new_abi

        # Runtime-model flips (exceptions/rtti/tls/threadsafe-statics) route to
        # their dedicated finding. An absent option means the compiler default
        # (looked up per the key's language suffix), so compare *effective* modes
        # and skip an explicit-equals-default vs omitted no-op.
        mode_base, _, mode_lang = key.partition(":")
        if mode_base in _MODE_OPTION_FINDINGS:
            mode_kind, lang_defaults = _MODE_OPTION_FINDINGS[mode_base]
            default = lang_defaults.get(mode_lang)
            if default is None:
                # Context-dependent compiler default. With both sides explicit,
                # diff on inequality. With one side omitted the default is unknown
                # — suppress, except for a tls_model whose explicit side names
                # *any* model that is *never* the compiler auto-default
                # (local-exec / local-dynamic): those are always a deliberate,
                # reportable change, whereas global-dynamic / initial-exec could
                # equal the -fpic-dependent default and stay suppressed to avoid a
                # false positive. A multi-config explicit side may carry a *mix*
                # (e.g. {global-dynamic, local-exec}); report it when at least one
                # never-default model is present rather than requiring all of them.
                # (ov != nv already guaranteed by the outer loop.)
                if not ov or not nv:
                    explicit = nv or ov
                    never_default = _NEVER_DEFAULT_MODE_VALUES.get(
                        mode_base, frozenset()
                    )
                    if not (explicit & never_default):
                        continue
                    old_eff = ov or {"(default)"}
                    new_eff = nv or {"(default)"}
                else:
                    old_eff, new_eff = ov, nv
            else:
                old_eff = ov or {default}
                new_eff = nv or {default}
                if old_eff == new_eff:
                    continue
            changes.append(
                Change(
                    kind=mode_kind,
                    symbol=f"build-option:{key}",
                    description=(
                        f"Runtime-model option {key!r} changed: "
                        f"{_fmt_values(old_eff)!r} -> {_fmt_values(new_eff)!r}. "
                        "May not be link- or runtime-compatible across consumers; "
                        "the artifact diff confirms any concrete break."
                    ),
                    old_value=_fmt_values(old_eff),
                    new_value=_fmt_values(new_eff),
                )
            )
            continue

        # Standard-library debug/hardening define flips route to their dedicated
        # finding (they change std:: container layout, not just generic ABI risk).
        if key in _STDLIB_DEBUG_DEFINE_KEYS:
            changes.append(
                Change(
                    kind=ChangeKind.STDLIB_DEBUG_MODE_CHANGED,
                    symbol=f"build-option:{key}",
                    description=(
                        f"Standard-library debug/hardening mode {key!r} changed: "
                        f"{old_disp!r} -> {new_disp!r}. std:: container layout and "
                        "size differ between the two builds; rebuild consumers with "
                        "the matching setting."
                    ),
                    old_value=old_disp,
                    new_value=new_disp,
                )
            )
            continue

        # Toolchain-shaped options route to the dedicated toolchain finding.
        if key in _TOOLCHAIN_OPTION_KEYS and abi_relevant:
            changes.append(
                Change(
                    kind=ChangeKind.TOOLCHAIN_VERSION_CHANGED,
                    symbol=f"build-option:{key}",
                    description=f"Toolchain option {key!r} changed: {old_disp!r} -> {new_disp!r}",
                    old_value=old_disp,
                    new_value=new_disp,
                )
            )
            continue

        kind = (
            ChangeKind.ABI_RELEVANT_BUILD_FLAG_CHANGED
            if abi_relevant
            else ChangeKind.BUILD_CONTEXT_CHANGED
        )
        verb = "added" if not ov else "removed" if not nv else "changed"
        changes.append(
            Change(
                kind=kind,
                symbol=f"build-option:{key}",
                description=f"Build option {key!r} {verb}: {old_disp!r} -> {new_disp!r}",
                old_value=old_disp,
                new_value=new_disp,
            )
        )
    return changes


def _diff_codegen_options(old: BuildEvidence, new: BuildEvidence) -> list[Change]:
    """Options outside the ABI-relevant set, when both sides record commands."""
    if not old.compile_units or not new.compile_units:
        return []
    return _diff_options(
        BuildEvidence(build_options=codegen_build_options(old.compile_units)),
        BuildEvidence(build_options=codegen_build_options(new.compile_units)),
    )


# -- toolchains --------------------------------------------------------------


def _toolchain_fingerprints(ev: BuildEvidence) -> dict[str, str]:
    """Map language → "compiler_id version target" fingerprint."""
    out: dict[str, str] = {}
    for tc in ev.toolchains:
        key = tc.language or tc.id
        out[key] = f"{tc.compiler_id} {tc.version} {tc.target_triple}".strip()
    return out


def _toolchain_compiler_versions(ev: BuildEvidence) -> dict[str, set[str]]:
    """Map ``compiler_id`` → set of its *known* (non-empty) version strings.

    Deliberately excludes ``target_triple`` and treats a missing version as
    *unknown*, not as a distinct value: the fallback below compares evidence from
    heterogeneous sources (a CMake File API side that records target/version vs a
    DWARF-producer side where ``parse_producer`` may leave either empty), so
    keying on those would flag the *same* compiler as drift purely because one
    side lacks metadata. The fallback therefore fires only on a real compiler-id
    swap or a both-versions-known version change; target/sysroot changes route
    through the build-option path (``_TOOLCHAIN_OPTION_KEYS``) instead.
    """
    out: dict[str, set[str]] = {}
    for tc in ev.toolchains:
        if not tc.compiler_id:
            continue  # unknown compiler (schema only requires id) — not an identity
        out.setdefault(tc.compiler_id, set())
        if tc.version:
            out[tc.compiler_id].add(tc.version)
    return out


def _toolchain_identity_display(ev: BuildEvidence) -> str:
    """Human-readable ``"compiler_id version"`` list for a finding's old/new."""
    return ", ".join(
        sorted(
            f"{tc.compiler_id} {tc.version}".strip()
            for tc in ev.toolchains
            if tc.compiler_id
        )
    )


def _diff_toolchains(old: BuildEvidence, new: BuildEvidence) -> list[Change]:
    old_fp = _toolchain_fingerprints(old)
    new_fp = _toolchain_fingerprints(new)
    changes: list[Change] = []
    shared_keys = set(old_fp) & set(new_fp)
    for lang in sorted(shared_keys):
        if old_fp[lang] != new_fp[lang]:
            changes.append(
                Change(
                    kind=ChangeKind.TOOLCHAIN_VERSION_CHANGED,
                    symbol=f"toolchain:{lang}",
                    description=(
                        f"Toolchain for {lang} changed: "
                        f"{old_fp[lang]!r} -> {new_fp[lang]!r}"
                    ),
                    old_value=old_fp[lang],
                    new_value=new_fp[lang],
                )
            )
    # Fallback for asymmetric language keys (field-eval E3 / P07): clang's
    # DW_AT_producer carries no language token, so parse_producer yields
    # language="" and the toolchain keys by id, while gcc keys by "C"/"CXX".
    # The per-language loop above then shares no key and misses an obvious
    # gcc↔clang swap. Gate strictly to that case: only when the two sides share
    # *no* language key at all. If any key overlaps, the per-language loop is
    # authoritative and a record present on only one side is missing evidence,
    # not a swap (Codex P2). When no key is shared and the compiler *identities*
    # differ, surface the change once.
    if not changes and not shared_keys:
        old_c = _toolchain_compiler_versions(old)
        new_c = _toolchain_compiler_versions(new)
        # NB: the outer gate keyed on a shared *language* key; here "shared"
        # means a shared *compiler-id*. A compiler-id swap (gcc↔clang) is
        # unambiguous drift. A version change counts only when *both* sides
        # expose a version for a shared compiler — a missing version is unknown,
        # not a change (Codex P2).
        compiler_swap = bool(old_c) and bool(new_c) and set(old_c) != set(new_c)
        version_drift = any(
            old_c[cid] and new_c[cid] and old_c[cid] != new_c[cid]
            for cid in set(old_c) & set(new_c)
        )
        if compiler_swap or version_drift:
            old_disp, new_disp = (
                _toolchain_identity_display(old),
                _toolchain_identity_display(new),
            )
            changes.append(
                Change(
                    kind=ChangeKind.TOOLCHAIN_VERSION_CHANGED,
                    symbol="toolchain",
                    description=f"Toolchain identity changed: {old_disp!r} -> {new_disp!r}",
                    old_value=old_disp,
                    new_value=new_disp,
                )
            )
    return changes


# -- generators --------------------------------------------------------------


def _generator_versions(ev: BuildEvidence) -> dict[str, str]:
    """Map generator kind → "generator version", for those that state one."""
    return {
        gen.kind: f"{gen.generator} {gen.version}".strip()
        for gen in ev.generators
        if gen.kind and (gen.generator or gen.version)
    }


def _diff_generators(old: BuildEvidence, new: BuildEvidence) -> list[Change]:
    """A build generated by another version of the same tool, or another backend."""
    old_gen, new_gen = _generator_versions(old), _generator_versions(new)
    return [
        Change(
            kind=ChangeKind.BUILD_CONTEXT_CHANGED,
            symbol=f"generator:{kind}",
            description=(
                f"Build generator {kind!r} changed: "
                f"{old_gen[kind]!r} -> {new_gen[kind]!r}"
            ),
            old_value=old_gen[kind],
            new_value=new_gen[kind],
        )
        for kind in sorted(set(old_gen) & set(new_gen))
        if old_gen[kind] != new_gen[kind]
    ]


# -- export policy -----------------------------------------------------------


def _export_policy(ev: BuildEvidence) -> dict[str, str]:
    """Map target id → version-script/export-map fingerprint from link units."""
    out: dict[str, str] = {}
    for lu in ev.link_units:
        if lu.version_script or lu.soname:
            out[lu.target_id or lu.id] = f"{lu.version_script}|{lu.soname}"
    return out


def _diff_export_policy(old: BuildEvidence, new: BuildEvidence) -> list[Change]:
    old_ep = _export_policy(old)
    new_ep = _export_policy(new)
    changes: list[Change] = []
    for target in sorted(set(old_ep) | set(new_ep)):
        ov = old_ep.get(target)
        nv = new_ep.get(target)
        if ov != nv:
            changes.append(
                Change(
                    kind=ChangeKind.LINK_EXPORT_POLICY_CHANGED,
                    symbol=f"link:{target}",
                    description=(
                        f"Export policy for {target} changed: {ov!r} -> {nv!r}. "
                        "If exported symbols were removed, see the artifact diff "
                        "for the authoritative breaking findings."
                    ),
                    old_value=ov,
                    new_value=nv,
                )
            )
    return changes


# -- generated files ---------------------------------------------------------


def _diff_generated_files(old: BuildEvidence, new: BuildEvidence) -> list[Change]:
    """Flag generated-file dependency instability surfaced in diagnostics.

    Ninja's ``missingdeps`` tool (ADR-029 D5) leaves one diagnostic per edge
    in ``diagnostics``; an edge the old build did not already have is a risk.
    """
    changes: list[Change] = []
    marker = "missingdeps"
    known = set(old.diagnostics)
    added = [d for d in new.diagnostics if marker in d and d not in known]
    if added:
        shown = "; ".join(d.partition(f"{marker}: ")[2] or d for d in added[:3])
        more = f"; and {len(added) - 3} more" if len(added) > 3 else ""
        changes.append(
            Change(
                kind=ChangeKind.GENERATED_FILE_DEPENDENCY_UNSTABLE,
                symbol="build-graph:generated-files",
                description=(
                    "Build graph reports missing/unstable generated-file "
                    f"dependencies in the new build ({shown}{more}); generated "
                    "public declarations may differ from what was analyzed."
                ),
                new_value=f"{shown}{more}",
            )
        )
    return changes
