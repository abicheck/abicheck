# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import pytest

from abiforge.run.reduce_failure import Failure, reduce


@pytest.mark.parametrize(
    "rule",
    [
        "type_field_offset_changed",
        "param_pointer_level_changed",
        "member_transport",
        "struct_return",
    ],
)
def test_preserves_cause_and_restarts_over_axes(tmp_path, rule):
    wanted = Failure("report", rule, "target", ("64",), ("32",))

    def replay(axes, work):
        assert not list(work.iterdir())
        (work / "source").write_text(repr(axes))
        if "target" not in axes["decls"]:
            return Failure("report", rule, "sibling", ("64",), ("32",))
        if "move" not in axes["edits"] or "headers" not in axes["evidence"]:
            return None
        if axes["flags"] and "extra" not in axes["decls"]:
            return None
        return wanted

    axes = dict(
        decls=("extra", "target"),
        edits=("move", "noise"),
        evidence=("headers", "dwarf"),
        flags=("O2",),
    )
    result = reduce(axes, replay, tmp_path / "out")
    assert result.single_deletion_minimal
    assert result.axes == dict(
        decls=("target",), edits=("move",), evidence=("headers",), flags=()
    )
    assert result.cause == wanted
    assert (tmp_path / "out" / "witness" / "source").is_file()
    assert not reduce(axes, replay, tmp_path / "limited", 0).single_deletion_minimal


def test_nonreproducible_failure_is_not_published(tmp_path):
    answers = iter([Failure("policy", "kind", "entity", (), ()), None])
    with pytest.raises(ValueError, match="isolation"):
        reduce({}, lambda *_: next(answers), tmp_path / "out")
    assert not (tmp_path / "out" / "reduction.json").exists()


def test_command_reduces_from_json_in_isolation(tmp_path):
    import json
    import subprocess
    import sys

    observer = tmp_path / "trial.py"
    observer.write_text("""import sys,json
from pathlib import Path
work=Path(sys.argv[1])
items=json.loads((work/'axes.json').read_text())['declarations']
failure=dict(phase='report',rule='type_field_offset_changed',owner='R',expected=['32->64'],observed=[]) if 'R' in items else None
(work/'failure.json').write_text(json.dumps(failure))
""")
    path = tmp_path / "axes.json"
    path.write_text(json.dumps(dict(declarations=["sibling", "R", "other"])))
    output = tmp_path / "output"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "abiforge.run.reduce_failure",
            str(output),
            str(path),
            sys.executable,
            str(observer),
        ],
        check=True,
    )
    report = json.loads((output / "reduction.json").read_bytes())
    assert report["axes"] == {"declarations": ["R"]}
    assert report["cause"] == json.loads(
        (output / "witness" / "failure.json").read_bytes()
    )
    assert report["single_deletion_minimal"]
