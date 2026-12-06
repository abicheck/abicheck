"""A specialization's debug layout reaches a header-scoped comparison exactly
when a public header *defines* its class template.

castxml records an implicitly instantiated specialization incomplete and the
clang backend records only the template pattern, so neither joined the DWARF
record that carries the layout: a field added to ``Hold`` inside a public
``Box<double>`` read ``NO_CHANGE`` (castxml) / ``COMPATIBLE`` (clang) while the
binary-only compare read ``BREAKING``. A template the headers only declare
(``template <class T> struct P;``) keeps its specializations out: callers
never see their fields.

Unit half: the template-of-a-specialization reading and both scoping
predicates over a small exhaustive name domain. Integration half: real g++
libraries through the public CLI on both backends, live and stored.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from abicheck.compare.debug_type_scope import _defined_specializations
from abicheck.model.specialization_spelling import specialized_template
from abicheck.workflows.dump.dependency_retention import (
    public_template_specializations,
)
from tests._abicheck_subprocess import abicheck_command, abicheck_env

# -- Unit ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "template"),
    [
        ("Box<double, Hold<double> >", "Box"),
        ("Box<double, Hold<double>>", "Box"),
        ("ns::Box<int>", "ns::Box"),
        ("ns::Box<long int>", "ns::Box"),
        ("ns::Box<int>::Inner", None),  # a member of a specialization
        ("ns::Box", None),
        ("Hold", None),
        ("operator<", None),
    ],
)
def test_specialized_template(name: str, template: str | None) -> None:
    assert specialized_template(name) == template


_DEBUG = [
    "Box<double, Hold<double> >",
    "ns::Box<int>",
    "other::Box<int>",
    "Box<int>::Inner",
    "Plain",
]


@pytest.mark.parametrize(
    ("templates", "kept"),
    [
        ({"Box"}, {"Box<double, Hold<double> >"}),
        # the template is matched by its exact qualified spelling: ns::Box
        # never admits other::Box or the global Box
        ({"ns::Box"}, {"ns::Box<int>"}),
        ({"Box", "ns::Box"}, {"Box<double, Hold<double> >", "ns::Box<int>"}),
        (set(), set()),
    ],
)
def test_dump_keeps_specializations_of_public_templates(
    templates: set[str], kept: set[str]
) -> None:
    assert public_template_specializations(_DEBUG, templates) == kept


def _snap(defined: dict[str, bool] | None, structs: list[str]):
    return SimpleNamespace(
        class_template_defined=defined,
        declarations=SimpleNamespace(
            debug_layout=SimpleNamespace(structs=dict.fromkeys(structs))
        ),
    )


@pytest.mark.parametrize(
    ("old_defined", "new_defined", "expected"),
    [
        ({"Box": True}, {"Box": True}, {"Box<double, Hold<double> >"}),
        # either side's definition admits the specialization on both sides
        ({"Box": True}, {}, {"Box<double, Hold<double> >"}),
        (None, {"Box": True}, {"Box<double, Hold<double> >"}),
        # declared only, or not modelled: nothing admitted on this evidence
        ({}, {}, set()),
        (None, None, set()),
    ],
)
def test_compare_admits_only_defined_templates(
    old_defined: dict[str, bool] | None,
    new_defined: dict[str, bool] | None,
    expected: set[str],
) -> None:
    old = _snap(old_defined, ["Box<double, Hold<double> >", "Plain"])
    new = _snap(new_defined, ["Box<double, Hold<double> >", "Plain"])
    assert _defined_specializations(old, new) == expected  # type: ignore[arg-type]


# -- Integration -------------------------------------------------------------

_DEFINED = (
    "#pragma once\n"
    "template <class T> struct Hold {{ T v; {extra} }};\n"
    "template <class T, class U = Hold<T>> struct Box {{ T a; U b; }};\n"
    "void use(Box<double>);\n",
    '#include "api.hpp"\nvoid use(Box<double> b) {{ (void)b; }}\n',
)
_DECLARED_ONLY = (
    "#pragma once\ntemplate <class T> struct P;\nvoid use(P<int>*);\n",
    '#include "api.hpp"\n'
    "template <class T> struct P {{ T v; {extra} }};\n"
    "void use(P<int>* p) {{ p->v = 1; }}\n",
)


def _require(*tools: str) -> None:
    for tool in tools:
        if shutil.which(tool) is None:
            pytest.skip(f"{tool} not installed")


def _run(*args: object) -> None:
    run = subprocess.run(
        abicheck_command(*args),
        capture_output=True,
        text=True,
        env=abicheck_env(),
        check=False,
    )
    assert run.returncode in (0, 1, 2, 4), run.stderr


def _build(tmp: Path, sources: tuple[str, str]) -> list[tuple[Path, Path]]:
    header, source = sources
    sides = []
    for tag, extra in (("v1", ""), ("v2", "int extra;")):
        d = tmp / tag
        d.mkdir()
        (d / "api.hpp").write_text(header.format(extra=extra), encoding="utf-8")
        (d / "api.cpp").write_text(source.format(extra=extra), encoding="utf-8")
        lib = d / "lib.so"
        subprocess.run(
            ["g++", "-g", "-shared", "-fPIC", str(d / "api.cpp"), "-o", str(lib)],
            check=True,
        )
        sides.append((lib, d / "api.hpp"))
    return sides


def _verdicts(tmp: Path, sources: tuple[str, str], frontend: str) -> list[str]:
    (old, old_h), (new, new_h) = _build(tmp, sources)
    cfg = tmp / "cfg.yml"
    cfg.write_text(f"compile:\n  frontend: {frontend}\n  lang: c++\n", "utf-8")
    live = tmp / "live.json"
    _run(
        "compare",
        old,
        new,
        "--header",
        f"old={old_h}",
        "--header",
        f"new={new_h}",
        "--config",
        cfg,
        "-o",
        f"json={live}",
    )
    snaps = []
    for lib, hdr in ((old, old_h), (new, new_h)):
        snap = lib.with_suffix(".json")
        _run("dump", lib, "-H", hdr, "--config", cfg, "-o", snap)
        snaps.append(snap)
    stored = tmp / "stored.json"
    _run("compare", *snaps, "-o", f"json={stored}")
    return [
        json.loads(p.read_text(encoding="utf-8"))["verdict"] for p in (live, stored)
    ]


@pytest.mark.integration
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="ELF fixture")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_a_field_added_inside_a_public_specialization_breaks(
    tmp_path: Path, frontend: str
) -> None:
    _require("g++", frontend)
    assert _verdicts(tmp_path, _DEFINED, frontend) == ["BREAKING", "BREAKING"]


@pytest.mark.integration
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="ELF fixture")
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
def test_a_declared_only_template_keeps_its_layout_private(
    tmp_path: Path, frontend: str
) -> None:
    _require("g++", frontend)
    assert _verdicts(tmp_path, _DECLARED_ONLY, frontend) == [
        "NO_CHANGE",
        "NO_CHANGE",
    ]
