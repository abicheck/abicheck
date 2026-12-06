"""SYCL findings on libraries built by the real DPC++ compiler (``icpx -fsycl``).

The property-set tests (``test_sycl_kernel_requirements.py``) build the
offload wrapper's layout with a C compiler. These build the same edits as
SYCL source with icpx, so the oracle is the compiler's own output: each edit
must yield its SYCL finding and no SYCL-runtime placement noise. Skipped when
``icpx`` is not on PATH.
"""

from __future__ import annotations

import shutil
import subprocess

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("icpx") is None, reason="needs icpx (DPC++)"),
]

_LIB = r"""
#include <sycl/sycl.hpp>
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
# A kernel a consumer can name: its name type is declared at namespace scope
# (as a public header would); one declared inside a function is local.
_REDUCE = (
    "class sy_reduce;\nvoid reduce(queue &q, float *p) "
    "{ q.single_task<sy_reduce>([=]{ p[0] += 1; }).wait(); }"
)
_ND = {
    "range": "nd_range<1>(n, 32)",
    "item": "nd_item<1>",
    "body": "p[it.get_global_id(0)] = sy_help(1);",
}
_SPEC = {"kh": ", kernel_handler kh"}
_BASE = {
    "globals": "",
    "extra": "SYCL_EXTERNAL float sy_scal(float x) { return x + 1; }",
    "range": "range<1>(n)",
    "item": "id<1>",
    "kh": "",
    "attrs": "",
    "body": "p[it] = sy_help(p[it]);",
    "reduce": _REDUCE,
}
_SC = "constexpr specialization_id<{}> sy_sc{{{}}};"
_GET = "p[it] = kh.get_specialization_constant<sy_sc>();"
_DEPS = ("-fsycl-allow-device-image-dependencies",)

# name: (old fields, new fields, flags of both sides, the SYCL finding)
CASES = {
    "aspect": (
        {},
        {"attrs": "[[sycl::device_has(sycl::aspect::fp64)]]"},
        (),
        "sycl_kernel_aspect_required",
    ),
    "work_group": (
        _ND,
        {**_ND, "attrs": "[[sycl::reqd_work_group_size(32)]]"},
        (),
        "sycl_kernel_launch_size_required",
    ),
    "sub_group": (
        _ND,
        {**_ND, "attrs": "[[sycl::reqd_sub_group_size(16)]]"},
        (),
        "sycl_kernel_launch_size_required",
    ),
    "kernel_removed": (
        {},
        {"reduce": "void reduce(queue &q, float *p) { p[0] += 1; }"},
        (),
        "sycl_kernel_removed",
    ),
    "spec_size": (
        {**_SPEC, "globals": _SC.format("int", 1), "body": _GET},
        {**_SPEC, "globals": _SC.format("long", 1), "body": _GET},
        (),
        "sycl_spec_constant_size_changed",
    ),
    "spec_default": (
        {**_SPEC, "globals": _SC.format("int", 1), "body": _GET},
        {**_SPEC, "globals": _SC.format("int", 5), "body": _GET},
        (),
        "sycl_spec_constant_default_changed",
    ),
    "device_export": ({}, {"extra": ""}, _DEPS, "sycl_device_export_removed"),
}


def _build(path, fields, flags):
    path.mkdir()
    (path / "lib.cpp").write_text(_LIB.format(**{**_BASE, **fields}))
    cmd = ["icpx", "-fsycl", "-fPIC", "-shared", *flags, "lib.cpp", "-o", "libsy.so"]
    done = subprocess.run(cmd, cwd=path, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-2000:]
    return path / "libsy.so"


def _kinds(tmp_path, old, new, flags=()):
    from abicheck.checker import compare
    from abicheck.dumper import dump

    snaps = [
        dump(_build(tmp_path / side, fields, flags), [])
        for side, fields in (("old", old), ("new", new))
    ]
    return {c.kind.value for c in compare(*snaps).changes}


@pytest.mark.parametrize("case", sorted(CASES))
def test_edit_yields_its_sycl_finding(tmp_path, case):
    old, new, flags, kind = CASES[case]
    kinds = _kinds(tmp_path, old, new, flags)
    assert {k for k in kinds if k.startswith("sycl_")} == {kind}
    # The runtime headers' per-kernel objects move with every kernel edit.
    assert "exported_object_alignment_reduced" not in kinds


def test_unnamed_lambda_kernel_rename_is_not_a_removal(tmp_path):
    """A host signature change renames the unnamed-lambda kernel inside it;
    the host finding stands, no kernel a consumer could name was lost."""
    old = {
        "reduce": "void reduce(queue &q, float *p) { q.single_task([=]{ p[0] += 1; }).wait(); }"
    }
    new = {
        "reduce": "void reduce(queue &q, double *p) { q.single_task([=]{ p[0] += 1; }).wait(); }"
    }
    kinds = _kinds(tmp_path, old, new)
    assert "sycl_kernel_removed" not in kinds
    assert kinds & {"func_removed", "func_params_changed"}


def test_double_capture_requires_fp64(tmp_path):
    """A kernel that starts computing in double now needs the fp64 aspect."""
    old = {"body": "p[it] = p[it] * 2.0f;"}
    new = {"body": "p[it] = (float)(p[it] / 3.0);"}
    kinds = _kinds(tmp_path, old, new)
    assert {k for k in kinds if k.startswith("sycl_")} == {
        "sycl_kernel_aspect_required"
    }


def test_kernel_named_inside_a_function_is_not_consumer_visible(tmp_path):
    """``single_task<class K>`` inside a function declares a local K."""
    local = "void reduce(queue &q, float *p) { q.single_task<class sy_local>([=]{ p[0] += 1; }).wait(); }"
    kinds = _kinds(
        tmp_path,
        {"reduce": local},
        {"reduce": "void reduce(queue &q, float *p) { p[0] += 1; }"},
    )
    assert "sycl_kernel_removed" not in kinds


def test_static_device_code_exports_nothing(tmp_path):
    """Without dynamic device linking no image exports, so nothing is decided."""
    kinds = _kinds(tmp_path, {}, {"extra": ""})
    assert not {k for k in kinds if k.startswith("sycl_")}


def test_unchanged_rebuild_is_clean(tmp_path):
    kinds = _kinds(tmp_path, {}, {})
    assert not {k for k in kinds if k.startswith("sycl_")}


def test_device_global_size_change(tmp_path):
    """A ``device_global`` whose element type widens changes its device size."""
    dg = "namespace sycl_ext = sycl::ext::oneapi::experimental;\nsycl_ext::device_global<{}> sy_dg;"
    body = "p[it] = sy_dg;"
    kinds = _kinds(
        tmp_path,
        {"globals": dg.format("int"), "body": body},
        {"globals": dg.format("long"), "body": body},
    )
    assert "sycl_device_global_size_changed" in kinds
    assert "exported_object_alignment_reduced" not in kinds


_QUEUE = "namespace sycl { inline namespace _V1 { class queue; } }\n"
_ENTRY = ("compute", "train")


def _overload_lib(path, with_queue):
    path.mkdir()
    head, src = _QUEUE, '#include <sycl/sycl.hpp>\n#include "api.h"\n'
    for name in _ENTRY:
        head += f"void {name}(float *p, unsigned long n);\n"
        src += f"void {name}(float *p, unsigned long n) {{ p[0] += n; }}\n"
        if with_queue:
            head += f"void {name}(sycl::queue &q, float *p, unsigned long n);\n"
            src += (
                f"void {name}(sycl::queue &q, float *p, unsigned long n) "
                "{ q.single_task([=]{ p[0] += n; }).wait(); }\n"
            )
    (path / "api.h").write_text(head)
    (path / "lib.cpp").write_text(src)
    cmd = ["icpx", "-fsycl", "-fPIC", "-shared", "lib.cpp", "-o", "libsy.so"]
    done = subprocess.run(cmd, cwd=path, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-2000:]
    return path


@pytest.mark.parametrize("withdrawn", [True, False])
def test_queue_overload_family_withdrawn(tmp_path, withdrawn):
    """A DPC++-disabled build drops every ``sycl::queue&`` overload while the
    host overloads stay: one grouped finding, not per-symbol removals."""
    from abicheck.checker import compare
    from abicheck.dumper import dump

    sides = [
        _overload_lib(tmp_path / "old", True),
        _overload_lib(tmp_path / "new", not withdrawn),
    ]
    snaps = [dump(p / "libsy.so", [p / "api.h"]) for p in sides]
    kinds = {c.kind.value for c in compare(*snaps).changes}
    assert ("sycl_overload_set_removed" in kinds) is withdrawn
    if withdrawn:
        assert "func_removed" not in kinds
