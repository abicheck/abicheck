"""A forwarding explicit-object lambda has a distinct persisted call form."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from abicheck.serialization import load_snapshot, save_snapshot
from abiforge.model.lambda_deduced_object import ALIAS, DECLARATION_FORMS, KINDS, header
from abiforge.run.lambda_deduced_object import build
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import inspect
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_deduced_lambda_form_survives_saved_compare(
    tmp_path: Path, backend: str
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires Linux x86-64 and the header frontend")
    # Clang 18 accepts the syntax but gives the specialized call operator
    # a member-pointer type. Use the same compiler as the formal witnesses
    # when the versioned driver is available.
    compiler = shutil.which("clang++-19") or "clang++"
    result = subprocess.run(
        [
            compiler,
            "-std=c++23",
            "-pedantic-errors",
            "-fsyntax-only",
            "-x",
            "c++",
            "-",
        ],
        input=(
            "#include <type_traits>\n"
            "struct Receiver {};\n"
            "using Callback = decltype([](this auto&&, int n) { return n; });\n"
            "static_assert(std::is_same_v<decltype("
            "&Callback::operator()<Receiver&>), int (*)(Receiver&, int)>);\n"
        ),
        text=True,
        capture_output=True,
        timeout=15,
    )
    if result.returncode:
        pytest.skip(
            "requires a compiler that produces plain pointers for explicit-object lambda specializations"
        )

    paths = {}
    for label, state in (
        ("concrete", (False, False)),
        ("placeholder", (True, False)),
        ("named", (True, True)),
    ):
        snapshot, _ = build(tmp_path / label, compiler, "-std=c++23", backend, state)
        paths[label] = tmp_path / f"{label}.json"
        save_snapshot(snapshot, paths[label])
        restored = load_snapshot(paths[label])
        assert restored.lambda_call_kinds == {
            ALIAS: KINDS[state[0]],
            "unchanged::Callback": "member",
        }
        assert restored.lambda_call_static == {"unchanged::Callback": False}
        if label == "placeholder":
            paths["older"] = tmp_path / "older.json"
            old = replace(snapshot, lambda_call_kinds={"unchanged::Callback": "member"})
            save_snapshot(old, paths["older"])

    instantiation = (
        "\nusing Address = decltype(&api::Callback::operator()<api::Receiver&>);\n"
    )
    api, library = build_release(
        tmp_path / "instantiated",
        compiler,
        "-std=c++23",
        header((True, False)) + instantiation,
    )
    assert inspect(library, api, backend, ["-std=c++23"]).lambda_call_kinds == {
        ALIAS: KINDS[1],
        "unchanged::Callback": "member",
    }

    report = tmp_path / "report.json"
    for before, after, expected in (
        ("concrete", "placeholder", [DECLARATION_FORMS]),
        ("placeholder", "concrete", [DECLARATION_FORMS[::-1]]),
        ("concrete", "named", [DECLARATION_FORMS]),
        ("placeholder", "named", []),
        ("older", "concrete", []),
    ):
        result = subprocess.run(
            abicheck_command(
                "compare", paths[before], paths[after], "-o", f"json={report}"
            ),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode in ({2, 4} if expected else {0, 2, 4}), result.stderr
        changes = json.loads(report.read_text())["changes"]
        assert [
            (f["old_value"], f["new_value"])
            for f in changes
            if f["kind"] == "typedef_base_changed"
            and f.get("old_value") in DECLARATION_FORMS
            and f["symbol"] == "Callback"
            and ALIAS in f["description"]
        ] == expected
