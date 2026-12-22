# SPDX-License-Identifier: Apache-2.0
"""Check C++ spelling twins with a frozen client and an ABI-breaking control."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from abiforge.checkers import abicheck_cli

FORMS = ("plain", "alias", "array", "macro", "qualified", "include")


def header(form: str, moved: bool = False) -> str:
    if form not in FORMS:
        raise ValueError(form)
    definitions = {
        "alias": "typedef int Scalar; using Word = Scalar;",
        "macro": "#define WORD int",
        "qualified": "namespace api { using Word = int; }",
    }
    word = {"alias": "Word", "macro": "WORD", "qualified": "api::Word"}.get(form, "int")
    parameter = "int values[10]" if form == "array" else "int *values"
    extra = "int inserted;" if moved else ""
    return f"""{definitions.get(form, "")}
struct Payload {{ int tag; {extra} {word} value; }};
extern "C" int sample({parameter}, Payload *record);
"""


def build(root: Path, form: str, moved: bool, driver: str) -> tuple[Path, Path]:
    root.mkdir(parents=True)
    api = root / "api.hpp"
    path = root / "decl.hpp" if form == "include" else api
    path.write_text(header(form, moved))
    if path != api:
        api.write_text('#include "decl.hpp"\n')
    cpp = root / "api.cpp"
    cpp.write_text("""#include "api.hpp"
#include <cstddef>
#include <type_traits>
static_assert(std::is_same_v<decltype(&sample), int(*)(int*,Payload*)>);
extern "C" int sample(int *v, Payload *) {
    return v[0] + offsetof(Payload, value);
}
""")
    so = root / "libsample.so"
    subprocess.run(
        [driver, "-std=c++17", "-g", "-fPIC", "-shared", str(cpp), "-o", str(so)],
        check=True,
    )
    return so, api


def compare(
    old: tuple[Path, Path], new: tuple[Path, Path], root: Path, stem: str
) -> dict:
    run = abicheck_cli.run(
        old[0], new[0], root, headers=([old[1]], [new[1]]), stem=stem
    )
    step = run.steps[0]
    if step.exit not in abicheck_cli.ANSWER_EXITS or "report" not in run.reports:
        raise ValueError(step.stderr_tail)
    report = abicheck_cli.parse((root / run.reports["report"]).read_text())
    return {
        "verdict": report["verdict"],
        "exit": step.exit,
        "changes": report["changes"],
    }


def run(out: Path, driver: str, forms: tuple[str, ...] = FORMS) -> list[dict]:
    if not forms or len(set(forms)) != len(forms) or not set(forms) <= set(FORMS):
        raise ValueError("invalid twins")
    out = out.resolve()
    baseline = build(out / "reference", "plain", False, driver)
    client = out / "client.cpp"
    client.write_text("""#include "reference/api.hpp"
#include <cstdio>
#include <dlfcn.h>
int main(int argc,char**argv){
  void *h=dlopen(argv[1],RTLD_NOW);
  if (!h) return 2;
  auto f=reinterpret_cast<decltype(&sample)>(dlsym(h,"sample"));
  if(!f) return 3;
  int v[10]={7};
  std::printf("%d\\n", f(v,nullptr));
}
""")
    binary = out / "client"
    subprocess.run(
        [driver, "-std=c++17", str(client), "-ldl", "-o", str(binary)], check=True
    )
    rows = []
    for form in forms:
        for moved in (False, True):
            stem = form + ("-moved" if moved else "-stable")
            candidate = build(out / stem, form, moved, driver)
            observed = int(subprocess.check_output([binary, candidate[0]], text=True))
            if observed != (15 if moved else 11):
                raise ValueError(f"unsupported layout or failed native oracle: {stem}")
            report = compare(baseline, candidate, out, stem)
            offsets = [
                (
                    c["symbol"],
                    c.get("field_name"),
                    c.get("old_value"),
                    c.get("new_value"),
                )
                for c in report["changes"]
                if c["kind"] == "type_field_offset_changed"
            ]
            expected = [("Payload", "value", "32", "64")] if moved else []
            ok = offsets == expected and (
                report["verdict"] == "BREAKING"
                if moved
                else report["verdict"]
                in ("COMPATIBLE", "COMPATIBLE_WITH_RISK", "NO_CHANGE")
            )
            rows.append(
                dict(
                    case=stem,
                    observed=observed,
                    offsets=offsets,
                    verdict=report["verdict"],
                    exit=report["exit"],
                    agree=ok,
                )
            )
    (out / "twins.json").write_text(json.dumps(rows, indent=2))
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--driver", choices=("g++", "clang++"), default="g++")
    args = parser.parse_args()
    raise SystemExit(int(not all(row["agree"] for row in run(args.out, args.driver))))
