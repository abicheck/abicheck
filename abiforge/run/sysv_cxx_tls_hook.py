# SPDX-License-Identifier: Apache-2.0
"""Replay required and optional references to one exported C++ TLS hook."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_tls_hook import (
    HOOK,
    PROFILES,
    RELEASED,
    REPRESENTATIVES,
    Profile,
)
from abiforge.run.c_contract_evidence import _compare, _compile_database
from abiforge.run.compiler_option_interactions import dynamic_symbols
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_HEADER = """\
extern thread_local int cpp_tls;
extern "C" int own_tls();
"""

_WEAK = r"""
#include "api.h"
#include <cstdio>

int main() {
    const int first = cpp_tls;
    const int provider = own_tls();
    std::printf("%d %d\n", first, provider);
}
"""

_REQUIRED = r"""
#include "api.h"
#include <cstdio>

extern "C" void required_init() asm("_ZTH7cpp_tls");

int main() {
    required_init();
    const int first = own_tls();
    std::printf("%d\n", first);
}
"""


def _build_provider(
    folder: Path, compiler: str, profile: Profile, *, control: bool = False
) -> dict[str, Any]:
    code = '#include "api.h"\n'
    if profile.dynamic:
        code += (
            "namespace { volatile int seed = 83; }\nthread_local int cpp_tls = seed;\n"
        )
    else:
        code += "thread_local int cpp_tls = 83;\n"
        if profile.exports_hook:
            code += f'extern "C" void compat_init() asm("{HOOK}");\nvoid compat_init() {{}}\n'
    body = (
        "volatile int value = cpp_tls; return value;" if control else "return cpp_tls;"
    )
    code += f'extern "C" int own_tls() {{ {body} }}\n'

    exports = {"cpp_tls", "own_tls"}
    if profile.exports_hook:
        exports.add(HOOK)
    version_script = folder.with_suffix(".map")
    version_script.write_text(
        "{ global: " + "; ".join(sorted(exports)) + "; local: *; };\n",
        encoding="utf-8",
    )
    artifact = _build(
        folder,
        Source(_HEADER, code, is_cxx=True),
        compiler=compiler,
        extra_flags=(f"-Wl,--version-script={version_script}",),
    )
    library = folder / "libpilot.so"
    if actual := dynamic_symbols(library, "--defined-only").keys() ^ exports:
        raise ValueError(f"{folder}: unexpected export difference {actual}")
    with library.open("rb") as stream:
        elf = ELFFile(stream)
        symbols = elf.get_section_by_name(".dynsym")
        if not isinstance(symbols, SymbolTableSection):
            raise ValueError(f"{library}: missing dynamic symbol table")
        [variable] = symbols.get_symbol_by_name("cpp_tls") or []
        section = elf.get_section(variable["st_shndx"]).name
        if section != (".tbss" if profile.dynamic else ".tdata") or (
            variable["st_info"]["type"],
            variable["st_size"],
        ) != ("STT_TLS", 4):
            raise ValueError(f"{library}: unexpected TLS variable {variable.entry}")
        if profile.exports_hook:
            [hook] = symbols.get_symbol_by_name(HOOK) or []
            if (
                hook["st_info"]["type"],
                hook["st_info"]["bind"],
                hook["st_other"]["visibility"],
            ) != ("STT_FUNC", "STB_GLOBAL", "STV_DEFAULT"):
                raise ValueError(
                    f"{library}: malformed initializer export {hook.entry}"
                )
    _compile_database(
        folder,
        "pilot.cpp",
        [compiler, *artifact["flags"], "pilot.cpp", "-o", "libpilot.so"],
    )
    return {**artifact, "exports": sorted(exports), "tls_section": section}


def _required(client: Path, provider: Path, *, exports_hook: bool) -> dict[str, Any]:
    if exports_hook:
        value = observe_frozen_client(client, provider)
        if value != (83,):
            raise ValueError(f"{provider}: strong reference observed {value}")
        return {"exit": 0, "value": value[0]}
    result = subprocess.run(
        [client],
        cwd=provider,
        capture_output=True,
        text=True,
        timeout=10,
        env={**os.environ, "LC_ALL": "C"},
    )
    if (
        result.returncode != 127
        or result.stdout
        or f"undefined symbol: {HOOK}" not in result.stderr
    ):
        raise ValueError(f"{provider}: unexpected loader result {result}")
    return {"exit": result.returncode, "diagnostic": result.stderr.strip()}


def _comparisons(old: Path, candidate: Path, profile: Profile) -> dict[str, Any]:
    l0 = compare_stripped_cxx(
        old,
        candidate,
        candidate,
        headers=False,
        expected=1 if profile.exports_hook else 4,
    )
    status = 0 if profile.exports_hook else 4
    l2 = compare_stripped_cxx(old, candidate, candidate, headers=True, expected=status)
    source = _compare(
        candidate,
        "clang",
        "libpilot.so",
        source=True,
        language="c++",
        operands=(old, candidate),
        expected=status,
    )
    header_kinds = (
        {("exported_not_public", HOOK)}
        if profile.exports_hook
        else {("func_removed_elf_only", HOOK)}
    )
    layers = {}
    for name, report in (("L0", l0), ("L2", l2), ("L4+L5", source)):
        expected = header_kinds
        verdict = "NO_CHANGE" if profile.exports_hook else "BREAKING"
        if name == "L0":
            expected = (
                set()
                if profile.exports_hook
                else header_kinds | {("public_surface_shrank", "<surface>")}
            )
            if profile.exports_hook:
                verdict = "UNCONFIRMED"
        kinds = {(item["kind"], item["symbol"]) for item in report["changes"]}
        if report["verdict"] != verdict or kinds != expected:
            raise ValueError(
                f"{candidate}/{name}: unexpected {report['verdict']}, {kinds}"
            )
        layers[name] = {"verdict": verdict, "diagnostics": report["changes"]}
    return layers


def replay(root: Path, *, compiler: str, compact: bool = False) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = root / "released"
    released = _build_provider(old, compiler, RELEASED)
    required = compile_frozen_client(old, "required", _REQUIRED)
    weak = compile_frozen_client(old, "weak", _WEAK, extra_flags=("-fextern-tls-init",))
    for client in (required, weak):
        client.with_suffix(".cpp").rename(root / f"{client.name}.cpp")
    for client, binding, entry in (
        (required, ["U"], "own_tls"),
        (weak, ["w"], "cpp_tls"),
    ):
        imports = dynamic_symbols(client, "--undefined-only")
        if imports.get(HOOK) != binding or entry not in imports:
            raise ValueError(f"{client}: unexpected frozen imports {imports}")
    if observe_frozen_client(weak, old) != (83, 83):
        raise ValueError(f"{weak}: unexpected released TLS read")
    _required(required, old, exports_hook=True)

    rows = {}
    for profile in REPRESENTATIVES if compact else PROFILES:
        candidate = root / profile.name
        artifact = _build_provider(
            candidate, compiler, profile, control=profile == RELEASED
        )
        if artifact["elf_sha256"] == released["elf_sha256"]:
            raise ValueError(f"{candidate}: compatible control must have distinct code")
        strong = _required(required, candidate, exports_hook=profile.exports_hook)
        observed = observe_frozen_client(weak, candidate)
        if observed != (profile.weak_first_access, 83):
            raise ValueError(f"{candidate}: unexpected weak TLS read {observed}")
        rows[profile.name] = {
            "elf": artifact,
            "required": strong,
            "weak": observed,
            **_comparisons(old, candidate, profile),
        }

    compared = ("required", "weak", "L0", "L2", "L4+L5")
    for profile in PROFILES:
        if profile.name in rows and any(
            rows[profile.name][key] != rows[profile.representative.name][key]
            for key in compared
        ):
            raise ValueError(
                f"{profile.name}: evidence differs from its representative"
            )
    dynamic_missing, constant_missing = (
        rows[profile.name] for profile in REPRESENTATIVES if not profile.exports_hook
    )
    if any(
        dynamic_missing[level] != constant_missing[level]
        for level in ("L0", "L2", "L4+L5")
    ):
        raise ValueError(
            "Static diagnostic text distinguishes the two missing-hook cases"
        )
    return {
        "mode": "compact" if compact else "audit",
        "representatives": {p.name: p.representative.name for p in PROFILES},
        "released": released,
        "required_client_sha256": sha256(required.read_bytes()).hexdigest(),
        "weak_client_sha256": sha256(weak.read_bytes()).hexdigest(),
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--compiler", default="g++", choices=("g++", "clang++"))
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    report = replay(args.build, compiler=args.compiler, compact=args.compact)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
