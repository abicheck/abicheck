"""Check callable alias reports from live headers and frozen snapshots."""

import json
import subprocess

from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.run.single_factors import inspect, run
from tests._abicheck_subprocess import abicheck_command


def assert_callable_alias_reports(
    tmp_path,
    backend,
    expected,
    checked,
    *,
    cc="g++",
    standard="c++17",
    assert_handle_stability=False,
):
    flag = f"-std={standard}"
    libraries = [tmp_path / side / "libaliases.so" for side in ("old", "new")]
    headers = [library.with_name("api.hpp") for library in libraries]
    frozen = []
    for library, header in zip(libraries, headers, strict=True):
        path = library.with_name("snapshot.json")
        save_snapshot(inspect(library, header, backend, [flag]), path)
        frozen.append(path)
    live = [
        *libraries,
        "-H",
        f"old={headers[0]}",
        "-H",
        f"new={headers[1]}",
        "--set",
        f"compile.frontend={backend}",
        "--set",
        f"compile.std={standard}",
    ]
    for index, inputs in enumerate((live, frozen)):
        output = tmp_path / f"composed-changes-{index}.json"
        proc = subprocess.run(
            abicheck_command("compare", *inputs, "-o", f"json={output}"),
            capture_output=True,
            text=True,
            timeout=90,
        )
        assert proc.returncode == 4, proc.stderr
        report_changes = json.loads(output.read_text())["changes"]
        changes = {
            row["symbol"]: row
            for row in report_changes
            if row["kind"] == "typedef_base_changed" and row["symbol"] in checked
        }
        assert set(changes) == expected
        if assert_handle_stability:
            assert not {
                row["symbol"]
                for row in report_changes
                if row["kind"] == "handle_type_changed"
            } & (checked - expected)
        statements = [
            '#include "owners.hpp"',
            'namespace before {\n#include "old/api.hpp"\n}',
            'namespace after {\n#include "new/api.hpp"\n}',
            *(
                f"static_assert(__is_same({side}::{name}, {change[field]}));"
                for name, change in sorted(changes.items())
                for side, field in (("before", "old_value"), ("after", "new_value"))
            ),
        ]
        run(
            [
                cc,
                flag,
                "-pedantic-errors",
                "-fsyntax-only",
                "-x",
                "c++",
                "-",
            ],
            tmp_path,
            "\n".join(statements),
        )
