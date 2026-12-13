# SPDX-License-Identifier: Apache-2.0
"""Witness a layout edit reached through two mutually recursive C tags."""

from __future__ import annotations

import subprocess
from pathlib import Path


def build_recursive_headers(folder: Path, variant: str, cc: str) -> str:
    changed = variant == "field_order"
    first, second = ("marker", "value") if changed else ("value", "marker")
    private_width = 4 if variant == "private_layout" else 2
    (folder / "node.h").write_text(
        "#ifndef ABI_NODE_H\n#define ABI_NODE_H\n"
        "typedef struct Node Node;\n"
        "struct Node { struct Edge *edge; };\n"
        "#endif\n"
    )
    (folder / "edge.h").write_text(
        "#ifndef ABI_EDGE_H\n#define ABI_EDGE_H\n"
        '#include "node.h"\n'
        f"struct Edge {{ const Node *owner; int {first}; int {second}; }};\n"
        "#endif\n"
    )
    (folder / "api.h").write_text(
        '#include "node.h"\n#include "edge.h"\nconst Node *abi_root(void);\n'
    )
    offset = 12 if changed else 8
    (folder / "api.c").write_text(
        '#include "api.h"\n'
        '_Static_assert(sizeof(struct Edge) == 16, "stable edge extent");\n'
        f'_Static_assert(__builtin_offsetof(struct Edge, value) == {offset}, "edge value offset");\n'
        "static struct Node node;\n"
        "static struct Edge edge = { .owner = &node, .value = 17, .marker = 29 };\n"
        f"struct Private {{ unsigned long contents[{private_width}]; }};\n"
        "static volatile struct Private detail = { {1} };\n"
        "const Node *abi_root(void) { node.edge = detail.contents[0] ? &edge : 0; return &node; }\n"
    )
    subprocess.run(
        [
            cc,
            "-std=c11",
            "-shared",
            "-fPIC",
            "-s",
            "api.c",
            "-Wl,-soname,libbridge.so",
            "-o",
            "libbridge.so",
        ],
        cwd=folder,
        check=True,
    )
    return (
        "int main(void) {\n"
        "    const Node *node = abi_root();\n"
        "    if (!node || !node->edge || node->edge->owner != node) return 98;\n"
        "    return node->edge->value;\n"
        "}\n"
    )
