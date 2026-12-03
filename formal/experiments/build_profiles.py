"""Check same-source ELF rebuilds against a client linked to the old library."""

import argparse
import csv
import json
import os
import subprocess
import tempfile
from pathlib import Path

from abiforge.checkers.abicheck import CHECKER, snapshot

# Packing is observed without passing differently laid-out objects across the ABI.
LAYOUT = """
#include <stddef.h>
struct Payload { char tag; int value; };
int offset(const struct Payload *p) { (void)p; return offsetof(struct Payload, value); }
"""
STRING = """
#include <string>
int length(const std::string& s) { return s.size(); }
"""
API = "int api(void){return 42;}"
API_CLIENT = "int api(void); int main(void){return api()!=42;}"
ENUM = """
enum Mode { OFF, ON };
int mode_width(const enum Mode *p) { (void)p; return sizeof(enum Mode); }
"""
ENUM_CLIENT = """
#include <stdio.h>
enum Mode { OFF, ON };
int mode_width(const enum Mode *);
int main(void) { printf("%d", mode_width(0)); return 0; }
"""
OFFSET_CLIENT = (
    "#include <stdio.h>\nstruct Payload; int offset(const struct Payload*);"
    'int main(void){printf("%d\\n",offset(0));return 0;}'
)

LAYOUT_TABLE = Path(__file__).resolve().parents[1] / "fixtures/build_profile_layout.csv"
with LAYOUT_TABLE.open() as table:
    PACK_EXPECTATIONS = {
        (old, new): (before, after, outcome)
        for old, new, before, after, outcome in csv.reader(table)
    }

CONTROL_FLAGS = (
    "-Os",
    "-O3",
    "-fno-inline",
    "-fomit-frame-pointer",
    "-ffunction-sections",
)
CASES = (
    *((f"control/{flag}", [], [flag], [], API, API_CLIENT) for flag in CONTROL_FLAGS),
    *(
        (
            f"pack/{old}/{new}",
            [f"-fpack-struct={old}"],
            [f"-fpack-struct={new}"],
            [f"-fpack-struct={old}"],
            LAYOUT,
            OFFSET_CLIENT,
        )
        for old, new in PACK_EXPECTATIONS
    ),
    ("hidden-export", [], ["-fvisibility=hidden"], [], API, API_CLIENT),
    (
        "explicit-export",
        [],
        ["-fvisibility=hidden"],
        [],
        '__attribute__((visibility("default"))) ' + API,
        API_CLIENT,
    ),
    ("short-enums", [], ["-fshort-enums"], [], ENUM, ENUM_CLIENT),
    (
        "optimization",
        ["-O0"],
        ["-O2"],
        ["-O0"],
        API,
        API_CLIENT,
    ),
    (
        "packing",
        [],
        ["-fpack-struct=1"],
        [],
        LAYOUT,
        OFFSET_CLIENT,
    ),
    (
        "dual-abi",
        ["-D_GLIBCXX_USE_CXX11_ABI=0"],
        ["-D_GLIBCXX_USE_CXX11_ABI=1"],
        ["-D_GLIBCXX_USE_CXX11_ABI=0"],
        STRING,
        '#include <string>\nint length(const std::string&); int main(){return length("abc")!=3;}',
    ),
)


def boundary_cases():
    with LAYOUT_TABLE.with_name("profile_boundaries.csv").open() as table:
        for shape, lo, hi, reverse, before, after in csv.reader(table):
            if shape == "enum":
                definition = f"enum Inner {{ LOW={lo}, HIGH={hi} }};"
                inner = "enum Inner"
                flag = "-fshort-enums"
            elif shape == "union":
                definition = "union Inner { unsigned value; char bytes[4]; };"
                inner = "union Inner"
                flag = "-fpack-struct=1"
            elif shape == "bits":
                definition = "struct Inner { unsigned value:32; };"
                inner = "struct Inner"
                flag = "-fpack-struct=1"
            else:
                raise ValueError(shape)
            old, new = ([flag], []) if reverse == "true" else ([], [flag])
            header = (
                f"#include <stddef.h>\n{definition}\nstruct Outer {{ char tag; {inner} item; char tail; }};"
                "int measure(const struct Outer *p);"
            )
            # Encode inner size, member offset and trailing field offset; all fit two digits.
            expression = (
                f"sizeof({inner})*10000 + offsetof(struct Outer,item)*100"
                " + offsetof(struct Outer,tail)"
            )
            source = (
                header + f"int measure(const struct Outer *p){{return {expression};}}"
            )
            client = (
                header
                + f'\n#include <stdio.h>\nint main(void){{printf("%d %d",(int)({expression}),measure(0));}}'
            )

            def measurement(offset):
                width = int(offset) if shape == "enum" else 4
                return width * 10000 + int(offset) * 100 + int(offset) + width

            for evidence in (
                ("debug", "stripped", "headers") if shape == "union" else ("debug",)
            ):
                name = f"boundary/{shape}/{lo}/{hi}/{reverse}/{evidence}"
                yield (
                    (name, old, new, old, source, client),
                    (measurement(before), measurement(after), evidence, header),
                )


BOUNDARIES = dict((case[0], expectation) for case, expectation in boundary_cases())


def observe(work, case, row):
    name, old, new, client, library_source, client_source = case
    cpp = name == "dual-abi"
    language = "c++" if cpp else "c"
    snapshots = []
    for version, flags in (("old", old), ("new", new)):
        directory = work / version
        directory.mkdir(parents=True)
        library = directory / "libcase.so"
        subprocess.run(
            [
                row[f"{version}_driver"],
                *flags,
                "-g",
                "-shared",
                "-fPIC",
                "-x",
                language,
                "-",
                "-o",
                library,
            ],
            input=library_source,
            text=True,
            check=True,
        )
        headers = []
        if name in BOUNDARIES:
            _, _, evidence, header = BOUNDARIES[name]
            if evidence != "debug":
                subprocess.run(["strip", "--strip-debug", library], check=True)
            if evidence == "headers":
                path = directory / "api.h"
                path.write_text(header)
                headers.append(path)
        snapshots.append(
            snapshot(
                library,
                headers,
                version=version,
                is_cxx=cpp,
                backend="clang",
                gcc_options=" ".join(flags) if headers else None,
            )
        )
    executable = work / "client"
    subprocess.run(
        [
            row["client_driver"],
            *client,
            "-x",
            language,
            "-",
            "-L",
            work / "old",
            "-lcase",
            "-o",
            executable,
        ],
        input=client_source,
        text=True,
        check=True,
    )
    for version in ("old", "new"):
        result = subprocess.run(
            [executable],
            env={**os.environ, "LD_LIBRARY_PATH": str(work / version), "LC_ALL": "C"},
            capture_output=True,
            text=True,
        )
        row[version] = dict(
            code=result.returncode,
            stdout=result.stdout.strip(),
            stderr=result.stderr.strip(),
        )
    _judgement = CHECKER.judge(*snapshots)
    verdict, kinds, _, _ = (
        _judgement.verdict,
        _judgement.kinds,
        _judgement.disclosed,
        _judgement.findings,
    )
    row.update(verdict=verdict, kinds=sorted(kinds))
    before, after = row["old"], row["new"]
    if before["code"] != 0:
        return False
    if name in BOUNDARIES:
        a, b, evidence, _ = BOUNDARIES[name]
        if (
            after["code"]
            or before["stdout"] != f"{a} {a}"
            or after["stdout"] != f"{a} {b}"
        ):
            return False
        if evidence == "stripped":
            row["layout_evidence"] = "unavailable"
            return (
                all(not snap.declarations.types for snap in snapshots)
                and verdict == "NO_CHANGE"
            )
        if a == b:
            return verdict in {"COMPATIBLE", "NO_CHANGE"}
        return verdict == "BREAKING" and "TYPE_FIELD_OFFSET_CHANGED" in kinds
    if name.startswith("pack/"):
        _, old_cap, new_cap = name.split("/")
        old_offset, new_offset, expected = PACK_EXPECTATIONS[old_cap, new_cap]
        if after["code"] or (before["stdout"], after["stdout"]) != (
            old_offset,
            new_offset,
        ):
            return False
        if expected == "compatible":
            # Ubuntu's GCC and Clang defaults can differ in CET and runtime
            # dependencies. Accept only the observed non-layout differences.
            if (
                row["old_driver"] != row["new_driver"]
                and verdict == "COMPATIBLE_WITH_RISK"
            ):
                return "CET_PROTECTION_WEAKENED" in kinds and kinds <= {
                    "CET_PROTECTION_WEAKENED",
                    "NEEDED_ADDED",
                    "SYMBOL_VERSION_REQUIRED_ADDED_COMPAT",
                    "TOOLCHAIN_FLAG_DRIFT",
                }
            return verdict in {"NO_CHANGE", "COMPATIBLE"}
        return verdict == "BREAKING" and "TYPE_FIELD_OFFSET_CHANGED" in kinds
    if name.startswith("control/") or name in {"optimization", "explicit-export"}:
        return after["code"] == 0 and verdict in {"NO_CHANGE", "COMPATIBLE"}
    if name == "hidden-export":
        return (
            after["code"] != 0
            and "undefined symbol: api" in after["stderr"]
            and verdict == "BREAKING"
            and "FUNC_VISIBILITY_CHANGED" in kinds
        )
    if name == "short-enums":
        return (
            after["code"] == 0
            and before["stdout"] == "4"
            and after["stdout"] == "1"
            and verdict == "BREAKING"
            and "ENUM_UNDERLYING_SIZE_CHANGED" in kinds
        )
    if name == "packing":
        return (
            after["code"] == 0
            and int(before["stdout"]) > 1
            and after["stdout"] == "1"
            and verdict == "BREAKING"
            and any("OFFSET" in k for k in kinds)
        )
    return (
        after["code"] != 0
        and "undefined symbol" in after["stderr"]
        and "length" in after["stderr"]
        and verdict == "BREAKING"
        and "GLIBCXX_DUAL_ABI_CHANGED" in kinds
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--cxx", default="g++")
    parser.add_argument(
        "--peer-cc", help="second C compiler for mixed-toolchain witnesses"
    )
    parser.add_argument(
        "--peer-cxx", help="second C++ compiler for mixed-toolchain witnesses"
    )
    args = parser.parse_args()
    if bool(args.peer_cc) != bool(args.peer_cxx):
        parser.error("supply both peer compilers")
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for case in (*CASES, *(case for case, _ in boundary_cases())):
            name, old, new, client, *_ = case
            driver = args.cxx if name == "dual-abi" else args.cc
            profiles = [(driver, driver)]
            if args.peer_cc and name in {
                "dual-abi",
                "hidden-export",
                "short-enums",
                "pack/1/4",
                "boundary/union/0/0/false/debug",
                "pack/4/8",
            }:
                peer = args.peer_cxx if name == "dual-abi" else args.peer_cc
                profiles.extend(((driver, peer), (peer, driver), (peer, peer)))
            for new_driver, client_driver in profiles:
                row = dict(
                    case=name,
                    driver=driver,
                    old_driver=driver,
                    new_driver=new_driver,
                    client_driver=client_driver,
                    old_flags=old,
                    new_flags=new,
                    client_flags=client,
                )
                rows.append(row)
                try:
                    row["passed"] = observe(
                        Path(tmp) / str(len(rows)) / name, case, row
                    )
                except (OSError, subprocess.SubprocessError) as exc:
                    row.update(passed=False, error=str(exc))
                finally:
                    args.output.write_text(json.dumps(rows, indent=2) + "\n")
    return int(any(not row["passed"] for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
