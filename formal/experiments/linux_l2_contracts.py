"""Linux x86-64 L2 coverage of nested C pointers and by-value SysV payloads."""

from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import shutil
import subprocess
import tempfile
from collections import Counter
from functools import cache
from pathlib import Path

from abiforge.checkers.abicheck import CHECKER, snapshot
from formal.experiments.language_scenarios import TABLE, check_source

POINTERS = ("int **", "int *const *", "const int **", "const int *const *")
# Two eightbytes, as in the original SysV placement experiment.
SHAPES = {"II": ("long", "long"), "DD": ("double", "double"), "NN": ("long", "long")}


def compile_artifact(directory, driver, cpp, declaration, definition, *, standard=None):
    directory.mkdir()
    header = directory / ("api.hpp" if cpp else "api.h")
    header.write_text(declaration + "\n")
    library = directory / "libcase.so"
    subprocess.run(
        [
            driver,
            *([f"-std={standard}"] if standard else []),
            "-shared",
            "-fPIC",
            "-O2",
            "-s",
            "-x",
            "c++" if cpp else "c",
            "-",
            "-o",
            library,
        ],
        input=f'#include "{header.name}"\n{definition}\n',
        text=True,
        check=True,
        cwd=directory,
    )
    return header, library


def pointer_signature(ret, index):
    pointer = POINTERS[index]
    return f"{pointer}api(void)" if ret else f"void api({pointer}p)"


def pointer_cases(cc, work):
    @cache
    def artifact(ret, index):
        sig = pointer_signature(ret, index)
        body = "return 0;" if ret else "(void)p;"
        return compile_artifact(
            work / f"ptr-{ret}-{index}", cc, False, sig + ";", sig + "{" + body + "}"
        )

    @cache
    def accepts(ret, index, arg, use):
        header, _ = artifact(ret, index)
        typ = POINTERS[arg]
        if use == "callback":
            client = (
                f"{typ}(*slot)(void) = api;" if ret else f"void (*slot)({typ}) = api;"
            )
        elif ret:
            client = f"void use(void) {{ {typ}p = api(); (void)p; }}"
        else:
            client = f"void use({typ}p) {{ api(p); }}"
        return (
            check_source(
                cc,
                "c",
                f'#include "{header}"\n{client}',
                work,
                diagnostic=("qualifiers", "incompatible", "discards"),
            )
            is True
        )

    cases = {}
    for family, *fields in csv.reader(TABLE.read_text().splitlines()):
        if family != "nested":
            continue
        ret, old, new, arg = map(int, fields[:4])
        key = (ret, old, new)
        clients = cases.setdefault(key, [])
        for use in ("direct", "callback"):
            before, after = (accepts(ret, index, arg, use) for index in (old, new))
            actual = (
                "inapplicable" if not before else "compatible" if after else "regressed"
            )
            expected = (
                fields[4]
                if use == "direct"
                else (
                    "inapplicable"
                    if old != arg
                    else "compatible"
                    if new == arg
                    else "regressed"
                )
            )
            clients.append(
                dict(use=use, argument=arg, expected=expected, actual=actual)
            )
    if len(cases) != 32 or any(len(clients) != 8 for clients in cases.values()):
        raise ValueError("incomplete nested-pointer domain")
    for (ret, old, new), clients in cases.items():
        yield (
            dict(
                family="nested-return" if ret else "nested-param",
                old=old,
                new=new,
                clients=clients,
            ),
            artifact(ret, old),
            artifact(ret, new),
        )


def payload_cases(cxx, work):
    # Exercise both sides of integer-register exhaustion and a hidden return pointer.
    for transport, prefix in (
        ("argument", 0),
        ("argument", 5),
        ("argument", 6),
        ("return", 0),
    ):
        args = ["long"] * prefix
        values = ["17"] * prefix
        observations = {}
        for shape, (x, y) in SHAPES.items():
            destructor = "~Payload() {}" if shape == "NN" else ""
            record = f"struct Payload {{ {x} x; {y} y; {destructor} }};"
            if transport == "argument":
                sig = 'extern "C" long api(' + ", ".join([*args, "Payload p"]) + ")"
                body = "return p.x == 42 && p.y == 87;"
                call = "api(" + ", ".join([*values, "p"]) + ") == 1"
                probe = f"Payload p{{42,87}}; return ({call}) ? 0 : 1;"
            else:
                sig = 'extern "C" Payload api(void)'
                body = "return Payload{42,87};"
                probe = "Payload p = api(); return p.x == 42 && p.y == 87 ? 0 : 1;"
            directory = work / f"{transport}-{prefix}-{shape}"
            artifact = compile_artifact(
                directory,
                cxx,
                True,
                record + '\nextern "C" int producer();\n' + sig + ";",
                f'extern "C" int producer() {{ return {list(SHAPES).index(shape)}; }}\n'
                + sig
                + "{"
                + body
                + "}",
            )
            client = directory / "client"
            subprocess.run(
                [cxx, "-O2", "-x", "c++", "-", "-L.", "-lcase", "-o", client],
                input=(
                    '#include "api.hpp"\nstatic_assert(sizeof(Payload)==16 && alignof(Payload)==8, "SysV payload");\nint main(int argc, char** argv){ if (argc != 2 || producer() != argv[1][0]-48) return 2;'
                    + probe
                    + "}"
                ),
                cwd=directory,
                text=True,
                check=True,
            )
            observations[shape] = artifact, client
        for old, new in (
            ("II", "II"),
            ("DD", "DD"),
            ("NN", "NN"),
            ("II", "DD"),
            ("NN", "II"),
        ):
            clients = []
            for source, library in ((old, old), (new, new), (old, new)):
                artifact, _ = observations[library]
                result = subprocess.run(
                    [observations[source][1], str(list(SHAPES).index(library))],
                    cwd=work,
                    env={
                        **os.environ,
                        "LD_LIBRARY_PATH": os.pathsep.join(
                            filter(
                                None,
                                (
                                    str(artifact[1].parent),
                                    os.environ.get("LD_LIBRARY_PATH"),
                                ),
                            )
                        ),
                    },
                    timeout=10,
                )
                if result.returncode not in (0, 1) and result.returncode >= 0:
                    raise RuntimeError(
                        f"client failed to execute: exit {result.returncode}"
                    )
                control = source == library
                clients.append(
                    dict(
                        client=source,
                        library=library,
                        exit=result.returncode,
                        control=control,
                    )
                )
            yield (
                dict(
                    family=transport, prefix=prefix, old=old, new=new, clients=clients
                ),
                observations[old][0],
                observations[new][0],
            )


def score(case, verdict, findings):
    family, old, new = case["family"], case["old"], case["new"]
    if verdict == "REFUSED":
        return "unknown", "checker refused the comparison"
    if old == new:
        if findings or verdict != "NO_CHANGE":
            return "false-positive", "identity control produced a change"
        return "agree", ""
    if family.startswith("nested"):
        risk = False
        if family == "nested-param":
            kind = "PARAM_POINTEE_QUALIFIER_CHANGED"
        elif new & ~old:
            kind = "FUNC_RETURN_POINTEE_QUALIFIER_ADDED"
        elif old ^ new == 1:
            # Only the immediate pointee lost const. Direct C assignment
            # succeeds, while an old function-pointer assignment fails.
            kind = "FUNC_RETURN_POINTEE_QUALIFIER_REMOVED"
            risk = True
        else:
            kind = "FUNC_RETURN_POINTEE_QUALIFIER_CHANGED"
        rows = [
            (
                f.kind,
                f.symbol,
                (f.old_value or "").replace(" ", ""),
                (f.new_value or "").replace(" ", ""),
            )
            for f in findings
        ]
        expected = (
            kind,
            "api",
            POINTERS[old].replace(" ", ""),
            POINTERS[new].replace(" ", ""),
        )
        if rows == [expected] and verdict == (
            "COMPATIBLE_WITH_RISK" if risk else "API_BREAK"
        ):
            return "agree", ""
        return "miss", "nested declaration, finding multiplicity or severity differs"
    if family == "return":
        kind = "STRUCT_RETURN_CONVENTION_CHANGED"
        before = "memory (sret)" if old == "NN" else "regs(INTEGER,INTEGER)"
        after = "regs(INTEGER,INTEGER)" if new == "II" else "regs(SSE,SSE)"
        exact = [
            (f.symbol, f.old_value, f.new_value) for f in findings if f.kind == kind
        ]
        correct = exact == [("Payload", before, after)]
    elif old == "NN":
        kind = "VALUE_ABI_TRAIT_CHANGED"
        exact = [
            (f.symbol, f.old_value, f.new_value) for f in findings if f.kind == kind
        ]
        correct = exact == [
            ("api", f"p{case['prefix']}:nontrivial", f"p{case['prefix']}:trivial")
        ]
    else:
        kind = "TYPE_FIELD_TYPE_CHANGED"
        exact = [
            (f.symbol, f.field_name, f.old_value, f.new_value)
            for f in findings
            if f.kind == kind
        ]
        correct = (
            len(exact) == 2
            and {field for _, field, _, _ in exact} == {"x", "y"}
            and all(
                symbol == "Payload" and prev in ("long", "long int") and nxt == "double"
                for symbol, _, prev, nxt in exact
            )
        )
    if correct and verdict == "BREAKING":
        return "agree", ""
    return "miss", f"expected BREAKING and exact {kind} details"


def run(cc, cxx, backends, work):
    @cache
    def extract(header, library, backend):
        return snapshot(
            library,
            [header],
            version="1",
            is_cxx=header.suffix == ".hpp",
            backend=backend,
            gcc_options=None,
        )

    rows = []
    for campaign in (pointer_cases(cc, work), payload_cases(cxx, work)):
        for case, before, after in campaign:
            nested = case["family"].startswith("nested")
            case["oracle_ok"] = all(
                c["expected"] == c["actual"]
                if nested
                else not c["control"] or c["exit"] == 0
                for c in case["clients"]
            )
            case["checks"] = {}
            for backend in backends:
                _judgement = CHECKER.judge(
                    extract(*before, backend), extract(*after, backend)
                )
                verdict, _, _, findings = (
                    _judgement.verdict,
                    _judgement.kinds,
                    _judgement.disclosed,
                    _judgement.findings,
                )
                status, reason = score(case, verdict, findings)
                case["checks"][backend] = dict(
                    status=status,
                    reason=reason,
                    verdict=verdict,
                    findings=[
                        dict(
                            kind=f.kind,
                            symbol=f.symbol,
                            field=f.field_name,
                            old=f.old_value,
                            new=f.new_value,
                        )
                        for f in findings
                    ],
                )
            rows.append(case)
    return rows


def client_outcome(client):
    if "actual" in client:
        return client["actual"]
    if client["control"]:
        return "control-pass" if client["exit"] == 0 else "control-fail"
    return {0: "value-preserved", 1: "value-mismatch"}.get(client["exit"], "signal")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--cxx", default="g++")
    parser.add_argument(
        "--backends",
        "--backend",
        nargs="+",
        choices=("castxml", "clang"),
        default=["castxml", "clang"],
    )
    args = parser.parse_args()
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        parser.error("requires Linux x86-64 SysV LP64")
    drivers = []
    for name in (args.cc, args.cxx):
        path = shutil.which(name)
        if path is None:
            parser.error(f"missing executable: {name}")
        drivers.append(str(Path(path).absolute()))
    cc, cxx = drivers
    with tempfile.TemporaryDirectory() as directory:
        rows = run(cc, cxx, args.backends, Path(directory))
    summary = {}
    for family, target in (
        ("nested-param", 16),
        ("nested-return", 16),
        ("argument", 15),
        ("return", 5),
    ):
        group = [r for r in rows if r["family"] == family]
        summary[family] = dict(
            target=target,
            generated=len(group),
            oracle_confirmed=sum(r["oracle_ok"] for r in group),
            client_observations=dict(
                Counter(client_outcome(c) for r in group for c in r["clients"])
            ),
            checker={
                b: dict(Counter(r["checks"][b]["status"] for r in group))
                for b in args.backends
            },
        )
    report = dict(
        compilers=[
            subprocess.check_output([d, "--version"], text=True).splitlines()[0]
            for d in drivers
        ],
        evidence="headers.stripped",
        summary=summary,
        cases=rows,
    )
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    for group in summary.values():
        if (
            group["generated"] != group["target"]
            or group["oracle_confirmed"] != group["target"]
        ):
            raise SystemExit("generation or client oracle regression")
    for case in rows:
        for backend, check in case["checks"].items():
            if check["status"] != "agree":
                raise SystemExit(
                    f"checker regression: {case['family']} {case['old']} -> {case['new']} ({backend})"
                )


if __name__ == "__main__":
    main()
