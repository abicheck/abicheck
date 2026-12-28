# SPDX-License-Identifier: Apache-2.0
"""Validate ABI-visible row stride changes in trailing flexible arrays."""

from __future__ import annotations

import csv
import subprocess
from dataclasses import dataclass
from itertools import product
from pathlib import Path

from abiforge.model.calibration import Source
from abiforge.run.sysv_bit_field_transport import _compare_replacement

WITNESS = "sysv-flexible-array-row-stride"
EXPORT = Path(__file__).resolve().parents[2] / "formal/fixtures/sysv_flexible_rows.csv"
WIDTHS = (2, 3, 4, 8)


@dataclass(frozen=True)
class Fixture:
    old: int
    new: int
    row: int
    column: int

    def positions(self) -> tuple[int, int]:
        return (
            8 + 4 * (self.row * self.old + self.column),
            8 + 4 * (self.row * self.new + self.column),
        )

    def export_row(self) -> list[str]:
        return [
            str(value)
            for value in (self.old, self.new, self.row, self.column, *self.positions())
        ]


def certified_fixtures(*, compact: bool = False) -> tuple[Fixture, ...]:
    full = tuple(Fixture(*args) for args in product(WIDTHS, WIDTHS, range(3), range(2)))
    basis = tuple(
        f
        for f in full
        if f.column == 0 and (f.row == 0 or (f.row == 1 and f.old != f.new))
    )
    for path, fixtures in (
        (EXPORT, full),
        (EXPORT.with_stem(f"{EXPORT.stem}_basis"), basis),
    ):
        with path.open(newline="", encoding="utf-8") as stream:
            if list(csv.reader(stream)) != [f.export_row() for f in fixtures]:
                raise ValueError(f"{path}: flexible array strides differ from Lean")
    return basis if compact else full


def replay(
    root: Path, compiler: str, language: str, *, compact: bool = False
) -> dict[str, object]:
    if language not in {"c17", "gnu++17"}:
        raise ValueError(f"unsupported language: {language}")
    root.mkdir()
    fixtures = certified_fixtures(compact=compact)
    header = [
        "#include <stddef.h>",
        "#ifdef __cplusplus",
        "#define CHECK static_assert",
        'extern "C" {',
        "#else",
        "#define CHECK _Static_assert",
        "#endif",
    ]
    definitions = ['#include "api.h"']
    setup: list[str] = []
    for width in WIDTHS:
        tag = f"struct Packet{width}"
        header.extend(
            (
                f"{tag} {{ unsigned long length; unsigned int items[][{width}]; }};",
                f'CHECK(sizeof({tag}) == 8 && offsetof({tag}, items) == 8, "prefix");',
                f"size_t offset_{width}(const {tag} *, unsigned, unsigned);",
                f"unsigned load_{width}(const {tag} *, unsigned, unsigned);",
            )
        )
        definitions.extend(
            (
                f"size_t offset_{width}(const {tag} *p, unsigned row, unsigned col) {{ "
                "return (const unsigned char *)&p->items[row][col] - (const unsigned char *)p; }",
                f"unsigned load_{width}(const {tag} *p, unsigned row, unsigned col) {{ "
                "return p->items[row][col]; }",
            )
        )
        setup.extend(
            (
                f"{tag} *p{width} = ({tag} *)malloc(sizeof({tag}) + sizeof(words));",
                f"if (!p{width}) return 1;",
                f"p{width}->length = 3; memcpy(p{width}->items, words, sizeof(words));",
            )
        )
    header.extend(("#ifdef __cplusplus", "}", "#endif", ""))
    (root / "api.h").write_text("\n".join(header), encoding="utf-8")
    checks = []
    for index, f in enumerate(fixtures, start=2):
        args = f"{f.row}, {f.column}"
        old, new = f.positions()
        checks.append(
            f"if (offset_{f.old}(p{f.old}, {args}) != {old} || offset_{f.new}(p{f.new}, {args}) != {new} "
            f"|| load_{f.old}(p{f.old}, {args}) != {101 + (old - 8) // 4} "
            f"|| load_{f.new}(p{f.new}, {args}) != {101 + (new - 8) // 4}) return {index};"
        )
    suffix = ".cpp" if language == "gnu++17" else ".c"
    probe = root / f"probe{suffix}"
    provider = root / f"provider{suffix}"
    probe.write_text(
        "\n".join(
            (
                '#include "api.h"',
                "#include <stdlib.h>",
                "#include <string.h>",
                "int main(void) { unsigned int words[24];",
                "for (unsigned i = 0; i < 24; ++i) words[i] = 101 + i;",
                *setup,
                *checks,
                *(f"free(p{w});" for w in WIDTHS),
                "return 0; }",
                "",
            )
        ),
        encoding="utf-8",
    )
    provider.write_text("\n".join(definitions) + "\n", encoding="utf-8")
    executable = root / "observe"
    subprocess.run(
        [compiler, f"-std={language}", "-O2", probe, provider, "-o", executable],
        check=True,
        timeout=45,
    )
    result = subprocess.run([executable], check=False, timeout=10)
    if result.returncode:
        raise ValueError(
            f"{compiler} {language}: flexible array probe failed at case {result.returncode}"
        )
    return {
        "compiler": compiler,
        "language": language,
        "cases": len(fixtures),
        "moved": sum(a != b for a, b in (f.positions() for f in fixtures)),
    }


def compare_stride(root: Path, compiler: str, frontend: str) -> dict[str, object]:
    def provider(width: int, body: str) -> Source:
        header = (
            f"struct Packet {{ unsigned long length; unsigned int items[][{width}]; }};\n"
            "int receive(const struct Packet *, unsigned row, unsigned col);\n"
        )
        return Source(
            header,
            '#include "api.h"\n#include <stddef.h>\n'
            '_Static_assert(sizeof(struct Packet) == 8 && offsetof(struct Packet, items) == 8, "prefix");\n'
            f"int receive(const struct Packet *p, unsigned row, unsigned col) {{ {body} }}\n",
        )

    body = "return (int)p->items[row][col];"
    changed, receipt = _compare_replacement(
        root,
        compiler,
        frontend,
        provider(2, body),
        provider(4, body),
        provider(
            2, "volatile unsigned int value = p->items[row][col]; return (int)value;"
        ),
        "#include <stdlib.h>\n#include <string.h>\n"
        "int main(void) { unsigned int words[8] = {0, 0, 0, 0, 0, 29, 0, 0}; "
        "struct Packet *p = malloc(sizeof(*p) + sizeof(words)); if (!p) return 90; "
        "p->length = 2; memcpy(p->items, words, sizeof(words)); "
        "p->items[0][1] = 11; p->items[1][1] = 17; "
        "int observed = receive(p, 0, 1) == 11 ? receive(p, 1, 1) : 99; "
        "free(p); return observed; }\n",
        [17, 29, 17],
    )
    evidence = {
        (f.kind, f.symbol, f.field_name, f.old_value, f.new_value, f.affected_symbols)
        for f in changed.findings
    }
    if evidence != {
        (
            "FLEXIBLE_ARRAY_MEMBER_CHANGED",
            "Packet",
            None,
            "unsigned int[][2]",
            "unsigned int[][4]",
            ("receive",),
        ),
        (
            "TYPE_FIELD_TYPE_CHANGED",
            "Packet",
            "items",
            "unsigned int[][2]",
            "unsigned int[][4]",
            ("receive",),
        ),
    }:
        raise ValueError(f"unexpected L2 flexible-row evidence: {changed}")
    return {**receipt, "row_stride_bytes": [8, 16], "second_row_offset_bytes": [20, 28]}
