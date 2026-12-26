# SPDX-License-Identifier: Apache-2.0
"""The DWARF source catalog: constructs x producers x encodings.

``abiforge.model.dwarf_catalog`` states, from the language and ABI rules, which
finding each edit must yield. The PR lane builds one library per sampled cell;
``abiforge_full`` runs every installed producer under every encoding.
"""

from __future__ import annotations

import platform
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from abiforge.model.dwarf_catalog import (
    CONSTRUCTS,
    ENCODING_BY_NAME,
    ENCODINGS,
    Encoding,
)
from abiforge.run import dwarf_catalog, toolchains

_IMAGES = {"elf", "pe", "macho"}
_LINUX_X86 = pytest.mark.skipif(
    sys.platform != "linux" or platform.machine() != "x86_64",
    reason="the PR sample builds native x86-64 ELF",
)
#: One encoding per reader: plain, version 4 units, type units, split units,
#: compressed sections, a separate debug file, the 32-bit ABI, reduced levels.
_PR_ENCODINGS = (
    "dwarf4",
    "types5",
    "split5",
    "split4-types",
    "zlib",
    "debuglink",
    "g1",
    "split5-lost",
)


def test_names_are_unique_and_never_prefix_each_other() -> None:
    names = [c.name for c in CONSTRUCTS]
    assert len(names) == len(set(names))
    assert len(ENCODING_BY_NAME) == len(ENCODINGS)


def test_a_claim_needs_an_edit_and_an_edit_of_the_abi_needs_a_claim() -> None:
    for construct in CONSTRUCTS:
        if construct.claims:
            edited = construct.old != construct.new
            before, after = construct.switches
            assert edited or before != after, construct.name
            assert all(claim.kinds for claim in construct.claims), construct.name
        assert "$" in construct.old and "$" in construct.new, construct.name


def test_claimed_kinds_exist() -> None:
    from abiforge.checkers.kind_catalog import kind_names

    known = set(kind_names())
    claimed = {k for c in CONSTRUCTS for claim in c.claims for k in claim.kinds}
    claimed |= {k for c in CONSTRUCTS for k in c.at_type}
    assert claimed <= known


def test_every_silence_names_a_real_scope() -> None:
    producer = re.compile(r"(gcc|clang)\d*(-\w+)?")
    for construct in CONSTRUCTS:
        for who, why in construct.silent:
            only, _, scope = who.rpartition("/")
            assert why, construct.name
            assert not only or producer.fullmatch(only), (construct.name, who)
            assert (
                scope in ENCODING_BY_NAME
                or scope in _IMAGES
                or re.fullmatch(r"dwarf<\d", scope)
                or producer.fullmatch(scope)
            ), (construct.name, who)


@pytest.mark.parametrize("encoding", ENCODINGS, ids=lambda e: e.name)
def test_a_reference_is_a_lossless_encoding_of_the_same_target(
    encoding: Encoding,
) -> None:
    reference = ENCODING_BY_NAME[encoding.reference]
    assert not reference.reduced
    assert (reference.image, reference.target) == (encoding.image, encoding.target)
    assert set(encoding.families) <= set(reference.families)


def test_silence_is_scoped_to_the_named_producer() -> None:
    cdouble = next(c for c in CONSTRUCTS if c.name == "cdouble")
    dll, elf = ENCODING_BY_NAME["mingw-clang5"], ENCODING_BY_NAME["dwarf5"]
    assert cdouble.silence("clang14", dll)
    assert not cdouble.silence("clang18", dll)
    assert not cdouble.silence("clang14", elf)


@pytest.mark.parametrize("packed", [False, True])
def test_a_package_without_units_is_never_judged(
    packed: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GNU dwp succeeds on MIPS objects and writes none of their sections;
    llvm-dwp is asked next."""
    asked = []

    def dwp(command: list[str], work: Path) -> SimpleNamespace:
        asked.append(command[0])
        content = b"\x7fELF .debug_info.dwo" if packed else b"\x7fELF .debug_cu_index"
        (work / command[command.index("-o") + 1]).write_bytes(content)
        return SimpleNamespace(returncode=0, stderr="", stdout="")

    monkeypatch.setattr(dwarf_catalog, "_run", dwp)
    monkeypatch.setattr(dwarf_catalog, "_tool", lambda *names: names[0])
    tool = SimpleNamespace(
        id="gcc", cc="mips64el-linux-gnuabi64-gcc-12", arch="mips64el"
    )
    encoding = ENCODING_BY_NAME["dwp4"]
    if packed:
        dwarf_catalog._post(tool, encoding, tmp_path)
        assert asked == ["mips64el-linux-gnuabi64-dwp"]
        return
    with pytest.raises(
        dwarf_catalog.Unavailable, match="llvm-dwp packs no unit of mips64el"
    ):
        dwarf_catalog._post(tool, encoding, tmp_path)
    assert asked == ["mips64el-linux-gnuabi64-dwp", "llvm-dwp"]


def _raises(exc: Exception):
    def run(*_: object) -> None:
        raise exc

    return run


_LATE = dwarf_catalog.Unavailable("dwp did not finish")
_ABSENT = dwarf_catalog.Unavailable("dwp is not installed")


@pytest.mark.parametrize(
    ("status", "tool", "impossible"),
    [
        (-11, None, True),  # the crash itself
        ("dwp: internal error in make_object, at dwp.cc:1064", None, True),
        ("compile unit exceeds .debug_info section range: 9 >= 6", None, True),
        ("No space left on device", None, False),
        (0, None, True),  # it says success and packs nothing
        (_LATE, None, False),
        (0, _ABSENT, False),
    ],
)
@pytest.mark.parametrize("cell", sorted(dwarf_catalog._NEVER_PACKED))
def test_only_what_was_seen_of_a_packager_is_its_limit(
    cell: tuple[str, str],
    status: object,
    tool: Exception | None,
    impossible: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / f"{dwarf_catalog.LIBRARY}.dwp").write_bytes(b"\x7fELF")
    said = status if isinstance(status, str) else ""
    done = SimpleNamespace(returncode=1 if said else status, stderr=said, stdout="")
    late = isinstance(status, Exception)
    monkeypatch.setattr(
        dwarf_catalog, "_run", _raises(status) if late else lambda *_: done
    )
    monkeypatch.setattr(
        dwarf_catalog, "_tool", _raises(tool) if tool else lambda *names: names[0]
    )
    producer, step = cell
    if tool and step == "llvm-dwp":
        pytest.skip("no second packager is asked")
    made = SimpleNamespace(id=producer, arch="any")
    with pytest.raises(dwarf_catalog.Unavailable) as caught:
        dwarf_catalog._pack(made, step, "dwp", tmp_path)
    assert isinstance(caught.value, dwarf_catalog.Impossible) is impossible


@pytest.mark.parametrize("encoding", ENCODINGS, ids=lambda e: e.name)
def test_a_recorded_cell_is_judged_by_its_producers_rules(
    encoding: Encoding, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A replay names the encoding only; run and replay must read it alike."""
    used: list[Encoding] = []
    monkeypatch.setattr(dwarf_catalog, "snapshot", lambda *_, **__: None)
    monkeypatch.setattr(dwarf_catalog, "extraction_disclosures", lambda _: ())
    monkeypatch.setattr(dwarf_catalog, "round_trip_snapshot", lambda s, _: s)
    monkeypatch.setattr(dwarf_catalog, "_judge", lambda *_: ())
    monkeypatch.setattr(dwarf_catalog, "_score", lambda _, e, *__: used.append(e))
    for producer in ("gcc13", *encoding.reduced_by):
        result = dwarf_catalog.CellResult(producer, encoding.name)
        dwarf_catalog.judge_cell(result, encoding, (), tmp_path)
        assert used[-1].reduced == (encoding.reduced or producer != "gcc13")


@pytest.mark.parametrize("loses", [False, True])
def test_a_cell_whose_saved_snapshots_compare_differently_fails(
    loses: bool, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(dwarf_catalog, "snapshot", lambda *_, **__: "fresh")
    monkeypatch.setattr(dwarf_catalog, "extraction_disclosures", lambda _: ())
    kept = "saved" if loses else "fresh"
    monkeypatch.setattr(dwarf_catalog, "round_trip_snapshot", lambda *_: kept)
    monkeypatch.setattr(dwarf_catalog, "_judge", lambda *sides: sides)
    monkeypatch.setattr(dwarf_catalog, "_score", lambda *_: None)
    result = dwarf_catalog.CellResult("gcc13", "dwarf5")
    dwarf_catalog.judge_cell(result, ENCODINGS[0], (), tmp_path)
    assert result.status == ("error" if loses else "ok")
    assert not list(tmp_path.iterdir())  # a recording archives this directory


@pytest.mark.parametrize(
    ("said", "impossible"),
    [
        ("dwz: a.so: Unknown debugging section .debug_addr", True),
        ("dwz: a.so: DWARF compression not beneficial", False),
        ("dwz: No space left on device", False),
    ],
)
def test_only_a_limit_of_the_format_tool_is_impossible(
    said: str, impossible: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    failed = SimpleNamespace(returncode=1, stderr=said, stdout="")
    monkeypatch.setattr(dwarf_catalog, "_run", lambda *_: failed)
    with pytest.raises(dwarf_catalog.Unavailable) as caught:
        dwarf_catalog._checked(["dwz"], tmp_path)
    assert isinstance(caught.value, dwarf_catalog.Impossible) is impossible


@pytest.mark.parametrize(
    ("said", "absent"),
    [
        ("gcc-12: error: unrecognized argument in option '-gz=zstd'", True),
        ("gcc: error: unrecognized command-line option '-m32'", True),
        ("clang: error: unsupported argument 'zstd' to option '-gz='", True),
        ("gcc-9: error: '-gdwarf64' is ambiguous; use '-gdwarf-64' for", True),
        ("/usr/bin/ld: cannot find -lgcc: No such file or directory", False),
        ("fatal error: bits/libc-header-start.h: No such file", False),
        ("", False),
    ],
)
def test_a_missing_library_is_not_a_missing_switch(said: str, absent: bool) -> None:
    assert bool(dwarf_catalog._NO_SWITCH.search(said)) is absent


def _explain(result: dwarf_catalog.CellResult) -> str:
    lines = [
        *(f"missing {m}" for m in result.missing),
        *(f"noise {n}" for n in result.noise),
        *(f"drift {d}" for d in result.drift),
        *(f"undisclosed {u}" for u in result.undisclosed),
    ]
    return "\n".join([f"{result.producer} {result.encoding} {result.reason}", *lines])


_FAKE = SimpleNamespace(id="gcc99", family="gcc", arch="x86_64", cc="gcc")


def test_a_cell_that_compiles_nothing_is_never_a_pass(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(dwarf_catalog, "supported", lambda *_: False)
    monkeypatch.setattr(toolchains, "rejects_flags", lambda *_: False)
    quiet = SimpleNamespace(returncode=0, stderr="", stdout="")
    monkeypatch.setattr(dwarf_catalog, "_run", lambda *_: quiet)
    plain = ENCODING_BY_NAME["dwarf5"]
    result = dwarf_catalog.run_cell(_FAKE, plain, CONSTRUCTS[:3], tmp_path)
    assert result.status == "unavailable"
    assert not result.passed


def test_a_compiler_crash_costs_one_construct_not_the_cell(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    first, crashing, last = CONSTRUCTS[:3]
    judged: list[str] = []

    def build(
        tc: object, encoding: Encoding, side: str, usable: list, *_: Path
    ) -> None:
        if crashing in usable and side == "new":
            raise dwarf_catalog.Crashed(crashing)

    def judge(result: object, encoding: Encoding, usable: list, work: Path) -> object:
        judged.extend(c.name for c in usable)
        return result

    monkeypatch.setattr(dwarf_catalog, "supported", lambda *_: True)
    monkeypatch.setattr(toolchains, "rejects_flags", lambda *_: False)
    monkeypatch.setattr(dwarf_catalog, "build", build)
    monkeypatch.setattr(dwarf_catalog, "judge_cell", judge)
    plain = ENCODING_BY_NAME["dwarf5"]
    result = dwarf_catalog.run_cell(_FAKE, plain, CONSTRUCTS[:3], tmp_path)
    assert judged == [first.name, last.name]
    assert result.unsupported == [crashing.name]


def test_apple_clang_shares_the_silences_of_every_clang() -> None:
    clang = [c for c in CONSTRUCTS if c.silence("clang99", ENCODING_BY_NAME["dwarf4"])]
    assert clang
    for construct in clang:
        assert construct.silence("apple-clang17-aarch64", ENCODING_BY_NAME["dwarf4"])


def test_a_probe_that_does_not_finish_explains_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def hang(*_: object) -> None:
        raise dwarf_catalog.Unavailable("cc did not finish")

    monkeypatch.setattr(dwarf_catalog, "_run", hang)
    monkeypatch.setattr(dwarf_catalog.toolchains, "rejects_flags", lambda *_: True)
    encoding = ENCODING_BY_NAME["dwarf5"]
    result = dwarf_catalog.run_cell(_FAKE, encoding, CONSTRUCTS[:1], Path())
    assert result.status == "unavailable"


def test_apple_clang_builds_only_mach_o(tmp_path: Path) -> None:
    apple = SimpleNamespace(id="apple-clang17", family="apple-clang", arch="aarch64")
    for encoding in ENCODINGS:
        if encoding.image != "macho":
            result = dwarf_catalog.run_cell(apple, encoding, CONSTRUCTS[:1], tmp_path)
            assert result.status == "not-applicable", encoding.name


@pytest.mark.parametrize(
    ("said", "ids"),
    [
        ("Intel(R) oneAPI DPC++/C++ Compiler 2026.3.0 (2026.3.0.1)", ["icx2026"]),
        ("clang version 18.1.3", []),
    ],
)
def test_the_intel_compiler_is_a_producer_of_its_own(
    monkeypatch: pytest.MonkeyPatch, said: str, ids: list[str]
) -> None:
    monkeypatch.setattr(dwarf_catalog.shutil, "which", lambda name: name)
    monkeypatch.setattr(
        dwarf_catalog, "_run", lambda *_: SimpleNamespace(stdout=said, stderr="")
    )
    found = dwarf_catalog.intel_toolchains()
    assert [t.id for t in found] == ids
    assert all(t.gnu_like for t in found)


@pytest.mark.parametrize("status", [-11, 1, 0])
def test_a_producer_whose_units_are_packed_has_no_such_limit(
    status: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / f"{dwarf_catalog.LIBRARY}.dwp").write_bytes(b"\x7fELF")
    done = SimpleNamespace(returncode=status, stderr="", stdout="")
    monkeypatch.setattr(dwarf_catalog, "_run", lambda *_: done)
    monkeypatch.setattr(dwarf_catalog, "_tool", lambda *names: names[0])
    made = SimpleNamespace(id="gcc13", arch="any")
    with pytest.raises(dwarf_catalog.Unavailable) as caught:
        dwarf_catalog._pack(made, "dwp", "dwp", tmp_path)
    assert not isinstance(caught.value, dwarf_catalog.Impossible)


@pytest.mark.parametrize(
    ("arch", "encoding", "pic"),
    [("x86_64", "dwarf5", True), ("x86_64", "mingw-clang5", False)]
    + [("mingw64", "mingw5", False)],
)
def test_code_for_windows_is_built_without_pic(
    arch: str, encoding: str, pic: bool
) -> None:
    tc = SimpleNamespace(arch=arch, driver=lambda lang: "cc")
    flags = ENCODING_BY_NAME[encoding].flags
    command = dwarf_catalog._compile(tc, CONSTRUCTS[0], flags)
    assert ("-fPIC" in command) is pic


@pytest.mark.integration
@_LINUX_X86
@pytest.mark.parametrize("encoding", _PR_ENCODINGS)
@pytest.mark.parametrize("family", ["gcc", "clang"])
def test_pr_sample(family: str, encoding: str) -> None:
    native = [t for t in toolchains.build_toolchains() if t.family == family]
    if not native:
        pytest.skip(f"no {family} installed")
    newest = max(native, key=lambda t: t.version)
    (result,) = dwarf_catalog.run_catalog([newest], [ENCODING_BY_NAME[encoding]])
    if result.status in ("unavailable", "not-applicable"):
        pytest.skip(result.reason)
    assert result.passed, _explain(result)
    assert result.checked > 100


@pytest.mark.integration
@pytest.mark.abiforge_full
@_LINUX_X86
@pytest.mark.parametrize("encoding", ENCODINGS, ids=lambda e: e.name)
def test_every_producer_under(encoding: Encoding) -> None:
    producers = [t for t in toolchains.build_toolchains() if t.gnu_like]
    producers += dwarf_catalog.cross_toolchains()
    producers += dwarf_catalog.intel_toolchains()
    results = dwarf_catalog.run_catalog(producers, [encoding])
    failed = [
        r for r in results if r.status == "error" or (r.status == "ok" and not r.passed)
    ]
    assert not failed, "\n\n".join(map(_explain, failed))
    if not any(r.status == "ok" for r in results):
        pytest.skip("; ".join(sorted({r.reason for r in results})))


def test_a_recording_is_stale_once_its_switches_change() -> None:
    from dataclasses import replace

    from abiforge.model.dwarf_catalog import CONSTRUCTS
    from abiforge.run.dwarf_recorded import _digest

    switched = next(c for c in CONSTRUCTS if c.switches[0] != c.switches[1])
    reverse = replace(switched, switches=switched.switches[::-1])
    assert _digest([switched]) != _digest([reverse])


def test_a_compiler_that_does_not_start_leaves_its_cell_unavailable(
    tmp_path: Path,
) -> None:
    """A tool can disappear, or lose its interpreter, after it was found."""
    gone = tmp_path / "gone-cc"
    unrunnable = tmp_path / "bad-cc"
    unrunnable.write_text("#!/nonexistent/interpreter\n", encoding="utf-8")
    unrunnable.chmod(0o755)
    for cc in (gone, unrunnable):
        with pytest.raises(dwarf_catalog.Unavailable, match="did not start"):
            dwarf_catalog._run([cc, "-c"], tmp_path)
        assert not dwarf_catalog._says(re.compile(""), [cc, "-c"])


def test_a_packer_that_writes_no_package_packed_nothing(tmp_path: Path) -> None:
    assert not dwarf_catalog._packed(tmp_path)
    package = tmp_path / f"{dwarf_catalog.LIBRARY}.dwp"
    package.write_bytes(b"\x7fELF")
    assert not dwarf_catalog._packed(tmp_path)
    package.write_bytes(b"\x7fELF .debug_info.dwo")
    assert dwarf_catalog._packed(tmp_path)
