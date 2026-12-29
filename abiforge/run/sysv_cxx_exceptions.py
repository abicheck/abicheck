# SPDX-License-Identifier: Apache-2.0
"""Replay exception matching and cleanup timing in a frozen GCC executable."""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterable
from hashlib import sha256
from itertools import product
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_exceptions import (
    ACCESS_MODES,
    CATCH_MODES,
    DESTRUCTION_MODES,
    EXPORTED_CATCH,
    RELEASED,
    RELEASED_RETENTION,
    RELEASED_RETHROW,
    RETENTIONS,
    RETHROWS,
    VARIANTS,
    Access,
    Destruction,
    Retention,
    Rethrow,
    Variant,
    base_match,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.c_contract_evidence import _compare, _compile_database
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_elf_versions import _readelf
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
    directory: Path,
    source: Source,
    compiler: str = "g++",
    *,
    flags: tuple[str, ...] = (),
) -> dict[str, Any]:
    build = _build(directory, source, compiler=compiler, extra_flags=flags)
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


def _replay_exception_matrix(
    root: Path,
    compiler: str,
    client_source: str,
    released_source: Source,
    released_observation: tuple[int, int],
    candidates: Iterable[tuple[str, Source, tuple[int, int]]],
    *,
    client_flags: tuple[str, ...] = (),
    export_map: str | None = None,
    link_provider: bool = True,
    compare_rethrow: bool = False,
) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    provider_flags: tuple[str, ...] = ()
    if export_map is not None:
        script = root / "exports.map"
        script.write_text(export_map, encoding="utf-8")
        provider_flags = (f"-Wl,--version-script={script}",)
    old = root / "released"
    released = _build_source_provider(
        old, released_source, compiler, flags=provider_flags
    )
    client = compile_frozen_client(
        old,
        "client",
        client_source,
        compiler=compiler,
        extra_flags=client_flags,
        link_provider=link_provider,
    )
    if not link_provider and "libpilot.so" in _readelf(client, "--dynamic"):
        raise ValueError(f"{client}: unexpected startup dependency on libpilot.so")
    digest = sha256(client.read_bytes()).hexdigest()
    if observe_frozen_client(client, old) != released_observation:
        raise ValueError("released provider failed the exception contract")

    observations = {}
    comparisons = {}
    for name, implementation, expected in candidates:
        candidate = root / name
        built = _build_source_provider(
            candidate, implementation, compiler, flags=provider_flags
        )
        if built["elf_sha256"] == released["elf_sha256"] or (
            built["header_sha256"] != released["header_sha256"]
        ):
            raise ValueError(
                f"{candidate}: expected different ELF and unchanged headers"
            )
        result = observe_frozen_client(client, candidate)
        if result != expected:
            raise ValueError(f"{candidate}: unexpected frozen observation {result}")
        observations[name] = result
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
        if header["verdict"] != "NO_CHANGE" or header["changes"]:
            raise ValueError(
                f"{candidate}: unexpected header findings {header['changes']}"
            )
        expected_changes = []
        if compare_rethrow and result != released_observation:

            def cleanup(observation: tuple[int, int]) -> str:
                payload, phase = observation
                inner = "normal" if phase == 1 else "unwind"
                return f"Failure.code()={payload}; cleanup=[1/{inner}, 2/unwind]"

            expected_changes = [
                (
                    "source_parameter_effect_changed",
                    "entry",
                    "exception cleanup schedule",
                    cleanup(released_observation),
                    cleanup(result),
                )
            ]
        if (
            source["verdict"]
            != ("COMPATIBLE_WITH_RISK" if expected_changes else "NO_CHANGE")
            or [
                (
                    item["kind"],
                    item["symbol"],
                    item["field_name"],
                    item["old_value"],
                    item["new_value"],
                )
                for item in source["changes"]
            ]
            != expected_changes
        ):
            raise ValueError(f"{candidate}: unexpected findings {source['changes']}")
        comparisons[name] = {
            "l0": binary["verdict"],
            "l2": header["verdict"],
            "l4_l5": source["verdict"],
            **({"source_diagnostics": source["changes"]} if compare_rethrow else {}),
        }

    if sha256(client.read_bytes()).hexdigest() != digest:
        raise ValueError("frozen exception client changed during replay")
    pairs = {
        f"{before}:{after}": [
            value for pair in zip(old, new, strict=True) for value in pair
        ]
        for (before, old), (after, new) in product(observations.items(), repeat=2)
    }
    return {
        "client_sha256": digest,
        "compiler": compiler,
        "pairs": pairs,
        "comparisons": comparisons,
    }


def replay_nested_rethrow(root: Path, compiler: str = "g++") -> dict[str, Any]:
    return _replay_exception_matrix(
        root,
        compiler,
        _RETHROW_CLIENT,
        _rethrow_provider(RELEASED_RETHROW, control=False),
        RELEASED_RETHROW.observations,
        (
            (
                v.name,
                _rethrow_provider(v, control=v == RELEASED_RETHROW),
                v.observations,
            )
            for v in RETHROWS
        ),
        compare_rethrow=True,
    )


_RETENTION_HEADER = """\
using Hook = void (*)(unsigned);
struct Failure {
    unsigned selector;
    Hook on_destroy;
    ~Failure();
};
extern "C" void entry(unsigned selector, Hook on_destroy);
extern "C" void drain(unsigned selector);
"""

_RETENTION_CLIENT = r"""
#include "api.h"
#include <cstdio>
#include <exception>
static unsigned destructions[2];
static bool valid = true;
static void destroyed(unsigned selector) {
    if (selector >= 2) { valid = false; return; }
    ++destructions[selector];
}
static bool probe(unsigned selector, bool& retained) {
    std::exception_ptr primary, copy;
    try {
        entry(selector, destroyed);
    } catch (const Failure& failure) {
        if (failure.selector != selector || failure.on_destroy != destroyed) return false;
        primary = std::current_exception();
        copy = primary;
    } catch (...) { return false; }
    if (!copy || destructions[selector] != 0) return false;
    primary = {};
    if (destructions[selector] != 0) return false;
    copy = {};
    retained = destructions[selector] == 0;
    drain(selector);
    return valid && destructions[selector] == 1;
}
int main() {
    bool first, second;
    if (!probe(0, first) || !probe(1, second)) return 1;
    if (destructions[0] != 1 || destructions[1] != 1) return 2;
    std::printf("%d %d\n", first, second);
}
"""


def _retention_provider(variant: Retention, *, control: bool) -> Source:
    volatile_control = "volatile " if control else ""
    code = f"""\
#include "api.h"
#include <exception>
Failure::~Failure() {{ on_destroy(selector); }}
static std::exception_ptr retained[2];
static volatile unsigned mode = {variant.mode};
extern "C" void entry(unsigned selector, Hook on_destroy) {{
    if (selector >= 2) return;
    {volatile_control}unsigned current = mode;
    try {{ throw Failure{{selector, on_destroy}}; }}
    catch (const Failure&) {{
        if (current & (2U >> selector)) retained[selector] = std::current_exception();
        throw;
    }}
}}
extern "C" void drain(unsigned selector) {{
    if (selector < 2) retained[selector] = {{}};
}}
"""
    return Source(_RETENTION_HEADER, code, is_cxx=True)


def replay_exception_retention(root: Path, compiler: str = "g++") -> dict[str, Any]:
    return _replay_exception_matrix(
        root,
        compiler,
        _RETENTION_CLIENT,
        _retention_provider(RELEASED_RETENTION, control=False),
        RELEASED_RETENTION.observations,
        (
            (
                v.name,
                _retention_provider(v, control=v == RELEASED_RETENTION),
                v.observations,
            )
            for v in RETENTIONS
        ),
    )


_THREAD_HEADER = """\
using Hook = void (*)();
struct Failure {
    int payload;
    Hook on_destroy;
    ~Failure();
};
extern "C" void entry(Hook on_destroy);
extern "C" void drain(bool worker);
"""

_THREAD_CLIENT = r"""
#include "api.h"
#include <cstdio>
#include <exception>
#include <thread>
#include <utility>
static thread_local bool worker_thread;
static int calls, phase, observed_thread, observed_phase;
static void destroyed() {
    ++calls;
    observed_thread = worker_thread ? 1 : 2;
    observed_phase = phase;
}
int main() {
    std::exception_ptr original;
    try { entry(destroyed); }
    catch (const Failure&) { original = std::current_exception(); }
    catch (...) { return 1; }
    if (!original || calls != 0) return 2;

    bool caught = false;
    std::thread worker([owned = std::move(original), &caught]() mutable {
        worker_thread = true;
        try { std::rethrow_exception(owned); }
        catch (const Failure& failure) { caught = failure.payload == 17; }
        catch (...) {}
        if (calls != 0) caught = false;
        phase = 1;
        owned = {};
        phase = 2;
        drain(true);
    });
    worker.join();
    phase = 3;
    drain(false);
    if (original || !caught || calls != 1) return 3;
    std::printf("%d %d\n", observed_thread, observed_phase);
}
"""


def _destruction_provider(variant: Destruction, *, control: bool) -> Source:
    volatile_control = "volatile " if control else ""
    code = f"""\
#include "api.h"
#include <exception>
Failure::~Failure() {{ on_destroy(); }}
static std::exception_ptr retained;
static volatile unsigned mode = {variant.value};
extern "C" void entry(Hook on_destroy) {{
    {volatile_control}unsigned current = mode;
    try {{ throw Failure{{17, on_destroy}}; }}
    catch (const Failure&) {{
        if (current != 0) retained = std::current_exception();
        throw;
    }}
}}
extern "C" void drain(bool worker) {{
    if (mode == (worker ? 1U : 2U)) retained = {{}};
}}
"""
    return Source(_THREAD_HEADER, code, is_cxx=True)


def replay_exception_destruction_thread(
    root: Path, compiler: str = "g++"
) -> dict[str, Any]:
    released = Destruction.WORKER_DROP
    return _replay_exception_matrix(
        root,
        compiler,
        _THREAD_CLIENT,
        _destruction_provider(released, control=False),
        released.observations,
        (
            (v.label, _destruction_provider(v, control=v == released), v.observations)
            for v in DESTRUCTION_MODES
        ),
        client_flags=("-pthread",),
        export_map="""\
{
    global: entry; drain; _ZN7FailureD1Ev; _ZN7FailureD2Ev; _ZTI7Failure; _ZTS7Failure;
    local: *;
};
""",
    )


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
        "exception_retention": replay_exception_retention(args.output / "retention"),
        "exception_destruction_thread": replay_exception_destruction_thread(
            args.output / "destruction-thread"
        ),
        **{mode: replay_base_catches(args.output / mode, mode) for mode in CATCH_MODES},
    }
    (args.output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
