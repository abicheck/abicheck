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

"""The clang header frontend parses for the C++ ABI the binary was built with.

Bug class ``extraction.header_dialect_not_recovered_from_binary``. A Windows
clang defaults to ``*-windows-msvc``. Parsing a MinGW (Itanium-ABI) DLL's
headers for that target mangled every declaration MSVC-style, none matched an
export, and ``--ast-frontend clang`` reported nothing for the whole surface
(13 cells of ``test_one_change_one_finding_matrix`` on windows-latest).

* an exhaustive small domain over clang's default triple x the exports' ABI x
  an explicit target x the GNU probe compiler's triple, against a rule table
  written here (not the implementation's helpers);
* the include-probe rule the injected target relies on: a ``--target`` naming
  the probe compiler's own triple keeps its system include dirs, any other
  target still suppresses them;
* end to end, on any host with clang + lld: a ``clang`` wrapper whose default
  is ``x86_64-pc-windows-msvc`` stands in for a Windows clang, a real
  windows-gnu DLL is compared through the CLI under ``ABICHECK_AST_FRONTEND=
  clang``, and the struct change must be reported.
"""

from __future__ import annotations

import itertools
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

import abicheck.extract.headers.clang.abi_target as abi_target
from abicheck.extract.headers import sysinc
from abicheck.model import AbiSnapshot, Fact, Function
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol
from abicheck.model.macho_facts import MachoExport, MachoMetadata
from abicheck.model.pe_facts import PeExport, PeMetadata

#: Looks into the stored entries, so the store is kept (it is off by default).
pytestmark = pytest.mark.usefixtures("persistent_cache")

_DEFAULTS = {
    "x86_64-pc-windows-msvc": ("x86_64", "msvc"),
    "x86_64-w64-windows-gnu": ("x86_64", "gnu"),
    "aarch64-pc-windows-msvc": ("aarch64", "msvc"),
    "x86_64-pc-linux-gnu": ("x86_64", None),
    "arm64-apple-macosx14.0.0": ("arm64", None),
}
_EXPORTS = {
    "itanium": ("_Z4keepi", "plain_c"),
    "itanium32": ("__Z4keepi",),
    "msvc": ("?keep@@YAHH@Z", "plain_c"),
    "c_only": ("plain_c", "other_c"),
    "mixed": ("_Z4keepi", "?keep@@YAHH@Z"),
}
_PROBES = (None, "x86_64-w64-mingw32", "x86_64-pc-linux-gnu", "i686-w64-mingw32")
#: A named target, and the two forms that may hide one in a file.
_EXPLICIT = (
    (),
    ("--target=riscv64-unknown-linux-gnu",),
    ("@flags.rsp",),
    ("--config=cross.cfg",),
)


def _oracle(
    default: str, exports: str, explicit: bool, probe: str | None
) -> str | None:
    """The rule, stated from the problem: change only a Windows default whose
    ABI disagrees with what the exports are mangled for, and only when the
    caller named no target and passed no file that could name one. Keep the
    default's architecture."""
    arch, env = _DEFAULTS[default]
    stated = {"itanium": "gnu", "itanium32": "gnu", "msvc": "msvc"}.get(exports)
    if explicit or env is None or stated is None or stated == env:
        return None
    if stated == "msvc":
        return f"--target={arch}-pc-windows-msvc"
    if probe is not None and probe.startswith(f"{arch}-") and "mingw" in probe:
        return f"--target={probe}"
    return f"--target={arch}-w64-windows-gnu"


@pytest.mark.parametrize("declared", [False, True])
@pytest.mark.parametrize("platform", ["pe", "elf", "macho"])
def test_the_binarys_abi_is_read_from_exports_no_header_declares(
    platform: str, declared: bool
) -> None:
    """The graph parse used only the declared exports. With none of them in the
    header it took clang's own default ABI, unlike the primary pass."""
    metadata = {
        "pe": lambda: PeMetadata(exports=[PeExport(name="_Z1fv", ordinal=1)]),
        "elf": lambda: ElfMetadata(symbols=[ElfSymbol(name="_Z1fv")]),
        "macho": lambda: MachoMetadata(exports=[MachoExport(name="_Z1fv")]),
    }[platform]()
    own = Function(name="g", mangled="?g@@YAXXZ", return_type="void")
    own.binary_exported_fact = Fact.present(False)
    functions = [own]
    if declared:
        functions.append(Function(name="f", mangled="_Z1fv", return_type="void"))
    snap = AbiSnapshot(
        library="l", version="1", functions=functions, **{platform: metadata}
    )
    names = abi_target.binary_exported_names(snap)
    assert names == {"_Z1fv"}
    assert abi_target.exported_cxx_abi(names) == "itanium"


@pytest.mark.parametrize(
    ("default", "exports", "explicit", "probe"),
    list(itertools.product(_DEFAULTS, _EXPORTS, _EXPLICIT, _PROBES)),
)
def test_target_follows_the_binary_abi(
    default: str,
    exports: str,
    explicit: tuple[str, ...],
    probe: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        abi_target, "_resolved_tool", lambda exe: (exe, Path(exe), None, "d")
    )
    monkeypatch.setattr(abi_target, "_default_triple", lambda sel, dig: default)
    monkeypatch.setattr(abi_target, "_tool_target_triple", lambda sel, dig: probe)
    got = abi_target.binary_abi_target_token(
        clang_bin="clang++",
        exported=_EXPORTS[exports],
        gcc_options=None,
        gcc_option_tokens=explicit,
        probe_cc="g++" if probe is not None else None,
    )
    assert got == _oracle(default, exports, bool(explicit), probe)


@pytest.mark.parametrize(
    ("tokens", "own", "suppressed"),
    [
        (("--target=x86_64-w64-mingw32",), "x86_64-w64-mingw32", False),
        (("--target=x86_64-w64-mingw32",), "x86_64-pc-linux-gnu", True),
        (("--target=aarch64-linux-gnu",), "x86_64-w64-mingw32", True),
        (("--target=x86_64-w64-mingw32", "--sysroot=/x"), "x86_64-w64-mingw32", True),
        (("-target", "x86_64-w64-mingw32"), "x86_64-w64-mingw32", True),
        ((), None, False),
    ],
)
def test_only_the_probe_compilers_own_target_keeps_its_include_dirs(
    tokens: tuple[str, ...], own: str | None, suppressed: bool
) -> None:
    assert sysinc._pass_through_suppresses_probe(None, tokens, own) is suppressed


# ── end to end: a Windows-default clang over a MinGW-ABI DLL ──────────────


def _windows_default_clang(tmp: Path) -> Path | None:
    """A ``clang``/``clang++`` pair on a fresh PATH dir that behaves like a
    Windows clang: default target ``x86_64-pc-windows-msvc``, overridable by a
    later ``--target`` exactly as clang's last-wins rule allows."""
    real = shutil.which("clang++")
    if real is None or sys.platform == "win32":
        return None
    bindir = tmp / "winclang"
    bindir.mkdir()
    for name in ("clang", "clang++"):
        wrapper = bindir / name
        target = shutil.which(name) or real
        wrapper.write_text(
            f'#!/bin/sh\nexec "{target}" --target=x86_64-pc-windows-msvc "$@"\n',
            encoding="utf-8",
        )
        wrapper.chmod(wrapper.stat().st_mode | stat.S_IEXEC)
    return bindir


def _build_mingw_dll(side: Path, header: str, impl: str) -> None:
    side.mkdir(parents=True)
    (side / "widget.h").write_text("#pragma once\n" + header, encoding="utf-8")
    src = side / "widget.cpp"
    src.write_text(
        '#include "widget.h"\n' + impl + 'extern "C" int DllMainCRTStartup'
        "(void *a, unsigned b, void *c) { return 1; }\n",
        encoding="utf-8",
    )
    cmd = [
        "/usr/bin/env",
        "-i",
        f"PATH={os.environ.get('PATH', '')}",
        shutil.which("clang++") or "clang++",
        "--target=x86_64-w64-windows-gnu",
        "-shared",
        "-nostdlib",
        "-fuse-ld=lld",
        "-Wl,--export-all-symbols",
        f"-I{side}",
        "-o",
        str(side / "libwidget.dll"),
        str(src),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    assert proc.returncode == 0, (cmd, proc.stderr)


@pytest.mark.integration
def test_clang_frontend_reports_a_mingw_dlls_struct_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not (shutil.which("clang++") and shutil.which("ld.lld")):
        pytest.skip("needs clang++ and ld.lld")
    bindir = _windows_default_clang(tmp_path)
    if bindir is None:
        pytest.skip("emulates a Windows clang on a POSIX host")
    keep = ("int keep(int x);\n", "int keep(int x) { return x + 1; }\n")
    old, new = tmp_path / "v1", tmp_path / "v2"
    _build_mingw_dll(old, keep[0] + "struct S_add { int a; };\n", keep[1])
    _build_mingw_dll(new, keep[0] + "struct S_add { int a; int fld_add; };\n", keep[1])
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("ABICHECK_AST_FRONTEND", "clang")
    abi_target._default_triple.cache_clear()  # the wrapper is a new clang

    from abicheck.cli import main

    report = tmp_path / "report.json"
    result = CliRunner().invoke(
        main,
        [
            "compare",
            str(old / "libwidget.dll"),
            str(new / "libwidget.dll"),
            "-H",
            f"old={old / 'widget.h'}",
            "-H",
            f"new={new / 'widget.h'}",
            # Judge every declaration, as the one-change matrix does: the
            # struct is reachable from no export, so the default contract
            # would scope it out on every target.
            "--contract",
            "all",
            "-o",
            f"json={report}",
        ],
        catch_exceptions=False,
    )
    assert report.exists(), result.output
    kinds = {c["kind"] for c in json.loads(report.read_text())["changes"]}
    assert "type_field_added_compatible" in kinds, (sorted(kinds), result.output)


@pytest.mark.integration
def test_header_graph_attach_parses_for_the_same_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The header-graph attach reuses the primary pass's AST: one clang
    cache entry per side. Only the primary pass used to append the binary's
    ``--target``, so on a Windows clang the attach parsed every header again
    under a second key (4 entries for one compare)."""
    if not (shutil.which("clang++") and shutil.which("ld.lld")):
        pytest.skip("needs clang++ and ld.lld")
    bindir = _windows_default_clang(tmp_path)
    if bindir is None:
        pytest.skip("emulates a Windows clang on a POSIX host")
    keep = ("int keep(int x);\n", "int keep(int x) { return x + 1; }\n")
    old, new = tmp_path / "v1", tmp_path / "v2"
    for side in (old, new):
        _build_mingw_dll(side, keep[0], keep[1])
        (side / "extra.h").write_text("#pragma once\nstruct E { int a; };\n")
    cache = tmp_path / "cache"
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("ABICHECK_AST_FRONTEND", "clang")
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    abi_target._default_triple.cache_clear()

    from abicheck.cli import main

    args = ["compare", str(old / "libwidget.dll"), str(new / "libwidget.dll")]
    for label, side in (("old", old), ("new", new)):
        args += ["-H", f"{label}={side}"]
    result = CliRunner().invoke(main, args, catch_exceptions=False)
    assert result.exit_code == 0, result.output
    entries = [
        p
        for p in cache.rglob("clang/*.json")
        if not p.name.endswith(".projection.json")
    ]
    assert len(entries) == 2, sorted(p.name for p in entries)


def test_attach_appends_the_target_after_the_deferred_roots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The primary pass orders its tokens (caller, deferred roots, target);
    the attach must produce the same sequence, or the two parses key apart."""
    from abicheck.compile_context import CompileContext

    monkeypatch.setattr(
        abi_target,
        "binary_abi_target_token",
        lambda **_: "--target=x86_64-w64-windows-gnu",
    )
    cc = CompileContext(gcc_option_tokens=("-DFOO",))
    deferred = ("-isystem", "/inc/root")
    tokens = abi_target.binary_abi_tokens(
        cc, False, (*cc.gcc_option_tokens, *deferred), frozenset({"_Z4keepi"})
    )
    assert tokens == (
        "-DFOO",
        "-isystem",
        "/inc/root",
        "--target=x86_64-w64-windows-gnu",
    )


def test_attach_without_a_clang_keeps_its_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A castxml-only host has no clang to resolve; the attach's parse then
    fails inside its own degradation path instead of the dump failing here."""
    from abicheck.compile_context import CompileContext
    from abicheck.errors import SnapshotError
    from abicheck.extract import compiler_driver

    def no_clang(*_a: object, **_k: object) -> str:
        raise SnapshotError("clang not found")

    monkeypatch.setattr(compiler_driver, "resolve_clang_bin", no_clang)
    cc = CompileContext()
    assert abi_target.binary_abi_tokens(cc, False, ("-DX",), frozenset({"_Z1fv"})) == (
        "-DX",
    )


@pytest.mark.parametrize(
    ("prefetched_tokens", "implied", "expected"),
    [
        (None, "--target=x86_64-pc-windows-msvc", True),  # no prefetch: acquire
        (("-DX",), "--target=x86_64-pc-windows-msvc", True),  # wrong ABI: re-acquire
        (
            ("-DX", "--target=x86_64-pc-windows-msvc"),
            "--target=x86_64-pc-windows-msvc",
            False,
        ),
        (("-DX",), None, False),  # the binary implies no target: the prefetch stands
    ],
)
def test_a_prefetch_without_the_binarys_target_is_reacquired(
    monkeypatch: pytest.MonkeyPatch,
    prefetched_tokens: tuple[str, ...] | None,
    implied: str | None,
    expected: bool,
) -> None:
    """A prefetch runs before the snapshot, so it never saw the exports: when
    they imply a target its graph would describe the wrong ABI (the prefetched
    and sequential graphs differed on windows-latest)."""
    from abicheck.compile_context import CompileContext
    from abicheck.service_header_graph_attach import HeaderGraphAst
    from abicheck.workflows.dump.header_graph_staleness import prefetch_needs_reacquire

    monkeypatch.setattr(abi_target, "binary_abi_target_token", lambda **_: implied)
    acquired = (
        None
        if prefetched_tokens is None
        else HeaderGraphAst(None, None, [], [], prefetched_tokens, True)
    )
    got = prefetch_needs_reacquire(
        acquired, "c++", "c++", CompileContext(), frozenset({"?f@@YAHH@Z"})
    )
    assert got is expected


def test_a_target_may_apply_only_on_a_windows_default_clang(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The prefetch is skipped exactly where the binary can contradict clang's
    default ABI: a Windows-default clang. The host's own clang (a non-Windows
    default here) never needs a binary target."""
    from abicheck.compile_context import CompileContext

    if not shutil.which("clang++"):
        pytest.skip("needs clang++")
    abi_target._default_triple.cache_clear()
    if sys.platform != "win32":
        assert abi_target.binary_abi_target_may_apply(CompileContext(), False) is False
    bindir = _windows_default_clang(tmp_path)
    if bindir is None:
        pytest.skip("emulates a Windows clang on a POSIX host")
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    abi_target._default_triple.cache_clear()
    assert abi_target.binary_abi_target_may_apply(CompileContext(), False) is True
    # An explicit target the caller gave always wins: nothing to infer.
    explicit = CompileContext(gcc_option_tokens=("--target=x86_64-pc-windows-msvc",))
    assert abi_target.binary_abi_target_may_apply(explicit, False) is False


@pytest.mark.parametrize(
    ("lang", "primary_mode", "prefetch_force_cpp", "expected"),
    [
        (None, "c++", False, True),  # the binary resolved C++; the prefetch ran as C
        (None, "c++", True, False),  # the prefetch already parsed as C++
        (None, "c", False, False),  # the primary pass agrees it is C
        ("c", "c++", False, False),  # an explicit language is never second-guessed
    ],
)
def test_a_prefetch_in_the_wrong_language_mode_is_reacquired(
    monkeypatch: pytest.MonkeyPatch,
    lang: str | None,
    primary_mode: str,
    prefetch_force_cpp: bool,
    expected: bool,
) -> None:
    from abicheck.compile_context import CompileContext
    from abicheck.service_header_graph_attach import HeaderGraphAst
    from abicheck.workflows.dump.header_graph_staleness import prefetch_needs_reacquire

    monkeypatch.setattr(abi_target, "binary_abi_target_token", lambda **_: None)
    acquired = HeaderGraphAst(None, None, [], [], (), prefetch_force_cpp)
    got = prefetch_needs_reacquire(
        acquired, lang, primary_mode, CompileContext(), frozenset()
    )
    assert got is expected


def test_castxml_clang_side_pass_parses_for_the_binarys_abi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """castxml's clang side pass (``noexcept``, constraints, template
    defaults) must parse for the binary's ABI like the primary clang parse:
    on a Windows clang, the MSVC default could not parse a MinGW library's
    headers once they included libstdc++, so every ``noexcept`` edit on the
    windows-latest MinGW lane read NO_CHANGE. Without a Windows default the
    tokens stay as given."""
    from xml.etree.ElementTree import fromstring

    from abicheck.errors import SnapshotError
    from abicheck.extract import compiler_driver
    from abicheck.extract.headers.castxml import clang_semantics_join as join

    header = tmp_path / "api.h"
    header.write_text("struct C { int safe() noexcept; };\n")
    root = fromstring(
        f'<CastXML><File id="f1" name="{header}"/>'
        '<Method id="_1" name="safe" mangled="_ZN1C4safeEv" file="f1"/></CastXML>'
    )
    seen: list[tuple[str, ...]] = []

    def capture(*_a: object, gcc_option_tokens: tuple[str, ...], **_k: object):
        seen.append(gcc_option_tokens)
        raise SnapshotError("stop after the command is built")

    monkeypatch.setattr(join, "clang_header_dump", capture)
    monkeypatch.setattr(compiler_driver, "resolve_clang_bin", lambda *a: "clang++")
    monkeypatch.setattr(sysinc, "_resolve_probe_compiler", lambda *a: None)
    monkeypatch.setattr(
        abi_target, "_resolved_tool", lambda exe: (exe, Path(exe), None, "d")
    )
    cases = [
        ("x86_64-pc-windows-msvc", ("-DX", "--target=x86_64-w64-windows-gnu")),
        ("x86_64-w64-windows-gnu", ("-DX",)),
        ("x86_64-pc-linux-gnu", ("-DX",)),
    ]
    for n, (default, expected) in enumerate(cases):
        monkeypatch.setattr(abi_target, "_default_triple", lambda s, d, t=default: t)
        join.join_clang_semantics(
            root,
            f"abi-target-join-{n}-{tmp_path.name}",
            headers=[header],
            extra_includes=[],
            compiler="c++",
            gcc_path=None,
            gcc_prefix=None,
            gcc_options=None,
            gcc_option_tokens=abi_target.compile_binary_abi_tokens(
                "c++",
                gcc_path=None,
                gcc_prefix=None,
                gcc_options=None,
                tokens=("-DX",),
                exported={"_ZN1C4safeEv"},
            ),
            sysroot=None,
            nostdinc=False,
            lang=None,
            extra_hash_dirs=(),
        )
        assert seen[-1] == expected, default
    assert len(seen) == len(cases)


@pytest.mark.parametrize(
    ("clang", "gnu", "cross"),
    [
        ("x86_64-pc-linux-gnu", "aarch64-linux-gnu", True),
        ("x86_64-pc-linux-gnu", "i686-linux-gnu", True),
        ("x86_64-pc-linux-gnu", "riscv64-unknown-linux-musl", True),
        ("aarch64-unknown-linux-gnu", "x86_64-linux-gnu", True),
        ("x86_64-pc-linux-gnu", "x86_64-conda-linux-gnu", False),
        ("i386-pc-linux-gnu", "i686-linux-gnu", False),
        ("x86_64-pc-linux-gnu", None, False),
        ("x86_64-pc-linux-gnu", "arm-none-eabi", False),
        ("arm64-apple-macosx14.0.0", "x86_64-linux-gnu", False),
    ],
)
@pytest.mark.parametrize("exported", [frozenset(), frozenset({"_Z1fv"})])
def test_a_cross_compiler_names_the_target(monkeypatch, clang, gnu, cross, exported):
    """It has no ``--target`` on its command line, and nothing need be exported."""
    monkeypatch.setattr(
        abi_target, "_resolved_tool", lambda tool: (tool, tool, None, "digest")
    )
    monkeypatch.setattr(abi_target, "_default_triple", lambda *_: clang)
    monkeypatch.setattr(abi_target, "_probe_gnu_triple", lambda _: gnu)
    monkeypatch.setattr(abi_target, "_supports", lambda *_: True)

    def token(*given: str, probe: str = "cross-g++") -> str | None:
        return abi_target.binary_abi_target_token(
            clang_bin="clang++",
            exported=exported,
            gcc_options=None,
            gcc_option_tokens=given,
            probe_cc=probe,
        )

    assert token() == (f"--target={gnu}" if cross else None)
    assert token("--target=mips-linux-gnu") is None
    # The system's own g++ says nothing about a clang with another default.
    assert token(probe="g++") is None and token(probe="gcc") is None


@pytest.mark.integration
@pytest.mark.parametrize("bits, pointer", [(32, 4), (64, 8)])
def test_mingw_clang_reads_layout_without_a_windows_crt(
    bits: int, pointer: int
) -> None:
    """Machine type and alignment come from Clang, even without a linker."""
    from abicheck.extract.builtin_abi import probe_builtin_abi

    arch = "x86_64" if bits == 64 else "i686"
    abi = probe_builtin_abi(
        "clang", (f"--target={arch}-w64-mingw32", "-nostdlib", "-nostdinc")
    )
    assert abi is not None
    assert abi.layout["void *"] == (pointer, pointer)
    assert abi.layout["unsigned int"] == (4, 4)
    assert abi.layout["long"] == (4, 4)
    assert abi.layout["long long"] == (8, 8)
    assert ("__int128" in abi.layout) == (bits == 64)


@pytest.mark.integration
def test_linux_lp64_clang_reads_layout_without_a_target_runtime() -> None:
    from abicheck.extract.builtin_abi import probe_builtin_abi
    from abicheck.model.abi_fundamental import FundamentalEncoding

    flags = ("-nostdlib", "-nostdinc")
    abi = probe_builtin_abi("clang", ("--target=x86_64-linux-gnu", *flags))
    assert abi is not None
    assert abi.layout["long"] == (8, 8)
    assert abi.layout["_Bool"] == (1, 1)
    assert abi.layout["float"] == (4, 4)
    assert abi.layout["long double"] == (16, 16)
    assert abi.sysv_long_double_encoding == FundamentalEncoding.X87_EXTENDED
    assert abi.layout["__float128"] == (16, 16)
    assert (
        probe_builtin_abi("clang", ("--target=no-such-cpu-linux-gnu", *flags)) is None
    )
