# SPDX-License-Identifier: Apache-2.0
"""Replay exception matching and cleanup timing in a frozen GCC executable."""

from __future__ import annotations

import argparse
import json
from hashlib import sha256
from itertools import product
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_exceptions import (
    ACCESS_MODES,
    CATCH_MODES,
    EXPORTED_CATCH,
    RELEASED,
    RELEASED_RETHROW,
    RETHROWS,
    VARIANTS,
    Access,
    Rethrow,
    Variant,
    base_match,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.c_contract_evidence import _compare, _compile_database
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_HEADER = """\
struct Failure { virtual int code() const; };
struct Alternative { virtual int code() const; };
using Hook = void (*)(int);
extern "C" void entry(Hook hook);
"""
_IMPLEMENTATION = """\
#include "api.h"
int Failure::code() const { return 17; }
int Alternative::code() const { return 17; }
struct Guard {
    Hook hook;
    ~Guard() { hook(71); }
};
[[noreturn]] static void raise_failure(bool retained) {
    if (retained) throw Failure{};
    throw Alternative{};
}
"""
_CLIENT = r"""
#include "api.h"
#include <cstdio>
#include <exception>
static int calls;
static int phase;
static void cleanup(int token) {
    ++calls;
    int depth = std::uncaught_exceptions();
    phase = token == 71 && calls == 1 && (depth == 0 || depth == 1) ? depth + 1 : -1;
}
int main(int argc, char**) {
    int code = -1, handlers = 0;
    try {
        entry(cleanup);
    } catch (const Failure& error) {
        code = error.code();
        ++handlers;
    } catch (...) {
        code = 0;
        ++handlers;
    }
    std::printf("%d %d\n", code, phase);
    if (argc > 1) std::printf("%d\n", handlers);
}
"""


def _provider(variant: Variant, *, control: bool) -> Source:
    # All providers have both exception paths and both cleanup scopes. A
    # private runtime setting selects the path without changing public types.
    select = "volatile unsigned current" if control else "unsigned current"
    code = (
        _IMPLEMENTATION
        + f"""
static volatile unsigned mode = {variant.mode};
extern "C" void entry(Hook hook) {{
    {select} = mode;
    if (current / 2 == 2) {{
        Guard cleanup{{hook}};
        raise_failure(current % 2);
    }}
    if (current / 2 == 1) {{
        Guard cleanup{{hook}};
    }}
    raise_failure(current % 2);
}}
"""
    )
    return Source(_HEADER, code, is_cxx=True)


def _build_source_provider(
    directory: Path, source: Source, compiler: str = "g++"
) -> dict[str, Any]:
    build = _build(directory, source, compiler=compiler)
    _compile_database(
        directory,
        "pilot.cpp",
        [build["compiler"], *build["flags"], "pilot.cpp", "-o", "libpilot.so"],
    )
    return build


def replay(root: Path, *, audit: bool = True) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = root / "released"
    old_digest = _build_source_provider(old, _provider(RELEASED, control=False))[
        "elf_sha256"
    ]
    client = compile_frozen_client(old, "client", _CLIENT)
    frozen_digest = sha256(client.read_bytes()).hexdigest()
    if observe_frozen_client(client, old) != RELEASED.observations:
        raise ValueError("released provider failed the frozen contract")

    rows = {}
    observed = {}
    for variant in VARIANTS:
        candidate = root / variant.name
        control = variant == RELEASED
        digest = _build_source_provider(candidate, _provider(variant, control=control))[
            "elf_sha256"
        ]
        if digest == old_digest:
            raise ValueError(f"{candidate}: candidate must change the provider")
        compact = observe_frozen_client(client, candidate)
        reference = observe_frozen_client(client, candidate, "audit") if audit else None
        if compact != variant.observations or (
            reference is not None and reference != (*compact, 1)
        ):
            raise ValueError(
                f"{candidate}: unexpected exception replay {compact}, {reference}"
            )
        observed[variant] = compact
        report_dir = root / f"compare-{variant.name}"
        report_dir.mkdir()
        binary = compare_stripped_cxx(
            old, candidate, report_dir, headers=False, expected=1
        )
        header = compare_stripped_cxx(
            old, candidate, report_dir, headers=True, expected=0
        )
        source = _compare(
            report_dir,
            "clang",
            "libpilot.so",
            source=True,
            language="c++",
            operands=(old, candidate),
        )
        for layer in (header, source):
            if layer["verdict"] != "NO_CHANGE" or layer["changes"]:
                raise ValueError(
                    f"{variant.name}: unexpected checker findings {layer['changes']}"
                )
        rows[variant.name] = {
            "observations": compact,
            "handlers": reference[-1] if reference is not None else None,
            "l0": binary["verdict"],
            "l2": header["verdict"],
            "l4_l5": source["verdict"],
        }

    if sha256(client.read_bytes()).hexdigest() != frozen_digest:
        raise ValueError("frozen caller changed during replay")
    # The processes are fresh, and the identical header gives the same caller on
    # every side. Reuse one execution per provider for all ordered native pairs.
    pairs = {
        f"{before.name}:{after.name}": observed[before] == observed[after]
        for before, after in product(VARIANTS, repeat=2)
    }
    return {
        "released": RELEASED.name,
        "client_sha256": frozen_digest,
        "rows": rows,
        "native_pairs": pairs,
    }


_BASE_CLIENT = r"""
#include "api.h"
#include <cstdio>
int main() {
    try {
        raise_error();
    } catch (const Failure& error) {
        std::printf("%d\n", error.code());
        return 0;
    } catch (...) {
        std::puts("0");
        return 0;
    }
    return 1;
}
"""


def _base_provider(access: Access, *, exported: bool, control: bool) -> Source:
    visibility = "" if exported else '__attribute__((visibility("hidden"))) '
    header = (
        "struct Anchor { virtual int anchor() const; };\n"
        "struct Failure { virtual int code() const; };\n"
        f"struct {visibility}Raised : Anchor, {access} Failure {{}};\n"
        'extern "C" __attribute__((visibility("default"))) Raised* factory();\n'
        'extern "C" void raise_error();\n'
    )
    code = (
        '#include "api.h"\n'
        "int Anchor::anchor() const { return 23; }\n"
        "int Failure::code() const { return 17; }\n"
        'extern "C" Raised* factory() { static Raised object; return &object; }\n'
        'extern "C" void raise_error() { '
        + ("volatile unsigned marker = 0; (void)marker; " if control else "")
        + "throw Raised{}; }\n"
    )
    return Source(header, code, is_cxx=True)


def replay_base_catches(root: Path, mode: str) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    exported = mode == EXPORTED_CATCH
    hashes = {}
    for access in ACCESS_MODES:
        initial = _build(
            root / access, _base_provider(access, exported=exported, control=False)
        )
        control = _build(
            root / f"control-{access}",
            _base_provider(access, exported=exported, control=True),
        )
        if initial["elf_sha256"] == control["elf_sha256"]:
            raise ValueError(f"{access}: control must change generated code")
        hashes[root / access] = initial["elf_sha256"]
        hashes[root / f"control-{access}"] = control["elf_sha256"]
    client = compile_frozen_client(root / Access.PUBLIC, "client", _BASE_CLIENT)
    digest = sha256(client.read_bytes()).hexdigest()
    native = {}
    for access in ACCESS_MODES:
        for folder in (root / access, root / f"control-{access}"):
            result = observe_frozen_client(client, folder)
            if result != (base_match(access),):
                raise ValueError(f"{folder}: unexpected exception match {result}")
            native[folder] = result[0]

    rows = {}
    for old, new in product(ACCESS_MODES, repeat=2):
        name = f"{old}-to-{new}"
        out = root / f"compare-{name}"
        out.mkdir()
        candidate = root / (f"control-{new}" if old == new else new)
        lost = old == Access.PUBLIC and new != Access.PUBLIC
        narrow = ACCESS_MODES.index(new) > ACCESS_MODES.index(old)
        elf_identical = hashes[root / old] == hashes[candidate]
        exported_loss = lost and exported
        binary_exit = 4 if exported_loss else 0 if elf_identical else 1
        header_exit = 4 if exported_loss else 2 if narrow else 0
        elf = compare_stripped_cxx(
            root / old, candidate, out, headers=False, expected=binary_exit
        )
        header = compare_stripped_cxx(
            root / old, candidate, out, headers=True, expected=header_exit
        )
        rtti_finding = (
            "rtti_inheritance_changed",
            "_ZTI6Raised",
            "public",
            "nonpublic",
        )
        header_finding = ("base_class_access_narrowed", "Raised", old.value, new.value)
        expected_elf = [rtti_finding] if exported_loss else []
        expected_header = [*expected_elf, header_finding] if narrow else expected_elf
        for report, expected in ((elf, expected_elf), (header, expected_header)):
            findings = [
                (
                    item["kind"],
                    item["symbol"],
                    item.get("old_value"),
                    item.get("new_value"),
                )
                for item in report["changes"]
            ]
            if sorted(findings) != sorted(expected):
                raise ValueError(
                    f"{name}: unexpected exception access diagnoses {findings}"
                )
        rows[name] = {
            "matches": (native[root / old], native[candidate]),
            "lost": lost,
            "elf_identical": elf_identical,
            "l0": elf["verdict"],
            "l2": header["verdict"],
        }
    if sha256(client.read_bytes()).hexdigest() != digest:
        raise ValueError("frozen handler executable changed during replay")
    return {"client_sha256": digest, "rows": rows}


_RETHROW_HEADER = """\
struct Failure { int payload; virtual int code() const; };
using Hook = void (*)(int);
extern "C" void entry(Hook hook);
"""

_RETHROW_CLIENT = r"""
#include "api.h"
#include <cstdio>
#include <exception>
static int events;
static int inner_phase;
static bool valid = true;
static void cleanup(int guard) {
    const int depth = std::uncaught_exceptions();
    ++events;
    valid &= guard == events && (depth == 0 || depth == 1);
    if (guard == 1) inner_phase = depth + 1;
    if (guard == 2) valid &= depth == 1;
}
int main() {
    try {
        entry(cleanup);
    } catch (const Failure& error) {
        if (!valid || events != 2 || std::uncaught_exceptions() != 0) return 2;
        std::printf("%d %d\n", error.code(), inner_phase);
        return 0;
    }
    return 1;
}
"""


def _rethrow_provider(variant: Rethrow, *, control: bool) -> Source:
    volatile_control = "volatile " if control else ""
    code = f"""\
#include "api.h"
int Failure::code() const {{ return payload; }}
static Failure error(int code) {{ Failure result; result.payload = code; return result; }}
static volatile unsigned mode = {variant.mode};
struct Guard {{
    Hook hook;
    int token;
    ~Guard() {{ if (hook) hook(token); }}
}};
extern "C" void entry(Hook hook) {{
    try {{ throw error(17); }}
    catch (const Failure&) {{
        {volatile_control}unsigned current = mode;
        Guard outer{{hook, 2}};
        {{
            Guard inner{{hook, 1}};
            if (current & 1) {{
                if (current & 2) throw error(29);
                throw;
            }}
        }}
        if (current & 2) throw error(29);
        throw;
    }}
}}
"""
    return Source(_RETHROW_HEADER, code, is_cxx=True)


def replay_nested_rethrow(root: Path, compiler: str = "g++") -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = root / "released"
    released = _build_source_provider(
        old, _rethrow_provider(RELEASED_RETHROW, control=False), compiler
    )
    client = compile_frozen_client(old, "client", _RETHROW_CLIENT, compiler=compiler)
    digest = sha256(client.read_bytes()).hexdigest()
    if observe_frozen_client(client, old) != RELEASED_RETHROW.observations:
        raise ValueError("released provider failed the nested rethrow contract")

    observations = {}
    comparisons = {}
    for variant in RETHROWS:
        candidate = root / variant.name
        control = variant == RELEASED_RETHROW
        built = _build_source_provider(
            candidate, _rethrow_provider(variant, control=control), compiler
        )
        if built["elf_sha256"] == released["elf_sha256"] or (
            built["header_sha256"] != released["header_sha256"]
        ):
            raise ValueError(
                f"{candidate}: expected different ELF and unchanged headers"
            )
        result = observe_frozen_client(client, candidate)
        if result != variant.observations:
            raise ValueError(f"{candidate}: unexpected frozen observation {result}")
        observations[variant.name] = result
        binary = compare_stripped_cxx(
            old, candidate, candidate, headers=False, expected=1
        )
        header = compare_stripped_cxx(
            old, candidate, candidate, headers=True, expected=0
        )
        source = _compare(
            candidate,
            "clang",
            "libpilot.so",
            source=True,
            language="c++",
            operands=(old, candidate),
        )
        for report in (header, source):
            if report["verdict"] != "NO_CHANGE" or report["changes"]:
                raise ValueError(
                    f"{candidate}: unexpected findings {report['changes']}"
                )
        comparisons[variant.name] = {
            "l0": binary["verdict"],
            "l2": header["verdict"],
            "l4_l5": source["verdict"],
        }

    if sha256(client.read_bytes()).hexdigest() != digest:
        raise ValueError("frozen rethrow executable changed during replay")
    pairs = {
        f"{before}:{after}": [old_code, new_code, old_phase, new_phase]
        for (before, (old_code, old_phase)), (after, (new_code, new_phase)) in product(
            observations.items(), repeat=2
        )
    }
    return {
        "client_sha256": digest,
        "compiler": compiler,
        "pairs": pairs,
        "comparisons": comparisons,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--compact", action="store_true", help="omit the catch count")
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    args.output.mkdir()
    result = {
        "hidden": replay(args.output / "hidden", audit=not args.compact),
        "nested_rethrow": replay_nested_rethrow(args.output / "nested-rethrow"),
        **{mode: replay_base_catches(args.output / mode, mode) for mode in CATCH_MODES},
    }
    (args.output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
