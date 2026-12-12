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

from abicheck.extract.packages import TarExtractor
from abicheck.extract.tar_layout import find_tar_include_root
from abicheck.workflows.release_inputs import discover_include_roots
from tests._abicheck_subprocess import abicheck_command, abicheck_env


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
        (["include/README", "lib/x"], None),  # include/ holds no header
        (["pkg/usr/include/a.h"], None),  # devel layouts: discover_include_roots
        (["pkg-1.0/include/a.h", "LICENSE"], "pkg-1.0/include"),  # root file ok
        (["usr/include/a.h", "usr/local/include/b.h"], None),  # usr/ is a prefix
        (["include/a.h", "usr/include/b.h"], "include"),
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
    # Discovery lives in the release workflow: the extractor stays layout-blind,
    # so a devel package's own header_dir fallback (its whole tree) is intact.
    assert result.header_dir is None
    assert find_tar_include_root(out) == want
    roots = discover_include_roots(out)
    # Prior devel roots are kept; a found include/ is added, never substituted.
    for prior in (out, out / "usr" / "include", out / "usr" / "local" / "include"):
        assert (prior in roots) == prior.is_dir()
    if want is not None:
        assert want in roots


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
    # A user -H stays in the header set beside the discovered include/:
    # its declaration's change must still be reported.
    extra_h = tmp_path / "extra.h"
    extra_h.write_text("#pragma once\nstruct user_only { long z; };\n")
    proc = subprocess.run(
        abicheck_command("compare", old, new, "-H", extra_h, "-o", f"json={report}"),
        env=abicheck_env(),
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


@pytest.mark.parametrize("user_headers", [(), ("extra.h",)])
@pytest.mark.parametrize("wrapped", [True, False])
@pytest.mark.parametrize("readme_only", [False, True])
def test_release_side_adds_tar_include_without_dropping_user_headers(
    tmp_path: Path, user_headers: tuple[str, ...], wrapped: bool, readme_only: bool
) -> None:
    """The discovered include/ is additive: every -H survives beside it, and it
    is a -I root. A devel package (header_dir set) keeps its replacement rule."""
    from abicheck.extract.packages import (
        _is_elf_shared_object,
        detect_extractor,
        is_package,
    )
    from abicheck.workflows.release_inputs import (
        extract_if_package,
        resolve_release_side,
    )

    src = tmp_path / "src"
    base = src / "pkg-1" if wrapped else src
    (base / "include" / "p").mkdir(parents=True)
    if readme_only:  # an include/ with no header is no header tree
        (base / "include" / "p" / "README").write_text("docs\n")
    else:
        (base / "include" / "p" / "a.h").write_text("int a(void);\n")
    shared = tmp_path / "shared"
    shared.mkdir()
    archive = _tar(src, tmp_path / "p.tar.gz")
    hdrs = tuple(tmp_path / h for h in user_headers)
    for h in hdrs:
        h.write_text("int z(void);\n")
    lib = tmp_path / "libp.so"
    lib.write_bytes(b"x")
    counter = iter(range(100))

    def mk(prefix: str) -> Path:
        d = tmp_path / f"{prefix}{next(counter)}"
        d.mkdir()
        return d

    side = resolve_release_side(
        archive,
        side="old",
        debug_pkg=None,
        devel_pkg=None,
        include_private_dso=False,
        dso_only=False,
        headers=hdrs,
        side_headers_only=(),
        includes=(shared,),
        side_includes_only=(),
        config_includes=(),
        extract_if_package=lambda p, d, v: extract_if_package(
            p, d, v, mk, is_package, detect_extractor
        ),
        # The library itself is not under test: only header resolution is.
        discover_shared_libraries=lambda *_a, **_k: [lib],
        is_package=is_package,
        is_elf_shared_object=_is_elf_shared_object,
    )
    inc = [p for p in side.includes if p.name == "include"]
    for h in hdrs:
        assert h in side.headers
    assert shared in side.includes
    if readme_only:
        assert inc == []
        assert list(side.headers) == list(hdrs)
        return
    assert len(inc) == 1 and (inc[0] / "p" / "a.h").is_file()
    assert inc[0] in side.headers
    # The package's own root precedes the shared --include: `<p/a.h>` must
    # resolve to this side's copy.
    assert side.includes.index(inc[0]) < side.includes.index(shared)


def test_missing_root_has_no_include_root(tmp_path: Path) -> None:
    """A header_dir that does not exist (a recorded path, a stub) is not an
    error: discovery answers "no include root" and the prior roots stand."""
    missing = tmp_path / "absent"
    assert find_tar_include_root(missing) is None
    assert discover_include_roots(missing) == []
