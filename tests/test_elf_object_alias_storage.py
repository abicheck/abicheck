# SPDX-License-Identifier: Apache-2.0
"""A loader-visible alias contract concerns only symbols retained by both inputs."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.compare.elf_storage_aliases import exported_storage_alias_changes
from abicheck.extract import elf_public_symbols
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol, SymbolBinding, SymbolType


def _elf(
    symbols: tuple[str, ...], groups: tuple[tuple[str, ...], ...] | None
) -> ElfMetadata:
    return ElfMetadata(
        symbols=[
            ElfSymbol(name, sym_type=SymbolType.OBJECT, size=4) for name in symbols
        ],
        object_alias_groups=groups,
    )


def test_rebinding_retained_data_alias_changes_storage_peers() -> None:
    symbols = ("alternate", "mirror", "primary")
    old = _elf(symbols, (("mirror", "primary"),))
    new = _elf(symbols, (("alternate", "mirror"),))

    changes = exported_storage_alias_changes(old, new)

    assert {change.symbol for change in changes} == set(symbols)
    assert {change.kind for change in changes} == {
        ChangeKind.EXPORTED_OBJECT_ALIAS_CHANGED
    }
    alias = next(change for change in changes if change.symbol == "mirror")
    assert (alias.old_value, alias.new_value) == (
        "mirror, primary",
        "alternate, mirror",
    )


def test_absent_alias_evidence_and_removed_symbols_do_not_invent_a_rebind() -> None:
    old = _elf(("mirror", "primary"), (("mirror", "primary"),))
    unknown = _elf(("mirror", "primary"), None)
    removed = _elf(("primary",), ())

    assert exported_storage_alias_changes(old, unknown) == []
    assert exported_storage_alias_changes(old, removed) == []


def test_weak_alias_change_requires_observation_on_both_sides() -> None:
    old = _elf(("mirror", "primary"), ())
    new = _elf(("mirror", "primary"), ())
    for snapshot in (old, new):
        snapshot.symbols[0].binding = SymbolBinding.WEAK
    new.weak_object_alias_groups = (("mirror", "primary"),)

    assert exported_storage_alias_changes(old, new) == []

    old.weak_object_alias_groups = ()
    assert {change.symbol for change in exported_storage_alias_changes(old, new)} == {
        "mirror",
        "primary",
    }


def _entry(name: str, value: int, *, section: object = 5, size: int = 4) -> object:
    return SimpleNamespace(
        name=name,
        entry=SimpleNamespace(
            st_info=SimpleNamespace(bind="STB_GLOBAL", type="STT_OBJECT"),
            st_other=SimpleNamespace(visibility="STV_DEFAULT"),
            st_shndx=section,
            st_value=value,
            st_size=size,
        ),
    )


@pytest.mark.parametrize(
    "osabi", ["ELFOSABI_SYSV", "ELFOSABI_LINUX", "ELFOSABI_NETBSD"]
)
@pytest.mark.parametrize("order", ["LSB", "MSB"])
@pytest.mark.parametrize(
    ("machine", "bits"),
    [
        ("EM_X86_64", 64),
        ("EM_X86_64", 32),
        ("EM_386", 32),
        ("EM_ARM", 32),
        ("EM_AARCH64", 64),
        ("EM_PPC64", 64),
        ("EM_S390", 64),
    ],
)
def test_shared_storage_is_read_on_every_architecture(
    monkeypatch: pytest.MonkeyPatch, machine: str, bits: int, order: str, osabi: str
) -> None:
    entries = [
        _entry("first", 0x4008),
        _entry("second", 0x4008),
        _entry("elsewhere", 0x4008, section=6),
        _entry("next", 0x400C),
        _entry("unsized", 0x4008, size=0),
    ]
    monkeypatch.setattr(elf_public_symbols, "symbols_of", lambda _section: entries)
    meta = ElfMetadata(machine=machine, elf_class=bits, ei_data=order, osabi=osabi)
    elf_public_symbols.parse_dynsym_entries(None, meta, None, dynamic=True)  # type: ignore[arg-type]
    elf_public_symbols.finalize_object_aliases(meta)
    linux = osabi != "ELFOSABI_NETBSD"
    assert meta.object_alias_groups == ((("first", "second"),) if linux else None)


_ALIASED = """int first = 1;
extern int second __attribute__((alias("first")));
int other = 3;
"""
_SPLIT = "int first = 1;\nint second = 1;\nint other = 3;\n"
_MOVED = "int pad[9] = {1};\n" + _ALIASED


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds ELF")
@pytest.mark.parametrize(
    "target",
    [
        "x86_64-linux-gnu",
        "i386-linux-gnu",
        "aarch64-linux-gnu",
        "armv7-linux-gnueabihf",
        "powerpc64-linux-gnu",
        "riscv64-linux-gnu",
    ],
)
def test_a_split_alias_is_breaking_on_every_target(tmp_path: Path, target: str) -> None:
    if shutil.which("clang") is None or shutil.which("ld.lld") is None:
        pytest.skip("requires clang and ld.lld")
    cmd = ["clang", f"--target={target}", "-g", "-fPIC", "-shared", "-nostdlib"]
    cmd.append("-fuse-ld=lld")
    probe = tmp_path / "probe.c"
    probe.write_text("int probe = 1;\n")
    if subprocess.run([*cmd, str(probe), "-o", str(tmp_path / "p.so")]).returncode:
        pytest.skip(f"clang cannot build for {target}")
    libs = {}
    for name, text in (("aliased", _ALIASED), ("split", _SPLIT), ("moved", _MOVED)):
        src = tmp_path / f"{name}.c"
        src.write_text(text)
        libs[name] = str(tmp_path / f"lib{name}.so")
        build = [*cmd, str(src), "-o", libs[name]]
        built = subprocess.run(build, capture_output=True, text=True)
        assert built.returncode == 0, f"{build}\n{text}\n{built.stderr}"
    named = {}
    for new in ("split", "moved"):
        out = tmp_path / f"{new}.json"
        CliRunner().invoke(
            main, ["compare", libs["aliased"], libs[new], "-o", f"json={out}"]
        )
        report = json.loads(out.read_text(encoding="utf-8"))
        kind = "exported_object_alias_changed"
        found = {c["symbol"] for c in report["changes"] if c["kind"] == kind}
        named[new] = (found, report["verdict"] == "BREAKING")
    assert named == {"split": ({"first", "second"}, True), "moved": (set(), False)}
