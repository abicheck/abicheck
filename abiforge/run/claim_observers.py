# SPDX-License-Identifier: Apache-2.0
"""Independent measurements of a built library and its public header.

Four sources, none of which is abicheck's own reader:

``elf``      GNU readelf's dynamic symbol table and version definitions.
``dwarf``    GNU readelf's DWARF dump (:mod:`abiforge.run.claim_dwarf`).
``classes``  G++'s ``-fdump-lang-class``: size, alignment, bases and vtables
             the compiler itself lays out for the public header.
``probe``    ``sizeof``, ``_Alignof`` and ``offsetof`` compiled into symbol
             sizes. The object file is read back, never executed.
"""

from __future__ import annotations

import re
import subprocess
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from abiforge.model.claims import Evidence, Key, Profile, Side, Value
from abiforge.run.claim_dwarf import dwarf_evidence


@dataclass(frozen=True)
class Built:
    """One side of a comparison, as the observers need it."""

    library: Path
    header: Path
    lang: str = "c"
    flags: tuple[str, ...] = ()
    driver: str = ""

    @property
    def compiler(self) -> str:
        return self.driver or ("g++" if self.lang == "c++" else "gcc")


def _run(*args: str | Path, cwd: Path | None = None, text: str | None = None) -> str:
    return subprocess.run(
        [str(a) for a in args],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
        cwd=cwd,
        input=text,
        env=None,
    ).stdout


def profile_of(library: Path) -> Profile:
    fields = dict(
        (left.strip(), right.strip())
        for left, sep, right in (
            line.partition(":") for line in _run("readelf", "-hW", library).splitlines()
        )
        if sep
    )
    return Profile(fields["Machine"], 64 if fields["Class"] == "ELF64" else 32)


_VERSION = re.compile(r"Rev: \d+\s+Flags: (.*?)\s+Index: \d+\s+Cnt: \d+\s+Name: (\S+)")


def elf_evidence(library: Path, side: Side) -> Evidence:
    """What the loader can bind to: defined, visible, global dynamic symbols."""
    symbols: dict[str, dict[str, Value]] = {}
    versions: dict[str, list[Value]] = defaultdict(list)
    for line in _run("readelf", "-W", "--dyn-syms", library).splitlines():
        parts = line.split()
        if len(parts) < 8 or not parts[0].rstrip(":").isdigit():
            continue
        _, _, size, kind, binding, visibility, index, name = parts[:8]
        if index in ("UND", "ABS") or binding == "LOCAL":
            continue
        base, at, version = name.partition("@")
        row: dict[str, Value] = {
            "binding": binding.lower(),
            "visibility": visibility.lower(),
            "type": kind,
        }
        if kind in ("OBJECT", "TLS"):
            row["size"] = int(size, 0) * 8
        default = version.startswith("@") or not at
        versions[base].append((version.lstrip("@"), default))
        # One address per version may differ. The default version describes
        # what new links get, so it states the symbol's attributes.
        if default or base not in symbols:
            symbols[base] = row
    rows: list[tuple[Key, Value]] = [
        (Key(name, f"symbol.{aspect}"), value)
        for name, row in symbols.items()
        for aspect, value in row.items()
    ]
    rows += [
        (Key(name, "symbol.versions"), tuple(sorted(items, key=str)))
        for name, items in versions.items()
    ]
    dump = _run("readelf", "-VW", library)
    defined = dump.partition("Version definition section")[2].partition(
        "Version needs section"
    )[0]
    rows += [
        (Key(name, "version.node"), True)
        for flags, name in _VERSION.findall(defined)
        if "BASE" not in flags
    ]
    return Evidence(
        side,
        "elf",
        profile_of(library),
        Evidence.collect(rows),
        frozenset({"*symbol.binding", "*symbol.versions", "*version.node"}),
    )


_SIZE = re.compile(r"size=(\d+) align=(\d+)")
_ENTRY = re.compile(r"^\d+\s+(?:\(int \(\*\)\(\.\.\.\)\))?(.*)$", re.M)


def class_evidence(built: Built, side: Side, profile: Profile, work: Path) -> Evidence:
    """The record layouts and vtables G++ computes for the public header."""
    work.mkdir(parents=True)
    source = work / "classes.cpp"
    source.write_text(f'#include "{built.header.resolve()}"\n', encoding="utf-8")
    _run(
        "g++",
        "-w",
        *built.flags,
        "-fdump-lang-class",
        "-fsyntax-only",
        source.name,
        cwd=work,
    )
    # G++ writes no dump for a header that completes no class.
    text = "".join(p.read_text(encoding="utf-8") for p in work.glob("*.class"))
    rows: list[tuple[Key, Value]] = []
    for block in text.split("\n\n"):
        title, _, body = block.strip("\n").partition("\n")
        what, _, name = title.partition(" ")
        if what == "Vtable":
            name = name.removeprefix("for ")
        # A template argument or lambda spelling is not a stable name here.
        if what not in ("Class", "Vtable") or re.search(r"[<(]|^__", name):
            continue
        if what == "Class":
            size, align = _SIZE.search(body).groups()  # type: ignore[union-attr]
            rows += [
                (Key(name, "record.size"), int(size) * 8),
                (Key(name, "record.align"), int(align) * 8),
            ]
        else:
            entries = (e.strip() for e in _ENTRY.findall(body))
            slots = tuple(e for e in entries if "::" in e or e == "__cxa_pure_virtual")
            rows.append((Key(name, "record.vtable"), slots))
    return Evidence(side, "classes", profile, Evidence.collect(rows))


def probe_evidence(
    built: Built, side: Side, profile: Profile, layout: Evidence, work: Path
) -> Evidence:
    """Re-measure the records *layout* names, from the header alone.

    *layout* only supplies names. Each value is a constant expression of the
    compiler, stored as the size of a uniquely named array. Bit-fields have no
    ``offsetof`` and are left to the other sources.
    """
    work.mkdir(parents=True)
    records = sorted({k.entity for k in layout.facts if k.aspect == "record.size"})
    lines = ["#include <stddef.h>", f'#include "{built.header.resolve()}"']
    wanted: dict[str, Key] = {}
    cxx = built.lang == "c++"

    def emit(key: Key, expression: str) -> None:
        symbol = f"abiforge_probe_{len(wanted)}"
        wanted[symbol] = key
        lines.append(f"char {symbol}[({expression}) + 1] = {{1}};")

    members: dict[str, list[Key]] = defaultdict(list)
    for key in sorted(layout.facts):
        if (
            key.aspect == "field.offset"
            and Key(key.entity, "field.width", key.slot) not in layout.facts
        ):
            members[key.entity].append(key)
    declared = _declared(built, records, work)
    for name in declared:
        tag = declared[name]
        emit(Key(name, "record.size"), f"sizeof({tag})")
        emit(Key(name, "record.align"), f"{'alignof' if cxx else '_Alignof'}({tag})")
        for key in members[name]:
            emit(key, f"offsetof({tag}, {key.slot})")
        if members[name] and not cxx:
            # A reference member has no address type here, so C only.
            # Packed: a member needs more alignment than the record has, or
            # sits off its own. ``aligned(N)`` may hide the first sign.
            types = [
                (key.slot, f"_Alignof(__typeof__((({tag} *)0)->{key.slot}))")
                for key in members[name]
            ]
            own = " || ".join(
                f"{align} > _Alignof({tag}) || offsetof({tag}, {slot}) % {align} != 0"
                for slot, align in types
            )
            emit(Key(name, "record.packed"), own)
    source = work / ("probe.cpp" if cxx else "probe.c")
    source.write_text("\n".join(lines) + "\n", encoding="utf-8")
    obj = work / "probe.o"
    _run(
        built.compiler,
        "-w",
        *built.flags,
        *_access(built),
        "-c",
        source,
        "-o",
        obj,
    )
    rows: list[tuple[Key, Value]] = []
    with_bit_fields = {k.entity for k in layout.facts if k.aspect == "field.width"}
    found = 0
    for line in _run("nm", "-S", "-td", obj).splitlines():
        parts = line.split()
        if len(parts) == 4 and parts[3] in wanted:
            key, count = wanted[parts[3]], int(parts[1]) - 1
            found += 1
            if key.aspect != "record.packed":
                rows.append((key, count * 8))
            elif count or key.entity not in with_bit_fields:
                # A bit-field has no ``offsetof``, so it may hide the packing.
                rows.append((key, bool(count)))
    if found != len(wanted):
        raise ValueError("probe lost a measurement")
    return Evidence(side, "probe", profile, Evidence.collect(rows))


def _access(built: Built) -> list[str]:
    if built.lang != "c++":
        return []
    return ["-fno-access-control", "-Wno-invalid-offsetof"]


def _declared(built: Built, records: list[str], work: Path) -> dict[str, str]:
    """The records the header itself completes, with a usable spelling.

    A group compiles only when every name in it is complete. A failing group
    is split, so one refused name costs a few compiles, not one per record.
    """
    test = work / f"declared.{'cpp' if built.lang == 'c++' else 'c'}"

    def complete(spellings: list[str]) -> bool:
        lines = [f'#include "{built.header.resolve()}"']
        lines += [
            f"char present{i}[sizeof({name})];" for i, name in enumerate(spellings)
        ]
        test.write_text("\n".join(lines) + "\n", encoding="utf-8")
        answer = subprocess.run(
            [
                built.compiler,
                "-w",
                *built.flags,
                *_access(built),
                "-fsyntax-only",
                str(test),
            ],
            capture_output=True,
            timeout=120,
            check=False,
        )
        return answer.returncode == 0

    def accepted(names: list[str], tag: str) -> list[str]:
        if not names or complete([tag + name for name in names]):
            return names
        if len(names) == 1:
            return []
        half = len(names) // 2
        return accepted(names[:half], tag) + accepted(names[half:], tag)

    out: dict[str, str] = {}
    for tag in ("",) if built.lang == "c++" else ("struct ", "union "):
        rest = [name for name in records if name not in out]
        out |= {name: tag + name for name in accepted(rest, tag)}
    return {name: out[name] for name in records if name in out}


@dataclass(frozen=True)
class Observed:
    evidence: tuple[Evidence, ...]
    public: frozenset[str]
    #: Exported functions whose name the header text calls or declares.
    declared: frozenset[str]
    gaps: tuple[str, ...]


def _leaf(symbol: str) -> str:
    """The source name of an object: itself in C, the last name in ``_ZN1n1vE``."""
    leaf, rest = symbol, symbol[2:].lstrip("NKL") if symbol[:2] == "_Z" else ""
    while size := re.match(r"\d+", rest):
        end = size.end() + int(size[0])
        leaf, rest = rest[size.end() : end], rest[end:]
    return leaf


def observe(built: Built, side: Side, work: Path) -> Observed:
    """All four sources for one side, plus the names its header publishes."""
    elf = elf_evidence(built.library, side)
    debug, gaps = dwarf_evidence(built.library, side, elf.profile)
    classes = (
        class_evidence(built, side, elf.profile, work / "classes")
        if built.lang == "c++"
        else Evidence(side, "classes", elf.profile, {})
    )
    probe = probe_evidence(built, side, elf.profile, debug, work / "probe")
    exported = {k.entity for k in elf.facts if k.aspect == "symbol.binding"}
    text = built.header.read_text(encoding="utf-8")
    words = set(re.findall(r"[A-Za-z_]\w*", text))
    hidden = {
        k.entity
        for k in debug.facts
        if k.aspect == "object.type" and _leaf(k.entity) not in words
    }
    public = (
        {k.entity for k in classes.facts}
        | {k.entity for k in probe.facts}
        | {k.entity for k in debug.facts if k.entity in exported - hidden}
        | {k.entity for k in debug.facts if k.aspect.startswith("enum.")}
    )
    spelled = set(re.findall(r"\b(~?\w+)\s*\(", text))
    declared = {
        key.entity
        for key, name in debug.facts.items()
        if key.aspect == "function.name"
        and key.entity in exported
        and str(name).rpartition("::")[2] in spelled
    }
    return Observed(
        (elf, debug, classes, probe),
        frozenset(public),
        frozenset(declared),
        tuple(gaps),
    )
