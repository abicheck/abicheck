# SPDX-License-Identifier: Apache-2.0
"""Installed consumer layout evidence and real Linux release upgrades."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.extract.build.pkg_config import installed_layout, parse_contract
from tests._abicheck_subprocess import abicheck_command, abicheck_env

_PC = """prefix=/usr
libdir=${prefix}/lib
Name: packet
Description: Layout contract
Version: 1.2.3
Libs: -L${libdir} -lpacket
Cflags: -I${prefix}/include """
_LIB = Path("libpacket.so.1.0")


@pytest.mark.parametrize(
    "arg",
    [
        "-fshort-wchar",
        "-fshort-enums",
        "-fpack-struct",
        "-fpack-struct=4",
        "-fno-short-wchar",
        "-D_GLIBCXX_USE_CXX11_ABI=0",
        "-D_FILE_OFFSET_BITS=64",
    ],
)
def test_only_literal_options_reach_compiler(arg: str) -> None:
    data = "layout=" + arg + "\n" + _PC + "${layout} -pthread"
    info = parse_contract(data, "packet.pc", {"packet"})
    assert info and info.options == (arg,)
    assert parse_contract(data, "packet.pc", {"packet_helper"}) is None


@pytest.mark.parametrize(
    "bad",
    [
        "@flags",
        "-Xclang -load",
        "-fplugin=ignored",
        "-fpack-struct=3",
        "-include /tmp/ignored",
        "-isystem -fshort-wchar",
        "-D_FILE_OFFSET_BITS=64;echo",
        "$(id)",
        "${missing}",
        "'open",
        "-fshort-wchar\nCflags: -DOTHER",
        "\nRequires: unparsed",
        "-D_GLIBCXX_DEBUG=0",
    ],
)
def test_unusable_evidence_cannot_supply_partial_flags(bad: str) -> None:
    with pytest.raises(ValueError):
        parse_contract(_PC + "-fshort-enums " + bad, "packet.pc", {"packet"})


def test_options_in_comments_do_not_change_layout() -> None:
    data = "flags=-fshort-wchar # -fno-short-wchar\n" + _PC + "${flags} # -fpack-struct"
    info = parse_contract(data, "packet.pc", {"packet"})
    assert info and info.options == ("-fshort-wchar",)


def test_bounded_expansion_and_indirect_bindings() -> None:
    with pytest.raises(ValueError, match="excessive"):
        parse_contract("x=${x}\n" + _PC + "${x}", "p.pc", {"packet"})
    assert (
        parse_contract(
            _PC.replace("-lpacket", "-lother -lpacket"), "other.pc", {"packet"}
        )
        is None
    )


def test_sides_require_an_unambiguous_coverage_of_their_members(tmp_path: Path) -> None:
    root = tmp_path / "usr/lib/x86_64-linux-gnu/pkgconfig"
    root.mkdir(parents=True)
    assert installed_layout(tmp_path, (_LIB,)) is None
    first = root / "p.pc"
    first.write_text(_PC + "-fshort-wchar")
    info = installed_layout(tmp_path, (_LIB,))
    assert info and info.options == ("-fshort-wchar",)
    libs = (_LIB, Path("libother.so"))
    with pytest.raises(ValueError, match="ambiguous"):
        installed_layout(tmp_path, libs)
    second = root / "q.pc"
    second.write_text(first.read_text())
    with pytest.raises(ValueError, match="ambiguous"):
        installed_layout(tmp_path, (_LIB,))
    second.write_text(_PC.replace("-lpacket", "-lother"))
    with pytest.raises(ValueError, match="ambiguous"):
        installed_layout(tmp_path, libs)
    second.write_text(first.read_text().replace("-lpacket", "-lother"))
    assert installed_layout(tmp_path, libs) is not None
    second.write_bytes(b"a" * 65537)
    with pytest.raises(ValueError, match="size"):
        installed_layout(tmp_path, libs)


@pytest.mark.skipif(os.name == "nt", reason="POSIX links")
def test_linked_metadata_is_not_followed(tmp_path: Path) -> None:
    root = tmp_path / "lib/pkgconfig"
    root.mkdir(parents=True)
    (tmp_path / "elsewhere").write_text(_PC + "-fshort-wchar")
    (root / "packet.pc").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(ValueError, match="non-regular"):
        installed_layout(tmp_path, (_LIB,))


def _deb(path: Path) -> Path:
    control = path / "DEBIAN"
    control.mkdir()
    control.chmod(0o755)
    (control / "control").write_text(
        f"Package: {path.name}\nVersion: 1\nArchitecture: amd64\nMaintainer: Test <test@example.org>\nDescription: ABI test\n"
    )
    out = path.with_suffix(".deb")
    subprocess.run(
        ["dpkg-deb", "--build", "--root-owner-group", path, out], check=True, timeout=30
    )
    return out


def _build(
    root: Path, name: str, flags: list[str], advertised: str | None
) -> tuple[Path, Path]:
    lib = root / name
    dev = root / (name + "-dev")
    folder = lib / "usr/lib/x86_64-linux-gnu"
    folder.mkdir(parents=True)
    include = dev / "usr/include"
    include.mkdir(parents=True)
    (include / "packet.h").write_text("""#include <stddef.h>
struct Packet { int head; wchar_t code; unsigned char tail[12]; };
extern struct Packet packet;
""")
    if advertised is not None:
        pc = dev / "usr/lib/x86_64-linux-gnu/pkgconfig"
        pc.mkdir(parents=True)
        (pc / "packet.pc").write_text(_PC + advertised + "\n")
    subprocess.run(
        [
            "gcc",
            "-std=c17",
            "-shared",
            "-fPIC",
            "-O2",
            "-s",
            "-g0",
            "-I",
            include,
            *flags,
            "-Wl,-soname,libpacket.so.1",
            "-x",
            "c",
            "-",
            "-o",
            folder / _LIB,
        ],
        input='#include "packet.h"\nstruct Packet packet;\n',
        text=True,
        check=True,
        timeout=30,
    )
    return _deb(lib), _deb(dev)


@pytest.mark.integration
@pytest.mark.skipif(
    platform.system() != "Linux"
    or platform.machine() != "x86_64"
    or not shutil.which("dpkg-deb"),
    reason="Linux Debian packages",
)
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_split_debian_c_packages(tmp_path: Path, backend: str) -> None:
    normal = _build(tmp_path, "normal", [], "")
    short = _build(tmp_path, "short", ["-fshort-wchar"], "-fshort-wchar")
    missing = _build(tmp_path, "missing", [], None)
    control = _build(
        tmp_path,
        "control",
        ["-fshort-wchar", "-fno-short-wchar"],
        "-fshort-wchar -fno-short-wchar",
    )
    for i, (old, new, verdict, code) in enumerate(
        (
            (normal, short, "BREAKING", 4),
            (short, normal, "BREAKING", 4),
            (normal, control, "NO_CHANGE", 0),
            (missing, short, "NO_CHANGE", 0),
        )
    ):
        path = tmp_path / f"release-{i}.json"
        cli = subprocess.run(
            abicheck_command(
                "compare",
                old[0],
                new[0],
                "--header",
                f"old={old[1]}",
                "--header",
                f"new={new[1]}",
                "-o",
                f"json={path}",
            ),
            env=abicheck_env({"ABICHECK_AST_FRONTEND": backend}),
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert cli.returncode == code, cli.stderr
        report = json.loads(path.read_text())
        assert report["verdict"] == verdict
        (member,) = report["libraries"]
        assert member["input_provenance"]["new"]["frontend"] == backend
        if code:
            (shift,) = [
                f
                for f in member["surface_changes"]["modifications"]
                if f["kind"] == "type_field_offset_changed" and f["symbol"] == "Packet"
            ]
            assert (shift["old_declaration"], shift["new_declaration"]) == (
                ("64", "48") if i == 0 else ("48", "64")
            )
        else:
            assert not member.get("findings")
        if i == 3:
            assert any(
                "One-sided pkg-config" in warning for warning in report["warnings"]
            )
            assert member["input_provenance"]["new"]["compiler_arguments"] == []
