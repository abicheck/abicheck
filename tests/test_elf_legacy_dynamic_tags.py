# SPDX-License-Identifier: Apache-2.0
"""ELF has two spellings of these facts: a tag of its own and a DT_FLAGS bit.

``--disable-new-dtags`` makes ld write only the first."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.elf_metadata import parse_elf_metadata

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        sys.platform != "linux" or not shutil.which("gcc"), reason="needs gcc and ld"
    ),
]

_FACTS = {
    "is_symbolic": "-Bsymbolic",
    "bind_now": "-z,now",
    "has_textrel": "-z,notext",
}


@pytest.mark.parametrize("dtags", ["--enable-new-dtags", "--disable-new-dtags"])
@pytest.mark.parametrize("fact", [None, *_FACTS])
def test_a_dynamic_fact_is_read_from_either_spelling(
    tmp_path: Path, fact: str | None, dtags: str
) -> None:
    # An address stored in the code needs a text relocation.
    address = '__asm__(".text\\n.quad f");\n' if fact == "has_textrel" else ""
    (tmp_path / "a.c").write_text(f"int f(void) {{ return 0; }}\n{address}")
    library = tmp_path / "liba.so"
    options = [f"-Wl,{dtags}", *([f"-Wl,{_FACTS[fact]}"] if fact else ["-Wl,-z,lazy"])]
    if fact and fact != "bind_now":
        options.append("-Wl,-z,lazy")
    subprocess.run(
        ["gcc", "-shared", "-fPIC", "-w", *options, "a.c", "-o", str(library)],
        cwd=tmp_path,
        check=True,
    )
    read = parse_elf_metadata(library)
    assert {name for name in _FACTS if getattr(read, name)} == ({fact} - {None})
