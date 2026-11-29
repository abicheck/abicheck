"""Canaries for header-backend fact gaps the generated edit corpus found.

Each test dumps a tiny real library with one header backend and asserts the
fact that backend currently fails to record (castxml and the native gcc plugin
against the clang backend, which records all of them). Every test is a
``known_gap_canary`` for a ``docs/contribute/known-gaps.md`` entry and for the
strict-xfail ``abiforge/known.py`` entries that name the same gap:
when one fails, the backend learned the fact -- archive the entry, drop the
corpus ``Known`` rows, and turn the canary into a regression test.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.dumper import dump
from abicheck.model import AbiSnapshot

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF .so files"),
]


def _build(tmp: Path, header: str, source: str, lang: str) -> tuple[Path, Path]:
    ext = "c" if lang == "c" else "cpp"
    h = tmp / "lib.h"
    h.write_text(
        f"#pragma GCC visibility push(default)\n{header}\n#pragma GCC visibility pop\n"
    )
    src = tmp / f"lib.{ext}"
    src.write_text(f'#include "lib.h"\n{source}\n')
    so = tmp / "libgap.so"
    cc = "gcc" if lang == "c" else "g++"
    std = "-std=c17" if lang == "c" else "-std=c++14"
    subprocess.run(
        [cc, std, "-g", "-shared", "-fPIC", "-o", str(so), str(src)],
        check=True,
        capture_output=True,
        text=True,
    )
    return so, h


def _require_gcc_plugin(lang: str) -> None:
    """Skip only when the optional, build-on-demand plugin is not built; a
    missing compiler skips before probing, and any other probe failure (a
    broken driver, a wrong ``ABICHECK_GCC_PLUGIN``) fails the test."""
    from abicheck.errors import SnapshotError
    from abicheck.extract.headers.gcc.discovery import find_plugin

    compiler = shutil.which("gcc" if lang == "c" else "g++")
    if compiler is None:
        pytest.skip("no gcc driver on PATH")
    try:
        find_plugin(compiler, lang)
    except SnapshotError as exc:
        if not str(exc).startswith("Native GCC plugin is missing"):
            raise
        pytest.skip(f"native gcc plugin not built: {exc}")


def _dump(tmp: Path, header: str, source: str, lang: str, backend: str) -> AbiSnapshot:
    if backend == "gcc":
        _require_gcc_plugin(lang)
    elif backend == "castxml" and shutil.which("castxml") is None:
        pytest.skip("castxml unavailable")
    elif (
        backend == "clang"
        and shutil.which("clang" if lang == "c" else "clang++") is None
    ):
        pytest.skip("clang unavailable")
    tmp.mkdir(parents=True, exist_ok=True)
    so, h = _build(tmp, header, source, lang)
    std = "c17" if lang == "c" else "c++14"
    return dump(
        so,
        [h],
        version="1",
        compiler="cc" if lang == "c" else "c++",
        lang=lang,
        header_backend=backend,
        gcc_options=f"-std={std}",
    )


def _function(snap: AbiSnapshot, name: str):  # type: ignore[no-untyped-def]
    found = [f for f in snap.declarations.functions if f.name == name]
    assert len(found) == 1, [f.name for f in snap.declarations.functions]
    return found[0]


def test_castxml_preserves_expanded_null_contract_indices(tmp_path: Path) -> None:
    header = """
#define NN(...) __attribute__((__nonnull__(__VA_ARGS__)))
int put(char *a, int n, char *b) NN(3, 1);
int both(char *a, char *b) NN();
int plain(void (*callback)(char *) NN(1));
char *get(void) __attribute__((returns_nonnull));
"""
    source = """
int put(char *a, int n, char *b) { return *a + n + *b; }
int both(char *a, char *b) { return *a + *b; }
int plain(void (*callback)(char *)) { return 1; }
char *get(void) { static char result; return &result; }
"""
    snap = _dump(tmp_path, header, source, "c", "castxml")
    assert _function(snap, "put").contract_attributes == ["nonnull(1,3)"]
    assert _function(snap, "both").contract_attributes == ["nonnull"]
    assert not _function(snap, "plain").contract_attributes
    assert _function(snap, "get").contract_attributes == ["returns_nonnull"]


def _va_list_fact(backend: str, tmp: Path) -> object:
    header = "#include <stdarg.h>\nint vlog(const char *fmt, va_list ap);"
    source = (
        "int vlog(const char *fmt, va_list ap) { return fmt[0] + va_arg(ap, int); }"
    )
    f = _function(_dump(tmp, header, source, "c", backend), "vlog")
    return f.params[1].is_va_list_fact


@pytest.mark.parametrize("backend", ["gcc", "clang", "castxml"])
def test_backend_marks_a_va_list_parameter(tmp_path: Path, backend: str) -> None:
    assert getattr(_va_list_fact(backend, tmp_path / backend), "value", None) is True


def test_gcc_records_dynamic_exception_spec(tmp_path: Path) -> None:
    header = "int thrower(int a) throw(int);"
    source = "int thrower(int a) throw(int) { if (a < 0) throw 1; return a; }"
    gcc = _function(_dump(tmp_path / "g", header, source, "c++", "gcc"), "thrower")
    castxml = _function(
        _dump(tmp_path / "x", header, source, "c++", "castxml"), "thrower"
    )
    assert gcc.exception_spec == castxml.exception_spec == "throw(int)"


@pytest.mark.parametrize("backend", ["gcc", "clang", "castxml"])
def test_reordering_exception_types_preserves_contract(tmp_path, backend):
    from abicheck.checker import compare
    from abicheck.model.change_catalog.kinds import ChangeKind

    snapshots = []
    for version, types in (
        ("old", "Pair<int, long>, char"),
        ("new", "char, Pair<int, long>"),
    ):
        declaration = f"int read_value() throw({types})"
        header = "template<class A, class B> struct Pair {};\n" + declaration + ";"
        snap = _dump(
            tmp_path / version, header, declaration + " { return 1; }", "c++", backend
        )
        assert _function(snap, "read_value").exception_spec
        snapshots.append(snap)
    assert ChangeKind.FUNC_EXCEPTION_SPEC_CHANGED not in {
        c.kind for c in compare(*snapshots).changes
    }


@pytest.mark.parametrize("lang", ["c", "c++"])
def test_gcc_va_list_distinguishes_pointer_to_list_and_ordinary_pointer(tmp_path, lang):
    snap = _dump(
        tmp_path,
        "#include <stdarg.h>\ntypedef va_list Args;\n"
        "void take(Args list, va_list *address, void *other);",
        "void take(Args list, va_list *address, void *other) {}",
        lang,
        "gcc",
    )
    assert [p.is_va_list_fact.value for p in _function(snap, "take").params] == [
        True,
        False,
        False,
    ]


@pytest.mark.known_gap_canary
def test_the_gcc_backend_keeps_an_unexported_declaration_public(tmp_path: Path) -> None:
    """A header-declared function the library does not export: castxml and
    clang record it HIDDEN (binary_exported false), the gcc plugin PUBLIC."""
    header = "int late_f(int x);\nint keep(int x);"
    source = "int keep(int x) { return x; }"
    gcc = _function(_dump(tmp_path / "g", header, source, "c", "gcc"), "late_f")
    castxml = _function(_dump(tmp_path / "x", header, source, "c", "castxml"), "late_f")
    assert gcc.binary_exported_fact.value is False
    assert gcc.visibility.name == "PUBLIC"
    assert castxml.visibility.name == "HIDDEN"
