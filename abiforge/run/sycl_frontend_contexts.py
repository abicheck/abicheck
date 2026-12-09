# SPDX-License-Identifier: Apache-2.0
"""Replay distinct SYCL host and device headers with a selected driver."""

import argparse
import json
import shutil
import sys
from pathlib import Path

from abiforge.checkers.tools import run_tool

HEADER = """
#ifdef __SYCL_DEVICE_ONLY__
extern "C" int device_context_probe();
#else
extern "C" int host_context_probe();
#endif
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "--cc", required=True, help="path to a SYCL-capable Clang driver"
    )
    parser.add_argument("--target", help="optional host target triple")
    args = parser.parse_args()
    compiler = shutil.which(args.cc)
    if compiler is None:
        parser.error(f"compiler not found: {args.cc}")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    header = out / "context.hpp"
    header.write_text(HEADER)
    flags = ["-fsycl", "-fsycl-targets=spir64"]
    if args.target:
        flags.append(f"--target={args.target}")

    rows = {}
    for context in ("host", "device"):
        expected = f"{context}_context_probe"
        preprocessed = out / f"{context}.ii"
        oracle = run_tool(
            [
                compiler,
                *flags,
                f"-fsycl-{context}-only",
                "-E",
                "-P",
                "-x",
                "c++",
                str(header),
            ],
            preprocessed,
            timeout=30,
        )
        dump = out / f"{context}.json"
        settings = (
            "compile.frontend=clang",
            "compile.lang=c++",
            f"compile.compiler={compiler}",
            f"compile.frontend_context={context}",
            "compile.options=" + json.dumps(flags),
        )
        extracted = run_tool(
            [
                sys.executable,
                "-m",
                "abicheck",
                "dump",
                "-H",
                str(header),
                *(arg for setting in settings for arg in ("--set", setting)),
                "-o",
                str(dump),
            ],
            out / f"{context}.log",
            timeout=60,
        )
        actual = None
        names = []
        if extracted.exit == 0:
            sections = json.loads(dump.read_text())["sections"]
            actual = sections["debug"]["payload"].get("frontend_context_kind")
            names = sorted(
                r["name"]
                for r in sections["declarations"]["payload"]["functions"]
                if r["name"].endswith("_context_probe")
            )
        reference = {
            line.strip()
            for line in preprocessed.read_text().splitlines()
            if line.strip()
        }
        declaration = f'extern "C" int {expected}();'
        # Legacy DPC++ can append its integration pass to the host-only
        # preprocessor output. The device-only output pins that pass separately.
        allowed = {declaration}
        if context == "host":
            allowed.add('extern "C" int device_context_probe();')
        rows[context] = {
            "compiler": oracle.to_json(),
            "checker": extracted.to_json(),
            "compiler_declarations": sorted(reference),
            "observed_context": actual,
            "observed_names": names,
            "matches": (
                oracle.exit == extracted.exit == 0
                and actual == context
                and names == [expected]
                and declaration in reference
                and reference <= allowed
            ),
        }
    (out / "receipt.json").write_text(json.dumps(rows, indent=2) + "\n")
    return int(not all(row["matches"] for row in rows.values()))


if __name__ == "__main__":
    raise SystemExit(main())
