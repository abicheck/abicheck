# SPDX-License-Identifier: Apache-2.0
"""The SYCL runtime's version and each backend plugin's driver interface.

*Runtime version*: a runtime library is installed as
``libsycl.so.<major>.<minor>.<patch>`` (DPC++; AdaptiveCpp as
``libacpp-rt.so.<…>``) with its SONAME link beside it, so the longest version
suffix in the runtime directory is the runtime's version. A tree with no
versioned file has no version fact (``""``), never a guessed one.

*Driver requirement*: a plugin does not link its backend's driver; it
``dlopen``\\ s it by SONAME, which therefore sits in the plugin's read-only
data (``libze_loader.so.1``, ``libOpenCL.so.1``, ``libcuda.so.1``,
``libamdhip64.so.6``, ``libhsa-runtime64.so.1``). That SONAME is the driver
interface the plugin needs: a new major is a driver the old systems lack. A
plugin naming none, or two different ones for the same driver, has no fact.
"""

from __future__ import annotations

import mmap
import os
import re
import stat
from pathlib import Path

from elftools.common.exceptions import ELFError
from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

__all__ = ["plugin_driver_requirement", "plugin_pi_version", "runtime_version"]

_RUNTIME_FILE = re.compile(r"^(libsycl|libacpp-rt|libhipsycl-rt)\.so\.(\d+(?:\.\d+)*)$")
#: The runtime library names of each implementation ``parse_sycl_metadata``
#: detects: another implementation's file beside it is not its version.
_RUNTIME_STEMS = {
    "dpcpp": frozenset({"libsycl"}),
    "adaptivecpp": frozenset({"libacpp-rt", "libhipsycl-rt"}),
}
# The NULs are matched, not consumed: two SONAMEs back to back share one.
_DRIVER = re.compile(
    rb"(?<=\x00)(lib(?:ze_loader|OpenCL|cuda|amdhip64|hsa-runtime64)\.so\.\d+)(?=\x00)"
)
_PI_VERSION = re.compile(rb"[0-9]+\.[0-9]+\.[0-9]+")


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(p) for p in version.split("."))


def runtime_version(lib_dir: Path, implementation: str = "") -> str:
    """The runtime's ``major.minor.patch`` from its versioned file name, read
    only from *implementation*'s runtime files when one is named."""
    try:
        names = [entry.name for entry in lib_dir.iterdir()]
    except OSError:
        return ""
    stems = _RUNTIME_STEMS.get(implementation)
    versions = [
        m.group(2)
        for n in names
        if (m := _RUNTIME_FILE.match(n)) and (stems is None or m.group(1) in stems)
    ]
    if not versions:
        return ""
    # libsycl.so.9 and libsycl.so.9.0.0 name one runtime: take the longest
    # spelling of the highest version.
    return max(versions, key=lambda v: (_key(v), len(v)))


def plugin_driver_requirement(so_path: Path) -> str | None:
    """The driver SONAME the plugin loads, or ``None`` when it names none or
    several for one driver."""
    try:
        with (
            open(so_path, "rb") as f,
            mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data,
        ):
            found = {m.group(1).decode() for m in _DRIVER.finditer(data)}
    except (OSError, ValueError):
        return None
    by_driver: dict[str, set[str]] = {}
    for soname in found:
        by_driver.setdefault(soname.split(".so.")[0], set()).add(soname)
    if len(by_driver) != 1:
        return None
    (sonames,) = by_driver.values()
    return next(iter(sonames)) if len(sonames) == 1 else None


def plugin_pi_version(so_path: Path) -> str:
    """Read the legacy DPC++ PI ``SupportedVersion`` object when it survives."""
    try:
        with open(so_path, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return ""
            elf = ELFFile(stream)
            symbols = elf.get_section_by_name(".symtab")
            if not isinstance(symbols, SymbolTableSection):
                return ""
            candidates = symbols.get_symbol_by_name("_ZL16SupportedVersion") or []
            if len(candidates) != 1:
                return ""
            entry = candidates[0].entry
            size = entry["st_size"]
            if entry["st_info"]["type"] != "STT_OBJECT" or not 1 <= size <= 32:
                return ""
            offsets = list(elf.address_offsets(entry["st_value"], size))
            if len(offsets) != 1:
                return ""
            stream.seek(offsets[0])
            value = stream.read(size)
    except (ELFError, OSError, ValueError):
        return ""
    if len(value) != size or not value.endswith(b"\0"):
        return ""
    version = value.rstrip(b"\0")
    return version.decode("ascii") if _PI_VERSION.fullmatch(version) else ""
