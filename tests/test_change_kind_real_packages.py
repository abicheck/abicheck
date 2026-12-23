# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Change kinds that need more than two libraries to compare.

Each pair adds the input the kind is about: a sibling library, a package, a
consumer program, a deployment floor, an evidence policy, a suppression rule or
a probe matrix.
"""

from __future__ import annotations

import sys
import tarfile
from collections.abc import Sequence
from pathlib import Path

import pytest

from abicheck.probe_harness import load_probe_spec, run_probe_matrix
from abicheck.workflows.findings import write_matrix_snapshot
from tests._real_builds import (
    Pair,
    Tree,
    case,
    check,
    compare_pair,
    require,
    run_compare as compare,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF libraries"),
]

_GCC = ("gcc",)
_CXX = ("g++", "castxml")
_SHARED = "gcc -g -shared -fPIC"
_F = "int f(int x) { return x; }\n"
_G = "int g(void) { return 1; }\n"
_CALLS_G = "int g(void);\nint app(void) { return g(); }\n"


def _libraries(
    sources: dict[str, str], links: dict[str, str] | None = None, versions: str = ""
) -> Tree:
    """One ``lib<name>.so`` per source, built in order; only libraries remain."""
    files = {f"src/{name}.c": text for name, text in sources.items()}
    files["src/v.map"] = f"{versions or 'V_1'} {{ global: g; local: *; }};\n"
    build = tuple(
        f"{_SHARED} -Wl,-soname,lib{n}.so src/{n}.c -o lib{n}.so {(links or {}).get(n, '')}"
        for n in sources
    )
    return Tree(files, (*build, "rm -r src"))


_LINK_B = {"app": "-L. -lb"}


def _versioned(node: str) -> Tree:
    links = {**_LINK_B, "b": "-Wl,--version-script=src/v.map"}
    return _libraries({"b": _G, "app": _CALLS_G}, links, node)


_COPIES = Tree(
    {
        "a.c": "#include <string.h>\n"
        "void *f(void *a, const void *b, unsigned n) { return memcpy(a, b, n); }\n",
        "glibc.yml": 'deployment:\n  runtime_floors:\n    GLIBC: "2.2.5"\n',
        "musl.yml": 'deployment:\n  runtime_floors:\n    MUSLLINUX: "1.2"\n',
        "evidence.yml": "evidence_policy:\n  require_evidence:\n"
        "    build_context: true\n",
    },
    (f"{_SHARED} a.c -o l.so",),
)


def _providers(source: str, p: str = "", q: str = "") -> Tree:
    """``l.so`` linked against ``libp.so`` and ``libq.so``."""
    link = "-Wl,--no-as-needed -L. -lp -lq -Wl,-rpath,\\$ORIGIN"
    return Tree(
        {
            "l.c": source,
            "p.c": p + "int p_own(void) { return 1; }\n",
            "q.c": q + "int q_own(void) { return 1; }\n",
        },
        (
            f"{_SHARED} -Wl,-soname,libp.so p.c -o libp.so",
            f"{_SHARED} -Wl,-soname,libq.so q.c -o libq.so",
            f"{_SHARED} l.c {link} -o l.so",
        ),
    )


_USES_G = "int g(void);\nint f(void) { return g(); }\n"
_MAY_USE_G = (
    "extern int g(void) __attribute__((weak));\nint f(void) { return g ? g() : 0; }\n"
)

_PROMISE = "version: 1\nprovides:\n  - symbol: promised\n"
_WITH_PROMISE = Tree(
    {"src/g.c": _G, "promise.yaml": _PROMISE},
    (f"{_SHARED} -Wl,-soname,libg.so src/g.c -o libg.so", "rm -r src"),
)

SURROUNDINGS = [
    case(
        "bundle_duplicate_provider",
        old=_libraries({"a": _G, "b": _F}),
        new=_libraries({"a": _G, "b": _F + _G}),
        artifact="",
        needs=_GCC,
    ),
    case(
        "bundle_manifest_entry_unsatisfied",
        old=_WITH_PROMISE,
        new=_WITH_PROMISE,
        artifact="",
        args=("--instantiation-manifest", "{new}/promise.yaml"),
        needs=_GCC,
    ),
    case(
        "bundle_intra_dep_resolved_to_different_version",
        old=_versioned("B_1"),
        new=_versioned("B_2"),
        artifact="",
        needs=_GCC,
    ),
    case(
        "platform_baseline_floor_raised",
        old=_COPIES,
        new=_COPIES,
        args=("--config", "{new}/glibc.yml"),
        needs=_GCC,
    ),
    case(
        "musllinux_glibc_dependency_detected",
        old=_COPIES,
        new=_COPIES,
        args=("--config", "{new}/musl.yml"),
        needs=_GCC,
    ),
    case(
        "evidence_required_missing",
        old=_COPIES,
        new=_COPIES,
        args=("--policy", "{new}/evidence.yml"),
        needs=_GCC,
    ),
    case(
        "runtime_symbol_provider_changed",
        old=_providers(_USES_G, p=_G),
        new=_providers(_USES_G, q=_G),
        args=("--follow-deps",),
        needs=_GCC,
    ),
    case(
        "runtime_weak_resolution_changed",
        old=_providers(_MAY_USE_G, p=_G),
        new=_providers(_MAY_USE_G),
        args=("--follow-deps",),
        needs=_GCC,
    ),
]


def _cxx(header: str, source: str) -> Tree:
    return Tree(
        {
            "include/api.h": header,
            "a.cpp": f'#include "api.h"\n{source}',
            "app.cpp": '#include "api.h"\nint main() { return lib::g(1); }\n',
            "hide_all.yml": "version: 1\nsuppressions:\n"
            '  - namespace: "lib::**"\n    reason: internal\n',
            "proven.yml": "version: 1\nsuppressions:\n"
            '  - namespace: "detail::**"\n    reason: internal\n'
            "    reachability: proven-unreachable-only\n",
            "detail.yml": "version: 1\nsuppressions:\n"
            '  - namespace: "detail::**"\n    reason: internal\n',
            "one.yml": "version: 1\nsuppressions:\n"
            '  - symbol: "_ZN3lib1gEi"\n    change_kind: func_removed\n'
            "    reason: private\n",
        },
        ("g++ -g -shared -fPIC -Iinclude a.cpp -o l.so",),
    )


_HEADERS = ("-H", "old={old}/include", "-H", "new={new}/include")
_LIB_F = "int lib::f(int x) { return x; }\n"
_ONLY_F = _cxx("namespace lib { int f(int); }\n", _LIB_F)
_F_AND_G = _cxx(
    "namespace lib { int f(int); int g(int); }\n",
    _LIB_F + "int lib::g(int x) { return x; }\n",
)
_F_WITH_DETAIL = _cxx(
    "namespace lib { int f(int); }\n",
    "namespace detail { int z(int x) { return x; } }\n" + _LIB_F,
)
_F_G_AND_APP = Tree(
    _F_AND_G.files, (*_F_AND_G.commands, "g++ -Iinclude app.cpp l.so -o app")
)

RULES = [
    case(
        "suppression_would_hide_public_break",
        old=_F_AND_G,
        new=_ONLY_F,
        args=(*_HEADERS, "--suppress", "{new}/hide_all.yml"),
        needs=_CXX,
    ),
    case(
        "suppression_reachability_unknown",
        old=_F_WITH_DETAIL,
        new=_ONLY_F,
        args=(*_HEADERS, "--suppress", "{new}/proven.yml"),
        needs=_CXX,
    ),
    case(
        "graph_coverage_insufficient_for_suppression",
        old=_F_WITH_DETAIL,
        new=_ONLY_F,
        args=(*_HEADERS, "--suppress", "{new}/detail.yml"),
        needs=_CXX,
    ),
    case(
        "consumer_required_symbol_removed",
        old=_F_G_AND_APP,
        new=_ONLY_F,
        args=(*_HEADERS, "--suppress", "{new}/one.yml", "--used-by", "{old}/app"),
        needs=_CXX,
    ),
]


@pytest.mark.parametrize(("kinds", "pair"), [*SURROUNDINGS, *RULES])
def test_a_library_in_context_produces_and_explains_the_kind(
    kinds: tuple[str, ...], pair: Pair, tmp_path: Path
) -> None:
    check(compare_pair(pair, tmp_path), kinds)


_ONE = _libraries({"app": _CALLS_G})
_TWO = _libraries({"b": _G, "app": _CALLS_G}, _LINK_B)

PACKAGES = [
    (("bundle_library_removed",), _TWO, _ONE),
    (("bundle_library_added",), _ONE, _TWO),
    # The archive proves that the old release had no libb.so.
    (
        ("bundle_duplicate_provider",),
        _libraries({"a": _G}),
        _libraries({"a": _G, "b": _G}),
    ),
    (("support_promise_component_retired",), _TWO, _ONE),
    (("support_promise_component_introduced",), _ONE, _TWO),
]


def _package(tree: Tree, root: Path) -> str:
    lib = root / "usr" / "lib"
    lib.mkdir(parents=True)
    tree.build(lib)
    archive = root.with_suffix(".tar.gz")
    with tarfile.open(archive, "w:gz") as tar:
        tar.add(root / "usr", "usr")
    return str(archive)


@pytest.mark.parametrize(
    ("kinds", "old", "new"), PACKAGES, ids=[p[0][0] for p in PACKAGES]
)
def test_a_package_produces_and_explains_the_kind(
    kinds: Sequence[str], old: Tree, new: Tree, tmp_path: Path
) -> None:
    """An archive proves its whole inventory, which a bare directory cannot."""
    require(*_GCC)
    config = tmp_path / "release.yml"
    config.write_text("release:\n  support_promise: declared\n", encoding="utf-8")
    packages = [_package(old, tmp_path / "old"), _package(new, tmp_path / "new")]
    check(compare([*packages, "--config", str(config)]), kinds)


_MATRIX = """\
name: demo
configurations:
{configurations}
probes:
  - name: surface
    headers: []
    body: |
      int base_api(int x) {{ return x; }}
      #ifdef ENABLE_EXTRA
      int extra_api(int x) {{ return x + 1; }}
      #endif
defaults:
  max_threads: "{threads}"
"""
_CONFIGURATIONS = {
    "cxx14": '  - {id: cxx14, compiler: c++, flags: ["-std=c++14", "-g"]}',
    "cxx17": '  - {id: cxx17, compiler: c++, flags: ["-std=c++17", "-g"]}',
    "macro": '  - {id: macro, compiler: c++, flags: ["-std=c++17", "-g", "-DENABLE_EXTRA"]}',
}

PROBES = [
    (("cxx_standard_floor_raised",), ("cxx14", "cxx17"), ("cxx17",)),
    (("api_depends_on_consumer_env",), ("cxx17", "macro"), ("cxx17", "macro")),
    (("behavioural_default_changed",), ("cxx17",), ("cxx17",)),
]


@pytest.mark.parametrize(("kinds", "old", "new"), PROBES, ids=[p[0][0] for p in PROBES])
def test_a_probe_matrix_produces_and_explains_the_kind(
    kinds: Sequence[str], old: Sequence[str], new: Sequence[str], tmp_path: Path
) -> None:
    """Consumers compiled in several configurations against each release."""
    require("c++", *_GCC)
    libraries: list[str] = []
    matrices: list[str] = []
    for side, chosen, threads in (("old", old, "1"), ("new", new, "8")):
        root = tmp_path / side
        root.mkdir()
        Tree({"a.c": _F}, (f"{_SHARED} a.c -o l.so",)).build(root)
        spec = root / "probe.yaml"
        rows = "\n".join(_CONFIGURATIONS[name] for name in chosen)
        spec.write_text(
            _MATRIX.format(configurations=rows, threads=threads), encoding="utf-8"
        )
        matrix = run_probe_matrix(
            load_probe_spec(spec), library_name="demo", version=side, work_dir=root
        )
        write_matrix_snapshot(matrix, root / "matrix.json")
        libraries.append(str(root / "l.so"))
        matrices += ["--build-info", f"{side}={root / 'matrix.json'}"]
    check(compare([*libraries, *matrices]), kinds)
