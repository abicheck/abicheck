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

"""Harness H8 -- target and toolchain parity for defect family F8.

The family: the same headers dumped for another target, or through another
toolchain's install layout, must parse and yield the same declaration surface.
Two escapes motivated it, both invisible to every x86-64 lane:

* ``extraction.emulated_compiler_builtin_absent_from_frontend`` -- castxml
  emulates GCC, so glibc takes branches that name GCC builtins castxml's Clang
  lacks on AArch64 (``_Float128``, ``__Float32x4_t``): every C++ header
  reaching ``<cwchar>`` and every header reaching ``<math.h>`` failed there.
* ``scoping.system_header_layout_unrecognized`` -- a cross toolchain's
  ``/usr/<triple>/include`` was not a system root, so a cross dump kept the
  target's whole libc/libstdc++ surface.
* ``extraction.linker_summary_flag_read_as_the_fact`` -- static-TLS use was
  read from ``DF_STATIC_TLS``, which GNU ld writes on x86-64 but not on
  AArch64, so the same initial-exec library had the fact on one target only.
* ``extraction.backend_fact_family_parity`` -- the clang header backend left
  record sizes and offsets empty where castxml reads them from its own Clang,
  so the same headers carried layout through one frontend only.

**Artifact-fact cells.** The same TLS source under every ``-ftls-model``, built
for each target: ``has_static_tls`` must agree across targets wherever both
toolchains link the model (local-exec in a shared object is excluded where a
target's linker leaves no trace of it -- ``docs/contribute/known-gaps.md``).

**Matrix.** Header sets chosen to reach the target-specific GCC branches (C++
libstdc++, ``<cmath>``, C ``<math.h>``) x targets (the host, and AArch64 through
an installed ``aarch64-linux-gnu`` cross toolchain). Each cell is a real
``abicheck dump`` (CLI, real castxml).

**Oracle.** The *library-owned* surface -- every function and record declared
in the cell's own header, with its type spellings -- is identical across
targets, and the whole dump stays within a bound of that surface (no
target-system declarations retained). Written against the snapshot through
``load_snapshot``, never the code paths under test.

**Seeded mutants.** Each family bug is patched back in (in the dump
subprocess, via ``sitecustomize``) and the oracle must report it: an emptied
compatibility preamble (AArch64 cells stop parsing) and a removed cross-sysroot
recognizer (the AArch64 surface balloons).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from abicheck.serialization import load_snapshot
from tests._abicheck_subprocess import abicheck_command, abicheck_env

_CASTXML = shutil.which("castxml")
_CROSS = {
    "aarch64": ("aarch64-linux-gnu-gcc", "aarch64-linux-gnu-g++"),
}


@dataclass(frozen=True)
class HeaderSet:
    name: str
    lang: str  # "c" | "c++"
    includes: tuple[str, ...]


HEADER_SETS = (
    HeaderSet("cxx_stdlib", "c++", ("string", "cwchar", "cstdlib", "memory", "map")),
    HeaderSet("cxx_cmath", "c++", ("cmath", "complex", "limits")),
    HeaderSet("c_math", "c", ("math.h", "wchar.h", "stdlib.h")),
)

#: A dump of these tiny headers keeps at most this many functions; the
#: target's libc/libstdc++ surface is thousands.
_SURFACE_BOUND = 50


def _available_targets() -> list[str]:
    return [
        t for t, (cc, cxx) in _CROSS.items() if shutil.which(cc) and shutil.which(cxx)
    ]


def _write_case(tmp: Path, hs: HeaderSet) -> tuple[Path, Path]:
    ext = "hpp" if hs.lang == "c++" else "h"
    header = tmp / f"api.{ext}"
    body = (
        "struct S { int a; double d; };\nint f(const struct S* s);\ndouble g(double);\n"
    )
    header.write_text(
        "#pragma once\n" + "".join(f"#include <{i}>\n" for i in hs.includes) + body
    )
    src = tmp / ("api.cpp" if hs.lang == "c++" else "api.c")
    src.write_text(
        f'#include "api.{ext}"\nint f(const struct S* s) {{ return s->a; }}\ndouble g(double x) {{ return x; }}\n'
    )
    return header, src


def _shim(tmp: Path, target: str | None) -> Path | None:
    if target is None:
        return None
    shim = tmp / f"shim-{target}"
    shim.mkdir(exist_ok=True)
    cc, cxx = _CROSS[target]
    for tool, real in (("gcc", cc), ("g++", cxx), ("cc", cc), ("c++", cxx)):
        if not (shim / tool).exists():
            (shim / tool).symlink_to(shutil.which(real))
    return shim


def _dump(tmp: Path, hs: HeaderSet, target: str | None, mutant: str | None = None):
    """One cell: build, dump through the real CLI; the loaded snapshot or None."""
    work = tmp / f"{hs.name}-{target or 'host'}-{mutant or 'real'}"
    work.mkdir()
    header, src = _write_case(work, hs)
    shim = _shim(tmp, target)
    compiler = (
        str(shim / ("g++" if hs.lang == "c++" else "gcc"))
        if shim
        else ("g++" if hs.lang == "c++" else "gcc")
    )
    lib = work / "libapi.so"
    subprocess.run([compiler, "-shared", "-fPIC", str(src), "-o", str(lib)], check=True)
    env = {**os.environ, "XDG_CACHE_HOME": str(work / "cache")}
    if shim:
        env["PATH"] = f"{shim}{os.pathsep}{env['PATH']}"
    if mutant:
        site = work / "site"
        site.mkdir()
        (site / "sitecustomize.py").write_text(
            _MUTANTS[mutant]
            + f"\nimport pathlib\npathlib.Path({str(work / 'mutant-ran')!r}).touch()\n"
        )
        env["PYTHONPATH"] = f"{site}{os.pathsep}{env.get('PYTHONPATH', '')}"
    out = work / "snap.json"
    r = subprocess.run(
        abicheck_command(
            "dump",
            str(lib),
            "-H",
            str(header),
            "-o",
            str(out),
        ),
        capture_output=True,
        text=True,
        env=env,
    )
    if mutant:
        assert (work / "mutant-ran").exists(), (
            "the seeded mutant never loaded; the check would be vacuous"
        )
    return load_snapshot(out) if r.returncode == 0 else None


def _owned_surface(snap) -> frozenset[tuple[str, str]]:
    funcs = {
        ("fn", f"{f.name}({','.join(p.type for p in f.params)})->{f.return_type}")
        for f in snap.declarations.functions
        if f.name in ("f", "g")
    }
    recs = {
        ("rec", f"{t.name}:{','.join(x.type for x in t.fields)}")
        for t in snap.declarations.types
        if t.name == "S"
    }
    return frozenset(funcs | recs)


def parity_violations(host, other) -> list[str]:
    """The oracle: what keeps *other* from matching *host*'s owned surface."""
    if other is None:
        return ["dump failed on the target"]
    out = []
    if _owned_surface(other) != _owned_surface(host):
        out.append(
            f"owned surface differs: {sorted(_owned_surface(host) ^ _owned_surface(other))}"
        )
    if len(other.declarations.functions) > _SURFACE_BOUND:
        out.append(
            f"{len(other.declarations.functions)} functions kept (target system surface retained)"
        )
    return out


_MUTANTS = {
    # extraction.emulated_compiler_builtin_absent_from_frontend, reverted.
    "no_preamble": "import abicheck.extract.castxml_header_compat as c\nc.CASTXML_HEADER_PREAMBLE = ''\n",
    # extraction.linker_summary_flag_read_as_the_fact, reverted (in-process).
    # scoping.system_header_layout_unrecognized, reverted.
    "no_cross_sysroot": (
        "import abicheck.extract.system_header_layout as l, abicheck.extract.declaration_provenance as p\n"
        "l._cross_sysroot_includes = p._cross_sysroot_includes = lambda segs: []\n"
    ),
}

_needs_tools = pytest.mark.skipif(
    not (
        _CASTXML
        and shutil.which("gcc")
        and shutil.which("g++")
        and _available_targets()
    ),
    reason="needs castxml, gcc/g++ and an aarch64-linux-gnu cross toolchain",
)


@pytest.mark.integration
@_needs_tools
@pytest.mark.parametrize("hs", HEADER_SETS, ids=lambda h: h.name)
@pytest.mark.parametrize("target", _available_targets() or ["aarch64"])
def test_target_parity(hs: HeaderSet, target: str, tmp_path: Path) -> None:
    host = _dump(tmp_path, hs, None)
    assert host is not None, "the host-target dump must succeed"
    assert _owned_surface(host), "vacuity guard: the owned surface is non-empty"
    assert not parity_violations(host, host)
    assert not parity_violations(host, _dump(tmp_path, hs, target))


@pytest.mark.integration
@_needs_tools
def test_seeded_mutant_missing_builtin_preamble_is_reported(tmp_path: Path) -> None:
    hs = HEADER_SETS[0]
    host = _dump(tmp_path, hs, None)
    assert parity_violations(host, _dump(tmp_path, hs, "aarch64", mutant="no_preamble"))


@pytest.mark.integration
@_needs_tools
def test_seeded_mutant_unrecognized_cross_sysroot_is_reported(tmp_path: Path) -> None:
    hs = HEADER_SETS[2]  # C: parses without the preamble, so only scoping differs
    host = _dump(tmp_path, hs, None)
    found = parity_violations(
        host, _dump(tmp_path, hs, "aarch64", mutant="no_cross_sysroot")
    )
    assert any("target system surface retained" in v for v in found), found


# -- Artifact facts: static TLS per TLS model, per target ---------------------

_TLS_SRC = "__thread int counter;\nint bump(void) { return ++counter; }\n"
_TLS_MODELS = ("global-dynamic", "local-dynamic", "initial-exec")


def _static_tls_by_target(tmp: Path) -> dict[tuple[str, str], bool]:
    from abicheck.elf_metadata import parse_elf_metadata

    src = tmp / "tls.c"
    src.write_text(_TLS_SRC)
    facts: dict[tuple[str, str], bool] = {}
    for target, cc in (
        ("host", "gcc"),
        *((t, _CROSS[t][0]) for t in _available_targets()),
    ):
        for model in _TLS_MODELS:
            lib = tmp / f"lib-{target}-{model}.so"
            subprocess.run(
                [
                    cc,
                    "-shared",
                    "-fPIC",
                    "-O1",
                    f"-ftls-model={model}",
                    str(src),
                    "-o",
                    str(lib),
                ],
                check=True,
            )
            facts[(target, model)] = parse_elf_metadata(lib).has_static_tls
    return facts


def tls_parity_violations(facts: dict[tuple[str, str], bool]) -> list[str]:
    out = []
    for model in _TLS_MODELS:
        values = {t: v for (t, m), v in facts.items() if m == model}
        if len(set(values.values())) > 1:
            out.append(f"{model}: {values}")
    return out


_tls_tools = pytest.mark.skipif(
    not (shutil.which("gcc") and _available_targets()),
    reason="needs gcc and an aarch64-linux-gnu cross toolchain",
)


@pytest.mark.integration
@_tls_tools
def test_static_tls_fact_parity_across_targets(tmp_path: Path) -> None:
    facts = _static_tls_by_target(tmp_path)
    # Vacuity guard: the matrix holds both answers, so agreement is not trivial.
    assert set(facts.values()) == {True, False}, facts
    assert not tls_parity_violations(facts)


@pytest.mark.integration
@_tls_tools
def test_seeded_mutant_flag_only_static_tls_is_reported(
    tmp_path: Path, monkeypatch
) -> None:
    import abicheck.elf_metadata as em

    monkeypatch.setattr(em, "has_static_tls_relocation", lambda elf: False)
    assert tls_parity_violations(_static_tls_by_target(tmp_path))


# -- A header the frontend rejects, inside a directory dump --------------------
#
# extraction.aggregate_layout_inverted_by_line: the castxml aggregate gained a
# compatibility-preamble include on its first line (the F8 builtin fix), and
# the unparseable-header fallback still mapped aggregate line N to header N-1,
# so it dropped the healthy header and the directory dump failed -- on every
# target, the host included. The oracle is the same owned surface: a
# directory holding the library header plus one header the frontend rejects
# must yield exactly what the library header alone yields.

_REJECTED_HEADER = '#pragma once\n#error "Unsupported compiler"\n'

_MUTANTS["aggregate_line_attribution"] = (
    "import abicheck.extract.unparseable_header_fallback as u\n"
    "_orig = u._attribute\n"
    "def _by_line(located, index):\n"
    "    f, line = located[0]\n"
    "    if len(located) > 1 and u._norm(f) not in index:\n"
    "        return line - 1 if 1 <= line <= len(index) else None\n"
    "    return _orig(located, index)\n"
    "u._attribute = _by_line\n"
)


def _dump_dir(tmp: Path, target: str | None, mutant: str | None = None):
    """``abicheck dump -H <dir>`` over the library header plus a rejected one."""
    hs = HEADER_SETS[0]
    work = tmp / f"dir-{target or 'host'}-{mutant or 'real'}"
    include = work / "include"
    include.mkdir(parents=True)
    header, src = _write_case(work, hs)
    shutil.move(str(header), include / header.name)
    src.write_text(
        src.read_text().replace('#include "api.hpp"', '#include "include/api.hpp"')
    )
    (include / "zz_rejected.hpp").write_text(_REJECTED_HEADER)
    shim = _shim(tmp, target)
    lib = work / "libapi.so"
    subprocess.run(
        [
            str(shim / "g++") if shim else "g++",
            "-shared",
            "-fPIC",
            str(src),
            "-o",
            str(lib),
        ],
        check=True,
    )
    env = {**os.environ, "XDG_CACHE_HOME": str(work / "cache")}
    if shim:
        env["PATH"] = f"{shim}{os.pathsep}{env['PATH']}"
    if mutant:
        site = work / "site"
        site.mkdir()
        (site / "sitecustomize.py").write_text(
            _MUTANTS[mutant]
            + f"\nimport pathlib\npathlib.Path({str(work / 'mutant-ran')!r}).touch()\n"
        )
        env["PYTHONPATH"] = f"{site}{os.pathsep}{env.get('PYTHONPATH', '')}"
    out = work / "snap.json"
    r = subprocess.run(
        abicheck_command(
            "dump",
            str(lib),
            "-H",
            str(include),
            "-o",
            str(out),
        ),
        capture_output=True,
        text=True,
        env=env,
    )
    if mutant:
        assert (work / "mutant-ran").exists(), (
            "the seeded mutant never loaded; the check would be vacuous"
        )
    return load_snapshot(out) if r.returncode == 0 else None


_dir_tools = pytest.mark.skipif(
    not (_CASTXML and shutil.which("g++")), reason="needs castxml and g++"
)


def rejected_header_violations(alone, in_dir) -> list[str]:
    """The oracle: the directory dump must yield what the library header alone
    yields -- the same owned surface and the same declaration count. Relative
    to *alone*, not to `_SURFACE_BOUND`: how much toolchain surface a dump
    keeps is the scoping question the other cells ask (and is not filtered
    for MinGW, docs/contribute/known-gaps.md), not this one."""
    if in_dir is None:
        return ["directory dump failed"]
    out = []
    if _owned_surface(in_dir) != _owned_surface(alone):
        out.append(
            f"owned surface differs: {sorted(_owned_surface(alone) ^ _owned_surface(in_dir))}"
        )
    n_alone, n_dir = (
        len(alone.declarations.functions),
        len(in_dir.declarations.functions),
    )
    if n_dir != n_alone:
        out.append(f"{n_dir} functions in the directory dump, {n_alone} alone")
    return out


@pytest.mark.integration
@_dir_tools
@pytest.mark.parametrize(
    "target", [None, *_available_targets()], ids=lambda t: t or "host"
)
def test_rejected_header_in_a_directory_keeps_the_owned_surface(
    target: str | None, tmp_path: Path
) -> None:
    alone = _dump(tmp_path, HEADER_SETS[0], target)
    assert alone is not None and _owned_surface(alone), "vacuity guard"
    assert not rejected_header_violations(alone, alone)
    assert not rejected_header_violations(alone, _dump_dir(tmp_path, target))


@pytest.mark.integration
@_dir_tools
def test_seeded_mutant_aggregate_line_attribution_is_reported(tmp_path: Path) -> None:
    alone = _dump(tmp_path, HEADER_SETS[0], None)
    assert rejected_header_violations(
        alone, _dump_dir(tmp_path, None, mutant="aggregate_line_attribution")
    )


# -- Header-backend parity: clang records the layout castxml records ----------
#
# ``extraction.backend_fact_family_parity``: the same headers through the clang
# header backend must carry the record sizes and field offsets castxml reads
# from its own Clang, with no DWARF to fall back on (the library is built
# without -g). Oracle: the castxml dump of the same headers, read through
# ``load_snapshot``. Seeded mutant: a failing companion layout tool disables the
# built-in pass, and the oracle must report the missing layout.

_BACKEND_HEADER = """#pragma once
#include <memory>
namespace ns {
struct Impl;
template <class T> using pimpl = std::shared_ptr<T>;
class Base { public: virtual ~Base(); int id; char tag; };
class Derived : public Base { public: short s; double d; void f(); };
template <class T> struct Box { T a; char b; T c; long get() const; };
extern template struct Box<long>;
struct Holder { pimpl<Impl> impl; int n; };
Holder* make();
}
"""
_BACKEND_SRC = """#include "api.hpp"
namespace ns {
struct Impl {};
Base::~Base() {}
void Derived::f() {}
template <class T> long Box<T>::get() const { return 0; }
template struct Box<long>;
Holder* make() { return new Holder; }
}
"""
_BACKEND_RECORDS = ("ns::Base", "ns::Derived", "ns::Box<long>", "ns::Holder")


def _backend_dump(tmp: Path, frontend: str, env_extra: dict[str, str] | None = None):
    work = tmp / f"backend-{frontend}-{len(env_extra or {})}"
    work.mkdir()
    (work / "api.hpp").write_text(_BACKEND_HEADER, encoding="utf-8")
    (work / "api.cpp").write_text(_BACKEND_SRC, encoding="utf-8")
    lib = work / "libapi.so"
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-shared",
            "-fPIC",
            str(work / "api.cpp"),
            "-o",
            str(lib),
        ],
        check=True,
    )
    env = {**os.environ, "XDG_CACHE_HOME": str(work / "cache")}
    env["ABICHECK_AST_FRONTEND"] = frontend
    env.pop("ABICHECK_CLANG_LAYOUT_TOOL", None)
    env.update(env_extra or {})
    out = work / "snap.json"
    subprocess.run(
        abicheck_command("dump", lib, "-H", work / "api.hpp", "-o", out),
        check=True,
        capture_output=True,
        env=env,
    )
    return load_snapshot(out)


def backend_layout_violations(oracle, candidate) -> list[str]:
    """Owned records whose size or field offsets differ from the oracle's."""

    def table(snap):
        return {(t.qualified_name or t.name): t for t in snap.declarations.types}

    want, got = table(oracle), table(candidate)
    out: list[str] = []
    for name in _BACKEND_RECORDS:
        ref, rec = want.get(name), got.get(name)
        if ref is None:
            out.append(f"{name}: absent from the oracle")
            continue
        if rec is None:
            out.append(f"{name}: no record")
            continue
        if rec.size_bits != ref.size_bits:
            out.append(f"{name}: size {rec.size_bits} != {ref.size_bits}")
        ref_off = {f.name: f.offset_bits for f in ref.fields}
        for missing in sorted(set(ref_off) - {f.name for f in rec.fields}):
            out.append(f"{name}::{missing}: missing from the candidate")
        for f in rec.fields:
            if f.offset_bits != ref_off.get(f.name):
                out.append(
                    f"{name}::{f.name}: offset {f.offset_bits} != {ref_off.get(f.name)}"
                )
    return out


_needs_backends = pytest.mark.skipif(
    _CASTXML is None or shutil.which("clang++") is None or shutil.which("g++") is None,
    reason="needs castxml, clang++ and g++",
)


@pytest.mark.integration
@_needs_backends
def test_clang_backend_layout_matches_castxml(tmp_path: Path) -> None:
    oracle = _backend_dump(tmp_path, "castxml")
    assert all(
        t.size_bits
        for t in oracle.declarations.types
        if (t.qualified_name or t.name) in _BACKEND_RECORDS
    ), "vacuity guard: castxml sizes every owned record"
    clang = _backend_dump(tmp_path, "clang")
    assert backend_layout_violations(oracle, clang) == []
    holder = next(t for t in clang.declarations.types if t.name == "Holder")
    impl = next(f for f in holder.fields if f.name == "impl")
    # The alias template is recorded by its target, as castxml records it.
    assert "shared_ptr<" in impl.type and "pimpl" not in impl.type, impl.type


@pytest.mark.integration
@_needs_backends
def test_seeded_mutant_disabled_clang_layout_pass_is_reported(tmp_path: Path) -> None:
    oracle = _backend_dump(tmp_path, "castxml")
    mutant = _backend_dump(
        tmp_path,
        "clang",
        {"ABICHECK_CLANG_LAYOUT_TOOL": shutil.which("false") or "/bin/false"},
    )
    found = backend_layout_violations(oracle, mutant)
    assert any("size None" in v for v in found), found


# -- Header-backend parity: a leak is decided alike from either spelling ------
#
# ``evidence.detector_answer_depends_on_frontend_spelling``: the same v1 -> v2
# headers, compared through castxml and through clang, must report the same
# internal-type leaks. castxml spells a reference as its bare leaf (with slot
# identities), clang as the header wrote it (``detail::Impl``); the shapes are
# the ones each backend once missed: an internal record sharing its leaf with a
# public one (both), and an internal type returned by value (clang).
# Oracle: the leak set the headers imply, by record leaf. Seeded mutant: a
# leak walk that matches spellings instead of resolving them.

_LEAK_HEADER = """#pragma once
namespace lib {
namespace detail { struct Impl { int x;%s }; struct Ret { int r;%s }; }
struct Impl { int pub; };
struct Holder { detail::Impl impl; Impl other; };
Holder* get_holder();
detail::Ret make();
}
"""
_LEAK_SRC = """#include "api.hpp"
namespace lib { Holder* get_holder() { return 0; } detail::Ret make() { return {}; } }
"""
_LEAK_EXPECTED = {"Impl", "Ret"}
_MUTANTS["spelling_matched_leak_walk"] = (
    "import abicheck.model.type_spelling_resolve as r\n"
    "r.TypeResolver.resolve = lambda self, spelling, *a, **k: spelling\n"
)


def _leak_compare(tmp: Path, frontend: str, mutant: str | None = None) -> set[str]:
    work = tmp / f"leak-{frontend}-{mutant or 'real'}"
    libs = []
    for version, extra in (("v1", ""), ("v2", " int added;")):
        side = work / version
        side.mkdir(parents=True)
        (side / "api.hpp").write_text(_LEAK_HEADER % (extra, extra), encoding="utf-8")
        (side / "api.cpp").write_text(_LEAK_SRC, encoding="utf-8")
        lib = side / "libapi.so"
        subprocess.run(
            ["g++", "-shared", "-fPIC", str(side / "api.cpp"), "-o", str(lib)],
            check=True,
        )
        libs.append(lib)
    env = {**os.environ, "XDG_CACHE_HOME": str(work / "cache")}
    env["ABICHECK_AST_FRONTEND"] = frontend
    if mutant:
        site = work / "site"
        site.mkdir()
        (site / "sitecustomize.py").write_text(
            _MUTANTS[mutant]
            + f"\nimport pathlib\npathlib.Path({str(work / 'mutant-ran')!r}).touch()\n"
        )
        env["PYTHONPATH"] = f"{site}{os.pathsep}{env.get('PYTHONPATH', '')}"
    out = work / "report.json"
    subprocess.run(
        abicheck_command(
            "compare",
            libs[0],
            libs[1],
            "--header",
            f"old={work / 'v1' / 'api.hpp'}",
            "--header",
            f"new={work / 'v2' / 'api.hpp'}",
            "-o",
            f"json={out}",
        ),
        capture_output=True,
        env=env,
    )
    if mutant:
        assert (work / "mutant-ran").exists(), "the seeded mutant never loaded"
    import json

    report = json.loads(out.read_text(encoding="utf-8"))
    return {
        c["symbol"].rsplit("::", 1)[-1]
        for c in report.get("changes", [])
        if c["kind"] == "internal_type_leaks_via_public_api"
    }


def leak_parity_violations(found: set[str]) -> list[str]:
    """Expected leaks the run did not report."""
    return [f"{name}: no leak reported" for name in sorted(_LEAK_EXPECTED - found)]


@pytest.mark.integration
@_needs_backends
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_internal_leaks_match_across_header_backends(
    tmp_path: Path, frontend: str
) -> None:
    assert leak_parity_violations(_leak_compare(tmp_path, frontend)) == []


@pytest.mark.integration
@_needs_backends
def test_seeded_mutant_spelling_matched_leak_walk_is_reported(tmp_path: Path) -> None:
    found = leak_parity_violations(
        _leak_compare(tmp_path, "clang", "spelling_matched_leak_walk")
    )
    assert "Ret: no leak reported" in found, found


# --- clang AST-shape drift (extraction.clang_ast_shape_version_drift) -------
#
# A typedef'd anonymous struct/enum reaches the clang backend through a link
# clang <= 21 and clang >= 22 spell differently (ElaboratedType.ownedTagDecl
# vs an isTagOwned tag type). Whatever clang is on PATH, the clang backend
# must name and fill these exactly as castxml does from the same C header;
# the clang-latest CI lane runs this cell against the newest released LLVM.

_C_ANON_HEADER = """\
typedef struct { int x; int y; } point_t;
typedef enum { LVL_OFF, LVL_ON, LVL_AUTO } level_t;
typedef struct { point_t a; level_t lvl; unsigned char tag; } span_t;
extern point_t origin;
level_t span_level(span_t s);
"""
_C_ANON_SRC = """\
#include "api.h"
point_t origin;
level_t span_level(span_t s) { return s.lvl; }
"""


def _c_anon_dump(tmp_path: Path, frontend: str):
    work = tmp_path / f"c-{frontend}"
    work.mkdir()
    (work / "api.h").write_text(_C_ANON_HEADER, encoding="utf-8")
    (work / "api.c").write_text(_C_ANON_SRC, encoding="utf-8")
    lib = work / "libapi.so"
    subprocess.run(
        ["gcc", "-shared", "-fPIC", f"-I{work}", str(work / "api.c"), "-o", str(lib)],
        check=True,
    )
    env = {**os.environ, "XDG_CACHE_HOME": str(work / "cache")}
    env["ABICHECK_AST_FRONTEND"] = frontend
    out = work / "snap.json"
    subprocess.run(
        abicheck_command("dump", lib, "-H", work / "api.h", "-o", out),
        check=True,
        capture_output=True,
        env=env,
    )
    snap = load_snapshot(out)
    records = {t.name: [f.name for f in t.fields] for t in snap.declarations.types}
    enums = {e.name: [m.name for m in e.members] for e in snap.declarations.enums}
    return records, enums


@pytest.mark.integration
@pytest.mark.skipif(
    _CASTXML is None or shutil.which("clang") is None or shutil.which("gcc") is None,
    reason="needs castxml, clang and gcc",
)
def test_clang_backend_names_typedef_anonymous_tags_like_castxml(
    tmp_path: Path,
) -> None:
    want_records, want_enums = _c_anon_dump(tmp_path, "castxml")
    # Vacuity guard: the oracle itself names every typedef'd anonymous tag.
    assert {"point_t", "span_t"} <= set(want_records), want_records
    assert want_enums.get("level_t") == ["LVL_OFF", "LVL_ON", "LVL_AUTO"]
    assert want_records["point_t"] == ["x", "y"], want_records
    assert want_records["span_t"] == ["a", "lvl", "tag"], want_records
    got_records, got_enums = _c_anon_dump(tmp_path, "clang")
    for name in ("point_t", "span_t"):
        assert got_records.get(name) == want_records[name], (name, got_records)
    assert got_enums.get("level_t") == want_enums["level_t"], got_enums


# ── Install-layout cell: extraction.inferred_include_root_shadows_system_header
# The same header installed flat or under include/<pkg>/ beside libc-named
# siblings (protobuf ships include/google/protobuf/endian.h) yields the same
# surface. The sibling is an #error, so a shadowed <endian.h> fails the dump.
_LAYOUT_HEADER = "#include <sys/types.h>\n#include <string.h>\nint lay_api(size_t n);\n"


def _layout_dump(tmp_path: Path, nested: bool) -> set[str]:
    root = tmp_path / ("nested" if nested else "flat")
    hdr_dir = root / "include" / "pkg" if nested else root / "flat"
    hdr_dir.mkdir(parents=True)
    hdr = hdr_dir / "api.h"
    hdr.write_text(_LAYOUT_HEADER)
    if nested:
        for name in ("endian.h", "string.h"):
            (hdr_dir / name).write_text(f'#error "{name} shadowed the libc header"\n')
    src = root / "api.c"
    src.write_text("#include <stddef.h>\nint lay_api(size_t n) { return (int)n; }\n")
    lib = root / "libapi.so"
    subprocess.run(["gcc", "-shared", "-fPIC", "-o", str(lib), str(src)], check=True)
    out = root / "snap.json"
    proc = subprocess.run(
        abicheck_command("dump", lib, "-H", hdr, "-o", out),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return {f.name for f in load_snapshot(out).declarations.functions}


@pytest.mark.integration
@pytest.mark.skipif(
    _CASTXML is None or shutil.which("gcc") is None or os.name == "nt",
    reason="needs castxml and gcc on an ELF host",
)
def test_install_layout_parity_with_libc_named_siblings(tmp_path: Path) -> None:
    flat = _layout_dump(tmp_path, nested=False)
    assert "lay_api" in flat  # vacuity guard: the oracle parsed the header
    assert _layout_dump(tmp_path, nested=True) == flat


# A pure interface has no key function. No exported _ZTV or debug layout
# tells the checker which slot the caller uses, but the old client can.
@pytest.mark.integration
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux ELF loader")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.parametrize(
    ("declaration", "mangled"),
    [
        ("operator int() const", "_ZNK6WidgetcviEv"),
        ("int operator()() const", "_ZNK6WidgetclEv"),
    ],
)
def test_virtual_operator_dispatch(
    tmp_path: Path, frontend: str, declaration: str, mangled: str
) -> None:
    driver = "clang++" if frontend == "clang" else "castxml"
    if not all(shutil.which(tool) for tool in ("g++", driver)):
        pytest.skip(f"needs g++ and {driver}")
    client = tmp_path / "client"
    env = abicheck_env(
        {"ABICHECK_AST_FRONTEND": frontend, "XDG_CACHE_HOME": str(tmp_path / "cache")}
    )
    for version, result in (("old", "11"), ("control", "11"), ("new", "22")):
        work = tmp_path / version
        work.mkdir()
        methods = ["virtual int read() const = 0;", f"virtual {declaration} = 0;"]
        if version == "new":
            methods.reverse()
        header = work / "api.hpp"
        header.write_text(
            "struct Widget { "
            + " ".join(methods)
            + ' };\nextern "C" int get(Widget*);\n',
            encoding="utf-8",
        )
        extra = (
            "__attribute__((used)) static int data=7;" if version == "control" else ""
        )
        (work / "lib.cpp").write_text(
            '#include "api.hpp"\nint get(Widget* p){return p->read();}\n' + extra,
            encoding="utf-8",
        )
        lib = work / "libapi.so"
        cxx = ["g++", "-std=c++17", "-O2", "-s", "-g0"]
        subprocess.run(
            [*cxx, "-fPIC", "-shared", "lib.cpp", "-o", lib], cwd=work, check=True
        )
        if version == "old":
            (work / "client.cpp").write_text(
                '#include "api.hpp"\n#include <cstdio>\n'
                "struct Impl : Widget { int read() const override {return 11;} "
                + declaration
                + ' override {return 22;} };\nint main(){Impl w; std::printf("%d", get(&w));}\n',
                encoding="utf-8",
            )
            subprocess.run(
                [*cxx, "client.cpp", "-L.", "-lapi", "-o", client], cwd=work, check=True
            )
        assert (
            subprocess.check_output(
                [client], env={**env, "LD_LIBRARY_PATH": str(work)}, text=True
            )
            == result
        )
        snap = tmp_path / f"{version}.json"
        subprocess.run(
            abicheck_command("dump", lib, "-H", header, "-o", snap),
            env=env,
            check=True,
            capture_output=True,
        )
        if version == "old":
            continue
        out = work / "report.json"
        proc = subprocess.run(
            abicheck_command(
                "compare", tmp_path / "old.json", snap, "-o", f"json={out}"
            ),
            env=env,
            capture_output=True,
        )
        report = json.loads(out.read_text(encoding="utf-8"))
        assert set(report["evidence_tiers"]) == {"elf", "header"}
        if version == "control":
            assert report["changes"] == []
            assert report["verdict"] == "NO_CHANGE"
            assert proc.returncode == 0
        else:
            assert report["verdict"] == "BREAKING"
            assert proc.returncode == 4
            assert {"Widget", mangled, "_ZNK6Widget4readEv"} <= {
                c["symbol"]
                for c in report["changes"]
                if c["kind"] == "type_vtable_changed"
            }
