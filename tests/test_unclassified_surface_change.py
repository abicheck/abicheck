"""ADR-096 D3: ``assurance.unclassified_surface`` reports the residual.

Oracle: a field of the recorded surface that no detector reads. For every
such field the opt-in run must report exactly one
``UNCLASSIFIED_SURFACE_CHANGE`` naming it, the default run must report
nothing, and the verdict must be ``COMPATIBLE_WITH_RISK`` -- never a clean
pass and never a break. A field a detector does read must not produce one.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.elf_metadata import ElfMetadata
from abicheck.model import AbiSnapshot
from abicheck.serialization import save_snapshot
from tests._abicheck_subprocess import abicheck_command

_U = ChangeKind.UNCLASSIFIED_SURFACE_CHANGE

#: ELF hardening facts no detector turns into a finding today (ADR-096's
#: measured residual: ``elf.has_stack_canary``), each flipped alone.
_UNREAD_ELF_FIELDS = ("has_stack_canary", "has_fortify_source")


def _elf_pair(**changed: object) -> tuple[AbiSnapshot, AbiSnapshot]:
    old = AbiSnapshot(library="libx.so", version="1", elf=ElfMetadata())
    new = AbiSnapshot(library="libx.so", version="2", elf=ElfMetadata(**changed))
    return old, new


def _residual(result) -> list:  # type: ignore[no-untyped-def]
    return [c for c in result.changes if c.kind == _U]


@pytest.mark.parametrize("field", _UNREAD_ELF_FIELDS)
def test_opt_in_reports_each_unexplained_field(field: str) -> None:
    old, new = _elf_pair(**{field: True})
    off = compare(old, new)
    on = compare(old, new, surface_residual=True)
    assert not _residual(off)
    found = _residual(on)
    assert [c.symbol for c in found] == [f"binary#elf.{field}"]
    assert (found[0].old_value, found[0].new_value) == ("False", "True")
    assert on.verdict == Verdict.COMPATIBLE_WITH_RISK


def test_two_fields_are_two_findings() -> None:
    old, new = _elf_pair(**dict.fromkeys(_UNREAD_ELF_FIELDS, True))
    found = _residual(compare(old, new, surface_residual=True))
    assert sorted(c.symbol for c in found) == sorted(
        f"binary#elf.{f}" for f in _UNREAD_ELF_FIELDS
    )


def test_identical_snapshots_report_nothing() -> None:
    old, _ = _elf_pair()
    result = compare(old, old, surface_residual=True)
    assert not _residual(result)
    assert result.verdict == Verdict.NO_CHANGE


def test_explained_difference_reports_nothing() -> None:
    """A SONAME change has its own finding, so it is not residual."""
    old = AbiSnapshot(
        library="libx.so", version="1", elf=ElfMetadata(soname="libx.so.1")
    )
    new = AbiSnapshot(
        library="libx.so", version="2", elf=ElfMetadata(soname="libx.so.2")
    )
    result = compare(old, new, surface_residual=True)
    assert ChangeKind.SONAME_CHANGED in {c.kind for c in result.changes}
    assert not _residual(result)


@pytest.mark.parametrize("how", ["set", "config"])
def test_cli_config_key(tmp_path: Path, how: str) -> None:
    old, new = _elf_pair(has_stack_canary=True)
    save_snapshot(old, tmp_path / "a.json")
    save_snapshot(new, tmp_path / "b.json")

    def run(*extra: str) -> list[str]:
        out = tmp_path / f"r{len(extra)}.json"
        subprocess.run(
            abicheck_command(
                "compare",
                str(tmp_path / "a.json"),
                str(tmp_path / "b.json"),
                "-o",
                f"json={out}",
                *extra,
            ),
            capture_output=True,
            check=False,
        )
        return [c["kind"] for c in json.loads(out.read_text())["changes"]]

    if how == "set":
        opt_in = ("--set", "assurance.unclassified_surface=true")
    else:
        cfg = tmp_path / "cfg.yml"
        cfg.write_text("assurance:\n  unclassified_surface: true\n")
        opt_in = ("--config", str(cfg))
    assert "unclassified_surface_change" not in run()
    assert run(*opt_in).count("unclassified_surface_change") == 1
