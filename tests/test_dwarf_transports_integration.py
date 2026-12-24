# SPDX-License-Identifier: Apache-2.0
"""DWARF is read wherever the build left it, and its absence is stated.

One edit (a widened field) is carried through every packaging of the same
debug info: inline, split, packaged, linked, a PE image, a Mach-O dSYM. The
finding must not depend on the packaging, and a lost file must never read as a
clean comparison.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from abicheck.workflows.dump.cache.api import _cache_key_for
from tests._abicheck_subprocess import abicheck_command
from tests._dump_cache_request import dump_request

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not sys.platform.startswith("linux"), reason="ELF tools"),
]

_SOURCE = (
    "struct Rec {{ {field} a; int b; }};\nint use(struct Rec *r) {{ return r->b; }}\n"
)


def _need(*tools: str) -> str:
    for tool in tools:
        if shutil.which(tool):
            return tool
    pytest.skip(f"{tools[0]} not installed")


def _run(cwd: Path, *cmd: str) -> None:
    done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=False)
    if done.returncode:
        pytest.skip(f"{cmd[0]}: {done.stderr[-300:]}")


def _side(tmp: Path, name: str, field: str) -> Path:
    home = tmp / name
    home.mkdir()
    (home / "rec.c").write_text(_SOURCE.format(field=field))
    return home


def _inline(home: Path) -> Path:
    _run(home, "gcc", "-g", "-shared", "-fPIC", "rec.c", "-o", "librec.so")
    return home / "librec.so"


def _split(home: Path) -> Path:
    # Compiled apart, so the .dwo keeps the name the skeleton records.
    _run(home, "gcc", "-g", "-gsplit-dwarf", "-fPIC", "-c", "rec.c")
    _run(home, "gcc", "-shared", "rec.o", "-o", "librec.so")
    assert (home / "rec.dwo").is_file()
    return home / "librec.so"


def _packaged(home: Path) -> Path:
    cc = _need("clang", "clang-18", "clang-19", "clang-20", "clang-17")
    dwp = _need("llvm-dwp", "llvm-dwp-18", "llvm-dwp-19", "llvm-dwp-20", "llvm-dwp-17")
    _run(home, cc, "-g", "-gsplit-dwarf", "-fPIC", "-c", "rec.c")
    _run(home, cc, "-shared", "rec.o", "-o", "librec.so")
    _run(home, dwp, "-e", "librec.so", "-o", "librec.so.dwp")
    (home / "rec.dwo").unlink()
    return home / "librec.so"


def _linked(home: Path) -> Path:
    lib = _inline(home)
    tool = _need("objcopy")
    _run(home, tool, "--only-keep-debug", "librec.so", "librec.so.debug")
    _run(home, tool, "--strip-debug", "librec.so")
    _run(home, tool, "--add-gnu-debuglink=librec.so.debug", "librec.so")
    return lib


def _dll(home: Path) -> Path:
    cc = _need("x86_64-w64-mingw32-gcc-posix", "x86_64-w64-mingw32-gcc")
    _run(home, cc, "-g", "-shared", "rec.c", "-o", "rec.dll")
    return home / "rec.dll"


def _dylib(home: Path) -> Path:
    cc = _need("clang", "clang-18", "clang-19", "clang-20")
    linker = _need("ld64.lld", "ld64.lld-18", "ld64.lld-19", "ld64.lld-20")
    dsymutil = _need("dsymutil", "dsymutil-20", "dsymutil-19", "dsymutil-18")
    _run(home, cc, "--target=arm64-apple-macos13", "-g", "-c", "rec.c")
    _run(
        home,
        *(linker, "-arch", "arm64", "-platform_version", "macos", "13.0", "13.0"),
        *("-dylib", "-undefined", "dynamic_lookup", "rec.o", "-o", "librec.dylib"),
    )
    _run(home, dsymutil, "librec.dylib", "-o", "librec.dylib.dSYM")
    return home / "librec.dylib"


_CARRIERS: dict[str, tuple[Callable[[Path], Path], str]] = {
    "inline": (_inline, ""),
    "split": (_split, "rec.dwo"),
    "packaged": (_packaged, "librec.so.dwp"),
    "debuglink": (_linked, "librec.so.debug"),
    "dll": (_dll, ""),
    "dsym": (_dylib, "librec.dylib.dSYM"),
}


def _compare(old: Path, new: Path, *extra: str) -> tuple[int, dict]:
    report = new.parent / "report.json"
    report.unlink(missing_ok=True)
    done = subprocess.run(
        abicheck_command("compare", old, new, *extra, "-o", f"json={report}"),
        capture_output=True,
        text=True,
        check=False,
    )
    assert report.exists(), done.stderr
    return done.returncode, json.loads(report.read_text())


def _kinds(report: dict) -> set[str]:
    return {c["kind"] for c in report["changes"]}


@pytest.mark.parametrize("carrier", _CARRIERS)
def test_an_edit_is_found_and_an_identical_build_is_clean(
    tmp_path: Path, carrier: str
) -> None:
    build, _ = _CARRIERS[carrier]
    old = build(_side(tmp_path, "old", "int"))
    same = build(_side(tmp_path, "same", "int"))
    new = build(_side(tmp_path, "new", "long long"))

    code, report = _compare(old, new)
    assert (code, report["verdict"]) == (4, "BREAKING")
    assert "type_size_changed" in _kinds(report)

    code, report = _compare(old, same)
    assert (code, report["verdict"]) == (0, "NO_CHANGE")


@pytest.mark.parametrize("carrier", [k for k, v in _CARRIERS.items() if v[1]])
def test_a_lost_debug_file_is_not_a_clean_comparison(
    tmp_path: Path, carrier: str
) -> None:
    build, companion = _CARRIERS[carrier]
    sides = []
    for name, field in (("old", "int"), ("new", "long long")):
        lib = build(_side(tmp_path, name, field))
        kept = tmp_path / "kept" / name
        kept.mkdir(parents=True)
        (lib.parent / companion).rename(kept / companion)
        sides.append((lib, kept))
    (old, old_debug), (new, new_debug) = sides

    code, report = _compare(old, new)
    assert code == 1, report["verdict"]
    assert not {k for k in _kinds(report) if k.startswith("type_")}

    # The same files, named by --debug-info, restore the finding.
    code, report = _compare(
        old, new, "--debug-info", f"old={old_debug}", "--debug-info", f"new={new_debug}"
    )
    assert code == 4
    assert "type_size_changed" in _kinds(report)


@pytest.mark.parametrize("carrier", ["split", "packaged", "debuglink"])
def test_the_cache_key_covers_a_linked_debug_file(tmp_path: Path, carrier: str) -> None:
    build, companion = _CARRIERS[carrier]
    lib = build(_side(tmp_path, "one", "int"))
    request = dump_request(path=lib, binary_fmt="elf")
    with_file = _cache_key_for(request)
    (lib.parent / companion).unlink()
    assert with_file
    assert _cache_key_for(request) != with_file


@pytest.mark.parametrize("target", ["elf", "macho", "pe32"])
def test_an_asm_label_is_matched_to_its_export(tmp_path: Path, target: str) -> None:
    """The object format may prefix a C name with ``_``; an asm label never is."""
    source = 'int renamed({t} v) __asm__("{label}");\nint renamed({t} v) {{ return (int) v; }}\n'
    # The PE linker exports a 32-bit symbol without its leading underscore.
    label = "_other_name" if target == "pe32" else "other_name"
    libs = []
    for name, kind in (("old", "int"), ("new", "double")):
        home = _side(tmp_path, name, "int")
        (home / "rec.c").write_text(source.format(t=kind, label=label))
        if target == "elf":
            libs.append(_inline(home))
        elif target == "macho":
            libs.append(_dylib(home))
        else:
            cc = _need("i686-w64-mingw32-gcc-posix", "i686-w64-mingw32-gcc")
            _run(home, cc, "-g", "-shared", "rec.c", "-o", "rec.dll")
            libs.append(home / "rec.dll")
    code, report = _compare(*libs)
    assert code == 4
    assert "func_params_changed" in _kinds(report)


def test_an_emulated_tls_variable_is_described(tmp_path: Path) -> None:
    """MinGW exports ``__emutls_v.x`` for a thread-local ``x``."""
    cc = _need("x86_64-w64-mingw32-gcc-posix", "x86_64-w64-mingw32-gcc")
    libs = []
    for name, kind in (("old", "int"), ("new", "long long")):
        home = _side(tmp_path, name, "int")
        (home / "rec.c").write_text(f"__thread {kind} counter = 1;\n")
        _run(home, cc, "-g", "-shared", "rec.c", "-o", "rec.dll")
        libs.append(home / "rec.dll")
    code, report = _compare(*libs)
    assert code == 4
    assert "var_type_changed" in _kinds(report)


@pytest.mark.parametrize("level", ["-g1", "-g0"])
@pytest.mark.parametrize("cc", ["gcc", "x86_64-w64-mingw32-gcc-posix"])
def test_a_side_without_type_information_loses_no_types(
    tmp_path: Path, cc: str, level: str
) -> None:
    """One described and one undescribed unit: the types of the second are
    unknown, not removed."""
    _need(cc)
    lib = "librec.so" if cc == "gcc" else "rec.dll"
    libs = []
    for name, second in (("old", "-g"), ("new", level)):
        home = _side(tmp_path, name, "int")
        (home / "two.c").write_text(
            "struct Two { int z; };\ntypedef struct Two two_t;\nenum Tag { TAG_A };\n"
            "int two(two_t *t, enum Tag g) { return t->z + g; }\n"
        )
        _run(home, cc, "-g", "-fPIC", "-c", "rec.c")
        _run(home, cc, second, "-fPIC", "-c", "two.c")
        _run(home, cc, "-shared", "rec.o", "two.o", "-o", lib)
        libs.append(home / lib)
    for old, new in (libs, libs[::-1]):
        code, report = _compare(old, new)
        assert code in (0, 1), _kinds(report)
        assert not {k for k in _kinds(report) if k.startswith(("type_", "enum_"))}
        assert report["verdict"] != "BREAKING"


@pytest.mark.parametrize("carrier", ["inline", "dll"])
def test_a_stripped_side_changes_no_signature(tmp_path: Path, carrier: str) -> None:
    build, _ = _CARRIERS[carrier]
    old = build(_side(tmp_path, "old", "int"))
    new = build(_side(tmp_path, "new", "int"))
    _run(new.parent, _need("x86_64-w64-mingw32-strip", "strip"), "-g", new.name)
    for pair in ((old, new), (new, old)):
        code, report = _compare(*pair)
        assert code in (0, 1), _kinds(report)
        assert not _kinds(report) & {"func_params_changed", "func_return_changed"}
        assert not {k for k in _kinds(report) if k.startswith("type_")}


@pytest.mark.parametrize("compiler", ["gcc", "rustc"])
def test_a_return_change_at_debug_level_one_is_unconfirmed(
    tmp_path: Path, compiler: str
) -> None:
    """Level one (Rust's ``debug = 1``) writes no return types, so the break
    cannot be seen; the run must not read as clean."""
    _need(compiler)
    libs = []
    for name, kinds in (("old", ("int", "i32")), ("new", ("double", "f64"))):
        home = _side(tmp_path, name, "int")
        if compiler == "gcc":
            (home / "rec.c").write_text(f"{kinds[0]} get(void) {{ return 1; }}\n")
            _run(home, "gcc", "-g1", "-shared", "-fPIC", "rec.c", "-o", "librec.so")
        else:
            (home / "rec.rs").write_text(
                f'#[no_mangle] pub extern "C" fn get() -> {kinds[1]} {{ 1 as {kinds[1]} }}\n'
            )
            _run(
                home,
                *("rustc", "--crate-type=cdylib", "-C", "debuginfo=1"),
                *("rec.rs", "-o", "librec.so"),
            )
        libs.append(home / "librec.so")
    code, report = _compare(*libs)
    assert (code, report["verdict"]) == (1, "UNCONFIRMED")
    assert report["analysis_assurance"]["status"] == "partial"


@pytest.mark.parametrize("compiler", ["gcc", "clang"])
def test_a_bit_field_stays_put_across_dwarf_versions(
    tmp_path: Path, compiler: str
) -> None:
    """DWARF 5 places a bit-field from the start of its record, DWARF 4 inside
    its storage unit; a rebuild with the other version moves nothing."""
    _need(compiler)
    body = "struct R { int *p; unsigned b : 3; unsigned c : 5, : 4, d : 9; long l; };"
    libs = []
    for version in (4, 5):
        home = _side(tmp_path, str(version), "int")
        (home / "rec.c").write_text(f"{body}\nint use(struct R *r) {{ return r->c; }}")
        flags = ("-shared", "-fPIC", f"-gdwarf-{version}")
        _run(home, compiler, *flags, "rec.c", "-o", "librec.so")
        libs.append(home / "librec.so")
    for old, new in (libs, libs[::-1]):
        code, report = _compare(old, new)
        assert (code, _kinds(report)) == (0, set())


@pytest.mark.parametrize(
    "flags", ["-gdwarf-5", "-gdwarf-4", "-gdwarf-4 -gstrict-dwarf"]
)
def test_a_raised_member_alignment_at_the_same_size(tmp_path: Path, flags: str) -> None:
    """Strict DWARF 4 has no word for an alignment; the other two do."""
    _need("gcc")
    libs = []
    for name, spec in (("old", ""), ("new", "_Alignas(64) ")):
        home = _side(tmp_path, name, "int")
        (home / "rec.c").write_text(
            f"struct R {{ {spec}char a[64]; }};\n"
            "int use(struct R *r) { return r->a[0]; }"
        )
        _run(
            home, "gcc", "-shared", "-fPIC", *flags.split(), "rec.c", "-o", "librec.so"
        )
        libs.append(home / "librec.so")
    code, report = _compare(*libs)
    found = "type_alignment_changed" in _kinds(report)
    assert (code, found) == ((0, False) if "strict" in flags else (4, True))


def test_an_alignment_one_side_leaves_open_is_stated(tmp_path: Path) -> None:
    """The old build used strict DWARF 4, so its alignment is not known."""
    _need("gcc")
    libs = []
    for name, spec, flags in (
        ("old", "", ("-gdwarf-4", "-gstrict-dwarf")),
        ("new", "_Alignas(64) ", ("-gdwarf-4",)),
    ):
        home = _side(tmp_path, name, "int")
        (home / "rec.c").write_text(
            f"struct R {{ {spec}char a[64]; }};\n"
            "int use(struct R *r) { return r->a[0]; }"
        )
        _run(home, "gcc", "-shared", "-fPIC", *flags, "rec.c", "-o", "librec.so")
        libs.append(home / "librec.so")
    _, report = _compare(*libs)
    assurance = report["analysis_assurance"]
    assert assurance["status"] == "partial"
    assert any("alignment of R" in note for note in assurance["notes"])


@pytest.mark.parametrize("compiler", ["gcc", "x86_64-w64-mingw32-gcc"])
@pytest.mark.parametrize(
    "runtime",
    [
        '__attribute__((visibility("hidden"))) int crt(void) { return z.q; }',
        # No declaration another file could name.
        "static __attribute__((constructor)) void crt(void) { z.q = 1; }",
    ],
    ids=["hidden", "static"],
)
def test_debug_info_of_linked_in_code_is_no_type_evidence(
    tmp_path: Path, compiler: str, runtime: str
) -> None:
    """A runtime built with -g says nothing about the exports built without it."""
    _need(compiler)
    libs = []
    for name, value in (("old", 1), ("new", 2)):
        home = _side(tmp_path, name, "int")
        export = "__declspec(dllexport) " if "mingw" in compiler else ""
        (home / "api.c").write_text(f"{export}int api(void) {{ return {value}; }}\n")
        (home / "crt.c").write_text(
            f"struct Z {{ int q; }}; static struct Z z;\n{runtime}\n"
        )
        flags = [] if "mingw" in compiler else ["-fPIC"]
        _run(home, compiler, *flags, "-c", "api.c")
        _run(home, compiler, *flags, "-g", "-c", "crt.c")
        library = "librec.dll" if "mingw" in compiler else "librec.so"
        _run(home, compiler, "-shared", "api.o", "crt.o", "-o", library)
        libs.append(home / library)
    code, report = _compare(*libs)
    assert (code, _kinds(report)) == (1, set())
