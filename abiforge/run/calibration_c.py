# SPDX-License-Identifier: Apache-2.0
"""Paired C17 edits for the release calibration. No checker in the oracle."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from abiforge.model.calibration import Pair, Source
from abiforge.model.finding import EntityClaim, EntityRef
from abiforge.model.opkit import _REMOVED
from abiforge.run.binfacts import exported_functions


def _exports(old: Path, new: Path, removed: bool) -> str:
    before, after = (exported_functions(d / "libpilot.so") for d in (old, new))
    if (
        not before
        or not after
        or before.keys() - after.keys() != ({"legacy"} if removed else set())
    ):
        raise RuntimeError(f"unexpected export transition {before} -> {after}")
    if (
        ("legacy" in before) != removed
        or "legacy" in after
        or after.keys() - before.keys()
    ):
        raise RuntimeError("unexpected legacy symbol visibility")
    return f"nm -D: {sorted(before)} -> {sorted(after)}"


def _symbol_claim(public: bool) -> EntityClaim:
    return EntityClaim(
        EntityRef("legacy", symbol="legacy"),
        required=public,
        kinds=_REMOVED if public else frozenset(),
        needs=frozenset({"B"}),
        why="Only dynamic exports are link targets.",
    )


def symbol_pair(broken: bool) -> Pair:
    def source(old: bool) -> Source:
        header = "int stable(void);\n"
        body = '#include "api.h"\nint stable(void) { return 42; }\n'
        if old:
            if broken:
                header += "int legacy(void);\n"
            else:
                body += "__attribute__((used,noinline)) static "
            body += "int legacy(void) { return 7; }\n"
        return Source(header, body)

    return Pair(
        source(True),
        source(False),
        _symbol_claim(broken),
        lambda old, new: _exports(old, new, broken),
    )


def record_pair(broken: bool, *, mixed: bool = False) -> Pair:
    """Same record growth, same pointer argument. Who owns the storage?"""
    if mixed and broken:
        raise ValueError("the mixed control needs an opaque record")

    def source(old: bool) -> Source:
        record = "struct Row { int a; " + ("" if old else "int extra; ") + "int b; };\n"
        header = (
            record if broken else "struct Row;\n"
        ) + "int read_b(const struct Row *p);\n"
        body = '#include "api.h"\n' + ("" if broken else record)
        body += "int read_b(const struct Row *p) { return p->b; }\n"
        if not broken:
            header += "const struct Row *get_row(void);\n"
            body += "const struct Row *get_row(void) { static const struct Row r = {.b=42}; return &r; }\n"
        if mixed and old:
            header += "int legacy(void);\n"
            body += "int legacy(void) { return 7; }\n"
        return Source(header, body)

    def witness(old: Path, new: Path) -> str:
        exports = _exports(old, new, mixed)
        # Never hand the old smaller allocation to a reader that expects a
        # larger one. Verify both compiled address calculations separately.
        for directory, offset in ((old, 4), (new, 8)):
            probe = (
                '#include "pilot.c"\n'
                + f'_Static_assert(__builtin_offsetof(struct Row,b)=={offset}, "offset");'
            )
            subprocess.run(
                ["gcc", "-std=c17", "-x", "c", "-fsyntax-only", "-"],
                input=probe,
                cwd=directory,
                check=True,
                timeout=30,
                text=True,
            )
        result = f"{exports}, offsetof(Row,b) 4 -> 8"
        if broken:
            return result + ", caller owns Row"
        client = '#include "api.h"\nint main(void) { return read_b(get_row()) != 42; }'
        subprocess.run(
            [
                "gcc",
                "-std=c17",
                "-O2",
                "-g0",
                "-x",
                "c",
                "-",
                "-L.",
                "-lpilot",
                "-o",
                "client",
            ],
            cwd=old,
            input=client,
            text=True,
            check=True,
            timeout=30,
        )
        for directory in (old, new):
            subprocess.run(
                [old / "client"],
                env={**os.environ, "LD_LIBRARY_PATH": str(directory)},
                check=True,
                timeout=30,
            )
        return result + ", old handle client read 42 twice"

    record = EntityClaim(
        EntityRef("Row"),
        required=broken,
        kinds=frozenset({"TYPE_SIZE_CHANGED", "TYPE_FIELD_OFFSET_CHANGED"})
        if broken
        else frozenset(),
        needs=frozenset({"B", "H"}),
        why="The header determines who can allocate Row.",
    )
    extra = (
        ()
        if broken
        else tuple(
            EntityClaim(
                EntityRef(name, symbol=name),
                required=False,
                needs=record.needs,
                why="An old caller still reads the library-owned handle.",
            )
            for name in ("get_row", "read_b")
        )
    )
    if mixed:
        extra += (_symbol_claim(True),)
    return Pair(
        source(True),
        source(False),
        record,
        witness,
        extra,
    )
