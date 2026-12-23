# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest

from abiforge.run import bridge_text

_ROWS = [
    dict(id=0, trim="", utf16=""),
    dict(id=1, trim="ff", utf16=None),
    dict(id=2, trim="0b00f09f8c8d", utf16="0b0000003cd80ddf"),
]
_OUTPUT = """0 trim []
0 trim_str []
1 trim [255]
2 trim [11, 0, 240, 159, 140, 141]
2 trim_str [11, 0, 240, 159, 140, 141]
"""


def test_text_bytes_and_utf16_surrogate_pair() -> None:
    assert bridge_text.compare(_ROWS, _OUTPUT) == []
    wrong = _OUTPUT.replace("trim_str [11, ", "trim_str [")
    assert bridge_text.compare(_ROWS, wrong) == [
        dict(id=2, operation="trim_str", expected="0b00f09f8c8d", observed="00f09f8c8d")
    ]


@pytest.mark.parametrize(
    "replacement",
    [
        "",
        "1 trim_str []",
        "0 trim []",
        "2 trim [255]",
        "1 trim [true]",
        "1 trim [-1]",
        "1 trim [256]",
        "1 trim [1.0]",
        "1 trim 255",
        "1 trim [",
        "1 trim [255]\n1 trim_str []",
    ],
)
def test_rejects_invalid_observations(replacement: str) -> None:
    with pytest.raises(ValueError):
        bridge_text.compare(
            _ROWS,
            _OUTPUT.replace(
                "1 trim [255]\n", replacement + "\n" if replacement else ""
            ),
        )


def test_stages_only_pinned_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / ".bazelversion").write_text("9.3.1")
    src = tmp_path / "src"
    src.mkdir()
    (src / "lib.rt").write_bytes(b"pub mod text;")
    with pytest.raises(ValueError, match="v0.2.0"):
        bridge_text.prepare(tmp_path / "bad", tmp_path, tmp_path, [])
    monkeypatch.setattr(
        bridge_text,
        "_SOURCES",
        {"lib.rt": hashlib.sha256(b"pub mod text;").hexdigest()},
    )
    (src / "ignored.rt").write_text("ignored")
    out = tmp_path / "generated"
    bridge_text.prepare(out, tmp_path, tmp_path, [dict(id=42, hex="00225cff")])
    assert not (out / "bridge/src/ignored.rt").exists()
    assert r'probe(42, b"\x00\x22\x5c\xff");' in (out / "src/main.rt").read_text()


@pytest.mark.skipif(
    not (os.getenv("RATTLE_ROOT") and os.getenv("RATTLE_BRIDGE_ROOT")),
    reason="requires a built Rattle checkout and rattle-bridge v0.2.0",
)
def test_real_bridge(tmp_path: Path) -> None:
    out = tmp_path / "run"
    result = bridge_text.run(
        out, Path(os.environ["RATTLE_ROOT"]), Path(os.environ["RATTLE_BRIDGE_ROOT"])
    )
    assert result == json.loads((out / "summary.json").read_text())
    assert result["cases"] == 273
    assert result["trim_str_cases"] == 140
    assert result["errors"] == {"node": [], "bridge_text": []}


def test_run_keeps_control_and_candidate_failures_separate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    out = tmp_path / "trial"

    def control(path: Path) -> dict:
        path.mkdir()
        (path / "expected.json").write_text(json.dumps(_ROWS))
        return {"cases": 3, "errors": {"node": [{"id": 2}]}}

    monkeypatch.setattr(
        bridge_text, "prepare", Mock(side_effect=lambda *args: out.mkdir())
    )
    monkeypatch.setattr(bridge_text.bridge_values, "run", control)
    fake = Mock()
    fake.check_output.return_value = _OUTPUT.replace("[255]", "[0]")
    monkeypatch.setattr(bridge_text, "subprocess", fake)
    report = bridge_text.run(out, tmp_path, tmp_path)
    fake.run.assert_called_once_with(
        ["bazel", "build", "//:client"], cwd=out, check=True
    )
    assert fake.check_output.call_args.args[0] == [out / "bazel-bin/client"]
    assert report["errors"] == {
        "node": [{"id": 2}],
        "bridge_text": [dict(id=1, operation="trim", expected="ff", observed="00")],
    }
    assert report["trim_str_cases"] == 2
    assert json.loads((out / "summary.json").read_text()) == report
