# SPDX-License-Identifier: Apache-2.0
"""Audit Itanium destructor exports and frozen virtual destruction/deallocation."""

from __future__ import annotations

import argparse
import json
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_destructors import (
    MASKS,
    POLICIES,
    SYMBOLS,
    exports,
    policy_name,
    traces,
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
struct VirtualPart { ~VirtualPart(); unsigned long word; };
struct Base : virtual VirtualPart {
    virtual ~Base();
    static void operator delete(void*, unsigned long) noexcept;
};
extern "C" Base* make_placement();
extern "C" Base* make_owned();
extern "C" Base* make_leaf();
extern "C" unsigned long trace();
extern "C" unsigned long deletion_size();
extern "C" void reset();
extern "C" void drain();
"""

_BODY = """\
static void step(unsigned event) { events = 10 * events + event; }
VirtualPart::~VirtualPart() { step(1); }
Base::~Base() { step(2); }
void Base::operator delete(void* ptr, unsigned long length) noexcept {
    size = length;
    if (mode & 2) {
        step(5);
        deferred = ptr;
    } else {
        step(4);
        ::operator delete(ptr);
    }
}
struct Derived : Base {
    bool is_placement;
    explicit Derived(bool flag) : is_placement(flag) {}
    __attribute__((noinline)) ~Derived() override {
        if (!is_placement || !(mode & 1)) step(3);
    }
};
struct Leaf : Derived {
    using Derived::Derived;
    ~Leaf() override { step(8); }
};
extern "C" Base* make_placement() {
    placement = ::operator new(sizeof(Derived));
    return new (placement) Derived(true);
}
extern "C" Base* make_owned() { return new Derived(false); }
extern "C" Base* make_leaf() { return new Leaf(false); }
extern "C" unsigned long deletion_size() { return size; }
extern "C" void reset() { events = 0; size = 0; }
extern "C" void drain() {
    ::operator delete(placement);
    placement = nullptr;
    ::operator delete(deferred);
    deferred = nullptr;
}
"""

_CLIENT = r"""
#include "api.h"
#include <cstdio>
#include <cstring>
#include <dlfcn.h>
int main(int argc, char** argv) {
    if (argc > 1 && std::strcmp(argv[1], "symbols") == 0) {
        void* lib = dlopen("./libpilot.so", RTLD_NOW);
        if (!lib) return 2;
        const char* names[] = {"_ZN7DerivedD0Ev", "_ZN7DerivedD1Ev", "_ZN7DerivedD2Ev"};
        for (const char* name : names) std::printf("%d ", dlsym(lib, name) != nullptr);
        dlclose(lib);
        return 0;
    }
    reset();
    Base* object = make_placement();
    object->~Base();
    unsigned long place = trace(), place_size = deletion_size();
    drain();
    reset();
    delete make_owned();
    unsigned long heap = trace(), heap_size = deletion_size();
    drain();
    std::printf("%lu %lu ", place, heap);
    if (argc > 1) {
        reset();
        delete make_leaf();
        std::printf("%lu %lu %lu %lu ", place_size, heap_size, trace(), deletion_size());
        drain();
    }
}
"""


def _link_witnesses(old: Path) -> list[Path]:
    # Taking the address creates an ordinary eager ELF relocation. The
    # witness never calls a destructor variant with a different signature.
    return [
        compile_frozen_client(
            old,
            f"symbol-{index}",
            f'extern "C" void variant(void*) asm("{symbol}");\n'
            "int main() { void (*volatile symbol)(void*) = &variant; return symbol ? 0 : 1; }\n",
        )
        for index, symbol in enumerate(SYMBOLS)
    ]


def _load_witnesses(
    witnesses: list[Path], candidate: Path, mask: int
) -> tuple[int, ...]:
    codes = []
    for witness, symbol, present in zip(witnesses, SYMBOLS, exports(mask), strict=True):
        run = subprocess.run(
            [witness], cwd=candidate, capture_output=True, text=True, timeout=10
        )
        if present and run.returncode == 0 and not run.stderr:
            codes.append(0)
        elif (
            not present
            and run.returncode == 127
            and f"undefined symbol: {symbol}" in run.stderr
        ):
            codes.append(127)
        else:
            raise ValueError(
                f"{candidate}: unexpected loader result for {symbol}: {run.returncode}, {run.stderr}"
            )
    return tuple(codes)


def _provider(omitted: bool, deferred: bool, *, control: bool = False) -> Source:
    implementation = (
        '#include "api.h"\n#include <new>\n'
        "static unsigned long events, size;\n"
        "static void* placement;\nstatic void* deferred;\n"
        f"static volatile unsigned mode = {int(omitted) + 2 * int(deferred)};\n"
        + _BODY
        + 'extern "C" unsigned long trace() { '
        + (
            "volatile unsigned long snapshot = events; return snapshot;"
            if control
            else "return events;"
        )
        + " }\n"
    )
    return Source(_HEADER, implementation, is_cxx=True)


def _compile(
    folder: Path, source: Source, *, mask: int = 7, compiler: str = "g++"
) -> dict[str, Any]:
    hidden = [
        f"{symbol};"
        for symbol, present in zip(SYMBOLS, exports(mask), strict=True)
        if not present
    ]
    flags: tuple[str, ...] = ()
    if hidden:
        script = folder.with_suffix(".map")
        script.write_text("{ local: " + " ".join(hidden) + " };\n", encoding="utf-8")
        flags = (f"-Wl,--version-script={script}",)
    return _build(folder, source, compiler=compiler, extra_flags=flags)


def _symbols(folder: Path) -> frozenset[str]:
    nm = subprocess.check_output(
        ["nm", "-D", "--defined-only", "-P", folder / "libpilot.so"],
        text=True,
        timeout=30,
    )
    return frozenset(line.split()[0] for line in nm.splitlines())


def _diagnostics(report: dict[str, Any]) -> list[dict[str, Any]]:
    fields = (
        "kind",
        "symbol",
        "description",
        "old_value",
        "new_value",
        "compatibility_decision",
    )
    return [{key: row.get(key) for key in fields} for row in report["changes"]]


def replay(root: Path, *, audit: bool = True) -> dict[str, Any]:
    root = root.resolve()
    root.mkdir()
    old = root / "released"
    baseline = _compile(old, _provider(False, False))
    old_exports = _symbols(old)
    if not set(SYMBOLS) <= old_exports:
        raise ValueError(f"missing released variants {set(SYMBOLS) - old_exports}")
    client = compile_frozen_client(old, "client", _CLIENT, extra_flags=("-ldl",))
    witnesses = _link_witnesses(old) if audit else []
    digests = {
        path: sha256(path.read_bytes()).hexdigest() for path in (client, *witnesses)
    }
    _compile_database(
        old,
        "pilot.cpp",
        [baseline["compiler"], *baseline["flags"], "pilot.cpp", "-o", "libpilot.so"],
    )
    released = traces(False, False)
    if observe_frozen_client(client, old, "audit") != released:
        raise ValueError("released provider does not satisfy the destruction contract")

    visibility = {}
    for mask in MASKS:
        candidate = root / f"exports-{mask}"
        build = _compile(
            candidate, _provider(False, False, control=mask == 7), mask=mask
        )
        if build["elf_sha256"] == baseline["elf_sha256"]:
            raise ValueError(f"{mask}: candidate must change the ELF")
        lost = {
            symbol
            for symbol, present in zip(SYMBOLS, exports(mask), strict=True)
            if not present
        }
        actual = observe_frozen_client(client, candidate, "symbols")
        trace = observe_frozen_client(client, candidate, *(("audit",) if audit else ()))
        if (
            actual != exports(mask)
            or _symbols(candidate) != old_exports - lost
            or trace != (released if audit else released[:2])
        ):
            raise ValueError(
                f"{mask}: wrong exports or virtual destruction trace: {actual}, {trace}"
            )
        out = root / f"compare-exports-{mask}"
        out.mkdir()
        report = compare_stripped_cxx(
            old, candidate, out, headers=False, expected=4 if lost else 1
        )
        removed = {
            f["symbol"]
            for f in report["changes"]
            if f["kind"] == "func_removed_elf_only"
        }
        if removed != lost:
            raise ValueError(f"{mask}: unexpected ELF removals {removed}")
        visibility[str(mask)] = {
            "symbols": actual,
            "virtual_lifetime": trace,
            "linked_clients": _load_witnesses(witnesses, candidate, mask)
            if audit
            else None,
            "l0": report["verdict"],
            "diagnostics": _diagnostics(report),
        }

    hidden = {}
    observed = {}
    for omitted, deferred in POLICIES:
        name = policy_name(omitted, deferred)
        candidate = root / name
        info = _compile(
            candidate, _provider(omitted, deferred, control=not (omitted or deferred))
        )
        _compile_database(
            candidate,
            "pilot.cpp",
            [info["compiler"], *info["flags"], "pilot.cpp", "-o", "libpilot.so"],
        )
        expected = traces(omitted, deferred)
        compact = observe_frozen_client(client, candidate)
        reference = observe_frozen_client(client, candidate, "audit") if audit else None
        if compact != expected[:2] or (reference is not None and reference != expected):
            raise ValueError(
                f"{name}: unexpected ownership observations {compact}, {reference}"
            )
        if _symbols(candidate) != old_exports:
            raise ValueError(f"{name}: hidden edits changed the ELF exports")
        out = root / f"compare-{name}"
        out.mkdir()
        elf = compare_stripped_cxx(old, candidate, out, headers=False, expected=1)
        header = compare_stripped_cxx(old, candidate, out, headers=True, expected=0)
        source = _compare(
            out,
            "clang",
            "libpilot.so",
            source=True,
            language="c++",
            operands=(old, candidate),
        )
        if any(r["verdict"] != "NO_CHANGE" or r["changes"] for r in (header, source)):
            raise ValueError(f"{name}: hidden edits now have header or source findings")
        observed[name] = compact
        hidden[name] = {
            "compact": compact,
            "reference": reference,
            "l0": elf["verdict"],
            "l2": header["verdict"],
            "l4_l5": source["verdict"],
        }
    if any(
        sha256(path.read_bytes()).hexdigest() != digest
        for path, digest in digests.items()
    ):
        raise ValueError("a frozen destruction caller changed during replay")
    pairs = {
        f"{old_name}:{new_name}": a != b
        for old_name, a in observed.items()
        for new_name, b in observed.items()
    }
    return {
        "visibility": visibility,
        "hidden": hidden,
        "hidden_pairs": pairs,
        "client_sha256": digests[client],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--compact", action="store_true", help="omit extra destruction and size audits"
    )
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    result = replay(args.output, audit=not args.compact)
    (args.output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
