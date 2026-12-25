"""Binary facts an independent tool reads off two built libraries (not abicheck).

The rebuild operators' ground truth can depend on a fact of the built
artifact, which the expectation cannot know from the configuration alone: an
``-O2`` rebuild drops ``__stack_chk_fail`` only when no frame in the library
needs a canary. These facts are read with the platform's binutils (``nm``) and
are the execution-oracle counterpart of a ``BinaryLicence``
(``model/expect.py``): a finding the verdict is allowed to carry only when this
oracle confirms the fact behind it.

The oracle never fails a cell. When a fact cannot be read (an unsupported
format, a missing or failing ``nm``) :func:`binary_facts` returns no facts at
all, and every licence then keeps the strict ceiling. abiforge does not import
abicheck here: the checker under test cannot influence the oracle.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

#: The protector's runtime entry point: an ``-fstack-protector`` frame calls it.
STACK_CHK_FAIL = "__stack_chk_fail"

_ELF_MAGIC = b"\x7fELF"
_MACHO_MAGICS = (
    b"\xfe\xed\xfa\xce",  # 32-bit, big-endian
    b"\xce\xfa\xed\xfe",  # 32-bit, little-endian
    b"\xfe\xed\xfa\xcf",  # 64-bit, big-endian
    b"\xcf\xfa\xed\xfe",  # 64-bit, little-endian
    b"\xca\xfe\xba\xbe",  # fat (universal)
)
_PE_MAGIC = b"MZ"


def library_format(lib: Path) -> str:
    """``"elf"``, ``"macho"``, ``"pe"`` or ``"unknown"``, from the file's first bytes."""
    with lib.open("rb") as fh:
        head = fh.read(4)
    if head.startswith(_ELF_MAGIC):
        return "elf"
    if head in _MACHO_MAGICS:
        return "macho"
    if head.startswith(_PE_MAGIC):
        return "pe"
    return "unknown"


def _nm_argv(fmt: str, lib: Path) -> list[str] | None:
    if fmt == "elf":
        # The dynamic table: what the loader resolves at run time.
        return ["nm", "-D", "--undefined-only", "-P", str(lib)]
    if fmt == "macho":
        # Mach-O has no -D; nm -u lists the undefined symbols.
        return ["nm", "-u", str(lib)]
    return None  # PE: import names need a PE reader, not nm; not read here


def undefined_symbols(lib: Path) -> frozenset[str] | None:
    """The undefined (imported) symbol names of *lib*, or ``None`` when unavailable.

    Versions are stripped. Mach-O C symbols carry one extra leading ``_``,
    which is removed so the names match the ELF spelling. ``None`` covers an
    unsupported format, a missing ``nm``, and a non-zero exit: never an empty
    set, which would read as "nothing imported".
    """
    fmt = library_format(lib)
    argv = _nm_argv(fmt, lib)
    if argv is None:
        return None
    try:
        out = subprocess.run(argv, check=True, capture_output=True, text=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    names: set[str] = set()
    for line in out.splitlines():
        fields = line.split()
        if not fields:
            continue
        # ELF -P: "name U" (name first); Mach-O nm -u: "U name" (name last).
        name = (fields[-1] if fmt == "macho" else fields[0]).split("@", 1)[0]
        if fmt == "macho" and name.startswith("_"):
            name = name[1:]
        names.add(name)
    return frozenset(names)


def _runtime_floors(lib: Path) -> dict[tuple[str, str], tuple[int, ...]]:
    """Strong numeric runtime requirements in the ELF version-needs section."""
    try:
        out = subprocess.run(
            ["readelf", "--version-info", "--wide", str(lib)],
            check=True,
            capture_output=True,
            text=True,
            env={**os.environ, "LC_ALL": "C"},
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return {}
    floors: dict[tuple[str, str], tuple[int, ...]] = {}
    provider = ""
    for line in out.partition("Version needs section")[2].splitlines():
        if match := re.search(r"\bFile: (\S+)", line):
            provider = match[1]
        elif provider and (
            match := re.search(
                r"\bName: (GLIBC|GLIBCXX|CXXABI)_([0-9]+(?:\.[0-9]+)*)\s+Flags: none\b",
                line,
            )
        ):
            key = (provider, match[1])
            floors[key] = max(floors.get(key, ()), tuple(map(int, match[2].split("."))))
    return floors


def _exported_object_addresses(lib: Path) -> dict[str, int]:
    """Each exported ELF data object's address, by unversioned name; ``{}`` when
    ``nm`` cannot say."""
    try:
        out = subprocess.run(
            ["nm", "-D", "--defined-only", "-P", str(lib)],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return {}
    addresses: dict[str, int] = {}
    for line in out.splitlines():
        fields = line.split()
        if len(fields) >= 3 and fields[1] in "BDGRSVu":
            addresses[fields[0].split("@", 1)[0]] = int(fields[2], 16)
    return addresses


def _an_object_sits_less_aligned(old: Path, new: Path) -> bool:
    """Whether an object both libraries export moved to an address a smaller
    power of two divides."""
    before, after = _exported_object_addresses(old), _exported_object_addresses(new)
    return any(
        0 < (after[name] & -after[name]) < (before[name] & -before[name])
        for name in before.keys() & after.keys()
    )


def binary_facts(old: Path, new: Path) -> dict[str, bool]:
    """The named facts one rebuild pair shows; ``{}`` when they cannot be read.

    An empty result means "no fact", so every ``BinaryLicence`` keeps its strict
    ceiling. A fact is present only when both sides were read.
    """
    old_undef = undefined_symbols(old)
    new_undef = undefined_symbols(new)
    if old_undef is None or new_undef is None:
        return {}
    facts = {
        # The old build calls the canary check and the new one no longer does.
        "stack_chk_fail_dropped": STACK_CHK_FAIL in old_undef
        and STACK_CHK_FAIL not in new_undef,
    }
    if library_format(old) == library_format(new) == "elf":
        before, after = _runtime_floors(old), _runtime_floors(new)
        if any(after[key] > before[key] for key in before.keys() & after.keys()):
            facts["runtime_floor_raised"] = True
        if _an_object_sits_less_aligned(old, new):
            facts["exported_object_less_aligned"] = True
    return facts


def exported_functions(lib: Path) -> dict[str, str] | None:
    """*lib*'s defined exported functions as ``{symbol: demangled}``, or None.

    ELF reads the dynamic table (``nm -D --defined-only``), Mach-O the
    defined external symbols (``nm -g -U``, the leading ``_`` removed so the
    names match the ELF spelling); text symbols ``T``/``W`` and GNU indirect
    ``i``. Demangling is ``c++filt``'s, so a C symbol maps to itself. ``None``
    covers PE, a missing tool and a failure: never an empty mapping, which
    would read as "nothing exported".
    """
    fmt = library_format(lib)
    if fmt == "elf":
        argv = ["nm", "-D", "--defined-only", "-P", str(lib)]
    elif fmt == "macho":
        argv = ["nm", "-g", "-U", "-P", str(lib)]
    else:
        return None
    try:
        out = subprocess.run(
            argv,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    syms: list[str] = []
    for line in out.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[1] in ("T", "W", "i"):
            name = fields[0].split("@", 1)[0]
            if fmt == "macho" and name.startswith("_"):
                name = name[1:]
            syms.append(name)
    if not syms:
        return {}
    try:
        dem = subprocess.run(
            ["c++filt"],
            input="\n".join(syms) + "\n",
            check=True,
            capture_output=True,
            text=True,
        ).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        return None
    if len(dem) != len(syms):
        return None
    return dict(zip(syms, dem, strict=True))
