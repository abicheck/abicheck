# SPDX-License-Identifier: Apache-2.0
"""Build the DWARF source catalog and judge a checker on it.

``python -m abiforge.run.dwarf_catalog OUT.json [--producer gcc13]
[--encoding split5] [--construct bitfield_width]``

One *cell* is a producer and an encoding. Every construct the producer accepts
is its own translation unit of one library, so a cell also exercises many
units, cross-unit duplicates and each packaging step. Three questions per cell:

* **detected** -- each claim of :mod:`abiforge.model.dwarf_catalog` has a
  finding on its entity (lossless encodings);
* **quiet** -- neutral constructs, and the old library compared with the same
  source under the reference encoding, yield no finding;
* **disclosed** -- a reduced encoding reads as unconfirmed, never as clean.

``llvm-dwarfdump --verify`` and GNU ``readelf`` are not consulted for the
answer: the claims are language facts and hold for any correct producer.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field, replace
from functools import cache
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from abiforge.checkers.abicheck import (
    CHECKER,
    extraction_disclosures,
    round_trip_snapshot,
    snapshot,
)
from abiforge.model.config import Toolchain
from abiforge.model.dwarf_catalog import (
    CONSTRUCTS,
    ENCODING_BY_NAME,
    ENCODINGS,
    PREFIX,
    Construct,
    Encoding,
)
from abiforge.model.finding import Finding
from abiforge.run import toolchains

LIBRARY = "libdwarf_catalog.so"
#: GCC cross compilers whose libraries are PE images.
_MINGW = {"mingw64": "x86_64-w64-mingw32", "mingw32": "i686-w64-mingw32"}
#: How each 64-bit GCC cross compiler spells the narrower data models that x86
#: calls ``-m32`` and ``-mx32``. A target without an entry has no such model.
_NARROWER = {
    "-m32": {
        "powerpc64": ("-m32",),
        "powerpc64le": ("-m32",),
        "sparc64": ("-m32",),
        "s390x": ("-m31",),
        "mips64el": ("-mabi=32",),
        "riscv64": ("-march=rv32gc", "-mabi=ilp32d"),
    },
    "-mx32": {"mips64el": ("-mabi=n32",), "aarch64": ("-mabi=ilp32",)},
}
_POST_TOOLS = {
    "dwp": "dwp",
    "llvm-dwp": "llvm-dwp",
    "dwz": "dwz",
    "dwz-multifile": "dwz",
    "dwz-sup": "dwz",
    "dwz-lost": "dwz",
    "debuglink": "objcopy",
    "zstd": "objcopy",
}


#: Facts of the symbol table and the code, which an optimizer really changes.
_CODEGEN_KINDS = frozenset(
    {
        "FUNC_REMOVED",
        "FUNC_REMOVED_ELF_ONLY",
        "FUNC_VISIBILITY_CHANGED",
        "SYMBOL_BINDING_CHANGED",
        "SYMBOL_BINDING_STRENGTHENED",
        "SYMBOL_SIZE_CHANGED",
        "VAR_REMOVED",
        "VAR_ALIGNMENT_CHANGED",
        "VAR_ALIGNMENT_DECREASED",
        "FRAME_REGISTER_CHANGED",
        "EXPORTED_OBJECT_ALIGNMENT_REDUCED",
        "SYMBOL_BINDING_LOST_UNIQUE",
        "VAR_REMOVED_ELF_ONLY",
    }
)


class Unavailable(RuntimeError):
    """The host cannot build a cell; never a pass."""


class Impossible(Unavailable):
    """No release of the tools writes such a file, so no library has it."""


class Crashed(Unavailable):
    """The compiler itself failed on one construct under these switches."""

    def __init__(self, construct: Construct) -> None:
        super().__init__(f"the compiler crashes on {construct.name}")
        self.construct = construct


#: What a driver says of a switch it does not have, as against one it has but
#: cannot carry out here (a missing library or assembler).
_NO_SWITCH = re.compile(
    r"unrecognized (command-line option|argument)|unsupported (argument|option)"
    r"|unknown argument|is ambiguous; use"
)
#: Clang of a compiler built without the back end of the asked target.
_NO_BACKEND = re.compile(
    r"No available targets are compatible with triple"
    r"|unsupported option 'SVML' for target"  # what icx says first
)
#: dwz(1): "DW_FORM_addrx and .debug_addr ... are not supported yet" (0.17 too).
_NO_DWZ = "Unknown debugging section .debug_addr"


#: Units GNU dwp 2.42 and llvm-dwp 14, 18 and 20 were each seen to fail on, one by
#: one: no library built so has a package.
_NEVER_PACKED = {
    ("clang8", "llvm-dwp"): "llvm-dwp crashes on a string offset table of Clang 8",
    ("gcc13-hppa", "dwp"): "no dwp reads PA-RISC objects",
    ("gcc13-m68k", "dwp"): "no dwp reads m68k objects",
    ("gcc13-mips", "dwp"): "no dwp reads big-endian MIPS objects",
}
#: What dwp and llvm-dwp say of an object whose architecture they do not read.
_CANNOT_PACK = re.compile(
    r"internal error in make_object|compile unit exceeds \.debug_info section range"
)


@dataclass
class CellResult:
    """The checker's answer for one producer and encoding."""

    producer: str
    encoding: str
    status: str = "ok"
    reason: str = ""
    unsupported: list[str] = field(default_factory=list)
    checked: int = 0
    #: ``construct: entity expected kinds`` a lossless cell did not report.
    missing: list[str] = field(default_factory=list)
    #: Claims the producer writes no DWARF for; reported, never a pass.
    unobservable: list[str] = field(default_factory=list)
    #: Findings on neutral constructs or on an unknown subject.
    noise: list[str] = field(default_factory=list)
    #: Findings between the reference encoding and this one of the same source.
    drift: list[str] = field(default_factory=list)
    #: A reduced cell that read as clean with nothing disclosed.
    undisclosed: list[str] = field(default_factory=list)
    disclosures: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.status == "ok" and not (
            self.missing or self.noise or self.drift or self.undisclosed
        )

    def as_dict(self) -> dict[str, Any]:
        return {**self.__dict__, "passed": self.passed}


def _run(cmd: Sequence[object], cwd: Path) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            [str(c) for c in cmd], cwd=cwd, capture_output=True, text=True, timeout=120
        )
    except subprocess.TimeoutExpired as exc:
        raise Unavailable(f"{Path(str(cmd[0])).name} did not finish") from exc
    except OSError as exc:
        raise Unavailable(f"{Path(str(cmd[0])).name} did not start: {exc}") from exc


def _says(pattern: re.Pattern[str], cmd: Sequence[object]) -> bool:
    """Whether *cmd* explains its failure so; not when it does not finish."""
    try:
        return pattern.search(_run(cmd, Path.cwd()).stderr) is not None
    except Unavailable:
        return False


def _checked(cmd: Sequence[object], cwd: Path) -> None:
    _raise_failure(cmd, _run(cmd, cwd))


def _raise_failure(
    cmd: Sequence[object], proc: subprocess.CompletedProcess[str]
) -> None:
    if proc.returncode:
        why = f"{Path(str(cmd[0])).name}: {proc.stderr.strip()[-600:]}"
        raise (Impossible if _NO_DWZ in proc.stderr else Unavailable)(why)


def _suffix(construct: Construct) -> str:
    return ".cpp" if construct.lang == "c++" else ".c"


def _compile(tc: Toolchain, construct: Construct, flags: Iterable[str]) -> list[str]:
    flags = tuple(flags)
    # Code for Windows has no -fPIC, and Clang before 14 refuses it there.
    windows = tc.arch in _MINGW or any("mingw" in flag for flag in flags)
    return [
        tc.driver(construct.lang),
        f"-std={construct.standard()}",
        "-O0",
        *(() if windows else ("-fPIC",)),
        # Its 32-bit helper lives in a libc archive a -nostdlib link leaves out.
        "-fno-stack-protector",
        *flags,
        "-c",
        f"{construct.name}{_suffix(construct)}",
        "-o",
        f"{construct.name}.o",
    ]


@cache
def supported(
    tc: Toolchain, construct: Construct, target: tuple[str, ...] = ()
) -> bool:
    """Whether *tc* compiles both sides of *construct* (asked, never assumed).

    An attribute or a switch the target ignores leaves an edit that changes
    nothing.
    """
    clang = tc.family in ("clang", "apple-clang")
    ignored = "ignored-attributes" if clang else "attributes"
    unused = ("-Werror=unused-command-line-argument",) if clang else ()
    with TemporaryDirectory(prefix="dwarf-catalog-probe-") as tmp:
        work = Path(tmp)
        for side in ("old", "new"):
            (work / f"{construct.name}{_suffix(construct)}").write_text(
                construct.source(side), encoding="utf-8"
            )
            asked = (f"-Werror={ignored}", *target, *construct.flags(side))
            asked += unused if any(construct.switches) else ()
            if _run(_compile(tc, construct, asked), work).returncode:
                return False
    return True


def build(
    tc: Toolchain,
    encoding: Encoding,
    side: str,
    constructs: Sequence[Construct],
    work: Path,
) -> Path:
    """One side of a cell: every construct's unit, linked and post-processed."""
    work.mkdir(parents=True)
    for construct in constructs:
        (work / f"{construct.name}{_suffix(construct)}").write_text(
            construct.source(side), encoding="utf-8"
        )
        flags = ("-w", *encoding.flags, *construct.flags(side))
        command = _compile(tc, construct, flags)
        proc = _run(command, work)
        if toolchains.compiler_crashed(proc):
            raise Crashed(construct)
        _raise_failure(command, proc)
    if encoding.image != "elf":
        _link_image(tc, encoding, [f"{c.name}.o" for c in constructs], work)
        return work / LIBRARY
    _checked(
        [
            tc.driver("c++"),
            "-shared",
            "-nostdlib",
            f"-Wl,-soname,{LIBRARY}",
            *encoding.link,
            *(f"{c.name}.o" for c in constructs),
            "-o",
            LIBRARY,
        ],
        work,
    )
    _post(tc, encoding, work)
    for obj in work.glob("*.o"):
        obj.unlink()
    return work / LIBRARY


def _tool(*names: str) -> str:
    found = next((name for name in names if shutil.which(name)), None)
    if found is None:
        raise Unavailable(f"{names[0]} is not installed")
    return found


def _link_image(
    tc: Toolchain, encoding: Encoding, objects: list[str], work: Path
) -> None:
    """A DLL with its DWARF inside, or a dylib with its dSYM beside it."""
    if encoding.image == "pe":
        driver = (
            tc.cxx
            if tc.arch in _MINGW
            else _tool("x86_64-w64-mingw32-g++-posix", "x86_64-w64-mingw32-g++")
        )
        # Without a dllexport every external symbol is exported, as on ELF.
        command = [driver, "-shared", *objects, "-o", LIBRARY]
        if tc.arch not in _MINGW:
            # GNU ld bases a DLL above 4 GiB, past clang's 32-bit DWARF offsets.
            command.append("-Wl,--image-base=0x10000000")
        _checked(command, work)
        return
    if tc.family == "apple-clang":
        # The system's own linker and dsymutil, the ones a macOS build uses.
        lookup = ("-undefined", "dynamic_lookup")
        command = [tc.cxx, *encoding.target, "-dynamiclib", *lookup, *objects]
        _checked([*command, "-o", LIBRARY], work)
        _checked(["xcrun", "dsymutil", LIBRARY, "-o", f"{LIBRARY}.dSYM"], work)
        return
    linker = _tool(f"ld64.lld-{tc.version}", "ld64.lld-18", "ld64.lld")
    # Before LLVM 15 dsymutil drops the variables of DWARF 5 units.
    dsymutil = _tool("dsymutil-20", "dsymutil-19", "dsymutil-18", "dsymutil")
    arch = encoding.target[0].removeprefix("--target=").split("-")[0]
    platform = ("-platform_version", "macos", "13.0", "13.0")
    _checked(
        [linker, "-arch", arch, *platform, "-dylib"]
        + ["-undefined", "dynamic_lookup", *objects, "-o", LIBRARY],
        work,
    )
    _checked([dsymutil, LIBRARY, "-o", f"{LIBRARY}.dSYM"], work)


def _beside(tc: Toolchain, tool: str) -> str:
    """*tool* of the binutils that come with a cross compiler."""
    prefix, cross, _ = Path(tc.cc).name.partition("gcc")
    return f"{prefix}{tool}" if cross else tool


def _post(tc: Toolchain, encoding: Encoding, work: Path) -> None:
    step = encoding.post
    tool = _POST_TOOLS.get(step)
    if tool in ("objcopy", "dwp"):
        # The host's objcopy reads its own architecture only; GNU dwp reads any
        # but MIPS, and a RISC-V binutils ships none.
        own = _beside(tc, tool)
        tool = _tool(own, "dwp") if tool == "dwp" else _tool(own)
    elif tool:
        tool = _tool(tool)
    if step in ("dwp", "llvm-dwp"):
        _pack(tc, step, tool, work)
        _drop_dwo(work)
    elif step == "drop-dwo":
        _drop_dwo(work)
    elif step == "dwz":
        _checked([tool, LIBRARY], work)
    elif step in ("dwz-multifile", "dwz-sup", "dwz-lost"):
        # A supplementary file needs a second object sharing the same facts.
        shutil.copyfile(work / LIBRARY, work / "peer.so")
        standard = ["-5"] if step == "dwz-sup" else []
        _checked([tool, *standard, "-m", "common.debug", LIBRARY, "peer.so"], work)
        if not (work / "common.debug").exists():
            raise Unavailable("dwz wrote no supplementary file")
        if step == "dwz-lost":
            (work / "common.debug").unlink()
    elif step == "zstd":
        _checked([tool, "--compress-debug-sections=zstd", LIBRARY], work)
    elif step == "debuglink":
        _checked([tool, "--only-keep-debug", LIBRARY, f"{LIBRARY}.debug"], work)
        _checked([tool, "--strip-debug", LIBRARY], work)
        _checked([tool, f"--add-gnu-debuglink={LIBRARY}.debug", LIBRARY], work)


def _pack(tc: Toolchain, step: str, tool: str, work: Path) -> None:
    # Named inputs: GNU dwp -e crashes on some skeletons.
    units = sorted(p.name for p in work.glob("*.dwo"))
    never = _NEVER_PACKED.get((tc.id, step))
    command = [tool, *units, "-o", f"{LIBRARY}.dwp"]
    proc = _run(command, work)
    _raise_unpacked(command, proc, never)
    if not _packed(work) and step == "dwp":
        # GNU dwp skips the sections of a MIPS object and still succeeds.
        tool = command[0] = _tool("llvm-dwp")
        _raise_unpacked(command, _run(command, work), never)
    if not _packed(work):
        if never:
            raise Impossible(never)
        raise Unavailable(f"{tool} packs no unit of {tc.arch}")


def _raise_unpacked(
    command: list[str], proc: subprocess.CompletedProcess[str], never: str | None
) -> None:
    """Only a failure seen before is the limit *never* names: not a tool that is
    missing or did not finish, nor a full disk."""
    seen = toolchains.compiler_crashed(proc) or _CANNOT_PACK.search(proc.stderr)
    if never and proc.returncode and seen:
        raise Impossible(never)
    _raise_failure(command, proc)


def _packed(work: Path) -> bool:
    package = work / f"{LIBRARY}.dwp"
    return package.exists() and b".debug_info.dwo" in package.read_bytes()


def _drop_dwo(work: Path) -> None:
    for dwo in work.glob("*.dwo"):
        dwo.unlink()


def _owner(finding: Finding, constructs: Sequence[Construct]) -> str | None:
    """The construct a finding is about: the longest prefix its subject spells."""
    text = " ".join(
        (
            finding.symbol,
            finding.qualified_name or "",
            *finding.affected_symbols,
            finding.old_value or "",
            finding.new_value or "",
        )
    )
    hits = [c for c in constructs if c.prefix in text]
    return max(hits, key=lambda c: len(c.name)).name if hits else None


def _states(finding: Finding, construct: Construct, entity: str) -> bool:
    if not entity:
        return True
    return any(
        construct.prefix + one in name
        for one in entity.split("|")
        for name in finding.names()
    )


def _judge(old: Any, new: Any) -> tuple[Finding, ...]:
    judgement = CHECKER.judge(old, new)
    if judgement.verdict == "REFUSED":
        raise ValueError(f"checker refused: {sorted(judgement.kinds)}")
    return judgement.findings


def on_target(tc: Toolchain, encoding: Encoding) -> Encoding | None:
    """*encoding* in the switches of *tc*'s architecture, ``None`` if it has no
    such data model."""
    (model,) = set(encoding.target) & _NARROWER.keys() or {None}
    if model is None or (tc.arch not in _LINUX and tc.arch not in _MINGW):
        return encoding
    switches = _NARROWER[model].get(tc.arch)
    if switches is None:
        return None

    def spelled(flags: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(s for f in flags for s in (switches if f == model else (f,)))

    return replace(
        encoding,
        flags=spelled(encoding.flags),
        link=spelled(encoding.link),
        target=spelled(encoding.target),
    )


def _as_written_by(producer: str, encoding: Encoding) -> Encoding:
    """*encoding* with what is known of *producer*, built now or recorded."""
    if producer in encoding.reduced_by:
        return replace(encoding, reduced=True, writes_unused=True)
    return encoding


def run_cell(
    tc: Toolchain, encoding: Encoding, constructs: Sequence[Construct], work: Path
) -> CellResult:
    result = CellResult(tc.id, encoding.name)
    if tc.family not in encoding.families:
        result.status, result.reason = "not-applicable", f"no {tc.family} spelling"
        return result
    if (tc.arch in _MINGW) != (encoding.image == "pe" and tc.family == "gcc"):
        result.status = "not-applicable"
        result.reason = f"{tc.id} builds no {encoding.image} library"
        return result
    reference = on_target(tc, ENCODING_BY_NAME[encoding.reference])
    spelled = on_target(tc, encoding)
    if spelled is None or reference is None:
        result.status = "not-applicable"
        result.reason = f"{tc.arch} has no data model like {encoding.target}"
        return result
    spelled = _as_written_by(tc.id, spelled)
    encoding, flags = spelled, spelled.flags
    # Like the cells, the probe links no libc: a cross compiler has none for a
    # second data model.
    if encoding.image == "elf" and toolchains.rejects_flags(tc, (*flags, "-nostdlib")):
        absent = _says(_NO_SWITCH, [tc.cc, *flags, "-fsyntax-only", "-xc", os.devnull])
        result.status = "not-applicable" if absent else "unavailable"
        result.reason = f"{tc.id} rejects {flags}"
        return result
    usable = [c for c in constructs if supported(tc, c, encoding.target)]
    for attempt in count():
        result.unsupported = [c.name for c in constructs if c not in usable]
        if not usable:
            command = [tc.cc, *encoding.target, "-fsyntax-only", "-xc", os.devnull]
            absent = _says(_NO_BACKEND, command)
            result.status = "not-applicable" if absent else "unavailable"
            result.reason = f"{tc.id} compiles no construct for {encoding.name}"
            return result
        built = work / str(attempt)
        try:
            build(tc, encoding, "old", usable, built / "old")
            build(tc, encoding, "new", usable, built / "new")
            build(tc, reference, "old", usable, built / "ref")
            break
        except Crashed as exc:
            usable.remove(exc.construct)
        except Unavailable as exc:
            impossible = isinstance(exc, Impossible)
            result.status = "not-applicable" if impossible else "unavailable"
            result.reason = str(exc)
            return result
    return judge_cell(result, encoding, usable, built)


def judge_cell(
    result: CellResult, encoding: Encoding, usable: Sequence[Construct], work: Path
) -> CellResult:
    """Judge the libraries built in *work*'s ``old``, ``new`` and ``ref``."""
    encoding = _as_written_by(result.producer, encoding)
    try:
        old, new, ref = (
            snapshot(
                so,
                [],
                version=label,
                is_cxx=True,
                backend="castxml",
                gcc_options=None,
                public_dump=True,
            )
            for label in ("old", "new", "ref")
            for so in (work / label / LIBRARY,)
        )
        findings = _judge(old, new)
        drift = _judge(ref, old)
        with TemporaryDirectory(prefix="dwarf-saved-") as kept:
            saved = [
                round_trip_snapshot(snap, Path(kept) / f"{at}.abi.json")
                for at, snap in enumerate((old, new))
            ]
        if set(_judge(*saved)) != set(findings):
            raise ValueError("saved snapshots compare differently from fresh ones")
    except Exception as exc:  # noqa: BLE001 - any checker failure is the cell's answer
        result.status, result.reason = "error", f"{type(exc).__name__}: {exc}"[:600]
        return result
    result.disclosures = sorted(
        {*extraction_disclosures(old), *extraction_disclosures(new)}
    )[:20]
    _score(result, encoding, usable, findings, drift)
    return result


def _score(
    result: CellResult,
    encoding: Encoding,
    usable: Sequence[Construct],
    findings: tuple[Finding, ...],
    drift: tuple[Finding, ...],
) -> None:
    by_owner: dict[str | None, list[Finding]] = {}
    for finding in findings:
        by_owner.setdefault(_owner(finding, usable), []).append(finding)
    for construct in usable:
        own = by_owner.get(construct.name, [])
        if not construct.claims:
            result.checked += 1
            result.noise += [f"{construct.name}: {f.describe()}" for f in own]
            continue
        for claim in construct.claims:
            result.checked += 1
            if any(
                f.kind in claim.kinds and _states(f, construct, claim.entity)
                for f in own
            ):
                continue
            if any(f.kind in construct.at_type for f in own):
                continue
            if encoding.reduced:
                continue
            if reason := construct.silence(result.producer, encoding):
                result.unobservable.append(f"{construct.name}: {reason}")
                continue
            got = sorted({f.kind for f in own})
            result.missing.append(
                f"{construct.name}: {claim.entity or '*'} "
                f"{'|'.join(sorted(claim.kinds))}, got {got}"
            )
    # Facts about the whole library (a recommended SONAME bump, a changed
    # producer flag) name no construct and are not surface noise.
    result.noise += [
        f.describe() for f in by_owner.get(None, []) if PREFIX in f.describe()
    ]
    result.drift = [
        f.describe()
        for f in drift
        if PREFIX in f.describe()
        and not (encoding.codegen and f.kind in _CODEGEN_KINDS)
        and not (encoding.writes_unused and f.kind == "TYPE_ADDED")
    ]
    if encoding.reduced:
        # Losing facts is expected; stating them as removed or as clean is not.
        if not result.disclosures:
            result.undisclosed.append("no limitation recorded")
    else:
        result.undisclosed = []


def _worker(args: tuple[Toolchain, str, tuple[Construct, ...]]) -> CellResult:
    tc, encoding, constructs = args
    with TemporaryDirectory(prefix="dwarf-catalog-") as tmp:
        return run_cell(tc, ENCODING_BY_NAME[encoding], constructs, Path(tmp))


def run_catalog(
    producers: Sequence[Toolchain],
    encodings: Sequence[Encoding] = ENCODINGS,
    constructs: Sequence[Construct] = CONSTRUCTS,
    *,
    jobs: int = 1,
) -> list[CellResult]:
    cells = [(tc, e.name, tuple(constructs)) for tc in producers for e in encodings]
    if jobs == 1:
        return [_progress(_worker(c)) for c in cells]
    with ProcessPoolExecutor(jobs) as pool:
        return [_progress(result) for result in pool.map(_worker, cells)]


def _progress(result: CellResult) -> CellResult:
    """A whole matrix takes hours: say each cell's state as it is known."""
    state = result.status if result.status != "ok" or result.passed else "failed"
    print(result.producer, result.encoding, state, file=sys.stderr, flush=True)
    return result


def summarize(results: Sequence[CellResult]) -> dict[str, Any]:
    states: dict[str, int] = {}
    for r in results:
        key = ("passed" if r.passed else "failed") if r.status == "ok" else r.status
        states[key] = states.get(key, 0) + 1
    built = [r for r in results if r.status == "ok"]
    never = set.intersection(*(set(r.unsupported) for r in built)) if built else set()
    return {
        "cells": states,
        "claims_checked": sum(r.checked for r in results),
        "constructs": len(CONSTRUCTS),
        "encodings": len(ENCODINGS),
        # A construct no producer compiled was never exercised: a gap, not a pass.
        "never_built": sorted(never),
    }


_LINUX = {
    **{
        arch: "linux-gnu"
        for arch in (
            "aarch64 riscv64 powerpc64le powerpc64 s390x sparc64 loongarch64 "
            "alpha arc hppa m68k mips sh4"
        ).split()
    },
    "arm": "linux-gnueabihf",
    "armel": "linux-gnueabi",
    "mips64el": "linux-gnuabi64",
}


def cross_toolchains() -> list[Toolchain]:
    """Installed GCC cross compilers: DWARF is judged without running code."""
    found = []
    for arch in (*_LINUX, *_MINGW):
        for cc in _which_prefix(arch):
            text = _run([cc, "-dumpversion"], Path.cwd()).stdout
            version = text.replace("-", ".").split(".")[0]
            cxx = "g++".join(cc.rsplit("gcc", 1))
            if version.strip().isdigit() and shutil.which(cxx):
                found.append(Toolchain("gcc", int(version), cc, cxx, arch))
    return found


class IntelToolchain(Toolchain):
    """``icx``: Clang with Intel's own back end, versioned by the oneAPI year."""

    @property
    def id(self) -> str:
        return f"icx{self.version}"


def intel_toolchains() -> list[Toolchain]:
    cc, cxx = shutil.which("icx"), shutil.which("icpx")
    if cc is None or cxx is None:
        return []
    said = _run([cc, "--version"], Path.cwd()).stdout
    found = re.search(r"oneAPI DPC\+\+/C\+\+ Compiler (\d+)\.", said)
    return [IntelToolchain("clang", int(found[1]), cc, cxx)] if found else []


def _which_prefix(arch: str) -> list[str]:
    if arch in _MINGW:
        names = (f"{_MINGW[arch]}-gcc-posix", f"{_MINGW[arch]}-gcc")
        return (
            [next(filter(shutil.which, names))] if any(map(shutil.which, names)) else []
        )
    cpu = arch.removesuffix("el") if arch == "armel" else arch
    return [cc for cc in (f"{cpu}-{_LINUX[arch]}-gcc",) if shutil.which(cc)]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--producer", action="append", default=[])
    parser.add_argument("--encoding", action="append", default=[])
    parser.add_argument("--construct", action="append", default=[])
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args(argv)
    every = [t for t in toolchains.build_toolchains() if t.gnu_like]
    every += [*cross_toolchains(), *intel_toolchains()]
    producers = [t for t in every if not args.producer or t.id in args.producer]
    missing = set(args.producer) - {t.id for t in producers}
    if missing or not producers:
        parser.error(f"producers not installed: {sorted(missing) or 'any'}")
    for option, asked, known in (
        ("encodings", args.encoding, {e.name for e in ENCODINGS}),
        ("constructs", args.construct, {c.name for c in CONSTRUCTS}),
    ):
        if unknown := set(asked) - known:
            parser.error(f"unknown {option}: {sorted(unknown)}")
    encodings = [e for e in ENCODINGS if not args.encoding or e.name in args.encoding]
    constructs = [
        c for c in CONSTRUCTS if not args.construct or c.name in args.construct
    ]
    results = run_catalog(producers, encodings, constructs, jobs=args.jobs)
    report = {
        "summary": summarize(results),
        "cells": [r.as_dict() for r in results],
    }
    args.output.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], indent=1))
    bad = [
        r for r in results if r.status == "error" or not r.passed and r.status == "ok"
    ]
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
