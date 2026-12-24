# SPDX-License-Identifier: Apache-2.0
"""A frozen client's two selectors isolate each hidden C protocol edit."""

from __future__ import annotations

import hashlib
import platform
import shutil
from pathlib import Path

import pytest

from abiforge.run.c_hidden_clients import PARAMETERS, build_family
from abiforge.run.c_hidden_contracts import _compare, _dump, _rows

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        platform.system() != "Linux"
        or platform.machine() != "x86_64"
        or platform.libc_ver()[0] != "glibc",
        reason="requires the Linux SysV AMD64 machine caller and glibc loader",
    ),
    pytest.mark.skipif(
        not all(shutil.which(t) for t in ("gcc", "nm", "readelf")),
        reason="requires GCC and GNU binutils",
    ),
]


@pytest.mark.parametrize("family", sorted(PARAMETERS))
def test_one_frozen_client_distinguishes_the_four_protocols_and_a_rename(
    tmp_path: Path, family: str
) -> None:
    root = tmp_path / family
    builds = build_family(root, family)
    digest = hashlib.sha256((root / "client").read_bytes()).hexdigest()
    assert {b["client_sha256"] for b in builds.values()} == {digest}
    assert {
        name: [v["exit"] for v in b["observations"]] for name, b in builds.items()
    } == {
        "old": [17, 17],
        "control": [17, 17],
        "hidden": [17, 29],
        "hidden0": [29, 17],
        "hidden_both": [29, 29],
        "visible": [127, 127],
    }
    for name, b in builds.items():
        assert (b["public"] == builds["old"]["public"]) == (name != "visible")
        assert b["public"]["exports"] == [
            "replacement" if name == "visible" else "entry"
        ]
        assert {v["outcome"] for v in b["observations"]} == {
            "missing_symbol" if name == "visible" else "returned"
        }
    # Exit 127 by itself would be ambiguous. A program returning that value
    # cannot supply the missing-symbol observation in the formal model.
    builds["visible"]["observations"][0]["outcome"] = "returned"
    with pytest.raises(ValueError, match="visible/0"):
        _rows(family, "visible", builds["old"], builds["visible"], {})


@pytest.mark.skipif(shutil.which("castxml") is None, reason="requires CastXML")
def test_hidden_payload_is_unverified_for_stored_and_live_headers(
    tmp_path: Path,
) -> None:
    root = tmp_path / "payload"
    builds = build_family(root, "payload")
    for name in ("old", "hidden"):
        _dump(root / name, "castxml")
    report = _compare(root, "payload", "hidden", "castxml", builds)
    assert report["verdict"] == "NO_CHANGE"
    assert report["exit_code"] == 0
    assert len(report["scope"]) == 1
    assert "C void pointer payloads unverified" in report["scope"][0]
    assert "entry" in report["scope"][0]
    rows = _rows("payload", "hidden", builds["old"], builds["hidden"], report)
    assert [(r["selector"], r["before"], r["after"]) for r in rows] == [
        (0, 17, 17),
        (1, 17, 29),
    ]


@pytest.mark.skipif(shutil.which("castxml") is None, reason="requires CastXML")
@pytest.mark.parametrize("family", ["callback", "capacity", "lifecycle"])
def test_a_typed_prototype_hides_its_promise_from_the_report(
    tmp_path: Path, family: str
) -> None:
    """The client breaks and the report stays clean. Only a void pointer is noted."""
    root = tmp_path / family
    builds = build_family(root, family)
    for name in ("old", "hidden_both"):
        _dump(root / name, "castxml")
    report = _compare(root, family, "hidden_both", "castxml", builds)
    assert (report["verdict"], report["exit_code"]) == ("NO_CHANGE", 0)
    assert bool(report["scope"]) is (family == "callback")
    rows = _rows(family, "hidden_both", builds["old"], builds["hidden_both"], report)
    assert [r["after"] for r in rows] == [29, 29]
