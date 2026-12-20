# SPDX-License-Identifier: Apache-2.0
"""Check mixed argument transport and hidden layout flags on Linux L2."""

from __future__ import annotations

import argparse
import json
import platform
import subprocess
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

from abiforge.checkers.calibration_lines import trace_checker
from abiforge.checkers.protocol import Judgement
from abiforge.model.calibration import Source
from abiforge.model.calibration_evidence import PROFILES
from abiforge.model.mixed_transport import Pressure, schedule
from abiforge.run import mixed_transport
from abiforge.run.family_reduction import _fingerprint
from abiforge.run.linux_calibration import _build, _scan


def _observe(old: Path, new: Path, backend: str) -> Judgement:
    result = _scan(old, new, backend, PROFILES["L2"], False)
    if result.verdict == "REFUSED":
        raise ValueError(f"refused comparison at {new}: {result}")
    return result


def _receipt(result: Judgement) -> dict[str, Any]:
    return {
        **asdict(result),
        "findings": sorted(
            (asdict(f) for f in result.findings),
            key=lambda f: json.dumps(f, sort_keys=True),
        ),
        "kinds": sorted(result.kinds),
        "disclosed": sorted(result.disclosed),
    }


def _transport(root: Path, backend: str, p: Pressure) -> dict[str, Any]:
    folder = root / f"transport-{p.gp}-{p.fp}"
    folder.mkdir()
    builds = {}
    for side in ("old", "packed", "control"):
        source = mixed_transport.provider(
            p, packed=side == "packed", control=side == "control"
        )
        builds[side] = _build(folder / side, source)
        mixed_transport.witness(folder / side, p, side == "packed")
    change = _observe(folder / "old", folder / "packed", backend)
    control = _observe(folder / "old", folder / "control", backend)
    if change.verdict != "BREAKING" or not any(
        f.kind == "TYPE_FIELD_OFFSET_CHANGED"
        and f.symbol == "Item"
        and f.field_name == "value"
        and (f.old_value, f.new_value) == ("64", "8")
        and "inspect" in f.affected_symbols
        for f in change.findings
    ):
        raise ValueError(f"missed Item.value in {p}: {change}")
    if control.verdict != "NO_CHANGE" or control.findings:
        raise ValueError(f"non-neutral signed long spelling: {control}")
    return {
        **asdict(p),
        "builds": builds,
        "observations": [_receipt(change), _receipt(control)],
    }


def verify_transfer(rows: list[dict[str, Any]]) -> None:
    measurements = {(r["gp"], r["fp"]): r["observations"] for r in rows}
    for row in rows:
        if row["observations"] != measurements[row["rep_gp"], row["rep_fp"]]:
            raise ValueError(
                f"checker differs from representative at {row['gp']}, {row['fp']}"
            )


def _layout(
    directory: Path, flags: tuple[str, ...], size: str, offset: str
) -> tuple[int, int]:
    # Separate process. Only libpilot.so and api.h reach the scanner.
    probe = (
        '#include "pilot.c"\n#include <stddef.h>\n#include <stdio.h>\n'
        f'int main(void) {{ printf("%zu %zu\\n", sizeof({size}), offsetof({offset})); }}\n'
    )
    subprocess.run(
        ["gcc", "-std=c17", "-O2", *flags, "-x", "c", "-", "-o", "probe"],
        input=probe,
        cwd=directory,
        text=True,
        check=True,
        timeout=30,
    )
    a, b = subprocess.check_output(
        ["./probe"], cwd=directory, text=True, timeout=10
    ).split()
    return int(a), int(b)


def _enum(root: Path, backend: str, high: int, short: bool) -> dict[str, Any]:
    folder = root / f"enum-{high}-{short}"
    folder.mkdir()
    flags = ("-fshort-enums",) if short else ()
    builds, layouts = {}, {}
    for side, extra in (("old", ""), ("new", ", NEG=-1")):
        source = Source(
            f"enum Mode {{ LOW=0, HIGH={high}{extra} }};\n"
            "struct Packet { enum Mode tag; unsigned char tail; };\n"
            "int read_tail(const struct Packet *p);\n",
            '#include "api.h"\nint read_tail(const struct Packet *p) { return p->tail; }\n',
        )
        builds[side] = _build(folder / side, source, extra_flags=flags)
        layouts[side] = _layout(
            folder / side, flags, "enum Mode", "struct Packet, tail"
        )
    change = _observe(folder / "old", folder / "new", backend)
    return {
        "high": high,
        "short": short,
        "builds": builds,
        "width_and_offset": layouts,
        "observation": _receipt(change),
    }


def _enums(root: Path, backend: str) -> list[dict[str, Any]]:
    rows = []
    for high in (127, 128, 255, 256, 32767, 32768, 65535, 65536):
        default, short = (_enum(root, backend, high, s) for s in (False, True))
        sizes = short["width_and_offset"]
        moved = sizes["old"][1] != sizes["new"][1]
        if default["width_and_offset"] != {"old": (4, 4), "new": (4, 4)} or moved != (
            high in (128, 255, 32768, 65535)
        ):
            raise ValueError(f"unexpected compiler layout for {high}")
        # Same visible header edit either way. Report uncertainty on both
        # builds exactly when the alternative layout actually moves the tail.
        for row in (default, short):
            result = row["observation"]
            risk = [
                f["symbol"]
                for f in result["findings"]
                if f["kind"] == "LAYOUT_BUILD_CONFIG_UNVERIFIED"
            ]
            if risk != (["Mode"] if moved else []) or result["verdict"] != (
                "COMPATIBLE_WITH_RISK" if moved else "COMPATIBLE"
            ):
                raise ValueError(f"incorrect assurance at {high}: {result}")
            rows.append(row)
    return rows


def _old_pack_client(
    folder: Path, public: bool, shifted: bool
) -> dict[str, dict[str, int]]:
    """Run one old client against both providers, after checking object sizes.

    The public client reads only byte 4 via unsigned char. This is the low
    byte of value on the old little-endian ABI and still lies in value even
    on the smallest new object (5 bytes). A full old-width load would overrun
    the packed object. The opaque client uses the library accessor exclusively.
    """
    byte = (
        'printf(" %u", (unsigned)((const unsigned char *)p)[offsetof(struct Row, value)]);'
        if public
        else ""
    )
    source = (
        '#include "api.h"\n#include <stddef.h>\n#include <stdio.h>\n'
        "int main(void) { const struct Row *p = get_row();\n"
        'printf("%u", read_value(p));\n'
        f"{byte}\n}}\n"
    )
    old = folder / "old"
    # Use the relative DT_NEEDED ./libpilot.so so each process loads the
    # exact library in its working directory, independently of search paths.
    subprocess.run(
        [
            "gcc",
            "-std=c17",
            "-O2",
            "-g0",
            "-x",
            "c",
            "-",
            "-x",
            "none",
            "./libpilot.so",
            "-o",
            "client",
        ],
        cwd=old,
        input=source,
        text=True,
        check=True,
        timeout=30,
    )
    values = {}
    for side in ("old", "new"):
        output = subprocess.check_output(
            [(old / "client").resolve()], cwd=folder / side, text=True, timeout=10
        )
        fields = ("getter", "value_byte") if public else ("getter",)
        values[side] = dict(zip(fields, map(int, output.split()), strict=True))
        expected = {"getter": 42}
        if public:
            expected["value_byte"] = 0 if shifted and side == "new" else 42
        if values[side] != expected:
            raise ValueError(
                f"unexpected frozen client result on {side}: {values[side]}"
            )
    return values


def _pack_status(surface: str, pack: int | None, result: Judgement) -> str:
    if pack in (None, 4) or surface == "opaque":
        if result.verdict != "NO_CHANGE" or result.kinds or result.findings:
            raise ValueError(f"unexpected packing alarm: {result}")
        return "control"
    if surface == "object":
        if result.verdict != "BREAKING" or not any(
            f.kind == "SYMBOL_SIZE_CHANGED" and f.symbol == "data"
            for f in result.findings
        ):
            raise ValueError(f"missed exported data size: {result}")
        return "detected"
    # The oracle knows packing changed. The checker sees only a changed load
    # offset in the stripped accessor and an unchanged public declaration.
    if result.verdict != "COMPATIBLE_WITH_RISK" or len(result.findings) != 1:
        raise ValueError(f"incorrect pointer layout assurance: {result}")
    finding = result.findings[0]
    if not (
        finding.kind == "LAYOUT_BUILD_CONFIG_UNVERIFIED"
        and finding.symbol == "Row"
        and finding.field_name == "value"
        and "read_value" in finding.affected_symbols
    ):
        raise ValueError(f"misattributed pointer layout risk: {result}")
    return "risk"


def _pack(root: Path, backend: str, surface: str, pack: int | None) -> dict[str, Any]:
    folder = root / f"pack-{surface}-{pack}"
    folder.mkdir()
    definition = "struct Row { char tag; unsigned value; };\n"
    header = "struct Row;\n" if surface == "opaque" else definition
    impl = definition if surface == "opaque" else ""
    if surface == "object":
        header += "extern struct Row data;\n"
    else:
        # Keep the private address valid for an old pointer to a natural Row.
        impl += "_Alignas(8) static "
    header += (
        "const struct Row *get_row(void);\nunsigned read_value(const struct Row *p);\n"
    )
    impl = (
        '#include "api.h"\n' + impl + "struct Row data = {1,42};\n"
        "const struct Row *get_row(void) { return &data; }\n"
    )
    builds, layouts = {}, {}
    for side in ("old", "new"):
        flags = ()
        body = "return p->value;"
        if side == "new":
            if pack is None:
                # Same layout and observable result, different machine code.
                body = "volatile unsigned value = p->value; return value;"
            else:
                flags = (f"-fpack-struct={pack}",)
        source = Source(
            header, impl + f"unsigned read_value(const struct Row *p) {{ {body} }}\n"
        )
        builds[side] = _build(folder / side, source, extra_flags=flags)
        layouts[side] = _layout(folder / side, flags, "struct Row", "struct Row, value")
    offset = pack if pack is not None else 4
    if layouts != {"old": (8, 4), "new": (4 + offset, offset)}:
        raise ValueError(f"unexpected packed layout: {layouts}")
    client = (
        _old_pack_client(folder, surface == "pointer", offset != 4)
        if surface != "object"
        else None
    )
    result = _observe(folder / "old", folder / "new", backend)
    return {
        "surface": surface,
        "pack": pack,
        "builds": builds,
        "size_and_offset": layouts,
        "old_client": client,
        "status": _pack_status(surface, pack, result),
        "observation": _receipt(result),
    }


def campaign(root: Path, backend: str, reduced: bool) -> dict[str, Any]:
    domain = schedule()
    target = subprocess.check_output(["gcc", "-dumpmachine"], text=True).strip()
    if (
        platform.system() != "Linux"
        or not target.startswith("x86_64-")
        or "linux" not in target
        or "x32" in target
    ):
        raise RuntimeError("requires Linux x86-64 LP64 GCC")
    selected = [p for p in domain if p.selected]
    with trace_checker() as lines:
        rows = [_transport(root, backend, p) for p in selected]
        covered = {file: set(numbers) for file, numbers in lines.items()}
        if not reduced:
            rows.extend(_transport(root, backend, p) for p in domain if not p.selected)
    verify_transfer(rows)
    if covered != lines:
        raise ValueError(
            f"lost checker lines: {[(f, ns - covered.get(f, set())) for f, ns in lines.items() if ns - covered.get(f, set())]}"
        )
    return {
        "backend": backend,
        "target": target,
        "gcc": subprocess.check_output(["gcc", "-dumpfullversion"], text=True).strip(),
        "checker_sha256": _fingerprint(),
        "reduced": reduced,
        "representatives": len(selected),
        "transport": rows,
        "transport_lines": {f: sorted(ns) for f, ns in covered.items()},
        "enums": _enums(root, backend),
        "packing": [
            _pack(root, backend, s, n)
            for s in ("object", "pointer", "opaque")
            for n in (1, 2, 4)
        ]
        + [_pack(root, backend, "pointer", None)],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), required=True)
    parser.add_argument(
        "--reduced",
        action="store_true",
        help="Build only the seven transport representatives",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        report = campaign(Path(tmp), args.backend, args.reduced)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print({k: len(report[k]) for k in ("transport", "enums", "packing")})
    print(
        "Packing:", [(r["surface"], r["pack"], r["status"]) for r in report["packing"]]
    )


if __name__ == "__main__":
    main()
