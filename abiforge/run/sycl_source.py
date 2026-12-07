"""Exercise L4 replay of a real two-pass DPC++ build using its compile DB."""

from __future__ import annotations

import json
import shlex
from dataclasses import dataclass
from pathlib import Path

from abiforge.run.sycl_dpcpp import _compile
from abiforge.run.sycl_toolchains import SyclToolchain, record

_HOST_FINDINGS = {
    ("PUBLIC_MACRO_VALUE_CHANGED", "SYCL_CLIENT_FACTOR"),
    ("INLINE_BODY_CHANGED", "client_value"),
}
_DEVICE_FINDINGS = {
    (kind, f"{symbol} [SYCL device spir64]") for kind, symbol in _HOST_FINDINGS
}
SOURCE_REPLAY_KINDS = frozenset(kind for kind, _ in _HOST_FINDINGS)


@dataclass(frozen=True)
class ReplayEdit:
    name: str
    host: int
    device: int
    flags: tuple[str, ...] = ()

    @property
    def expected(self) -> set[tuple[str, str]]:
        return (_HOST_FINDINGS if self.host != 2 else set()) | (
            _DEVICE_FINDINGS if self.device != 6 else set()
        )


SOURCE_REPLAY_EDITS = (
    ReplayEdit("host_source_replay", host=3, device=6),
    ReplayEdit(
        "device_source_replay",
        host=2,
        device=9,
        flags=("--offload-new-driver", "-fsycl-targets=spir64", "-sycl-std=2020"),
    ),
    ReplayEdit("host_and_device_source_replay", host=3, device=9),
    ReplayEdit("unchanged_source_replay", host=2, device=6),
)

_HEADER = """#pragma once
extern "C" int campaign_anchor();
#ifdef __SYCL_DEVICE_ONLY__
#define SYCL_CLIENT_FACTOR {device}
inline constexpr int client_value() {{ return {device}; }}
#else
#define SYCL_CLIENT_FACTOR {host}
inline constexpr int client_value() {{ return {host}; }}
#endif
"""
_CLIENT = """#include "public.hpp"
static_assert(SYCL_LANGUAGE_VERSION >= 202012L);
#ifdef __SYCL_DEVICE_ONLY__
static_assert(SYCL_CLIENT_FACTOR == {device});
static_assert(client_value() == {device});
#else
static_assert(SYCL_CLIENT_FACTOR == {host});
static_assert(client_value() == {host});
#endif
"""


def judge_source_replay(
    edit: ReplayEdit, root: Path, toolchain: SyclToolchain
) -> list[str]:
    """Compare persisted source evidence after testing both compiler contexts."""
    from abicheck.serialization import load_snapshot, save_snapshot
    from abiforge.checkers.abicheck import CHECKER, snapshot

    snapshots = {}
    problems = []
    root = root.resolve()
    for side, host, device in (("old", 2, 6), ("new", edit.host, edit.device)):
        directory = root / side
        src = directory / "src"
        src.mkdir(parents=True)
        header = src / "public.hpp"
        header.write_text(_HEADER.format(device=device, host=host))
        (src / "provider.cpp").write_text(
            '#include "public.hpp"\nextern "C" int campaign_anchor() { return 1; }\n'
        )
        (src / "client.cpp").write_text(_CLIENT.format(device=device, host=host))
        _compile(toolchain.command(*edit.flags, "-fsyntax-only", "client.cpp"), src)
        obj = src / "provider.o"
        compiler = toolchain.command(
            *edit.flags, "-fPIC", "-c", "provider.cpp", "-o", obj.name
        )
        _compile(compiler, src)
        library = directory / "libprovider.so"
        _compile(
            toolchain.command(*edit.flags, "-shared", str(obj), "-o", str(library)), src
        )
        build_info = directory / "compile_commands.json"
        build_info.write_text(
            json.dumps(
                [
                    {
                        "directory": str(src),
                        "file": "provider.cpp",
                        "output": obj.name,
                        "arguments": compiler,
                    }
                ]
            )
        )
        snap = snapshot(
            library,
            [header],
            version=side,
            is_cxx=True,
            backend="clang",
            compiler=toolchain.cxx,
            gcc_options=shlex.join((*toolchain.flags, *edit.flags)),
            build_info=build_info,
            sources=directory,
        )
        saved = directory / "snapshot.json"
        save_snapshot(snap, saved)
        snapshots[side] = load_snapshot(saved)

    if "-sycl-std=2020" in edit.flags:
        for side, snap in snapshots.items():
            build = snap.build_source.build_evidence if snap.build_source else None
            if build is None or not any(
                "-sycl-std=2020" in unit.abi_relevant_flags
                for unit in build.compile_units
            ):
                problems.append(
                    f"{side} snapshot omitted the explicit SYCL language mode"
                )

    result = CHECKER.judge(snapshots["old"], snapshots["new"])
    relevant = {
        (finding.kind, finding.symbol)
        for finding in result.findings
        if finding.kind in SOURCE_REPLAY_KINDS
    }
    if relevant != edit.expected:
        problems.append(
            f"source findings {sorted(relevant)} != {sorted(edit.expected)}"
        )
    expected_verdict = "API_BREAK" if edit.expected else "NO_CHANGE"
    if result.verdict != expected_verdict:
        problems.append(f"verdict {result.verdict} != {expected_verdict}")
    record(
        toolchain,
        edit.name,
        expected={kind for kind, _ in edit.expected},
        kinds=result.kinds,
        verdict=result.verdict,
        passed=not problems,
    )
    return problems
