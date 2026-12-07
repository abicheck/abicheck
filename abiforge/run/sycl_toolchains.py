"""The SYCL toolchain axis of the real-compiler runners, and their ledger cells.

A SYCL edit is built by one *toolchain*: a compiler driver of one SYCL
implementation (``family``). The DPC++ edits (``run/sycl_dpcpp.py``) use the
DPC++ runtime's library and its forward declaration of ``sycl::_V1::queue``;
the AdaptiveCpp edits (``run/sycl_acpp.py``) its HCF device container. So an
edit names its family and runs once per selected toolchain of that family.

``ABICHECK_SYCL_TOOLCHAIN=icpx,acpp`` restricts the run; an unknown name is a
usage error, never an empty run.

Each judged edit is a coverage cell of tier ``sycl``
(``abiforge.coverage.CellRecord``), written when
``$ABICHECK_EDIT_CORPUS_COVERAGE_DIR`` is set, so the kinds a real compiler
build verified reach the ledger's ``verified_floor["sycl"]``.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

TOOLCHAIN_ENV = "ABICHECK_SYCL_TOOLCHAIN"
TIER = "sycl"


@dataclass(frozen=True)
class SyclToolchain:
    """One SYCL compiler driver and the flags that make it build SYCL."""

    name: str
    family: str  # "dpcpp" | "acpp"
    cxx: str
    flags: tuple[str, ...]

    def available(self) -> str | None:
        """Why this toolchain cannot build here, or None."""
        return None if shutil.which(self.cxx) else f"{self.cxx} is not on PATH"

    def runtime_libdir(self) -> Path:
        """The SYCL runtime's library directory, beside the driver's ``bin``."""
        return Path(shutil.which(self.cxx) or self.cxx).resolve().parent.parent / "lib"

    def command(self, *args: str) -> list[str]:
        return [self.cxx, *self.flags, *args]


ICPX = SyclToolchain("icpx", "dpcpp", "icpx", ("-fsycl",))
ACPP = SyclToolchain("acpp", "acpp", "acpp", ("--acpp-targets=generic", "-O1"))
TOOLCHAINS: tuple[SyclToolchain, ...] = (ICPX, ACPP)
TOOLCHAIN_BY_NAME = {t.name: t for t in TOOLCHAINS}


def selected(family: str | None = None) -> tuple[SyclToolchain, ...]:
    """The toolchains ``$ABICHECK_SYCL_TOOLCHAIN`` selects (all by default)."""
    names = [n for n in os.environ.get(TOOLCHAIN_ENV, "").split(",") if n]
    if unknown := sorted(set(names) - set(TOOLCHAIN_BY_NAME)):
        raise ValueError(
            f"{TOOLCHAIN_ENV}: unknown toolchain(s) {unknown}; "
            f"known: {sorted(TOOLCHAIN_BY_NAME)}"
        )
    chosen = [TOOLCHAIN_BY_NAME[n] for n in names] if names else list(TOOLCHAINS)
    return tuple(t for t in chosen if family is None or t.family == family)


def record(
    toolchain: SyclToolchain,
    edit: str,
    *,
    expected: Iterable[str],
    kinds: Iterable[str] = (),
    verdict: str = "",
    passed: bool = False,
    unavailable: str = "",
) -> Path | None:
    """Write the ``sycl``-tier coverage cell of one judged (or skipped) edit."""
    from abiforge.coverage import CellRecord, write_record

    return write_record(
        CellRecord(
            tier=TIER,
            cell=f"{toolchain.name}/{edit}",
            op=edit,
            seed=f"sycl_{toolchain.family}",
            config=toolchain.name,
            status="unavailable" if unavailable else "ran",
            cls="" if unavailable else ("agree" if passed else "fail"),
            verdict=verdict,
            produced=tuple(sorted(k.upper() for k in kinds)),
            expected=tuple(sorted(k.upper() for k in expected)),
            reason=unavailable,
        )
    )
