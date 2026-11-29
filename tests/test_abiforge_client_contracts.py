"""Compiled provider pairs plus independent compile-time consumer witnesses."""

import shutil
import subprocess
import sys

import pytest

from abiforge.checkers.abicheck import answer, snapshot
from abiforge.model.client_contracts import CASES
from abiforge.model.compatible_client_contracts import CASES as COMPATIBLE_CASES


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF provider pairs")
@pytest.mark.parametrize(
    "case", (*CASES, *COMPATIBLE_CASES), ids=lambda case: case.name
)
def test_frozen_client_contract(tmp_path, case):
    cxx = case.language == "c++"
    compiler = "g++" if cxx else "gcc"
    if not shutil.which(compiler) or not shutil.which("castxml"):
        pytest.skip(f"requires {compiler} and CastXML")
    standard = "-std=c++17" if cxx else "-std=c17"
    flags = [compiler, "-x", case.language, standard]
    snapshots = []
    for version, declaration in (("old", case.old), ("new", case.new)):
        directory = tmp_path / version
        directory.mkdir()
        header = directory / ("api.hpp" if cxx else "api.h")
        header.write_text(declaration + "\nextern Api *current;\n")
        include = f'#include "{header.name}"\n'
        library = directory / "libcontract.so"
        subprocess.run(
            [*flags, "-shared", "-fPIC", "-s", "-", "-o", library],
            cwd=directory,
            input=include + "Api *current;\n",
            text=True,
            check=True,
        )
        client = subprocess.run(
            [*flags, "-Werror", "-fsyntax-only", "-"],
            cwd=directory,
            input="#include <stddef.h>\n" + include + case.client,
            text=True,
            capture_output=True,
        )
        if version == "old" or case in COMPATIBLE_CASES:
            assert client.returncode == 0, client.stderr
        else:
            assert client.returncode != 0, case.client
        snapshots.append(
            snapshot(
                library,
                [header],
                version=version,
                is_cxx=cxx,
                backend="castxml",
                gcc_options=standard,
            )
        )
    verdict, kinds = answer(*snapshots)
    if case in COMPATIBLE_CASES:
        assert verdict in {"NO_CHANGE", "COMPATIBLE"}, (verdict, kinds)
    else:
        assert kinds.intersection(case.kinds), (verdict, kinds)
