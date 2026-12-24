# SPDX-License-Identifier: Apache-2.0
"""``sources.exclude`` and ``sources.public_headers`` do what the reference says.

Both keys were parsed, validated and documented with nothing reading them. The
oracles are written out by hand: which files a pattern covers, which functions
the fixture's sources define, and for the comparison which macro was removed.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from abicheck.buildsource.build_config import BuildConfig, load_build_config
from abicheck.buildsource.build_evidence import BuildEvidence, CompileUnit
from abicheck.buildsource.inline import collect_inline_pack
from abicheck.buildsource.source_abi import SourceAbiSurface, SourceEntity
from abicheck.buildsource.source_diff import diff_source_abi
from abicheck.buildsource.source_selection import (
    configured_public_header_roots,
    exclude_compile_units,
    matching_pattern,
)

needs_clang = pytest.mark.skipif(shutil.which("clang") is None, reason="needs clang")


@pytest.mark.parametrize(
    ("pattern", "covers", "spares"),
    [
        ("src/util.cpp", ["src/util.cpp"], ["lib/src/util.cpp", "src/util.cpp.in"]),
        # Not a suffix or a bare-name match: that would drop another library's file.
        ("util.cpp", ["util.cpp"], ["src/util.cpp"]),
        ("tests", ["tests/a.cpp", "tests/deep/b.cpp"], ["tests2/a.cpp", "a/tests/b.c"]),
        ("tests/", ["tests/a.cpp"], ["tests.cpp"]),
        ("**/test/**", ["test/a.c", "x/test/a.c", "x/test/y/a.c"], ["x/testing/a.c"]),
        ("src/*.cpp", ["src/a.cpp"], ["src/sub/a.cpp", "a.cpp"]),
        ("src/*", ["src/a.cpp", "src/sub/a.cpp"], ["a.cpp"]),
        ("**/*_gen.c", ["a_gen.c", "x/y/b_gen.c"], ["x/gen.c"]),
        ("src/?.[ch]", ["src/a.c", "src/b.h"], ["src/ab.c", "src/a.o"]),
        ("src/[!a].c", ["src/b.c"], ["src/a.c"]),
        ("./src//a.c", ["src/a.c"], ["src/b.c"]),
        # `.` and `+` are ordinary characters.
        ("a.c", ["a.c"], ["abc"]),
        ("c++/x.c", ["c++/x.c"], ["cc/x.c"]),
    ],
)
def test_what_a_pattern_covers(
    tmp_path: Path, pattern: str, covers: list[str], spares: list[str]
) -> None:
    for rel in covers:
        assert matching_pattern(str(tmp_path / rel), tmp_path, [pattern]) == pattern
    for rel in spares:
        assert matching_pattern(str(tmp_path / rel), tmp_path, [pattern]) is None


def test_a_directory_above_the_checkout_never_matches(tmp_path: Path) -> None:
    """``**/test/**`` must not drop everything when the tree sits in ``test/``."""
    tree = tmp_path / "test" / "proj"
    tree.mkdir(parents=True)
    generated = tmp_path / "test" / "build" / "gen.cpp"
    assert matching_pattern(str(tree / "src/a.cpp"), tree, ["**/test/**"]) is None
    assert matching_pattern(str(generated), tree, ["**/test/**"]) is None
    assert matching_pattern(str(generated), tree, [str(generated.parent)])


def test_a_build_of_another_checkout_is_matched_by_its_tail(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src/a.cpp").write_text("")
    assert matching_pattern("/ci/work/proj/src/a.cpp", tmp_path, ["src/a.cpp"])
    assert matching_pattern("/ci/work/proj/src/b.cpp", tmp_path, ["src/b.cpp"]) is None


def _unit(tree: Path, source: str, *flags: str, directory: str = "") -> CompileUnit:
    return CompileUnit(
        id=f"cu://{source}",
        source=source,
        directory=directory or str(tree),
        argv=["c++", *flags, "-c", source],
        language="CXX",
        abi_relevant_flags=list(flags),
    )


def test_dropping_a_unit_drops_only_its_own_options_and_is_recorded(
    tmp_path: Path,
) -> None:
    from abicheck.buildsource.adapters.adapter_shared import derive_build_options

    build = BuildEvidence(
        compile_units=[
            _unit(tmp_path, "src/a.cpp", "-fno-rtti", "-fshort-enums"),
            _unit(tmp_path, str(tmp_path / "test/t.cpp"), "-fno-rtti", "-fpack-struct"),
            # Relative to a build directory inside the tree.
            _unit(tmp_path, "../test/u.cpp", directory=str(tmp_path / "build")),
        ]
    )
    build.build_options = derive_build_options(build.compile_units)
    before = {o.raw for o in build.build_options}
    log: list = []
    exclude_compile_units(build, tmp_path, ["test/", "docs/"], log)
    assert [u.source for u in build.compile_units] == ["src/a.cpp"]
    assert before - {o.raw for o in build.build_options} == {"-fpack-struct"}
    (record,) = log
    assert record.status == "ok"
    assert "2 of 3" in record.detail and "t.cpp" in record.detail
    assert "docs/" in record.detail, "a rule that covers nothing must be said"


@pytest.mark.parametrize("patterns", [[], ["nothing/**"]])
def test_no_match_changes_nothing(tmp_path: Path, patterns: list[str]) -> None:
    build = BuildEvidence(compile_units=[_unit(tmp_path, "src/a.cpp")])
    exclude_compile_units(build, tmp_path, patterns, [])
    assert [u.source for u in build.compile_units] == ["src/a.cpp"]


# -- public headers ----------------------------------------------------------


@pytest.fixture
def headers(tmp_path: Path) -> Path:
    for rel in (
        "include/lib/a.hpp",
        "include/lib/b.hpp",
        "include/lib/detail/d.hpp",
        "src/a.cpp",
        "src/priv.hpp",
    ):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("")
    return tmp_path


@pytest.mark.parametrize(
    ("patterns", "exclude", "public"),
    [
        (["include/"], [], {"a.hpp", "b.hpp", "d.hpp"}),
        (["include/lib/a.hpp"], [], {"a.hpp"}),
        (["include/**/*.hpp"], [], {"a.hpp", "b.hpp", "d.hpp"}),
        (["include/lib/*.hpp"], [], {"a.hpp", "b.hpp"}),
        (["include"], ["**/detail/**"], {"a.hpp", "b.hpp"}),
        (["include/**/*.hpp"], ["include/lib/detail"], {"a.hpp", "b.hpp"}),
        (["src/*"], [], {"priv.hpp"}),
        (["**/*.hpp"], ["include/**"], {"priv.hpp"}),
        (["missing/"], [], set()),
    ],
)
def test_public_header_patterns_name_exactly_their_headers(
    headers: Path, patterns: list[str], exclude: list[str], public: set[str]
) -> None:
    log: list = []
    roots = [
        Path(r) for r in configured_public_header_roots(headers, patterns, exclude, log)
    ]
    covered = {
        p.name
        for p in headers.rglob("*")
        if p.is_file() and any(p == r or r in p.parents for r in roots)
    }
    # A root never brings in a source file: its declarations would turn public.
    assert covered == public
    assert log[0].status == ("ok" if public else "failed")


# -- through the collector ---------------------------------------------------


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "tree"
    (root / "include").mkdir(parents=True)
    (root / "src").mkdir()
    (root / "tests").mkdir()
    (root / "include/api.h").write_text(
        "#pragma once\nint run(int v);\nint other(int v);\n"
    )
    (root / "tests/only.h").write_text("#define TEST_ONLY 1\n")
    (root / "src/a.c").write_text('#include "api.h"\nint run(int v) { return v; }\n')
    (root / "tests/t.c").write_text(
        '#include "api.h"\n#include "only.h"\nint other(int v) { return v; }\n'
    )
    (root / "compile_commands.json").write_text(
        json.dumps(
            [
                {
                    "directory": str(root),
                    "file": f,
                    "arguments": ["cc", "-Iinclude", "-Itests", "-c", f],
                }
                for f in ("src/a.c", "tests/t.c")
            ]
        )
    )
    return root


def _collect(tree: Path, cfg: BuildConfig, **kw):  # noqa: ANN003, ANN202
    return collect_inline_pack(sources=tree, build_info=None, build_config=cfg, **kw)


@needs_clang
@pytest.mark.integration
def test_config_file_drives_both_keys(tree: Path) -> None:
    cfg_path = tree.parent / "ci.yml"
    cfg_path.write_text(
        "sources:\n  public_headers: [include/]\n  exclude: ['tests/**']\n"
    )
    pack = _collect(tree, load_build_config(cfg_path))
    assert pack is not None and pack.source_abi is not None
    assert [Path(u.source).name for u in pack.build_evidence.compile_units] == ["a.c"]
    assert pack.source_abi.coverage["compile_units_parsed"] == 1
    names = {e.qualified_name for e in pack.source_abi.reachable_declarations}
    # `other` is still public API: its header was not excluded, only a source was.
    assert names == {"run", "other"}
    l4 = next(c for c in pack.manifest.coverage if c.layer == "L4_source_abi")
    assert "1 excluded by sources.exclude" in l4.detail


@needs_clang
@pytest.mark.integration
def test_without_the_keys_nothing_is_narrowed_or_public(tree: Path) -> None:
    pack = _collect(tree, BuildConfig())
    assert pack is not None and pack.source_abi is not None
    assert pack.source_abi.coverage["compile_units_parsed"] == 2
    assert not pack.source_abi.reachable_declarations


def test_excluding_everything_is_reported_not_silent(tree: Path) -> None:
    pack = _collect(tree, BuildConfig(exclude=["**"]), layers=("L3",))
    assert pack is not None
    l3 = next(c for c in pack.manifest.coverage if c.layer == "L3_build")
    assert str(l3.status) == "partial"
    assert "sources.exclude dropped 2 of 2" in l3.detail


def test_the_header_parse_keeps_the_build_context(tree: Path) -> None:
    """The keys narrow source collection only: ``-H`` still finds its includes."""
    from abicheck.buildsource.l2_seed import derive_l2_include_dirs

    cfg = tree.parent / "ci.yml"
    cfg.write_text("sources:\n  exclude: ['**']\n")
    dirs, _ = derive_l2_include_dirs(None, tree, cfg)
    assert str(tree / "include") in dirs


@pytest.mark.parametrize("compile_db", [True, False])
def test_the_estimate_counts_what_the_run_collects(
    tree: Path, compile_db: bool
) -> None:
    from abicheck.dry_run_estimate import _estimate_total_tus
    from abicheck.workflows.request_inputs import InputSpec

    if not compile_db:
        (tree / "compile_commands.json").unlink()
    cfg = tree.parent / "ci.yml"
    for exclude, expected in (("[]", 2), ("['tests/']", 1)):
        cfg.write_text(f"sources:\n  exclude: {exclude}\n")
        side = InputSpec.of(tree / "x.so", sources=tree, build_config=cfg)
        assert _estimate_total_tus(side)[0] == expected


# -- comparing surfaces ------------------------------------------------------


def _surface(macros: list[str], exclusion: dict | None = None) -> SourceAbiSurface:
    surface = SourceAbiSurface(
        reachable_macros=[
            SourceEntity(
                id=f"macro://{m}",
                kind="macro",
                qualified_name=m,
                visibility="public_header",
                api_relevant=True,
                value="1",
            )
            for m in macros
        ]
    )
    if exclusion is not None:
        surface.coverage["source_exclusion"] = exclusion
    return surface


_T = {"patterns": ["tests/"], "units": {"tests/t.c": "tests/"}}


@pytest.mark.parametrize(
    ("old", "new", "removal_reported"),
    [
        (None, None, True),
        (_T, _T, True),
        # The old side had the rule but no tests yet: still the same rules.
        ({"patterns": ["tests/"], "units": {}}, _T, True),
        # The old side saw less, so it cannot invent a removal.
        (_T, None, True),
        # A rule that dropped nothing narrowed nothing.
        (None, {"patterns": ["tests/"], "units": {}}, True),
        (None, _T, False),
        ({"patterns": ["docs/"], "units": {}}, _T, False),
    ],
)
def test_a_removal_is_withheld_only_when_the_new_side_looked_at_less(
    old: dict | None, new: dict | None, removal_reported: bool
) -> None:
    kinds = {
        c.kind.value
        for c in diff_source_abi(_surface(["A", "GONE"], old), _surface(["A"], new))
    }
    assert ("public_macro_removed" in kinds) is removal_reported
    # Withholding is never silent.
    assert ("source_fact_coverage_incomplete" in kinds) is not removal_reported
