# SPDX-License-Identifier: Apache-2.0
"""One glibc-loaded DSO can satisfy distinct DT_NEEDED version requirements."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from abiforge.checkers.abicheck_readers import dependency_witness

_PROVIDERS = (
    ("libeast.so", "east", "EAST_1", 8),
    ("libwest.so", "west", "WEST_1", 9),
)


def build_needed_aliases(
    folder: Path, variant: str, cc: str, *, weak_interposition: bool = False
) -> tuple[str, dict[str, object]]:
    (folder / "api.h").write_text("int entry(void);\n")
    compiler = [cc, "-shared", "-fPIC", "-s"]

    def link(source: str, target: str, options: list[str]) -> None:
        subprocess.run(
            [*compiler, source, *options, "-o", target], cwd=folder, check=True
        )

    def provider(lib: str, rows: tuple[tuple[str, str, str, int], ...]) -> None:
        (folder / "provider.c").write_text(
            "".join(
                f"int {symbol}(void) {{ return {value}; }}\n"
                for _, symbol, _, value in rows
            )
        )
        (folder / "provider.map").write_text(
            "".join(
                f"{version} {{ global: {symbol}; local: *; }};\n"
                for _, symbol, version, _ in rows
            )
        )
        link(
            "provider.c",
            lib,
            [f"-Wl,-soname,{lib}", "-Wl,--version-script=provider.map"],
        )

    alias_names = [alias for alias, *_ in _PROVIDERS]
    if weak_interposition:
        selector = "int marker(void) { return 0; }\n"
        options = ["-Wl,-soname,libselector.so"]
        if variant == "shadow":
            selector += "int west(void) { return 21; }\n"
            (folder / "selector.map").write_text("WEST_1 { global: west; };\n")
            options.append("-Wl,--version-script=selector.map")
        (folder / "selector.c").write_text(selector)
        link("selector.c", "libselector.so", options)
    if variant == "old":
        for row in _PROVIDERS:
            provider(row[0], (row,))
        (folder / "codec.c").write_text(
            "int east(void); int marker(void);\n"
            "int west(void) __attribute__((weak));\n"
            "int codec(void) { return marker() + east() + (west ? west() : 91); }\n"
            if weak_interposition
            else "int east(void); int west(void);\n"
            "int codec(void) { return east() + west(); }\n"
        )
        (folder / "bridge.c").write_text(
            '#include "api.h"\nint codec(void);\nint entry(void) { return codec(); }\n'
        )
        link(
            "codec.c",
            "libcodec.so",
            [
                "-Wl,-soname,libcodec.so",
                "-L.",
                *(["-lselector", "-Wl,--no-as-needed"] if weak_interposition else []),
                "-least",
                "-lwest",
                "-Wl,-rpath,$ORIGIN",
            ],
        )
        link("bridge.c", "libbridge.so", ["-L.", "-lcodec", "-Wl,-rpath,$ORIGIN"])
    else:
        provider("libjoined.so", _PROVIDERS[:1] if variant == "break" else _PROVIDERS)
        for alias in alias_names:
            (folder / alias).symlink_to("libjoined.so")
        if not (folder / alias_names[0]).samefile(folder / alias_names[1]):
            raise ValueError(
                f"{folder}: alternate DT_NEEDED names must name the same file"
            )
        for lib in ("libbridge.so", "libcodec.so"):
            shutil.copyfile(folder.parent / "old" / lib, folder / lib)
    dynamic = subprocess.check_output(
        ["readelf", "-dW", "libcodec.so"], cwd=folder, text=True
    )
    needed = re.findall(r"\(NEEDED\).*?\[(.+?)\]", dynamic)
    if not set(alias_names) <= set(needed):
        raise ValueError(f"{folder}: codec lost a requested provider name")
    if weak_interposition and needed.index("libselector.so") >= needed.index(
        "libwest.so"
    ):
        raise ValueError(f"{folder}: selector must precede the original weak provider")
    return "int main(void) { return entry(); }\n", {
        "needed_aliases": alias_names,
        "physical_provider_count": len(
            {(folder / name).resolve() for name in alias_names}
        ),
    }


def check_needed_alias_bindings(
    snapshot: Path, variant: str, *, weak_interposition: bool = False
) -> list[dict[str, str]]:
    info = dependency_witness(snapshot)
    if info is None or info.unresolved or info.version_imports is None:
        raise ValueError(f"{snapshot}: missing resolved dependency graph")
    expected_providers = {name for name, *_ in _PROVIDERS}
    actual = [
        row
        for row in info.version_imports
        if row["consumer"] == "libcodec.so" and row["provider"] in expected_providers
    ]
    expected = []
    for name, symbol, version, _ in _PROVIDERS:
        status = "missing" if variant == "break" and symbol == "west" else "provided"
        row = {
            "consumer": "libcodec.so",
            "provider": name,
            "symbol": symbol,
            "version": version,
            "status": status,
            "symbol_status": status,
            "binding": "weak" if weak_interposition and symbol == "west" else "strong",
        }
        if status == "provided":
            row["resolved_provider"] = (
                "libselector.so"
                if weak_interposition and variant == "shadow" and symbol == "west"
                else name
            )
        expected.append(row)
    if actual != expected:
        raise ValueError(
            f"{snapshot}: unexpected version bindings for shared aliases: {actual}"
        )
    return actual
