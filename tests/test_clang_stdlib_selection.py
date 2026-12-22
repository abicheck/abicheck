# SPDX-License-Identifier: Apache-2.0
"""F8. An explicit Clang standard library governs record layout and mangling."""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.compile_context import CompileContext
from abicheck.extract.headers import sysinc
from abicheck.serialization import load_snapshot, save_snapshot
from abicheck.workflows.dump.native import run_dump


@pytest.mark.parametrize(
    "option", ["-stdlib=libc++", "-stdlib=libstdc++", "-stdlib++-isystem /sdk"]
)
@pytest.mark.parametrize("tokens", [False, True])
def test_explicit_cpp_search(
    monkeypatch: pytest.MonkeyPatch, option: str, tokens: bool
) -> None:
    monkeypatch.setenv("ABICHECK_AUTO_SYSTEM_INCLUDES", "1")
    monkeypatch.setattr(sysinc, "_resolve_probe_compiler", lambda *_: "g++")
    monkeypatch.setattr(sysinc, "_probe_gnu_system_includes", lambda *a, **kw: ["/gnu"])

    def resolve(text: str, cpp: bool) -> tuple[str, ...]:
        return sysinc._resolve_clang_system_includes(
            "c++",
            gcc_path=None,
            gcc_prefix=None,
            sysroot=None,
            nostdinc=False,
            force_cpp=cpp,
            gcc_options=None if tokens else text,
            gcc_option_tokens=tuple(text.split()) if tokens else (),
        )

    assert resolve(option, True) == ()
    assert resolve(option, False) == ("/gnu",)
    assert resolve("-DNAME=-stdlib=libc++", True) == ("/gnu",)


@pytest.mark.integration
@pytest.mark.abiforge_full
def test_string_layout_with_stable_c_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The linked client measures both sizes without transporting a mismatched object."""
    cc = shutil.which("clang-19")
    if not cc or (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        pytest.skip("requires Clang 19 and both C++ libraries on Linux AMD64")
    monkeypatch.setenv("ABICHECK_AUTO_SYSTEM_INCLUDES", "1")
    header = tmp_path / "api.hpp"
    header.write_text("""#include <string>
struct Packet {std::string name;};
extern "C" int accept(Packet *);
extern "C" unsigned packet_size();
""")
    source = tmp_path / "provider.cpp"
    source.write_text("""#include "api.hpp"
int accept(Packet *p){return p!=nullptr;}
unsigned packet_size(){return sizeof(Packet);}
""")
    client = tmp_path / "client.c"
    client.write_text("""#include <stdio.h>
extern unsigned packet_size(void);
int main(void){printf("%u\\n", packet_size());}
""")
    sizes = []
    snapshots = []
    for i, stdlib in enumerate(("libstdc++", "libc++")):
        flags = ["-std=c++17", "-O2", "-g0", "-stdlib=" + stdlib]
        library = tmp_path / f"libpacket{i}.so"
        subprocess.run(
            [cc, *flags, "-shared", "-fPIC", "-s", source, "-o", library], check=True
        )
        exe = tmp_path / f"client{i}"
        subprocess.run([cc, client, library, "-o", exe], check=True)
        size = int(subprocess.check_output([exe], text=True))
        sizes.append(size)
        snap = run_dump(
            library,
            "elf",
            [header],
            public_headers=[header],
            lang="c++",
            lang_explicit=True,
            version=str(i),
            frontend="clang",
            compile=CompileContext(
                gcc_options=" ".join(flags), gcc_path=cc, frontend="clang"
            ),
        )
        path = tmp_path / f"{i}.json"
        save_snapshot(snap, path)
        stored = load_snapshot(path)
        (packet,) = [t for t in stored.declarations.types if t.name == "Packet"]
        assert packet.size_bits == 8 * size
        snapshots.append(stored)

    assert sizes == [32, 24]
    for a, b in ((0, 1), (1, 0), (0, 0), (1, 1)):
        result = compare(snapshots[a], snapshots[b])
        if a == b:
            assert result.verdict == Verdict.NO_CHANGE
        else:
            assert result.verdict == Verdict.BREAKING
            assert [
                c.symbol
                for c in result.changes
                if c.kind == ChangeKind.TYPE_SIZE_CHANGED
            ] == ["Packet"]
