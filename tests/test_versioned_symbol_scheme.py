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

"""Tracked use-case for the *versioned-symbol naming scheme* pattern (field-eval P08).

Libraries like **ICU** embed the major version in *every* exported symbol name
(``u_strlen_75`` → ``u_strlen_78``). A routine, source-compatible upgrade then
reads as a wall of `func_removed` + `func_added` — 16 k changes for ICU 75→78 in
the field evaluation — even though almost nothing about the API actually changed.
OpenSSL/LLVM hit the same shape via GNU symbol-version nodes
(`symbol_moved_version_node`).

This test pins the **current** behaviour (no convention awareness: the whole
surface reads as removed+added → BREAKING). It is the executable spec for the
planned convention-aware mitigation (a "versioned symbol scheme" recogniser /
suppression preset): once that lands, the same input should collapse to a small,
review-able result and this test is updated to assert the reduced noise.
"""

from __future__ import annotations

import collections

import pytest

from abicheck.checker import Verdict, compare
from abicheck.checker_policy import ChangeKind
from abicheck.model import AbiSnapshot, Function, Param, Visibility

# A handful of distinct C entry points, each carrying the library major version
# as a name suffix — the ICU `u_<name>_<major>` convention.
_BASES: dict[str, list[str]] = {
    "strlen": ["char*"],
    "toupper": ["int"],
    "open": ["char*", "int"],
    "close": ["int", "int"],
    "setlocale": ["char*", "char*", "int"],
}


def _fn(name: str, ptypes: list[str]) -> Function:
    return Function(
        name=name,
        mangled=name,
        return_type="int",
        params=[Param(name=f"a{i}", type=t) for i, t in enumerate(ptypes)],
        visibility=Visibility.PUBLIC,
    )


def _snap(version: str, suffix: str) -> AbiSnapshot:
    s = AbiSnapshot(library="libicuuc.so", version=version)
    s.declarations.functions = [_fn(f"u_{b}_{suffix}", pt) for b, pt in _BASES.items()]
    return s


def _kind_counts(result) -> dict[str, int]:
    return dict(
        collections.Counter(
            (c.kind.value if hasattr(c.kind, "value") else c.kind)
            for c in result.changes
        )
    )


def test_versioned_suffix_bump_reads_as_full_churn():
    """ICU-style `_75`→`_78` rename of the whole surface = removed+added wall."""
    old = _snap("75.1", "75")
    new = _snap("78.3", "78")
    result = compare(old, new)

    kinds = _kind_counts(result)
    n = len(_BASES)
    # Every symbol disappears and reappears under the new suffix.
    assert kinds.get("func_removed") == n, kinds
    assert kinds.get("func_added") == n, kinds
    # The recogniser emits exactly one advisory finding explaining the churn...
    assert kinds.get("versioned_symbol_scheme_detected") == 1, kinds
    # ...but it is *additive*: the artifact-proven removals still drive a BREAKING
    # verdict (authority rule). Collapsing to compatible stays an opt-in preset.
    assert result.verdict == Verdict.BREAKING


def test_identical_versioned_surface_is_no_change():
    """Guard: same suffix on both sides must NOT manufacture churn (no false break)."""
    result = compare(_snap("75.1", "75"), _snap("75.1", "75"))

    kinds = _kind_counts(result)
    assert "func_removed" not in kinds and "func_added" not in kinds, kinds
    assert result.verdict in (Verdict.NO_CHANGE, Verdict.COMPATIBLE)


# --- pure recogniser: thresholds + false-positive guards ------------------


def _ch(kind_value: str, symbol: str):
    from abicheck.model.change import Change
    from abicheck.model.change_catalog.kinds import ChangeKind

    return Change(kind=ChangeKind(kind_value), symbol=symbol, description="")


def test_recogniser_fires_on_majority_versioned_churn():
    from abicheck.versioned_symbol_scheme import detect_versioned_symbol_scheme

    changes = []
    for b in ("a", "b", "c", "d"):
        changes.append(_ch("func_removed", f"u_{b}_75"))
        changes.append(_ch("func_added", f"u_{b}_78"))
    out = detect_versioned_symbol_scheme(changes)
    assert out is not None
    assert out.kind.value == "versioned_symbol_scheme_detected"


def test_recogniser_silent_below_floor():
    # Only one versioned pair amid real removals → not a scheme (no false positive).
    from abicheck.versioned_symbol_scheme import detect_versioned_symbol_scheme

    changes = [
        _ch("func_removed", "u_a_75"),
        _ch("func_added", "u_a_78"),
        _ch("func_removed", "real_gone_1"),
        _ch("func_removed", "real_gone_2"),
        _ch("func_removed", "real_gone_3"),
    ]
    assert detect_versioned_symbol_scheme(changes) is None


def test_recogniser_ignores_digitless_renames():
    # Removals/additions without a numeric token are not a versioned scheme.
    from abicheck.versioned_symbol_scheme import detect_versioned_symbol_scheme

    changes = [
        _ch("func_removed", "alpha"),
        _ch("func_added", "beta"),
        _ch("func_removed", "gamma"),
        _ch("func_added", "delta"),
        _ch("func_removed", "epsilon"),
        _ch("func_added", "zeta"),
    ]
    assert detect_versioned_symbol_scheme(changes) is None


def test_recogniser_ignores_itanium_mangling_digits():
    # The digits in Itanium C++ ABI names are structural length/name data, not a
    # source-level versioning convention like ICU's `u_name_75` suffix.
    from abicheck.versioned_symbol_scheme import detect_versioned_symbol_scheme

    changes = [
        _ch("func_removed", "_Z4sym1"),
        _ch("func_added", "_Z4sym3"),
        _ch("func_removed", "_Z4sym2"),
        _ch("func_added", "_Z4sym4"),
        _ch("func_removed", "_Z4sym5"),
        _ch("func_added", "_Z4sym6"),
    ]
    assert detect_versioned_symbol_scheme(changes) is None


def test_collapse_preset_reclassifies_versioned_pairs():
    """G15 opt-in: --collapse-versioned-symbols moves the C-style version-rename
    pairs to compatible so the verdict reflects the real delta, not the churn."""
    old, new = _snap("75.1", "75"), _snap("78.3", "78")
    base = compare(old, new)
    collapsed = compare(old, new, collapse_versioned_symbols=True)

    bk = _kind_counts(base)
    ck = _kind_counts(collapsed)
    n = len(_BASES)
    # default: the churn is present and BREAKING
    assert bk.get("func_removed") == n and bk.get("func_added") == n
    assert base.verdict == Verdict.BREAKING
    # collapsed: the version-rename pairs are gone from the kept set, only the
    # advisory remains, and the verdict is no longer a hard ABI break.
    assert "func_removed" not in ck and "func_added" not in ck, ck
    assert ck.get("versioned_symbol_scheme_detected") == 1, ck
    assert collapsed.verdict != Verdict.BREAKING


# --- C++ inline-namespace stamp (G15 deeper half) -------------------------


def _cpp_changes(removed_added):
    """Build Change rows from (kind_value, mangled_symbol) tuples."""
    from abicheck.model.change import Change
    from abicheck.model.change_catalog.kinds import ChangeKind

    return [
        Change(kind=ChangeKind(k), symbol=s, description="") for k, s in removed_added
    ]


def test_cpp_inline_namespace_scheme_detected(monkeypatch):
    """Mangled icu_75::→icu_78:: across a majority of symbols is recognised."""
    import abicheck.versioned_symbol_scheme as vs

    # synthetic demangle map: old symbols carry icu_75, new carry icu_78
    dem = {}
    rows = []
    for leaf in ("alpha", "beta", "gamma", "delta"):
        om, nm = f"_ZN6icu_75x{leaf}E", f"_ZN6icu_78x{leaf}E"
        dem[om] = f"icu_75::C::{leaf}()"
        dem[nm] = f"icu_78::C::{leaf}()"
        rows += [("func_removed", om), ("func_added", nm)]
    monkeypatch.setattr(vs, "demangle", lambda s: dem.get(s))
    monkeypatch.setattr(vs, "demangle_batch", lambda names: {})
    adv, matched = vs.analyze_versioned_scheme(_cpp_changes(rows))
    assert adv is not None
    assert len(matched) == 8  # 4 removed + 4 added


def test_cpp_scheme_ignores_camelcase_digit_classes(monkeypatch):
    """Sha256::/Sha512:: (no '_<digits>' token) must NOT be read as a version bump."""
    import abicheck.versioned_symbol_scheme as vs

    dem = {
        "_ZN6Sha256d1E": "Sha256::digest()",
        "_ZN6Sha512d2E": "Sha512::digest()",
        "_ZN6Sha256h1E": "Sha256::hash()",
        "_ZN6Sha512h2E": "Sha512::hash()",
        "_ZN6Sha256u1E": "Sha256::update()",
        "_ZN6Sha512u2E": "Sha512::update()",
    }
    rows = [("func_removed", s) for s in dem if "256" in s] + [
        ("func_added", s) for s in dem if "512" in s
    ]
    monkeypatch.setattr(vs, "demangle", lambda s: dem.get(s))
    monkeypatch.setattr(vs, "demangle_batch", lambda names: {})
    adv, matched = vs.analyze_versioned_scheme(_cpp_changes(rows))
    assert adv is None and matched == []


def test_variables_participate_in_scheme():
    """Versioned global variables (var_removed/var_added) collapse like functions."""
    from abicheck.versioned_symbol_scheme import analyze_versioned_scheme

    rows = []
    for b in ("a", "b", "c", "d"):
        rows.append(_ch("var_removed", f"u_{b}_data_75"))
        rows.append(_ch("var_added", f"u_{b}_data_78"))
    adv, matched = analyze_versioned_scheme(rows)
    assert adv is not None and len(matched) == 8


def test_likely_renamed_versioned_pairs_collapse():
    """func_likely_renamed whose old→new differ only by a version token are matched."""
    from abicheck.model.change import Change
    from abicheck.model.change_catalog.kinds import ChangeKind
    from abicheck.versioned_symbol_scheme import analyze_versioned_scheme

    rows = [
        Change(
            kind=ChangeKind.FUNC_LIKELY_RENAMED,
            symbol=f"u_{b}_75",
            description="",
            old_value=f"u_{b}_75",
            new_value=f"u_{b}_78",
        )
        for b in ("a", "b", "c", "d")
    ]
    adv, matched = analyze_versioned_scheme(rows)
    assert adv is not None and len(matched) == 4


# --- G15 token vocabulary: libc++, Abseil, libstdc++ --------------------------
# The recogniser operates on the *demangled* name, so these pin the token logic
# against each ecosystem's versioned-namespace stamp via a controlled demangle
# map (mirroring test_cpp_inline_namespace_scheme_detected). A real demangler is
# deliberately not used: some platforms' demanglers omit the libc++ inline
# namespace (macOS llvm demangles _ZNSt3__1...E to `std::...`, dropping __1), so
# a real-name test would be demangler-dependent rather than testing our logic.


def _scheme_from_demangle_map(monkeypatch, dem, removed, added):
    import abicheck.versioned_symbol_scheme as vs

    monkeypatch.setattr(vs, "demangle", lambda s: dem.get(s))
    monkeypatch.setattr(vs, "demangle_batch", lambda names: {})
    from abicheck.model.change import Change
    from abicheck.model.change_catalog.kinds import ChangeKind

    rows = [
        Change(kind=ChangeKind.FUNC_REMOVED, symbol=s, description="") for s in removed
    ]
    rows += [
        Change(kind=ChangeKind.FUNC_ADDED, symbol=s, description="") for s in added
    ]
    return vs.analyze_versioned_scheme(rows)


def _ns_scheme(monkeypatch, ns_old, ns_new):
    """Build a 3-symbol removed/added scheme under inline namespaces ns_old→ns_new."""
    dem, rem, add = {}, [], []
    for leaf in ("alpha", "beta", "gamma"):
        om, nm = f"_Zold_{leaf}", f"_Znew_{leaf}"
        dem[om] = f"{ns_old}::{leaf}()"
        dem[nm] = f"{ns_new}::{leaf}()"
        rem.append(om)
        add.append(nm)
    return _scheme_from_demangle_map(monkeypatch, dem, rem, add)


def test_libcxx_inline_namespace_scheme_collapses(monkeypatch):
    # libc++ stamps every symbol with std::__1:: (bumped to std::__2:: on an ABI rev).
    adv, matched = _ns_scheme(monkeypatch, "std::__1", "std::__2")
    assert adv is not None
    assert len(matched) == 6  # 3 removed + 3 added


def test_abseil_lts_namespace_scheme_collapses(monkeypatch):
    # Abseil's inline namespace is lts_<date> (absl::lts_20240722:: -> lts_20250127::).
    adv, matched = _ns_scheme(monkeypatch, "absl::lts_20240722", "absl::lts_20250127")
    assert adv is not None
    assert len(matched) == 6


def test_libstdcxx_versioned_namespace_scheme_collapses(monkeypatch):
    # libstdc++ built --enable-symvers=gnu-versioned-namespace uses std::__7::,
    # bumped to std::__8:: across a release.
    adv, matched = _ns_scheme(monkeypatch, "std::__7", "std::__8")
    assert adv is not None
    assert len(matched) == 6


# --- G15: SONAME cross-check + collapse-count reporting ------------------------


def _versioned_advisory(result):
    for c in result.changes:
        if (
            c.kind.value if hasattr(c.kind, "value") else c.kind
        ) == "versioned_symbol_scheme_detected":
            return c
    return None


def test_collapse_reports_version_rename_count_in_summary():
    # G15 (3): when the preset collapses the rename pairs, the advisory carries
    # the collapse count so the summary can show "N version-renames collapsed".
    old, new = _snap("75.1", "75"), _snap("78.3", "78")
    collapsed = compare(old, new, collapse_versioned_symbols=True)
    adv = _versioned_advisory(collapsed)
    assert adv is not None
    assert adv.caused_count == len(_BASES)
    assert "version-renames collapsed" in adv.description


def _snap_with_soname(version: str, suffix: str, soname: str) -> AbiSnapshot:
    from abicheck.elf_metadata import ElfMetadata

    s = AbiSnapshot(library=f"libicuuc.so.{suffix}", version=version)
    s.declarations.functions = [_fn(f"u_{b}_{suffix}", pt) for b, pt in _BASES.items()]
    s.elf = ElfMetadata(soname=soname)
    return s


def test_soname_bump_surfaces_relink_signal_even_when_collapsed():
    # G15 (2): a versioned scheme normally bumps the SONAME too. The collapse must
    # not hide that dependents have to relink against the new shared object. The
    # signal is keyed off the *observed* ELF DT_SONAME, not the library name.
    old = _snap_with_soname("75.1", "75", soname="libicui18n.so.75")
    new = _snap_with_soname("78.3", "78", soname="libicui18n.so.78")
    result = compare(old, new, collapse_versioned_symbols=True)
    adv = _versioned_advisory(result)
    kinds = {c.kind for c in result.changes}
    assert adv is not None
    assert "SONAME" in adv.description and "relink" in adv.description
    assert "libicui18n.so.75 -> libicui18n.so.78" in adv.description
    assert ChangeKind.SONAME_BUMP_UNNECESSARY not in kinds


def test_no_soname_note_when_soname_unchanged():
    # Same ELF SONAME on both sides → no spurious relink note.
    old = _snap_with_soname("75.1", "75", soname="libicui18n.so.75")
    new = _snap_with_soname("78.3", "78", soname="libicui18n.so.75")
    adv = _versioned_advisory(compare(old, new, collapse_versioned_symbols=True))
    assert adv is not None
    assert "relink" not in adv.description


def test_collapse_with_soname_bump_does_not_call_it_unnecessary():
    # Codex P2: collapsing the rename pairs makes has_breaking read False, which
    # would let the SONAME-bump policy emit SONAME_BUMP_UNNECESSARY for the very
    # bump the relink advisory says is required. The two must stay consistent: a
    # collapsed versioned scheme justifies the bump.
    old = _snap_with_soname("75.1", "75", soname="libicui18n.so.75")
    new = _snap_with_soname("78.3", "78", soname="libicui18n.so.78")
    result = compare(old, new, collapse_versioned_symbols=True)
    kinds = {
        (c.kind.value if hasattr(c.kind, "value") else c.kind) for c in result.changes
    }
    adv = _versioned_advisory(result)
    assert adv is not None and "relink" in adv.description
    assert "soname_bump_unnecessary" not in kinds, kinds


def test_collapse_with_suppressed_advisory_still_justifies_soname_bump():
    # Codex P2: even when a suppression matches the versioned-scheme advisory (so
    # it never reaches `changes`), a collapse + real SONAME bump must not emit
    # SONAME_BUMP_UNNECESSARY — the relink-required state is carried on the
    # context, set before the advisory is suppressed.
    from abicheck.policy.suppression.rules import Suppression, SuppressionList

    old = _snap_with_soname("75.1", "75", soname="libicui18n.so.75")
    new = _snap_with_soname("78.3", "78", soname="libicui18n.so.78")
    supp = SuppressionList(
        [
            Suppression(
                symbol_pattern=".*", change_kind="versioned_symbol_scheme_detected"
            )
        ]
    )
    result = compare(old, new, collapse_versioned_symbols=True, suppression=supp)
    kinds = {
        (c.kind.value if hasattr(c.kind, "value") else c.kind) for c in result.changes
    }
    assert "versioned_symbol_scheme_detected" not in kinds  # advisory suppressed
    assert "soname_bump_unnecessary" not in kinds, kinds


def test_suppressed_advisory_is_attributed_to_its_matching_rule():
    # Codex review: DetectVersionedSymbolScheme used the cheaper `is_suppressed`
    # and appended the advisory straight to `ctx.suppressed` with no
    # `suppression_rule` stamp, unlike every other late-finding suppression
    # path (ApplySuppression, merge_late_findings) -- a
    # labelled rule matching this advisory left no attribution behind.
    from abicheck.policy.suppression.rules import Suppression, SuppressionList

    old = _snap_with_soname("75.1", "75", soname="libicui18n.so.75")
    new = _snap_with_soname("78.3", "78", soname="libicui18n.so.75")
    supp = SuppressionList(
        [
            Suppression(
                symbol_pattern=".*",
                change_kind="versioned_symbol_scheme_detected",
                label="icu-version-rename",
            )
        ]
    )
    result = compare(old, new, suppression=supp)
    kinds = {c.kind.value for c in result.changes}
    assert "versioned_symbol_scheme_detected" not in kinds
    suppressed_adv = next(
        c
        for c in result.suppressed_changes
        if c.kind.value == "versioned_symbol_scheme_detected"
    )
    assert suppressed_adv.suppression_rule == "icu-version-rename"


def test_no_soname_note_inferred_from_library_name_without_elf():
    # Codex P2: differently-named old/new snapshots with NO ELF metadata must not
    # manufacture a SONAME-bump/relink note from the library *name* — that name is
    # the input path, not an observed DT_SONAME (source-only / hand-authored JSON).
    old = AbiSnapshot(library="libicuuc.so.75", version="75.1")
    old.declarations.functions = [_fn(f"u_{b}_75", pt) for b, pt in _BASES.items()]
    new = AbiSnapshot(library="libicuuc.so.78", version="78.3")
    new.declarations.functions = [_fn(f"u_{b}_78", pt) for b, pt in _BASES.items()]
    adv = _versioned_advisory(compare(old, new, collapse_versioned_symbols=True))
    assert adv is not None
    assert "relink" not in adv.description and "SONAME" not in adv.description


def test_compare_request_collapse_versioned_symbols_field_reaches_the_diff(tmp_path):
    """One-comparison-product Phase 4 commit 2: ``CompareRequest`` gained a
    ``collapse_versioned_symbols`` field (absorbed from ``ScanRequest``,
    which already reached this same ``compare()`` parameter). Proves the
    field is not just resolved into a request nobody reads -- it actually
    changes the classified verdict, through the real
    ``classify_compare_pair`` chokepoint every ``CompareRequest`` consumer
    shares (mirrors ``test_typed_api_gate_options.py``'s regression-class
    pattern: assert the decision changes, not only that the field exists)."""
    from abicheck.serialization import snapshot_to_json
    from abicheck.service import CompareRequest, InputSpec
    from abicheck.service_compare_evidence import SideEvidence
    from abicheck.workflows.compare.execute import classify_compare_pair
    from abicheck.workflows.compare_classify import ResolvedComparePair

    old, new = _snap("75.1", "75"), _snap("78.3", "78")
    old_p, new_p = tmp_path / "old.json", tmp_path / "new.json"
    old_p.write_text(snapshot_to_json(old), encoding="utf-8")
    new_p.write_text(snapshot_to_json(new), encoding="utf-8")

    request_default = CompareRequest(
        old=InputSpec(path=old_p), new=InputSpec(path=new_p)
    )
    request_collapsed = request_default.replace(collapse_versioned_symbols=True)
    evidence = SideEvidence(
        headers=[], compile=None, collect_mode="off", dump_manifest=None
    )
    pair = ResolvedComparePair(
        old=old,
        new=new,
        old_fmt=None,
        new_fmt=None,
        old_evidence=evidence,
        new_evidence=evidence,
    )

    default_result = classify_compare_pair(request_default, pair).diff
    collapsed_result = classify_compare_pair(request_collapsed, pair).diff

    assert default_result.verdict == Verdict.BREAKING
    assert collapsed_result.verdict != Verdict.BREAKING
    kinds = {c.kind.value for c in collapsed_result.changes}
    assert "versioned_symbol_scheme_detected" in kinds
    assert "func_removed" not in kinds and "func_added" not in kinds


def test_service_run_compare_shim_forwards_collapse_versioned_symbols(tmp_path):
    """Codex review, fresh evidence: ``workflows.compare.execute.run_compare()``
    -- the single Tier-2 chokepoint the directory/package release fan-out
    calls per member (retired ``cli_compare_release_pairwise._run_compare_pair`` ->
    ``service.run_compare``), not just the typed ``CompareRequest`` path the
    test above already covers -- had no ``collapse_versioned_symbols``
    parameter at all, so a ``scope.collapse_versioned_symbols: true``
    project config resolved by the release CLI had no channel to reach a
    package member's own comparison: every member silently kept the field
    at its ``False`` default and could report a version-renamed symbol as a
    removal/addition where the identical scalar comparison collapsed it.
    Exercises the real shim end to end (not ``classify_compare_pair``
    directly), proving the fix actually reaches the function the release
    fan-out calls."""
    from abicheck.serialization import snapshot_to_json
    from abicheck.workflows.compare.execute import run_compare

    old, new = _snap("75.1", "75"), _snap("78.3", "78")
    old_p, new_p = tmp_path / "old.json", tmp_path / "new.json"
    old_p.write_text(snapshot_to_json(old), encoding="utf-8")
    new_p.write_text(snapshot_to_json(new), encoding="utf-8")

    default_result = run_compare(old_p, new_p).diff
    collapsed_result = run_compare(old_p, new_p, collapse_versioned_symbols=True).diff

    assert default_result.verdict == Verdict.BREAKING
    assert collapsed_result.verdict != Verdict.BREAKING
    kinds = {c.kind.value for c in collapsed_result.changes}
    assert "versioned_symbol_scheme_detected" in kinds
    assert "func_removed" not in kinds and "func_added" not in kinds


# --- the floor counts removal pairs and rename findings together ----------


def _churn(pairs: int, renames: int) -> list:
    # Letters, not digits: the scheme key collapses every digit run.
    leaf = "abcdefgh"
    from abicheck.model.change import Change

    out: list[Change] = []
    for i in range(pairs):
        out.append(
            Change(
                kind=ChangeKind.FUNC_REMOVED_ELF_ONLY,
                symbol=f"api_v1_p{leaf[i]}",
                description="",
            )
        )
        out.append(
            Change(
                kind=ChangeKind.FUNC_ADDED, symbol=f"api_v2_p{leaf[i]}", description=""
            )
        )
    for i in range(renames):
        out.append(
            Change(
                kind=ChangeKind.FUNC_LIKELY_RENAMED,
                symbol=f"api_v1_r{leaf[i]}",
                description="",
                old_value=f"api_v1_r{leaf[i]}",
                new_value=f"api_v2_r{leaf[i]}",
            )
        )
    return out


@pytest.mark.parametrize(
    ("pairs", "renames"), [(p, r) for p in range(5) for r in range(5)]
)
def test_scheme_floor_sums_pairs_and_renames(pairs: int, renames: int) -> None:
    """-m32 found two of three v1->v2 pairs as likely renames, and the early
    gate (each count alone below the floor) dropped the scheme."""
    from abicheck.versioned_symbol_scheme import _MIN_PAIRS, analyze_versioned_scheme

    advisory, _ = analyze_versioned_scheme(_churn(pairs, renames))

    assert (advisory is not None) == (pairs + renames >= _MIN_PAIRS)
