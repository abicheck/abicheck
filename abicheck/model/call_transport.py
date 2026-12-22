# SPDX-License-Identifier: Apache-2.0
"""Typed encodings of the optional Clang call observations in ast_toolchain."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class I386Call:
    cleanup: str
    result: str
    registers: int

    def encode(self) -> str:
        suffix = f" regparm({self.registers})" if self.registers else ""
        return f"{self.cleanup} {self.result}{suffix}"

    @classmethod
    def decode(cls, text: str) -> I386Call | None:
        match = re.fullmatch(
            r"(cdecl|stdcall) (sret|i32|i64|ptr|void)(?: regparm\(([1-3])\))?", text
        )
        if not match:
            return None
        return cls(match[1], match[2], int(match[3] or 0))


@dataclass(frozen=True)
class RecordCall:
    arguments: tuple[str, ...]
    result: str

    def encode(self) -> str:
        return f"({', '.join(self.arguments)}) -> {self.result}"

    @classmethod
    def decode(cls, text: str) -> RecordCall | None:
        match = re.fullmatch(r"\(([^()]*)\) -> (sret|i32|i64|void)", text)
        if not match:
            return None
        args = tuple(match[1].split(", ")) if match[1] else ()
        if any(t not in {"ptr", "i32", "i64", "i64x2"} for t in args):
            return None
        return cls(args, match[2])
