# SPDX-License-Identifier: Apache-2.0
"""Function ABI evidence in an LLVM bitcode module."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import NamedTuple

_LINKABLE = frozenset({0, 2, 3, 4, 5, 6, 11, 12})


class LlvmObjectLayout(NamedTuple):
    size_bytes: int
    alignment_bytes: int
    members: str


class LlvmValueAbi(NamedTuple):
    spelling: str
    attributes: tuple[tuple[str, int | str], ...]
    layouts: tuple[tuple[str, LlvmObjectLayout], ...] = ()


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
        return self.linkage in _LINKABLE


class LlvmGlobalAbi(NamedTuple):
    spelling: str
    constant: bool
    alignment: int
    address_space: int
    thread_local_mode: int
    linkage: int
    visibility: int

    @property
    def externally_linkable(self) -> bool:
        return self.linkage == 14 or self.linkage in _LINKABLE  # CommonLinkage


class LlvmGlobalImports(NamedTuple):
    objects: dict[str, LlvmGlobalAbi]
    layouts: dict[str, LlvmObjectLayout] | None
    referenced: frozenset[str]


@dataclass(frozen=True, slots=True)
class LlvmBitcodeModule:
    target: str
    data_layout: str
    definitions: dict[str, LlvmFunctionAbi]
    reader_version: tuple[int, int, int] | None = None
    globals: dict[str, LlvmGlobalAbi] | None = None
    global_layouts: dict[str, LlvmObjectLayout] | None = None
    literal_initializers: dict[str, str] | None = None
    symbolic_initializers: dict[str, str] | None = field(default=None, kw_only=True)
    declarations: dict[str, LlvmFunctionAbi] | None = field(default=None, kw_only=True)
    global_imports: LlvmGlobalImports | None = field(default=None, kw_only=True)
    referenced_declarations: frozenset[str] = field(
        default_factory=frozenset, kw_only=True
    )
