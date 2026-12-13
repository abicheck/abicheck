# SPDX-License-Identifier: Apache-2.0
"""Real DPC++ images: SPIR-V BuiltIn imports keep their decoration as evidence.

Builds a SYCL library whose kernels read work-item and sub-group built-ins
with the real ``icpx -fsycl``. The fresh dump must record a ``BuiltIn``
decoration for every ``__spirv_BuiltIn*`` import of every embedded image.
The old side of each comparison is the same stored dump with its imports
put back in CrossWorkgroup (5) storage, which is what an oneAPI 2025 build
records:

* decorations kept (a baseline dumped by this abicheck) -> the compatible kind;
* decorations dropped (an older baseline, like oneDAL's gen7) -> the risk kind;
* a decoration value swapped -> still ``var_type_changed`` (exit 4).

Skipped when ``icpx`` is not on PATH (the SYCL lane, ``run_sycl_lane.py``).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from _abicheck_subprocess import abicheck_command

from abicheck.model.change_catalog.kinds import ChangeKind
from abiforge.run.sycl_toolchains import ICPX, selected

pytestmark = [
    pytest.mark.integration,
    pytest.mark.sycl,
    pytest.mark.skipif(
        shutil.which("icpx") is None or ICPX not in selected("dpcpp"),
        reason="needs icpx (DPC++), selected by ABICHECK_SYCL_TOOLCHAIN",
    ),
]

SOURCE = """
#include <sycl/sycl.hpp>
extern "C" void fill(sycl::queue &q, int *out, size_t n) {
  q.parallel_for(sycl::nd_range<1>{n, 32}, [=](sycl::nd_item<1> it) {
    auto sg = it.get_sub_group();
    out[it.get_global_id(0)] = int(it.get_local_id(0) + it.get_group(0) +
        it.get_global_range(0) + it.get_local_range(0) + it.get_group_range(0) +
        sg.get_local_id()[0] + sg.get_group_id()[0] + sg.get_local_range()[0] +
        sg.get_group_range()[0]);
  }).wait();
}
"""
EXTENSION = "abicheck.elf_sycl_global_linkage"


def _rows(snapshot: dict) -> list[dict]:
    return snapshot["sections"]["binary"]["extensions"][EXTENSION]


def _to_cross_workgroup(snapshot: dict, *, builtins: str) -> dict:
    """Return *snapshot* with every Input import in CrossWorkgroup storage."""
    old = json.loads(json.dumps(snapshot))
    for row in _rows(old):
        row["imports"] = {
            name: (
                signature.removesuffix(" storage=1") + " storage=5"
                if signature and signature.endswith(" storage=1")
                else signature
            )
            for name, signature in (row["imports"] or {}).items()
        }
        if builtins == "dropped":
            row.pop("import_builtins", None)
        elif builtins == "swapped":
            row["import_builtins"] = {
                name: value + 1 for name, value in row["import_builtins"].items()
            }
    return old


@pytest.fixture(scope="module")
def fresh(tmp_path_factory) -> tuple[Path, dict]:
    work = tmp_path_factory.mktemp("builtin_storage")
    (work / "fill.cpp").write_text(SOURCE)
    library = work / "libfill.so"
    subprocess.run(
        ICPX.command("-fPIC", "-shared", "fill.cpp", "-o", library.name),
        cwd=work,
        check=True,
    )
    snapshot = work / "new.json"
    subprocess.run([*abicheck_command(), "dump", library, "-o", snapshot], check=True)
    return snapshot, json.loads(snapshot.read_text())


def test_every_builtin_import_records_its_decoration(fresh):
    _, snapshot = fresh
    imports = {
        (index, name, signature)
        for index, row in enumerate(_rows(snapshot))
        for name, signature in (row["imports"] or {}).items()
        if name.startswith("__spirv_BuiltIn")
    }
    assert imports, "the kernel reads built-ins, so the images must import them"
    rows = _rows(snapshot)
    assert {
        (name, isinstance(rows[index]["import_builtins"].get(name), int))
        for index, name, _ in imports
    } == {(name, True) for _, name, _ in imports}


@pytest.mark.parametrize(
    ("builtins", "kind", "exit_code"),
    [
        ("kept", ChangeKind.SYCL_SPIRV_BUILTIN_STORAGE_CLASS_CHANGED, 0),
        ("dropped", ChangeKind.SYCL_SPIRV_BUILTIN_STORAGE_CLASS_UNVERIFIED, 0),
        ("swapped", ChangeKind.VAR_TYPE_CHANGED, 4),
    ],
)
def test_cross_workgroup_baseline_against_the_fresh_build(
    fresh, tmp_path, builtins, kind, exit_code
):
    new, snapshot = fresh
    if not any(
        (signature or "").endswith(" storage=1")
        for row in _rows(snapshot)
        for name, signature in (row["imports"] or {}).items()
        if name.startswith("__spirv_BuiltIn")
    ):
        pytest.skip("this icpx still emits CrossWorkgroup built-in imports")
    old = tmp_path / "old.json"
    old.write_text(json.dumps(_to_cross_workgroup(snapshot, builtins=builtins)))
    report = tmp_path / "report.json"
    result = subprocess.run(
        [*abicheck_command(), "compare", old, new, "-o", f"json={report}"],
        check=False,
    )
    changes = json.loads(report.read_text())["changes"]
    assert result.returncode == exit_code, changes
    builtin_changes = {
        c["kind"] for c in changes if c["symbol"].startswith("__spirv_BuiltIn")
    }
    assert builtin_changes == {kind.value}
