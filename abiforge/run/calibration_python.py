# SPDX-License-Identifier: Apache-2.0
"""A frozen CPython extension depends on a C export of the library under test."""

from __future__ import annotations

import os
import subprocess
import sys
import sysconfig
from pathlib import Path
from tempfile import TemporaryDirectory

from abiforge.model.calibration import Pair, Source
from abiforge.model.finding import EntityClaim, EntityRef
from abiforge.model.opkit import _REMOVED

_EXTENSION = """\
#include <Python.h>
#include "api.h"
static struct PyModuleDef module = {PyModuleDef_HEAD_INIT, "_pilot", NULL, -1, NULL};
PyMODINIT_FUNC PyInit__pilot(void) {
    PyObject *m = PyModule_Create(&module);
    if (m && PyModule_AddIntConstant(m, "value", pilot_value()) < 0) {
        Py_DECREF(m);
        return NULL;
    }
    return m;
}
"""

_IMPORT = """\
import sys
sys.path.insert(0, sys.argv[1])
try:
    import _pilot
except ImportError as exc:
    if not str(exc).endswith("undefined symbol: pilot_value"):
        raise
    print("missing pilot_value")
else:
    print(_pilot.value)
"""


def _load(client: Path, provider: Path) -> str:
    # One process per provider keeps both Python and ELF loader caches isolated.
    path = [str(provider.resolve())]
    if os.environ.get("LD_LIBRARY_PATH"):
        path.append(os.environ["LD_LIBRARY_PATH"])
    return subprocess.check_output(
        [sys.executable, "-IS", "-c", _IMPORT, client],
        env={
            **os.environ,
            "LD_LIBRARY_PATH": os.pathsep.join(path),
            "LD_BIND_NOW": "1",
        },
        text=True,
        timeout=30,
    ).strip()


def python_pair(broken: bool) -> Pair:
    """Rename the export and either drop or keep the original entry point."""
    original = "int pilot_value(void);\n"
    current = "int pilot_current_value(void);\n"
    replacement = '#include "api.h"\nint pilot_current_value(void) { return 42; }\n'
    if not broken:
        current += original
        replacement += "int pilot_value(void) { return pilot_current_value(); }\n"

    def witness(old: Path, new: Path) -> str:
        include = Path(sysconfig.get_path("include"))
        if not (include / "Python.h").is_file():
            raise RuntimeError(f"CPython extension requires {include / 'Python.h'}")
        with TemporaryDirectory() as tmp:
            client = Path(tmp)
            subprocess.run(
                [
                    "gcc",
                    "-std=c17",
                    "-O2",
                    "-g0",
                    "-s",
                    "-shared",
                    "-fPIC",
                    "-I",
                    include,
                    "-I",
                    old,
                    "-x",
                    "c",
                    "-",
                    "-L",
                    old,
                    "-lpilot",
                    "-o",
                    client / "_pilot.so",
                ],
                input=_EXTENSION,
                text=True,
                check=True,
                timeout=30,
            )
            observed = (_load(client, old), _load(client, new))
        if observed != ("42", "missing pilot_value" if broken else "42"):
            raise RuntimeError(f"Unexpected frozen CPython import results {observed}")
        return f"Frozen CPython extension: {observed[0]} -> {observed[1]}"

    return Pair(
        Source(original, '#include "api.h"\nint pilot_value(void) { return 42; }\n'),
        Source(current, replacement),
        EntityClaim(
            EntityRef("pilot_value", symbol="pilot_value"),
            required=broken,
            kinds=_REMOVED if broken else frozenset(),
            needs=frozenset({"B"}),
            rename_to="pilot_current_value" if broken else None,
            why="The frozen extension binds pilot_value at import time.",
        ),
        witness,
    )
