# SPDX-License-Identifier: Apache-2.0
"""Function ABI evidence in an LLVM bitcode module."""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple


class LlvmValueAbi(NamedTuple):
    spelling: str
    attributes: tuple[tuple[str, int | str], ...]


class LlvmFunctionAbi(NamedTuple):
    result: LlvmValueAbi
    parameters: tuple[LlvmValueAbi, ...]
    variadic: bool
    calling_convention: int
    linkage: int
    visibility: int

    @property
    def externally_linkable(self) -> bool:
        # Available-externally definitions are discarded and appending linkage
        # is for globals. Hidden visibility still permits module-level linkage.
        return self.linkage in {0, 2, 3, 4, 5, 6, 11, 12, 16}


@dataclass(frozen=True, slots=True)
class LlvmBitcodeModule:
    target: str
    data_layout: str
    definitions: dict[str, LlvmFunctionAbi]
    reader_version: tuple[int, int, int] | None = None
