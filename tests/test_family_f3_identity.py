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

"""Harness H3 -- environment-metamorphic identity suite (defect family F3,
``docs/contribute/plans/defect-family-harnesses.md``; extends Phase 4 of
``bug-class-regression-testing.md`` / manifest class
``identity.environment_taint``).

The transform catalogue and every oracle live in
``tests/_family_f3_catalogue.py``; this module is the matrix over it:

* string level: every registered identity probe x every path transform
  (relocation, symlinked root, root with a space, ``./``, ``..``, Windows
  separators, relative spelling), plus a negative control per cell;
* codec level: Mach-O ``_``, x86 PE cdecl/stdcall/fastcall/vectorcall,
  Itanium C1/C2/C3 and D0/D1/D2 -- join + distinctness;
* snapshot level (default lane): the production load path is the
  normalizer, oracle is ``NO_CHANGE`` + zero findings + equal identity keys
  + equal report finding ids for a real change pair;
* ``PYTHONHASHSEED`` via subprocess;
* real castxml dumps (``integration``): relocation, symlinked root,
  ``..`` header spelling, reversed header order;
* completeness: every identity-producing function in ``abicheck/`` is in
  ``COVERAGE`` (shrink-only: a stale row fails);
* seeded mutants: historical bugs monkeypatched back in must be reported.

Existing instances this catalogue generalizes (not duplicated here):
``test_identity_taint_end_to_end.py`` (fixture reused for the castxml
cells), ``test_header_graph_hash_seed_determinism.py`` (graph order under
hash seeds), ``test_finding_identity_properties.py``.
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest
from _mutmut_names import canonical_def_name

from tests import _family_f3_catalogue as cat

REPO = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------
# Known real bugs this harness found (strict xfail -- a fix flips them red).
# Currently none.
# ---------------------------------------------------------------------------

# Formerly: the comparison-only anonymous-type location strip could not
# match a checkout path containing a space (relocate_checkout_with_space
# cells), and the vectorcall decoder stripped a leading "_" that is part of
# the real name. Both are fixed; the cells now run as regular tests.
_XFAIL_STRING: dict[tuple[str, str], str] = {}
_XFAIL_PE: dict[tuple[str, str], str] = {}


def _cell(values: tuple, reasons: dict, key: tuple) -> object:
    reason = reasons.get(key)
    marks = (
        [pytest.mark.xfail(strict=True, raises=AssertionError, reason=reason)]
        if reason
        else []
    )
    return pytest.param(
        *values, marks=marks, id="-".join(str(v).rsplit(":", 1)[-1] for v in values)
    )


# ---------------------------------------------------------------------------
# must_not_change x string-level probes
# ---------------------------------------------------------------------------

_STRING_CELLS = [
    _cell((p.qualname, t.name), _XFAIL_STRING, (p.qualname, t.name))
    for p in cat.STRING_PROBES
    for t in cat.PATH_TRANSFORMS
]


@pytest.mark.parametrize(("probe_name", "transform_name"), _STRING_CELLS)
def test_identity_key_is_invariant_under_path_transform(
    probe_name: str, transform_name: str
) -> None:
    probe = cat.PROBES_BY_NAME[probe_name]
    transform = cat.TRANSFORMS_BY_NAME[transform_name]
    # Vacuity guard: the transform really changed the input spelling.
    assert transform.fn(cat.BASE_HEADER) != cat.BASE_HEADER
    assert cat.string_violations(probe, transform) == []


@pytest.mark.parametrize(
    ("probe_name", "transform_name"),
    [(p.qualname, t.name) for p in cat.STRING_PROBES for t in cat.PATH_TRANSFORMS],
)
def test_distinct_entities_stay_distinct_under_path_transform(
    probe_name: str, transform_name: str
) -> None:
    probe = cat.PROBES_BY_NAME[probe_name]
    assert cat.string_collisions(probe, cat.TRANSFORMS_BY_NAME[transform_name]) == []


@pytest.mark.parametrize(
    ("probe_name", "transform_name"),
    [(p, t.name) for p in sorted(cat._path_probes()) for t in cat.PATH_TRANSFORMS],
)
def test_declaring_path_identity_is_root_relative(
    probe_name: str, transform_name: str
) -> None:
    """Phase 3: a path reaches identity only as a ``RootRelativePath``."""
    assert cat.path_violations(probe_name, cat.TRANSFORMS_BY_NAME[transform_name]) == []


def test_path_transforms_are_all_distinct_spellings() -> None:
    spellings = {t.fn(cat.BASE_HEADER) for t in cat.PATH_TRANSFORMS}
    assert len(spellings) == len(cat.PATH_TRANSFORMS)
    assert all(t.kind == "must_not_change" and t.bugs for t in cat.PATH_TRANSFORMS)


# ---------------------------------------------------------------------------
# codec: decoration schemes
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("decoder", sorted(cat.macho_decoders()))
def test_macho_underscore_codec_joins_and_separates(decoder: str) -> None:
    assert cat.macho_violations(decoder) == []


def test_macho_encode_is_injective_over_corpus() -> None:
    names = [n for n, _p, _c in cat._macho_corpus()]
    assert len({cat.macho_encode(n) for n in names}) == len(set(names))


_PE_CELLS = [
    _cell((d, s), _XFAIL_PE, (d, s))
    for d in sorted(cat.pe_decoders())
    for s in cat.PE_SCHEMES
]


@pytest.mark.parametrize(("decoder", "scheme"), _PE_CELLS)
def test_x86_pe_decoration_codec_joins_and_separates(decoder: str, scheme: str) -> None:
    assert cat.pe_violations(decoder, scheme) == []


def test_non_x86_pe_leading_underscore_is_part_of_the_name() -> None:
    assert cat.pe_x64_collisions() == []


@pytest.mark.parametrize("scheme", ["cdecl", "stdcall", "fastcall"])
def test_the_two_pe_decoders_agree_on_x86(scheme: str) -> None:
    decs = cat.pe_decoders()
    enc = cat.PE_SCHEMES[scheme]
    for name in cat.PE_C_NAMES:
        spellings = {d(enc(name, 12)) for d in decs.values()}
        assert spellings == {name}


@pytest.mark.parametrize("decoder", sorted(cat.elf_version_decoders()))
def test_elf_version_codec_joins_and_separates(decoder: str) -> None:
    assert cat.elf_version_violations(decoder) == []


def test_itanium_ctor_dtor_variant_codec_joins_and_separates() -> None:
    assert cat.ctor_dtor_violations() == []
    all_syms = [s for fam in cat.CTOR_FAMILIES.values() for s in fam]
    assert len(all_syms) == len(set(all_syms))  # corpus sanity


def test_entity_id_constructors_keep_similar_shapes_distinct() -> None:
    assert cat.entity_id_collisions() == []


def test_graph_edges_keep_role_distinct_relations_distinct() -> None:
    assert cat.edge_role_collisions() == []


@pytest.mark.parametrize("repeat", [1, 3])
def test_redeclaration_order_and_multiplicity_preserve_symbol_counts(
    repeat: int,
) -> None:
    from abicheck.model import AbiSnapshot, Function, Variable
    from abicheck.surface_graph import compute_surface_metrics

    first = Function(name="f", mangled="_Z1fv", return_type="void")
    overload = Function(name="f", mangled="_Z1fi", return_type="void")
    variable = Variable(name="shared", mangled="shared", type="int")

    for functions in ([first, overload], [overload, *([first] * (repeat + 1))]):
        snapshot = AbiSnapshot(
            library="lib",
            version="1",
            functions=functions,
            variables=[variable] * (repeat + 1),
        )
        metrics = compute_surface_metrics(snapshot)
        assert (metrics.public_functions, metrics.public_variables) == (2, 1)
        assert metrics.exported_symbols == 3


# ---------------------------------------------------------------------------
# Snapshot level (default lane): load path + compare
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def base_pair() -> tuple:
    return cat.build_snapshot(), cat.build_snapshot(changed=True, version="2")


@pytest.mark.parametrize("transform_name", cat.SNAPSHOT_TRANSFORMS)
def test_snapshot_transform_is_no_change(base_pair: tuple, transform_name: str) -> None:
    base, _changed = base_pair
    a = cat.load(cat.snapshot_transform(base, "identity"))
    b = cat.load(cat.snapshot_transform(base, transform_name))
    result = cat.compare(a, b)
    assert result.changes == []
    assert result.verdict.name == "NO_CHANGE"
    assert cat.snapshot_identity_keys(a) == cat.snapshot_identity_keys(b)
    # Negative control: every entity keeps its own identity after the transform.
    assert len(set(cat.snapshot_identity_keys(b))) == cat.entity_count(b)


def test_evidence_digest_is_invariant_under_collection_order(base_pair: tuple) -> None:
    """``storage.digest_answers_the_wrong_question`` (ADR-062 D16): input
    order is an environment transform, so the `evidence` digest of a
    reordered snapshot equals the original's -- and a real change differs."""
    from abicheck.storage.snapshot_codec import snapshot_evidence_digest

    base, changed = base_pair
    a = cat.load(cat.snapshot_transform(base, "identity"))
    b = cat.load(cat.snapshot_transform(base, "reverse_collection_order"))
    assert cat.compare(a, b).changes == []
    assert snapshot_evidence_digest(a) == snapshot_evidence_digest(b)
    assert snapshot_evidence_digest(a) != snapshot_evidence_digest(
        cat.load(cat.snapshot_transform(changed, "identity"))
    )


@pytest.mark.parametrize("transform_name", cat.SNAPSHOT_TRANSFORMS)
def test_report_finding_ids_are_invariant(
    base_pair: tuple, transform_name: str
) -> None:
    base, changed = base_pair
    ref = cat.compare(
        cat.load(cat.snapshot_transform(base, "identity")),
        cat.load(cat.snapshot_transform(changed, "identity")),
    )
    got = cat.compare(
        cat.load(cat.snapshot_transform(base, transform_name)),
        cat.load(cat.snapshot_transform(changed, transform_name)),
    )
    ref_ids, got_ids = cat.finding_ids(ref), cat.finding_ids(got)
    assert ref_ids, "vacuity guard: the change pair must produce findings"
    assert sorted(got_ids) == sorted(ref_ids)
    if transform_name != "reverse_collection_order":
        # A pure spelling change must not even reorder emission. (Emission
        # order under reversed *input* order is not asserted: reports sort.)
        assert got_ids == ref_ids


def _order_violations(runs: int = 4) -> list[str]:
    base, changed = cat.build_snapshot(), cat.build_snapshot(changed=True, version="2")
    seqs = []
    for _ in range(runs):
        result = cat.compare(
            cat.load(cat.snapshot_transform(base, "identity")),
            cat.load(cat.snapshot_transform(changed, "identity")),
        )
        seqs.append(cat.finding_ids(result))
    return [f"run {i}: {s}" for i, s in enumerate(seqs) if s != seqs[0]]


def test_emitted_finding_order_is_repeatable() -> None:
    assert _order_violations() == []


# ---------------------------------------------------------------------------
# PYTHONHASHSEED (subprocess)
# ---------------------------------------------------------------------------


def _fingerprint_under_seed(seed: str) -> str:
    env = {**os.environ, "PYTHONHASHSEED": seed}
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "from tests._family_f3_catalogue import hashseed_fingerprint as f; print(f())",
        ],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    return proc.stdout.strip()


def test_identity_fingerprint_is_hash_seed_independent() -> None:
    prints = {seed: _fingerprint_under_seed(seed) for seed in ("0", "1", "4242")}
    assert all(prints.values())
    assert '"finding_ids": []' not in prints["0"]  # vacuity guard
    assert len(set(prints.values())) == 1, prints


# ---------------------------------------------------------------------------
# Real castxml dumps (integration)
# ---------------------------------------------------------------------------

_CASTXML_FALLBACK = Path(
    "/root/.cache/abicheck-castxml-conda/castxml=0.7.0=hde8d07d_0-pinset1/bin"
)

# Includes what it uses, like a real header: the reversed-order test parses
# ``[extra, api]`` for real. It used to depend on ``lib::`` from whatever came
# first in the aggregate, and passed only because the header-AST cache key was
# blind to header order and served the ``[api, extra]`` parse instead.
_EXTRA_HEADER = """
#pragma once
#include "api.h"
namespace other {
struct Point { int v; };
int add(int a, int b) noexcept;
int add(double a, double b) noexcept;
inline int uses_other_guard() { lib::Guard g([]() { return 17; }); return g.run(); }
}
"""
_EXTRA_SOURCE = """
#include "api.h"
#include "extra.h"
namespace other {
int add(int a, int b) noexcept { return a - b; }
int add(double a, double b) noexcept { return int(a - b); }
int touch_other() { return uses_other_guard(); }
}
"""


def _require_castxml(monkeypatch: pytest.MonkeyPatch) -> None:
    if not sys.platform.startswith("linux"):
        pytest.skip("real g++ ELF dump is Linux-scoped")
    if shutil.which("castxml") is None and (_CASTXML_FALLBACK / "castxml").exists():
        monkeypatch.setenv(
            "PATH", f"{_CASTXML_FALLBACK}{os.pathsep}{os.environ['PATH']}"
        )
    if shutil.which("castxml") is None or shutil.which("g++") is None:
        pytest.skip("castxml and g++ are required")


def _build_tree(root: Path) -> tuple[Path, Path, Path]:
    from tests.test_identity_taint_end_to_end import _HEADER, _SOURCE

    root.mkdir(parents=True, exist_ok=True)
    (root / "api.h").write_text(_HEADER)
    (root / "extra.h").write_text(_EXTRA_HEADER)
    (root / "api.cpp").write_text(_SOURCE)
    (root / "extra.cpp").write_text(_EXTRA_SOURCE)
    so = root / "libapi.so"
    subprocess.run(
        [
            "g++",
            "-shared",
            "-fPIC",
            "-o",
            str(so),
            str(root / "api.cpp"),
            str(root / "extra.cpp"),
            f"-I{root}",
        ],
        check=True,
        capture_output=True,
    )
    return so, root / "api.h", root / "extra.h"


def _dump(so: Path, headers: list[Path]):
    from abicheck.dumper import dump

    return dump(so, headers, header_backend="castxml", public_headers=headers)


def _assert_same_identity(a, b) -> None:
    from abicheck.checker import Verdict, compare

    ids_a = Counter(f.entity_id for f in a.declarations.functions)
    ids_b = Counter(f.entity_id for f in b.declarations.functions)
    assert ids_a == ids_b
    # Negative control: overloads, same-leaf-other-namespace and the three
    # distinct lambda closures stay distinct entities.
    assert all(n == 1 for n in ids_b.values()), [k for k, n in ids_b.items() if n > 1]
    assert sorted(t.name for t in a.declarations.types) == sorted(
        t.name for t in b.declarations.types
    )
    assert sum("(lambda" in t.name for t in b.declarations.types) >= 2
    result = compare(a, b, cross_source_checks=False)
    assert result.changes == []
    assert result.verdict is Verdict.NO_CHANGE


@pytest.fixture
def castxml_base(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    _require_castxml(monkeypatch)
    so, api, extra = _build_tree(tmp_path / "checkout_a")
    return so, api, extra, _dump(so, [api, extra])


@pytest.mark.integration
def test_castxml_relocated_checkout_is_no_change(castxml_base, tmp_path: Path) -> None:
    *_ignored, base = castxml_base
    so, api, extra = _build_tree(tmp_path / "an/unrelated/deeper/checkout_b")
    _assert_same_identity(base, _dump(so, [api, extra]))


@pytest.mark.integration
def test_castxml_symlinked_root_is_no_change(castxml_base, tmp_path: Path) -> None:
    so, api, extra, base = castxml_base
    link = tmp_path / "link_to_checkout"
    link.symlink_to(api.parent, target_is_directory=True)
    _assert_same_identity(
        base, _dump(link / so.name, [link / "api.h", link / "extra.h"])
    )


@pytest.mark.integration
def test_castxml_redundant_path_segments_are_no_change(castxml_base) -> None:
    so, api, extra, base = castxml_base
    d = api.parent
    dotted = [d / "." / "api.h", d / ".." / d.name / "extra.h"]
    _assert_same_identity(base, _dump(d / ".." / d.name / so.name, dotted))


@pytest.mark.integration
def test_castxml_reversed_header_order_keeps_identity_and_is_comparable_on_proof(
    castxml_base,
) -> None:
    """Header *order* is part of the parse context, so a reorder is proven
    before it is compared (ADR-082). Here ``extra.h`` includes ``api.h`` itself,
    so both orders extract the same declarations: the dump proves the canonical
    order on both sides and the reorder is comparable. Entity identity must not
    change under the reorder, and the comparison must not manufacture a finding."""
    from abicheck.checker import compare

    so, api, extra, base = castxml_base
    reordered = _dump(so, [extra, api])
    ids_a = Counter(f.entity_id for f in base.declarations.functions)
    ids_b = Counter(f.entity_id for f in reordered.declarations.functions)
    assert ids_a == ids_b
    assert all(n == 1 for n in ids_b.values())
    assert base.contract.header_canonical is not None
    assert base.contract.header_canonical == reordered.contract.header_canonical
    compare(base, reordered, cross_source_checks=False)


# ---------------------------------------------------------------------------
# Unparseable-header attribution is independent of the aggregate's layout
# (bug class extract.aggregate_layout_header_attribution)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("bad", range(4))
@pytest.mark.parametrize("order_seed", range(3))
def test_unparseable_header_is_named_by_file_not_aggregate_line(
    tmp_path: Path, bad: int, order_seed: int
) -> None:
    """Which header failed is a fact about the header, not about where the
    aggregate happened to place it: built with the real castxml aggregate
    writer (whose leading preamble include is what broke line arithmetic),
    the failing header is named under every header order.

    Oracle: the header the stderr's chain passes through, read from the
    aggregate's own text -- not the attribution's index arithmetic.
    """
    import random

    from abicheck.extract.castxml_header_compat import write_castxml_aggregate

    # The public wrapper was removed as dead code (#1469); the failing set is
    # the first half of the one scanner the fallback itself calls.
    from abicheck.extract.unparseable_header_fallback import _scan_diagnostics

    names = [tmp_path / f"h{i}.h" for i in range(4)]
    for h in names:
        h.write_text("#pragma once\n")
    order = list(names)
    random.Random(order_seed).shuffle(order)
    agg = write_castxml_aggregate(order, ".h")
    try:
        lines = agg.read_text().splitlines()
        target = names[bad].resolve()
        agg_line = next(n for n, text in enumerate(lines, 1) if f'"{target}"' in text)
        stderr = (
            f"In file included from {agg}:{agg_line}:\n"
            f'{target}:2:2: error: "Unsupported compiler"\n'
        )
        assert _scan_diagnostics(stderr, order)[0] == {order.index(names[bad])}
    finally:
        shutil.rmtree(agg.parent, ignore_errors=True)


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("castxml") is None, reason="needs castxml")
@pytest.mark.parametrize("bad_first", [True, False])
def test_castxml_unparseable_header_fallback_names_the_bad_header(
    tmp_path: Path, bad_first: bool
) -> None:
    """A real castxml dump drops exactly the unparseable header, wherever it
    sits in the header list."""
    from abicheck.dumper import dump
    from abicheck.model.header_exclusion_record import (
        excluded_headers_from_toolchain,
    )

    inc = tmp_path / "include"
    inc.mkdir()
    good = inc / "good.h"
    bad = inc / "bad.h"
    good.write_text("#pragma once\nint good_fn(int);\n")
    bad.write_text('#pragma once\n#error "Unsupported compiler"\nint bad_fn(void);\n')
    src = tmp_path / "lib.c"
    src.write_text("int good_fn(int x){return x;}\nint bad_fn(void){return 0;}\n")
    lib = tmp_path / "libx.so"
    subprocess.run(["gcc", "-shared", "-fPIC", "-o", str(lib), str(src)], check=True)
    headers = [bad, good] if bad_first else [good, bad]
    snap = dump(lib, headers, [inc], lang="c", header_backend="castxml")
    assert "good_fn" in {f.name for f in snap.declarations.functions}
    excluded = excluded_headers_from_toolchain(snap.ast_toolchain)
    assert [Path(p).name for p in excluded] == ["bad.h"]


# ---------------------------------------------------------------------------
# Completeness: every identity-producing function has a coverage row
# ---------------------------------------------------------------------------

_IDENTITY_NAME_RE = re.compile(
    r"^(entity_id_for_\w+|resolve_\w*identity|[a-z]\w*_identity|[a-z]\w*decoration\w*|"
    r"checkout_stable_spelling|strip_anonymous_type_location|canonicalize_type_name|signature_key)$"
)

#: Codec decoders registered by the catalogue whose names the regex above
#: cannot see.
_EXTRA_REGISTERED = {
    "abicheck.extract.export_symbol_identity:msvc_export_function",
    "abicheck.model.special_member_identity:special_member_variant_aliases",
    "abicheck.model.name_decoration.macho_underscore:decode_itanium",
    "abicheck.model.name_decoration.pe_x86:decode_c_name",
    "abicheck.model.name_decoration.elf_version:unversioned_name",
    "abicheck.model.symbol_leaf:symbol_leaf_identifier",
    # Not named *identity*, but its result keys the "classified under
    # different ownership rules" comparability check (#1492).
    "abicheck.extract.ownership_stamp:recorded_rules",
}

_U = "UNCOVERED: "
COVERAGE: dict[str, str] = {
    # -- exercised --------------------------------------------------------
    "abicheck.storage.wire_extensions:refuse_blocked_identity": "a blocked provenance section in a single file and in a directory package, both causes (tests/test_package_section_version_blocks_section.py)",
    "abicheck.workflows.release_member_pairing:path_identity": "stored spelling x direction against a hand-written key table (tests/test_release_member_identity.py)",
    "abicheck.workflows.release_member_pairing:snapshot_identity": "BundleFacts documents keyed by file name vs live name (tests/test_release_member_identity.py)",
    "abicheck.workflows.release_member_pairing:pair_path_maps_by_identity": "every OLD x NEW storage form against the live/live run (tests/test_release_member_identity_integration.py)",
    "abicheck.workflows.release_member_pairing:facts_paired_by_identity": "stored/stored pairing and the never-moves rule (tests/test_release_member_identity.py)",
    "abicheck.extract.binary_identity:stamp_binary_identity": "symlink x rename transforms (test_snapshot_hit_binary_identity)",
    "abicheck.name_classification:strip_anonymous_type_location": "string probe x path transforms",
    "abicheck.model.owner_recovery:is_mangled_identity": "moved verbatim from contract_evaluation; exercised by tests/test_contract_replay.py (mangled type-level symbols)",
    "abicheck.name_classification:canonicalize_type_name": "string probe x path transforms",
    "abicheck.model.graph_identity:checkout_stable_spelling": "string probe x path transforms",
    "abicheck.model.graph_identity:closure_location_free_identity": "string probe x path transforms",
    "abicheck.model.graph_identity:decl_node_identity": "inverse of _decl_node_id over sibling node kinds (tests/test_template_export_loss_declaration_presence_unit.py)",
    "abicheck.model.graph_identity:closure_discriminator_free_identity": "string probe x path transforms; tests/test_closure_respelling.py property tests",
    "abicheck.model.graph_entity_identity:signature_key": "string probe x path transforms; mutant M1",
    "abicheck.model.graph_entity_identity:type_identity": "string probe x path transforms",
    "abicheck.model.graph_entity_identity:unresolved_identity": "string probe x path transforms",
    "abicheck.model.graph_entity_identity:declaration_identity": "string probe + Mach-O codec; mutant M2",
    "abicheck.model.name_decoration.pe_x86:decode_c_name": "x86 PE codec; mutant M5",
    "abicheck.model.export_index:pe_decoration_aliases": "x86 PE codec (the join's alias table)",
    "abicheck.model.name_decoration.elf_version:unversioned_name": "ELF version codec",
    "abicheck.model.symbol_leaf:symbol_leaf_identifier": "ELF version codec",
    "abicheck.compare.elf_capture_identity:both_captured_elf_identity": "G23 ELF capture gate (tests/test_g23_elf_facts.py legacy-baseline cases)",
    "abicheck.model.source_graph:function_decl_identity": "string probe x path transforms",
    "abicheck.model.name_decoration.macho_underscore:decode_itanium": "Mach-O codec; mutant M2",
    "abicheck.model.name_decoration.macho_underscore:strip_darwin_itanium_decoration": "Mach-O codec",
    "abicheck.extract.export_symbol_identity:msvc_export_function": "x86 PE codec",
    "abicheck.model.special_member_identity:special_member_variant_aliases": "ctor/dtor codec; mutant M6",
    "abicheck.compare.function_lifecycle:paired_identity": "every pair of identities (tests/test_function_lifecycle_cutover.py)",
    "abicheck.compare.finding_identity.declaration_identity:resolve_function_identity": "string probe + snapshot level",
    "abicheck.compare.finding_identity.declaration_identity:resolve_variable_identity": "snapshot level identity keys",
    "abicheck.compare.finding_identity.change_identity:resolve_change_identity": "snapshot level report finding ids (via report_canonical_finding_id); path probe",
    "abicheck.report.json_sections:add_check_identity": "JSON report check_identity block (tests/test_report_schema.py)",
    "abicheck.model.identity:entity_id_for_function": "negative control + castxml dumps; mutant M4",
    "abicheck.model.identity:entity_id_for_variable": "negative control",
    "abicheck.model.identity:entity_id_for_type": "negative control",
    "abicheck.model.identity:entity_id_for_enum": "negative control",
    "abicheck.model.identity:entity_id_for_typedef": "negative control",
    "abicheck.model.identity:entity_id_for_constant": "negative control",
    # -- path probes (Phase 3: identity takes a RootRelativePath) ---------
    "abicheck.model.entity_identity:source_relative_identity": "path probe x path transforms",
    "abicheck.model.entity_identity:resolve_canonical_identity": "path probe (graph def_file) x path transforms",
    "abicheck.compare.finding_identity.declaration_identity:resolve_symbol_identity": "path probe x path transforms",
    "abicheck.workflows.aggregate.reconcile:resolve_report_change_identity": "path probe (report entry) x path transforms",
    # -- environment cells (tests/test_family_f3_identity_cells.py) -------
    "abicheck.model.identity_tiers:snapshot_local_identity": "cell: decoded spelling joins",
    "abicheck.model.extraction_scope:extraction_scope_identity": "cell: rule order / rule set",
    "abicheck.model.extraction_scope:snapshot_scope_identity": "cell: rule order / rule set",
    "abicheck.model.header_exclusion_record:canonical_exclusion_identity": "cell: order / duplicates",
    "abicheck.model.header_exclusion_record:comparison_exclusion_identity": "cell: sides",
    "abicheck.model.header_exclusion_record:release_exclusion_identity": "cell: member order",
    "abicheck.policy.rule_identity:rule_identity": "cell: prose / separator forgery",
    "abicheck.extract.ownership_stamp:recorded_rules": "cell: tree relocation / symlinked root / space in path",
    "abicheck.workflows.evaluation_identities:builtin_policy_identity": "cell: PYTHONHASHSEED",
    "abicheck.workflows.evaluation_identities:severity_preset_identity": "cell: PYTHONHASHSEED / alias",
    "abicheck.frontends.action.library_selection:read_elf_identity": "cell: path with space / symlinked root",
    "abicheck.workflows.release_public_surface:build_side_identity": "cell: ./ .. symlinked root",
    "abicheck.bundle:stored_capture_identity": "cell: relocated package",
    "abicheck.workflows.aggregate.reconcile:resolve_cross_abi_identity": "cell: Itanium / Mach-O / MSVC spelling",
    "abicheck.compare.template_surface:alias_identity": "cell: signature / ABI tag",
    "abicheck.compare.template_surface:cpo_identity": "cell: function vs variable",
    "abicheck.buildsource.source_diff_declarations:by_identity": "cell: declaration order, checkout relocation and distinct overloads",
}


def _enumerate_identity_functions() -> set[str]:
    found = set()
    for path in sorted((REPO / "abicheck").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        module = ".".join(path.relative_to(REPO).with_suffix("").parts)
        for node in tree.body:
            name = (
                canonical_def_name(node.name)
                if isinstance(node, ast.FunctionDef)
                else None
            )
            if name is not None and _IDENTITY_NAME_RE.match(name):
                found.add(f"{module}:{name}")
    return found


def test_every_identity_function_has_a_coverage_row() -> None:
    enumerated = _enumerate_identity_functions() | _EXTRA_REGISTERED
    missing = sorted(enumerated - COVERAGE.keys())
    stale = sorted(COVERAGE.keys() - enumerated)
    assert missing == [], (
        f"add a COVERAGE row (exercised-by or UNCOVERED: reason): {missing}"
    )
    assert stale == [], f"stale COVERAGE rows (function gone/renamed): {stale}"


def test_covered_rows_are_really_registered_in_the_catalogue() -> None:
    registered = (
        set(cat.PROBES_BY_NAME)
        | set(cat.macho_decoders())
        | set(cat.pe_decoders())
        | set(cat.elf_version_decoders())
        | set(cat._path_probes())
        | set(cat.ENVIRONMENT_CELLS)
        | {
            # Exercised by the symlink and rename cells in
            # tests/test_snapshot_hit_binary_identity.py, not a catalogue transform.
            "abicheck.extract.binary_identity:stamp_binary_identity",
            "abicheck.model.special_member_identity:special_member_variant_aliases",
            # The mangled-spelling predicate contract_replay's type-level branch
            # reads; exercised by tests/test_contract_replay.py.
            "abicheck.model.owner_recovery:is_mangled_identity",
            "abicheck.compare.finding_identity.declaration_identity:resolve_variable_identity",
            "abicheck.compare.finding_identity.change_identity:resolve_change_identity",
            # Exercised by the JSON report check_identity assertions in
            # tests/test_report_schema.py, not a catalogue transform.
            "abicheck.report.json_sections:add_check_identity",
            # A capture-state gate, not a catalogue transform: exercised by the
            # G23 ELF legacy-baseline cases in tests/test_g23_elf_facts.py.
            "abicheck.compare.elf_capture_identity:both_captured_elf_identity",
            # Chooses between the identities of a matched pair: every
            # combination is in tests/test_function_lifecycle_cutover.py.
            "abicheck.compare.function_lifecycle:paired_identity",
            # Decodes abicheck's own decl:// node id; its round trip against
            # _decl_node_id is in tests/test_template_export_loss_declaration_presence_unit.py.
            "abicheck.model.graph_identity:decl_node_identity",
            # Release member pairing by recorded library: exercised by
            # tests/test_release_member_identity.py and its integration twin.
            "abicheck.workflows.release_member_pairing:path_identity",
            "abicheck.workflows.release_member_pairing:snapshot_identity",
            "abicheck.workflows.release_member_pairing:pair_path_maps_by_identity",
            "abicheck.workflows.release_member_pairing:facts_paired_by_identity",
            "abicheck.storage.wire_extensions:refuse_blocked_identity",
        }
        | {
            f"abicheck.model.identity:entity_id_for_{k}"
            for k in ("function", "variable", "type", "enum", "typedef", "constant")
        }
    )
    covered = {k for k, v in COVERAGE.items() if not v.startswith(_U)}
    assert covered == registered
    # Design-hardening Phase 3 exit: no identity function is left uncovered.
    assert [k for k, v in COVERAGE.items() if v.startswith(_U)] == []


# ---------------------------------------------------------------------------
# Seeded-mutant self-check: historical bugs put back must be reported
# ---------------------------------------------------------------------------


def test_mutant_m1_checkout_path_in_signature_key_is_caught(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pre-#1355/#1383: the raw ``(lambda at /abs/...)`` spelling hashed."""
    probe = cat.PROBES_BY_NAME["abicheck.model.graph_entity_identity:signature_key"]
    relocate = cat.TRANSFORMS_BY_NAME["relocate_checkout"]
    assert cat.string_violations(probe, relocate) == []
    monkeypatch.setattr(cat.gei_mod, "checkout_stable_spelling", lambda s: s)
    assert cat.string_violations(probe, relocate) != []


def test_mutant_m2_dropped_macho_underscore_strip_is_caught(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pre-#1140/#1156: Mach-O ``__Z`` never normalized."""
    dec = "abicheck.model.graph_entity_identity:declaration_identity"
    monkeypatch.setattr(cat.macho_codec, "decode_itanium", lambda s: s)
    assert any(v.startswith("join:") for v in cat.macho_violations(dec))


def test_mutant_m3_hash_order_dependent_emission_is_caught(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1359's shape: output order following per-process hash/set order."""
    real = cat.checker_mod.compare
    calls = iter(range(100))

    def salted(*args, **kwargs):
        result = real(*args, **kwargs)
        salt = next(calls)
        result.changes.sort(key=lambda c: hash((salt, str(c.symbol), c.kind.value)))
        return result

    monkeypatch.setattr(cat.checker_mod, "compare", salted)
    assert _order_violations(runs=6) != []


def test_mutant_m4_overload_collapse_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    """#1148-#1155's shape: an identity key missing its discriminator."""
    real = cat.ident_mod.entity_id_for_function
    monkeypatch.setattr(
        cat.ident_mod,
        "entity_id_for_function",
        lambda scope, leaf, **_kw: real(scope, leaf, is_extern_c=True),
    )
    assert any("overloads" in v for v in cat.entity_id_collisions())


def test_mutant_m5_stdcall_decoration_not_decoded_is_caught(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pre-#1367: x86 ``_f@N`` left decorated."""
    monkeypatch.setattr(cat.pe_codec, "_STDCALL_RE", re.compile(r"(?!x)x"))
    for decoder in cat.pe_decoders():
        assert cat.pe_violations(decoder, "stdcall") != [], decoder


def test_mutant_m6_missing_ctor_variant_is_caught(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pre-#1370: a ctor variant (C3) not joined to its family."""
    from abicheck.model.name_decoration import itanium_structors

    monkeypatch.setattr(itanium_structors, "CTOR_VARIANTS", ("C1", "C2"))
    assert cat.ctor_dtor_violations() != []


def test_mutant_m7_checkout_prefix_kept_in_path_identity_is_caught(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Phase 3: the root-relative anchor lost, so a declaring path keeps its
    checkout prefix (the shape every F3 path fix had to close)."""
    import abicheck.model.root_relative_path as rrp

    monkeypatch.setattr(rrp, "PROJECT_LAYOUT_MARKERS", frozenset())
    relocate = cat.TRANSFORMS_BY_NAME["relocate_checkout"]
    assert any(cat.path_violations(p, relocate) for p in cat._path_probes())


def _builtin_pair_reconciles() -> bool:
    """Whether ``float _Complex`` -> ``double _Complex`` at one structural
    position reconciles as a rename. The oracle is the two spellings, not the
    candidate predicate under test."""
    from abicheck.buildsource.graph_reconcile import reconcile_added_removed
    from abicheck.buildsource.source_graph import (
        GraphEdge,
        GraphNode,
        SourceGraphSummary,
    )

    def holder_graph(child: GraphNode) -> SourceGraphSummary:
        parent = GraphNode(id="type://holder", kind="record_type", label="holder")
        g = SourceGraphSummary()
        g.add_node(parent)
        g.add_node(child)
        g.add_edge(
            GraphEdge(
                src=parent.id,
                dst=child.id,
                kind="TYPE_HAS_FIELD_TYPE",
                attrs={"role": "field"},
            )
        )
        return g.finalize()

    old = GraphNode(
        id="type://float _Complex", kind="record_type", label="float _Complex"
    )
    new = GraphNode(
        id="type://double _Complex", kind="record_type", label="double _Complex"
    )
    result = reconcile_added_removed([old], [new], holder_graph(old), holder_graph(new))
    return bool(result.reconciled)


def test_mutant_m8_builtin_type_as_rename_candidate_is_caught(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pre-fix: any record_type node was a rename candidate, so a builtin
    parameter's size change (8 -> 16 bytes) reconciled as the same declaration,
    renamed. Distinct entities stay distinct: a fundamental type is not one."""
    from abicheck.buildsource import graph_reconcile_candidates as candidates

    assert not _builtin_pair_reconciles()
    monkeypatch.setattr(
        candidates,
        "is_reconcilable_candidate",
        lambda node: node.kind in candidates.RECONCILABLE_KINDS,
    )
    assert _builtin_pair_reconciles()


def test_parameter_template_args_do_not_join_a_template_family() -> None:
    """Distinct entities stay distinct: a non-template function whose parameter
    type is a class template is not a member of a function-template family,
    and a real family member keeps its finding. The oracle is the hand-written
    Itanium spelling, not the detector's own name helper."""
    from abicheck.checker_policy import ChangeKind
    from abicheck.diff_templates import detect_missing_instantiations
    from abicheck.model import AbiSnapshot, Function

    def fn(name: str, mangled: str) -> Function:
        return Function(name=name, mangled=mangled, return_type="void", params=[])

    # _Z5scale3vecIf3abiILi8E2t8EEf: lib::scale(vec<float, abi<8, t8>>, float)
    # _Z3getIdET_S0_: get<double>
    old = AbiSnapshot(
        library="lib",
        version="1.0",
        functions=[
            fn("scale", "_Z5scale3vecIf3abiILi8E2t8EEf"),
            fn("get<int>", "_Z3getIiET_S0_"),
            fn("get<double>", "_Z3getIdET_S0_"),
        ],
    )
    new = AbiSnapshot(
        library="lib",
        version="1.0",
        functions=[
            fn("scale", "_Z5scale3vecIf3abiILi16E3t16EEf"),
            fn("get<int>", "_Z3getIiET_S0_"),
        ],
    )
    findings = detect_missing_instantiations(old, new)
    assert [f.symbol for f in findings] == ["_Z3getIdET_S0_"]
    assert all(f.kind == ChangeKind.INSTANTIATION_MISSING_FROM_BINARY for f in findings)


# -- header declaration identity (identity.header_declaration_retype_read_as_removal) --


@pytest.mark.parametrize(
    ("old_header", "new_header", "new_spelling", "same_declaration"),
    [
        # Relocated checkout, same header: one declaration.
        ("/a/v1/include/api.h", "/b/build/v2/include/api.h", "V", True),
        ("C:\\src\\v1\\api.h", "/home/ci/v2/api.h", "V", True),
        # Another header: another declaration.
        ("/a/v1/include/api.h", "/a/v2/include/other.h", "V", False),
        # Another written signature of the one lib::scale in the same header,
        # naming only types the old release declares: the function rewritten.
        ("/a/v1/include/api.h", "/a/v2/include/api.h", "W", True),
    ],
)
def test_header_declaration_identity_survives_relocation_not_a_new_signature(
    old_header: str, new_header: str, new_spelling: str, same_declaration: bool
) -> None:
    """A header declaration's identity is its declared name and declaring
    header, invariant under where the tree was checked out; with one
    function by that name, a rewritten written signature is the same
    function too. Oracle: the scenario says whether the declaration is the
    same; a same declaration is one parameter change, any other pair stays a
    removal and an addition."""
    from abicheck.checker_policy import ChangeKind
    from abicheck.compare.parameter_replacement import pair_parameter_replacements
    from abicheck.demangle import demangle
    from abicheck.diff_helpers import make_change
    from abicheck.model import AbiSnapshot, Function, Param

    # Only a pair reads demangled parameter text; the unpaired cases do not.
    if (
        same_declaration
        and demangle("_ZN3lib5scaleEi") is None
        and shutil.which("c++filt") is None
    ):
        pytest.skip("same-declaration pairing needs cxxfilt or c++filt")

    # _ZN3lib5scaleEi / _ZN3lib5scaleEl: lib::scale(int) / lib::scale(long)
    def snap(mangled: str, spelling: str, header: str, target: str) -> AbiSnapshot:
        fn = Function(
            name="scale",
            mangled=mangled,
            return_type="void",
            params=[Param(name="v", type=spelling)],
            source_location=f"{header}:7",
        )
        return AbiSnapshot(
            library="lib",
            version="1.0",
            functions=[fn],
            typedefs_qualified={"lib::V": target, "lib::W": target},
            from_headers=True,
        )

    old = snap("_ZN3lib5scaleEi", "V", old_header, "int")
    new = snap("_ZN3lib5scaleEl", new_spelling, new_header, "long")
    changes = [
        make_change(
            ChangeKind.FUNC_REMOVED,
            symbol="_ZN3lib5scaleEi",
            name="scale",
            description="r",
        ),
        make_change(
            ChangeKind.FUNC_ADDED,
            symbol="_ZN3lib5scaleEl",
            new="scale",
            description="a",
        ),
    ]
    kinds = [c.kind for c in pair_parameter_replacements(changes, old, new)]
    if same_declaration:
        assert kinds == [ChangeKind.FUNC_PARAMS_CHANGED]
    else:
        assert kinds == [ChangeKind.FUNC_REMOVED, ChangeKind.FUNC_ADDED]


# -- type-index identity (bug class identity.type_index_bare_name_collision) --


@pytest.mark.parametrize(
    "scopes",
    [
        ("a", "b", "c"),
        ("a", "a::inner", "Holder"),
        ("x::y", "x", "z::y"),
    ],
)
def test_type_index_keys_on_qualified_identity_not_bare_spelling(
    scopes: tuple[str, ...],
) -> None:
    """Header records carry a bare ``name`` and their scope in
    ``qualified_name``; one bare name in several scopes is several types.
    Oracle: the scope each record was declared in."""
    from abicheck.model import AbiSnapshot
    from abicheck.model.entities import RecordType

    recs = [
        RecordType(name="Parameter", kind="struct", qualified_name=f"{s}::Parameter")
        for s in scopes
    ]
    snap = AbiSnapshot(library="l.so", version="1", types=recs)
    for scope, rec in zip(scopes, recs, strict=True):
        assert snap.type_by_name(f"{scope}::Parameter") is rec
    assert snap.type_by_name("Parameter") is None


# -- duplicate declarations (bug class identity.benign_duplicate_declaration_key) --


def test_castxml_duplicate_collapse_is_order_invariant_and_keeps_distinct() -> None:
    """One entity declared twice in a system header (glibc's cv overloads under
    one asm name) collapses to one key whatever the declaration order; a
    same-key pair with a different parameter type is two entities and both
    survive. Oracle: the hand-written entity count per key."""
    import itertools
    from xml.etree.ElementTree import Element

    from abicheck.extract.headers.castxml.duplicate_declarations import (
        collapse_benign_duplicates,
    )
    from abicheck.model import Function, Param

    def fn(mangled: str, ret: str, param: str) -> Function:
        return Function(
            name=mangled,
            mangled=mangled,
            return_type=ret,
            params=[Param(name="p", type=param)],
        )

    funcs = [
        fn("strchr", "char*", "char*"),
        fn("strchr", "const char*", "const char*"),
        fn("lookup", "int", "int"),
        fn("lookup", "int", "long"),
    ]
    for perm in itertools.permutations(funcs):
        parsed = [(Element("Function"), f) for f in perm]
        keys = Counter(
            f.mangled for f in collapse_benign_duplicates(parsed, lambda _: True)
        )
        assert keys == {"strchr": 1, "lookup": 2}


@pytest.mark.parametrize("delta", [8, 0x40, 0x1000, 0x123458])
def test_vtt_entry_identity_survives_a_relink_and_separates_targets(
    delta: int,
) -> None:
    """Bug class ``extraction.vtt_entry_target_reduced_to_size``: a VTT
    entry's identity is the table it points into and the address-point
    offset, never the address. Moving every table by *delta* keeps each
    identity; two different address points stay two identities. Oracle:
    the hand-placed table layout."""
    from abicheck.extract.elf_vtt_entries import _CoverIndex, _target
    from abicheck.model.elf_facts import VttEntryTarget

    layout = {
        "_ZTV1D": (0x4B58, 96),
        "_ZTC1D0_1L": (0x4BF0, 64),
        "_ZTV1V": (0x4CC0, 24),
    }
    points = [("_ZTV1D", 24), ("_ZTC1D0_1L", 24), ("_ZTC1D0_1L", 56), ("_ZTV1V", 16)]
    for shift in (0, delta):
        moved = {n: (s + shift, z) for n, (s, z) in layout.items()}
        index = _CoverIndex(moved)
        got = [_target(("addr", moved[t][0] + off), moved, index) for t, off in points]
        assert got == [VttEntryTarget(t, off) for t, off in points]
        assert len(set(got)) == len(points)
