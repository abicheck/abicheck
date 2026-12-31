# SPDX-License-Identifier: Apache-2.0
"""Compare Linux x86-64 build artifacts for conditional compatibility risks."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from elftools.common.exceptions import ELFError

from abiforge.checkers.sysv_contextual import compare_builds, decide_builds, probe_loads
from abiforge.checkers.sysv_contextual_load import static_load_witnesses
from abiforge.checkers.sysv_contextual_probes import probe_public_paths
from abiforge.model.sysv_contextual_contracts import CONTEXT_RULES
from abiforge.model.sysv_contextual_scenarios import (
    artifact_witnesses,
    existential_verdict,
    parse_contract,
)


def _pairs(args: list[list[str]]) -> dict[str, tuple[Path, Path]]:
    pairs: dict[str, tuple[Path, Path]] = {}
    for role, left, right in args:
        if role in pairs:
            raise ValueError(f"duplicate component role {role!r}")
        pairs[role] = Path(left), Path(right)
    return pairs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--component",
        action="append",
        nargs=3,
        default=[],
        metavar=("ROLE", "OLD_ELF", "NEW_ELF"),
        help="Matched provider component, repeated for a build with several DSOs",
    )
    parser.add_argument(
        "--compile-db",
        action="append",
        nargs=3,
        default=[],
        metavar=("ROLE", "OLD_DB", "NEW_DB"),
        help="Clang replay from the two compile databases for the named provider",
    )
    parser.add_argument(
        "--clang", default="clang", help="Clang executable for source replay"
    )
    parser.add_argument(
        "--public-header",
        action="append",
        nargs=3,
        default=[],
        metavar=("ROLE", "OLD_HEADER", "NEW_HEADER"),
        help="Public C++ interface for the matching ELF and compile database pair",
    )
    parser.add_argument(
        "--contract", type=Path, help="Version 1 deployment scenario JSON"
    )
    parser.add_argument(
        "--auto",
        action="store_true",
        help="Evaluate from build artifacts without a deployment contract",
    )
    parser.add_argument(
        "--startup-root",
        action="append",
        nargs=3,
        default=[],
        metavar=("ROLE", "OLD_EXE", "NEW_EXE"),
        help="Paired glibc executables from the builds, for the compared startup closure",
    )
    parser.add_argument(
        "--probe-load",
        action="append",
        default=[],
        metavar="ROLE",
        help="Test native dlopen of a public provider in each staged build (executes its constructors)",
    )
    parser.add_argument(
        "--probe-public",
        action="append",
        nargs=2,
        default=[],
        metavar=("CHECK", "ROLE"),
        help="Build a fresh caller of the paired public interface for this check (executes trusted builds)",
    )
    parser.add_argument(
        "--static-load",
        action="append",
        default=[],
        metavar="ROLE",
        help="Prove eager ELF admission in the declared closed component scope without execution",
    )
    parser.add_argument(
        "--load-runtime",
        action="append",
        nargs=3,
        default=[],
        metavar=("ROLE", "OLD_ELF", "NEW_ELF"),
        help="Pair of runtime ELF files included only in the closed static loader scope",
    )
    parser.add_argument(
        "--list-rules", action="store_true", help="Print all 38 verdict rules as JSON"
    )
    args = parser.parse_args()
    if args.list_rules:
        if (
            args.component
            or args.compile_db
            or args.contract
            or args.auto
            or args.startup_root
            or args.public_header
            or args.probe_load
            or args.probe_public
            or args.static_load
            or args.load_runtime
        ):
            parser.error("--list-rules does not accept build or contract inputs")
        print(
            json.dumps(
                {key: asdict(rule) for key, rule in sorted(CONTEXT_RULES.items())},
                indent=2,
            )
        )
        return
    if not args.component:
        parser.error("at least one --component is required")
    if args.auto and args.contract:
        parser.error("select either --auto or --contract")
    if args.startup_root and not args.auto:
        parser.error("--startup-root requires --auto")
    if args.public_header and not args.auto:
        parser.error("--public-header requires --auto")
    if args.probe_load and not args.auto:
        parser.error("--probe-load requires --auto")
    if args.probe_public and not args.auto:
        parser.error("--probe-public requires --auto")
    if args.static_load and not args.auto:
        parser.error("--static-load requires --auto")
    if args.load_runtime and not args.static_load:
        parser.error("--load-runtime requires --static-load")
    report: dict[str, object] = {"scope": "linux-x86-64-sysv-lp64"}
    try:
        pairs, source = _pairs(args.component), _pairs(args.compile_db)
        headers = _pairs(args.public_header)
        probe_only = (
            (headers.keys() & pairs.keys()) - source.keys()
            if args.probe_public
            else set()
        )
        if args.contract is None and not args.auto:
            findings = compare_builds(pairs, source_pairs=source, clang=args.clang)
        else:
            scenarios = (
                []
                if args.auto
                else parse_contract(
                    json.loads(args.contract.read_text(encoding="utf-8"))
                )
            )
            findings, verdicts = decide_builds(
                pairs,
                scenarios,
                source_pairs=source,
                clang=args.clang,
                startup_roots=_pairs(args.startup_root),
                public_headers={
                    role: pair
                    for role, pair in headers.items()
                    if role not in probe_only
                },
            )
            report["scenario_verdicts"] = [asdict(row) for row in verdicts]
            if args.auto:
                witnesses = artifact_witnesses(verdicts)
                if args.probe_load:
                    witnesses.extend(probe_loads(pairs, args.probe_load, findings))
                if args.probe_public:
                    witnesses.extend(
                        probe_public_paths(
                            pairs,
                            headers,
                            [(check, role) for check, role in args.probe_public],
                            findings,
                        )
                    )
                if args.static_load:
                    witnesses.extend(
                        static_load_witnesses(
                            pairs,
                            args.static_load,
                            findings,
                            runtime=_pairs(args.load_runtime),
                        )
                    )
                report["existential_verdict"] = existential_verdict(witnesses)
                report["breaking_routes"] = [asdict(row) for row in witnesses]
    except (ELFError, OSError, ValueError) as exc:
        parser.error(str(exc))
    report["findings"] = [asdict(row) for row in findings]
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
