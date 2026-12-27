"""Generated ABI corpus: each semantic edit must produce its declared ground truth.

Ground truth is declared per edit operator in ``abiforge.operators`` from
the edit's meaning. The integration matrix builds every applicable
(operator, seed, compiler) cell with gcc and clang, runs ``abicheck compare``
through the public API, and asserts the expected kinds and verdict. Fast tests
check the generator itself (templates, applicability, declared kinds) without a
toolchain.

A cell that disagrees with its ground truth is a detector finding. It is not
fixed here: it is recorded in ``abiforge/known.py`` (shared with the
config matrix) as a strict xfail with the exact issue set and verdict observed,
and listed in ``docs/contribute/known-gaps.md``.
"""

from __future__ import annotations

import dataclasses
import os
import re
import shutil
import sys
from collections import Counter
from contextlib import nullcontext
from functools import cache
from pathlib import Path
from unittest.mock import patch

import pytest

from abicheck.model.change_catalog.kinds import ChangeKind
from abiforge.coverage import COVERAGE_DIR_ENV, CellRecord, make_record, write_record
from abiforge.known import KNOWN, known_mismatch
from abiforge.model.config import (
    EVIDENCE,
    HEADER_BACKENDS,
    Toolchain,
    default_config,
)
from abiforge.model.expect import issue_keys
from abiforge.model.seeds import BUILD_ROLES, SEED_BY_NAME, SEEDS
from abiforge.operators import OP_BY_NAME, OPERATORS, VERDICT_RANK, matrix
from abiforge.run.harness import (
    COMPILERS,
    BaselineCache,
    _as_config,
    abicheck_judgement,
    build,
    label_toolchain,
    run_operator,
)
from abiforge.run.toolchains import (
    capability_gap,
    driver_width,
    elf_link_unavailable,
    header_backend_unavailable,
)
from tests.pytest_sparse_matrix import covering_subset, enabled as sparse_matrix_enabled


def _applies_at_default(op, seed) -> bool:
    """The operator is meaningful under the base PR's fixed config (C17/C++17, -O0, headers).

    Feature-gated operators (C++20, C23) and rebuilds that need another config
    run in the config matrix (``test_abi_edit_corpus_matrix.py``) instead.
    """
    placeholder = Toolchain("gcc", 0, "gcc", "g++")
    return op.requires(default_config(seed.lang, placeholder)) is None


def default_matrix():
    return tuple((op, seed) for op, seed in matrix() if _applies_at_default(op, seed))


# Mismatches are recorded once, in ``abiforge/known.py``, for this
# matrix and the config matrix alike. A cell xfails only while its exact issue
# set and verdict reproduce as recorded; any other outcome fails.


def _cell_id(op, seed, compiler: str, backend: str) -> str:
    # castxml is the reference backend: its cells keep their historical ids.
    base = f"{op.name}-{seed.name}-{compiler}"
    return base if backend == "castxml" else f"{base}-hb_{backend}"


# Every cell once per header backend: the default config dumps headers, and
# clang and the native gcc plugin owe the same ground truth castxml does.
CELLS = [
    pytest.param(op, seed, compiler, backend, id=_cell_id(op, seed, compiler, backend))
    for op, seed in default_matrix()
    for compiler in COMPILERS
    for backend in HEADER_BACKENDS
]


@cache
def _sample_config(lang, compiler, backend):
    return default_config(lang, label_toolchain(compiler)).with_(header_backend=backend)


def _is_known_cell(op, seed, compiler, backend):
    config = _sample_config(seed.lang, compiler, backend)
    return known_mismatch(op.name, seed.name, config) is not None


# Host-free stand-ins, so every shard and machine selects the same cells.
_REFERENCE_TOOLCHAINS = {
    "gcc": Toolchain("gcc", 14, "gcc", "g++"),
    "clang": Toolchain("clang", 19, "clang", "clang++"),
}


def _outcome(op, seed, compiler: str, backend: str) -> tuple:
    """What tells this cell apart from the operator's other cells.

    The declared ground truth, plus the compiler when the edit runs only where
    a flag is accepted or a macro is predefined: a compiler for which the edit
    is invisible or unavailable cannot stand in for the one that shows it.
    """
    config = default_config(seed.lang, _REFERENCE_TOOLCHAINS[compiler]).with_(
        header_backend=backend
    )
    truth = op.expect(config)
    probed = compiler if op.probe_flags or op.default_macro else None
    return (
        op.name,
        truth.expected,
        truth.any_of,
        truth.verdict_min,
        truth.verdict_max,
        truth.observable,
        probed,
    )


def _one_cell_per_outcome() -> list[int]:
    groups: dict[tuple, list[int]] = {}
    for index, cell in enumerate(CELLS):
        groups.setdefault(_outcome(*cell.values), []).append(index)
    outcomes = Counter(key[0] for key in groups)
    # Rotate through a group so these picks do not all share one backend.
    return [
        group[position % len(group)]
        for position, (key, group) in enumerate(groups.items())
        if outcomes[key[0]] > 1
    ]


def _sparse_cells():
    """Every operator, seed, compiler and backend, not their combinations.

    Consecutive operators alternate backends and compilers. Recorded mismatches
    keep each of their cells, and an operator whose result depends on the
    compiler or backend keeps a cell for each result.
    """
    keep = covering_subset(
        [
            {
                "op": op.name,
                "seed": seed.name,
                "compiler": compiler,
                "backend": backend,
            }
            for op, seed, compiler, backend in (cell.values for cell in CELLS)
        ],
        sorted(
            {i for i, cell in enumerate(CELLS) if _is_known_cell(*cell.values)}
            | set(_one_cell_per_outcome())
        ),
    )
    return [cell for index, cell in enumerate(CELLS) if index in keep]


def selected_cells(offset: int):
    # Runs that do not ask for the sparse matrix keep the original full one.
    cells = _sparse_cells() if sparse_matrix_enabled() else CELLS
    # Split after selection, so sparse picks do not starve one shard.
    return cells[offset::2]


def test_sparse_corpus_retains_every_axis_value_and_known_cells() -> None:
    selected = [cell.values for cell in _sparse_cells()]
    full = [cell.values for cell in CELLS]
    assert 0 < len(selected) < len(full)
    for cells in (selected, full):
        assert len(cells) == len({_cell_id(*cell) for cell in cells})

    for axis in range(4):
        assert {str(getattr(c[axis], "name", c[axis])) for c in selected} == {
            str(getattr(c[axis], "name", c[axis])) for c in full
        }
    # No backend or compiler is left with a token share of the edits.
    for axis, values in ((2, COMPILERS), (3, HEADER_BACKENDS)):
        shares = [sum(c[axis] == value for c in selected) for value in values]
        assert max(shares) - min(shares) <= len(selected) // 10
    # Dropping a cell must not drop a result only that cell could show.
    assert {_outcome(*cell) for cell in selected} == {_outcome(*cell) for cell in full}
    compilers = {(c[0].name, c[2]) for c in selected}
    full_compilers = {(c[0].name, c[2]) for c in full}
    for name in ("short_wchar", "cet_disabled", "gnu_unique_disabled"):
        both = {(name, "gcc"), (name, "clang")}
        # An ELF-only edit has no cell on another host.
        assert both <= full_compilers or sys.platform != "linux"
        assert both & full_compilers <= compilers
    assert {
        _cell_id(op, seed, compiler, backend)
        for op, seed, compiler, backend in selected
        if _is_known_cell(op, seed, compiler, backend)
    } == {
        _cell_id(op, seed, compiler, backend)
        for op, seed, compiler, backend in full
        if _is_known_cell(op, seed, compiler, backend)
    }


SMOKE_CELLS = {
    ("struct_append_field", "c_core", "gcc"),
    ("func_param_type_change", "c_core", "clang"),
    ("enum_append_member", "c_core", "gcc"),
    ("virtual_reorder", "cxx_classes", "gcc"),
}


# --- fast: the generator itself, no compiler needed ------------------------


def test_operator_names_are_unique_and_nonempty() -> None:
    names = [op.name for op in OPERATORS]
    assert len(names) == len(set(names)), f"duplicate operator names: {names}"
    assert all(names), "empty operator name"


def test_seed_names_are_unique() -> None:
    names = [s.name for s in SEEDS]
    assert len(names) == len(set(names)) == 41


def test_every_template_placeholder_is_a_known_role() -> None:
    for seed in SEEDS:
        for template in (seed.header_template, seed.source_template):
            for line in template:
                if line.startswith("@@"):
                    assert line.endswith("@@")
                    assert line[2:-2] in seed.roles, (seed.name, line)


def test_each_role_text_is_placed_in_the_file_it_belongs_to() -> None:
    for seed in SEEDS:
        header_slots = {ln[2:-2] for ln in seed.header_template if ln.startswith("@@")}
        source_slots = {ln[2:-2] for ln in seed.source_template if ln.startswith("@@")}
        # An extra file places a role's header text when it is a header and
        # its source text when it is a translation unit.
        for path, template in seed.extra_files:
            slots = {ln[2:-2] for ln in template if ln.startswith("@@")}
            if path in seed.extra_sources:
                source_slots |= slots
            else:
                header_slots |= slots
        for role, (h, c) in seed.roles.items():
            if role in BUILD_ROLES:
                # Read by Seed.build_args, never placed by a template.
                assert role not in header_slots | source_slots, (seed.name, role)
                assert not c, f"{seed.name}: build role {role} has source text"
                continue
            if h:
                assert role in header_slots, (
                    f"{seed.name}: header text of {role} never rendered"
                )
            if c:
                assert role in source_slots, (
                    f"{seed.name}: source text of {role} never rendered"
                )


def test_base_render_has_both_files_and_guards() -> None:
    for seed in SEEDS:
        header, source = seed.render()
        assert header.startswith("#ifndef EDIT_SEED_")
        assert header.rstrip().endswith("#endif")
        assert source.startswith('#include "edit_seed.h"')


# Standard headers a dump reads in about a second: under 5,000 preprocessed lines.
_LIGHT_HEADERS = {
    "cstdint", "cstdlib", "initializer_list", "stdarg.h", "stddef.h", "stdint.h",
    "time.h",
}  # fmt: skip
# Seeds that exist to expose a type of an expensive standard header: ``<string>``,
# ``<functional>``, and for ``<=>`` and coroutines ``<compare>``, ``<coroutine>``.
_STANDARD_LIBRARY_SEEDS = {
    "cxx_stdlib", "cxx_alt", "cxx_callback", "cxx_special", "cxx_language",
    "cxx_common_std",
}  # fmt: skip


def test_only_dedicated_seeds_include_an_expensive_standard_header() -> None:
    """One ``<functional>`` in a broad seed made each of its cells ten times slower."""
    expensive = {}
    for seed in SEEDS:
        extra = [
            text for path, text in seed.render_extra().items() if path.endswith(".h")
        ]
        text = "\n".join([seed.render()[0], *extra])
        found = set(re.findall(r"#\s*include\s*<([^>]+)>", text)) - _LIGHT_HEADERS
        if found:
            expensive[seed.name] = found
    assert expensive.keys() == _STANDARD_LIBRARY_SEEDS, expensive


def test_every_operator_applies_to_at_least_one_seed() -> None:
    orphans = [op.name for op in OPERATORS if not any(op.applies_to(s) for s in SEEDS)]
    assert orphans == []


def test_every_operator_changes_the_rendered_text() -> None:
    for op, seed in matrix():
        if op.rebuild is not None or op.new_evidence is not None:
            continue  # a rebuild or an evidence change keeps the source
        edit = op.edit(seed.roles)
        base = (seed.render(), seed.render_extra(), seed.build_args())
        edited = (seed.render(edit), seed.render_extra(edit), seed.build_args(edit))
        assert edited != base, f"{op.name} on {seed.name} is an identity edit"


def test_edits_only_return_roles_they_declare() -> None:
    for op, seed in matrix():
        changed = set(op.edit(seed.roles))
        assert changed <= set(op.touches) | set(op.roles), (op.name, changed)


def test_declared_kinds_are_real_changekinds() -> None:
    valid = {k.name for k in ChangeKind}
    for op in OPERATORS:
        unknown = (set(op.expected) | set().union(*op.any_of)) - valid
        assert unknown == set(), (op.name, sorted(unknown))


def test_verdict_bounds_are_real_verdicts_and_ordered() -> None:
    for op in OPERATORS:
        assert op.verdict_min in VERDICT_RANK, op.name
        if op.verdict_max is not None:
            assert op.verdict_max in VERDICT_RANK, op.name
            assert VERDICT_RANK[op.verdict_min] <= VERDICT_RANK[op.verdict_max], op.name


def test_every_operator_declares_some_ground_truth() -> None:
    for op in OPERATORS:
        assert op.expected or op.any_of or op.verdict_max is not None, op.name


def test_known_mismatches_cover_real_default_cells() -> None:
    # Each recorded entry this matrix can reach names an (operator, seed) the
    # default matrix builds; the registry's own integrity is tested with it.
    # The default config is swept over every evidence level: an entry scoped
    # to one lane (DWARF, binary) is reachable at that lane's default.
    pairs = {(op.name, seed.name) for op, seed in default_matrix()}
    placeholder = Toolchain("gcc", 0, "gcc", "g++")
    reachable = [
        (k.op, seed)
        for k in KNOWN
        for seed in k.seeds
        for evidence in EVIDENCE
        if k.when.matches(
            cfg := dataclasses.replace(
                default_config(SEED_BY_NAME[seed].lang, placeholder), evidence=evidence
            )
        )
        and OP_BY_NAME[k.op].requires(cfg) is None
    ]
    # Platform-specific and nondefault flag combinations can be the only
    # remaining gaps. Every registered seed/operator must still exist.
    assert {(entry.op, seed) for entry in KNOWN for seed in entry.seeds} <= pairs
    assert set(reachable) <= pairs


def test_matrix_is_not_silently_shrinking() -> None:
    # Guard against an applicability bug emptying the matrix: a shrink is
    # visible here rather than as a green run that tested less.
    assert len(default_matrix()) >= 160
    assert len(CELLS) == len(default_matrix()) * len(COMPILERS) * len(HEADER_BACKENDS)


# --- integration: real compilers, real castxml dump, real compare ----------


@pytest.fixture(scope="session")
def baseline_cache(
    tmp_path_factory: pytest.TempPathFactory,
) -> dict[str, BaselineCache]:
    # macOS gcc and clang can report the same Apple Clang build ID.
    root = tmp_path_factory.mktemp("edit_corpus_old")
    return {label: BaselineCache(root / label) for label in COMPILERS}


@pytest.fixture(scope="session")
def corpus_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("edit_corpus_new")


def _skip_without_driver(seed, compiler: str) -> None:
    """Skip a cell only when it cannot observe its ground truth on this platform.

    Two reasons qualify: the driver is absent, or the clang driver targets Windows
    MSVC, whose DLLs export no symbol without __declspec(dllexport). The seeds
    declare none, so such a build reads as NO_CHANGE and proves nothing. A build
    that runs and fails is still a failure.
    """
    driver = COMPILERS[compiler][1 if seed.lang == "c++" else 0]
    if shutil.which(driver) is None:
        pytest.skip(
            f"{driver} is not installed; this compiler lane cannot build the cell"
        )
    if sys.platform == "win32" and compiler == "clang":
        pytest.skip(
            "clang targeting Windows MSVC exports no symbols without __declspec(dllexport); "
            "the corpus seeds declare none, so this cell cannot observe its ground truth"
        )


def _skip_wrong_width(seed, config) -> None:
    """Skip when the producer, or the header frontend's system driver, targets another width.

    The fixed matrix is declared at the default word size; building or
    parsing headers at another one would test a different ABI than it claims.
    A driver that fails for any other reason raises ``ToolchainBroken``.
    """
    drivers = [
        (
            config.producer.driver(seed.lang),
            config.flags.render(config.producer, seed.lang),
        )
    ]
    if config.evidence == "headers":
        system = "c++" if seed.lang == "c++" else "cc"
        if shutil.which(system) is not None:
            drivers.append(
                (system, config.flags.layout_flags(config.producer, seed.lang))
            )
    for driver, flags in drivers:
        width = driver_width(driver, seed.lang, tuple(flags), config.flags.bits)
        if width:
            pytest.skip(width)


def _verify_header_binding(parser, *, producer):
    from test_header_surface_equivalence import _differences, _reference_parse

    from abicheck.extract.header_surface import (
        observation_source,
        parse_header_ast_fields,
    )
    from abicheck.storage.header_ast_cache import ast_acquisition_active

    result = parse_header_ast_fields(parser, producer=producer)
    source = observation_source(parser)
    if source is not None:
        reference = _reference_parse(parser, source.exports, producer)
        differences = _differences(result, reference)
        if ast_acquisition_active():
            # Release/compare acquisition uses one canonical header IR across
            # members. The per-binary IR is covered by the standalone replay.
            differences = [field for field in differences if field != "semantic_ir"]
        assert differences == []
    return result


def _assert_edit_ground_truth(
    op,
    seed,
    compiler,
    backend,
    baseline_cache: dict[str, BaselineCache],
    corpus_root: Path,
) -> None:
    config = _as_config(seed, compiler).with_(header_backend=backend)
    try:
        _skip_without_driver(seed, compiler)
        backend_gap = header_backend_unavailable(backend, seed.lang)
        if backend_gap:
            pytest.skip(backend_gap)
        # A build or extraction exception propagates and fails the cell.
        _skip_wrong_width(seed, config)
        # A seed linked with ELF-only build roles (a version script, -z,
        # --as-needed) is a host gap off ELF, as in the tier matrix.
        # The matrix chose the edit under the reference backend; another one may
        # not record the fact at all.
        gap = (
            op.requires(config)
            or elf_link_unavailable(seed, config)
            or capability_gap(op, config)
        )
        if gap:
            pytest.skip(gap)
    except pytest.skip.Exception as skip:
        write_record(
            make_record(
                "pr",
                op,
                seed.name,
                config,
                status="unavailable",
                source="default",
                reason=str(skip),
            )
        )
        raise
    replay = (
        patch(
            "abicheck.extract.headers.manifest.parse_header_ast_fields",
            _verify_header_binding,
        )
        if backend in {"castxml", "clang"} and sparse_matrix_enabled()
        else nullcontext()
    )
    with replay:
        outcome = run_operator(
            op,
            seed,
            config,
            baseline_cache[compiler],
            corpus_root / compiler,
            surface_diagnostic="edit" if os.environ.get(COVERAGE_DIR_ENV) else None,
        )
    known = known_mismatch(op.name, seed.name, config)
    write_record(
        make_record(
            "pr",
            op,
            seed.name,
            config,
            status="ran",
            # No execution oracle here: a cell meeting its expectation agrees,
            # and no consumer ran, so it covers no space point.
            cls="known-xfail"
            if known
            else ("agree" if not outcome.failures else "mismatch"),
            verdict=outcome.verdict,
            produced=outcome.kinds,
            source="default",
            surface_residual=outcome.surface_residual,
        )
    )
    if known is not None:
        issues = issue_keys(outcome.failures)
        assert issues == known.issues and outcome.verdict in known.verdicts, (
            f"recorded mismatch {sorted(known.issues)} (verdict in {sorted(known.verdicts)}) "
            f"no longer reproduces: verdict={outcome.verdict} kinds={sorted(outcome.kinds)} "
            f"issues={sorted(issues)}. If the detector was fixed, remove the "
            "abiforge/known.py entry and its known-gaps row."
        )
        pytest.xfail(known.reason)
    assert outcome.failures == (), (
        f"{op.name} on {seed.name} with {compiler}: verdict={outcome.verdict} "
        f"kinds={sorted(outcome.kinds)} problems={list(outcome.failures)} "
        f"(why: {op.why})"
    )


@pytest.mark.integration
@pytest.mark.sparse_matrix(sample=1)  # selected_cells already chose
@pytest.mark.parametrize("op,seed,compiler,backend", selected_cells(0))
def test_edit_produces_declared_ground_truth(
    op,
    seed,
    compiler,
    backend,
    baseline_cache: dict[str, BaselineCache],
    corpus_root: Path,
) -> None:
    _assert_edit_ground_truth(op, seed, compiler, backend, baseline_cache, corpus_root)


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="Linux ELF diagnostic control")
def test_surface_residual_noop_control(
    baseline_cache: dict[str, BaselineCache], tmp_path: Path, record_property
) -> None:
    seed = SEED_BY_NAME["c_core"]
    _skip_without_driver(seed, "gcc")
    gap = header_backend_unavailable("castxml", seed.lang)
    if gap:
        pytest.skip(gap)
    config = _as_config(seed, "gcc")
    try:
        old = baseline_cache["gcc"].get(seed, config)
        new = build(seed, config, tmp_path / "unchanged")
        judgement = abicheck_judgement(old, new, surface_diagnostic="no-op")
        residual = judgement.surface_residual
        if residual is None:
            residual = {
                "error": f"{judgement.verdict}: {', '.join(sorted(judgement.kinds))}"
            }
    except Exception as exc:
        residual = {"error": f"{type(exc).__name__}: {exc}"}
    record_property(
        "surface_residual_noop", residual.get("error", residual.get("differences"))
    )
    write_record(
        CellRecord(
            tier="pr",
            cell=f"no-op-{seed.name}-{config.id}",
            op="no-op",
            seed=seed.name,
            config=config.id,
            status="control",
            surface_residual=residual,
        )
    )


@pytest.mark.integration
def test_smoke_subset_is_exercised() -> None:
    # The fast smoke subset is the fixed set of cells that always run on a
    # toolchain lane; this asserts it still names real cells.
    cells = {
        (op.name, seed.name, c) for op, seed in default_matrix() for c in COMPILERS
    }
    assert SMOKE_CELLS <= cells


@pytest.mark.integration
@pytest.mark.parametrize(
    "op,seed,compiler",
    [
        pytest.param(*p.values[:3], id=p.id)
        for p in CELLS
        if (p.values[0].name, p.values[1].name, p.values[2]) in SMOKE_CELLS
        and p.values[3] == "castxml"
    ],
)
def test_smoke_cells(
    op, seed, compiler, baseline_cache: dict[str, BaselineCache], corpus_root: Path
) -> None:
    _skip_without_driver(seed, compiler)
    config = _as_config(seed, compiler)
    _skip_wrong_width(seed, config)
    outcome = run_operator(
        op, seed, config, baseline_cache[compiler], corpus_root / compiler
    )
    assert outcome.failures == (), list(outcome.failures)
