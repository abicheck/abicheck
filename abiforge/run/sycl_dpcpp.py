"""SYCL edits built by the real DPC++ compiler, judged and executed.

``python -m abiforge.run.sycl_dpcpp OUT [--select NAME,...] [--toolchain NAME]``

The ``operators/sycl.py`` corpus cells model what DPC++ emits (offload
images, property sets, runtime siblings) with a plain C compiler. This runner
builds the same edits as SYCL source with ``icpx -fsycl``, so the compiler's
own output is the input. Each edit runs once per selected DPC++-family
toolchain (``run/sycl_toolchains.py``) and is recorded as a ``sycl``-tier
coverage cell. For each edit it:

1. builds the old and the new library (``libsy.so`` with ``api.h``);
2. asks the checker (``checkers.protocol``) for the verdict and kinds and
   compares them with the edit's declared ground truth;
3. when the edit declares a consumer outcome, builds a consumer against the
   old library and runs it with the new one on a SYCL device (the OpenCL CPU
   device by default, ``ONEAPI_DEVICE_SELECTOR``): the execution oracle.

Ground truth comes from the SYCL runtime's rules, never from the checker: a
device image that imports a ``SYCL_EXTERNAL`` function another image no
longer exports fails to build when the runtime links the program; a host
symbol that went away fails at load; a requirement the device meets, or a
change internal to the library, runs.

Needs ``icpx`` on PATH (``scripts/install_dpcpp.sh``) and, for the execution
oracle, a SYCL device.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from abiforge.run.sycl_toolchains import ICPX, SyclToolchain, record, selected

DEPS = "-fsycl-allow-device-image-dependencies"

_HEADER = """#pragma once
#include <cstddef>
namespace sycl {{ inline namespace _V1 {{ class queue; }} }}
void scale(sycl::queue &q, float *p, std::size_t n);
{reduce_decl}
{api}
"""
_LIB = """#include <sycl/sycl.hpp>
#include "api.h"
using namespace sycl;
{globals}
SYCL_EXTERNAL float sy_help(float x) {{ return x * 2; }}
{extra}
void scale(queue &q, float *p, size_t n) {{
  q.submit([&](handler &h) {{
    h.parallel_for<class sy_kern>({range}, [=]({item} it{kh}) {attrs} {{ {body} }});
  }}).wait();
}}
{reduce}
"""
# A kernel a consumer can name: its name type is declared at namespace scope.
_REDUCE = (
    "class sy_reduce;\nvoid reduce(queue &q, float *p) "
    "{ q.single_task<sy_reduce>([=]{ p[0] += 1; }).wait(); }"
)
_EXPORT = "SYCL_EXTERNAL float sy_scal(float x) { return x + 1; }"
BASE: dict[str, str] = {
    "api": "",
    "reduce_decl": "void reduce(sycl::queue &q, float *p);",
    "globals": "",
    "extra": _EXPORT,
    "range": "range<1>(n)",
    "item": "id<1>",
    "kh": "",
    "attrs": "",
    "body": "p[it] = sy_help(p[it]);",
    "reduce": _REDUCE,
}
_ND = {
    "range": "nd_range<1>(n, 32)",
    "item": "nd_item<1>",
    "body": "p[it.get_global_id(0)] = sy_help(1);",
}
_SPEC = {"kh": ", kernel_handler kh"}
_SC = "constexpr specialization_id<{}> sy_sc{{{}}};"
_GET = "p[it] = kh.get_specialization_constant<sy_sc>();"
_DG = (
    "namespace sycl_ext = sycl::ext::oneapi::experimental;\n"
    "sycl_ext::device_global<{}> sy_dg;"
)

# The consumer: the library's two entry points on one queue, and, when the
# edit builds with device-image dependencies, a kernel of its own that calls
# the library's SYCL_EXTERNAL sy_scal (resolved from the library's image when
# the runtime builds the consumer's program).
_CONSUMER = """#include <sycl/sycl.hpp>
#include <cstdio>
#include "api.h"
{import_decl}
int main() {{
  try {{
    sycl::queue q;
    float *p = sycl::malloc_shared<float>(64, q);
    for (int i = 0; i < 64; ++i) p[i] = 1;
    scale(q, p, 64);
    reduce(q, p);
    {import_call}
    std::printf("ok %g\\n", p[0]);
    sycl::free(p, q);
    return 0;
  }} catch (const std::exception &e) {{
    std::printf("error %s\\n", e.what());
    return 1;
  }}
}}
"""
_IMPORT_DECL = "SYCL_EXTERNAL float sy_scal(float x);"
_IMPORT_CALL = "q.single_task([=]{ p[1] = sy_scal(p[1]); }).wait();"


@dataclass(frozen=True)
class SyclEdit:
    """One edit: the fields it changes on each side and its ground truth."""

    name: str
    old: dict[str, str]
    new: dict[str, str]
    why: str
    #: The SYCL kinds the checker must report, and nothing else from ``sycl_``.
    expected: frozenset[str]
    verdict_min: str = "BREAKING"
    verdict_max: str | None = None
    flags: tuple[str, ...] = ()
    #: "runs" / "fails" for the old-built consumer on the new library; None
    #: when this device and consumer witness nothing.
    consumer: str | None = None
    #: Also give the checker the public header (header-visible edits).
    headers: bool = False
    #: Further non-SYCL kinds the edit must produce.
    also: frozenset[str] = field(default_factory=frozenset)


_ORDER = ("COMPATIBLE", "COMPATIBLE_WITH_RISK", "API_BREAK", "BREAKING")


def _overloads(queue: bool) -> dict[str, str]:
    api, extra = [], [_EXPORT]
    for n in ("sq_compute", "sq_train"):
        api.append(f"int {n}(float *p, unsigned long n);")
        extra.append(f"int {n}(float *p, unsigned long n) {{ return (int)n; }}")
        if queue:
            api.append(f"int {n}(sycl::queue &q, float *p, unsigned long n);")
            extra.append(
                f"int {n}(sycl::queue &q, float *p, unsigned long n) "
                "{ q.single_task([=]{ p[0] += n; }).wait(); return (int)n; }"
            )
    return {"api": "\n".join(api), "extra": "\n".join(extra)}


def _interop(native: str, obj: str) -> dict[str, str]:
    """A public function returning a native OpenCL handle (``get_native``)."""
    decl = (
        "typedef struct _cl_context *cl_context;\n"
        "typedef struct _cl_command_queue *cl_command_queue;\n"
        f"{native} sy_native(sycl::queue &q);"
    )
    return {
        "api": decl,
        "extra": _EXPORT + f"\n{native} sy_native(queue &q) "
        f"{{ return get_native<backend::opencl>({obj}); }}",
    }


EDITS: tuple[SyclEdit, ...] = (
    SyclEdit(
        "aspect_required",
        {},
        {"attrs": "[[sycl::device_has(sycl::aspect::fp64)]]"},
        "the kernel now needs fp64: a device without it refuses the launch",
        frozenset({"sycl_kernel_aspect_required"}),
        consumer="runs",  # the CPU device has fp64
    ),
    SyclEdit(
        "aspect_dropped",
        {"attrs": "[[sycl::device_has(sycl::aspect::fp64)]]"},
        {},
        "the kernel no longer needs fp64: every device that ran it still does",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE_WITH_RISK",
        consumer="runs",
    ),
    SyclEdit(
        "work_group_size_dropped",
        {**_ND, "attrs": "[[sycl::reqd_work_group_size(32)]]"},
        _ND,
        "the fixed work-group size is gone: every launch that worked still does",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE_WITH_RISK",
        consumer="runs",
    ),
    SyclEdit(
        "fp64_by_computation",
        {"body": "p[it] = p[it] * 2.0f;"},
        {"body": "p[it] = (float)(p[it] / 3.0);"},
        "the kernel starts computing in double: the compiler records fp64",
        frozenset({"sycl_kernel_aspect_required"}),
        consumer="runs",
    ),
    SyclEdit(
        "work_group_size_required",
        _ND,
        {**_ND, "attrs": "[[sycl::reqd_work_group_size(32)]]"},
        "a launch with another work-group size now fails",
        frozenset({"sycl_kernel_launch_size_required"}),
        consumer="runs",  # the library launches with 32
    ),
    SyclEdit(
        "sub_group_size_required",
        _ND,
        {**_ND, "attrs": "[[sycl::reqd_sub_group_size(16)]]"},
        "a device without sub-group size 16 refuses the kernel",
        frozenset({"sycl_kernel_launch_size_required"}),
    ),
    SyclEdit(
        "kernel_removed",
        {},
        {"reduce": "void reduce(queue &q, float *p) { p[0] += 1; }"},
        "sy_reduce is gone: a kernel_id or kernel_bundle lookup fails",
        frozenset({"sycl_kernel_removed"}),
        verdict_min="COMPATIBLE_WITH_RISK",
        consumer="runs",  # the host entry point is unchanged
    ),
    SyclEdit(
        "spec_constant_resized",
        {**_SPEC, "globals": _SC.format("int", 1), "body": _GET},
        {**_SPEC, "globals": _SC.format("long", 1), "body": _GET},
        "a consumer setting it through the old type writes half of it",
        frozenset({"sycl_spec_constant_size_changed"}),
        consumer="runs",  # this consumer never sets it
    ),
    SyclEdit(
        "spec_constant_default_changed",
        {**_SPEC, "globals": _SC.format("int", 1), "body": _GET},
        {**_SPEC, "globals": _SC.format("int", 5), "body": _GET},
        "kernels compute differently for every consumer that never sets it",
        frozenset({"sycl_spec_constant_default_changed"}),
        verdict_min="COMPATIBLE_WITH_RISK",
    ),
    SyclEdit(
        "device_global_resized",
        {"globals": _DG.format("int"), "body": "p[it] = sy_dg;"},
        {"globals": _DG.format("long"), "body": "p[it] = sy_dg;"},
        "host copies made with the old type move half of it",
        frozenset({"sycl_device_global_size_changed"}),
    ),
    SyclEdit(
        "device_export_removed",
        {},
        {"extra": ""},
        "sy_scal is no longer exported: a consumer image calling it fails to "
        "link when the runtime builds its program",
        frozenset({"sycl_device_export_removed"}),
        flags=(DEPS,),
        consumer="fails",
    ),
    SyclEdit(
        "device_export_signature_changed",
        {},
        {"extra": "SYCL_EXTERNAL float sy_scal(double x) { return x + 1; }"},
        "sy_scal(float) becomes sy_scal(double): the image exports another "
        "mangled name, so a consumer image importing the old one fails to link",
        frozenset({"sycl_device_export_removed"}),
        flags=(DEPS,),
        consumer="fails",
    ),
    SyclEdit(
        "interop_native_type_changed",
        _interop("cl_context", "q.get_context()"),
        _interop("cl_command_queue", "q"),
        "the library hands out get_native<opencl> of the queue instead of its "
        "context: a consumer using the handle as a cl_context misuses it",
        frozenset(),
        headers=True,
        also=frozenset({"func_return_changed"}),
    ),
    SyclEdit(
        "queue_overloads_withdrawn",
        _overloads(True),
        _overloads(False),
        "every sycl::queue& overload is gone while the host ones stay",
        frozenset({"sycl_overload_set_removed"}),
        headers=True,
    ),
    SyclEdit(
        "unnamed_lambda_host_signature",
        {
            "reduce": "void reduce(queue &q, float *p) { q.single_task([=]{ p[0] += 1; }).wait(); }"
        },
        {
            "reduce_decl": "void reduce(sycl::queue &q, double *p);",
            "reduce": "void reduce(queue &q, double *p) { q.single_task([=]{ p[0] += 1; }).wait(); }",
        },
        "the host signature changes; the unnamed-lambda kernel inside is "
        "renamed with it, which no consumer can name",
        frozenset(),
        headers=True,
        also=frozenset({"func_params_changed"}),
        consumer="fails",  # its reduce(queue&, float*) is gone
    ),
    SyclEdit(
        "local_kernel_name_removed",
        {
            "reduce": "void reduce(queue &q, float *p) "
            "{ q.single_task<class sy_local>([=]{ p[0] += 1; }).wait(); }"
        },
        {"reduce": "void reduce(queue &q, float *p) { p[0] += 1; }"},
        "a kernel named by a class declared inside a function is a local "
        "type: no consumer can name it, so its removal is no finding",
        frozenset(),
        verdict_min="COMPATIBLE",
        consumer="runs",
    ),
    SyclEdit(
        "static_device_code_export_removed",
        {},
        {"extra": ""},
        "without dynamic device linking no image exports or imports device "
        "code, so no device-export finding is decided",
        frozenset(),
        verdict_min="COMPATIBLE",
        consumer="runs",
    ),
    SyclEdit(
        "unchanged_rebuild",
        {},
        {},
        "the same source rebuilt",
        frozenset(),
        verdict_min="COMPATIBLE",
        verdict_max="COMPATIBLE",
        consumer="runs",
    ),
)
EDIT_BY_NAME = {e.name: e for e in EDITS}


def available(toolchain: SyclToolchain = ICPX) -> str | None:
    """Why this runner cannot build here, or None."""
    return toolchain.available()


def _compile(cmd: list[str], cwd: Path) -> None:
    done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} failed:\n{done.stderr[-3000:]}")


def build(
    directory: Path,
    fields: dict[str, str],
    flags: tuple[str, ...],
    toolchain: SyclToolchain = ICPX,
) -> Path:
    """One side: ``api.h`` and ``libsy.so`` in *directory*."""
    directory.mkdir(parents=True)
    merged = {**BASE, **fields}
    (directory / "api.h").write_text(_HEADER.format(**merged))
    (directory / "lib.cpp").write_text(_LIB.format(**merged))
    _compile(
        toolchain.command("-fPIC", "-shared", *flags, "lib.cpp", "-o", "libsy.so"),
        directory,
    )
    return directory / "libsy.so"


def _run(exe: Path, lib: Path, toolchain: SyclToolchain = ICPX) -> str:
    """Run *exe* with *lib*'s directory first, then the compiler's libsycl."""
    runtime = toolchain.runtime_libdir()
    paths = [str(lib), str(runtime), os.environ.get("LD_LIBRARY_PATH", "")]
    env = {**os.environ, "LD_LIBRARY_PATH": ":".join(p for p in paths if p)}
    env.setdefault("ONEAPI_DEVICE_SELECTOR", "opencl:cpu")
    done = subprocess.run(
        [str(exe)], capture_output=True, text=True, env=env, timeout=120, check=False
    )
    return "runs" if done.returncode == 0 and done.stdout.startswith("ok") else "fails"


def run_consumer(
    old: Path, new: Path, flags: tuple[str, ...], toolchain: SyclToolchain = ICPX
) -> str:
    """Build the consumer against *old* and run it with *new*: runs/fails.

    The consumer must first run with *old*: otherwise (no usable device, a
    broken build) the answer is ``baseline-fails``, never an edit's failure.
    """
    old, new = old.resolve(), new.resolve()
    imports = DEPS in flags
    src = old / "consumer.cpp"
    src.write_text(
        _CONSUMER.format(
            import_decl=_IMPORT_DECL if imports else "",
            import_call=_IMPORT_CALL if imports else "",
        )
    )
    exe = old / "consumer"
    _compile(
        toolchain.command(*flags, str(src), f"-L{old}", "-lsy", "-o", str(exe)),
        old,
    )
    if _run(exe, old, toolchain) != "runs":
        return "baseline-fails"
    return _run(exe, new, toolchain)


@dataclass
class Outcome:
    name: str
    verdict: str
    kinds: list[str]
    consumer: str | None
    problems: list[str]

    @property
    def passed(self) -> bool:
        return not self.problems


def judge(
    edit: SyclEdit,
    root: Path,
    *,
    execute: bool = True,
    toolchain: SyclToolchain = ICPX,
) -> Outcome:
    """Build *edit*, ask the checker, and run the consumer when declared."""
    root = root.resolve()
    from abiforge.checkers.abicheck import CHECKER, snapshot

    sides = {}
    for side, fields in (("old", edit.old), ("new", edit.new)):
        so = build(root / side, fields, edit.flags, toolchain)
        headers = [so.parent / "api.h"] if edit.headers else []
        sides[side] = snapshot(
            so,
            headers,
            version=side,
            is_cxx=True,
            backend="castxml",
            gcc_options=None,
        )
    result = CHECKER.judge(sides["old"], sides["new"])
    kinds = sorted(k.lower() for k in result.kinds)
    problems = []
    sycl = {k for k in kinds if k.startswith("sycl_")}
    if sycl != edit.expected:
        problems.append(f"SYCL kinds {sorted(sycl)} != {sorted(edit.expected)}")
    if missing := edit.also - set(kinds):
        problems.append(f"missing {sorted(missing)}")
    if "exported_object_alignment_reduced" in kinds:
        problems.append("runtime-header placement noise")
    rank = _ORDER.index(result.verdict) if result.verdict in _ORDER else -1
    if rank < _ORDER.index(edit.verdict_min):
        problems.append(f"verdict {result.verdict} below {edit.verdict_min}")
    if edit.verdict_max and rank > _ORDER.index(edit.verdict_max):
        problems.append(f"verdict {result.verdict} above {edit.verdict_max}")
    ran = None
    if execute and edit.consumer is not None:
        ran = run_consumer(root / "old", root / "new", edit.flags, toolchain)
        if ran != edit.consumer:
            problems.append(f"consumer {ran}, expected {edit.consumer}")
    record(
        toolchain,
        edit.name,
        expected=edit.expected | edit.also,
        kinds=kinds,
        verdict=result.verdict,
        passed=not problems,
    )
    return Outcome(edit.name, result.verdict, kinds, ran, problems)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--select", default="", help="comma-separated edit names")
    parser.add_argument("--no-execute", action="store_true")
    parser.add_argument("--toolchain", default="icpx", help="a DPC++-family toolchain")
    args = parser.parse_args(argv)
    toolchain = next((t for t in selected("dpcpp") if t.name == args.toolchain), None)
    if toolchain is None:
        print(f"{args.toolchain} is not a selected DPC++ toolchain", file=sys.stderr)
        return 64
    if reason := available(toolchain):
        print(reason, file=sys.stderr)
        return 2
    names = [n for n in args.select.split(",") if n] or [e.name for e in EDITS]
    outcomes = [
        judge(
            EDIT_BY_NAME[n],
            args.out / n,
            execute=not args.no_execute,
            toolchain=toolchain,
        )
        for n in names
    ]
    (args.out / "summary.json").write_text(
        json.dumps([o.__dict__ for o in outcomes], indent=1) + "\n"
    )
    for o in outcomes:
        print(
            f"{'PASS' if o.passed else 'FAIL'} {o.name}: {o.verdict} {'; '.join(o.problems)}"
        )
    return 0 if all(o.passed for o in outcomes) else 1


if __name__ == "__main__":
    raise SystemExit(main())
