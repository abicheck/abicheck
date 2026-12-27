# SPDX-License-Identifier: Apache-2.0
"""A template a public header defines has a layout consumers depend on."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.service import CompareRequest, InputSpec, run_compare_request
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not (
            sys.platform == "linux" and shutil.which("g++") and shutil.which("castxml")
        ),
        reason="needs Linux, g++ and castxml",
    ),
]

#: How the public header shows the type: (header text, spelling, visible).
SHAPES = {
    "global": ("{T} int use(Box<int> *);", "Box<int>", True),
    "namespace": ("namespace n {{ {T} int use(Box<int> *); }}", "n::Box<int>", True),
    "alias": (
        "{T} template <class T> using A = Box<T>; int use(A<int> *);",
        "Box<int>",
        True,
    ),
    "reference": ("{T} int use(const Box<int> &);", "Box<int>", True),
    "forward_only": (
        "template <class T> struct Box; int use(Box<int> *);",
        "Box<int>",
        False,
    ),
    # The template is visible, and this one specialization of it is not.
    "incomplete_specialization": (
        "{T} template <> struct Box<int>; int use(Box<int> *);",
        "Box<int>",
        False,
    ),
}
OLD = "template <class T> struct Box {{ T v; int tag; {extra}}};"
EDITS = {
    "swap": "template <class T> struct Box {{ int tag; T v; {extra}}};",
    "grow": "template <class T> struct Box {{ int pad; T v; int tag; {extra}}};",
    "none": OLD,
}


def _side(folder: Path, shape: str, template: str) -> tuple[Path, Path, int]:
    folder.mkdir()
    text, spelled, visible = SHAPES[shape]
    template = template.format(extra="")
    header = folder / "api.hpp"
    header.write_text(text.format(T=template) + "\n")
    hidden = "" if visible else template
    if shape == "incomplete_specialization":
        for old, new in (("<class T>", "<>"), (" Box", " Box<int>"), ("T v", "int v")):
            hidden = hidden.replace(old, new)
    scope = "n::" if spelled.startswith("n::") else ""
    argument = f"const {spelled} &" if shape == "reference" else f"{spelled} *"
    source = folder / "api.cpp"
    source.write_text(
        f'#include "api.hpp"\n{hidden}\n'
        f"int {scope}use({argument}p) {{ return p{'.' if '&' in argument else '->'}tag; }}\n"
    )
    library = folder / "libapi.so"
    subprocess.run(
        ["g++", "-g", "-shared", "-fPIC", str(source), "-o", str(library)], check=True
    )
    return library, header, _consumer_offset(folder, spelled)


def _consumer_offset(folder: Path, spelled: str) -> int:
    """Where a consumer's compiler, given only the public header, puts ``v``."""
    probe = subprocess.run(
        ["g++", "-xc++", "-", f"-I{folder}", "-S", "-o", "-"],
        input=f'#include <cstddef>\n#include "api.hpp"\n'
        f'extern "C" const unsigned long at = offsetof({spelled}, v);\n',
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    if probe.returncode:
        return -1
    lines = probe.stdout.splitlines()
    value = lines[lines.index("at:") + 1].split()
    return 0 if value[0] == ".zero" else int(value[1])


@pytest.mark.parametrize("edit", sorted(EDITS))
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_the_command_line_reports_what_a_consumer_can_see(tmp_path, shape, edit):
    old, old_h, before = _side(tmp_path / "old", shape, OLD)
    new, new_h, after = _side(tmp_path / "new", shape, EDITS[edit])
    assert (before >= 0) is SHAPES[shape][2]
    report = tmp_path / "report.json"
    done = subprocess.run(
        abicheck_command("compare", str(old), str(new),
         "--header", f"old={old_h}", "--header", f"new={new_h}",
         "-o", f"json={report}"),
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    data = json.loads(report.read_text())
    moved = before != after
    # A consumer can instantiate the visible template itself, whatever happens
    # to the one specialization the library declares.
    spelled = SHAPES[shape][1].replace("<int>", "<long>")
    other = [_consumer_offset(tmp_path / side, spelled) for side in ("old", "new")]
    any_moved = moved or other[0] != other[1]
    assert done.returncode == (4 if any_moved else 0), done.stderr
    assert (data["verdict"] == "BREAKING") is any_moved
    assert (
        any(
            c["kind"].endswith("field_offset_changed") and "Box<int>" in c["symbol"]
            for c in data["changes"]
        )
        is moved
    )


def test_a_stripped_library_keeps_the_template_layout_of_its_headers(tmp_path):
    sides = []
    offsets = []
    for name, template in (("old", OLD), ("new", EDITS["swap"])):
        library, header, offset = _side(tmp_path / name, "global", template)
        subprocess.run(["strip", "--strip-unneeded", str(library)], check=True)
        sides.append(InputSpec(path=library, headers=(header,)))
        offsets.append(offset)
    assert offsets[0] != offsets[1]
    result = run_compare_request(CompareRequest(*sides)).diff
    assert result.verdict.name == "BREAKING"
    moved = {c.symbol for c in result.changes if "offset_changed" in c.kind.value}
    assert moved == {"Box<int>"}
