# SPDX-License-Identifier: Apache-2.0
"""Build and audit small CPython wheels on Linux with an import oracle."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from zipfile import ZipFile

from abiforge.checkers.abicheck_cli import audit_wheel
from abiforge.checkers.tools import run_tool
from abiforge.model.compatibility_basis import Obligation
from abiforge.model.exact import Outcome

_BASELINE_API = "0x03090000"
_STABLE = "return PyLong_FromLong(7);"
_CHECK_KIND = "python_stable_abi_violation"

_MODULE = """\
#include <Python.h>

static PyObject *probe(PyObject *self, PyObject *value)
{{
    (void)self;
    (void)value;
    {body}
}}

static PyMethodDef methods[] = {{
    {{"probe", probe, METH_O, NULL}},
    {{NULL, NULL, 0, NULL}}
}};
static struct PyModuleDef module = {{
    PyModuleDef_HEAD_INIT, "_core", NULL, -1, methods
}};
PyMODINIT_FUNC PyInit__core(void) {{ return PyModule_Create(&module); }}
"""

_IMPORT_PROBE = """\
import importlib
import json
import sys

sys.path.insert(0, sys.argv[1])
from abi3_first import _core as first

observed = {"first": first.probe(0)}
try:
    second = importlib.import_module("abi3_second._core")
except ImportError as error:
    observed["second_import_error"] = str(error)
else:
    observed["second"] = second.probe("wheel")
print(json.dumps(observed))
"""


@dataclass(frozen=True)
class WheelCase:
    name: str
    limited_api: str | None
    body: str
    findings: tuple[str, ...]
    missing_symbol: str | None = None


CASES = (
    WheelCase("compatible", _BASELINE_API, _STABLE, ()),
    WheelCase(
        "symbol-above-floor",
        "0x030B0000",
        "return PyType_GetName(&PyLong_Type);",
        ("PyType_GetName (added 3.11)",),
        missing_symbol="PyType_GetName",
    ),
    WheelCase(
        "symbol-outside-stable-abi",
        None,
        "const char *text = PyUnicode_AsUTF8(value);\n"
        "    return text == NULL ? NULL : PyUnicode_FromString(text);",
        ("PyUnicode_AsUTF8",),
    ),
)


def _interpreter(python: Path, expected: tuple[int, int], log: Path) -> str:
    """Return the chosen regular CPython's extension suffix."""
    step = run_tool(
        [
            str(python),
            "-I",
            "-c",
            "import json, sys, sysconfig; print(json.dumps([sys.implementation.name, "
            "list(sys.version_info[:2]), sysconfig.get_config_var('EXT_SUFFIX'), "
            "bool(sysconfig.get_config_var('Py_GIL_DISABLED'))]))",
        ],
        log,
    )
    if step.exit != 0:
        raise RuntimeError(f"Cannot run {python}: {step.stderr_tail}")
    implementation, version, suffix, free_threaded = json.loads(
        log.read_text(encoding="utf-8")
    )
    if implementation != "cpython" or tuple(version) != expected or free_threaded:
        major, minor = expected
        raise ValueError(f"{python}: expected regular CPython {major}.{minor}")
    return suffix


def _write_project(source: Path, case: WheelCase) -> None:
    source.mkdir()
    extensions = []
    for package, limited_api, body in (
        ("abi3_first", _BASELINE_API if case.limited_api else None, _STABLE),
        ("abi3_second", case.limited_api, case.body),
    ):
        directory = source / package
        directory.mkdir()
        (directory / "__init__.py").touch()
        (directory / "core.c").write_text(_MODULE.format(body=body), encoding="utf-8")
        macros = [("Py_LIMITED_API", limited_api)] if limited_api else []
        extensions.append(
            f"Extension({package + '._core'!r}, [{package + '/core.c'!r}], "
            f"define_macros={macros!r}, py_limited_api={limited_api is not None!r})"
        )
    (source / "setup.py").write_text(
        "from setuptools import Extension, setup\n"
        "setup(name='abiforge_abi3', version='1.0', "
        "packages=['abi3_first', 'abi3_second'], "
        f"ext_modules=[{', '.join(extensions)}])\n",
        encoding="utf-8",
    )
    (source / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["setuptools>=70", "wheel"]\n'
        'build-backend = "setuptools.build_meta"\n',
        encoding="utf-8",
    )


def _build(out: Path, python: Path, case: WheelCase) -> Path:
    source = out / "source"
    wheels = out / "wheels"
    _write_project(source, case)
    argv = [
        str(python),
        "-m",
        "build",
        "--wheel",
        "--no-isolation",
        "--outdir",
        str(wheels),
    ]
    if case.limited_api is not None:
        argv += ["-C--build-option=--py-limited-api=cp39"]
    step = run_tool(argv, out / "build.log", cwd=source)
    if step.exit != 0:
        raise RuntimeError(
            f"Wheel build failed for {case.name}; see {out / 'build.log.stderr'}"
        )
    (wheel,) = wheels.glob("*.whl")
    expected = "cp39-abi3" if case.limited_api is not None else "cp312-cp312"
    if f"-{expected}-" not in wheel.name:
        raise RuntimeError(f"{case.name}: expected {expected} in {wheel.name}")
    return wheel


def _audit_case(
    out: Path, case: WheelCase, build_python: Path, floor_python: Path, ext_suffix: str
) -> dict[str, object]:
    out.mkdir()
    wheel = _build(out, build_python, case)
    payload = out / "payload"
    with ZipFile(wheel) as archive:
        archive.extractall(payload)

    ordinary = case.limited_api is None
    suffix = ext_suffix if ordinary else ".abi3.so"
    first, second = f"abi3_first/_core{suffix}", f"abi3_second/_core{suffix}"
    import_log = out / "import.json"
    interpreter = build_python if ordinary else floor_python
    probe = run_tool(
        [str(interpreter), "-I", "-c", _IMPORT_PROBE, str(payload)], import_log
    )
    observed = (
        json.loads(import_log.read_text(encoding="utf-8")) if probe.exit == 0 else {}
    )
    if case.missing_symbol:
        # glibc and musl both put the symbol and diagnostic after the path.
        diagnostic = (
            observed.get("second_import_error", "").strip().rsplit(": ", 2)[-2:]
        )
        imports_match = observed.get("first") == 7 and diagnostic in (
            ["undefined symbol", case.missing_symbol],
            [case.missing_symbol, "symbol not found"],
        )
    else:
        imports_match = observed == {"first": 7, "second": "wheel" if ordinary else 7}

    report = out / "audit.json"
    audit = audit_wheel(wheel, report, floor="3.12" if ordinary else None)
    data = json.loads(report.read_text(encoding="utf-8")) if audit.exit == 0 else {}
    expected = [(second, value) for value in case.findings]
    if ordinary:
        expected.extend((member, "cpython-312") for member in (first, second))
    expected.sort()
    found = sorted(
        (row["member"], value)
        for row in data.get("findings", [])
        if row["kind"] == _CHECK_KIND
        for value in row["observed_value"]
    )
    audited_members = {member["member"] for member in data.get("members", [])}
    complete = data.get("comparison_scope", {}).get("completeness") == "complete"
    # Stable ABI membership and an actual import answer different questions.
    # The ordinary extension imports successfully despite using a non-stable API.
    if not complete or audited_members != {first, second}:
        checker = Outcome("inconclusive", why="incomplete wheel member evidence")
    elif found != expected:
        checker = Outcome("fail", ("mismatched Stable ABI findings",))
    else:
        checker = Outcome("pass")
    obligation = Obligation(
        "cpython-stable-abi",
        "candidate-wheel-audit",
        wheel.name,
        "CPython 3.12 import and call" if ordinary else "CPython 3.9 import and call",
    )
    assessment = obligation.assess(
        oracle_matches=imports_match if probe.exit == 0 else None, checker=checker
    )
    return {
        "case": case.name,
        "status": "passed" if assessment.status == "pass" else "mismatch",
        "compatibility_check": assessment.receipt(),
        "wheel": wheel.name,
        "audit_exit": audit.exit,
        "scope_complete": complete,
        "audited_members": sorted(audited_members),
        "expected_findings": expected,
        "findings": found,
        "import_oracle": {
            "exit": probe.exit,
            "matched": imports_match,
            "observed": observed,
        },
    }


def run_campaign(
    out: Path, build_python: Path, floor_python: Path
) -> list[dict[str, object]]:
    """Run each fixture in its own directory and write a machine-readable summary."""
    if sys.platform != "linux":
        raise ValueError("The abi3 wheel campaign requires Linux.")
    out = out.absolute()
    out.mkdir(parents=True)
    build_python, floor_python = build_python.absolute(), floor_python.absolute()
    ext_suffix = _interpreter(build_python, (3, 12), out / "build-python.json")
    _interpreter(floor_python, (3, 9), out / "floor-python.json")
    results = [
        _audit_case(out / case.name, case, build_python, floor_python, ext_suffix)
        for case in CASES
    ]
    (out / "summary.json").write_text(
        json.dumps(results, indent=2) + "\n", encoding="utf-8"
    )
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path, help="New artifact directory")
    parser.add_argument(
        "--build-python",
        required=True,
        type=Path,
        help="CPython 3.12 with headers, build, setuptools and wheel",
    )
    parser.add_argument(
        "--floor-python",
        required=True,
        type=Path,
        help="CPython 3.9 for the import oracle",
    )
    args = parser.parse_args()
    try:
        results = run_campaign(args.out, args.build_python, args.floor_python)
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    for result in results:
        print(f"{result['case']}: {result['status']}")
    return int(any(result["status"] != "passed" for result in results))


if __name__ == "__main__":
    raise SystemExit(main())
