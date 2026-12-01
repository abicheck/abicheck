"""Replay Lean's bounded source and layout observations against real compilers."""

from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import subprocess
import tempfile
from collections import Counter
from functools import cache
from pathlib import Path

from abiforge.model.client_type_matrix import (
    array_client,
    constructor_client,
    noexcept_client,
    variadic_client,
)

TABLE = Path(__file__).resolve().parents[1] / "fixtures/language_scenarios.csv"
QUAL = ("", "const ", "volatile ", "const volatile ")
REF = ("&", "const &", "&&", "const &&")


def check_source(cc, language, source, work, *, diagnostic=None, execute=False):
    binary = work / "probe"
    flags = ["-o", str(binary)] if execute else ["-fsyntax-only"]
    cmd = [
        cc,
        "-std=c11" if language == "c" else "-std=c++17",
        "-pedantic-errors",
        "-fdiagnostics-color=never",
        *flags,
        "-x",
        language,
        "-",
    ]
    proc = subprocess.run(
        cmd,
        input=source + "\n",
        capture_output=True,
        text=True,
        env={**os.environ, "LC_ALL": "C"},
    )
    if proc.returncode:
        if (
            proc.returncode == 1
            and diagnostic
            and any(d in proc.stderr for d in diagnostic)
        ):
            return None
        raise RuntimeError(f"{cmd}\n{source}\n{proc.stderr}")
    if execute:
        return subprocess.check_output([binary], text=True).strip()
    return True


def replay_client_types(cc, cxx, work, reduced):
    totals = Counter()
    compile_source = cache(check_source)
    with TABLE.with_name("client_type_matrix.csv").open() as fixture:
        for family, *fields in csv.reader(fixture):
            old, new, client, before, after, selected = map(int, fields)
            if reduced and not selected:
                continue
            for api, bound, expected in ((old, 3, before), (new, 7, after)):
                if family == "array":
                    source = array_client(bool(api), bool(client), outer_bound=bound)
                    driver, language = cc, "c"
                    diagnostics = ("incompatible pointer",)
                elif family == "noexcept":
                    source = noexcept_client(bool(api), bool(client))
                    driver, language = cxx, "c++"
                    diagnostics = ("invalid conversion", "exception specification")
                elif family == "variadic":
                    source = variadic_client(bool(api), bool(client))
                    driver, language = cc, "c"
                    diagnostics = ("too many arguments",)
                elif family == "constructor":
                    source = constructor_client(bool(api), bool(client))
                    driver, language = cxx, "c++"
                    diagnostics = (
                        "conversion from",
                        "no viable conversion",
                        "no matching constructor",
                    )
                else:
                    raise ValueError(family)
                actual = compile_source(
                    driver, language, source, work, diagnostic=diagnostics
                )
                if (actual is True) != bool(expected):
                    raise ValueError((family, fields, source, actual))
            totals[family] += 1
    return totals


def replay(cc, cxx, work, reduced):
    totals = replay_client_types(cc, cxx, work, reduced)
    seen = set()

    @cache
    def call(family, ret, api, arg, top):
        pointer = QUAL[api] + "int *"
        client = QUAL[arg] + "int *"
        if family == "nested":
            spellings = ("int **", "int *const *", "const int **", "const int *const *")
            pointer, client = spellings[api], spellings[arg]
        if family == "callback":
            if ret:
                source = f"{pointer}api(void); {client}(*slot)(void) = api;"
            else:
                source = f"void api({pointer}{top} p); void (*slot)({client}) = api;"
            return (
                check_source(cc, "c", source, work, diagnostic=("incompatible",))
                is True
            )
        if ret:
            source = (
                f"{pointer}api(void); void use(void) {{ {client}p = api(); (void)p; }}"
            )
        else:
            source = f"void api({pointer}{top} p); void use({client}p) {{ api(p); }}"
        return (
            check_source(
                cc,
                "c",
                source,
                work,
                diagnostic=("discards", "qualifiers", "incompatible pointer"),
            )
            is True
        )

    @cache
    def selected(mask, receiver):
        members = " ".join(
            f"int f(int) {ref} {{ return {i + 1}; }}"
            for i, ref in enumerate(REF)
            if mask & (1 << i)
        )
        typ = "const C" if receiver % 2 else "C"
        expr = f"static_cast<{typ}&&>(obj)" if receiver >= 2 else "obj"
        source = (
            f'extern "C" int printf(const char*, ...); struct C {{ {members} }}; '
            f'int main() {{ {typ} obj; printf("%d", {expr}.f(0)); }}'
        )
        out = check_source(
            cxx,
            "c++",
            source,
            work,
            execute=True,
            diagnostic=(
                "no matching",
                "discards qualifiers",
                "expects an rvalue",
                "expects an lvalue",
                "cannot convert",
                "not viable",
                "argument to member function",
            ),
        )
        return int(out or 0)

    for family, *fields in csv.reader(TABLE.read_text().splitlines()):
        if family in ("qual", "callback", "nested"):
            ret, old, new, arg = map(int, fields[:4])
            expected = fields[4]
            key = (family, ret, expected, old == new)
            if family == "nested":
                key += (old // 2 != new // 2, old % 2 != new % 2)
            if reduced and key in seen:
                continue
            for top in ("",) if ret else ("", "const", "volatile", "const volatile"):
                baseline, upgrade = (
                    call(family, ret, old, arg, top),
                    call(family, ret, new, arg, top),
                )
                actual = (
                    "inapplicable"
                    if not baseline
                    else "compatible"
                    if upgrade
                    else "regressed"
                )
                if actual != expected:
                    raise ValueError((fields, top, actual))
        elif family == "overload":
            old, new, receiver, before, after = map(int, fields)
            key = (family, before, after)
            if reduced and key in seen:
                continue
            actual = selected(old, receiver), selected(new, receiver)
            if actual != (before, after):
                raise ValueError((fields, actual))
        else:
            if platform.machine() != "x86_64" or platform.system() != "Linux":
                raise RuntimeError("layout witnesses require x86-64 Linux SysV")
            key = (family, *fields)
            if family == "union":
                extent, pack, *expected = map(int, fields)
                source = f"""
#pragma pack(push,{pack})
union U {{ char bytes[{extent}]; unsigned long long wide; }};
struct E {{ char lead; union U payload; char tail; }};
#pragma pack(pop)
int printf(const char*, ...);
int main(void) {{ printf("%zu %zu %zu %zu %zu", sizeof(union U), _Alignof(union U),
  __builtin_offsetof(struct E,payload), __builtin_offsetof(struct E,tail),sizeof(struct E)); }}
"""
            elif family == "bits":
                width, barrier, *expected = map(int, fields)
                source = f"""
struct B {{ unsigned a:{width}; {"unsigned :0;" if barrier else ""} unsigned b:1; }};
int printf(const char*, ...);
int main(void) {{ struct B b; __builtin_memset(&b,0,sizeof b); b.b=1;
  for(unsigned i=0;i<sizeof b*8;i++) if(((unsigned char *)&b)[i/8] & (1u<<(i%8)))
    printf("%u ",i);
  printf("%zu", sizeof b); }}
"""
            else:
                raise ValueError(family)
            actual = check_source(cc, "c", source, work, execute=True)
            if list(map(int, actual.split())) != expected:
                raise ValueError((fields, actual))
        totals[family] += 1
        seen.add(key)
    # Top-level qualifiers on a parameter disappear from the function type.
    # Redeclare the function under both spellings to test an actual header edit.
    for pointee in QUAL:
        for top in QUAL:
            source = f"void api({pointee}int *); void api({pointee}int *{top});"
            check_source(cc, "c", source, work)
            totals["top_level_controls"] += 1
    # Equal-ranked standard conversions from int make the added overload ambiguous.
    for candidates, ambiguous in [("long", False), ("long,unsigned long", True)]:
        methods = " ".join(f"int f({t});" for t in candidates.split(","))
        source = f"struct C {{ {methods} }}; int use(C c) {{ return c.f(0); }}"
        actual = check_source(cxx, "c++", source, work, diagnostic=("ambiguous",))
        if (actual is None) != ambiguous:
            raise ValueError(source)
    totals["ambiguity_controls"] = 2
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="gcc")
    parser.add_argument("--cxx", default="g++")
    parser.add_argument("--reduced", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        totals = replay(args.cc, args.cxx, Path(directory), args.reduced)
    print(
        json.dumps(
            dict(
                compiler=subprocess.check_output(
                    [args.cc, "--version"], text=True
                ).splitlines()[0],
                witnesses=totals,
            ),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
