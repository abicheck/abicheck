# SPDX-License-Identifier: Apache-2.0
"""``compare --no-baseline`` on a live library applies the ``scope:`` rules.

The audit built the candidate's ``InputSpec`` without the project's ownership
request, so ``scope.dependencies`` and ``scope.private_headers`` reached the
two-sided ``compare`` and ``dump`` but not the audit of the same library, which
then reported another library's headers as this library's missing exports.

The oracle is written out per case: which declared-but-not-exported functions
belong to this library is a fact of the fixture, not of any abicheck helper.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from abicheck.cli import main

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        shutil.which("gcc") is None or shutil.which("castxml") is None,
        reason="needs gcc and castxml",
    ),
]

#: Every function declared in a header and defined nowhere.
_UNEXPORTED = {"own_missing", "dep_call", "priv_call"}


@pytest.fixture(scope="module")
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("own")
    (root / "include/third").mkdir(parents=True)
    (root / "include/internal").mkdir()
    (root / "include/own.h").write_text(
        '#include "third/dep.h"\n#include "internal/priv.h"\n'
        "int own(int value);\nint own_missing(int value);\n"
    )
    (root / "include/third/dep.h").write_text("int dep_call(int value);\n")
    (root / "include/internal/priv.h").write_text("int priv_call(int value);\n")
    (root / "own.c").write_text("int own(int v) { return v; }\n")
    lib = root / "libown.so"
    subprocess.run(
        ["gcc", "-shared", "-fPIC", "-g", "-o", str(lib), str(root / "own.c")],
        check=True,
    )
    (root / "set").mkdir()
    shutil.copy(lib, root / "set/libown.so")
    return root


def _audit(
    root: Path, scope: dict[str, object], candidate: Path, *extra: str
) -> set[str]:
    cfg = root / ".abicheck.yml"
    cfg.write_text(
        yaml.safe_dump({"version": 1, "compile": {"lang": "c"}, "scope": scope})
    )
    out = root / "report.json"
    out.unlink(missing_ok=True)
    result = CliRunner().invoke(
        main,
        [
            "compare",
            "--no-baseline",
            str(candidate),
            "--config",
            str(cfg),
            *extra,
            "-o",
            f"json={out}",
        ],
    )
    assert out.exists(), result.output
    text = json.dumps(
        [
            f
            for f in _findings(json.loads(out.read_text()))
            if f.get("kind") == "public_not_exported"
        ]
    )
    return {name for name in _UNEXPORTED if name in text}


def _findings(doc: object) -> list[dict[str, object]]:
    """Every finding object anywhere in *doc* (scalar and set reports nest
    them differently)."""
    if isinstance(doc, dict):
        own = [doc] if "kind" in doc else []
        return own + [f for v in doc.values() for f in _findings(v)]
    if isinstance(doc, list):
        return [f for v in doc for f in _findings(v)]
    return []


_THIRD = {"dependencies": [{"name": "third", "header_roots": ["include/third"]}]}
_PRIVATE = {"private_headers": ["include/internal/**"]}


@pytest.mark.parametrize("candidate", ["libown.so", "set"])
@pytest.mark.parametrize(
    ("scope", "expected"),
    [
        # Control: with no rule nothing is excused.
        pytest.param({}, _UNEXPORTED, id="no-rule"),
        pytest.param(_THIRD, {"own_missing", "priv_call"}, id="dependency"),
        pytest.param(_PRIVATE, {"own_missing", "dep_call"}, id="private-header"),
        pytest.param({**_THIRD, **_PRIVATE}, {"own_missing"}, id="both"),
        # Control: a rule naming some other root excuses nothing.
        pytest.param(
            {"dependencies": [{"name": "x", "header_roots": ["vendor/x"]}]},
            _UNEXPORTED,
            id="rule-for-another-root",
        ),
    ],
)
def test_live_audit_attributes_headers_to_their_owner(
    project: Path, scope: dict[str, object], expected: set[str], candidate: str
) -> None:
    headers = ("-H", str(project / "include"))
    assert _audit(project, scope, project / candidate, *headers) == expected


def test_public_header_dirs_draw_the_boundary_of_a_live_audit(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``scope.public_header_dirs`` reaches the audit: a parsed ``-H`` *file*
    names no root, so only the config says ``include/`` is public."""
    monkeypatch.chdir(project)
    own = project / "include/own.h"
    scope = {**_THIRD, "public_header_dirs": ["include"]}
    assert _audit(project, scope, project / "libown.so", "-H", str(own)) == {
        "own_missing",
        "priv_call",
    }
