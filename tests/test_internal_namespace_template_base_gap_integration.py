"""Canary for the known gap "an exported instantiation of an internal-namespace
base of a public class template is out of contract".

Shape (taken from oneDAL's ``kmeans::descriptor<...>`` /
``kmeans::detail::v1::descriptor_base<Task>``): a public class template
derives from a class template declared in a ``detail::`` namespace. The public
template's members are inline and call the base's out-of-line members, which
the library exports only as an explicit instantiation. A consumer built
against the old header therefore links against the base's exported
instantiation. Retyping one of those members breaks that consumer (verified:
``symbol lookup error``), so the correct answer is an ABI break.

Oracle: the consumer program itself, built against v1 and run against v2,
not abicheck's own contract code.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main

pytestmark = [pytest.mark.integration]

_FIXTURES = Path(__file__).resolve().parents[1] / "abiforge" / "fixtures" / "onedal"
_HEADER = (_FIXTURES / "descriptor_base.hpp.in").read_text()
_IMPL = (_FIXTURES / "descriptor_base.cpp.in").read_text()
_APP = (_FIXTURES / "descriptor_base_client.cpp").read_text()


def _need_toolchain() -> None:
    if sys.platform != "linux":
        pytest.skip("ELF fixtures need Linux")
    if shutil.which("g++") is None or shutil.which("castxml") is None:
        pytest.skip("needs g++ and castxml")


_BASE_ALIAS = "  using base_t = NS::descriptor_base<Task>;\n"


def _build(root: Path, ns: str, param: str, *, base_alias: bool = True) -> Path:
    root.mkdir(parents=True)
    header = _HEADER if base_alias else _HEADER.replace(_BASE_ALIAS, "")
    assert (header != _HEADER) is not base_alias
    (root / "lib.hpp").write_text(header.replace("NS", ns).replace("PARAM", param))
    (root / "lib.cpp").write_text(_IMPL.replace("NS", ns).replace("PARAM", param))
    subprocess.run(
        [
            "g++",
            "-shared",
            "-fPIC",
            "-O1",
            "-o",
            str(root / "liblib.so"),
            str(root / "lib.cpp"),
        ],
        check=True,
    )
    return root


def _assert_consumer_breaks(old: Path, new: Path) -> None:
    """Build the consumer against *old*; it must run on *old* and fail to
    load on *new* with an undefined symbol."""
    (old / "app.cpp").write_text(_APP)
    subprocess.run(
        [
            "g++",
            "-o",
            str(old / "app"),
            str(old / "app.cpp"),
            f"-I{old}",
            f"-L{old}",
            "-llib",
        ],
        check=True,
    )
    app = str(old / "app")
    before = subprocess.run(
        [app], env={"LD_LIBRARY_PATH": str(old)}, capture_output=True, text=True
    )
    assert before.returncode == 0, before.stderr
    after = subprocess.run(
        [app], env={"LD_LIBRARY_PATH": str(new)}, capture_output=True, text=True
    )
    assert after.returncode != 0, after.stderr
    assert "undefined symbol" in after.stderr, after.stderr


def _compare_exit(old: Path, new: Path) -> int:
    result = CliRunner().invoke(
        main,
        [
            "compare",
            str(old / "liblib.so"),
            str(new / "liblib.so"),
            "--header",
            f"old={old / 'lib.hpp'}",
            "--header",
            f"new={new / 'lib.hpp'}",
            "--set",
            "compile.frontend=castxml",
        ],
    )
    return result.exit_code


def test_public_namespace_template_base_retype_is_an_abi_break(tmp_path: Path) -> None:
    """Control: the same shape outside ``detail::`` is reported as a break,
    so the gap is the internal-namespace rule, not template handling."""
    _need_toolchain()
    old = _build(tmp_path / "v1", "base", "std::int64_t")
    new = _build(tmp_path / "v2", "base", "std::int32_t")
    _assert_consumer_breaks(old, new)
    assert _compare_exit(old, new) == 4


@pytest.mark.parametrize("base_alias", [True, False], ids=["base-alias", "no-alias"])
@pytest.mark.parametrize("frontend", ["clang", "castxml"])
def test_compiles_default_public_base_witness(
    tmp_path: Path, frontend: str, base_alias: bool
) -> None:
    """Clang prints a base whose arguments equal the defaults as ``family<>``;
    the witness must resolve it with or without a member alias naming it."""
    from abicheck.compare.export_names import default_export_names
    from abicheck.policy.public_surface_closure import resolve_public_surface
    from abicheck.serialization import load_snapshot

    _need_toolchain()
    if not shutil.which("clang++"):
        pytest.skip("requires clang++")
    old = _build(tmp_path / "v1", "detail", "std::int64_t", base_alias=base_alias)
    new = _build(tmp_path / "v2", "detail", "std::int32_t", base_alias=base_alias)
    _assert_consumer_breaks(old, new)
    runner = CliRunner()
    snapshots = []
    for side in (old, new):
        umbrella = side / "api.hpp"
        umbrella.write_text('#include "lib.hpp"\n')
        snapshot = side / "snapshot.json"
        dumped = runner.invoke(
            main,
            [
                "dump",
                str(side / "liblib.so"),
                "-H",
                str(umbrella),
                "-I",
                str(side),
                "--set",
                f"compile.frontend={frontend}",
                "--set",
                "compile.std=c++14",
                "--set",
                'compile.options=["-pedantic-errors"]',
                "-o",
                str(snapshot),
            ],
        )
        assert dumped.exit_code == 0, dumped.output
        snapshots.append(snapshot)
    baseline = load_snapshot(snapshots[0])
    assert baseline.ast_producer == frontend
    exported = default_export_names(baseline) or set()
    public = resolve_public_surface(baseline).public_symbols & exported
    assert any("clustering" in s and "set_count_impl" in s for s in public)
    assert not any("isolated" in s and "set_count_impl" in s for s in public)
    assert any("private_hook" in s for s in exported)
    assert not any("private_hook" in s for s in public)
    legacy = json.loads(snapshots[0].read_text())
    fact = (
        "abicheck.cxx_witnessed_base_members"
        if frontend == "castxml"
        else "abicheck.witnessed_base_members"
    )
    legacy["sections"]["declarations"]["extensions"].pop(fact)
    legacy_path = old / "legacy.json"
    legacy_path.write_text(json.dumps(legacy))
    legacy_public = resolve_public_surface(load_snapshot(legacy_path)).public_symbols
    assert not any("clustering" in s and "set_count_impl" in s for s in legacy_public)
    compared = runner.invoke(main, ["compare", *map(str, snapshots)])
    assert compared.exit_code == 4, compared.output
