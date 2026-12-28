# SPDX-License-Identifier: Apache-2.0
"""Replay a frozen base handler against declared diamond inheritance edits."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from hashlib import sha256
from itertools import product
from pathlib import Path
from typing import Any

from abiforge.checkers.abicheck_readers import (
    elf_export_names,
    report_has_l2_header_evidence,
    snapshot_direct_bases,
)
from abiforge.model.calibration import Source
from abiforge.model.sysv_cxx_exceptions import (
    ACCESS_DIAMONDS,
    ACCESS_MODES,
    CATCH_DIAMONDS,
    FULL_DIAMONDS,
    JOINT_DIAMONDS,
    OUTER_ACCESS_DIAMONDS,
    RANKED_ACCESS_DIAMONDS,
    RANKED_JOINT_DIAMONDS,
    Access,
    CatchDiamond,
    DiamondAxis,
    full_diamond_runtime_basis,
    joint_diamond_basis,
    outer_access_diamond_basis,
    ranked_access_diamond_basis,
    ranked_joint_diamond_basis,
)
from abiforge.run.c_abi_l2 import _cli, native_glibc_version
from abiforge.run.linux_calibration import _build
from abiforge.run.sysv_cxx_reports import (
    compare_stripped_cxx,
    compile_frozen_client,
    observe_frozen_client,
)

_BRANCHES = ("Left", "Right")
_DiamondPair = tuple[CatchDiamond, CatchDiamond]
_Diagnostic = tuple[str, str, str, str, str]
_DIAGNOSTIC_FIELDS = ("kind", "symbol", "old_value", "new_value", "description")
_EXPORTS = {
    "factory",
    "raise_error",
    "same_base",
    "_ZNK7Failure4codeEv",
    "_ZN7FailureD0Ev",
    "_ZN7FailureD1Ev",
    "_ZN7FailureD2Ev",
    "_ZTI7Failure",
    "_ZTS7Failure",
    "_ZTV7Failure",
}

_CLIENT = r"""
#include "api.h"
#include <cstdio>
int main() {
    try { raise_error(); }
    catch (const Failure& base) {
        std::printf("%d %d\n", base.code(), same_base());
        return 0;
    }
    catch (...) {
        std::printf("0 %d\n", same_base());
        return 0;
    }
    return 1;
}
"""


def _provider(
    layout: CatchDiamond, *, control: bool, friend_raised: bool, outer_access: bool
) -> Source:
    hidden = '__attribute__((visibility("hidden")))'
    header = "struct Failure { virtual int code() const; virtual ~Failure(); };\n"
    # The most-derived constructor and destructor can reach a private virtual base
    # through friendship. The catch still uses the public-base relation.
    friend = "friend struct Raised; " if friend_raised else ""
    for name, virtual, access in zip(
        _BRANCHES, layout.topology, layout.access, strict=True
    ):
        parent = "virtual Failure" if virtual else "Failure"
        header += (
            f"struct {hidden} {name} : {access} {parent} {{ {friend}int data; "
            "const Failure* failure() const { return this; } };\n"
        )
    member_probe = (
        "static int base_identity(Raised* value) { "
        "return static_cast<Left*>(value)->failure() == static_cast<Right*>(value)->failure(); }"
        if outer_access
        else ""
    )
    header += (
        f"struct {hidden} Raised : {layout.left_outer} Left, {layout.right_outer} Right "
        f"{{{member_probe}}};\n"
        'extern "C" __attribute__((visibility("default"))) Raised* factory();\n'
        'extern "C" void raise_error();\n'
        'extern "C" int same_base();\n'
    )
    rewrite = "volatile int payload = 17; return payload;" if control else "return 17;"
    same_base = (
        "    return Raised::base_identity(factory());"
        if outer_access
        else """\
    Raised* value = factory();
    const Failure* left = static_cast<Left*>(value)->failure();
    const Failure* right = static_cast<Right*>(value)->failure();
    return left == right;"""
    )
    code = f"""\
#include "api.h"
#include <typeinfo>
int Failure::code() const {{ {rewrite} }}
Failure::~Failure() = default;
namespace {{
struct SingleBase : Failure {{}};
// Keep the dependency on single-inheritance RTTI in every provider.
[[gnu::used]] const std::type_info* const si_anchor = &typeid(SingleBase);
}}
extern "C" Raised* factory() {{ static Raised value; return &value; }}
extern "C" void raise_error() {{ throw Raised{{}}; }}
extern "C" int same_base() {{
{same_base}
}}
"""
    return Source(header, code, is_cxx=True)


def _topology(directory: Path, frontend: str) -> CatchDiamond:
    snapshot = directory / "headers.json"
    _cli(
        "dump",
        directory / "libpilot.so",
        "--depth",
        "headers",
        "-H",
        directory / "api.h",
        "--set",
        "compile.lang=c++",
        "--set",
        f"compile.frontend={frontend}",
        "-o",
        snapshot,
        expected_report=snapshot,
    )
    graph = snapshot_direct_bases(snapshot, ("Raised", *_BRANCHES))
    outer = graph["Raised"]
    if len(outer) != len(_BRANCHES) or any(
        (name, virtual) != (branch, False) or access not in ACCESS_MODES
        for (name, virtual, access), branch in zip(outer, _BRANCHES, strict=True)
    ):
        raise ValueError(f"{snapshot}: unexpected diamond branches {graph['Raised']}")
    for name in _BRANCHES:
        edges = graph[name]
        if (
            len(edges) != 1
            or edges[0][0] != "Failure"
            or edges[0][2] not in ACCESS_MODES
        ):
            raise ValueError(f"{snapshot}: {name} has unexpected bases {edges}")
    left, right = graph["Left"][0], graph["Right"][0]
    return CatchDiamond(
        left[1],
        right[1],
        Access(left[2]),
        Access(right[2]),
        Access(outer[0][2]),
        Access(outer[1][2]),
    )


def _narrowed_access(old: CatchDiamond, new: CatchDiamond) -> set[tuple[str, str, str]]:
    return {
        (branch, str(before), str(after))
        for branch, before, after in zip(_BRANCHES, old.access, new.access, strict=True)
        if ACCESS_MODES.index(before) < ACCESS_MODES.index(after)
    }


def _outer_diagnostics(old: CatchDiamond, new: CatchDiamond) -> tuple[_Diagnostic, ...]:
    return tuple(
        (
            "base_class_access_narrowed",
            "Raised",
            str(before),
            str(after),
            f"Base class access narrowed: Raised: base {branch} {before} → {after}",
        )
        for branch, before, after in zip(
            _BRANCHES, old.outer_access, new.outer_access, strict=True
        )
        if ACCESS_MODES.index(before) < ACCESS_MODES.index(after)
    )


def _edge_findings(
    axis: DiamondAxis, old: CatchDiamond, new: CatchDiamond
) -> tuple[str, int, set[tuple[str, str, str]]]:
    if axis in {DiamondAxis.ACCESS, DiamondAxis.RANKED_ACCESS}:
        narrowed = _narrowed_access(old, new)
        return "base_class_access_narrowed", 2 if narrowed else 0, narrowed
    changed = {
        (branch, "['Failure']" if before else "[]", "['Failure']" if after else "[]")
        for branch, before, after in zip(
            _BRANCHES, old.topology, new.topology, strict=True
        )
        if before != after
    }
    return "base_class_virtual_changed", 4 if changed else 0, changed


def _diagnostics(old: CatchDiamond, new: CatchDiamond) -> tuple[_Diagnostic, ...]:
    rows: list[_Diagnostic] = []
    for branch, before, after in zip(
        _BRANCHES, old.topology, new.topology, strict=True
    ):
        if before != after:
            old_virtual = "['Failure']" if before else "[]"
            new_virtual = "['Failure']" if after else "[]"
            direction = "became" if after else "lost"
            # The hierarchy row describes the non-virtual list, whose values are reversed.
            rows.extend(
                (
                    (
                        "type_base_changed",
                        branch,
                        new_virtual,
                        old_virtual,
                        f"Base classes changed: {branch}",
                    ),
                    (
                        "base_class_virtual_changed",
                        branch,
                        old_virtual,
                        new_virtual,
                        f"Base class virtual inheritance changed: {branch} — {direction} virtual: ['Failure']",
                    ),
                )
            )
    for branch, old_access, new_access in sorted(_narrowed_access(old, new)):
        rows.append(
            (
                "base_class_access_narrowed",
                branch,
                old_access,
                new_access,
                f"Base class access narrowed: {branch}: base Failure {old_access} → {new_access}",
            )
        )
    return (*rows, *_outer_diagnostics(old, new))


def _diagnostic_representatives(
    pairs: tuple[_DiamondPair, ...],
) -> dict[_DiamondPair, _DiamondPair]:
    first: dict[
        tuple[tuple[int, int], tuple[int, int], tuple[_Diagnostic, ...]], _DiamondPair
    ] = {}
    representatives: dict[_DiamondPair, _DiamondPair] = {}
    for old, new in pairs:
        key = (old.observes, new.observes, _diagnostics(old, new))
        representatives[old, new] = first.setdefault(key, (old, new))
    return representatives


def _compare_diagnostics(
    old: Path, new: Path, output: Path, before: CatchDiamond, after: CatchDiamond
) -> dict[str, Any]:
    required = _diagnostics(before, after)
    code, verdict = (
        (4, "BREAKING")
        if before.topology != after.topology
        else (2, "API_BREAK")
        if required
        else (0, "NO_CHANGE")
    )
    _cli(
        "compare",
        old / "headers.json",
        new / "headers.json",
        "-o",
        f"json={output}",
        expected=code,
        expected_report=output,
    )
    report = json.loads(output.read_text(encoding="utf-8"))
    if not report_has_l2_header_evidence(report) or report["verdict"] != verdict:
        raise ValueError(f"{output}: unexpected L2 evidence or verdict")
    observed = [
        tuple(item.get(field) for field in _DIAGNOSTIC_FIELDS)
        for item in report["changes"]
    ]
    if Counter(observed) != Counter(required):
        raise ValueError(f"{output}: expected {required}, observed {observed}")
    return {
        "verdict": verdict,
        "diagnostics": [
            dict(zip(_DIAGNOSTIC_FIELDS, row, strict=True)) for row in required
        ],
    }


def _build_diamond_provider(
    directory: Path,
    layout: CatchDiamond,
    axis: DiamondAxis,
    compiler: str,
    flags: tuple[str, ...],
    *,
    control: bool,
) -> str:
    full_outer = axis in {DiamondAxis.OUTER_ACCESS, DiamondAxis.FULL_RUNTIME}
    artifact = _build(
        directory,
        _provider(
            layout,
            control=control,
            outer_access=full_outer,
            friend_raised=full_outer
            or axis in {DiamondAxis.RANKED_ACCESS, DiamondAxis.RANKED_JOINT},
        ),
        compiler=compiler,
        extra_flags=flags,
    )
    if elf_export_names(directory / "libpilot.so")[1] != _EXPORTS:
        raise ValueError(f"{directory}: unexpected ELF export set")
    return str(artifact["elf_sha256"])


def _export_flags(root: Path) -> tuple[str, ...]:
    script = root / "exports.map"
    script.write_text(
        "{ global: " + "; ".join(sorted(_EXPORTS)) + "; local: *; };\n",
        encoding="utf-8",
    )
    return (f"-Wl,--version-script={script}",)


def _replay_full_diamond(root: Path, compiler: str, frontend: str) -> dict[str, Any]:
    """Build each replacement once and factor old/new replay through its trace."""
    axis = DiamondAxis.FULL_RUNTIME
    root = root.resolve()
    root.mkdir()
    flags = _export_flags(root)
    representatives = full_diamond_runtime_basis()
    released = representatives[-1]
    old = root / released.case_name(axis)
    release_digest = _build_diamond_provider(
        old, released, axis, compiler, flags, control=False
    )
    client = compile_frozen_client(old, "client", _CLIENT, compiler=compiler)
    digest = sha256(client.read_bytes()).hexdigest()
    observed = {}
    for layout in FULL_DIAMONDS:
        name = layout.case_name(axis)
        provider = root / name
        if layout != released:
            _build_diamond_provider(
                provider, layout, axis, compiler, flags, control=False
            )
        trace = observe_frozen_client(client, provider)
        if trace != layout.observes:
            raise ValueError(
                f"{name}: modeled trace {layout.observes} disagrees with the frozen client {trace}"
            )
        observed[name] = trace

    controls = {}
    for layout in representatives:
        label = layout.case_name(axis)
        provider = root / label
        control = root / f"control-{label}"
        baseline = (
            release_digest
            if layout == released
            else sha256((provider / "libpilot.so").read_bytes()).hexdigest()
        )
        rewritten = _build_diamond_provider(
            control, layout, axis, compiler, flags, control=True
        )
        if (
            rewritten == baseline
            or observe_frozen_client(client, control) != observed[label]
        ):
            raise ValueError(
                f"{control}: rewrite did not preserve the old-client trace"
            )
        for target in (provider, control):
            if _topology(target, frontend) != layout:
                raise ValueError(f"{target}: unexpected topology in L2 snapshot")
        controls[label] = control

    checks = {}
    for before, after in product(representatives, representatives):
        left, right = before.case_name(axis), after.case_name(axis)
        candidate = controls[right] if before == after else root / right
        report = _compare_diagnostics(
            root / left, candidate, root / f"stored-{left}-{right}.json", before, after
        )
        checks[f"{left}:{right}"] = {
            "native": (*observed[left], *observed[right]),
            **report,
        }

    # A runtime-equivalent provider can still produce access diagnostics.
    narrowed = CatchDiamond(
        True, True, right_access=Access.PROTECTED, right_outer=Access.PRIVATE
    )
    changed = root / narrowed.case_name(axis)
    if (
        _topology(changed, frontend) != narrowed
        or observed[changed.name] != observed[old.name]
    ):
        raise ValueError(f"{changed}: unexpected diagnostic boundary witness")
    diagnostic_boundary = _compare_diagnostics(
        old, changed, root / "runtime-equivalent-narrowing.json", released, narrowed
    )
    if not diagnostic_boundary["diagnostics"]:
        raise ValueError(
            f"{changed}: the runtime-equivalent narrowing must report an L2 finding"
        )

    narrow = representatives[1]
    binary = {}
    for candidate in (controls[old.name], root / narrow.case_name(axis)):
        output = root / f"binary-{candidate.name}"
        output.mkdir()
        report = compare_stripped_cxx(old, candidate, output, headers=False, expected=1)
        binary[candidate.name] = report["verdict"]

    if sha256(client.read_bytes()).hexdigest() != digest:
        raise ValueError("frozen catch client changed during replay")
    trace_counts = Counter(observed.values())
    handler_count = sum(count for trace, count in trace_counts.items() if trace[0])
    return {
        "compiler": compiler,
        "frontend": frontend,
        "client_sha256": digest,
        "binary_controls": binary,
        "profiles": observed,
        "transitions": len(observed) ** 2,
        "lost_handlers": handler_count * (len(observed) - handler_count),
        "runtime_representatives": checks,
        "diagnostic_boundary": {
            "pair": f"{old.name}:{changed.name}",
            "native": (*observed[old.name], *observed[changed.name]),
            **diagnostic_boundary,
        },
    }


def replay_exception_diamond(
    root: Path,
    compiler: str,
    frontend: str,
    *,
    axis: DiamondAxis = DiamondAxis.VIRTUALITY,
) -> dict[str, Any]:
    if axis == DiamondAxis.FULL_RUNTIME:
        return _replay_full_diamond(root, compiler, frontend)
    layouts = {
        DiamondAxis.VIRTUALITY: CATCH_DIAMONDS,
        DiamondAxis.ACCESS: ACCESS_DIAMONDS,
        DiamondAxis.JOINT: JOINT_DIAMONDS,
        DiamondAxis.OUTER_ACCESS: OUTER_ACCESS_DIAMONDS,
        DiamondAxis.RANKED_ACCESS: RANKED_ACCESS_DIAMONDS,
        DiamondAxis.RANKED_JOINT: RANKED_JOINT_DIAMONDS,
    }[axis]
    pairs = tuple(product(layouts, layouts))
    if axis == DiamondAxis.JOINT:
        live_pairs = joint_diamond_basis()
    elif axis == DiamondAxis.RANKED_ACCESS:
        live_pairs = ranked_access_diamond_basis()
    elif axis == DiamondAxis.RANKED_JOINT:
        live_pairs = ranked_joint_diamond_basis()
    elif axis == DiamondAxis.OUTER_ACCESS:
        live_pairs = outer_access_diamond_basis()
    else:
        live_pairs = pairs
    representatives = _diagnostic_representatives(pairs) if live_pairs != pairs else {}
    stored_pairs = tuple(dict.fromkeys(representatives.values()))
    controls = {layout for layout, after in live_pairs if layout == after} | {
        layouts[-1]
    }
    controls.update(before for before, after in stored_pairs if before == after)
    root = root.resolve()
    root.mkdir()
    flags = _export_flags(root)
    providers: dict[str, str] = {}
    topologies = {}
    for layout, control in product(layouts, (False, True)):
        if control and layout not in controls:
            continue
        label = layout.case_name(axis)
        name = f"control-{label}" if control else label
        directory = root / name
        digest = _build_diamond_provider(
            directory, layout, axis, compiler, flags, control=control
        )
        if control and digest == providers[label]:
            raise ValueError(f"{directory}: control must change generated code")
        providers[name] = digest
        shape = _topology(directory, frontend)
        if shape != layout:
            raise ValueError(
                f"{directory}: unexpected topology in L2 snapshot: {shape}"
            )
        topologies[name] = shape

    old = root / layouts[-1].case_name(axis)
    client = compile_frozen_client(old, "client", _CLIENT, compiler=compiler)
    digest = sha256(client.read_bytes()).hexdigest()
    native = {}
    for name, shape in topologies.items():
        trace = observe_frozen_client(client, root / name)
        if trace != shape.observes:
            raise ValueError(
                f"{name}: L2 topology {shape} disagrees with the frozen client {trace}"
            )
        native[name] = trace

    binary = {}
    for candidate in (f"control-{old.name}", layouts[0].case_name(axis)):
        out = root / f"binary-{candidate}"
        out.mkdir()
        report = compare_stripped_cxx(
            old, root / candidate, out, headers=False, expected=1
        )
        binary[candidate] = report["verdict"]

    reports = {}
    edge_axes = (
        (DiamondAxis.VIRTUALITY, DiamondAxis.ACCESS)
        if axis in {DiamondAxis.JOINT, DiamondAxis.RANKED_JOINT}
        else (DiamondAxis.ACCESS,)
        if axis == DiamondAxis.OUTER_ACCESS
        else (axis,)
    )
    for before, after in live_pairs:
        before_name, after_name = before.case_name(axis), after.case_name(axis)
        candidate = f"control-{after_name}" if before == after else after_name
        name = f"{before_name}:{after_name}"
        output = root / f"compare-{before_name}-{after_name}"
        output.mkdir()
        old_shape, new_shape = topologies[before_name], topologies[candidate]
        edge_checks = {
            edge_axis: _edge_findings(edge_axis, old_shape, new_shape)
            for edge_axis in edge_axes
        }
        required_outer = _outer_diagnostics(old_shape, new_shape)
        # The global gate also diagnoses declaration edits which leave this handler compatible.
        report = compare_stripped_cxx(
            root / before_name,
            root / candidate,
            output,
            headers=True,
            expected=max(
                *(check[1] for check in edge_checks.values()),
                2 if required_outer else 0,
            ),
            header_frontend=frontend,
        )
        if before == after and report["changes"]:
            raise ValueError(f"{name}: unexpected L2 findings {report['changes']}")
        observed = {}
        for edge_axis, (kind, _, required) in edge_checks.items():
            findings = {
                (item["symbol"], item.get("old_value"), item.get("new_value"))
                for item in report["changes"]
                if item["kind"] == kind and item["symbol"] in _BRANCHES
            }
            if findings != required:
                raise ValueError(f"{name}: unexpected L2 findings {report['changes']}")
            observed[f"{edge_axis.value}_findings"] = sorted(findings)
        if axis == DiamondAxis.OUTER_ACCESS:
            outer_findings = [
                tuple(item.get(field) for field in _DIAGNOSTIC_FIELDS)
                for item in report["changes"]
                if item["kind"] == "base_class_access_narrowed"
                and item["symbol"] == "Raised"
            ]
            if Counter(outer_findings) != Counter(required_outer):
                raise ValueError(
                    f"{name}: unexpected outer-edge findings {outer_findings}"
                )
            observed["outer_findings"] = sorted(outer_findings)
        reports[name] = {"verdict": report["verdict"], **observed}

    stored = {}
    for before, after in stored_pairs:
        before_name, after_name = before.case_name(axis), after.case_name(axis)
        candidate = f"control-{after_name}" if before == after else after_name
        stored[f"{before_name}:{after_name}"] = _compare_diagnostics(
            root / before_name,
            root / candidate,
            root / f"stored-{before_name}-{after_name}.json",
            before,
            after,
        )

    rows = {}
    for before, after in pairs:
        before_name, after_name = before.case_name(axis), after.case_name(axis)
        control_name = f"control-{after_name}"
        candidate = (
            control_name if before == after and control_name in native else after_name
        )
        name = f"{before_name}:{after_name}"
        old_shape, new_shape = topologies[before_name], topologies[candidate]
        rows[name] = {
            axis.value: [*old_shape.edge_values(axis), *new_shape.edge_values(axis)],
            "native": [*native[before_name], *native[candidate]],
            "handler_lost": old_shape.observes[0] > new_shape.observes[0],
            **reports.get(name, {}),
        }
        if representatives:
            first, last = representatives[before, after]
            rows[name]["diagnostic_representative"] = (
                f"{first.case_name(axis)}:{last.case_name(axis)}"
            )
    if sha256(client.read_bytes()).hexdigest() != digest:
        raise ValueError("frozen catch client changed during replay")
    return {
        "compiler": compiler,
        "frontend": frontend,
        "client_sha256": digest,
        "binary_controls": binary,
        "live_pairs": list(reports),
        **({"stored_diagnostics": stored} if stored else {}),
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--compiler", choices=("g++", "clang++"), default="g++")
    parser.add_argument("--frontend", choices=("clang", "castxml"), default="clang")
    parser.add_argument(
        "--axis",
        type=DiamondAxis,
        choices=tuple(DiamondAxis),
        default=DiamondAxis.VIRTUALITY,
    )
    args = parser.parse_args()
    if not native_glibc_version():
        parser.error("requires glibc Linux x86-64")
    receipt = replay_exception_diamond(
        args.output, args.compiler, args.frontend, axis=args.axis
    )
    name = {
        DiamondAxis.VIRTUALITY: "exception-diamond-summary.json",
        DiamondAxis.ACCESS: "exception-diamond-access-summary.json",
        DiamondAxis.JOINT: "exception-diamond-joint-summary.json",
        DiamondAxis.RANKED_ACCESS: "exception-diamond-ranked-access-summary.json",
        DiamondAxis.RANKED_JOINT: "exception-diamond-ranked-joint-summary.json",
        DiamondAxis.OUTER_ACCESS: "exception-diamond-outer-access-summary.json",
        DiamondAxis.FULL_RUNTIME: "exception-diamond-full-runtime-summary.json",
    }[args.axis]
    (args.output / name).write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
