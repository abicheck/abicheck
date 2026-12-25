# SPDX-License-Identifier: Apache-2.0
"""An edit of what a type holds is reported wherever the type stands.

Several passes drop, defer or downgrade a finding: a type under another
spelling, a tag that was added, reserved bytes that were taken, a member list
that was compared elsewhere. Each may do so only when the content is the same.
Every edit here is therefore put into every place such a pass looks at, inside
a union that hides a new size, and compared from every evidence source.

The oracle is the consumer's own compiler: it prints the place and the type of
each member the old source names, in both versions. A row whose old answers do
not hold in the new version is a break; no other row may be.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.service import CompareRequest, InputSpec, run_compare_request

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not (
            sys.platform == "linux"
            and all(map(shutil.which, ("gcc", "castxml", "clang")))
        ),
        reason="needs Linux, gcc, clang and castxml",
    ),
]

#: Bodies before and after, and the members a consumer of the old one reads.
EDITS = {
    "unchanged": ("int a; float b;", "int a; float b;", "a b"),
    "swapped": ("int a; float b;", "float b; int a;", "a b"),
    "retyped": ("int a; float b;", "int a; int b;", "a b"),
    "pointee": ("int *a; int b;", "float *a; int b;", "a b"),
    "narrowed": ("int a; int b;", "int a; short b;", "a b"),
    "grown": ("int a;", "int a; int d;", "a"),
    "removed": ("int a; int b;", "int a;", "a b"),
    "nested": ("struct { int a; int b; } n;", "struct { int b; int a; } n;", "n.a n.b"),
    "nested_retyped": ("struct { int a; } n; int b;", "struct { float a; } n; int b;", "n.a b"),
    "nested_variant": ("union { int a; } n; int b;", "union { int a; char c; } n; int b;", "n.a b"),
    "union_order": ("union { int a; float b; } n;", "union { float b; int a; } n;", "n.a n.b"),
    "element": ("int a[2]; int b;", "short a[2]; int b;", "a[1] b"),
    # No declaration changes, only where the members are.
    "packed": ("char a; int b;", "char a; int b __attribute__((packed));", "a b"),
    "aligned": ("char a; int b;", "char a; int b __attribute__((aligned(8)));", "a b"),
    "aligned_as_before": ("char a; int b;", "char a; int b __attribute__((aligned(4)));", "a b"),
    "packed_byte": ("char a; char b;", "char a; char b __attribute__((packed));", "a b"),
    "reserved_retyped": ("int a; int reserved1; int b;", "int a; float reserved1; float b;", "a b"),
}  # fmt: skip

#: How the type stands in the record ``R@`` of its row, by version, and the path
#: to it. The union keeps every size.
_IN = "struct R@ {{ int head; union {{ {} long room[8]; }} u; int tail; }}; int f@(struct R@ *);"
PLACES = {
    "member": (_IN.format("struct {{ {0} }} m;"),) * 2 + ("u.m",),
    "const": (_IN.format("const struct {{ {0} }} m;"),) * 2 + ("u.m",),
    "array": (_IN.format("struct {{ {0} }} m[2];"),) * 2 + ("u.m[1]",),
    "matrix": (_IN.format("struct {{ {0} }} m[2][2];"),) * 2 + ("u.m[1][1]",),
    "pointee": (_IN.format("struct {{ {0} }} *m;"),) * 2 + ("u.m[1]",),
    "nested": (_IN.format("struct {{ int q; struct {{ {0} }} m; }} o;"),) * 2
    + ("u.o.m",),
    "anonymous": (_IN.format("struct {{ int q; struct {{ {0} }} m; }};"),) * 2
    + ("u.m",),
    "tagged": (_IN.format("struct T@ {{ {0} }} m;"),) * 2 + ("u.m",),
    "tag_added": (
        _IN.format("struct {{ {0} }} m;"),
        _IN.format("struct T@ {{ {0} }} m;"),
        "u.m",
    ),
    "tag_removed": (
        _IN.format("struct T@ {{ {0} }} m;"),
        _IN.format("struct {{ {0} }} m;"),
        "u.m",
    ),
    "alias": ("typedef struct {{ {0} }} A@; " + _IN.format("A@ m;"),) * 2 + ("u.m",),
    "alias_tag_added": (
        "typedef struct {{ {0} }} A@; " + _IN.format("A@ m;"),
        "typedef struct A@ {{ {0} }} A@; " + _IN.format("A@ m;"),
        "u.m",
    ),
    "alias_of_pointer": (
        "typedef struct {{ {0} }} *A@; " + _IN.format("A@ m;"),
    ) * 2 + ("u.m[1]",),
    "alias_of_array": (
        "typedef struct {{ {0} }} A@[2]; " + _IN.format("A@ m;"),
    ) * 2 + ("u.m[1]",),
}  # fmt: skip

#: Two edits at once, the second inside a record the first one named: nothing
#: states where that record's unnamed member ends, so the finding is kept.
KEPT = {
    (edit, place)
    for edit in ("nested_variant", "union_order")
    for place in ("tag_added", "tag_removed")
}

ROWS = [(edit, place) for edit in EDITS for place in PLACES]
SCALARS = "int float short char".split()


def _headers() -> tuple[str, str]:
    sides = []
    for side in (0, 1):
        rows = []
        for i, (edit, place) in enumerate(ROWS):
            text = PLACES[place][side].replace("{{", "\x01").replace("}}", "\x02")
            text = text.replace("{0}", EDITS[edit][side])
            text = text.replace("\x01", "{").replace("\x02", "}")
            rows.append(text.replace("@", str(i)))
        sides.append("\n".join(rows) + "\n")
    return sides[0], sides[1]


def _build(folder: Path, header: str, stripped: bool) -> InputSpec:
    folder.mkdir()
    (folder / "api.h").write_text(header)
    code = "".join(
        f"int f{i}(struct R{i} *r) {{ return r != 0; }}\n" for i in range(len(ROWS))
    )
    (folder / "api.c").write_text(f'#include "api.h"\n{code}')
    library = folder / "libapi.so"
    subprocess.run(
        ["gcc", "-g", "-shared", "-fPIC", folder / "api.c", "-o", library], check=True
    )
    if stripped:
        subprocess.run(["strip", "--strip-unneeded", library], check=True)
    return InputSpec(path=library, headers=(folder / "api.h",) if stripped else ())


def _answer(folder: Path, row: int) -> str | None:
    """What the compiler says of each member the old source of *row* names."""
    edit, place = ROWS[row]
    at = f"((struct R{row} *)0)->{PLACES[place][2]}"
    base = f"&{at}" if "[" in at else f"&({at})"
    generic = ", ".join(
        f'{q}{t}{p}: "{t}{p}"'
        for t in SCALARS
        for p in ("", " *")
        for q in (("", "const ") if not p else ("",))
    )
    code = "".join(
        f'printf("%d %s;", (int)((char *)&{at}.{name} - (char *)({base})),'
        f' _Generic({at}.{name}, {generic}, int *const: "int *",'
        ' float *const: "float *"));'
        for name in EDITS[edit][2].split()
    )
    size = f'printf("%d", (int)sizeof({at}));'
    program = folder / "probe"
    done = subprocess.run(
        ["gcc", "-w", "-xc", "-", f"-I{folder}", "-o", program],
        input='#include <stdio.h>\n#include "api.h"\n'
        f"int main(void) {{ {size} {code} }}\n",
        text=True, capture_output=True, check=False,
    )  # fmt: skip
    if done.returncode:
        return None
    return subprocess.run([program], capture_output=True, text=True, check=True).stdout


@pytest.fixture(scope="module")
def breaks(tmp_path_factory: pytest.TempPathFactory) -> list[bool]:
    folder = tmp_path_factory.mktemp("oracle")
    sides = []
    for name, header in zip(("old", "new"), _headers()):
        (folder / name).mkdir()
        (folder / name / "api.h").write_text(header)
        sides.append([_answer(folder / name, i) for i in range(len(ROWS))])
    assert None not in sides[0]
    return [a != b for a, b in zip(*sides, strict=True)]


@pytest.mark.parametrize("lane", ["castxml", "clang", "debug"])
def test_no_pass_drops_an_edit_of_the_content(
    tmp_path: Path, lane: str, breaks: list[bool]
) -> None:
    assert 0 < sum(breaks) < len(ROWS)
    old, new = (
        _build(tmp_path / name, header, lane != "debug")
        for name, header in zip(("old", "new"), _headers())
    )
    frontend = lane if lane != "debug" else "auto"
    result = run_compare_request(
        CompareRequest(old, new, lang="c", frontend=frontend)
    ).diff
    told = {
        int(row)
        for change in result.changes
        if change.compatibility_decision
        and change.compatibility_decision.value == "BREAKING"
        for row in re.findall(r"\b[RTAf](\d+)\b", change.symbol)
    }
    hidden = [ROWS[i] for i, broken in enumerate(breaks) if broken and i not in told]
    invented = [ROWS[i] for i in sorted(told) if not breaks[i]]
    assert hidden == []
    assert set(invented) <= KEPT
