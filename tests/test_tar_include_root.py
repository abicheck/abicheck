"""A binary release tarball's ``include/`` reaches header AST analysis.

Bug: ``TarExtractor`` returned the unpack directory with no ``header_dir``,
so ``compare a.tar.gz b.tar.gz`` ran ELF-only on packages that ship their
public headers, and a header's own ``#include "pkg/sub/x.h"`` could not
resolve without ``-I <pkg>/include``. Exit 0 was already reproduced without
any AST, so the integration test asserts header coverage *and* the verdict.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

from abicheck.extract.packages import TarExtractor, find_tar_include_root


def _tar(src: Path, out: Path) -> Path:
    with tarfile.open(out, "w:gz") as tf:
        for child in sorted(src.iterdir()):
            tf.add(child, arcname=child.name)
    return out


@pytest.mark.parametrize(
    ("layout", "expected"),
    [
        (["include/a.h", "lib/x"], "include"),
        (["pkg-1.0/include/a.h", "pkg-1.0/lib/x"], "pkg-1.0/include"),
        (["pkg-1.0/include/sub/a.h"], "pkg-1.0/include"),
        (["a/include/a.h", "b/lib/x"], None),  # two roots: not regular
        (["pkg/lib/x"], None),  # no headers shipped
        (["pkg/usr/include/a.h"], None),  # devel layouts: discover_include_roots
    ],
)
def test_tar_include_root_detected(
    tmp_path: Path, layout: list[str], expected: str | None
) -> None:
    src = tmp_path / "src"
    for rel in layout:
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text("x")
    out = tmp_path / "out"
    out.mkdir()
    result = TarExtractor().extract(_tar(src, tmp_path / "p.tar.gz"), out)
    want = None if expected is None else out / expected
    assert result.header_dir == want
    assert find_tar_include_root(out) == want


_CONFIG = """#pragma once
#define SVS_C_API __attribute__((visibility("default")))
typedef struct svs_cfg {{ int a; {extra} }} svs_cfg_t;
"""
_API = """#pragma once
#include "svs/c/svs_c_config.h"
#ifdef __cplusplus
extern "C" {
#endif
SVS_C_API int svs_run(svs_cfg_t* c);
SVS_C_API int svs_version(void);
#ifdef __cplusplus
}
#endif
"""


def _package(tmp: Path, name: str, extra: str) -> Path:
    root = tmp / name / f"svs-{name}"
    inc = root / "include" / "svs" / "c"
    inc.mkdir(parents=True)
    (inc / "svs_c_config.h").write_text(_CONFIG.format(extra=extra))
    (inc / "svs_c.h").write_text(_API)
    (root / "lib").mkdir()
    src = tmp / f"{name}.c"
    src.write_text(
        '#include "svs/c/svs_c.h"\n'
        "int svs_run(svs_cfg_t* c){return c->a;}\nint svs_version(void){return 1;}\n"
    )
    subprocess.run(
        [
            "gcc",
            "-shared",
            "-fPIC",
            f"-I{root / 'include'}",
            str(src),
            "-o",
            str(root / "lib" / "libsvs_c.so"),
        ],
        check=True,
    )
    return _tar(tmp / name, tmp / f"{name}.tar.gz")


@pytest.mark.integration
@pytest.mark.parametrize(
    ("extra", "exit_code", "kind"),
    [
        ("", 0, None),  # identical headers: AST on, clean
        ("int b;", 4, "type_size_changed"),  # nested-header struct grew
    ],
)
def test_compare_two_tarballs_uses_nested_headers(
    tmp_path: Path, extra: str, exit_code: int, kind: str | None
) -> None:
    if shutil.which("gcc") is None or shutil.which("castxml") is None:
        pytest.skip("needs gcc + castxml")
    old = _package(tmp_path, "old", "")
    new = _package(tmp_path, "new", extra)
    report = tmp_path / "r.json"
    proc = subprocess.run(
        ["abicheck", "compare", str(old), str(new), "-o", f"json={report}"],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == exit_code, proc.stderr[-2000:]
    lib = json.loads(report.read_text())["libraries"][0]
    prov = lib["input_provenance"]
    # Header coverage on *both* sides -- not an ELF-only pass.
    assert prov["old"]["frontend"] == "castxml"
    assert prov["new"]["frontend"] == "castxml"
    kinds = {f["kind"] for f in lib.get("findings", [])}
    if kind is None:
        assert "type_size_changed" not in kinds
    else:
        assert kind in kinds
