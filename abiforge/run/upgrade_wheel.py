# SPDX-License-Identifier: Apache-2.0
"""Replay a frozen NumPy C extension wheel against stripped C library upgrades."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any
from zipfile import ZipFile

from abiforge.model.calibration import Source
from abiforge.model.calibration_evidence import PROFILES
from abiforge.run.linux_calibration import _build, _scan, release_sections

_HEADER = """
struct Packet { unsigned char value, tag; };
extern const struct Packet packet __attribute__((visibility("default")));
int pilot_value(void);
"""
_PROVIDER = """
#include "api.h"
const struct Packet packet = { .value = 17, .tag = 29 };
int pilot_value(void) { return 42; }
"""
_BASE = Source(_HEADER, _PROVIDER)
_CASES = {
    "opt": (_BASE, ("-O0",)),
    "hidden": (_BASE, ("-fvisibility=hidden",)),
    "wrapper": (
        Source(
            _HEADER,
            """
#include "api.h"
const struct Packet packet = { .value = 17, .tag = 29 };
__attribute__((noinline)) static int internal(void) { return 42; }
__attribute__((visibility("default"))) int pilot_value(void) { return internal(); }
""",
        ),
        ("-fvisibility=hidden",),
    ),
    "reordered": (Source(_HEADER.replace("value, tag", "tag, value"), _PROVIDER), ()),
}

_EXTENSION = """
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#define NPY_NO_DEPRECATED_API NPY_1_7_API_VERSION
#include <numpy/arrayobject.h>
#include <stddef.h>
#include "api.h"

static PyObject *sample(PyObject *self, PyObject *unused) {
    npy_intp size = 2;
    PyObject *out = PyArray_SimpleNew(1, &size, NPY_UINT8);
    if (!out) return NULL;
    unsigned char *data = PyArray_DATA((PyArrayObject *)out);
    data[0] = (unsigned char)pilot_value();
    data[1] = ((const unsigned char *)&packet)[offsetof(struct Packet, value)];
    return out;
}
static PyMethodDef methods[] = {
    {"sample", sample, METH_NOARGS, NULL}, {NULL, NULL, 0, NULL}
};
static struct PyModuleDef mod = {PyModuleDef_HEAD_INIT, "_frozen", NULL, -1, methods};
PyMODINIT_FUNC PyInit__frozen(void) { import_array(); return PyModule_Create(&mod); }
"""
_SETUP = """
from setuptools import Extension, setup
import numpy
setup(name="frozen", version="1.0", ext_modules=[Extension(
    "_frozen", sources=["module.c"], include_dirs=[numpy.get_include(), "../old"],
    library_dirs=["../old"], libraries=["pilot"], extra_compile_args=["-O2","-g0"],
    extra_link_args=["-s"],
)])
"""
_REPLAY = """
import json, sys, pathlib
import numpy as np
sys.path.insert(0, sys.argv[1])
try:
    import _frozen
except ImportError as e:
    if not str(e).endswith("undefined symbol: pilot_value"):
        raise
    result = "missing pilot_value"
else:
    if pathlib.Path(_frozen.__file__).parent != pathlib.Path(sys.argv[1]):
        raise RuntimeError("unexpected extension")
    data = _frozen.sample()
    if data.dtype != np.uint8 or data.shape != (2,):
        raise RuntimeError("malformed payload")
    result = data.tolist()
print(json.dumps(dict(python=sys.version.split()[0], numpy=np.__version__, result=result)))
"""


def _freeze(root: Path, python: str) -> dict[str, Any]:
    project = root / "client"
    project.mkdir()
    (project / "module.c").write_text(_EXTENSION, encoding="utf-8")
    (project / "setup.py").write_text(_SETUP, encoding="utf-8")
    subprocess.run(
        [python, "-I", "-m", "build", "--wheel", "--no-isolation"],
        cwd=project,
        timeout=120,
        check=True,
    )
    (wheel,) = (project / "dist").glob("*.whl")
    with ZipFile(wheel) as archive:
        (name,) = (
            n
            for n in archive.namelist()
            if n.startswith("_frozen.") and n.endswith(".so")
        )
        extension = root / Path(name).name
        extension.write_bytes(archive.read(name))
    dynamic = subprocess.check_output(
        ["readelf", "-d", extension], text=True, timeout=10
    )
    if "Shared library: [libpilot.so]" not in dynamic:
        raise ValueError("wheel must link dynamically against libpilot.so")
    sections = release_sections(
        subprocess.check_output(["readelf", "-SW", extension], text=True, timeout=10)
    )
    return {
        "name": wheel.name,
        "sha256": hashlib.sha256(wheel.read_bytes()).hexdigest(),
        "sections": sections,
    }


def _replay(provider: Path, python: str) -> dict[str, Any]:
    search = [str(provider.resolve())]
    if inherited := os.environ.get("LD_LIBRARY_PATH"):
        search.append(inherited)
    env = dict(
        os.environ,
        LD_LIBRARY_PATH=os.pathsep.join(search),
        LC_ALL="C",
        LD_BIND_NOW="1",
        OPENBLAS_NUM_THREADS="1",
    )
    env.pop("LD_PRELOAD", None)
    # setup-python embeds the interpreter library directory in the wheel.
    # Check the loader's selected dependency even for a failed import, when
    # the extension is no longer mapped and /proc/self/maps cannot help.
    (extension,) = provider.parent.glob("_frozen.*.so")
    trace = subprocess.check_output(["ldd", extension], text=True, env=env, timeout=10)
    paths = [
        line.split(" => ", 1)[1].rsplit(" (", 1)[0]
        for line in trace.splitlines()
        if line.strip().startswith("libpilot.so => ")
    ]
    if (
        len(paths) != 1
        or Path(paths[0]).resolve() != (provider / "libpilot.so").resolve()
    ):
        raise ValueError(f"unexpected libpilot.so binding for {provider.name}: {paths}")
    payload = subprocess.check_output(
        [python, "-I", "-c", _REPLAY, str(provider.parent)],
        env=env,
        text=True,
        timeout=45,
    )
    return dict(json.loads(payload))


def audit(root: Path, python: str, backend: str) -> dict[str, Any]:
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise RuntimeError("requires Linux x86-64")
    old = root / "old"
    baseline = _build(old, _BASE)
    wheel = _freeze(root, python)
    original = _replay(old, python)
    if original["result"] != [42, 17]:
        raise ValueError("unexpected original client result")
    cases = {}
    for name, (source, flags) in _CASES.items():
        new = root / name
        build = _build(new, source, extra_flags=flags)
        client = _replay(new, python)
        scan = _scan(old, new, backend, PROFILES["L2"], False)
        cases[name] = dict(
            provider=build,
            client=client,
            verdict=scan.verdict,
            findings=[asdict(f) for f in scan.findings],
        )
    return dict(
        schema_version=1,
        target="linux-x86_64",
        backend=backend,
        profile="B+H",
        wheel=wheel,
        baseline=baseline,
        original=original,
        cases=cases,
    )


def validate(report: dict[str, Any]) -> None:
    """Check client effects and attributed findings independently."""
    cases = report["cases"]
    if cases.keys() != _CASES.keys() or report["original"]["result"] != [42, 17]:
        raise ValueError("incomplete wheel campaign")
    for name in ("opt", "wrapper"):
        case = cases[name]
        if (
            case["client"] != report["original"]
            or case["verdict"] != "NO_CHANGE"
            or case["findings"]
        ):
            raise ValueError(f"wheel control failed for {name}")
    for name, expected, claim in (
        (
            "hidden",
            "missing pilot_value",
            ("FUNC_VISIBILITY_CHANGED", "pilot_value", None, "public", "hidden"),
        ),
        (
            "reordered",
            [42, 29],
            ("TYPE_FIELD_OFFSET_CHANGED", "Packet", "value", "0", "8"),
        ),
    ):
        case = cases[name]
        if case["client"] != {**report["original"], "result": expected}:
            raise ValueError(f"unexpected wheel effect for {name}")
        claims = [
            (f["kind"], f["symbol"], f["field_name"], f["old_value"], f["new_value"])
            for f in case["findings"]
            if f["impact"] == "BREAKING"
        ]
        if case["verdict"] != "BREAKING" or claims.count(claim) != 1:
            raise ValueError(f"missing or ambiguous wheel diagnosis for {name}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--backend", choices=("castxml", "clang"), required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        report = audit(Path(temp), args.python, args.backend)
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    validate(report)
    print(
        args.backend,
        report["original"],
        {k: v["verdict"] for k, v in report["cases"].items()},
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
