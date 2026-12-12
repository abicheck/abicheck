# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""End to end: a struct field gaining/losing const behind its pointer
(libuv 1.51 -> 1.52, ``uv_cpu_info_s::model``) is reported through the CLI
as ``FIELD_POINTEE_QUALIFIER_CHANGED`` with exit code 2 (source break), and
the compiler independently confirms the source break both ways.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        shutil.which("gcc") is None or shutil.which("castxml") is None,
        reason="needs gcc and castxml",
    ),
]

_HEADER = """typedef struct uv_cpu_info_s {{
    {field_type} model;
    int speed;
}} uv_cpu_info_t;
int uv_cpu_info(uv_cpu_info_t **infos, int *count);
"""

_SOURCE = """#include <stdlib.h>
#include "uv.h"
int uv_cpu_info(uv_cpu_info_t **infos, int *count) {
    *infos = calloc(1, sizeof **infos);
    *count = 1;
    return 0;
}
"""

#: A consumer that reads the field into a mutable pointer (breaks when the
#: field gains const) and one that stores a const pointer (breaks when it
#: loses it).
_READER = (
    '#include "uv.h"\nchar *f(uv_cpu_info_t *s) { char *p = s->model; return p; }\n'
)
_WRITER = '#include "uv.h"\nvoid f(uv_cpu_info_t *s, const char *m) { s->model = m; }\n'


def _build(root: Path, field_type: str) -> tuple[Path, Path]:
    root.mkdir(parents=True)
    header = root / "uv.h"
    header.write_text(_HEADER.format(field_type=field_type))
    (root / "uv.c").write_text(_SOURCE)
    lib = root / "libuv.so"
    proc = subprocess.run(
        ["gcc", "-g", "-shared", "-fPIC", "-o", str(lib), str(root / "uv.c")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    return lib, header


def _compiles(root: Path, consumer: str) -> bool:
    src = root / "consumer.c"
    src.write_text(consumer)
    proc = subprocess.run(
        ["gcc", "-std=c11", "-Werror", "-fsyntax-only", "-I", str(root), str(src)],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode == 0


@pytest.mark.parametrize(
    ("old_type", "new_type", "consumer"),
    [
        ("char *", "const char *", _READER),
        ("const char *", "char *", _WRITER),
    ],
    ids=["gained_const", "lost_const"],
)
def test_cli_reports_field_pointee_qualifier_change(
    tmp_path: Path, old_type: str, new_type: str, consumer: str
) -> None:
    old_lib, old_h = _build(tmp_path / "v1", old_type)
    new_lib, new_h = _build(tmp_path / "v2", new_type)

    # Independent oracle: the compiler accepts the consumer against v1 and
    # rejects it against v2.
    assert _compiles(tmp_path / "v1", consumer)
    assert not _compiles(tmp_path / "v2", consumer)

    report = tmp_path / "r.json"
    proc = subprocess.run(
        abicheck_command(
            "compare",
            str(old_lib),
            str(new_lib),
            "--header",
            f"old={old_h}",
            "--header",
            f"new={new_h}",
            "-o",
            f"json={report}",
        ),
        capture_output=True,
        text=True,
        check=False,
    )
    doc = json.loads(report.read_text())
    kinds = {c["kind"] for c in doc["changes"]}
    assert "field_pointee_qualifier_changed" in kinds, kinds
    assert "type_field_type_changed" not in kinds
    assert doc["verdict"] == "API_BREAK"
    assert proc.returncode == 2, proc.stderr
