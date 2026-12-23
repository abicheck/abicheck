# SPDX-License-Identifier: Apache-2.0
"""Old machine clients for two selector-indexed C protocols on SysV AMD64."""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.run.linux_calibration import _build

# The client supplies two initialized words. Both interpretations stay inside
# the object, and memcpy requires neither type punning nor aligned accesses.
_PAYLOAD_CLIENT = """\
#include "api.h"
int main(int argc, char **argv) {
    const unsigned words[2] = {17, 29};
    return entry((unsigned)(argc - 1), &words);
}
"""
# This is a machine caller, never a mismatched C va_arg invocation. EDI carries
# the selector. A double travels in XMM0, an integer in ESI. AL bounds the
# number of vector registers used. The eager GOT call preserves both banks.
_VARIADIC_CLIENT = r"""#include "api.h"
int observe(unsigned key);
__asm__(
    ".text\n"
    ".globl observe\n"
    "observe:\n"
    "subq $8,%rsp\n"
    "mov $29,%esi\n"
    "mov $17,%edx\n"
    "cvtsi2sd %edx,%xmm0\n"
    "mov $1,%eax\n"
    "call *entry@GOTPCREL(%rip)\n"
    "addq $8,%rsp\n"
    "ret\n"
);
int main(int argc, char **argv) {
    return observe((unsigned)(argc - 1));
}
"""
_CLIENTS = {"payload": _PAYLOAD_CLIENT, "variadic": _VARIADIC_CLIENT}
_SELECTOR = {
    "old": "0",
    "control": "0",
    "hidden": "key == 1",
    "hidden0": "key == 0",
    "hidden_both": "key <= 1",
    "visible": "0",
}


def _provider(family: str, variant: str) -> Source:
    symbol = "replacement" if variant == "visible" else "entry"
    selected = _SELECTOR[variant]
    # The rewrite deliberately changes executable code while preserving all
    # protocol choices. Every other edit keeps the baseline qualifier.
    qualifier = "volatile " if variant == "control" else ""
    if family == "payload":
        tail = "const void *payload"
        implementation = f"""
    _Static_assert(sizeof(unsigned) == 4, "requires 32-bit unsigned");
    const unsigned char *bytes = payload;
    unsigned word;
    memcpy(&word, bytes + (({selected}) ? 4 : 0), sizeof word);
    {qualifier}int result = (int)word;
"""
    elif family == "variadic":
        tail = "..."
        implementation = f"""
    va_list args;
    va_start(args, key);
    {qualifier}int result = ({selected}) ? va_arg(args, int) : (int)va_arg(args, double);
    va_end(args);
"""
    else:
        raise ValueError(f"unknown family: {family}")
    prototype = f"int {symbol}(unsigned key, {tail})"
    return Source(
        prototype + ";\n",
        '#include "api.h"\n#include <string.h>\n#include <stdarg.h>\n'
        f"{prototype} {{{implementation}    return result;\n}}\n",
    )


def _public(folder: Path) -> dict[str, list[str]]:
    """Project to declarations and dynamic function names, never code bytes."""
    table = subprocess.check_output(
        ["nm", "-D", "--defined-only", "-P", folder / "libpilot.so"],
        text=True,
        timeout=10,
    )
    exports = [line.split()[0] for line in table.splitlines() if line.split()[1] == "T"]
    declarations = (folder / "api.h").read_text().splitlines()
    if (
        len(exports) != 1
        or len(declarations) != 1
        or not declarations[0].startswith(f"int {exports[0]}(")
    ):
        raise ValueError(
            f"{folder}: header and exports disagree: {declarations}, {table}"
        )
    return {"declarations": declarations, "exports": exports}


def _observe(client: Path, folder: Path, selector: int) -> dict[str, Any]:
    # Link against ./libpilot.so and change cwd for each replacement. A slash
    # in DT_NEEDED directs the loader to this specific relative pathname.
    proc = subprocess.run(
        [client, *(["one"] if selector else [])],
        cwd=folder,
        env={**os.environ, "LC_ALL": "C", "LD_BIND_NOW": "1"},
        text=True,
        capture_output=True,
        timeout=10,
    )
    missing = proc.returncode == 127 and "undefined symbol: entry" in proc.stderr
    if not missing and proc.returncode not in (17, 29):
        raise ValueError(f"{folder}: client exit {proc.returncode}: {proc.stderr}")
    return {
        "exit": proc.returncode,
        "outcome": "missing_symbol" if missing else "returned",
    }


def build_family(root: Path, family: str) -> dict[str, Any]:
    """Link one client against the old library, then run it unchanged."""
    root = root.resolve()
    root.mkdir()
    client = root / "client"
    builds = {}
    for variant in _SELECTOR:
        folder = root / variant
        build = _build(folder, _provider(family, variant))
        build["public"] = _public(folder)
        if variant == "old":
            (folder / "client.c").write_text(_CLIENTS[family])
            subprocess.run(
                [
                    "gcc",
                    "-O2",
                    "-g0",
                    "-std=c17",
                    "client.c",
                    "./libpilot.so",
                    "-o",
                    client,
                ],
                cwd=folder,
                check=True,
                timeout=30,
            )
        build["client_sha256"] = hashlib.sha256(client.read_bytes()).hexdigest()
        build["observations"] = [_observe(client, folder, key) for key in (0, 1)]
        builds[variant] = build
    if len({b["client_sha256"] for b in builds.values()}) != 1:
        raise ValueError(f"{family}: client changed during replay")
    if len({b["elf_sha256"] for b in builds.values()}) != len(builds):
        raise ValueError(f"{family}: duplicate binaries in the campaign")
    return builds
