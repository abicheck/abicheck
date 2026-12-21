# SPDX-License-Identifier: Apache-2.0
"""Exercise two interacting options at a time against a frozen Linux client.

GCC and Clang build each provider. The scanner gets the stripped DSO and
the unchanged installed header, without the provider's private options.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.checkers.abicheck import CHECKER, snapshot, verify_release_evidence
from abiforge.run.compiler_option_interactions import dynamic_symbols
from abiforge.run.l2_mechanisms import _receipt
from abiforge.run.linux_calibration import release_sections
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_LIB = "liboption.so"
_CALL = "_Z4callPKNSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEEE"
_LEGACY = "_Z4callPKSs"
_ENTRY = "_Z5entryv"
_COMMON = ("-O2", "-g0", "-s", "-fPIC", "-shared", f"-Wl,-soname,{_LIB}")


@dataclass(frozen=True)
class Family:
    name: str
    is_cxx: bool
    header: str
    body: str
    # One frozen executable per import so a missing symbol cannot mask a second.
    clients: dict[str, str]

    @property
    def std(self) -> str:
        return "-std=c++17" if self.is_cxx else "-std=c17"

    @property
    def lang(self) -> str:
        return "c++" if self.is_cxx else "c"


_C = Family(
    "enum-packing",
    False,
    """enum State { idle, ready = 42 };
struct Message { char code; enum State state; unsigned int count; };
extern struct Message message;
int read_byte(unsigned int index);
""",
    """struct Message message = {'x', ready, 81};
int read_byte(unsigned int i) {
    return i < sizeof(message) ? ((unsigned char *)&message)[i] : -1;
}
""",
    {"read_byte": "read_byte(__builtin_offsetof(struct Message, count))"},
)
_CXX = Family(
    "dual-visibility",
    True,
    """#include <iosfwd>
__attribute__((visibility("default"))) int call(const std::string *);
int entry();
""",
    """int call(const std::string *) { return 15; }
int entry() { return 16; }
""",
    {_CALL: "call(nullptr)", _ENTRY: "entry()"},
)
_PRIVATE = Family(
    "private-string",
    True,
    'extern "C" __attribute__((visibility("default"))) int version();\n',
    """#include <string>
static volatile int private_width = sizeof(std::string);
int version() { return private_width > 0 ? 17 : 0; }
""",
    {"version": "version()"},
)
_FAMILIES = (_C, _CXX, _PRIVATE)


@dataclass(frozen=True)
class Build:
    key: str
    options: tuple[str, ...]
    exports: frozenset[str]
    client: dict[str, int | str]
    size: int | None = None


def _grid(family: Family) -> list[Build]:
    """LP64 little-endian layout and Itanium/libstdc++ names, independent of scans."""
    rows = []
    if family == _C:
        for cap, short in product((0, 1, 4), (False, True)):
            packing = (f"-fpack-struct={cap}",) if cap else ()
            flags = (*packing, *(("-fshort-enums",) if short else ()))
            # tag[1], state[1 or 4], count[4]. With pack=1, count starts
            # at byte 2 or 5. The bounded accessor never dereferences a
            # displaced field or reads out of bounds on the old client's behalf.
            size = (6 if short else 9) if cap == 1 else (8 if short else 12)
            read = -1 if size <= 8 else 0 if size == 9 else 81
            rows.append(
                Build(
                    f"pack{cap}-short{int(short)}",
                    flags,
                    frozenset(("read_byte", "message")),
                    {"read_byte": read},
                    size,
                )
            )
    else:
        for abi, visibility in product((1, 0), ("default", "hidden")):
            flags = (f"-D_GLIBCXX_USE_CXX11_ABI={abi}", f"-fvisibility={visibility}")
            exports = {_CALL if abi else _LEGACY}
            if visibility == "default":
                exports.add(_ENTRY)
            if family == _PRIVATE:
                exports = {"version"}
            clients = {
                key: value if key in exports else "unbound"
                for key, value in ((_CALL, 15), (_ENTRY, 16), ("version", 17))
                if key in family.clients
            }
            rows.append(
                Build(f"abi{abi}-{visibility}", flags, frozenset(exports), clients)
            )
    return rows


def _freeze(
    root: Path, compiler: str, family: Family, release: Path
) -> dict[str, Path]:
    frozen = {}
    for index, (symbol, call) in enumerate(family.clients.items()):
        path = root / f"client{index}"
        source = f'#include "api.h"\n#include <stdio.h>\nint main(void) {{ printf("%d\\n", {call}); }}\n'
        run(
            [
                compiler,
                family.std,
                "-O2",
                *_grid(family)[0].options,
                "-x",
                family.lang,
                "-",
                "-x",
                "none",
                "./" + _LIB,
                "-o",
                path,
            ],
            release,
            source,
        )
        imports = dynamic_symbols(path, "--undefined-only")
        if family.clients.keys() & imports.keys() != {symbol} or "message" in imports:
            raise ValueError(f"unexpected dependencies for {symbol}: {imports}")
        frozen[symbol] = path
    return frozen


def _execute(release: Path, clients: dict[str, Path]) -> dict[str, int | str]:
    results: dict[str, int | str] = {}
    for symbol, path in clients.items():
        result = run(
            [
                "env",
                "-i",
                "LC_ALL=C",
                "LD_BIND_NOW=1",
                f"LD_LIBRARY_PATH={release}",
                path,
            ],
            release,
            check=False,
        )
        if result.returncode == 0:
            results[symbol] = int(result.stdout)
        elif (
            result.returncode == 127 and f"undefined symbol: {symbol}" in result.stderr
        ):
            results[symbol] = "unbound"
        else:
            raise ValueError(f"unexpected loader failure: {result.stderr}")
    return results


def _provider(
    release: Path, compiler: str, family: Family, build: Build
) -> dict[str, Any]:
    release.mkdir()
    header = release / "api.h"
    header.write_text(family.header, encoding="utf-8")
    library = release / _LIB
    source = '#include "api.h"\n' + family.body
    if family == _PRIVATE:
        width = 32 if build.key.startswith("abi1-") else 8
        source += f"static_assert(sizeof(std::string) == {width});\n"
    run(
        [
            compiler,
            family.std,
            *_COMMON,
            *build.options,
            "-x",
            family.lang,
            "-",
            "-o",
            library,
        ],
        release,
        source,
    )
    release_sections(run(["readelf", "-SW", library], release).stdout)
    exports = dynamic_symbols(library, "--defined-only")
    if exports.keys() != build.exports:
        raise ValueError(
            f"{compiler} {family.name} {build.key}: unexpected exports {exports}"
        )
    size = int(exports["message"][2], 16) if family == _C else None
    if size != build.size:
        raise ValueError(f"{build.key}: expected {build.size} bytes, found {size}")
    return {
        "sha256": hashlib.sha256(library.read_bytes()).hexdigest(),
        "flags": list(build.options),
        "exports": sorted(exports),
        "size": size,
    }


def _scan(release: Path, compiler: str, family: Family, backend: str) -> AbiSnapshot:
    snap = snapshot(
        release / _LIB,
        [release / "api.h"],
        version=release.name,
        is_cxx=family.is_cxx,
        compiler=compiler,
        backend=backend,
        gcc_options=family.std,
        public_dump=True,
    )
    verify_release_evidence(snap, backend)
    if snap.build_source is not None:
        raise ValueError("unexpected build metadata in strict Linux L2 replay")
    return snap


def _replay_family(
    root: Path, compiler: str, family: Family, backend: str
) -> dict[str, Any]:
    root.mkdir(parents=True)
    identity = run([compiler, "--version"], root).stdout.splitlines()[0]
    target = run([compiler, "-dumpmachine"], root).stdout.strip()
    if not target.startswith("x86_64-") or "linux" not in target:
        raise ValueError(f"need Linux x86-64, got {target}")
    baseline, *replacements = _grid(family)
    folder = root / baseline.key
    old = _provider(folder, compiler, family, baseline)
    clients = _freeze(root, compiler, family, folder)
    old["client"] = _execute(folder, clients)
    before = _scan(folder, compiler, family, backend)
    entries = {baseline.key: old}
    for build in replacements:
        folder = root / build.key
        row = _provider(folder, compiler, family, build)
        row["client"] = _execute(folder, clients)
        after = _scan(folder, compiler, family, backend)
        row["checker"] = _receipt(CHECKER.judge(before, after))
        entries[build.key] = row
    return {
        "compiler": identity,
        "driver": compiler,
        "target": target,
        "header_sha256": hashlib.sha256(family.header.encode()).hexdigest(),
        "rows": entries,
    }


def _judge(family: Family, old: Build, new: Build, report: dict[str, Any]) -> str:
    required = {k for k, v in old.client.items() if new.client[k] != v}
    breaks = [f for f in report["findings"] if f["impact"] in {"BREAKING", "API_BREAK"}]
    if not required:
        if report["verdict"] not in {"NO_CHANGE", "COMPATIBLE"} or breaks:
            raise ValueError(f"false alarm on {family.name} {new.key}")
        return "TN"
    if report["verdict"] != "BREAKING":
        raise ValueError(f"missed break on {family.name} {new.key}")
    impacts = [f for f in breaks if f["impact"] == "BREAKING"]
    if family == _C:
        if not any(
            (f["kind"], f["symbol"], f["old_value"], f["new_value"])
            == ("SYMBOL_SIZE_CHANGED", "message", str(old.size), str(new.size))
            for f in impacts
        ):
            raise ValueError(f"wrong object or size for {new.key}")
    else:
        found = {
            f["symbol"]
            for f in impacts
            if f["kind"] in {"FUNC_REMOVED", "FUNC_VISIBILITY_CHANGED"}
        }
        if found != required:
            raise ValueError(
                f"wrong missing imports for {new.key}: expected {required}, got {found}"
            )
        if _CALL in required and not any(
            f["kind"] == "GLIBCXX_DUAL_ABI_CHANGED" for f in impacts
        ):
            raise ValueError(f"missing dual ABI evidence on {new.key}")
    return "TP"


def validate(replay: dict[str, Any], backend: str) -> dict[str, dict[str, int]]:
    """Recompute results from rows, rejecting missing controls and attribution drift."""
    if (
        backend not in {"castxml", "clang"}
        or replay["backend"] != backend
        or replay["common_flags"] != list(_COMMON)
        or replay["producers"].keys() != {"gcc", "clang"}
    ):
        raise ValueError("need both Linux L2 producers on the requested frontend")
    summary = {}
    for cc, campaigns in replay["producers"].items():
        counts: Counter[str] = Counter()
        if campaigns.keys() != {family.name for family in _FAMILIES}:
            raise ValueError("incomplete option campaign")
        for family in _FAMILIES:
            campaign = campaigns[family.name]
            rows = campaign["rows"]
            driver = {"gcc": "g++", "clang": "clang++"}[cc] if family.is_cxx else cc
            if (
                campaign["driver"] != driver
                or not campaign["compiler"]
                or not campaign["target"].startswith("x86_64-")
                or "linux" not in campaign["target"]
            ):
                raise ValueError(f"invalid producer for {cc} {family.name}")
            builds = _grid(family)
            if (
                rows.keys() != {b.key for b in builds}
                or campaign["header_sha256"]
                != hashlib.sha256(family.header.encode()).hexdigest()
            ):
                raise ValueError(f"wrong domain for {family.name}")
            for build in builds:
                row = rows[build.key]
                if not re.fullmatch(r"[0-9a-f]{64}", row["sha256"]):
                    raise ValueError("missing ELF identity")
                if (row["flags"], row["exports"], row["size"], row["client"]) != (
                    list(build.options),
                    sorted(build.exports),
                    build.size,
                    build.client,
                ):
                    raise ValueError(
                        f"invalid witness for {cc} {family.name} {build.key}"
                    )
                if build != builds[0]:
                    counts[_judge(family, builds[0], build, row["checker"])] += 1
        summary[cc] = dict(counts)
    return summary


def replay(root: Path, backend: str) -> dict[str, Any]:
    root = root.resolve()
    report: dict[str, Any] = {
        "backend": backend,
        "common_flags": list(_COMMON),
        "producers": {
            cc: {
                family.name: _replay_family(
                    root / cc / family.name,
                    cxx if family.is_cxx else cc,
                    family,
                    backend,
                )
                for family in _FAMILIES
            }
            for cc, cxx in (("gcc", "g++"), ("clang", "clang++"))
        },
    }
    report["counts"] = validate(report, backend)
    return report
