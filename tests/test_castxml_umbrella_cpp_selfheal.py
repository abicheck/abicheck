"""A pure-``#include`` umbrella header whose includes need the C++ standard
library parses in C++ mode through the castxml backend.

Real case: oneDAL's ``daal.h`` holds only ``#include "services/..."`` lines
resolved through ``-I include/dal``. Auto-detection sees no C++ syntax in the
umbrella, picks C, and the C-mode parse fails on ``#include <cstddef>`` deep
inside. The clang backend already self-heals on that signal; castxml did not,
so ``compare -H daal.h`` failed unless ``compile.lang=c++`` was set.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from abicheck.errors import SnapshotError
from abicheck.extract.headers.castxml.backend import castxml_dump

_real_castxml = [
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("castxml") is None, reason="castxml not on PATH"),
]


def _umbrella(tmp_path: Path, include_line: str) -> tuple[Path, Path]:
    """``include/umbrella.h`` -> ``"svc/impl.h"`` (found only via ``-I
    include/sub``) -> *include_line*; ``impl.h`` declares class ``Widget``."""
    inc = tmp_path / "include"
    (inc / "sub" / "svc").mkdir(parents=True)
    (inc / "umbrella.h").write_text('#include "svc/impl.h"\n')
    (inc / "sub" / "svc" / "impl.h").write_text(
        f"{include_line}\nclass Widget {{ public: int size() const; }};\n"
    )
    return inc / "umbrella.h", inc / "sub"


def _class_names(root) -> set[str]:
    return {e.get("name") for e in root.iter("Class")}


@_real_castxml[0]
@_real_castxml[1]
@pytest.mark.parametrize("std_header", ["cstddef", "cstdint", "cstring", "climits"])
def test_umbrella_reaching_a_cpp_std_header_parses_as_cpp(tmp_path, std_header):
    header, sub = _umbrella(tmp_path, f"#include <{std_header}>")
    root = castxml_dump([header], [sub], compiler="c++")
    assert "Widget" in _class_names(root)


@_real_castxml[0]
@_real_castxml[1]
def test_umbrella_missing_a_plain_c_header_is_not_retried_as_cpp(tmp_path):
    """Negative control: a missing ordinary header is a real dependency error,
    not C++ evidence, so the C-mode failure is reported as is."""
    header, sub = _umbrella(tmp_path, '#include "not_shipped.h"')
    (tmp_path / "include" / "sub" / "svc" / "impl.h").write_text(
        '#include "not_shipped.h"\nstruct plain { int x; };\n'
    )
    with pytest.raises(SnapshotError) as exc:
        castxml_dump([header], [sub], compiler="c++")
    assert "not_shipped.h" in str(exc.value)


_CLEAN = '#include "svc/impl.h"\n'


@pytest.mark.parametrize(
    ("stderr", "retry"),
    [
        ("umbrella.h:1: fatal error: 'cstddef' file not found", True),
        ("impl.h:1:10: fatal error: 'cstdint' file not found", True),
        ("impl.h:1:10: fatal error: 'not_shipped.h' file not found", False),
        ("impl.h:3:1: error: unknown type name 'Widget'", False),
        ("", False),
    ],
)
def test_retry_gate_reads_a_missing_cpp_std_header(tmp_path, stderr, retry):
    """Unit half (no castxml): a C-mode failure on a missing ``<cXXX>`` C++
    standard header allows the C++ retry; any other failure of a header with
    no C++ syntax of its own does not."""
    from abicheck.extract.headers.castxml.probe import _castxml_cpp_retry_allowed

    header = tmp_path / "umbrella.h"
    header.write_text(_CLEAN)
    err = SnapshotError("castxml failed")
    err.stderr = stderr
    assert _castxml_cpp_retry_allowed(err, force_cpp=False, headers=[header]) is retry
    assert _castxml_cpp_retry_allowed(err, force_cpp=True, headers=[header]) is False
